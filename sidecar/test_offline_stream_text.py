"""Unit tests for sherpa-onnx 2.x offline result extraction."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from engines.sherpa_common import offline_stream_text


class OfflineStreamTextTests(unittest.TestCase):
    def test_reads_result_text(self) -> None:
        stream = SimpleNamespace(result=SimpleNamespace(text="  hello world  "))
        self.assertEqual(offline_stream_text(stream), "hello world")

    def test_empty_when_missing_result(self) -> None:
        self.assertEqual(offline_stream_text(SimpleNamespace()), "")

    def test_string_result_fallback(self) -> None:
        stream = SimpleNamespace(result="plain")
        self.assertEqual(offline_stream_text(stream), "plain")

    def _mock_offline_recognizer(self) -> tuple[MagicMock, MagicMock]:
        stream = MagicMock()
        stream.result = SimpleNamespace(text="ok")
        recognizer = MagicMock()
        recognizer.create_stream.return_value = stream
        # Ensure we never call the removed OfflineRecognizer.get_result API.
        del recognizer.get_result
        return recognizer, stream

    def test_cohere_transcribe_uses_stream_result(self) -> None:
        import engines.cohere_sherpa as co

        recognizer, stream = self._mock_offline_recognizer()
        prev = co._RECOGNIZER
        prev_lang = co._LANGUAGE
        co._RECOGNIZER = recognizer
        co._LANGUAGE = "en"
        try:
            text, conf = co.transcribe_pcm_i16(b"\x00\x00" * 160, 16000)
        finally:
            co._RECOGNIZER = prev
            co._LANGUAGE = prev_lang
        self.assertEqual(text, "ok")
        self.assertGreater(conf, 0)
        stream.accept_waveform.assert_called_once()
        recognizer.decode_stream.assert_called_once_with(stream)

    def test_parakeet_transcribe_uses_stream_result(self) -> None:
        import engines.parakeet_sherpa as pk

        recognizer, stream = self._mock_offline_recognizer()
        prev = pk._RECOGNIZER
        pk._RECOGNIZER = recognizer
        try:
            text, conf = pk.transcribe_pcm_i16(b"\x00\x00" * 160, 16000)
        finally:
            pk._RECOGNIZER = prev
        self.assertEqual(text, "ok")
        self.assertGreater(conf, 0)
        stream.accept_waveform.assert_called_once()
        recognizer.decode_stream.assert_called_once_with(stream)


if __name__ == "__main__":
    unittest.main()
