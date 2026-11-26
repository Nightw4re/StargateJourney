"""Rebase checks for the Java gate capability and routing metadata."""
from pathlib import Path
import tempfile
import unittest
from shutil import copy2

from stage_gate_profiles import route_profiles


COMMON = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common"


class RoutingProfilesTest(unittest.TestCase):
    def test_original_capabilities_resolve_to_registered_block_ids(self):
        profiles = route_profiles(COMMON, "sgjourney")
        self.assertEqual(len(profiles), 6)
        self.assertEqual(profiles["sgjourney:andromeda_stargate"],
                         dict(network=4, generation=2, symbols=42, dhd=True))
        saved = route_profiles(COMMON, "sgjourney", saved_types=True)
        self.assertEqual(saved["sgjourney:andromeda_stargate"]["saved_type"], "sgjourney:andromeda")
        self.assertEqual(saved["sgjourney:andromeda_stargate"]["saved_implementation"], "AndromedaBlockEntityStargate")
        self.assertEqual(profiles["sgjourney:universe_stargate"]["symbols"], 36)
        self.assertTrue(all(p["dhd"] for p in profiles.values()))

    def test_changed_constructor_and_removed_dhd_capability_follow_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            common = Path(tmp) / "common"
            files = [COMMON.parent / "StargateJourney.java", COMMON / "sgjourney/StargateInfo.java",
                     *(COMMON / "init" / f"{init}Init.java" for init in ("Block", "BlockEntity", "Stargate")),
                     *(COMMON / "block_entities/stargate").glob("*StargateEntity.java")]
            for path in files:
                out = common.parent / path.relative_to(COMMON.parent)
                out.parent.mkdir(parents=True, exist_ok=True)
                copy2(path, out)
            entity = common / "block_entities/stargate/AndromedaStargateEntity.java"
            entity.write_text(entity.read_text().replace("TOTAL_SYMBOLS, 4,", "TOTAL_SYMBOLS, 14,"))
            entry = common.parent / "StargateJourney.java"
            entry.write_text(entry.read_text(encoding="utf-8").replace(
                "DHDControlledStargate.DHD_CONTROLLED_STARGATE_CAPABILITY_BLOCK, BlockEntityInit.ANDROMEDA_STARGATE",
                "Other.OTHER_CAPABILITY, BlockEntityInit.ANDROMEDA_STARGATE"), encoding="utf-8")
            profile = route_profiles(common, "sgjourney")["sgjourney:andromeda_stargate"]
            self.assertEqual(profile["network"], 14)
            self.assertFalse(profile["dhd"])
