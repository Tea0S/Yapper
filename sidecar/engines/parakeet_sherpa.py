"""Offline Parakeet inference via sherpa-onnx (CPU or CUDA)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from .sherpa_common import (
    ensure_sherpa_tarball,
    hotwords_slash,
    normalize_parakeet_model_id,
    offline_stream_text,
    onnx_provider,
    transducer_paths,
)

_RECOGNIZER: Any = None
_MODEL_ID = ""
_HOTWORDS: str | None = None
_MODEL_ROOT: Path | None = None
_DEVICE = "cpu"


def available() -> bool:
    try:
        import sherpa_onnx  # noqa: F401

        return True
    except ImportError:
        return False


def set_hotwords(terms: object) -> None:
    """Apply dictionary terms as transducer hotwords when the model supports them."""
    global _HOTWORDS, _RECOGNIZER
    nxt = hotwords_slash(terms)
    if nxt == _HOTWORDS:
        return
    _HOTWORDS = nxt
    # Rebuild recognizer so decoding_method / hotwords_file stay in sync.
    if _RECOGNIZER is not None and _MODEL_ROOT is not None and _MODEL_ID:
        _build_recognizer(_MODEL_ROOT, _DEVICE)


def _bpe_vocab_path(model_root: Path) -> str:
    for name in ("bpe.vocab", "tokens.vocab"):
        p = model_root / name
        if p.is_file():
            return str(p)
    return ""


def _build_recognizer(model_root: Path, device: str) -> None:
    global _RECOGNIZER
    import sherpa_onnx

    enc, dec, join, tok = transducer_paths(model_root)
    provider = onnx_provider(device)
    bpe = _bpe_vocab_path(model_root)
    use_hotwords = bool(_HOTWORDS and bpe)
    kwargs: dict[str, Any] = dict(
        tokens=tok,
        encoder=enc,
        decoder=dec,
        joiner=join,
        num_threads=2,
        sample_rate=16000,
        feature_dim=80,
        decoding_method="modified_beam_search" if use_hotwords else "greedy_search",
        provider=provider,
    )
    if use_hotwords:
        kwargs["modeling_unit"] = "bpe"
        kwargs["bpe_vocab"] = bpe
        kwargs["hotwords_score"] = 1.5
    _RECOGNIZER = sherpa_onnx.OfflineRecognizer.from_transducer(**kwargs)


def load(model_id: str, device: str, model_dir: str | None) -> None:
    global _RECOGNIZER, _MODEL_ID, _MODEL_ROOT, _DEVICE
    mid = normalize_parakeet_model_id(model_id)
    root = ensure_sherpa_tarball(mid, model_dir)
    _MODEL_ROOT = root
    _MODEL_ID = mid
    _DEVICE = device
    _build_recognizer(root, device)


def unload() -> None:
    global _RECOGNIZER, _MODEL_ID, _HOTWORDS, _MODEL_ROOT, _DEVICE
    _RECOGNIZER = None
    _MODEL_ID = ""
    _HOTWORDS = None
    _MODEL_ROOT = None
    _DEVICE = "cpu"


def is_loaded() -> bool:
    return _RECOGNIZER is not None


def model_id() -> str:
    return _MODEL_ID


def _create_stream() -> Any:
    if _HOTWORDS and _bpe_vocab_path(_MODEL_ROOT or Path()):
        try:
            return _RECOGNIZER.create_stream(hotwords=_HOTWORDS)
        except Exception:
            pass
    return _RECOGNIZER.create_stream()


def transcribe_pcm_i16(pcm: bytes, sample_rate: int) -> tuple[str, float]:
    if _RECOGNIZER is None:
        return "", 0.0
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    stream = _create_stream()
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
        chunks.append(arr.astype(np.float32) / 32768.0 if arr.dtype == np.int16 else arr.astype(np.float32))
    if not chunks:
        return np.zeros(0, dtype=np.float32), sr
    return np.concatenate(chunks), sr


def transcribe_file(path: str) -> str:
    if _RECOGNIZER is None:
        raise RuntimeError("Parakeet model not loaded")
    samples, sr = _read_audio_f32(path)
    stream = _create_stream()
    stream.accept_waveform(sr, samples)
    _RECOGNIZER.decode_stream(stream)
    return offline_stream_text(stream)
