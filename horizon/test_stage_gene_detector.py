from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import stage_gene_detector

RESOURCES=Path(__file__).resolve().parents[1]/"src/main/resources"

class GeneDetectorConversionTests(unittest.TestCase):
    def test_source_redstone_and_pulse(self):
        with tempfile.TemporaryDirectory() as tmp:
            report=stage_gene_detector.stage(RESOURCES,Path(tmp))
            self.assertEqual(report["analogueOutput"],{"0":0,"1":9,"2":12,"3":15})
            self.assertEqual((report["pulseTicks"],report["radiusPerSignal"]),(20,2))

    def test_upstream_comparator_change(self):
        read=stage_gene_detector.source
        def source(path):
            return read(path).replace("INHERITED_GENE = 12;","INHERITED_GENE = 11;")
        with patch.object(stage_gene_detector,"source",source),tempfile.TemporaryDirectory() as tmp:
            report=stage_gene_detector.stage(RESOURCES,Path(tmp))
            self.assertEqual(report["analogueOutput"]["2"],11)

