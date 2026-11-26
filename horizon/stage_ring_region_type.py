"""Bind TransporterConnection.getType to the effective dimension/region registry."""
import re
from stage_mesh import body


def project(connection, transporter, universe):
    def compact(text):
        return re.sub(r"\s+", "", text)
    if ("returnUniverse.get(getServer()).getAddressRegionFromDimension(getDimension());" not in compact(transporter)
            or "returnSpaceLocation.fromDimension(server,dimension).getAddressRegion();" not in compact(universe)):
        raise ValueError("Review the effective transporter region lookup")
    signature = re.search(r'static TransporterConnection\.Type getType\([^{}]+\)\s*\{', connection)
    if not signature:
        raise ValueError("Review TransporterConnection.getType")
    code = compact(body(connection, signature.end()-1)[0])
    pattern = (r'ResourceKey<Level>dimensionA=transporterA.getDimension\(\);'
               r'ResourceKey<Level>dimensionB=transporterB.getDimension\(\);'
               r'if\(dimensionA!=null&&dimensionA.equals\(dimensionB\)\)'
               r'returntypeFromRule\(TransporterRules.connectionType\(([\w,]+)\)\);'
               r'AddressRegionregionA=transporterA.getAddressRegion\(\);AddressRegionregionB=transporterB.getAddressRegion\(\);'
               r'if\(regionA==null\|\|regionB==null\)returnnull;'
               r'booleansameRegion=regionA.equals\(regionB\);'
               r'booleansameGalaxy=!sameRegion&&regionA.findCommonGalaxy\(server,regionB\)!=null;'
               r'booleanrelayAvailable=!sameRegion&&isRelayed\(server,transporterA,transporterB\);'
               r'returntypeFromRule\(TransporterRules.connectionType\(([\w,]+)\)\);')
    guards = re.fullmatch(pattern, code)
    if not guards:
        raise ValueError("Review transporter region precedence or galaxy selection")
    identifiers = {"true":"true", "false":"false", "sameRegion":"same_region",
                   "sameGalaxy":"same_galaxy", "relayAvailable":"relay_available"}
    def arguments(s, local):
        values = s.split(",")
        if len(values) != 4 or any(v not in ({"true","false"} if local else identifiers) for v in values):
            raise ValueError("Review transporter connectionType arguments")
        return ", ".join(identifiers[v] for v in values)
    return [
        'pub(crate) fn route_type(same_dimension: bool, regions: impl FnOnce() -> Option<(crate::universe::RouteRegion, crate::universe::RouteRegion)>) -> i32 {',
        '    use crate::transporter_rules::TransporterRules as Rules;',
        '    if same_dimension { return Rules::connection_type('+arguments(guards[1], True)+'); }',
        '    let Some((a, b)) = regions() else { return Rules::NO_ROUTE };',
        '    let same_region = a.id == b.id;',
        '    let same_galaxy = !same_region && a.shares_galaxy(&b);',
        '    let relay_available = !same_region && super::source::RELAY_AVAILABLE;',
        '    Rules::connection_type('+arguments(guards[2], False)+')',
        '}',
    ]

