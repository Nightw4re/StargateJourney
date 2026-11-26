import tempfile
import unittest
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import stage_java_connection_runtime as migration

COMMON = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common"


class JavaGateRecovery(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustc"), "requires the standalone Rust compiler")
    def test_opening_clock_matches_java_travel_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            migration.stage(COMMON, root)
            harness = root / "opening.rs"
            harness.write_text(r'''
struct ConnectionRules;
impl ConnectionRules {
    const SYSTEM_WIDE: i32 = 0;
    const INTERSTELLAR: i32 = 1;
    const INTERGALACTIC: i32 = 2;
}
include!("java_connection_fields.rs");
fn main() {
    assert_eq!(java_visible_open_time(true, 34, 107), 34);
    assert_eq!(java_visible_open_time(false, 34, 107), 107);
    let drawing = recover_opening(500, 27, 108, true).unwrap();
    assert_eq!((drawing.started, drawing.kawoosh_started, drawing.established, drawing.travel_after),
               (473, 581, 621, 621));
    let mid_kawoosh = recover_opening(500, 115, 108, true).unwrap();
    assert_eq!((mid_kawoosh.kawoosh_started, mid_kawoosh.established), (493, 533));
    assert_eq!(recover_opening(500, 148, 108, true).unwrap().established, 500);
    assert!(recover_opening(500, 149, 108, true).is_none());
    let fast = recover_opening(500, 9, 36, false).unwrap();
    assert_eq!((fast.established, fast.travel_after), (567, 491));
    let seven=[1,2,3,4,5,6,0];
    assert!(valid_completed_prefix(&seven[..4],&seven,72,108));
    assert!(!valid_completed_prefix(&seven[..3],&seven,72,108));
    assert!(!valid_completed_prefix(&[1,3,2,4],&seven,72,108));
    assert!(!valid_completed_prefix(&seven[..4],&seven,108,108));
    assert_eq!(completed_prefix_length(8,72,108),Some(5));
    assert_eq!(completed_prefix_length(9,72,108),Some(6));
    assert_eq!(transferred_address(7, true), TransferredAddress::CommonGalaxy);
    assert_eq!(transferred_address(8, true), TransferredAddress::Extragalactic);
    assert_eq!(transferred_address(7, false), TransferredAddress::Unique);
    assert!(matches_incoming_prefix(&[15, 9], &[15, 9, 31, 10, 2, 20, 0]));
    assert!(!matches_incoming_prefix(&[15, 7], &[15, 9, 31, 10, 2, 20, 0]));
}
''', encoding="utf-8")
            binary = root / "opening-test.exe"
            subprocess.run(["rustc", "--edition=2024", "-A", "dead_code", str(harness), "-o", str(binary)],
                           check=True, capture_output=True, text=True, timeout=30)
            subprocess.run([str(binary)], check=True, capture_output=True, text=True, timeout=15)

    def test_changed_original_open_clock_is_regenerated(self):
        read = migration.source
        with tempfile.TemporaryDirectory() as tmp, patch.object(migration, "source", lambda path:
            read(path).replace("doKawoosh() ? this.openTime : this.connectionTime",
                               "doKawoosh() ? this.connectionTime : this.openTime")):
            folder = Path(tmp)
            migration.stage(COMMON, folder)
            self.assertIn("if do_kawoosh { connection } else { open }",
                          (folder / "java_connection_fields.rs").read_text())

    def test_changed_uuid_allocation_requires_an_explicit_adapter_update(self):
        read = migration.source
        with tempfile.TemporaryDirectory() as tmp, patch.object(migration, "source", lambda path:
            read(path).replace("UUID.randomUUID(), connectionType", "network.nextId(), connectionType")):
            with self.assertRaisesRegex(ValueError, "connection UUID allocation"):
                migration.stage(COMMON, Path(tmp))

    def test_kawoosh_duration_is_regenerated_and_changed_phase_guard_is_detected(self):
        read = migration.source

        def lengthened(path):
            value = read(path)
            if path.name == "SGJourneyStargate.java":
                return value.replace("KAWOOSH_TICKS = 40", "KAWOOSH_TICKS = 57")
            return value

        with tempfile.TemporaryDirectory() as tmp, patch.object(migration, "source", lengthened):
            folder = Path(tmp)
            migration.stage(COMMON, folder)
            self.assertIn("JAVA_KAWOOSH_DURATION: i64 = 57;", (folder / "java_connection_fields.rs").read_text())
        with tempfile.TemporaryDirectory() as tmp, patch.object(migration, "source", lambda path:
            read(path).replace("return elapsedTicks >= openingTicks;", "return elapsedTicks > openingTicks;")):
            with self.assertRaisesRegex(ValueError, "Java established boundary"):
                migration.stage(COMMON, Path(tmp))

    def test_new_original_saved_field_and_incoming_discriminant_are_used(self):
        read = migration.source
        def changed(path):
            text = read(path)
            if path.name == "AbstractStargateEntity.java":
                return text.replace('CONNECTION_ID = "connection_id"', 'CONNECTION_ID = "link_key"')
            if path.name == "StargateConnection.java":
                return text.replace("case -1 -> INCOMING_CONNECTION;", "case -7 -> INCOMING_CONNECTION;")
            return text
        with tempfile.TemporaryDirectory() as tmp,patch.object(migration,"source",changed):
            migration.stage(COMMON,Path(tmp))
            text=(Path(tmp)/"java_connection_fields.rs").read_text()
        self.assertIn('CONNECTION_ID:&str="link_key"',text)
        self.assertIn("INCOMING:i8=-7",text)
        self.assertIn('("INTERGALACTIC",ConnectionRules::INTERGALACTIC)',text)

    def test_gzipped_original_save_exports_matching_marker_timers_and_direction_fields(self):
        import nbtlib
        from stage_gate_connection_save import migrate
        from test_stage_gate_connection_save import LINK, save
        world = save()
        del world["data"]["connections"][LINK]["dialed_stargates"][1]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            original = folder / "sgjourney-stargate_network.dat"
            world.save(original, gzipped=True)
            payload, report = migrate(nbtlib.load(original))
            migration.stage(COMMON, folder)
            schema = (folder / "java_connection_fields.rs").read_text()
        marker, row = payload.splitlines()
        self.assertEqual(report["connections"], 1)
        self.assertIn(f'const IMPORT_FORMAT:&str="{marker}";', schema)
        self.assertIn('const OUTGOING:i8=1;', schema)
        self.assertIn('const INCOMING:i8=-1;', schema)
        self.assertEqual(row.split("\t"), [LINK, "INTERSTELLAR", "-1-2-3-4-5-6-7-8-0-",
            "-8-7-6-5-4-3-2-1-0-", "true", "107", "34", "11", "false"])

    def test_changed_uuid_reader_flags_physical_migration_contract(self):
        read=migration.source
        with tempfile.TemporaryDirectory() as tmp,patch.object(migration,"source",lambda p:read(p).replace("UUID.fromString(tag.getString(CONNECTION_ID))","other.id()")):
            with self.assertRaisesRegex(ValueError,"connection token"):
                migration.stage(COMMON,Path(tmp))

    def test_export_preserves_all_recipients_for_the_runtime_import(self):
        import nbtlib
        from stage_gate_connection_save import migrate
        from test_stage_gate_connection_save import LINK, save

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            original = folder / "sgjourney-stargate_network.dat"
            save().save(original, gzipped=True)
            payload, report = migrate(nbtlib.load(original))
            migration.stage(COMMON, folder)
            schema = (folder / "java_connection_fields.rs").read_text()
        marker, row = payload.splitlines()
        uuid, _, _, receivers, *_ = row.split("\t")
        self.assertEqual(uuid, LINK)
        self.assertEqual(report["connections"], 1)
        self.assertIn(f'const IMPORT_FORMAT:&str="{marker}";', schema)
        self.assertEqual(receivers.split(";"), ["-8-7-6-5-4-3-2-1-0-", "-2-3-4-5-6-7-8-9-0-"])

