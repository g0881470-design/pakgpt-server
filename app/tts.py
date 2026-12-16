"""PakGPT server TTS — POST /v1/tts speaks with OUR OWN voices.

Owner order 2026-12-16 ~06:57 PKT: "server audio ka rasta lagao" —
the server had no TTS endpoint and the app had no server-audio path,
so the Fasih fix could only ship as an APK. This module is the
server half: the same Piper voice that lives inside the APK
(`ur_PK-fasih-medium`, MIT-licensed Piper community voice, trained
on the UAT Urdu dataset) now synthesizes on the server too.

VOICE REGISTRY (owner order 2026-12-16 ~10:48 PKT — the voice-switch
bug: the app hardcoded "fasih", so the in-app voice picker changed
nothing): /v1/tts now serves EVERY built voice, not just Fasih.
The named voices are the ones built 15 Dec 2026 (see
~/workspace/voice-samples/TEN-VOICES-PLAN.md):

  * fasih — Urdu male, Piper ur_PK-fasih-medium (our own model).
  * ayesha — Urdu female, romantic — Piper hi_IN-priyamvada-medium
    speaking Urdu via Devanagari transliteration.
  * zainab — Urdu female, calm — SAME Priyamvada speaker as Ayesha
    (a style, not a distinct woman — honest note in the registry).
  * ali — Urdu male, Gen Z fast — Piper hi_IN-rohan-medium.
  * marvi — Sindhi female — Priyamvada + Sindhi->Devanagari.
  * latif — Sindhi male — Piper hi_IN-pratham-medium + Sindhi.
  * heer — Punjabi female — Priyamvada + Punjabi->Devanagari.
  * gul — Pashto female — Priyamvada + Pashto->Devanagari.
  * mahnoor — Balochi female — Priyamvada + Balochi->Devanagari.

Distinct SPEAKERS are 4 (Fasih, Priyamvada, Pratham, Rohan); the
named voices are voice+language combinations on those speakers.
The registry says so plainly — Ayesha/Zainab/Marvi/Heer/Gul/Mahnoor
share the Priyamvada speaker, so they sound like one woman speaking
different languages, NOT six different women. Truly native-trained
voices still need the training stage (GPU); these interim voices
speak through transliteration and a Hindi-coloured accent is
expected (owner judges by listening).

RULES (owner's standing rules):
  * OUR voices only — self-hosted Piper models (MIT-licensed stock
    voices). NO Google TTS, NO other company's engine, NO vendor
    TTS, ever. If a model cannot load, the endpoint says so
    honestly (503, "voice engine not ready") — never a silent empty
    file, never a borrowed voice.
  * Models load LAZILY (first /v1/tts call per voice), never at
    import time, so /v1/health and /v1/answer stay fast.
    Single worker (--workers 1), so one in-process voice instance
    per voice is enough.
  * Roman Urdu (ur-Latn, the app's most common reply language)
    is transliterated to Urdu script first (app/roman_urdu.py — our
    own dictionary + rule transliterator) and then, for the Hindi
    voices, to Devanagari (app/deva_translit.py — the voice
    builder's transliterators, vendored 16 Dec 2026). Sindhi Roman
    (sd-Latn) gets the same transliteration as a best effort;
    Sindhi script (sd) and Urdu script (ur) pass through as-is;
    English (en) passes through as-is (the voice reads it with a
    local accent — honest limit, stated here, not hidden).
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
SUPPORTED_LANGUAGES = ("ur", "ur-Latn", "sd", "sd-Latn", "pa", "pa-Latn",
                       "ps", "ps-Latn", "bal", "bal-Latn", "en")
# "pa" is Punjabi in Shahmukhi (Arabic) script — the app's Punjabi;
# transliterate_punjabi_deva reads Shahmukhi, not Gurmukhi.

# ---------------------------------------------------------------------------
# Voice registry (owner order 2026-12-16 ~10:48 PKT). `model` is the
# subdir of app/voice_models/; `script` is how the text reaches the
# model: "urdu" = Urdu script direct (Fasih), "deva-*" = the text is
# transliterated to Devanagari first (app/deva_translit.py) because
# the Hindi Piper models only read Devanagari. `speaker` names the
# underlying Piper speaker — voices sharing one are styles of the
# SAME person, and list_voices() says so. `length_scale` < 1 is
# faster, > 1 slower (the samples' paces: Ali fast 0.85, Zainab
# calm 1.15). `sample` is the owner's approval sample file.
# ---------------------------------------------------------------------------
VOICES = {
    "fasih": {
        "name": "Fasih", "model": "fasih",
        "model_file": "ur_PK-fasih-medium.onnx",
        "config_file": "ur_PK-fasih-medium.onnx.json",
        "gender": "male", "language": "ur", "style": "warm",
        "script": "urdu", "speaker": "fasih", "length_scale": 1.0,
        "sample": "voice-1-warm-greeting.mp3",
    },
    "ayesha": {
        "name": "Ayesha", "model": "priyamvada",
        "model_file": "hi_IN-priyamvada-medium.onnx",
        "config_file": "hi_IN-priyamvada-medium.onnx.json",
        "gender": "female", "language": "ur", "style": "romantic",
        "script": "deva-urdu", "speaker": "priyamvada",
        "length_scale": 1.0, "sample": "voice-13-ayesha-romantic.mp3",
    },
    "zainab": {
        "name": "Zainab", "model": "priyamvada",
        "model_file": "hi_IN-priyamvada-medium.onnx",
        "config_file": "hi_IN-priyamvada-medium.onnx.json",
        "gender": "female", "language": "ur", "style": "calm",
        "script": "deva-urdu", "speaker": "priyamvada",
        "length_scale": 1.15, "sample": "voice-14-zainab-calm.mp3",
        "shares_speaker_with": "ayesha",
    },
    "ali": {
        "name": "Ali (Gen Z)", "model": "rohan",
        "model_file": "hi_IN-rohan-medium.onnx",
        "config_file": "hi_IN-rohan-medium.onnx.json",
        "gender": "male", "language": "ur", "style": "gen-z fast",
        "script": "deva-urdu", "speaker": "rohan",
        "length_scale": 0.85, "sample": "voice-16-ali-genz-fast.mp3",
    },
    "marvi": {
        "name": "Marvi", "model": "priyamvada",
        "model_file": "hi_IN-priyamvada-medium.onnx",
        "config_file": "hi_IN-priyamvada-medium.onnx.json",
        "gender": "female", "language": "sd", "style": "warm",
        "script": "deva-sindhi", "speaker": "priyamvada",
        "length_scale": 1.0, "sample": "voice-17-marvi-sindhi.mp3",
        "shares_speaker_with": "ayesha",
    },
    "latif": {
        "name": "Latif", "model": "pratham",
        "model_file": "hi_IN-pratham-medium.onnx",
        "config_file": "hi_IN-pratham-medium.onnx.json",
        "gender": "male", "language": "sd", "style": "warm mature",
        "script": "deva-sindhi", "speaker": "pratham",
        "length_scale": 1.0, "sample": "voice-18-latif-sindhi.mp3",
    },
    "heer": {
        "name": "Heer", "model": "priyamvada",
        "model_file": "hi_IN-priyamvada-medium.onnx",
        "config_file": "hi_IN-priyamvada-medium.onnx.json",
        "gender": "female", "language": "pa", "style": "warm",
        "script": "deva-punjabi", "speaker": "priyamvada",
        "length_scale": 1.0,
        "sample": "voice-19b-heer-punjabi-female.mp3",
        "shares_speaker_with": "ayesha",
    },
    "gul": {
        "name": "Gul", "model": "priyamvada",
        "model_file": "hi_IN-priyamvada-medium.onnx",
        "config_file": "hi_IN-priyamvada-medium.onnx.json",
        "gender": "female", "language": "ps", "style": "warm",
        "script": "deva-pashto", "speaker": "priyamvada",
        "length_scale": 1.0, "sample": "voice-20-gul-pashto.mp3",
        "shares_speaker_with": "ayesha",
    },
    "mahnoor": {
        "name": "Mahnoor", "model": "priyamvada",
        "model_file": "hi_IN-priyamvada-medium.onnx",
        "config_file": "hi_IN-priyamvada-medium.onnx.json",
        "gender": "female", "language": "bal", "style": "warm",
        "script": "deva-balochi", "speaker": "priyamvada",
        "length_scale": 1.0, "sample": "voice-21-mahnoor-balochi.mp3",
        "shares_speaker_with": "ayesha",
    },
}

_MODEL_FILE = "ur_PK-fasih-medium.onnx"
_CONFIG_FILE = "ur_PK-fasih-medium.onnx.json"


def voice_dir(voice_id: str) -> str:
    """Model dir for a voice id (VOICES registry, else the Fasih
    default dir). TTS_MODEL_DIR env overrides only the Fasih dir
    (legacy) — _load_voice and model_files_present must agree on
    it, or a presence check can pass while the load looks in the
    wrong dir (fixed 2026-12-16: voice_dir("fasih") now returns
    model_dir() too). Other voices live under
    app/voice_models/<model>."""
    entry = VOICES.get(voice_id or "")
    if entry is None:
        return model_dir()
    if voice_id == VOICE_NAME:
        return model_dir()
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "voice_models")
    return os.path.join(base, entry["model"])


def model_dir() -> str:
    """Voice model dir — TTS_MODEL_DIR env overrides the default,
    re-checked on every call (same pattern as session_store)."""
    return os.environ.get(
        "TTS_MODEL_DIR",
        os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "voice_models", "fasih"))


def model_files_present(voice_id: str = VOICE_NAME) -> bool:
    """True when the voice's model + config files are on disk
    (assembled — the Dockerfile reassembles the split parts at
    build time; locally the parts must be assembled first)."""
    entry = VOICES.get(voice_id or "")
    if entry is None:
        return False
    if voice_id == VOICE_NAME:
        d = model_dir()
    else:
        d = voice_dir(voice_id)
    return (os.path.isfile(os.path.join(d, entry["model_file"]))
            and os.path.isfile(os.path.join(d, entry["config_file"])))


def list_voices() -> list:
    """The registry for the app picker (GET /v1/tts/voices):
    every named voice with its model availability. A voice whose
    model files are missing reports available=False — the app
    must grey it out, never pretend it speaks. The
    shares_speaker_with note is honest: same speaker, different
    language/style, not a different person."""
    out = []
    for voice_id, entry in VOICES.items():
        out.append({
            "id": voice_id,
            "name": entry["name"],
            "gender": entry["gender"],
            "language": entry["language"],
            "style": entry["style"],
            "speaker": entry["speaker"],
            "shares_speaker_with": entry.get("shares_speaker_with"),
            "sample": entry["sample"],
            "available": model_files_present(voice_id),
        })
    return out


class VoiceNotReady(Exception):
    """The voice model is missing or cannot load — the endpoint
    must answer honestly (503), never with a silent empty file."""


_VOICES_LOADED = {}
_VOICE_ERRORS = {}
_VOICE_LOCK = threading.Lock()


def _load_voice(voice_id: str = VOICE_NAME):
    """Lazy PiperVoice load per voice (first /v1/tts call for
    that voice only). The piper import stays inside here so the
    rest of the server imports and runs even when piper-tts is
    not installed. Unknown voice -> ValueError (the endpoint
    maps it to 400); missing model -> VoiceNotReady (503)."""
    voice_id = voice_id or VOICE_NAME
    entry = VOICES.get(voice_id)
    if entry is None:
        raise ValueError("unknown voice")
    if voice_id in _VOICES_LOADED:
        return _VOICES_LOADED[voice_id]
    if voice_id in _VOICE_ERRORS:
        raise VoiceNotReady("voice engine not ready")
    with _VOICE_LOCK:
        if voice_id in _VOICES_LOADED:
            return _VOICES_LOADED[voice_id]
        if voice_id in _VOICE_ERRORS:
            raise VoiceNotReady("voice engine not ready")
        if not model_files_present(voice_id):
            _VOICE_ERRORS[voice_id] = "model files missing"
            raise VoiceNotReady("voice engine not ready")
        try:
            from piper_tts import PiperVoice
        except Exception:
            _VOICE_ERRORS[voice_id] = "piper-tts not installed"
            raise VoiceNotReady("voice engine not ready")
        try:
            _VOICES_LOADED[voice_id] = PiperVoice.load(
                os.path.join(voice_dir(voice_id),
                             entry["model_file"]))
        except Exception:
            _VOICE_ERRORS[voice_id] = "model failed to load"
            raise VoiceNotReady("voice engine not ready")
        return _VOICES_LOADED[voice_id]


def describe() -> dict:
    """Health shape: {"ready": bool, "voice": "fasih",
    "loaded": bool, "voices": {id: available}}. Booleans only —
    never a path."""
    try:
        import piper_tts  # noqa: F401 - availability probe only
        piper_ok = True
    except Exception:
        piper_ok = False
    return {
        "ready": bool(piper_ok and model_files_present()),
        "voice": VOICE_NAME,
        "loaded": bool(_VOICES_LOADED),
        "voices": {v["id"]: v["available"] for v in list_voices()},
    }


def prepare_text(text: str, language: str,
                 voice_id: str = VOICE_NAME) -> str:
    """Language preprocessing before synthesis, per voice.

    Fasih ("urdu" script): Roman Urdu and Roman Sindhi go through
    our own transliterator; script languages and English pass
    through as-is.

    Hindi voices ("deva-*"): the text must become Devanagari.
    Urdu/Sindhi/Punjabi/Pashto/Balochi script goes through the
    voice's transliterator (app/deva_translit.py — the voice
    builder's, vendored); Roman input is transliterated to its
    native script first (app/roman_urdu.py), then to Devanagari.
    English passes through as-is (the Hindi voice reads it with a
    Hindi accent — honest limit, same as Fasih's English)."""
    entry = VOICES.get(voice_id or VOICE_NAME) or VOICES[VOICE_NAME]
    script = entry["script"]
    if script == "urdu":
        if language in ("ur-Latn", "sd-Latn"):
            return transliterate_line(text)
        return text
    # Devanagari voices: native script first, then Devanagari.
    if language in ("ur-Latn", "sd-Latn", "pa-Latn", "ps-Latn",
                    "bal-Latn"):
        text = transliterate_line(text)
    if language == "en":
        return text
    from . import deva_translit as _deva
    try:
        if script == "deva-urdu":
            return _deva.transliterate(text)
        if script == "deva-sindhi":
            return _deva.transliterate_sindhi(text)
        if script == "deva-punjabi":
            return _deva.transliterate_punjabi_deva(text)
        if script == "deva-pashto":
            return _deva.transliterate_pashto(text)
        if script == "deva-balochi":
            return _deva.transliterate_balochi(text)
    except ValueError:
        raise ValueError("text cannot be spoken in this voice")
    return text


def synthesize(text: str, language: str = "ur-Latn",
               voice: str = VOICE_NAME) -> tuple[bytes, int]:
    """Render text to WAV bytes (22050 Hz mono 16-bit) + duration
    in milliseconds, in the requested voice (default Fasih).
    Raises ValueError on an unknown voice or empty text after
    preparation; VoiceNotReady when the voice's model cannot run."""
    voice_id = (voice or VOICE_NAME).strip().lower()
    if voice_id not in VOICES:
        raise ValueError("unknown voice")
    entry = VOICES[voice_id]
    voice_obj = _load_voice(voice_id)
    speak_text = prepare_text(text, language, voice_id).strip()
    if not speak_text:
        raise ValueError("nothing to speak")
    chunks = []
    total_samples = 0
    sample_rate = getattr(getattr(voice_obj, "config", None),
                          "sample_rate", None) or SAMPLE_RATE
    try:
        from piper_tts.config import SynthesisConfig
        config = SynthesisConfig(
            length_scale=entry.get("length_scale") or 1.0)
    except Exception:
        config = None
    for chunk in voice_obj.synthesize(speak_text, config):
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
        w.setframerate(sample_rate)
        for c in chunks:
            w.writeframes(c)
    duration_ms = int(total_samples * 1000 / sample_rate)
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
