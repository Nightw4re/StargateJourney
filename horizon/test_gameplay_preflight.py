"""Check that gameplay verification reads only reports for the installed package."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
SHELL = (shutil.which("pwsh") or shutil.which("powershell")) if os.name == "nt" else None


@unittest.skipUnless(SHELL, "requires Windows PowerShell")
class GameplayPreflight(unittest.TestCase):
    def test_verified_selection_matches_and_stale_report_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            reports = root / "target/horizon-dev"
            reports.mkdir(parents=True)
            script = root / "test-gameplay.ps1"
            shutil.copyfile(HERE / script.name, script)
            version = "native-deadbeef-abc"
            (root / "instances.json").write_text(json.dumps({"instances": {
                "stargatejourney-dev": {"version": version}
            }}))
            coverage = reports / "conversion-coverage.installed.json"
            report = reports / "conversion-report.installed.json"
            coverage.write_text("{}")
            report.write_text('{"staged": true}')
            hashes = {kind + "_sha256": hashlib.sha256(path.read_bytes()).hexdigest().upper()
                      for kind, path in (("coverage", coverage), ("report", report))}
            (reports / "installed-package.json").write_text(json.dumps({"schema": 1, "version": version, **hashes}))
            (root / "check-native-metadata.py").write_text(
                "from pathlib import Path\n"
                "import sys\n"
                "assert Path(sys.argv[2]).name == 'conversion-coverage.installed.json'\n"
                "assert Path(sys.argv[4]).parent.parent.name == 'native-deadbeef-abc'\n"
                "print('verified fixture')\n"
            )
            # There is no game binary or native manifest in this fixture.
            command = [SHELL, "-NoProfile", "-NonInteractive", "-File", str(script),
                       "-Feature", "GeneratedGate", "-ValidateOnly", "-LauncherHome", str(root)]
            valid = subprocess.run(command, text=True, capture_output=True, timeout=15)
            self.assertEqual(valid.returncode, 0, valid.stderr)
            self.assertIn("verified fixture", valid.stdout)
            report.write_text('{"staged": false}')
            stale = subprocess.run(command, text=True, capture_output=True, timeout=15)
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn("reports do not match", stale.stderr)
            self.assertNotIn("verified fixture", stale.stdout)

