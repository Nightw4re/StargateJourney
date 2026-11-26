import unittest
from unittest.mock import patch
import stage_stop_motion as converter
from test_stage_engraving import ROOT

JAVA=ROOT/"src/main/java/net/povstalec/sgjourney"

class StopMotion(unittest.TestCase):
    def test_source_parameters_distinguish_physical_glyphs_and_keypad_symbols(self):
        self.assertIn("count:48,max_slot:35,pegasus:true,wait:0",converter.profile(JAVA,"Pegasus"))
        self.assertIn("count:42,max_slot:41,pegasus:false,wait:10",converter.profile(JAVA,"Andromeda"))

    def test_rebase_changing_center_behavior_requires_a_converter_change(self):
        original=converter.source
        def changed(path):
            java=original(path)
            if path.name=="StopMotionStargateEntity.java":
                java=java.replace("addressBuffer.getLength() == 1 &&", "addressBuffer.getLength() == 2 &&")
            return java
        with patch.object(converter,"source",changed),self.assertRaisesRegex(ValueError,"center button"):
            converter.profile(JAVA,"Pegasus")
