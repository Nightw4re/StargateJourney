from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import nbtlib

import stage_conduit_save as conduit


def saved(networks):
    return nbtlib.File({"data": nbtlib.Compound({"cables": nbtlib.Compound(networks)})})


class ConduitSaveConversion(unittest.TestCase):
    def test_read_compressed_nbt_keeps_signed_ids_and_output_positions(self):
        original = saved({
            "2147483647": nbtlib.Compound({"0": nbtlib.IntArray([5, -61, 42])}),
            "-2147483648": nbtlib.Compound({
                "0": nbtlib.IntArray([9, 10, -11]),
                "1": nbtlib.IntArray([-12, 13, 14]),
                "2": nbtlib.IntArray([9, 10, -11]),
            }),
        })
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sgjourney-conduits.dat"
            original.save(path, gzipped=True)
            rows, count = conduit.migrate(nbtlib.load(path))
        self.assertEqual(count, 2)
        self.assertEqual(rows.splitlines(), [conduit.HEADER,
                                            "-2147483648\t-12,13,14\t9,10,-11",
                                            "2147483647\t5,-61,42"])
        self.assertEqual(conduit.migrate(saved({})), (conduit.HEADER + "\n", 0))

    def test_rejects_invalid_original_records(self):
        good = nbtlib.Compound({"0": nbtlib.IntArray([1, 2, 3])})
        for network in ({"1": good, "01": good}, {"invalid": good}, {"2147483648": good},
                        {"1": nbtlib.Int(1)}, {"1": nbtlib.Compound({"0": nbtlib.IntArray([1, 2])})}):
            with self.subTest(network=network), self.assertRaises(ValueError):
                conduit.migrate(saved(network))

    def test_changed_java_coordinate_order_requires_review(self):
        java_source = conduit.source
        def changed(path):
            return java_source(path).replace("pos.getX(), pos.getY(), pos.getZ()",
                                             "pos.getZ(), pos.getY(), pos.getX()")
        with patch.object(conduit, "source", changed), self.assertRaisesRegex(ValueError, "serializeNBT"):
            conduit.migrate(saved({}))
