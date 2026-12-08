"""Streaming live dictation via moonshine-voice."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from .progress import report

ARCH_MAP = {
    "tiny_streaming": "TINY_STREAMING",
    "small_streaming": "SMALL_STREAMING",
    "medium_streaming": "MEDIUM_STREAMING",
}


def available() -> bool:
    try:
        import moonshine_voice  # noqa: F401

        return True
    except ImportError:
        return False


def _model_arch(name: str) -> Any:
    from moonshine_voice import ModelArch

    key = (name or "small_streaming").strip().lower()
    attr = ARCH_MAP.get(key, "SMALL_STREAMING")
    return getattr(ModelArch, attr)


def resolve_model(model_name: str, model_dir: str | None) -> tuple[str, Any]:
    """Download/cache Moonshine streaming weights and return (path, arch)."""
    from moonshine_voice import get_model_for_language

    arch = _model_arch(model_name)
    kwargs: dict[str, Any] = {"wanted_model_arch": arch}
    if model_dir:
        kwargs["cache_root"] = Path(model_dir) / "moonshine_cache"
    return get_model_for_language("en", **kwargs)


def _lines_to_text(lines: Any) -> str:
    """Build preview text from Moonshine lines without doubling cumulative hypotheses."""
    parts: list[str] = []
    for line in lines:
        t = str(getattr(line, "text", "") or "").strip()
        if t:
            parts.append(t)
    if not parts:
        return ""
    # If each line is a growing rewrite of the same utterance, join duplicates it.
    cumulative = True
    for i in range(1, len(parts)):
        prev, cur = parts[i - 1], parts[i]
        if not (cur.startswith(prev) or prev.startswith(cur)):
            cumulative = False
            break
    if cumulative:
        return max(parts, key=len)
    return " ".join(parts)


def _transcript_text(transcriber: Any) -> str:
    try:
        tr = transcriber.update_transcription()
    except Exception:
        return ""
    full = str(getattr(tr, "text", "") or "").strip()
    if full:
        return full
    lines = getattr(tr, "lines", None)
    if not lines:
        return ""
    return _lines_to_text(lines)


def _normalize_keyterms(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        parts = [p.strip() for p in raw.split(",")]
        return [p for p in parts if p]
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        t = str(item or "").strip()
        if not t or t.casefold() in seen:
            continue
        seen.add(t.casefold())
        out.append(t)
        if len(out) >= 32:
            break
    return out


@dataclass
class StreamSession:
    session_id: int
    model_name: str
    model_dir: str | None
    keyterms: list[str] = field(default_factory=list)
    transcriber: Any = None
    last_text: str = ""
    started: bool = False

    def _ensure(self) -> None:
        if self.transcriber is not None:
            return
        from moonshine_voice import Transcriber

        report("loading", "Preparing live preview model; missing files download on first use...")
        model_path, model_arch = resolve_model(self.model_name, self.model_dir)
        options: dict[str, Any] = {
            # Speculative decoding is default-on in 0.1.x; keep it explicit for clarity.
            "use_speculative_decoding": True,
            "decode_incomplete_lines": True,
        }
        if self.keyterms:
            options["keyterms"] = ",".join(self.keyterms)
        self.transcriber = Transcriber(
            model_path=model_path,
            model_arch=model_arch,
            update_interval=0.25,
            options=options,
        )
        if self.keyterms and hasattr(self.transcriber, "set_keyterms"):
            try:
                self.transcriber.set_keyterms(self.keyterms)
            except Exception:
                pass

    def start(self) -> None:
        self._ensure()
        if not self.started:
            self.transcriber.start()
            self.started = True

    def feed(self, pcm: bytes, sample_rate: int) -> str:
        self.start()
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        self.transcriber.add_audio(samples.tolist(), sample_rate)
        text = _transcript_text(self.transcriber)
        if text:
            self.last_text = text
        return self.last_text

    def finish(self) -> str:
        if self.transcriber is None:
            return self.last_text
        text = _transcript_text(self.transcriber)
        if text:
            self.last_text = text
        if self.started:
            self.transcriber.stop()
        return self.last_text


_SESSIONS: dict[int, StreamSession] = {}


def start_session(
    session_id: int,
    model_name: str,
    model_dir: str | None,
    keyterms: Any = None,
) -> None:
    """Register a session; model weights load on the first audio feed."""
    _SESSIONS[session_id] = StreamSession(
        session_id=session_id,
        model_name=model_name or "small_streaming",
        model_dir=model_dir,
        keyterms=_normalize_keyterms(keyterms),
    )


def feed_session(session_id: int, pcm: bytes, sample_rate: int) -> str:
    sess = _SESSIONS.get(session_id)
    if sess is None:
        raise RuntimeError(f"Unknown moonshine session {session_id}")
    return sess.feed(pcm, sample_rate)


def end_session(session_id: int) -> str:
    sess = _SESSIONS.pop(session_id, None)
    if sess is None:
        return ""
    return sess.finish()
