import json
import unittest
from unittest.mock import patch
import stage_gate_defaults as defaults
from test_stage_engraving import ROOT

JAVA=ROOT/"src/main/java/net/povstalec/sgjourney"
ASSETS=JAVA.parents[3]/"resources/assets/sgjourney"

class GateDefaults(unittest.TestCase):
    def test_back_and_shiny_follow_the_two_independent_source_settings(self):
        original=defaults.source
        def switched(path):
            code=original(path)
            if path.name=="ClientStargateConfig.java":
                import re
                code=re.sub(r'("client\.(?:pegasus_stargate_back_lights_up|shiny_event_horizons)",\s*)true',r'\g<1>false',code)
            return code
        raw=lambda name:json.loads((ASSETS/f"sgjourney/stargate_variant/pegasus/{name}.json").read_text())
        before=defaults.stock(JAVA,ASSETS,"Pegasus")
        self.assertEqual(before,raw("pegasus_back_chevron"))
        self.assertEqual(defaults.wormhole(JAVA,before),before["shiny_wormhole"])
        with patch.object(defaults,"source",switched):
            after=defaults.stock(JAVA,ASSETS,"Pegasus")
            self.assertEqual(after,raw("pegasus"))
            self.assertEqual(defaults.wormhole(JAVA,after),after["wormhole"])
        self.assertEqual(defaults.wormhole(JAVA,{"wormhole":before["wormhole"]}),before["wormhole"])
