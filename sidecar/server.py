#!/usr/bin/env python3
"""Yapper inference sidecar: JSON lines on stdin -> JSON lines on stdout."""
from __future__ import annotations

import base64
import gc
import json
import os
import sys
import time
import warnings
from pathlib import Path
from typing import Any, Optional

# Keep the JSON protocol and diagnostics independent of the Windows code page,
# including when launched directly rather than through the desktop application.
for _stream in (sys.stdin, sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace" if _stream is sys.stderr else "strict")

# Ensure `engines/` resolves when the sidecar is launched from Tauri (any cwd).
_SIDECAR_DIR = Path(__file__).resolve().parent
if str(_SIDECAR_DIR) not in sys.path:
    sys.path.insert(0, str(_SIDECAR_DIR))

# requests/urllib3 pin skew in global site-packages floods stderr; not fatal for dictation.
warnings.filterwarnings("ignore", message=r".*doesn't match a supported version.*")

MODEL: Any = None
MODEL_NAME = ""
DEVICE = "cpu"
MOCK = False
# When True, `MODEL` is a sentinel object; inference uses mlx_whisper (Apple Silicon).
USE_MLX = False
# Last init parameters for EnsureModel / unload / reload
CONFIG: dict[str, Any] = {}

try:
    from engines import cohere_sherpa, moonshine_stream, parakeet_sherpa, punct_restore, sherpa_stream
except ImportError:
    from .engines import cohere_sherpa, moonshine_stream, parakeet_sherpa, punct_restore, sherpa_stream


def _verbose() -> bool:
    v = os.environ.get("YAPPER_VERBOSE", "").strip().lower()
    if v in ("0", "false", "off"):
        return False
    if v in ("1", "true", "on") or bool(v):
        return True
    return __debug__


def vlog(msg: str) -> None:
    if _verbose():
        sys.stderr.write(f"yapper-sidecar: {msg}\n")
        sys.stderr.flush()


from engines.progress import report as report_progress


def emit(obj: dict) -> None:
    t = obj.get("type", "?")
    extra = ""
    if t == "error":
        report_progress("error", str(obj.get("message", "Speech engine error")))
    if t == "stream_partial":
        report_progress("ready", "Ready to dictate")
    if t == "final":
        extra = f" seq={obj.get('seq')} text_chars={len(obj.get('text') or '')}"
    elif t == "error":
        extra = f" msg={str(obj.get('message', ''))[:100]}"
    vlog(f"emit → stdout type={t}{extra}")
    line = json.dumps(obj, ensure_ascii=True) + "\n"
    sys.stdout.write(line)
    sys.stdout.flush()
    vlog(f"emit flushed (line_len={len(line)})")


def unload_whisper() -> None:
    """Release model weights and try to return VRAM to the driver."""
    global MODEL, MODEL_NAME, USE_MLX
    if USE_MLX:
        try:
            from mlx_whisper.transcribe import ModelHolder

            ModelHolder.model = None
            ModelHolder.model_path = None
        except ImportError:
            pass
        USE_MLX = False
    MODEL = None
    MODEL_NAME = ""
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass


def list_engines() -> list[str]:
    engines = ["whisper"]
    if parakeet_sherpa.available():
        engines.append("parakeet")
    if cohere_sherpa.available():
        engines.append("cohere")
    return engines


def _looks_like_incomplete_hf_whisper_cache(err: BaseException) -> bool:
    """True when weights look truncated (HF snapshot) — not permission/AV locks or unrelated I/O."""
    s = str(err).lower()
    if any(
        x in s
        for x in (
            "permission",
            "access is denied",
            "errno 13",
            "operation not permitted",
        )
    ):
        return False
    # Require model.bin + typical CT2/HF missing-weight phrasing (avoid wiping cache on any "unable to open file").
    if "model.bin" not in s:
        return False
    return any(
        x in s
        for x in (
            "unable to open file",
            "cannot open",
            "failed to open",
            "no such file",
            "errno 2",
            "does not exist",
        )
    )


def _ct2_flat_path(download_root: str, model: str) -> Path:
    """Real on-disk files for CT2 (no HF snapshot symlinks). Reliable on Windows + embeddable Python."""
    safe = model.replace("/", "__").replace("\\", "_").strip() or "model"
    return Path(download_root) / "_ct2_flat" / safe


def _purge_ct2_flat(download_root: str, model: str) -> None:
    import shutil

    p = _ct2_flat_path(download_root, model)
    if p.is_dir():
        sys.stderr.write(f"yapper-sidecar: removing flat CT2 model dir: {p}\n")
        sys.stderr.flush()
        shutil.rmtree(p, ignore_errors=True)


def _use_flat_ct2_download(model: str, download_root: Optional[str]) -> bool:
    """Bundled installs use embeddable Python; HF hub cache symlinks often break there. Dev full-Python is fine."""
    if not download_root or not model.strip():
        return False
    m = model.strip()
    if os.path.isdir(m):
        return False
    if m.startswith(("/", "\\")) or (len(m) >= 2 and m[1] == ":"):
        return False
    return True


def _purge_incomplete_snapshot_only(download_root: str, err: BaseException) -> bool:
    """Remove only the snapshot dir named in the error, if it lives under download_root."""
    import re
    import shutil

    root = Path(download_root)
    try:
        root_resolved = root.resolve()
    except OSError:
        root_resolved = root

    s = str(err)
    for pat in (
        r"model\s+['\"]([^'\"]+)['\"]",
        r"in model\s+['\"]([^'\"]+)['\"]",
    ):
        m = re.search(pat, s, re.I)
        if not m:
            continue
        candidate = Path(m.group(1).strip())
        try:
            if not candidate.is_dir():
                continue
            cand_res = candidate.resolve()
        except OSError:
            continue
        try:
            cand_res.relative_to(root_resolved)
        except ValueError:
            continue
        rel = str(cand_res).replace("\\", "/").lower()
        if "snapshots" not in rel and "_ct2_flat" not in rel:
            continue
        sys.stderr.write(
            f"yapper-sidecar: removing incomplete model dir (snapshot or flat copy): {cand_res}\n"
        )
        sys.stderr.flush()
        shutil.rmtree(cand_res, ignore_errors=True)
        return True
    return False


def _purge_hf_repo_cache(download_root: str, model_id: str) -> None:
    """Remove Hugging Face hub folder for this repo so snapshot_download can run clean."""
    import re
    import shutil
    from pathlib import Path

    try:
        import faster_whisper.utils as fwu
    except ImportError:
        _purge_ct2_flat(download_root, model_id)
        return
    if re.match(r".*/.*", model_id):
        repo_id = model_id
    else:
        repo_id = fwu._MODELS.get(model_id)
    if not repo_id:
        _purge_ct2_flat(download_root, model_id)
        return
    folder = Path(download_root) / f"models--{repo_id.replace('/', '--')}"
    if folder.is_dir():
        sys.stderr.write(
            f"yapper-sidecar: removing incomplete model cache (will re-download): {folder}\n"
        )
        sys.stderr.flush()
        shutil.rmtree(folder, ignore_errors=True)
    _purge_ct2_flat(download_root, model_id)


def _is_mlx_model_id(model: str) -> bool:
    m = (model or "").strip()
    return "mlx-community/" in m or m.endswith("-mlx")


def load_whisper(model: str, device: str, compute_type: str, model_dir: Optional[str]) -> None:
    global MODEL, MODEL_NAME
    from faster_whisper import WhisperModel
    from faster_whisper.utils import download_model

    download_root = model_dir or None
    dev = device if device in ("cuda", "cpu") else "cpu"
    flat_dir = _ct2_flat_path(download_root, model) if _use_flat_ct2_download(model, download_root) else None

    sys.stderr.write(
        f"yapper-sidecar: loading WhisperModel model_id={model!r} device={dev!r} "
        f"compute_type={compute_type!r} download_root={download_root!r} "
        f"flat_ct2={str(flat_dir) if flat_dir else 'off'}\n"
    )
    sys.stderr.flush()

    for attempt in range(2):
        try:
            if flat_dir is not None:
                assert download_root is not None
                flat_dir.mkdir(parents=True, exist_ok=True)
                if not (flat_dir / "model.bin").is_file():
                    report_progress("downloading", "Downloading recognition model. This only happens when files are missing.")
                    download_model(
                        model,
                        output_dir=str(flat_dir),
                        cache_dir=download_root,
                        local_files_only=False,
                    )
                report_progress("loading", "Loading recognition model into memory...")
                MODEL = WhisperModel(
                    str(flat_dir),
                    device=dev,
                    compute_type=compute_type,
                )
            else:
                if Path(model).is_dir():
                    resolved_model = model
                else:
                    report_progress("checking", "Checking saved model files...")
                    try:
                        resolved_model = download_model(model, cache_dir=download_root, local_files_only=True)
                    except Exception:
                        report_progress("downloading", "Downloading recognition model. The first download can take several minutes.")
                        resolved_model = download_model(model, cache_dir=download_root)
                report_progress("loading", "Loading recognition model into memory...")
                MODEL = WhisperModel(
                    resolved_model,
                    device=dev,
                    compute_type=compute_type,
                )
            break
        except Exception as e:
            if (
                attempt == 0
                and download_root
                and _looks_like_incomplete_hf_whisper_cache(e)
            ):
                sys.stderr.write(
                    f"yapper-sidecar: load failed ({e}); clearing broken cache and retrying once.\n"
                )
                sys.stderr.flush()
                if not _purge_incomplete_snapshot_only(download_root, e):
                    _purge_hf_repo_cache(download_root, model)
                continue
            raise

    MODEL_NAME = model
    resolved = getattr(MODEL, "model_path", None)
    if resolved is None:
        # Some faster-whisper builds expose the path only on the underlying CT2 model.
        inner = getattr(MODEL, "model", None)
        if inner is not None:
            resolved = getattr(inner, "model_path", None)
    cache_names: list[str] = []
    if model_dir:
        root = Path(model_dir)
        if root.is_dir():
            cache_names = sorted(p.name for p in root.iterdir())
    sys.stderr.write(
        f"yapper-sidecar: WhisperModel loaded OK model_name={MODEL_NAME!r} "
        f"resolved_path={resolved!r} download_root_entry_count={len(cache_names)} "
        f"sample={cache_names[:10]!r}\n"
    )
    sys.stderr.flush()
    vlog(
        f"load_whisper done model_id={model!r} resolved_path={resolved!r} download_root_entries={cache_names!r}"
    )


def load_mlx_whisper(model: str, model_dir: Optional[str]) -> None:
    """Apple Silicon: Hugging Face MLX checkpoints via mlx-whisper (Metal)."""
    global MODEL, MODEL_NAME, USE_MLX
    try:
        import mlx_whisper  # noqa: F401
    except ImportError as e:
        raise RuntimeError(
            "mlx-whisper is not installed. On Apple Silicon Macs, run: "
            "pip install -r sidecar/requirements-macos.txt"
        ) from e
    if model_dir:
        try:
            hub = str(Path(model_dir) / "hub")
            Path(hub).mkdir(parents=True, exist_ok=True)
            os.environ.setdefault("HF_HUB_CACHE", hub)
            os.environ.setdefault("HUGGINGFACE_HUB_CACHE", hub)
        except OSError:
            pass
    import mlx.core as mx
    from mlx_whisper.transcribe import ModelHolder

    dtype = mx.float16
    sys.stderr.write(
        f"yapper-sidecar: MLX loading weights (HF download if needed) repo={model!r} …\n"
    )
    sys.stderr.flush()
    report_progress("loading", "Preparing MLX model; missing files will download on first use...")
    ModelHolder.get_model(model, dtype=dtype)
    USE_MLX = True
    MODEL = object()
    MODEL_NAME = model
    sys.stderr.write(f"yapper-sidecar: MLX Whisper loaded repo={model!r}\n")
    sys.stderr.flush()


def load_whisper_for_config(
    model: str, device: str, compute_type: str, model_dir: Optional[str]
) -> None:
    if _is_mlx_model_id(model):
        load_mlx_whisper(model, model_dir)
    else:
        load_whisper(model, device, compute_type, model_dir)


def store_config(
    model: str,
    dev: str,
    compute: str,
    model_dir: Optional[str],
    engine: str,
    mock: bool,
    whisper: Optional[dict[str, Any]] = None,
    keyterms: Optional[list[Any]] = None,
) -> None:
    CONFIG.clear()
    CONFIG["model"] = model
    CONFIG["device"] = dev
    CONFIG["compute_type"] = compute
    CONFIG["model_dir"] = model_dir
    CONFIG["engine"] = engine
    CONFIG["mock"] = mock
    CONFIG["whisper"] = dict(whisper) if isinstance(whisper, dict) else {}
    CONFIG["keyterms"] = list(keyterms) if isinstance(keyterms, list) else []
    lang = ""
    if isinstance(whisper, dict):
        lang = str(whisper.get("language") or "").strip()
    CONFIG["language"] = lang or "en"


def _apply_dictionary_hotwords() -> None:
    terms = CONFIG.get("keyterms") or []
    engine = (CONFIG.get("engine") or "whisper").lower()
    if engine == "parakeet":
        parakeet_sherpa.set_hotwords(terms)
    elif engine == "cohere":
        cohere_sherpa.set_hotwords(terms)


def load_parakeet_for_config(model: str, device: str, model_dir: Optional[str]) -> None:
    global MODEL, MODEL_NAME, USE_MLX
    USE_MLX = False
    report_progress("loading", "Preparing Parakeet recognition model...")
    parakeet_sherpa.load(model, device, model_dir)
    _apply_dictionary_hotwords()
    MODEL = object()
    MODEL_NAME = parakeet_sherpa.model_id()


def load_cohere_for_config(model: str, device: str, model_dir: Optional[str]) -> None:
    global MODEL, MODEL_NAME, USE_MLX
    USE_MLX = False
    report_progress("loading", "Preparing Cohere Transcribe recognition model...")
    lang = str(CONFIG.get("language") or "en").strip() or "en"
    cohere_sherpa.load(model, device, model_dir, language=lang)
    _apply_dictionary_hotwords()
    MODEL = object()
    MODEL_NAME = cohere_sherpa.model_id()


def load_engine_for_config(
    model: str, device: str, compute_type: str, model_dir: Optional[str]
) -> None:
    engine = (CONFIG.get("engine") or "whisper").lower()
    if engine == "parakeet":
        load_parakeet_for_config(model, device, model_dir)
    elif engine == "cohere":
        load_cohere_for_config(model, device, model_dir)
    else:
        load_whisper_for_config(model, device, compute_type, model_dir)


def load_from_config() -> None:
    if CONFIG.get("mock"):
        return
    load_engine_for_config(
        CONFIG["model"],
        CONFIG["device"],
        CONFIG["compute_type"],
        CONFIG.get("model_dir"),
    )


def _trim_float_audio_edges(audio: Any, sample_rate: int) -> Any:
    """Strip low-RMS frames from start/end only (reduces tail hallucinations, not internal pauses)."""
    import numpy as np

    if audio.size < max(sample_rate // 5, 64):
        return audio
    frame = max(1, int(sample_rate * 0.025))
    hop = max(1, frame // 2)
    rms_list: list[float] = []
    pos: list[int] = []
    for i in range(0, len(audio) - frame + 1, hop):
        seg = audio[i : i + frame]
        rms_list.append(float(np.sqrt(np.mean(seg**2))))
        pos.append(i)
    if not rms_list:
        return audio
    peak = max(rms_list) or 1e-12
    thresh = max(0.007, peak * 0.07)
    first_i = 0
    for k, r in enumerate(rms_list):
        if r >= thresh:
            first_i = pos[k]
            break
    last_i = len(audio)
    for k in range(len(rms_list) - 1, -1, -1):
        if rms_list[k] >= thresh:
            last_i = min(len(audio), pos[k] + frame + hop)
            break
    if last_i <= first_i:
        return audio
    pad = int(0.1 * sample_rate)
    i0 = max(0, first_i - pad)
    i1 = min(len(audio), last_i + pad)
    return audio[i0:i1]


# Phrases Whisper often invents on noise / training-data bleed; drop whole segments that are mostly this.
_HALLUCINATION_SUBSTRINGS = (
    "thanks for watching",
    "thank you for watching",
    "please subscribe",
    "see you next time",
    "hit the like button",
    "leave a comment below",
    "smash that like",
)


def _segment_is_likely_hallucination(text: str) -> bool:
    t = text.lower().strip()
    if len(t) < 6:
        return False
    return any(s in t for s in _HALLUCINATION_SUBSTRINGS)


def _segment_probs(seg: Any) -> tuple[str, float, Any]:
    """Text, no_speech_prob, avg_logprob from a faster-whisper Segment or an mlx-whisper segment dict."""
    if isinstance(seg, dict):
        t = (seg.get("text") or "").strip()
        nsp = float(seg.get("no_speech_prob", 0.0) or 0.0)
        alp = seg.get("avg_logprob")
        return t, nsp, alp
    t = (getattr(seg, "text", None) or "").strip()
    nsp = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
    alp = getattr(seg, "avg_logprob", None)
    return t, nsp, alp


def _segment_end_s(seg: Any) -> float:
    if isinstance(seg, dict):
        return float(seg.get("end", 0) or 0)
    return float(getattr(seg, "end", 0) or 0)


def _filtered_text_from_segments(
    segments: Any,
    *,
    log_tag: str,
    fallback_text: Optional[str] = None,
    on_segment_end: Optional[Any] = None,
) -> str:
    """Same post-filter as live faster-whisper PCM: drop no-speech / bad logprob / common hallucinations."""
    parts: list[str] = []
    n_seg = 0
    n_kept = 0
    for seg in segments or []:
        n_seg += 1
        if on_segment_end is not None:
            on_segment_end(_segment_end_s(seg))
        t, nsp, alp = _segment_probs(seg)
        if not t:
            continue
        if nsp >= 0.72:
            vlog(f"{log_tag}: skip seg no_speech_prob={nsp:.2f} {t[:50]!r}")
            continue
        if alp is not None and float(alp) < -1.05:
            vlog(f"{log_tag}: skip seg avg_logprob={alp:.2f} {t[:50]!r}")
            continue
        if _segment_is_likely_hallucination(t):
            vlog(f"{log_tag}: skip seg hallucination pattern {t[:60]!r}")
            continue
        parts.append(t)
        n_kept += 1
    out = " ".join(parts).strip()
    vlog(f"{log_tag}: segments total={n_seg} kept={n_kept} text_chars={len(out)}")
    if out:
        return out
    if isinstance(fallback_text, str) and fallback_text.strip():
        return fallback_text.strip()
    return ""


def _w_float(w: dict[str, Any], key: str, default: float) -> float:
    v = w.get(key, default)
    try:
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def _w_int(w: dict[str, Any], key: str, default: int) -> int:
    v = w.get(key, default)
    try:
        return int(v)
    except (TypeError, ValueError):
        return int(default)


def _w_bool(w: dict[str, Any], key: str, default: bool) -> bool:
    v = w.get(key, default)
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return default


# Whisper copies the *style* of initial_prompt. Empty prompts — or vocab lists with no
# sentence punctuation — often lock the whole decode into no-punct / no-caps mode
# (especially large-v3-turbo on short PTT clips). Always seed a punctuated style anchor
# at the *end* of the prompt (Whisper only keeps the last ~224 tokens).
# Prefer commas for brief hesitations; short period-heavy anchors made mid-thought pauses
# start new sentences too aggressively.
_DEFAULT_PUNCT_STYLE_PROMPT = (
    "Hello, and welcome — this is clear, flowing English, with commas for brief pauses."
)
# Rough char budget so the style sentence survives truncation (~224 tokens ≈ 800 chars).
_PROMPT_CHAR_BUDGET = 720


def _punct_style_initial_prompt(user_prompt: str) -> str:
    user = (user_prompt or "").strip()
    anchor = _DEFAULT_PUNCT_STYLE_PROMPT
    if not user:
        return anchor
    # Always append the style anchor so a vocab list that happens to contain one
    # period (e.g. "Dr. Smith") cannot bypass punct seeding.
    combined = f"{user} {anchor}"
    if len(combined) <= _PROMPT_CHAR_BUDGET:
        return combined
    # Keep the end of the user prompt + full anchor.
    keep_user = _PROMPT_CHAR_BUDGET - len(anchor) - 1
    if keep_user < 40:
        return anchor
    return f"{user[-keep_user:].lstrip()} {anchor}"


def looks_underpunctuated(text: str) -> bool:
    """Heuristic: multi-word ASR with almost no sentence terminators."""
    letters = sum(1 for c in text if c.isalpha())
    if letters < 12:
        return False
    words = len([w for w in text.split() if w])
    if words < 4:
        return False
    terminators = sum(1 for c in text if c in ".?!…")
    if terminators == 0:
        return True
    return (letters / max(terminators, 1)) > 28.0


def build_transcribe_kwargs(*, for_file: bool, duration_s: float | None = None) -> dict[str, Any]:
    """Merge init `whisper` dict with sane defaults (PCM vs file VAD differ)."""
    w: dict[str, Any] = CONFIG.get("whisper") or {}
    lang = w.get("language")
    if not isinstance(lang, str) or not lang.strip():
        language: Any = None
    else:
        language = lang.strip()

    initial_prompt = w.get("initial_prompt")
    if not isinstance(initial_prompt, str):
        initial_prompt = ""
    initial_prompt = _punct_style_initial_prompt(initial_prompt)

    vad_filter = (
        _w_bool(w, "vad_filter_file", True)
        if for_file
        else _w_bool(w, "vad_filter_pcm", True)
    )

    beam_size = max(1, _w_int(w, "beam_size", 5))
    # Long dictation: greedy decode is much faster and punct style is usually stable.
    if duration_s is not None and duration_s > 90.0 and beam_size > 1:
        beam_size = 1

    kw: dict[str, Any] = dict(
        language=language,
        vad_filter=vad_filter,
        beam_size=beam_size,
        best_of=max(1, _w_int(w, "best_of", 1)),
        patience=_w_float(w, "patience", 1.0),
        temperature=_w_float(w, "temperature", 0.0),
        no_speech_threshold=_w_float(w, "no_speech_threshold", 0.78),
        log_prob_threshold=_w_float(w, "log_prob_threshold", -0.55),
        compression_ratio_threshold=_w_float(w, "compression_ratio_threshold", 1.9),
        condition_on_previous_text=_w_bool(w, "condition_on_previous_text", False),
        initial_prompt=initial_prompt,
        # Timestamp decoding correlates with Whisper's "no punctuation" mode; dictation
        # only needs text. (MLX path already sets without_timestamps for PCM.)
        word_timestamps=False,
    )
    return kw


def _call_mlx_transcribe(audio: Any, *, for_file: bool, duration_s: float | None = None) -> dict[str, Any]:
    import mlx_whisper

    kw = build_transcribe_kwargs(for_file=for_file, duration_s=duration_s)
    wcfg = CONFIG.get("whisper") or {}
    hst = _w_float(wcfg, "hallucination_silence_threshold", 1.6)
    if kw.get("vad_filter") and not for_file:
        vlog(
            "mlx pcm: vad_filter_pcm is on but mlx-whisper has no Silero VAD; "
            "using Rust energy VAD + edge trim only (same as faster-whisper note in code)."
        )
    # Match faster-whisper: temperature 0 → greedy only. MLX default multi-temp retries change behavior.
    temperature = float(kw.get("temperature", 0.0))
    temp_arg: Any = (temperature,) if temperature > 0 else (0.0,)
    initial_prompt = kw.get("initial_prompt")
    if not isinstance(initial_prompt, str) or not initial_prompt.strip():
        ip = None
    else:
        ip = initial_prompt.strip()
    # mlx-whisper DecodingOptions: beam search is not implemented — never pass beam_size /
    # patience / best_of (faster-whisper defaults would set beam_size and break).
    decode_extras: dict[str, Any] = {}
    lang = kw.get("language")
    if isinstance(lang, str) and lang.strip():
        decode_extras["language"] = lang.strip()
    # Live dictation: text-only decoding (faster-whisper default for mic is also non-timestamp focused).
    if not for_file:
        decode_extras["without_timestamps"] = True
    return mlx_whisper.transcribe(
        audio,
        path_or_hf_repo=CONFIG["model"],
        verbose=None,
        temperature=temp_arg,
        compression_ratio_threshold=float(kw["compression_ratio_threshold"]),
        logprob_threshold=float(kw["log_prob_threshold"]),
        no_speech_threshold=float(kw["no_speech_threshold"]),
        condition_on_previous_text=bool(kw.get("condition_on_previous_text", False)),
        initial_prompt=ip,
        word_timestamps=False,
        hallucination_silence_threshold=hst,
        **decode_extras,
    )


def _mlx_result_to_text(result: dict[str, Any], *, log_tag: str) -> str:
    return _filtered_text_from_segments(
        result.get("segments"),
        log_tag=log_tag,
        fallback_text=result.get("text"),
    )


def transcribe_pcm_i16(pcm: bytes, sample_rate: int) -> tuple[str, float]:
    import numpy as np

    if MOCK:
        return "[mock transcription]", 0.01

    if MODEL is None:
        return "", 0.0

    engine = (CONFIG.get("engine") or "whisper").lower()
    if engine == "parakeet":
        return parakeet_sherpa.transcribe_pcm_i16(pcm, sample_rate)
    if engine == "cohere":
        return cohere_sherpa.transcribe_pcm_i16(pcm, sample_rate)

    if USE_MLX:
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        before = len(audio)
        audio = _trim_float_audio_edges(audio, sample_rate)
        trimmed_ms = int(1000 * (before - len(audio)) / max(sample_rate, 1))
        duration_s = len(audio) / max(sample_rate, 1)
        vlog(
            f"transcribe_pcm_mlx: pcm_bytes={len(pcm)} sr={sample_rate} duration_s={duration_s:.3f} "
            f"trimmed_ms≈{trimmed_ms}"
        )
        t0 = time.perf_counter()
        result = _call_mlx_transcribe(audio, for_file=False, duration_s=duration_s)
        dt = time.perf_counter() - t0
        text = _mlx_result_to_text(result, log_tag="transcribe_mlx")
        rtf = (dt / duration_s) if duration_s > 1e-6 else 0.0
        vlog(
            f"transcribe_pcm_mlx: done in {dt:.2f}s text_chars={len(text)} rtf≈{rtf:.3f}"
        )
        return text, float(rtf)

    audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    before = len(audio)
    audio = _trim_float_audio_edges(audio, sample_rate)
    trimmed_ms = int(1000 * (before - len(audio)) / max(sample_rate, 1))
    duration_s = len(audio) / max(sample_rate, 1)
    # Never use faster-whisper's Silero VAD on the full clip here: it often zeroed live mic audio.
    # Rust already gates with energy VAD; we merge segments client-side for one coherent decode.
    vf = build_transcribe_kwargs(for_file=False, duration_s=duration_s).get("vad_filter", False)
    vlog(
        f"transcribe_pcm: pcm_bytes={len(pcm)} sr={sample_rate} duration_s={duration_s:.3f} "
        f"trimmed_ms≈{trimmed_ms} vad_filter={vf}"
    )
    t0 = time.perf_counter()
    transcribe_kw = build_transcribe_kwargs(for_file=False, duration_s=duration_s)
    vlog(
        f"transcribe_pcm: initial_prompt={transcribe_kw.get('initial_prompt')!r} "
        f"language={transcribe_kw.get('language')!r} "
        f"beam_size={transcribe_kw.get('beam_size')!r} "
        f"condition_on_previous_text={transcribe_kw.get('condition_on_previous_text')!r}"
    )
    hst = _w_float(CONFIG.get("whisper") or {}, "hallucination_silence_threshold", 1.6)
    # Newer faster-whisper: suppress long-silence hallucinations inside a segment.
    try:
        segments, info = MODEL.transcribe(
            audio,
            **transcribe_kw,
            hallucination_silence_threshold=hst,
        )
    except TypeError:
        segments, info = MODEL.transcribe(audio, **transcribe_kw)
    dt = time.perf_counter() - t0
    text = _filtered_text_from_segments(segments, log_tag="transcribe_pcm", fallback_text=None)
    info_dur = float(getattr(info, "duration", 0) or 0.0)
    audio_dur = info_dur if info_dur > 1e-6 else duration_s
    rtf = (dt / audio_dur) if audio_dur > 1e-6 else 0.0
    vlog(
        f"transcribe_pcm: done in {dt:.2f}s text_chars={len(text)} "
        f"info.duration={getattr(info, 'duration', None)!r} rtf≈{rtf:.3f}"
    )
    return text, float(rtf)


def handle_init(msg: dict) -> None:
    global MOCK, MODEL, MODEL_NAME, DEVICE
    vlog(f"handle_init begin keys={list(msg.keys())}")
    MOCK = bool(msg.get("mock", False))
    model = msg.get("model", "base")
    device = msg.get("device", "cpu")
    compute = msg.get("compute_type", "int8")
    model_dir = msg.get("model_dir")
    engine = (msg.get("engine") or "whisper").lower()
    lazy_load = bool(msg.get("lazy_load", False))

    dev = device if device in ("cuda", "cpu") else "cpu"

    whisper_raw = msg.get("whisper")
    whisper_dict = whisper_raw if isinstance(whisper_raw, dict) else None
    keyterms_raw = msg.get("keyterms")
    keyterms_list = keyterms_raw if isinstance(keyterms_raw, list) else []
    store_config(model, dev, compute, model_dir, engine, MOCK, whisper_dict, keyterms_list)
    sys.stderr.write(
        f"yapper-sidecar: handle_init model={model!r} device={dev!r} compute={compute!r} engine={engine!r} "
        f"mock={MOCK} lazy_load={lazy_load} model_dir={model_dir!r}\n"
    )
    sys.stderr.flush()

    if engine in ("parakeet", "cohere"):
        label = "Parakeet" if engine == "parakeet" else "Cohere Transcribe"
        loader = load_parakeet_for_config if engine == "parakeet" else load_cohere_for_config
        backend_ok = (
            parakeet_sherpa.available() if engine == "parakeet" else cohere_sherpa.available()
        )
        if not backend_ok:
            emit(
                {
                    "type": "error",
                    "message": (
                        f"{label} requires sherpa-onnx 2.0+. "
                        "Reinstall the bundled Python runtime or run: pip install -U 'sherpa-onnx>=2.0.3'"
                    ),
                }
            )
            emit(
                {
                    "type": "ready",
                    "engines": list_engines(),
                    "inference_device": "cpu",
                    "compute_type": compute,
                }
            )
            return
        if MOCK:
            MODEL = None
            MODEL_NAME = model
            emit(
                {
                    "type": "ready",
                    "engines": list_engines(),
                    "inference_device": "mock",
                    "compute_type": compute,
                }
            )
            return
        if lazy_load:
            unload_whisper()
            parakeet_sherpa.unload()
            cohere_sherpa.unload()
            MODEL = None
            report_progress("standby", "Model resting; it will load when you start recording")
            emit({"type": "model_state", "loaded": False})
            emit(
                {
                    "type": "ready",
                    "engines": list_engines(),
                    "inference_device": "pending_first_use",
                    "compute_type": compute,
                }
            )
            return
        try:
            loader(model, dev, model_dir)
        except Exception as e:
            emit({"type": "error", "message": f"{label} load failed: {e}"})
            return
        DEVICE = dev
        warm_model()
        report_progress("ready", "Ready to dictate")
        emit({"type": "model_state", "loaded": True})
        emit(
            {
                "type": "ready",
                "engines": list_engines(),
                "inference_device": DEVICE,
                "compute_type": compute,
            }
        )
        return

    if MOCK:
        MODEL = None
        MODEL_NAME = model
        sys.stderr.write(
            "yapper-sidecar: MOCK mode — no Whisper weights loaded; chunks return placeholder text.\n"
        )
        sys.stderr.flush()
        emit(
            {
                "type": "ready",
                "engines": list_engines(),
                "inference_device": "mock",
                "compute_type": compute,
            }
        )
        vlog("handle_init done (mock)")
        return

    if lazy_load:
        sys.stderr.write(
            "yapper-sidecar: lazy_load — Whisper loads on first dictation; GPU/CPU stays idle until then.\n"
        )
        sys.stderr.flush()
        unload_whisper()
        report_progress("standby", "Model resting; it will load when you start recording")
        emit({"type": "model_state", "loaded": False})
        emit(
            {
                "type": "ready",
                "engines": list_engines(),
                "inference_device": "pending_first_use",
                "compute_type": compute,
            }
        )
        vlog("handle_init done (lazy_load)")
        return

    try:
        load_whisper_for_config(model, dev, compute, model_dir)
    except Exception as e:
        vlog(f"handle_init load_whisper failed: {e!r}")
        emit({"type": "error", "message": f"Whisper load failed: {e}"})
        return
    DEVICE = "mlx" if USE_MLX else dev
    warm_model()
    report_progress("ready", "Ready to dictate")
    emit({"type": "model_state", "loaded": True})
    emit(
        {
            "type": "ready",
            "engines": list_engines(),
            "inference_device": DEVICE,
            "compute_type": compute,
        }
    )
    vlog("handle_init finished (whisper path)")


def warm_model() -> None:
    """Pay the first decoder/kernel setup cost before reporting an eager engine ready."""
    report_progress("warming", "Warming up recognition for your first dictation...")
    if MOCK:
        return
    try:
        import numpy as np
        eng = (CONFIG.get("engine") or "whisper").lower()
        if eng == "parakeet":
            parakeet_sherpa.transcribe_pcm_i16(bytes(32000), 16000)
        elif eng == "cohere":
            cohere_sherpa.transcribe_pcm_i16(bytes(32000), 16000)
        elif USE_MLX:
            _call_mlx_transcribe(np.zeros(16000, dtype=np.float32), for_file=False, duration_s=1.0)
        elif MODEL is not None:
            segments, _ = MODEL.transcribe(
                np.zeros(16000, dtype=np.float32), language="en", beam_size=1,
                vad_filter=False, condition_on_previous_text=False,
            )
            list(segments)
    except Exception as exc:
        # Warm-up is optional; an unsupported backend must still be usable.
        vlog(f"Optional decoder warm-up skipped: {exc}")


def handle_ensure_model() -> None:
    global DEVICE, MODEL_NAME
    vlog(f"handle_ensure_model MODEL_is_none={MODEL is None}")
    if MOCK:
        MODEL_NAME = CONFIG.get("model", "base")
        report_progress("ready", "Ready to dictate")
        emit({"type": "model_state", "loaded": True})
        return
    if MODEL is not None:
        report_progress("ready", "Ready to dictate")
        emit({"type": "model_state", "loaded": True})
        return
    try:
        load_from_config()
    except Exception as e:
        emit({"type": "error", "message": f"Model load failed: {e}"})
        return
    warm_model()
    engine = (CONFIG.get("engine") or "whisper").lower()
    DEVICE = "mlx" if USE_MLX else CONFIG["device"]
    MODEL_NAME = CONFIG["model"]
    if engine == "parakeet":
        MODEL_NAME = parakeet_sherpa.model_id()
    elif engine == "cohere":
        MODEL_NAME = cohere_sherpa.model_id()
    report_progress("ready", "Ready to dictate")
    emit({"type": "model_state", "loaded": True})


def handle_unload_model() -> None:
    unload_whisper()
    parakeet_sherpa.unload()
    cohere_sherpa.unload()
    punct_restore.unload()
    report_progress("standby", "Model resting; it will load when you start recording")
    emit({"type": "model_state", "loaded": False})


def handle_start_stream(msg: dict) -> None:
    session_id = int(msg.get("session_id", 0))
    engine = (msg.get("engine") or "moonshine").lower()
    model = msg.get("model") or ""
    model_dir = CONFIG.get("model_dir")
    device = CONFIG.get("device") or "cpu"
    keyterms = msg.get("keyterms")
    try:
        if engine == "sherpa":
            if not sherpa_stream.available():
                raise RuntimeError("sherpa-onnx is not installed")
            sherpa_stream.start_session(session_id, model, device, model_dir)
        elif engine == "moonshine":
            if not moonshine_stream.available():
                raise RuntimeError("moonshine-voice is not installed")
            moonshine_stream.start_session(session_id, model, model_dir, keyterms=keyterms)
        else:
            raise RuntimeError(f"Unknown streaming engine: {engine}")
        emit({"type": "stream_started", "session_id": session_id})
    except Exception as e:
        emit({"type": "error", "message": f"start_stream failed: {e}"})


def handle_feed_audio(msg: dict) -> None:
    session_id = int(msg.get("session_id", 0))
    sr = int(msg.get("sample_rate", 16000))
    b64 = msg.get("audio_b64", "")
    engine = (msg.get("engine") or CONFIG.get("live_streaming_engine") or "moonshine").lower()
    try:
        pcm = base64.b64decode(b64)
    except Exception as e:
        emit({"type": "error", "message": f"bad audio: {e}"})
        return
    try:
        if engine == "sherpa":
            text = sherpa_stream.feed_session(session_id, pcm, sr)
        else:
            text = moonshine_stream.feed_session(session_id, pcm, sr)
        emit(
            {
                "type": "stream_partial",
                "session_id": session_id,
                "text": text,
                "is_stable": False,
            }
        )
    except Exception as e:
        emit({"type": "error", "message": f"feed_audio failed: {e}"})


def handle_end_stream(msg: dict) -> None:
    session_id = int(msg.get("session_id", 0))
    engine = (msg.get("engine") or CONFIG.get("live_streaming_engine") or "moonshine").lower()
    try:
        if engine == "sherpa":
            text = sherpa_stream.end_session(session_id)
        else:
            text = moonshine_stream.end_session(session_id)
        emit({"type": "stream_final", "session_id": session_id, "text": text})
    except Exception as e:
        emit({"type": "error", "message": f"end_stream failed: {e}"})


def handle_chunk(msg: dict) -> None:
    seq = int(msg.get("seq", 0))
    sr = int(msg.get("sample_rate", 16000))
    b64 = msg.get("audio_b64", "")
    vlog(
        f"handle_chunk seq={seq} sr={sr} b64_len={len(b64) if isinstance(b64, str) else 'n/a'} MODEL_loaded={MODEL is not None}"
    )
    try:
        pcm = base64.b64decode(b64)
    except Exception as e:
        emit({"type": "error", "message": f"bad audio: {e}"})
        return

    if MOCK:
        emit({"type": "partial", "text": "[mock] ", "seq": seq})
        if msg.get("is_final", True):
            emit(
                {
                    "type": "final",
                    "text": "[mock transcription]",
                    "seq": seq,
                    "rtf": 0.01,
                    "underpunctuated": False,
                }
            )
        return

    if MODEL is None:
        emit({"type": "error", "message": "Model not loaded — wait for load or restart engine."})
        return

    vlog(f"handle_chunk pcm decoded bytes={len(pcm)} duration_s={len(pcm)/(2*max(sr,1)):.3f}")

    try:
        text, rtf = transcribe_pcm_i16(pcm, sr)
        if msg.get("is_final", True):
            emit(
                {
                    "type": "final",
                    "text": text,
                    "seq": int(seq),
                    "rtf": float(rtf),
                    "underpunctuated": looks_underpunctuated(text),
                }
            )
        else:
            emit({"type": "partial", "text": text, "seq": int(seq)})
        vlog(f"handle_chunk emit done seq={seq}")
    except Exception as e:
        vlog(f"handle_chunk exception: {e!r}")
        emit({"type": "error", "message": f"transcribe failed: {e}"})


def handle_restore_punct(msg: dict) -> None:
    seq = int(msg.get("seq", 0))
    text = msg.get("text") or ""
    if not isinstance(text, str):
        text = str(text)
    model_dir = CONFIG.get("model_dir")
    device = CONFIG.get("device") or "cpu"
    try:
        out = punct_restore.restore(text, model_dir if isinstance(model_dir, str) else None, str(device))
        emit({"type": "restored", "seq": seq, "text": out})
    except Exception as e:
        vlog(f"handle_restore_punct: {e!r}")
        # Soft-fail: return original text so dictation still completes (do not emit error).
        emit({"type": "restored", "seq": seq, "text": text})
        sys.stderr.write(f"[yapper-sidecar] grammar restore failed (using original): {e}\n")
        sys.stderr.flush()


def probe_audio_duration_secs(path: str) -> float | None:
    """Best-effort media duration for scaling client-side wait timeouts."""
    try:
        import av

        with av.open(path) as container:
            if container.duration is not None:
                return float(container.duration) / float(av.time_base)
    except Exception:
        pass
    return None


def _emit_file_progress(path: str, percent: float) -> None:
    emit({"type": "file_progress", "path": path, "percent": round(percent, 1)})


def _run_with_time_estimated_progress(
    path: str,
    duration_secs: float | None,
    work: Any,
) -> Any:
    """Emit coarse progress while a blocking transcribe call runs (e.g. MLX)."""
    import threading

    stop = threading.Event()

    def ticker() -> None:
        if duration_secs is None or duration_secs <= 0:
            return
        estimated = max(duration_secs * 2.0, 30.0)
        t0 = time.perf_counter()
        last = 10.0
        while not stop.wait(0.75):
            elapsed = time.perf_counter() - t0
            pct = min(95.0, 10.0 + 85.0 * (elapsed / estimated))
            if pct >= last + 2.0:
                _emit_file_progress(path, pct)
                last = pct

    th = threading.Thread(target=ticker, daemon=True)
    th.start()
    try:
        return work()
    finally:
        stop.set()
        th.join(timeout=0.2)


def handle_file(msg: dict) -> None:
    path = msg.get("path", "")
    p = Path(path)
    if not p.is_file():
        emit({"type": "error", "message": f"File not found: {path}"})
        return

    if MOCK:
        emit({"type": "file_done", "path": path, "text": "[mock file transcription]"})
        return

    if MODEL is None:
        emit({"type": "error", "message": "Model not loaded"})
        return

    duration_secs = probe_audio_duration_secs(str(p))
    emit({"type": "file_started", "path": path, "duration_secs": duration_secs})
    _emit_file_progress(path, 5.0)
    try:
        engine = (CONFIG.get("engine") or "whisper").lower()
        if engine == "parakeet":
            text = parakeet_sherpa.transcribe_file(str(p))
        elif engine == "cohere":
            text = cohere_sherpa.transcribe_file(str(p))
        elif USE_MLX:
            def mlx_work() -> str:
                result = _call_mlx_transcribe(str(p), for_file=True)
                return _mlx_result_to_text(result, log_tag="transcribe_file_mlx")

            text = _run_with_time_estimated_progress(path, duration_secs, mlx_work)
        else:
            t_kw = build_transcribe_kwargs(for_file=True)
            hst = _w_float(CONFIG.get("whisper") or {}, "hallucination_silence_threshold", 1.6)
            try:
                segments, info = MODEL.transcribe(
                    str(p),
                    **t_kw,
                    hallucination_silence_threshold=hst,
                )
            except TypeError:
                segments, info = MODEL.transcribe(str(p), **t_kw)
            total_dur = float(getattr(info, "duration", 0) or duration_secs or 0)
            last_pct = 5.0

            def on_segment_end(end_s: float) -> None:
                nonlocal last_pct
                if total_dur <= 0:
                    return
                pct = min(99.0, 5.0 + 94.0 * (end_s / total_dur))
                if pct >= last_pct + 1.0:
                    _emit_file_progress(path, pct)
                    last_pct = pct

            text = _filtered_text_from_segments(
                segments,
                log_tag="transcribe_file",
                fallback_text=None,
                on_segment_end=on_segment_end,
            )
        _emit_file_progress(path, 100.0)
        emit({"type": "file_done", "path": path, "text": text})
    except Exception as e:
        emit({"type": "error", "message": str(e)})


def main() -> None:
    if sys.version_info >= (3, 13):
        sys.stderr.write(
            "yapper-sidecar: Python 3.13+ may need a recent ctranslate2 wheel. "
            "Bundled installs use Python 3.12. For dev, Python 3.10–3.12 is recommended.\n"
        )
        sys.stderr.flush()
    vlog("sidecar main loop ready (reading stdin JSON lines)")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        vlog(f"stdin line_len={len(line)}")
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            vlog(f"JSONDecodeError: {e} (first 120 chars: {line[:120]!r})")
            continue
        t = msg.get("type")
        vlog(f"dispatch type={t!r}")
        if t == "init":
            handle_init(msg)
        elif t == "start_stream":
            handle_start_stream(msg)
        elif t == "feed_audio":
            handle_feed_audio(msg)
        elif t == "end_stream":
            handle_end_stream(msg)
        elif t == "chunk":
            handle_chunk(msg)
        elif t == "restore_punct":
            handle_restore_punct(msg)
        elif t == "transcribe_file":
            handle_file(msg)
        elif t == "unload_model":
            handle_unload_model()
        elif t == "ensure_model":
            handle_ensure_model()
        elif t == "shutdown":
            break


if __name__ == "__main__":
    main()
