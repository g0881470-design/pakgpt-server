"""POST /v1/tts — server TTS with OUR OWN Piper Fasih voice.

Owner order 2026-12-16 ~06:57 PKT: "server audio ka rasta lagao".
The endpoint must return REAL WAV from the Fasih model (never a
borrowed voice, never a silent empty file), refuse bad input with
clean JSON errors, and enforce the same Bearer == install_id auth
as /v1/answer plus a 30/minute per-install rate limit.

Synthesis tests run the REAL model (lazy load ~2s once); the
rate-limit test patches the limiter small instead of firing 30
real syntheses.
"""
import io
import wave

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app import tts as tts_mod

INSTALL = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-8888-7777-6666-555555555555"
AUTH = {"Authorization": f"Bearer {INSTALL}"}

# The .onnx ships split into 8 MB chunks (GitHub API refuses a
# single 63 MB blob) and is reassembled at Docker build time — so
# a fresh checkout has no model file. Synthesis tests skip then
# (run scripts/assemble_fasih_model.sh, or set TTS_MODEL_DIR to a
# directory holding the model + config, to run them). Everything
# that does not synthesize still runs.
MODEL_PRESENT = tts_mod.model_files_present()
requires_model = pytest.mark.skipif(
    not MODEL_PRESENT,
    reason="Fasih model not assembled locally "
           "(scripts/assemble_fasih_model.sh or TTS_MODEL_DIR)")


@pytest.fixture(scope="module")
def client():
    return TestClient(main_mod.app)


def _wav_info(data: bytes):
    with wave.open(io.BytesIO(data), "rb") as w:
        return {
            "channels": w.getnchannels(),
            "width": w.getsampwidth(),
            "rate": w.getframerate(),
            "frames": w.getnframes(),
        }


@requires_model
def test_tts_urdu_script_speaks(client):
    r = client.post("/v1/tts", json={
        "message": "سلام، میں پاک جی پی ٹی ہوں۔",
        "install_id": INSTALL, "voice": "fasih", "language": "ur"},
        headers=AUTH)
    assert r.status_code == 200, r.text[:300]
    assert r.headers["content-type"].startswith("audio/wav")
    assert r.headers["x-pakgpt-voice"] == "fasih"
    assert int(r.headers["x-pakgpt-duration-ms"]) > 0
    info = _wav_info(r.content)
    assert info["channels"] == 1
    assert info["width"] == 2
    assert info["rate"] == 22050
    assert info["frames"] > 0
    # Real speech, not silence: some samples must be loud.
    with wave.open(io.BytesIO(r.content), "rb") as w:
        raw = w.readframes(w.getnframes())
    import array
    a = array.array("h")
    a.frombytes(raw)
    assert max(abs(x) for x in a) > 5000


@requires_model
def test_tts_roman_urdu_speaks(client):
    # Roman Urdu is transliterated to Urdu script first (our own
    # transliterator) — the Urdu voice fed raw Roman text renders
    # nothing useful (Stage 0 T3 finding).
    r = client.post("/v1/tts", json={
        "message": "Salam, main PakGPT hoon.",
        "install_id": INSTALL, "voice": "fasih", "language": "ur-Latn"},
        headers=AUTH)
    assert r.status_code == 200, r.text[:300]
    assert r.headers["content-type"].startswith("audio/wav")
    assert _wav_info(r.content)["frames"] > 0


@requires_model
def test_tts_default_voice_and_language(client):
    # voice + language omitted -> fasih + ur-Latn defaults.
    r = client.post("/v1/tts", json={
        "message": "Salam Bhai Jan.",
        "install_id": INSTALL}, headers=AUTH)
    assert r.status_code == 200, r.text[:300]
    assert r.headers["x-pakgpt-voice"] == "fasih"


def test_tts_bad_input_400(client):
    # Empty / whitespace-only message.
    r = client.post("/v1/tts", json={
        "message": "   ", "install_id": INSTALL}, headers=AUTH)
    assert r.status_code == 400
    assert r.headers["content-type"].startswith("application/json")
    # Unknown voice.
    r = client.post("/v1/tts", json={
        "message": "Salam.", "install_id": INSTALL,
        "voice": "google"}, headers=AUTH)
    assert r.status_code == 400
    # Unsupported language.
    r = client.post("/v1/tts", json={
        "message": "Salam.", "install_id": INSTALL,
        "language": "xx"}, headers=AUTH)
    assert r.status_code == 400


def test_tts_too_long_422(client):
    r = client.post("/v1/tts", json={
        "message": "a" * 601, "install_id": INSTALL}, headers=AUTH)
    assert r.status_code == 422


def test_tts_auth_401(client):
    # No bearer at all.
    r = client.post("/v1/tts", json={
        "message": "Salam.", "install_id": INSTALL})
    assert r.status_code == 401
    # Bearer does not match install_id.
    r = client.post("/v1/tts", json={
        "message": "Salam.", "install_id": INSTALL},
        headers={"Authorization": f"Bearer {OTHER}"})
    assert r.status_code == 401
    # Bad install_id shape -> 422 from the model validator.
    r = client.post("/v1/tts", json={
        "message": "Salam.", "install_id": "not-a-uuid"},
        headers={"Authorization": "Bearer not-a-uuid"})
    assert r.status_code == 422


@requires_model
def test_tts_rate_limit_429(client, monkeypatch):
    # Patch the endpoint limiter tiny (limit 1) instead of firing
    # 30 real syntheses — the limiter class itself is unit-tested
    # below with its real limit.
    small = tts_mod.PerMinuteLimiter(limit=1)
    monkeypatch.setattr(main_mod, "_tts_limiter", small)
    body = {"message": "Salam.", "install_id": INSTALL}
    r1 = client.post("/v1/tts", json=body, headers=AUTH)
    assert r1.status_code == 200, r1.text[:200]
    r2 = client.post("/v1/tts", json=body, headers=AUTH)
    assert r2.status_code == 429
    assert "retry-after" in r2.headers


def test_tts_limiter_unit():
    lim = tts_mod.PerMinuteLimiter(limit=3)
    assert lim.check("k")[0] is True
    assert lim.check("k")[0] is True
    assert lim.check("k")[0] is True
    allowed, retry = lim.check("k")
    assert allowed is False
    assert retry >= 1
    # A different install_id has its own bucket.
    assert lim.check("other")[0] is True


def test_tts_model_missing_503(client, monkeypatch):
    # Point the model dir at an empty temp dir: the endpoint must
    # answer honestly (503 JSON), never a silent empty file.
    monkeypatch.setenv("TTS_MODEL_DIR", "/tmp/tts-no-such-model-dir")
    monkeypatch.setattr(tts_mod, "_VOICE", None)
    monkeypatch.setattr(tts_mod, "_VOICE_ERROR", None)
    r = client.post("/v1/tts", json={
        "message": "Salam.", "install_id": INSTALL}, headers=AUTH)
    assert r.status_code == 503
    assert "voice engine not ready" in r.text
    assert r.headers["content-type"].startswith("application/json")


def test_health_tts_key(client):
    r = client.get("/v1/health")
    assert r.status_code == 200
    tts = r.json()["tts"]
    assert tts["voice"] == "fasih"
    # ready tracks the model files (absent on a fresh checkout
    # until scripts/assemble_fasih_model.sh runs).
    assert tts["ready"] is MODEL_PRESENT
    assert isinstance(tts["loaded"], bool)


def test_tts_prepare_text():
    # Roman Urdu -> Urdu script before synthesis.
    out = tts_mod.prepare_text("Salam Bhai Jan, main theek hoon.",
                               "ur-Latn")
    assert "سلام" in out
    assert "بھائی" in out
    # Urdu script passes through untouched.
    assert tts_mod.prepare_text("سلام", "ur") == "سلام"
