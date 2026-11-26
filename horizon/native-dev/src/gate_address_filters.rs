//! Saved AddressFilterInfo guards, including hidden entries. The flag on each key is only visibility.
use super::*;

include!("gate_address_filters_generated.rs");

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Failure { Original(i32), Unavailable }

struct Filter<'a> {
    entries: Option<&'a Compound>,
    deny_member: bool,
    feedback: i32,
}

impl<'a> Filter<'a> {
    fn read(data: &'a Compound, incoming: bool) -> Option<Self> {
        let mode = match data.get(&MODE.into())? {
            Tag::Int(n) => *n,
            Tag::Byte(n) => i32::from(*n),
            Tag::Short(n) => i32::from(*n),
            Tag::Long(n) => *n as i32,
            _ => return None,
        };
        let &(_, _, key, deny_member, feedback) = GUARDS.iter().find(|row| row.0 == incoming && row.1 == mode)?;
        let entries = match data.get(&key.into()) { Some(Tag::Compound(v)) => Some(v), _ => None };
        Some(Self { entries, deny_member, feedback })
    }

    fn check(&self, address: &Address) -> Result<(), Failure> {
        let member = self.entries.is_some_and(|entries| entries.keys().any(|key|
            Address::parse(&key.to_string_lossy()).ok().as_ref() == Some(address)
        ));
        if member == self.deny_member { Err(Failure::Original(self.feedback)) } else { Ok(()) }
    }
}

fn data(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> Result<Compound, Failure> {
    host.block_entity(level, pos).and_then(|be| be.data(host)).ok_or(Failure::Unavailable)
}

pub(super) fn outgoing(host: &dyn ServerHost, level: LevelRef, source: Pos, address: &Address) -> Result<(), Failure> {
    let data = data(host, level, source)?;
    Filter::read(&data, false).map_or(Ok(()), |filter| filter.check(address))
}

pub(super) fn incoming(host: &dyn ServerHost, target: LevelRef, request: &DialRequest) -> Result<(), Failure> {
    let data = data(host, target, request.destination.pos)?;
    let Some(filter) = Filter::read(&data, true) else { return Ok(()) };
    let unique = &request.source_address;
    let Some(source) = universe::route_dimension(&request.source_dimension) else { return filter.check(unique) };
    let resolve = |galaxy: Option<&str>| source.address(galaxy).and_then(|digits|
        Address::from_symbols(&digits.into_iter().map(i32::from).collect::<Vec<_>>()).ok()
    );
    match request.dialed.kind() {
        EXTRAGALACTIC => filter.check(&resolve(None).ok_or(Failure::Unavailable)?),
        GALACTIC => {
            let Some(region) = universe::route_dimension(&request.destination.dimension) else { return filter.check(unique) };
            let mut shared = source.galaxies.iter().filter(|g| region.galaxies.contains(g));
            let Some(first) = shared.next() else { return filter.check(unique) };
            let check = |galaxy: &str| match resolve(Some(galaxy)) {
                Some(value) => filter.check(&value),
                None => Err(Failure::Unavailable),
            };
            agreed(check(first), shared.map(|g| check(g)), source.first_galaxy().is_some())
        }
        _ => filter.check(unique),
    }
}

// Custom imported regions may lose the JVM Map iteration order. When every possible
// first common galaxy yields identical feedback, the original outcome is still known.
fn agreed(first: Result<(),Failure>, mut others: impl Iterator<Item=Result<(),Failure>>, ordered: bool) -> Result<(),Failure> {
    if ordered || others.all(|next| next == first) { first } else { Err(Failure::Unavailable) }
}

pub(super) fn report(host: &mut dyn ServerHost, level: LevelRef, source: Pos, dhd: Option<Pos>,
                     player: Option<u128>, address: &Address, failure: Failure) {
    match failure {
        Failure::Original(code) => {
            record_route(host,level,source,dhd,address.symbols(),code);
            tell_text(host,player,crate::pda::feedback::plain_message(code));
        }
        Failure::Unavailable => tell(host,player,"DHD: the saved address filter or its sending address could not be resolved."),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn imported_common_galaxies_require_agreement_only_if_original_order_is_unknown() {
        let denied = Err(Failure::Original(27));
        assert_eq!(agreed(denied,[Ok(())].into_iter(),true),denied);
        assert_eq!(agreed(denied,[denied].into_iter(),false),denied);
        assert_eq!(agreed(Ok(()),[denied].into_iter(),false),Err(Failure::Unavailable));
    }
    #[test]
    fn hidden_entries_match_with_or_without_point_of_origin() {
        let input = Address::parse("-1-2-3-4-5-6-0-").unwrap();
        let other = Address::parse("-7-2-3-4-5-6-0-").unwrap();
        for &(incoming, mode, key, deny_member, feedback) in GUARDS {
            let values = Compound::from([("-1-2-3-4-5-6-".into(),Tag::Byte(0))]);
            let data = Compound::from([(MODE.into(), Tag::Int(mode)), (key.into(),Tag::Compound(values))]);
            let filter = Filter::read(&data, incoming).unwrap();
            assert_eq!(filter.check(&input).err(), deny_member.then_some(Failure::Original(feedback)));
            assert_eq!(filter.check(&other).err(), (!deny_member).then_some(Failure::Original(feedback)));
        }
        assert!(Filter::read(&Compound::new(), false).is_none());
    }
}

