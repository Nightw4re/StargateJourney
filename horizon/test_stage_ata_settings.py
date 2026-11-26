from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

import stage_ata_settings as stage

JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"

class GeneSettings(unittest.TestCase):
    def test_full_source_registration_and_order(self):
        nums,chance,therapies,groups=stage.schema(JAVA)
        self.assertEqual((len(nums),len(chance),len(therapies),len(groups)),(5,3,2,4))
        self.assertEqual([g for _,g,_ in groups],["ancient","inherited","artificial","none"])
        self.assertIn("Dev",groups[0][2])
        self.assertEqual(nums[therapies["prototype_ata"]],("Number",50,0,100))

    def test_empty_list_and_rates_import_without_injecting_default_groups(self):
        with TemporaryDirectory() as folder:
            p=Path(folder); src=p/"original.toml"; dst=p/"ata.json"
            src.write_text('[server]\nancient_players=[]\ninherited_ancient_gene_players=["Dev", "123-456"]\nata_gene_therapy_success_rate=0\n')
            stage.import_config(JAVA,src,dst)
            self.assertEqual(json.loads(dst.read_text()),dict(ancient_players=[],inherited_ancient_gene_players=["Dev","123-456"],ata_gene_therapy_success_rate=0))
            with self.assertRaises(FileExistsError):stage.import_config(JAVA,src,dst)
            for row in ['ancient_players=[3]','ata_gene_therapy_success_rate=101','player_ata_gene_inheritance_chance=true']:
                src.write_text("[server]\n"+row)
                with self.assertRaises(ValueError):stage.import_config(JAVA,src,p/"bad.json")

    def test_source_rebase_changes_which_list_gets_priority(self):
        get=stage.source
        def swapped(path):
            text=get(path)
            if path.name=="ForgeEvents.java":
                text=text.replace("ancient_players.get()","swap_temp.get()").replace("inherited_ancient_gene_players.get()","ancient_players.get()").replace("swap_temp.get()","inherited_ancient_gene_players.get()")
            return text
        with patch.object(stage,"source",swapped):
            _,_,_,groups=stage.schema(JAVA)
            self.assertEqual(groups[0][:2],("inherited_ancient_gene_players","ancient"))
