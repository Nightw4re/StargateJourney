from pathlib import Path
import importlib.util
import json
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("audit-conversion.py")
SPEC = importlib.util.spec_from_file_location("audit_conversion", SCRIPT)
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


class BaselineAudit(unittest.TestCase):
    def test_absent_and_new_keys_still_require_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            baseline = root / "before.json"
            baseline.write_text(json.dumps({"reported_gaps": {"old": True, "expired": True}}))
            current = root / "after.json"
            current.write_text(json.dumps({"reported_gaps": {"old": True, "renamed": True}}))
            evidence = root / "review.md"
            evidence.write_text("| `old` | blocked | SDK hook unavailable |\n")
            result = audit.reconcile(baseline, current, [evidence])
            self.assertEqual(result["review_counts"], {"blocked": 1, "unreviewed": 1})
            self.assertEqual(result["new_current_keys"], ["renamed"])
            self.assertFalse(result["original_entries"]["expired"]["same_key_in_current_report"])

    def test_rejects_duplicates_and_unrecognized_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            baseline = root / "before.json"
            baseline.write_text(json.dumps({"reported_gaps": {"old": True}}))
            evidence = root / "review.md"
            evidence.write_text("| `old` | blocked | Missing hook |\n" * 2)
            with self.assertRaisesRegex(ValueError, "duplicate review"):
                audit.reconcile(baseline, baseline, [evidence])
            evidence.write_text("| `different` | ported | A staged asset |\n")
            with self.assertRaisesRegex(ValueError, "unknown original key"):
                audit.reconcile(baseline, baseline, [evidence])
