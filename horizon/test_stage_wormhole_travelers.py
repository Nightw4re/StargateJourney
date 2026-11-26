from pathlib import Path
import json
import runpy
import shutil
import tempfile
import unittest

from stage_wormhole_travelers import stage, travel_options

H=Path(__file__).resolve().parent
JAVA=H.parent/"src/main/java/net/povstalec/sgjourney"
STAGE=runpy.run_path(str(H/"stage-data.py"))

class WormholeTravelers(unittest.TestCase):
    def test_policy_follows_original_tags_config_and_statistic_registration(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);java=p/"java"
            for name in ("StargateJourney.java","common/sgjourney/Wormhole.java","common/sgjourney/Transporting.java",
                         "common/sgjourney/TransporterConnection.java","common/block_entities/stargate/AbstractStargateEntity.java",
                         "common/init/TagInit.java","common/init/DamageSourceInit.java","common/init/AdvancementInit.java",
                         "common/init/StatisticsInit.java","common/config/CommonStargateConfig.java",
                         "common/sgjourney/StargateInfo.java","common/sgjourney/StargateConnection.java"):
                path=java/name;path.parent.mkdir(parents=True,exist_ok=True);shutil.copy(JAVA/name,path)
            config=java/"common/config/CommonStargateConfig.java"
            config.write_text(config.read_text()
                .replace('"server.reverse_wormhole_kills", true', '"server.blocked_travel_kills", false')
                .replace('"server.two_way_wormholes", WormholeTravel.CREATIVE_ONLY',
                         '"server.return_travel", WormholeTravel.DISABLED'))
            tags=java/"common/init/TagInit.java"
            tags.write_text(tags.read_text().replace('tag("wormhole_ignores")','tag("test_ignored")'))
            generated=p/"policy.rs";stage(java,generated);native=generated.read_text()
            self.assertIn('IGNORE:&str="sgjourney:test_ignored"',native)
            self.assertEqual(travel_options(java / "common"),
                (("return_travel", "DISABLED", ("ENABLED", "CREATIVE_ONLY", "DISABLED")),
                 ("blocked_travel_kills", False)))
            self.assertIn('RING_DISTANCE:&str="sgjourney:distance_traveled_by_transporter"',native)
            self.assertIn('REVERSE_HITS:&str="sgjourney:times_killed_by_wormhole"',native)
            jar=java/"common/sgjourney/Wormhole.java"
            jar.write_text(jar.read_text().replace("traveler.isPassenger() ||","",1))
            with self.assertRaisesRegex(ValueError,"riders"):
                stage(java,generated)

    def test_ring_distance_advancement_uses_the_java_connection_type_set(self):
        with tempfile.TemporaryDirectory() as temp:
            policies=STAGE["advancement_triggers"](JAVA/"common/init",Path(temp)/"triggers.rs")
            item={"criteria":{"travel":{"trigger":"sgjourney:transporter_transport_travel","conditions":{"connection_type":"dimensional","distance":12}}}}
            STAGE["convert_advancement"](item,{},set(),*policies)
            item["criteria"]["travel"]["conditions"]["connection_type"]="intergalactic"
            with self.assertRaises(STAGE["Unsupported"]):
                STAGE["convert_advancement"](item,{},set(),*policies)

