"""Check the chunk policy baked into the native DHD against original Java changes."""
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("stage_milky_way", HERE / "stage-milky-way.py")
converter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(converter)
JAVA = HERE.parent / "src/main/java/net/povstalec/sgjourney"


class GateChunkLoading(unittest.TestCase):
    def test_connected_chunk_config_and_lifecycle(self):
        read = converter.source
        self.assertIn("FORCE_CONNECTED_CHUNKS: bool = true;", converter.gate_chunk_policy(JAVA))

        def disabled(path):
            return read(path).replace('"server.stargate_loads_chunk_when_connected", true',
                                      '"server.stargate_loads_chunk_when_connected", false')

        with patch.object(converter, "source", disabled):
            self.assertIn("FORCE_CONNECTED_CHUNKS: bool = false;", converter.gate_chunk_policy(JAVA))

        def inverted(path):
            return read(path).replace("if(connectionState != StargateConnection.State.IDLE)",
                                      "if(connectionState == StargateConnection.State.IDLE)")

        with patch.object(converter, "source", inverted), self.assertRaisesRegex(ValueError, "lifecycle"):
            converter.gate_chunk_policy(JAVA)

