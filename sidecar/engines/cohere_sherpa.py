"""Offline Cohere Transcribe inference via sherpa-onnx (CPU or CUDA)."""
from __future__ import annotations

from typing import Any

import numpy as np

from .sherpa_common import (
    cohere_paths,
    ensure_sherpa_tarball,
    hotwords_comma,
    normalize_cohere_model_id,
    offline_stream_text,
    onnx_provider,
)

_RECOGNIZER: Any = None
_MODEL_ID = ""
_LANGUAGE = "en"
_HOTWORDS = ""


def available() -> bool:
    try:
        import sherpa_onnx

        return hasattr(sherpa_onnx.OfflineRecognizer, "from_cohere_transcribe")
    except ImportError:
        return False


def set_hotwords(terms: object) -> None:
    """Best-effort dictionary bias. Cohere has no official custom vocabulary API."""
    global _HOTWORDS
    _HOTWORDS = hotwords_comma(terms) or ""


def load(model_id: str, device: str, model_dir: str | None, language: str = "en") -> None:
    global _RECOGNIZER, _MODEL_ID, _LANGUAGE
    import sherpa_onnx

    mid = normalize_cohere_model_id(model_id)
    root = ensure_sherpa_tarball(mid, model_dir)
    enc, dec, tok = cohere_paths(root)
    provider = onnx_provider(device)
    lang = (language or "en").strip().lower() or "en"
    _RECOGNIZER = sherpa_onnx.OfflineRecognizer.from_cohere_transcribe(
        encoder=enc,
        decoder=dec,
        tokens=tok,
        num_threads=2,
        language=lang,
        use_punct=True,
        use_itn=True,
        decoding_method="greedy_search",
        provider=provider,
    )
    _MODEL_ID = mid
    _LANGUAGE = lang


def unload() -> None:
    global _RECOGNIZER, _MODEL_ID, _LANGUAGE, _HOTWORDS
    _RECOGNIZER = None
    _MODEL_ID = ""
    _LANGUAGE = "en"
    _HOTWORDS = ""


def is_loaded() -> bool:
    return _RECOGNIZER is not None


def model_id() -> str:
    return _MODEL_ID


def language() -> str:
    return _LANGUAGE


def _prepare_stream() -> Any:
    stream = _RECOGNIZER.create_stream()
    try:
        stream.set_option("language", _LANGUAGE)
    except Exception:
        pass
    if _HOTWORDS:
        # Official Cohere models do not document custom vocab; sherpa may ignore this.
        try:
            stream.set_option("hotwords", _HOTWORDS)
        except Exception:
            pass
    return stream


def transcribe_pcm_i16(pcm: bytes, sample_rate: int) -> tuple[str, float]:
    if _RECOGNIZER is None:
        return "", 0.0
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    stream = _prepare_stream()
    stream.accept_waveform(sample_rate, samples)
    _RECOGNIZER.decode_stream(stream)
    text = offline_stream_text(stream)
    duration = len(samples) / max(sample_rate, 1)
    return text, 0.01 if duration <= 0 else 0.05


def _read_audio_f32(path: str) -> tuple[Any, int]:
    import av

    container = av.open(path)
    stream = container.streams.audio[0]
    chunks: list[np.ndarray] = []
    sr = stream.sample_rate or 16000
    for frame in container.decode(audio=0):
        arr = frame.to_ndarray()
        if arr.ndim > 1:
            arr = arr.mean(axis=0)
        chunks.append(
            arr.astype(np.float32) / 32768.0 if arr.dtype == np.int16 else arr.astype(np.float32)
        )
    if not chunks:
        return np.zeros(0, dtype=np.float32), sr
    return np.concatenate(chunks), sr


def transcribe_file(path: str) -> str:
    if _RECOGNIZER is None:
        raise RuntimeError("Cohere Transcribe model not loaded")
    samples, sr = _read_audio_f32(path)
    stream = _prepare_stream()
    stream.accept_waveform(sr, samples)
    _RECOGNIZER.decode_stream(stream)
    return offline_stream_text(stream)
