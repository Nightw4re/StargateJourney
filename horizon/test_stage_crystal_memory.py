"""Test upstream drift and execute generated list operations without Horizon."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_crystal_memory import stage

ROOT = Path(__file__).resolve().parents[1]
JAVA = Path("src/main/java/net/povstalec/sgjourney")
ASSETS = Path("src/main/resources/assets/sgjourney/lang")


class CrystalMemory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)

    def inputs(self):
        project = self.temp / "project"
        relative = [
            "StargateJourney.java", "common/items/crystals/MemoryCrystalItem.java",
            "common/init/DataComponentInit.java", "common/config/CommonCrystalConfig.java", "common/config/SyncedConfig.java",
            "common/init/ItemInit.java", "common/sgjourney/TransporterID.java", "common/sgjourney/Address.java",
            "common/misc/Conversion.java", "common/sgjourney/TransporterConnection.java", "common/sgjourney/StargateConnection.java",
            "client/screens/crystal_computer/PocketCrystalComputerMainScreen.java",
            "client/screens/crystal_computer/PocketCrystalComputerEditScreen.java",
            "client/screens/crystal_computer/PocketCrystalComputerSaveScreen.java",
        ]
        inputs = [JAVA / p for p in relative]
        inputs += [p.relative_to(ROOT) for p in (ROOT / JAVA / "common/sgjourney/memory_entry").glob("*.java")]
        inputs += [ASSETS / "en_us.json", ASSETS / "cs_cz.json"]
        for file in inputs:
            (project / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / file, project / file)
        return project

    def test_new_type_order_key_and_capacity(self):
        project = self.inputs()
        registry = project / JAVA / "common/sgjourney/memory_entry/MemoryEntry.java"
        code = registry.read_text(encoding="utf-8")
        marker = "public static final Type<TextEntry> TEXT"
        code = code.replace(marker, 'public static final Type<TextEntry> ALIAS = register(Component.translatable("test.alias").withStyle(ChatFormatting.GRAY), TextEntry::new);\n' + marker)
        registry.write_text(code.replace('"time_stamp"', '"created_at"'), encoding="utf-8")
        config = project / JAVA / "common/config/CommonCrystalConfig.java"
        config.write_text(config.read_text(encoding="utf-8").replace('"server.memory_crystal_capacity", 10', '"server.memory_crystal_capacity", 17'), encoding="utf-8")
        dest = self.temp / "out"
        result = stage(project, dest)
        self.assertEqual(result["entryTypes"]["ALIAS"], 1)
        self.assertEqual(result["entryTypes"]["COORDINATES"], 5)
        self.assertEqual(result["defaultCapacities"]["sgjourney:memory_crystal"], 17)
        self.assertIn('TIME: &str = "created_at";', (dest / result["generatedModule"]).read_text())

    def test_history_labels_report_identity_instead_of_synthesizing_feedback(self):
        project = self.inputs()
        dest = self.temp / "out"
        report = stage(project, dest)
        self.assertEqual(report["result_display_classes"]["STARGATE_CONNECTION_RESULT"],
                         "net.povstalec.sgjourney.common.sgjourney.StargateConnection$Result")
        self.assertIn("TransporterConnection$CoordsResult",report["result_display_classes"]["TRANSPORTER_COORDS_CONNECTION_RESULT"])
        self.assertEqual(set(report["deferred_entry_displays"]), {
            "STARGATE_CONNECTION_RESULT", "TRANSPORTER_ID_CONNECTION_RESULT", "TRANSPORTER_COORDS_CONNECTION_RESULT",
        })
        target = project / JAVA / "common/sgjourney/TransporterConnection.java"
        code = target.read_text(encoding="utf-8")
        target.write_text(code.replace("public IDResult() {}", "public IDResult() {} public String toString() {return feedback.name();}"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"New TransporterConnection.IDResult.toString"):
            stage(project, dest)

    def test_clipboard_uses_the_original_snapshot_and_paste_mode(self):
        project = self.inputs()
        main = project / JAVA / "client/screens/crystal_computer/PocketCrystalComputerMainScreen.java"
        code = main.read_text(encoding="utf-8").replace("saveMemoryEntry(stack, copiedEntry, true)", "saveMemoryEntry(stack, copiedEntry, false)")
        main.write_text(code, encoding="utf-8")
        report = stage(project, self.temp)
        self.assertIn("PASTE_NEW_OVERWRITE: bool = false", (self.temp / report["generatedModule"]).read_text())
        main.write_text(code.replace("loadMemoryEntry(stack, index)", "loadMemoryEntry(stack, 0)"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "copyEntry"):
            stage(project, self.temp)

    def test_unsupported_eviction_change_stops_generation(self):
        project = self.inputs()
        crystal = project / JAVA / "common/items/crystals/MemoryCrystalItem.java"
        crystal.write_text(crystal.read_text(encoding="utf-8").replace("newList.remove(newList.size() - 1)", "newList.remove(2)"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "saveCompound"):
            stage(project, self.temp / "out")

    @unittest.skipUnless(shutil.which("rustc"), "standalone Rust compiler is unavailable")
    def test_generated_operations(self):
        result = stage(ROOT, self.temp)
        rust = (self.temp / result["generatedModule"]).with_name("memory_tests.rs")
        rust.write_text('''include!("crystal_memory_generated.rs");
#[test]
fn bounded_writes() {
    let mut data = vec![2, 1];
    assert!(!append(&mut data, 3, 2, false));
    assert_eq!(data, [2, 1]);
    assert!(append(&mut data, 3, 2, true));
    assert_eq!(data, [3, 2]);
    assert!(append(&mut data, 4, 3, false));
    assert_eq!(data, [4, 3, 2]);
}
#[test]
fn dhd_carries_only_the_displaced_oldest_entry() {
    let mut first = vec![4,3];
    let mut second = vec![2];
    let displaced = push_with_overflow(&mut first,5,2).unwrap();
    assert_eq!(displaced,3);
    assert_eq!(push_with_overflow(&mut second,displaced,2),None);
    assert_eq!(first,[5,4]);
    assert_eq!(second,[3,2]);
    assert_eq!(push_with_overflow(&mut second,6,2),Some(2));
}
#[test]
fn edits_preserve_order_and_do_not_modify_invalid_indices() {
    let mut data = vec![1, 2, 3];
    assert!(swap(&mut data, 2, 0));
    assert_eq!(data, [3, 2, 1]);
    assert!(!replace(&mut data, 3, 9));
    assert!(!swap(&mut data, 2, 2));
    assert!(replace(&mut data, 1, 9));
    assert!(!remove(&mut data, 3));
    assert!(remove(&mut data, 2));
    assert_eq!(data, [3, 9]);
}
''', encoding="utf-8")
        binary = self.temp / "memory_tests.exe"
        for command in (["rustc", "--test", "--edition=2021", "-A", "dead_code", str(rust), "-o", str(binary)],
                        [str(binary), "--test-threads=1"]):
            result = subprocess.run(command, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

