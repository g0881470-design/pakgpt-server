"""WhatsApp connection for Pak Nexus AI (owner order 2026-12-16 ~10:29 PKT).

Server side (Meta Cloud API): webhook verification handshake,
inbound messages -> the Pak Nexus AI engine -> reply on WhatsApp; voice
notes -> STT -> engine -> voice reply where possible. HARD RULE:
never show "Connected" until it truly is — status().connected is
true only when configured AND Meta completed the handshake AND
the last send did not fail.

Run: .venv/bin/python -m pytest tests/test_whatsapp.py -q
"""
import hashlib
import hmac
import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import main as main_mod  # noqa: E402
from app import whatsapp as whatsapp_mod  # noqa: E402

WA_ID = "923001234567"
TOKEN = "test-wa-token"
NUMBER_ID = "123456789012345"
VERIFY_TOKEN = "test-verify-token"
APP_SECRET = "test-app-secret"


class _FakeResp:
    def __init__(self, status=200, payload=None, content=b"",
                 headers=None):
        self.status_code = status
        self._payload = payload or {}
        self.content = content
        self.headers = headers or {}

    def json(self):
        return self._payload


@pytest.fixture
def tmp_wa(monkeypatch, tmp_path):
    """Temp stores + fresh module state; Firestore forced off."""
    monkeypatch.setenv("ACCOUNT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SESSION_FACTS_PATH",
                       str(tmp_path / "session_facts.json"))
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_path / "learnq"))
    monkeypatch.setattr(whatsapp_mod.firestore_client, "available",
                        lambda: False)
    whatsapp_mod._status_cache = None
    whatsapp_mod._seen_ids.clear()
    return tmp_path


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", NUMBER_ID)
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", VERIFY_TOKEN)
    monkeypatch.setenv("WHATSAPP_APP_SECRET", APP_SECRET)
    return True


@pytest.fixture
def sent(monkeypatch):
    """Capture every Graph API POST; answer 200 with a message id."""
    calls = []

    def _post(url, json_body=None, files=None, headers=None):
        calls.append({"url": url, "json": json_body,
                      "files": bool(files),
                      "auth": (headers or {}).get("Authorization")})
        return _FakeResp(200, {"messages": [{"id": "wamid.out"}]})

    monkeypatch.setattr(whatsapp_mod, "_http_post", _post)
    return calls


@pytest.fixture(scope="module")
def client():
    return TestClient(main_mod.app)


def _text_payload(wa_id=WA_ID, mid="wamid.1", text="Salam"):
    return {"entry": [{"changes": [{"value": {
        "messages": [{"from": wa_id, "id": mid, "type": "text",
                      "text": {"body": text}}],
        "statuses": []}}]}]}


def _audio_payload(mid="wamid.2", media_id="media-1"):
    return {"entry": [{"changes": [{"value": {
        "messages": [{"from": WA_ID, "id": mid, "type": "audio",
                      "audio": {"id": media_id, "mime_type": "audio/ogg"}}],
        "statuses": []}}]}]}


# ---------------------------------------------------------------------------
# Status + handshake + signature — the "Connected" rule
# ---------------------------------------------------------------------------

def test_status_not_configured(tmp_wa):
    st = whatsapp_mod.status()
    assert st == {"configured": False, "webhook_verified": False,
                  "webhook_verified_at": None,
                  "signature_verification": False,
                  "last_inbound_at": None, "last_outbound_at": None,
                  "last_outbound_ok": None, "last_error": None,
                  "connected": False}
    assert whatsapp_mod.send_text(WA_ID, "hi") == (
        False, "whatsapp_not_configured")


def test_verify_handshake(tmp_wa, configured):
    ok, challenge = whatsapp_mod.verify_handshake(
        "subscribe", VERIFY_TOKEN, "abc123")
    assert (ok, challenge) == (True, "abc123")
    st = whatsapp_mod.status()
    assert st["webhook_verified"] is True
    assert st["webhook_verified_at"] is not None
    assert st["connected"] is True  # configured + verified, no send yet
    assert whatsapp_mod.verify_handshake(
        "subscribe", "wrong", "abc123") == (False, None)
    assert whatsapp_mod.verify_handshake(
        "unsubscribe", VERIFY_TOKEN, "abc123") == (False, None)


def test_verify_handshake_unconfigured(tmp_wa):
    assert whatsapp_mod.verify_handshake(
        "subscribe", "anything", "abc123") == (False, None)


def test_signature(tmp_wa, configured):
    raw = b'{"entry":[]}'
    good = "sha256=" + hmac.new(
        APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    assert whatsapp_mod.verify_signature(raw, good) is True
    assert whatsapp_mod.verify_signature(raw, "sha256=deadbeef") is False
    assert whatsapp_mod.verify_signature(raw, None) is False
    # No secret configured -> verification is OFF (status says so).
    os.environ.pop("WHATSAPP_APP_SECRET", None)
    assert whatsapp_mod.verify_signature(raw, None) is True
    assert whatsapp_mod.status()["signature_verification"] is False


def test_status_survives_restart(tmp_wa, configured):
    whatsapp_mod.verify_handshake("subscribe", VERIFY_TOKEN, "c")
    whatsapp_mod._status_cache = None  # simulate a restart
    st = whatsapp_mod.status()
    assert st["webhook_verified"] is True
    assert st["connected"] is True


# ---------------------------------------------------------------------------
# Parsing + identity
# ---------------------------------------------------------------------------

def test_parse_inbound():
    items = whatsapp_mod.parse_inbound(_text_payload())
    assert items == [{"wa_id": WA_ID, "message_id": "wamid.1",
                      "kind": "text", "text": "Salam", "media_id": "",
                      "caption": ""}]
    items = whatsapp_mod.parse_inbound(_audio_payload())
    assert items[0]["kind"] == "audio"
    assert items[0]["media_id"] == "media-1"
    # Statuses only, garbage, empty — ignored, never crash.
    assert whatsapp_mod.parse_inbound(
        {"entry": [{"changes": [{"value": {"statuses": [{"id": "x"}]}}]}]}) == []
    assert whatsapp_mod.parse_inbound({}) == []
    assert whatsapp_mod.parse_inbound({"entry": "nope"}) == []
    assert whatsapp_mod.parse_inbound(None) == []


def test_install_id_stable_and_uuid(tmp_wa):
    a = whatsapp_mod.install_id_for_wa(WA_ID)
    b = whatsapp_mod.install_id_for_wa(WA_ID)
    c = whatsapp_mod.install_id_for_wa("923009999999")
    assert a == b and a != c
    import uuid as _uuid
    _uuid.UUID(a)  # valid UUID shape for the pipeline


def test_split_message():
    assert whatsapp_mod._split_message("") == [""]
    assert whatsapp_mod._split_message("hi") == ["hi"]
    long_word = "x" * 9000
    chunks = whatsapp_mod._split_message(long_word)
    assert all(len(c) <= 4000 for c in chunks)
    assert "".join(chunks) == long_word
    long_text = ("Assalamualaikum Bhai Jan! " * 300).strip()
    chunks = whatsapp_mod._split_message(long_text)
    assert all(len(c) <= 4000 for c in chunks)
    assert len(chunks) > 1


# ---------------------------------------------------------------------------
# End-to-end: text in -> engine -> text out
# ---------------------------------------------------------------------------

def test_text_message_end_to_end(tmp_wa, configured, sent):
    whatsapp_mod.verify_handshake("subscribe", VERIFY_TOKEN, "c")
    n = whatsapp_mod.handle_inbound(_text_payload())
    assert n == 1
    assert len(sent) == 1
    call = sent[0]
    assert NUMBER_ID in call["url"]
    assert call["json"]["to"] == WA_ID
    assert call["json"]["type"] == "text"
    body = call["json"]["text"]["body"]
    assert body and "research" not in body.lower()
    assert call["auth"] == "Bearer " + TOKEN
    # Per-number history was saved (follow-ups work).
    link = whatsapp_mod.get_link(WA_ID)
    assert len(link["history"]) == 2
    assert link["history"][0]["text"] == "Salam"
    st = whatsapp_mod.status()
    assert st["last_inbound_at"] is not None
    assert st["last_outbound_ok"] is True
    assert st["connected"] is True


def test_dedup_same_message_twice(tmp_wa, configured, sent):
    whatsapp_mod.handle_inbound(_text_payload())
    whatsapp_mod.handle_inbound(_text_payload())
    assert len(sent) == 1


def test_send_failure_marks_not_connected(tmp_wa, configured, monkeypatch):
    def _fail(url, json_body=None, files=None, headers=None):
        return _FakeResp(500, {"error": {"message": "bad token"}})
    monkeypatch.setattr(whatsapp_mod, "_http_post", _fail)
    ok, err = whatsapp_mod.send_text(WA_ID, "hi")
    assert ok is False and err == "http_500"
    assert whatsapp_mod.status()["connected"] is False
    assert whatsapp_mod.status()["last_outbound_ok"] is False


# ---------------------------------------------------------------------------
# Voice notes: STT -> engine -> voice reply (or text fallback)
# ---------------------------------------------------------------------------

def test_voice_note_flow(tmp_wa, configured, sent, monkeypatch):
    monkeypatch.setattr(whatsapp_mod, "download_media",
                        lambda mid: (b"fake-audio-bytes", "audio/ogg"))
    monkeypatch.setattr(whatsapp_mod, "transcribe",
                        lambda data, mime="": ("Salam", None))
    voiced = []
    monkeypatch.setattr(whatsapp_mod, "voice_reply",
                        lambda wa, text, lang: voiced.append(
                            (wa, text, lang)) or True)
    whatsapp_mod.handle_inbound(_audio_payload())
    assert len(voiced) == 1
    assert voiced[0][0] == WA_ID
    assert voiced[0][1]  # a real engine reply, not empty
    assert sent == []  # voice out, no text fallback


def test_voice_note_stt_failure_texts_back(tmp_wa, configured, sent,
                                           monkeypatch):
    monkeypatch.setattr(whatsapp_mod, "download_media",
                        lambda mid: (b"fake-audio-bytes", "audio/ogg"))
    monkeypatch.setattr(whatsapp_mod, "transcribe",
                        lambda data, mime="": (None, "http_500"))
    whatsapp_mod.handle_inbound(_audio_payload())
    assert len(sent) == 1
    assert "likh kar" in sent[0]["json"]["text"]["body"]


def test_unsupported_kind_gets_polite_reply(tmp_wa, configured, sent):
    payload = {"entry": [{"changes": [{"value": {
        "messages": [{"from": WA_ID, "id": "wamid.9",
                      "type": "video", "video": {"id": "v1"}}],
        "statuses": []}}]}]}
    whatsapp_mod.handle_inbound(payload)
    assert len(sent) == 1
    assert "voice notes" in sent[0]["json"]["text"]["body"].lower() \
        or "photos" in sent[0]["json"]["text"]["body"].lower()


# ---------------------------------------------------------------------------
# HTTP endpoints
# ---------------------------------------------------------------------------

def test_webhook_verify_endpoint(client, tmp_wa, configured):
    r = client.get("/v1/whatsapp/webhook",
                   params={"hub.mode": "subscribe",
                           "hub.verify_token": VERIFY_TOKEN,
                           "hub.challenge": "hello-meta"})
    assert r.status_code == 200 and r.text == "hello-meta"
    r = client.get("/v1/whatsapp/webhook",
                   params={"hub.mode": "subscribe",
                           "hub.verify_token": "wrong",
                           "hub.challenge": "hello-meta"})
    assert r.status_code == 403


def test_webhook_post_bad_signature(client, tmp_wa, configured):
    r = client.post("/v1/whatsapp/webhook",
                    content=b'{"entry":[]}',
                    headers={"x-hub-signature-256": "sha256=deadbeef"})
    assert r.status_code == 401


def test_webhook_post_and_status_endpoints(client, tmp_wa, configured,
                                           sent):
    # The `configured` fixture sets an app secret, so the webhook
    # verifies the signature — sign the exact body bytes.
    body = json.dumps(_text_payload()).encode()
    sig = "sha256=" + hmac.new(
        APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    r = client.post("/v1/whatsapp/webhook", content=body,
                    headers={"Content-Type": "application/json",
                             "x-hub-signature-256": sig})
    assert r.status_code == 200 and r.json() == {"ok": True}
    # The background task ran before the TestClient returned.
    assert len(sent) == 1
    r = client.get("/v1/whatsapp/status")
    assert r.status_code == 200
    assert r.json()["configured"] is True
    assert r.json()["connected"] is False  # no handshake yet
    r = client.get("/v1/health")
    assert r.status_code == 200
    assert "whatsapp" in r.json()
    assert r.json()["whatsapp"]["connected"] is False
