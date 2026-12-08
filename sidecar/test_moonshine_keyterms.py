"""Moonshine keyterm normalization for live preview bias."""
import unittest
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engines.moonshine_stream import _normalize_keyterms


class KeytermTests(unittest.TestCase):
    def test_comma_string(self):
        self.assertEqual(_normalize_keyterms("Yapper, Tea, "), ["Yapper", "Tea"])

    def test_list_dedupe_and_cap(self):
        terms = [f"term{i}" for i in range(40)] + ["term0", " TERM0 "]
        out = _normalize_keyterms(terms)
        self.assertEqual(len(out), 32)
        self.assertEqual(out[0], "term0")
        self.assertNotIn(" TERM0 ", out)

    def test_empty(self):
        self.assertEqual(_normalize_keyterms(None), [])
        self.assertEqual(_normalize_keyterms([]), [])


if __name__ == "__main__":
    unittest.main()
