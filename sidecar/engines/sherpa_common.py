"""Shared helpers for sherpa-onnx model download and ONNX Runtime provider selection."""
from __future__ import annotations

from .progress import report

import shutil
import tarfile
import urllib.request
from pathlib import Path

SHERPA_RELEASE_BASE = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models"
)
SHERPA_PUNCT_RELEASE_BASE = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/punctuation-models"
)

# Legacy NeMo HF IDs stored in older Yapper settings.
LEGACY_PARAKEET_IDS: dict[str, str] = {
    "nvidia/parakeet-tdt-0.6b-v3": "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
    "nvidia/parakeet-tdt-0.6b-v2": "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8",
}

DEFAULT_COHERE_MODEL = "sherpa-onnx-cohere-transcribe-14-lang-int8-2026-04-01"


def normalize_parakeet_model_id(model_id: str) -> str:
    m = (model_id or "").strip()
    return LEGACY_PARAKEET_IDS.get(m, m)


def normalize_cohere_model_id(model_id: str) -> str:
    m = (model_id or "").strip()
    return m or DEFAULT_COHERE_MODEL


def onnx_provider(device: str) -> str:
    if device == "cuda":
        try:
            import sherpa_onnx  # noqa: F401

            return "cuda"
        except Exception:
            pass
    return "cpu"


def ensure_sherpa_tarball(model_id: str, model_dir: str | None) -> Path:
    """Download and extract a sherpa-onnx ASR release tarball if missing."""
    if not model_dir:
        raise RuntimeError("model_dir is required for sherpa-onnx models")
    root = Path(model_dir) / "sherpa"
    root.mkdir(parents=True, exist_ok=True)
    dest = root / model_id
    if (dest / "tokens.txt").is_file() and (
        (dest / "encoder.int8.onnx").is_file()
        or (dest / "encoder.onnx").is_file()
    ):
        return dest

    archive = root / f"{model_id}.tar.bz2"
    url = f"{SHERPA_RELEASE_BASE}/{model_id}.tar.bz2"
    _download_and_extract(url, archive, dest, root)
    return dest


def ensure_punct_tarball(model_id: str, model_dir: str | None) -> Path:
    """Download and extract a sherpa-onnx punctuation model tarball if missing."""
    if not model_dir:
        raise RuntimeError("model_dir is required for sherpa-onnx punctuation models")
    root = Path(model_dir) / "sherpa"
    root.mkdir(parents=True, exist_ok=True)
    dest = root / model_id
    if (dest / "bpe.vocab").is_file() and (
        (dest / "model.int8.onnx").is_file() or (dest / "model.onnx").is_file()
    ):
        return dest

    archive = root / f"{model_id}.tar.bz2"
    url = f"{SHERPA_PUNCT_RELEASE_BASE}/{model_id}.tar.bz2"
    _download_and_extract(url, archive, dest, root)
    return dest


def _download_and_extract(url: str, archive: Path, dest: Path, root: Path) -> None:
    if not archive.is_file():
        report("downloading", "Downloading speech model. The first download can take several minutes.")
        tmp = archive.with_suffix(".part")
        req = urllib.request.Request(url, headers={"User-Agent": "yapper-sidecar/1.0"})
        with urllib.request.urlopen(req, timeout=600) as resp, open(tmp, "wb") as out:
            shutil.copyfileobj(resp, out)
        tmp.replace(archive)

    report("loading", "Unpacking speech model and preparing recognition...")
    extract_root = root / "_extract"
    if extract_root.is_dir():
        shutil.rmtree(extract_root, ignore_errors=True)
    extract_root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:bz2") as tf:
        tf.extractall(extract_root)
    candidates = [p for p in extract_root.iterdir() if p.is_dir()]
    if not candidates:
        raise RuntimeError(f"Empty sherpa archive from {url}")
    src = candidates[0]
    if dest.is_dir():
        shutil.rmtree(dest, ignore_errors=True)
    shutil.move(str(src), str(dest))
    shutil.rmtree(extract_root, ignore_errors=True)


def transducer_paths(model_root: Path) -> tuple[str, str, str, str]:
    enc = model_root / "encoder.int8.onnx"
    if not enc.is_file():
        enc = model_root / "encoder.onnx"
    dec = model_root / "decoder.int8.onnx"
    if not dec.is_file():
        dec = model_root / "decoder.onnx"
    join = model_root / "joiner.int8.onnx"
    if not join.is_file():
        join = model_root / "joiner.onnx"
    tok = model_root / "tokens.txt"
    for p in (enc, dec, join, tok):
        if not p.is_file():
            raise RuntimeError(f"Missing sherpa model file: {p}")
    return str(enc), str(dec), str(join), str(tok)


def cohere_paths(model_root: Path) -> tuple[str, str, str]:
    """Encoder/decoder/tokens for Cohere Transcribe (no joiner; encoder may use external data)."""
    enc = model_root / "encoder.int8.onnx"
    if not enc.is_file():
        enc = model_root / "encoder.onnx"
    dec = model_root / "decoder.int8.onnx"
    if not dec.is_file():
        dec = model_root / "decoder.onnx"
    tok = model_root / "tokens.txt"
    for p in (enc, dec, tok):
        if not p.is_file():
            raise RuntimeError(f"Missing sherpa Cohere model file: {p}")
    return str(enc), str(dec), str(tok)


def normalize_hotword_terms(raw: object) -> list[str]:
    """Normalize dictionary terms for sherpa hotword / stream option strings."""
    if raw is None:
        return []
    if isinstance(raw, str):
        items = [p.strip() for p in raw.replace("\n", ",").split(",")]
    elif isinstance(raw, (list, tuple)):
        items = [str(p).strip() for p in raw]
    else:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        # sherpa treats "word :score" specially; drop colon-bearing junk.
        if not item or ":" in item:
            continue
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
        if len(out) >= 32:
            break
    return out


def hotwords_slash(terms: list[str]) -> str | None:
    """Transducer create_stream format: phrase tokens space-separated, phrases with /."""
    cleaned = normalize_hotword_terms(terms)
    if not cleaned:
        return None
    return "/".join(cleaned)


def hotwords_comma(terms: list[str]) -> str | None:
    """Comma-separated hotwords (FunASR/Cohere-style stream options)."""
    cleaned = normalize_hotword_terms(terms)
    if not cleaned:
        return None
    return ",".join(cleaned)


def offline_stream_text(stream: object) -> str:
    """Read transcript text from a sherpa-onnx OfflineStream after decode_stream.

    sherpa-onnx 2.x exposes results on ``stream.result`` (``.text``). Older
    wrappers used ``OfflineRecognizer.get_result(stream)``, which no longer exists.
    """
    result = getattr(stream, "result", None)
    if result is None:
        return ""
    text = getattr(result, "text", None)
    if text is None:
        text = result
    return str(text).strip()
