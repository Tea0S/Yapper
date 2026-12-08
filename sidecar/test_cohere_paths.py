"""Cohere model path helpers and availability."""
import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engines import cohere_sherpa
from engines.sherpa_common import cohere_paths, normalize_cohere_model_id


class CohereHelperTests(unittest.TestCase):
    def test_default_model_id(self):
        self.assertTrue(normalize_cohere_model_id("").startswith("sherpa-onnx-cohere"))
        self.assertEqual(
            normalize_cohere_model_id("sherpa-onnx-cohere-transcribe-14-lang-int8-2026-04-01"),
            "sherpa-onnx-cohere-transcribe-14-lang-int8-2026-04-01",
        )

    def test_cohere_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "encoder.int8.onnx").write_text("x")
            (root / "decoder.int8.onnx").write_text("y")
            (root / "tokens.txt").write_text("t")
            enc, dec, tok = cohere_paths(root)
            self.assertTrue(enc.endswith("encoder.int8.onnx"))
            self.assertTrue(dec.endswith("decoder.int8.onnx"))
            self.assertTrue(tok.endswith("tokens.txt"))

    def test_available_when_api_present(self):
        with patch.dict("sys.modules", {"sherpa_onnx": object()}):
            # Force re-import path through available()'s import
            pass
        # With real sherpa-onnx 2.0+ installed in this environment:
        self.assertTrue(cohere_sherpa.available())


if __name__ == "__main__":
    unittest.main()
