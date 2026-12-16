"""PakGPT server TTS — POST /v1/tts speaks with OUR OWN Fasih voice.

Owner order 2026-12-16 ~06:57 PKT: "server audio ka rasta lagao" —
the server had no TTS endpoint and the app had no server-audio path,
so the Fasih fix could only ship as an APK. This module is the
server half: the same Piper voice that lives inside the APK
(`ur_PK-fasih-medium`, MIT-licensed Piper community voice, trained
on the UAT Urdu dataset) now synthesizes on the server too.

RULES (owner's standing rules):
  * OUR voice only — Piper Fasih. NO Google TTS, NO other company's
    engine, NO vendor TTS, ever. If the model cannot load, the
    endpoint says so honestly (503, "voice engine not ready") —
    never a silent empty file, never a borrowed voice.
  * The model loads LAZILY (first /v1/tts call), never at import
    time, so /v1/health and /v1/answer stay fast and the cold
    start does not grow for text replies. Single worker
    (--workers 1), so one in-process voice instance is enough.
  * Roman Urdu (ur-Latn, the app's most common reply language)
    is transliterated to Urdu script first (app/roman_urdu.py —
    our own dictionary + rule transliterator): the Urdu voice fed
    raw Roman text renders nothing useful (Stage 0 T3 finding).
    Sindhi Roman (sd-Latn) gets the same transliteration as a
    best effort; Sindhi script (sd) and Urdu script (ur) pass
    through as-is; English (en) passes through as-is (the Urdu
    voice reads it with an Urdu accent — honest limit, stated
    here, not hidden).
  * Limits by design: max 600 chars per request (long replies
    split client-side by sentence later); 30 requests/minute per
    install_id so one client cannot hog the server.
  * Never log message text or install_id.
"""
import io
import os
import threading
import time
import wave

import numpy as np

from . import config
from .roman_urdu import transliterate_line

VOICE_NAME = "fasih"
SAMPLE_RATE = 22050
MAX_CHARS = 600
RATE_PER_MINUTE = 30
SUPPORTED_LANGUAGES = ("ur", "ur-Latn", "sd", "sd-Latn", "en")

_MODEL_FILE = "ur_PK-fasih-medium.onnx"
_CONFIG_FILE = "ur_PK-fasih-medium.onnx.json"


def model_dir() -> str:
    """Voice model dir — TTS_MODEL_DIR env overrides the default,
    re-checked on every call (same pattern as session_store)."""
    return os.environ.get(
        "TTS_MODEL_DIR",
        os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "voice_models", "fasih"))


def model_files_present() -> bool:
    d = model_dir()
    return (os.path.isfile(os.path.join(d, _MODEL_FILE))
            and os.path.isfile(os.path.join(d, _CONFIG_FILE)))


class VoiceNotReady(Exception):
    """The Fasih model is missing or cannot load — the endpoint
    must answer honestly (503), never with a silent empty file."""


_VOICE = None
_VOICE_LOCK = threading.Lock()
_VOICE_ERROR = None


def _load_voice():
    """Lazy PiperVoice load (first /v1/tts call only). The piper
    import stays inside here so the rest of the server imports and
    runs even when piper-tts is not installed."""
    global _VOICE, _VOICE_ERROR
    if _VOICE is not None:
        return _VOICE
    if _VOICE_ERROR is not None:
        raise VoiceNotReady("voice engine not ready")
    with _VOICE_LOCK:
        if _VOICE is not None:
            return _VOICE
        if _VOICE_ERROR is not None:
            raise VoiceNotReady("voice engine not ready")
        if not model_files_present():
            _VOICE_ERROR = "model files missing"
            raise VoiceNotReady("voice engine not ready")
        try:
            from piper_tts import PiperVoice
        except Exception:
            _VOICE_ERROR = "piper-tts not installed"
            raise VoiceNotReady("voice engine not ready")
        try:
            _VOICE = PiperVoice.load(
                os.path.join(model_dir(), _MODEL_FILE))
        except Exception:
            _VOICE_ERROR = "model failed to load"
            raise VoiceNotReady("voice engine not ready")
        return _VOICE


def describe() -> dict:
    """Health shape: {"ready": bool, "voice": "fasih",
    "loaded": bool}. Booleans only — never a path."""
    try:
        import piper_tts  # noqa: F401 - availability probe only
        piper_ok = True
    except Exception:
        piper_ok = False
    return {
        "ready": bool(piper_ok and model_files_present()),
        "voice": VOICE_NAME,
        "loaded": _VOICE is not None,
    }


def prepare_text(text: str, language: str) -> str:
    """Language preprocessing before synthesis. Roman Urdu and
    Roman Sindhi go through our own transliterator; script
    languages and English pass through as-is."""
    if language in ("ur-Latn", "sd-Latn"):
        return transliterate_line(text)
    return text


def synthesize(text: str, language: str = "ur-Latn") -> tuple[bytes, int]:
    """Render text to WAV bytes (22050 Hz mono 16-bit) + duration
    in milliseconds. Raises VoiceNotReady when the engine cannot
    run; raises ValueError on empty text after preparation."""
    voice = _load_voice()
    speak_text = prepare_text(text, language).strip()
    if not speak_text:
        raise ValueError("nothing to speak")
    chunks = []
    total_samples = 0
    for chunk in voice.synthesize(speak_text):
        pcm = (np.asarray(chunk.audio_float_array, dtype=np.float64)
               * 32767.0)
        pcm = np.clip(pcm, -32768, 32767).astype("<i2")
        chunks.append(pcm.tobytes())
        total_samples += len(pcm)
    if total_samples == 0:
        raise VoiceNotReady("voice engine produced no audio")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        for c in chunks:
            w.writeframes(c)
    duration_ms = int(total_samples * 1000 / SAMPLE_RATE)
    return buf.getvalue(), duration_ms


class PerMinuteLimiter:
    """30 requests/minute per install_id (rolling window, in
    memory, single worker). Separate from the hourly answer
    limiter — voice is a heavier resource by design."""

    def __init__(self, limit: int = RATE_PER_MINUTE):
        self.limit = limit
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> tuple[bool, int]:
        """(allowed, retry_after_seconds)."""
        now = time.time()
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if now - t < 60]
            if len(hits) >= self.limit:
                retry = int(60 - (now - hits[0])) + 1
                self._hits[key] = hits
                return False, retry
            hits.append(now)
            self._hits[key] = hits
            return True, 0
