"""Exercise the real launcher entry point from competing Windows shells."""
import os
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest


SHELL = (shutil.which("pwsh") or shutil.which("powershell")) if os.name == "nt" else None
RUN_DEV = Path(__file__).resolve().with_name("run-dev.ps1")


@unittest.skipUnless(SHELL, "requires Windows PowerShell and a shared Windows mutex")
class LauncherLockTests(unittest.TestCase):
    def test_busy_request_is_skipped_and_failure_releases_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "stargatejourney" / "src"
            source.mkdir(parents=True)
            package = source.parent
            build = {name: hashlib.sha256(name.encode()).hexdigest() for name in
                     ("Cargo.toml", "horizon-mod.toml", "src/lib.rs", "src/rules.rs")}
            data = "data/sgjourney/fixture.json"
            (package / data).parent.mkdir(parents=True)
            for name in (*build, data):
                (package / name).write_bytes(name.encode())
            coverage = {"schema": 1, "staged_build_files": build,
                        "staged_pack_files": {data: hashlib.sha256(data.encode()).hexdigest()},
                        "java2rust_modules": {"Rules.java": {"module": "rules.rs", "sha256": build["src/rules.rs"]}}}
            (root / "conversion-coverage.json").write_text(json.dumps(coverage), encoding="utf-8")
            (root / "conversion-report.json").write_text("{}", encoding="utf-8")
            driver = root / "driver.ps1"
            driver.write_text(r"""
param($BuildScript, $Prepared, $Run, [switch] $Hold, [switch] $Regular, [switch] $Existing)
$ErrorActionPreference = 'Stop'
$env:SGJ_LOCK_TEST_MARKER = Join-Path $Prepared $Run
$env:SGJ_LOCK_TEST_RELEASE = Join-Path $Prepared 'release'
$env:SGJ_LOCK_TEST_HOLD = [string]$Hold.IsPresent
function Get-Process {
    [CmdletBinding()]
    param([string[]] $Name)
    if ($Existing -and $Name -contains 'horizon-launcher') { [pscustomobject]@{ Id=1234 } }
}
function Start-Process {
    [CmdletBinding()]
    param($FilePath, $ArgumentList, [switch] $NoNewWindow, [switch] $Wait, [switch] $PassThru)
    New-Item -ItemType File -Path $env:SGJ_LOCK_TEST_MARKER | Out-Null
    if ($env:SGJ_LOCK_TEST_HOLD -eq 'True') {
        $deadline = [datetime]::UtcNow.AddSeconds(18)
        while (!(Test-Path -LiteralPath $env:SGJ_LOCK_TEST_RELEASE)) {
            if ([datetime]::UtcNow -ge $deadline) { throw 'Test launcher timed out' }
            Start-Sleep -Milliseconds 40
        }
    }
    [pscustomobject]@{ ExitCode=29 }
}
if ($Regular) { & $BuildScript -Launcher $PSCommandPath }
else { & $BuildScript -InstallPrepared $Prepared -Launcher $PSCommandPath }
""", encoding="utf-8")
            command = [SHELL, "-NoProfile", "-NonInteractive", "-File", str(driver), str(RUN_DEV), str(root)]
            first = subprocess.Popen([*command, "first", "-Hold"], stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True)
            try:
                deadline = time.monotonic() + 12
                while not (root / "first").is_file() and first.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue((root / "first").is_file(), "first invocation never reached its mock launcher")
                duplicate = subprocess.run([*command, "duplicate", "-Regular"], capture_output=True, text=True, timeout=10)
                self.assertNotEqual(duplicate.returncode, 0)
                self.assertIn("already holds the Horizon Launcher lock", duplicate.stderr)
                self.assertFalse((root / "duplicate").exists())
            finally:
                (root / "release").touch()
                output, _ = first.communicate(timeout=20)
            self.assertIn("launcher exit 29", output)
            existing = subprocess.run([*command, "existing", "-Existing"], capture_output=True, text=True, timeout=10)
            self.assertNotEqual(existing.returncode, 0)
            self.assertIn("Horizon Launcher is already running (PID 1234)", existing.stderr)
            self.assertFalse((root / "existing").exists())
            next_run = subprocess.run([*command, "next"], capture_output=True, text=True, timeout=10)
            self.assertIn("launcher exit 29", next_run.stderr)
            self.assertTrue((root / "next").is_file())

            (source / "rules.rs").write_text("stale", encoding="utf-8")
            stale = subprocess.run([*command, "stale"], capture_output=True, text=True, timeout=10)
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn("package changed", stale.stderr)
            self.assertFalse((root / "stale").exists())

