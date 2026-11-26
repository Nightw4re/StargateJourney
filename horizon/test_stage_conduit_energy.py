"""Rebase the original cable config and assert the emitted network rules change with it."""
from pathlib import Path
import shutil
import tempfile
import unittest
from stage_conduit_energy import stage
from stage_creative_settings import import_config

COMMON=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney/common"
IDS=["sgjourney:"+s for s in ("naquadah_wire","small_naquadah_cable","medium_naquadah_cable","large_naquadah_cable")]

class ConduitConversion(unittest.TestCase):
    def test_changed_wire_limit_and_unknown_distribution_are_observed(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);common=root/"java/common";pack=root/"pack";(pack/"src").mkdir(parents=True)
            for name in ("../StargateJourney.java","config/CommonCableConfig.java","config/CommonZPMConfig.java",
                         "init/BlockInit.java","init/BlockEntityInit.java","block_entities/tech/CableBlockEntity.java",
                         "data/ConduitNetworks.java","blocks/tech/CableBlock.java"):
                dest=common/name
                dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(COMMON/name,dest)
            config=common/"config/CommonCableConfig.java"
            config.write_text(config.read_text().replace('"server.naquadah_wire_max_transfer", 5_000L','"server.naquadah_wire_max_transfer", 7_321L'))
            result=stage(common,pack,IDS)
            self.assertEqual(set(IDS),set(result["cables"]))
            self.assertEqual(result["queue_visit_limit"],4096)
            generated = (pack/"src/conduits_generated.rs").read_text()
            self.assertIn('key:"naquadah_wire_max_transfer", boolean:false, default:7321', generated)
            self.assertIn("lightning_strike_energy", result["common_settings"])
            schema = stage(common, None)
            original = root / "sgjourney-common.toml"
            original.write_text("[server]\nlightning_strike_energy = 9223372036854775807\n"
                                "naquadah_wire_transfers_zero_point_energy = true\n")
            output = root / "conduit-common.tsv"
            import_config(schema, original, output)
            self.assertEqual(output.read_text(),
                             "lightning_strike_energy\t9223372036854775807\n"
                             "naquadah_wire_transfers_zero_point_energy\ttrue\n")
            net=common/"data/ConduitNetworks.java"
            source=net.read_text().replace("totalOutputs += cable.validOutputs();","totalOutputs++;")
            net.write_text(source)
            with self.assertRaisesRegex(ValueError,"distribution"):
                stage(common,pack,IDS)

