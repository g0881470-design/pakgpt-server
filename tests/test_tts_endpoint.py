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
        "message": "Salam, main Pak Nexus AI hoon.",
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
    # (Voice cache names are the registry's _VOICES_LOADED /
    # _VOICE_ERRORS — cleared so the missing model is re-checked.)
    monkeypatch.setenv("TTS_MODEL_DIR", "/tmp/tts-no-such-model-dir")
    monkeypatch.setattr(tts_mod, "_VOICES_LOADED", {})
    monkeypatch.setattr(tts_mod, "_VOICE_ERRORS", {})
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

# ---------------------------------------------------------------------------
# Voice registry tests (owner order 2026-12-16 ~10:48 PKT — the
# voice-switch bug: the app hardcoded "voice":"fasih" and the server
# had no registry, so the picker changed nothing). GET /v1/tts/voices
# lists all 9 voices with honest availability; POST /v1/tts speaks
# in the requested voice (X-PakGPT-Voice header proves which one);
# unknown voice -> 400; Heer/Gul/Mahnoor languages (pa/ps/bal +
# Roman variants) are accepted. Synthesis tests run the REAL models
# (assembled by scripts/assemble_voice_models.sh) and skip when a
# model is not assembled.
# ---------------------------------------------------------------------------


def test_voices_list_all_nine(client):
    r = client.get("/v1/tts/voices", headers=AUTH)
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["default"] == "fasih"
    ids = [v["id"] for v in body["voices"]]
    assert ids == ["fasih", "ayesha", "zainab", "ali", "marvi",
                   "latif", "heer", "gul", "mahnoor"], ids
    by_id = {v["id"]: v for v in body["voices"]}
    # Honest speaker notes: one female voice in several styles.
    assert by_id["zainab"]["shares_speaker_with"] == "ayesha"
    assert by_id["heer"]["shares_speaker_with"] == "ayesha"
    assert by_id["marvi"]["language"] == "sd"
    assert by_id["latif"]["language"] == "sd"
    assert by_id["heer"]["language"] == "pa"
    assert by_id["gul"]["language"] == "ps"
    assert by_id["mahnoor"]["language"] == "bal"
    assert by_id["ali"]["gender"] == "male"


def test_voices_availability_matches_files():
    for voice_id in tts_mod.VOICES:
        voices = {v["id"]: v for v in tts_mod.list_voices()}
        assert voices[voice_id]["available"] is \
            tts_mod.model_files_present(voice_id), voice_id


def test_voices_endpoint_requires_auth(client):
    r = client.get("/v1/tts/voices")
    assert r.status_code == 401


def test_tts_unknown_voice_400(client):
    r = client.post("/v1/tts", json={
        "message": "Salam.", "install_id": INSTALL,
        "voice": "mustafa", "language": "ur-Latn"}, headers=AUTH)
    assert r.status_code == 400, r.text[:300]
    detail = r.json()["detail"]
    assert detail["error"] == "unknown voice"
    assert "fasih" in detail["available"]


def test_tts_supported_languages_include_regional():
    for lang in ("pa", "pa-Latn", "ps", "ps-Latn", "bal", "bal-Latn"):
        assert lang in tts_mod.SUPPORTED_LANGUAGES, lang


def test_tts_prepare_text_per_voice():
    # Ayesha (Devanagari Urdu): Roman Urdu becomes Devanagari.
    out = tts_mod.prepare_text("Salam Bhai Jan, main theek hoon.",
                               "ur-Latn", "ayesha")
    assert out.strip(), out
    assert "سلام" not in out
    # Marvi (Devanagari Sindhi): Roman Sindhi becomes Devanagari.
    out = tts_mod.prepare_text("Salam, tawhan kiyan aahiyo?",
                               "sd-Latn", "marvi")
    assert out.strip(), out
    # Heer (Devanagari Punjabi): Roman Punjabi becomes Devanagari.
    out = tts_mod.prepare_text("Sat Sri Akal, tusi kiven ho?",
                               "pa-Latn", "heer")
    assert out.strip(), out
    # Fasih keeps Urdu script as-is.
    assert tts_mod.prepare_text("سلام", "ur", "fasih") == "سلام"
    # Unknown voice falls back to the Fasih entry for preparation.
    assert tts_mod.prepare_text("سلام", "ur", "nope") == "سلام"


def test_voice_dir_respects_tts_model_dir(monkeypatch):
    # The Fasih TTS_MODEL_DIR fix (2026-12-16): presence check and
    # load must look in the SAME dir, or a check can pass while the
    # load looks elsewhere.
    monkeypatch.setenv("TTS_MODEL_DIR", "/tmp/tts-custom-dir")
    assert tts_mod.model_dir() == "/tmp/tts-custom-dir"
    assert tts_mod.voice_dir("fasih") == "/tmp/tts-custom-dir"
    assert tts_mod.model_files_present("fasih") is False
    # Other voices are unaffected by the Fasih override.
    assert "priyamvada" in tts_mod.voice_dir("ayesha")


@requires_model
@pytest.mark.parametrize("voice_id,language,text", [
    ("ayesha", "ur-Latn", "Salam Bhai Jan, main theek hoon."),
    ("ali", "ur-Latn", "Salam, main Ali hoon."),
    ("marvi", "sd-Latn", "Salam, tawhan kiyan aahiyo?"),
    ("latif", "sd-Latn", "Salam, maan theek aahiyan."),
])
def test_tts_each_voice_speaks(client, voice_id, language, text):
    if not tts_mod.model_files_present(voice_id):
        pytest.skip(f"{voice_id} model not assembled locally")
    r = client.post("/v1/tts", json={
        "message": text, "install_id": INSTALL,
        "voice": voice_id, "language": language}, headers=AUTH)
    assert r.status_code == 200, r.text[:300]
    assert r.headers["X-PakGPT-Voice"] == voice_id
    info = _wav_info(r.content)
    assert info["channels"] == 1
    assert info["frames"] > 0, info
    assert info["rate"] in (22050, 16000, 24000), info


@requires_model
def test_tts_heer_punjabi_speaks(client):
    if not tts_mod.model_files_present("heer"):
        pytest.skip("heer model not assembled locally")
    r = client.post("/v1/tts", json={
        "message": "Sat Sri Akal, tusi kiven ho?",
        "install_id": INSTALL, "voice": "heer",
        "language": "pa-Latn"}, headers=AUTH)
    assert r.status_code == 200, r.text[:300]
    assert r.headers["X-PakGPT-Voice"] == "heer"
    assert _wav_info(r.content)["frames"] > 0


@requires_model
def test_tts_gul_pashto_and_mahnoor_balochi_speak(client):
    for voice_id, language, text in (
            ("gul", "ps-Latn", "Salam, ta sanga ye?"),
            ("mahnoor", "bal-Latn", "Salam, shoma chon ant?")):
        if not tts_mod.model_files_present(voice_id):
            pytest.skip(f"{voice_id} model not assembled locally")
        r = client.post("/v1/tts", json={
            "message": text, "install_id": INSTALL,
            "voice": voice_id, "language": language}, headers=AUTH)
        assert r.status_code == 200, r.text[:300]
        assert r.headers["X-PakGPT-Voice"] == voice_id
        assert _wav_info(r.content)["frames"] > 0
