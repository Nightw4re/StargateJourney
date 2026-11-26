from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import stage_ata

MAIN=Path(__file__).resolve().parents[1]/"src/main"
JAVA=MAIN/"java/net/povstalec/sgjourney"

class AncientGeneConversion(TestCase):
    def test_original_rules_and_creative_variants(self):
        with TemporaryDirectory() as folder:
            dst=Path(folder)
            result=stage_ata.stage(JAVA,MAIN/"resources",dst)
            self.assertEqual((result["gene_states"],result["therapies"],result["configured_name_lists"]),(5,2,4))
            text=(dst/"src/ata_generated.rs").read_text()
            self.assertIn('CREATIVE:&[&str]=&["prototype_ata", "ata"]',text)
            self.assertIn('ANCIENT=>3',text)

    def test_config_feedback_and_ability_rules_follow_upstream(self):
        read=stage_ata.source
        def changed(path):
            text=read(path)
            if path.name=="CommonGeneticConfig.java":
                return text.replace("50, 0, 100","43, 0, 100")
            if path.name=="StargateJourney.java":return text.replace('"Dev",','"FixturePlayer",')
            if path.name=="SyringeItem.java":return text.replace("chance <= probability","chance < probability")
            return text
        with TemporaryDirectory() as folder,patch.object(stage_ata,"source",changed):
            dst=Path(folder)
            stage_ata.stage(JAVA,MAIN/"resources",dst)
            text=(dst/"src/ata_generated.rs").read_text()
            self.assertIn('Some(43)',text)
            self.assertIn('("FixturePlayer","ancient")',text)
            self.assertIn('therapy(roll:i32,percent:i32)->bool{roll < percent}',text)

