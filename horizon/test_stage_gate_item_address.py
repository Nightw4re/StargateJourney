"""Check the ID tooltip against the source rule and the real precompiled Horizon types."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import stage_gate_item_address as converter
from test_stage_engraving import ROOT, H, SDK, COMPILER


JAVA = ROOT / "src/main/java/net/povstalec/sgjourney"


class GateItemAddress(unittest.TestCase):
    def test_original_keys_punctuation_logic_and_settings_regenerate(self):
        source = converter.source
        def rebased(path):
            text = source(path)
            return (text.replace("|| CommonStargateConfig.always_display", "&& CommonStargateConfig.always_display")
                    .replace('"server.always_display_stargate_id", false', '"server.rebased_id", true')
                    .replace('"9_chevron_address"', '"new_gate_id"').replace('ADDRESS_DIVIDER = "-"', 'ADDRESS_DIVIDER = "/"'))
        with patch.object(converter, "source", rebased):
            generated, label = converter.generate(JAVA)
        self.assertIn("display && always", generated)
        self.assertIn('"rebased_id"', generated)
        self.assertIn('true);', generated)
        self.assertIn('"new_gate_id"', generated)
        self.assertIn('DIVIDER: &str = "/"', generated)
        self.assertEqual(label, "tooltip.sgjourney.9_chevron_address")

    @unittest.skipUnless(SDK and COMPILER.is_file(), "needs the pinned precompiled native API")
    def test_tooltip_adapter_against_pinned_types(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            shutil.copyfile(H/"native-dev/src/gate_item_address.rs", tmp/"gate_item_address.rs")
            src = tmp/"lib.rs"
            src.write_text("mod universe { pub fn gate_profile(_: &str) -> Option<()> {None} }\n" +
                           converter.generate(JAVA)[0], encoding="utf8")
            libs = [SDK/"api/deps", SDK/"api/host", SDK/"runtime/deps"]
            binary = tmp/"tooltip.exe"
            args = [COMPILER, "--edition=2024", "--test", "-Awarnings", "-C", "prefer-dynamic", "-o", binary]
            for directory in libs:
                args.extend(["-L", "dependency="+str(directory)])
            args.extend(["--extern", "mod_api="+str(libs[-1]/"mod_api.dll"), src])
            result = subprocess.run(args, cwd=tmp, capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stderr)
            env = dict(os.environ, PATH=os.pathsep.join([str(COMPILER.parent), *map(str,reversed(libs)), os.environ["PATH"]]))
            result = subprocess.run([binary], env=env, cwd=tmp, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
