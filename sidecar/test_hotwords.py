"""Unit tests for sherpa dictionary hotword formatting."""
from __future__ import annotations

import unittest

from engines.sherpa_common import hotwords_comma, hotwords_slash, normalize_hotword_terms


class HotwordFormatTests(unittest.TestCase):
    def test_normalize_dedupes_and_strips(self) -> None:
        self.assertEqual(
            normalize_hotword_terms([" Yapper ", "yapper", "Tea", "bad:score"]),
            ["Yapper", "Tea"],
        )

    def test_slash_and_comma(self) -> None:
        terms = ["Yapper", "Tea Cup"]
        self.assertEqual(hotwords_slash(terms), "Yapper/Tea Cup")
        self.assertEqual(hotwords_comma(terms), "Yapper,Tea Cup")

    def test_cohere_set_hotwords(self) -> None:
        import engines.cohere_sherpa as co

        co.set_hotwords(["Yapper", "Tea"])
        self.assertEqual(co._HOTWORDS, "Yapper,Tea")
        co.set_hotwords([])
        self.assertEqual(co._HOTWORDS, "")


if __name__ == "__main__":
    unittest.main()
