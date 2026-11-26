"""Test connection SavedData using the original writer fields and reader contract."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import nbtlib

from stage_gate_connection_save import FORMAT, JAVA, migrate, opening_timings, source_layout


LINK = "60a48a84-25c9-44c3-943a-b59367d447f6"


def save():
    def gate(symbols):
        return nbtlib.Compound({"address": nbtlib.IntArray(symbols)})

    connection = nbtlib.Compound({
        "dialing_stargate": gate([1, 2, 3, 4, 5, 6, 7, 8, 0]),
        "dialed_stargates": nbtlib.List[nbtlib.Compound]([
            gate([8, 7, 6, 5, 4, 3, 2, 1]),
            gate([2, 3, 4, 5, 6, 7, 8, 9, 0]),
        ]),
        "connection_type": nbtlib.String("INTERSTELLAR"),
        "used": nbtlib.Byte(1),
        "connection_time": nbtlib.Int(107),
        "open_time": nbtlib.Int(34),
        "time_since_last_traveler": nbtlib.Int(11),
        "do_kawoosh": nbtlib.Byte(0),
    })
    return nbtlib.File({"data": nbtlib.Compound({"connections": nbtlib.Compound({LINK: connection})})})


class GateConnectionSave(unittest.TestCase):
    def test_preserves_order_and_reads_the_effective_original_timers(self):
        payload, report = migrate(save())
        self.assertEqual(payload, f"{FORMAT}\n{LINK}\tINTERSTELLAR\t-1-2-3-4-5-6-7-8-0-"
                         "\t-8-7-6-5-4-3-2-1-0-;-2-3-4-5-6-7-8-9-0-\ttrue\t107\t34\t11\tfalse\n")
        self.assertEqual(report, {"connections": 1, "ignored_connections": {}})

    def test_changed_java_reader_and_saved_key_follow_constructor(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for path in ("data/StargateNetwork.java", "sgjourney/StargateConnection.java",
                         "sgjourney/Address.java", "sgjourney/AddressRules.java"):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(JAVA / path, target)
            source = root / "sgjourney/StargateConnection.java"
            java = source.read_text()
            java = java.replace('"open_time"', '"wormhole_open_time"')
            java = java.replace("used, openTime, connectionTime, timeSinceLastTraveler, doKawoosh);",
                                "used, connectionTime, openTime, timeSinceLastTraveler, doKawoosh);")
            source.write_text(java)
            self.assertEqual(source_layout(root)[4], {"connectionTime": "wormhole_open_time",
                                                      "openTime": "connection_time",
                                                      "timeSinceLastTraveler": "time_since_last_traveler"})

    def test_invalid_record_does_not_discard_a_valid_connection(self):
        saved = save()
        saved["data"]["connections"]["not-a-uuid"] = nbtlib.Compound()
        rows, report = migrate(saved)
        self.assertIn(LINK, rows)
        self.assertIn("not-a-uuid", report["ignored_connections"])
        self.assertEqual(report["connections"], 1)

    def test_command_reads_a_gzipped_save(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / "network.dat"
            output = root / "java-connections.tsv"
            save().save(original, gzipped=True)
            script = Path(__file__).with_name("stage_gate_connection_save.py")
            subprocess.run([sys.executable, "-B", str(script), str(original), str(output)],
                           check=True, capture_output=True)
            self.assertEqual(output.read_text(), migrate(save())[0])

    def test_export_with_original_server_config_preserves_custom_chevron_speed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / "sgjourney-common.toml"
            config.write_text('[server]\n"milky_way_chevron_lock_speed" = "FAST"\n', encoding="utf-8")
            timings = opening_timings(config)
            self.assertEqual(timings["sgjourney:milky_way_stargate"], 36)
            self.assertEqual(timings["sgjourney:pegasus_stargate"], 72)
            self.assertEqual(len(timings), 6)
            original = root / "network.dat"
            output = root / "java-connections.tsv"
            save().save(original, gzipped=True)
            script = Path(__file__).with_name("stage_gate_connection_save.py")
            subprocess.run([sys.executable, "-B", str(script), str(original), str(output),
                            "--server-config", str(config)], check=True, capture_output=True, timeout=30)
            self.assertIn("opening-delay\tsgjourney:milky_way_stargate\t36", output.read_text().splitlines())
            config.write_text('[server]\n"milky_way_chevron_lock_speed" = "MISSING"\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unknown original chevron speed"):
                opening_timings(config)

