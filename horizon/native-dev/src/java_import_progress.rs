//! World-by-world import of an already open Java connection. The mod data
//! archive owns the intent, and only its local level tick can change a gate.

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) enum Phase {
    Applying,
    Restoring,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub(super) enum Opening {
    Drawing { kawoosh_started: i64, delays: Vec<i64> },
    SettledPrefixes(Vec<usize>),
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub(super) struct Preparation {
    pub(super) uuid: String,
    pub(super) phase: Phase,
    pub(super) connected_before: Vec<bool>,
    pub(super) opening: Option<Opening>,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub(super) struct Marker<'a> {
    pub(super) source: &'a str,
    pub(super) started: i64,
    pub(super) uuid: &'a str,
    pub(super) phase: Phase,
    /// Original block flags, indexed in the same order as the connection row.
    pub(super) connected_before: Vec<bool>,
    pub(super) opening: Option<Opening>,
}

impl<'a> Marker<'a> {
    pub(super) fn parse(line: &'a str) -> Option<Self> {
        let mut fields = line.split('\t');
        if fields.next()? != "java-preparing" {
            return None;
        }
        let source = fields.next()?;
        let started = fields.next()?.parse().ok()?;
        let uuid = fields.next()?;
        let phase = match fields.next()? {
            "apply" => Phase::Applying,
            "restore" => Phase::Restoring,
            _ => return None,
        };
        let connected_before = fields.next()?.bytes()
            .map(|flag| match flag { b'0' => Some(false), b'1' => Some(true), _ => None })
            .collect::<Option<Vec<_>>>()?;
        let detail = fields.next();
        let opening = if detail == Some("settled-prefixes") {
            let lengths=fields.next()?.split(',').map(|v|v.parse().ok()).collect::<Option<Vec<usize>>>()?;
            if lengths.len()!=connected_before.len() || lengths.iter().any(|&len|len>9)
                || lengths.len()<3 || lengths[..2].iter().any(|&len|len<7) {
                return None;
            }
            Some(Opening::SettledPrefixes(lengths))
        } else if let Some(kawoosh) = detail {
            let kawoosh_started = kawoosh.parse().ok()?;
            let delays = fields.next()?.split(',').map(|value| value.parse::<i64>().ok())
                .collect::<Option<Vec<_>>>()?;
            if kawoosh_started < started || delays.len() != connected_before.len()
                || delays.iter().any(|&delay| delay <= 0 || delay > i64::from(i32::MAX))
            {
                return None;
            }
            Some(Opening::Drawing { kawoosh_started, delays })
        } else { None };
        if fields.next().is_some() || connected_before.len() < 2 {
            return None;
        }
        Some(Self { source, started, uuid, phase, connected_before, opening })
    }

    pub(super) fn encode(&self) -> String {
        let phase = match self.phase {
            Phase::Applying => "apply",
            Phase::Restoring => "restore",
        };
        let flags: String = self.connected_before.iter()
            .map(|&connected| if connected { '1' } else { '0' }).collect();
        let mut row = format!("java-preparing\t{}\t{}\t{}\t{}\t{}",
            self.source, self.started, self.uuid, phase, flags);
        if let Some(Opening::SettledPrefixes(lengths)) = &self.opening {
            row.push_str("\tsettled-prefixes\t");
            row.push_str(&lengths.iter().map(usize::to_string).collect::<Vec<_>>().join(","));
        } else if let Some(Opening::Drawing{kawoosh_started,delays}) = &self.opening {
            let delays = delays.iter().map(i64::to_string).collect::<Vec<_>>().join(",");
            use std::fmt::Write;
            let _ = write!(row, "\t{}\t{delays}", kawoosh_started);
        }
        row
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) enum Observation {
    Original,
    Imported,
    OwnedInactive,
    Unavailable,
    Replaced,
}

#[derive(Debug, Eq, PartialEq)]
pub(super) enum Next {
    Wait,
    Apply(Vec<usize>),
    PersistRestoring,
    Restore(Vec<usize>),
    PersistFinished,
    PersistAbandoned,
}

pub(super) fn needs_native_write(has_native_record: bool, matches_plan: bool) -> Option<bool> {
    if matches_plan {
        Some(false)
    } else if has_native_record {
        None
    } else {
        Some(true)
    }
}

pub(super) fn next(
    phase: Phase, observations: &[Observation], local: impl Fn(usize) -> bool,
) -> Next {
    if observations.len() < 2 {
        return Next::Wait;
    }
    let local_endpoints = |matches: fn(Observation) -> bool| observations.iter().enumerate()
        .filter_map(|(i, &current)| (matches(current) && local(i)).then_some(i))
        .collect::<Vec<_>>();
    match phase {
        Phase::Applying => {
            if observations.contains(&Observation::Replaced) {
                return Next::PersistRestoring;
            }
            if observations.iter().all(|state| *state == Observation::Imported) {
                return Next::PersistFinished;
            }
            let pending = local_endpoints(|state| matches!(state, Observation::Original | Observation::OwnedInactive));
            if pending.is_empty() { Next::Wait } else { Next::Apply(pending) }
        }
        Phase::Restoring => {
            let applied = local_endpoints(|state| matches!(state, Observation::Imported | Observation::OwnedInactive));
            if !applied.is_empty() {
                return Next::Restore(applied);
            }
            if observations.iter().all(|state| matches!(state, Observation::Original | Observation::Replaced)) {
                Next::PersistAbandoned
            } else {
                Next::Wait
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use Observation::*;

    #[test]
    fn restarting_after_a_successful_nbt_write_can_set_only_the_block_flag() {
        assert_eq!(needs_native_write(true, true), Some(false));
        assert_eq!(needs_native_write(false, false), Some(true));
        assert_eq!(needs_native_write(true, false), None);
    }

    #[test]
    fn saved_intent_keeps_restart_anchor_and_each_original_block_flag() {
        for phase in [Phase::Applying, Phase::Restoring] {
            let marker = Marker {
                source: "-1-2-3-4-5-6-7-8-0-", started: -180,
                uuid: "12345678-1234-1234-1234-1234567890ab", phase,
                connected_before: vec![false, true, false],
                opening: None,
            };
            let encoded = marker.encode();
            assert_eq!(Marker::parse(&encoded), Some(marker));
        }
        for value in ["apply\t1","apply\t12","wait\t01","restore\t00\textra"] {
            assert_eq!(Marker::parse(&format!("java-preparing\tsource\t0\tuuid\t{value}")), None);
        }
    }

    #[test]
    fn opening_keeps_the_exact_clock_and_each_receiver_delay_across_restarts() {
        let row = "java-preparing\tsource\t100\tuuid\tapply\t010\t172\t72,72,108";
        let marker = Marker::parse(row).unwrap();
        assert_eq!(marker.opening, Some(Opening::Drawing { kawoosh_started: 172, delays: vec![72, 72, 108] }));
        assert_eq!(marker.encode(), row);
        assert!(Marker::parse(&row.replace("72,72,108", "72,108")).is_none());
        assert!(Marker::parse(&row.replace("72,72,108", "72,0,108")).is_none());
    }

    #[test]
    fn settled_receiver_prefix_keeps_exact_length_across_restart() {
        let row="java-preparing\tsource\t100\tuuid\tapply\t010\tsettled-prefixes\t7,9,3";
        let marker=Marker::parse(row).unwrap();
        assert_eq!(marker.opening,Some(Opening::SettledPrefixes(vec![7,9,3])));
        assert_eq!(marker.encode(),row);
        assert!(Marker::parse(&row.replace("7,9,3","7,9,10")).is_none());
        assert!(Marker::parse(&row.replace("7,9,3","7,1,3")).is_none());
        assert!(Marker::parse(&row.replace("7,9,3","7,9")).is_none());
    }

    #[test]
    fn only_local_endpoints_are_returned_for_activation_or_restore() {
        assert_eq!(next(Phase::Applying, &[Original, Original, Unavailable], |i| i == 1),
            Next::Apply(vec![1]));
        assert_eq!(next(Phase::Restoring, &[Imported, Imported, Imported], |i| i != 0),
            Next::Restore(vec![1, 2]));
    }

    #[test]
    fn an_imported_prefix_is_resumed_after_restart_without_a_second_write() {
        assert_eq!(next(Phase::Applying, &[Imported, Original, Imported], |_| true),
            Next::Apply(vec![1]));
        assert_eq!(next(Phase::Applying, &[Imported, Imported, Imported], |_| false),
            Next::PersistFinished);
    }

    #[test]
    fn a_replacement_changes_the_durable_phase_before_any_restoration() {
        let states = [Imported, Replaced, Imported];
        assert_eq!(next(Phase::Applying, &states, |_| true), Next::PersistRestoring);
        assert_eq!(next(Phase::Restoring, &states, |i| i <= 1), Next::Restore(vec![0]));
        assert_eq!(next(Phase::Restoring, &[Original, Replaced, Imported], |i| i == 2),
            Next::Restore(vec![2]));
        assert_eq!(next(Phase::Restoring, &[Original, Replaced, Original], |_| false),
            Next::PersistAbandoned);
    }

    #[test]
    fn native_marker_without_its_block_flag_can_be_resumed_or_rolled_back() {
        let states = [Imported, OwnedInactive];
        assert_eq!(next(Phase::Applying, &states, |_| true), Next::Apply(vec![1]));
        assert_eq!(next(Phase::Restoring, &states, |i| i == 1), Next::Restore(vec![1]));
    }

    #[test]
    fn an_unavailable_endpoint_keeps_the_intent_and_prevents_publish() {
        let states = [Imported, Unavailable];
        assert_eq!(next(Phase::Applying, &states, |_| true), Next::Wait);
        assert_eq!(next(Phase::Restoring, &[Original, Unavailable], |_| true), Next::Wait);
        assert_eq!(next(Phase::Applying, &[Imported], |_| true), Next::Wait);
    }
}
