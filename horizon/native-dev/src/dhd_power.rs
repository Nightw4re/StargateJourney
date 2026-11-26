//! Apply the original Java power policies in the Horizon server tick.
use mod_api::{Compound, Host, LevelRef, ServerHost, Tag};

use crate::connection_rules::ConnectionRules;
use crate::energy::{EnergyTransfer, deplete_buffer};
use crate::milky_way::{Pos, power};
use crate::wormhole::call_forwarding::{donor_allowed, donor_from};

include!("connection_energy_generated.rs");

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Price([i64; 3]);

impl Price {
    pub(super) fn for_connection(connection: i32) -> Self {
        Self(match connection {
            ConnectionRules::SYSTEM_WIDE => SYSTEM_WIDE,
            ConnectionRules::INTERSTELLAR => INTERSTELLAR,
            _ => INTERGALACTIC,
        })
    }

    pub(super) fn save_text(self) -> String {format!("{},{},{}",self.0[0],self.0[1],self.0[2])}
    pub(super) fn from_saved(s:&str)->Option<Self>{
        let mut f=s.split(',');
        let values=[f.next()?.parse().ok()?,f.next()?.parse().ok()?,f.next()?.parse().ok()?];
        (f.next().is_none() && values.iter().all(|v|*v>=0)).then_some(Self(values))
    }
    pub(super) fn opening(self) -> i64 { self.0[0] }

    pub(super) fn draw(self, bypass: bool) -> i64 { self.0[if bypass { 2 } else { 1 }] }
}

/// The receiver can only be debited on its own level tick. One outstanding
/// request per connection prevents both ends paying for the same source tick.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct RemoteDraw {
    requested_at: i64,
    amount: i64,
    paid: Option<bool>,
    receiver: usize,
}

impl RemoteDraw {
    pub(super) fn save_text(self) -> String {
        let mut value = format!("{},{},{}", self.requested_at, self.amount,
            self.paid.map_or_else(String::new, |value| value.to_string()));
        if self.receiver != 1 {
            value.push(',');
            value.push_str(&self.receiver.to_string());
        }
        value
    }

    pub(super) fn from_saved(value: &str) -> Option<Self> {
        let mut fields = value.split(',');
        let requested_at = fields.next()?.parse().ok()?;
        let amount = fields.next()?.parse().ok()?;
        let paid = match fields.next()? {
            "" => None,
            field => Some(field.parse().ok()?),
        };
        let receiver = match fields.next() {
            None => 1,
            Some(field) => field.parse().ok()?,
        };
        if requested_at < 0 || amount < 0 || receiver == 0 || fields.next().is_some() {
            return None;
        }
        Some(Self { requested_at, amount, paid, receiver })
    }

    #[cfg(test)]
    pub(super) fn request(requested_at: i64, amount: i64) -> Self {
        Self::request_from(requested_at, amount, 1)
    }

    pub(super) fn request_from(requested_at: i64, amount: i64, receiver: usize) -> Self {
        Self { requested_at, amount, paid: None, receiver }
    }

    pub(super) fn receiver(self) -> usize {
        self.receiver
    }

    pub(super) fn after_receiver_detaches(self, detached: usize) -> Option<Self> {
        if self.receiver == detached {
            // A completed debit remains credited for this tick. The index is
            // unused while paid, but the serialized draw must name a live endpoint.
            return (self.paid == Some(true)).then_some(Self { receiver: 1, ..self });
        }
        Some(Self {
            receiver: self.receiver - usize::from(self.receiver > detached),
            ..self
        })
    }

    pub(super) fn complete(self, paid: bool) -> Self { Self { paid: Some(paid), ..self } }

    pub(super) fn resolve(self, now: i64) -> Result<bool, ()> {
        match self.paid {
            Some(true) => Ok(true),
            Some(false) => Err(()),
            None if now.saturating_sub(self.requested_at) <= 2 => Ok(false),
            None => Err(()),
        }
    }

    pub(super) fn needs_charge(self) -> Option<i64> { self.paid.is_none().then_some(self.amount) }
}

pub(super) fn charge_gate(
    host: &mut dyn ServerHost, level: LevelRef, pos: Pos, required: i64,
) -> bool {
    power::charge_exact(host, level, pos, required).unwrap_or(false)
}

pub(super) fn remote_can_pay(host: &dyn ServerHost, level: LevelRef, pos: Pos, amount: i64) -> bool {
    donor_allowed(|| CAN_DRAW_POWER_FROM_BOTH_ENDS,
        || power::stored_at(host, level, pos).is_some_and(|stored| stored >= amount))
}

pub(super) enum Maintenance {
    Powered,
    Waiting,
    End((i32, &'static str)),
}

impl super::Connections {
    pub(super) fn maintain_power(
        &self, host: &mut dyn ServerHost, active: LevelRef, source: LevelRef,
        link: &super::Connection,
    ) -> Maintenance {
        let Some(now) = source.game_time(host) else { return Maintenance::Waiting };
        let bypass = ConnectionRules::exceeds_open_time(
            now.saturating_sub(link.ready_at), crate::dhd::gate_policy::max_open_ticks(),
        );
        let funded = if bypass && !ENABLE_ENERGY_BYPASS {
            Maintenance::End(EXCEEDED_CONNECTION_TIME)
        } else {
            Maintenance::Powered
        };
        if !REQUIRE_ENERGY { return funded }

        if active != source {
            if let Some(draw) = link.remote_draw {
                if let Some(amount) = draw.needs_charge() {
                    let Some(endpoint) = link.endpoints.get(draw.receiver()) else { return Maintenance::Waiting };
                    if active.dimension_id() != endpoint.dimension {
                        return Maintenance::Waiting;
                    }
                    let paid = remote_can_pay(host, active, endpoint.pos, amount)
                        && charge_gate(host, active, endpoint.pos, amount);
                    if !self.set_remote_draw(link, Some(draw.complete(paid))) || !paid {
                        return Maintenance::Waiting;
                    }
                } else if draw.resolve(now).is_err() {
                    return Maintenance::Waiting;
                }
            }
            return if matches!(funded, Maintenance::Powered) { funded } else { Maintenance::Waiting };
        }

        let lost = if bypass { EXCEEDED_CONNECTION_TIME } else { RAN_OUT_OF_POWER };
        let mut first_receiver = 1;
        let paid_by_receiver = match link.remote_draw {
            None => false,
            Some(draw) => match draw.resolve(now) {
                Ok(true) => true,
                Ok(false) => return Maintenance::Waiting,
                Err(()) if draw.paid == Some(false) => {
                    // This receiver confirmed that it made no debit. The later
                    // receivers may now be considered in the original order.
                    first_receiver = draw.receiver().saturating_add(1);
                    false
                }
                Err(()) => return Maintenance::End(lost),
            }
        };
        let amount = link.price.draw(bypass);
        if charge_gate(host, source, link.endpoints[0].pos, amount) {
            return if link.remote_draw.is_none() || self.set_remote_draw(link, None) {
                funded
            } else { Maintenance::Waiting };
        }

        let mut local_paid = false;
        let found = donor_from(first_receiver, link.endpoints.len(), |index| {
            let end = &link.endpoints[index];
            let Some(world) = host.level(&end.dimension) else { return false };
            if !remote_can_pay(host, world, end.pos, amount) {
                return false;
            }
            if world == source {
                local_paid = charge_gate(host, source, end.pos, amount);
                return local_paid;
            }
            true
        });
        let Some(receiver) = found else { return Maintenance::End(lost) };
        if local_paid {
            return if link.remote_draw.is_none() || self.set_remote_draw(link, None) {
                funded
            } else { Maintenance::Waiting };
        }
        if !self.set_remote_draw(link, Some(RemoteDraw::request_from(now, amount, receiver))) {
            return Maintenance::Waiting;
        }
        if paid_by_receiver { funded } else { Maintenance::Waiting }
    }
}

pub(super) fn button_plan(stored: i64, cost: i64) -> (bool, EnergyTransfer) {
    (stored >= cost, deplete_buffer(stored, cost))
}

pub(super) fn charge_button(
    host: &mut dyn ServerHost, level: LevelRef, pos: Pos, key: &str, cost: i64,
) -> Result<bool, ()> {
    if !REQUIRE_ENERGY { return Ok(true) }
    let entity = host.block_entity(level, pos).ok_or(())?;
    let data = entity.data(host).ok_or(())?;
    let stored = match data.get(&key.into()) {
        Some(Tag::Long(value)) => *value,
        Some(Tag::Int(value)) => i64::from(*value),
        _ => 0,
    };
    let (allowed, draw) = button_plan(stored, cost);
    if draw.moved != 0 && !matches!(entity.merge_data(host, Compound::from([
        (key.into(), Tag::Long(draw.stored_after)),
    ])), Ok(true)) {
        return Err(());
    }
    Ok(allowed)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn price_follows_the_java_connection_type_and_bypass_threshold() {
        let system = Price::for_connection(ConnectionRules::SYSTEM_WIDE);
        let interstellar = Price::for_connection(ConnectionRules::INTERSTELLAR);
        let intergalactic = Price::for_connection(ConnectionRules::INTERGALACTIC);
        assert_eq!((system.opening(), system.draw(false), system.draw(true)), (50_000, 5, 50_000));
        assert_eq!((interstellar.opening(), interstellar.draw(false), interstellar.draw(true)),
                   (100_000, 50, 5_000_000));
        assert_eq!((intergalactic.opening(), intergalactic.draw(false), intergalactic.draw(true)),
                   (100_000_000_000, 50_000, 5_000_000_000));
    }

    #[test]
    fn original_button_failure_still_consumes_the_available_partial_charge() {
        let (allowed, draw) = button_plan(2, 5);
        assert!(!allowed);
        assert_eq!(draw, EnergyTransfer { moved: 2, stored_after: 0 });
        let (allowed, draw) = button_plan(10, 5);
        assert!(allowed);
        assert_eq!(draw, EnergyTransfer { moved: 5, stored_after: 5 });
    }

    #[test]
    fn receiver_debits_round_trip_with_identity_and_keep_old_pair_rows() {
        let pair = RemoteDraw::from_saved("20,50,true").unwrap();
        assert_eq!(pair.receiver(), 1);
        assert_eq!(pair.save_text(), "20,50,true");
        let queued = RemoteDraw::request_from(21, 75, 3);
        assert_eq!(queued.save_text(), "21,75,,3");
        let paid = queued.complete(true);
        assert_eq!(RemoteDraw::from_saved(&paid.save_text()), Some(paid));
        assert_eq!(paid.needs_charge(), None);
        assert!(RemoteDraw::from_saved("21,75,,0").is_none());
    }

    #[test]
    fn removing_the_donor_only_keeps_a_confirmed_payment() {
        let draw = RemoteDraw::request_from(20, 75, 3);
        assert_eq!(draw.after_receiver_detaches(2).unwrap().receiver(), 2);
        assert!(draw.after_receiver_detaches(3).is_none());
        assert!(draw.complete(false).after_receiver_detaches(3).is_none());
        let completed = draw.complete(true).after_receiver_detaches(3).unwrap();
        assert_eq!(completed.receiver(), 1);
        assert_eq!(completed.resolve(21), Ok(true));
    }

    #[test]
    fn deferred_receiver_debit_is_spent_once_and_does_not_stall_forever() {
        let queued = RemoteDraw::request(20, 50);
        assert_eq!(queued.needs_charge(), Some(50));
        assert_eq!(queued.resolve(21), Ok(false));
        assert_eq!(queued.resolve(23), Err(()));
        let paid = queued.complete(true);
        assert_eq!(paid.needs_charge(), None);
        assert_eq!(paid.resolve(21), Ok(true));
        assert_eq!(queued.complete(false).resolve(21), Err(()));
    }
}
