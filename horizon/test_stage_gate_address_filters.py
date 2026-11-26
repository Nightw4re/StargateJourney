import unittest
from pathlib import Path
from unittest.mock import patch

import stage_gate_address_filters as filters

COMMON = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common"


class GateFilterConversionTests(unittest.TestCase):
    def test_actual_membership_roles_and_feedback(self):
        output = filters.compile_filters(COMMON)
        self.assertIn('(false,-1,"blacklist",true,26)', output)
        self.assertIn('(true,1,"whitelist",false,25)', output)

    def test_changed_save_ids_and_condition_are_generated(self):
        read = filters.source
        def changed(path):
            code = read(path)
            if path.name == "AddressFilterInfo.java":
                return code.replace("case -1 -> BLACKLIST", "case 9 -> BLACKLIST").replace('"blacklist"', '"denied"')
            if path.name == "Dialing.java":
                return code.replace("&& !dialingStargate.addressFilterInfo().isAddressWhitelisted",
                                    "&& dialingStargate.addressFilterInfo().isAddressWhitelisted")
            return code
        with patch.object(filters, "source", changed):
            output = filters.compile_filters(COMMON)
        self.assertIn('(false,9,"denied",true,26)', output)
        self.assertIn('(false,1,"whitelist",true,24)', output)

    def test_changed_receiving_address_is_flagged(self):
        read = filters.source
        with patch.object(filters, "source", lambda p: read(p).replace(
                "dialingStargate.getConnectionAddress(getAddressRegion(), addressType)", "get9ChevronAddress()")
                if p.name == "SGJourneyStargate.java" else read(p)):
            with self.assertRaisesRegex(ValueError, "address guards"):
                filters.compile_filters(COMMON)

