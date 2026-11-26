from pathlib import Path
import re
import unittest
from stage_mesh import source
from stage_ata_commands import commands

JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"
class GeneCommands(unittest.TestCase):
    def inputs(self):
        common=JAVA/"common"
        return (source(common/"init/CommandInit.java"),source(JAVA/"StargateJourney.java"),
                dict(re.findall(r'(\w+)\("([^"]+)", (?:true|false)\)',source(common/"capabilities/AncientGene.java"))))

    def test_brigadier_path_holder_type_and_action_are_source_driven(self):
        code,registry,genes=self.inputs()
        entries=commands(code,registry,genes)
        self.assertEqual([row[0] for row in entries],["sgjourney gene <target:entity> "+a for a in ("add ancient","add inherited","add artificial","remove")])
        self.assertTrue(all(p==2 for _,_,_,p,_,_ in entries))
        self.assertEqual(entries[0][-1], "setAncientGene")
        changed=code.replace('String GENE = "gene"','String GENE = "gene_changed"').replace('cap.setGene(AncientGene.ATAGene.INHERITED);','cap.setGene(AncientGene.ATAGene.NONE);')
        row=commands(changed,registry,genes)[1]
        self.assertEqual(row[0],"sgjourney gene_changed <target:entity> add inherited")
        self.assertEqual(row[-2],genes["NONE"])

    def test_new_mutation_in_upstream_is_reported(self):
        code,registry,genes=self.inputs()
        with self.assertRaisesRegex(ValueError,"changed ATA command"):
            commands(code.replace("if(cap != null)","if(cap == null)"),registry,genes)
