"""WhatsApp connection for PakGPT (owner order 2026-12-16 ~10:29 PKT).

Users chat with PakGPT ON WhatsApp, like the owner chats with Muse
here. Server side (Meta WhatsApp Cloud API):
  webhook GET  -> Meta's verification handshake (verify token)
  webhook POST -> inbound messages -> the PakGPT engine (the same
                  /v1/answer brain) -> reply back on WhatsApp
  text in  -> text out (same brain, per-number session + memory)
  voice note in -> Groq Whisper STT -> engine -> Fasih TTS voice
                  reply (ogg/opus) where possible, else text
  photo in -> /v1/vision answer as text

HARD RULE (from the Beta failure): NEVER show "Connected" until it
truly is. `status()` / GET /v1/whatsapp/status is the ONLY source
for the badge: `connected` is true only when the token + number
are configured AND Meta completed the webhook handshake AND the
last send did not fail. No fake badge, no hardcoded true.

What this needs (owner/parent steps — see docs/whatsapp-contract.md):
a Meta Business account + a dedicated PakGPT phone number (NOT the
owner's personal number — permanently off the table) + the Railway
Variables WHATSAPP_ACCESS_TOKEN / WHATSAPP_PHONE_NUMBER_ID /
WHATSAPP_VERIFY_TOKEN / WHATSAPP_APP_SECRET. Until those exist the
module reports configured=false and every send returns
"whatsapp_not_configured" — nothing is faked.

Privacy: a WhatsApp sender is keyed by a deterministic UUIDv5 of
their number (the number itself never becomes a session key). The
number is stored only in the link record (needed to reply) and is
NEVER exposed in the admin Users view or any public response.
Per-number chat history (last 6 turns) lives in the link record so
follow-ups work; the pipeline's session facts give the number its
memory across WhatsApp chats, exactly like the app.
"""
import base64
import hashlib
import hmac
import io
import json
import os
import subprocess
import threading
import time
import uuid
from collections import deque

from . import answer as answer_mod
from . import config, firestore_client
from . import http_client as http_client_mod
from .language import detect_language, reply_language

_GRAPH = "https://graph.facebook.com"

# Env vars (read on every call so tests + Railway changes apply
# without a restart).
_ENV_TOKEN = "WHATSAPP_ACCESS_TOKEN"
_ENV_NUMBER_ID = "WHATSAPP_PHONE_NUMBER_ID"
_ENV_VERIFY = "WHATSAPP_VERIFY_TOKEN"
_ENV_SECRET = "WHATSAPP_APP_SECRET"
_ENV_VERSION = "WHATSAPP_GRAPH_VERSION"
_ENV_GROQ = "GROQ_API_KEY"

_MAX_HISTORY_TURNS = 6
_MAX_TEXT_CHARS = 4000
_SEEN_MAX = 2000

_seen_ids = deque(maxlen=_SEEN_MAX)
_seen_lock = threading.Lock()

# Durable status bits (webhook_verified must survive a restart —
# Meta verifies once at setup, not on every boot). Kept in a small
# JSON file next to the accounts store; in-memory cache on top.
_status_lock = threading.RLock()
_status_cache = None


# ---------------------------------------------------------------------------
# Config + status
# ---------------------------------------------------------------------------

def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def _graph_version() -> str:
    return _env(_ENV_VERSION) or "v26.0"


def configured() -> bool:
    """True when a token + phone number id are present (no live
    check — liveness is the handshake + sends, see status())."""
    return bool(_env(_ENV_TOKEN) and _env(_ENV_NUMBER_ID))


def _status_path() -> str:
    from . import accounts as _accounts_mod
    return os.path.join(_accounts_mod._data_dir(), "whatsapp_status.json")


def _load_status() -> dict:
    global _status_cache
    with _status_lock:
        if _status_cache is not None:
            return dict(_status_cache)
        data = {
            "webhook_verified": False,
            "webhook_verified_at": None,
            "last_inbound_at": None,
            "last_outbound_at": None,
            "last_outbound_ok": None,
            "last_error": None,
        }
        try:
            with open(_status_path(), encoding="utf-8") as fh:
                saved = json.load(fh)
                if isinstance(saved, dict):
                    data.update({k: saved.get(k, v)
                                 for k, v in data.items()})
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            pass
        _status_cache = data
        return dict(data)


def _save_status(patch: dict) -> None:
    global _status_cache
    with _status_lock:
        data = _load_status()
        data.update(patch)
        _status_cache = data
        try:
            path = _status_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError:
            pass


def status() -> dict:
    """The REAL connection state — the only source for any
    'Connected' badge. `connected` is true only when configured
    AND Meta completed the webhook handshake AND the last send
    did not fail. No secrets, no user data in here."""
    st = _load_status()
    last_ok = st.get("last_outbound_ok")
    connected = bool(
        configured() and st.get("webhook_verified")
        and last_ok is not False)
    return {
        "configured": configured(),
        "webhook_verified": bool(st.get("webhook_verified")),
        "webhook_verified_at": st.get("webhook_verified_at"),
        "signature_verification": bool(_env(_ENV_SECRET)),
        "last_inbound_at": st.get("last_inbound_at"),
        "last_outbound_at": st.get("last_outbound_at"),
        "last_outbound_ok": last_ok,
        "last_error": st.get("last_error"),
        "connected": connected,
    }


def _iso(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


# ---------------------------------------------------------------------------
# Webhook verification (Meta's handshake + signature)
# ---------------------------------------------------------------------------

def verify_handshake(mode: str | None, token: str | None,
                     challenge: str | None):
    """Meta's GET verification: mode=subscribe + the verify token
    we set. Returns (ok, challenge). Unconfigured (no verify token
    set) -> never ok — an arbitrary challenge must not verify us."""
    verify = _env(_ENV_VERIFY)
    if not verify or mode != "subscribe" or (token or "") != verify \
            or not challenge:
        return False, None
    _save_status({"webhook_verified": True,
                  "webhook_verified_at": _iso(time.time())})
    return True, challenge


def verify_signature(raw_body: bytes, signature: str | None) -> bool:
    """X-Hub-Signature-256 (HMAC-SHA256 with the app secret).
    No secret configured -> verification is OFF (status says so)
    and the body is accepted. A wrong signature with a secret set
    is rejected."""
    secret = _env(_ENV_SECRET)
    if not secret:
        return True
    if not signature or not signature.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body,
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature[len("sha256="):])


# ---------------------------------------------------------------------------
# Identity: one stable session per WhatsApp number
# ---------------------------------------------------------------------------

def install_id_for_wa(wa_id: str) -> str:
    """Deterministic UUIDv5 for a WhatsApp number — stable across
    restarts, valid UUID shape for the pipeline, and not reversible
    to the number (the number never becomes a session key)."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL,
                          "pakgpt:whatsapp:" + (wa_id or "")))


def _links_path() -> str:
    from . import accounts as _accounts_mod
    return os.path.join(_accounts_mod._data_dir(), "whatsapp_links.json")


def _read_links() -> dict:
    try:
        if firestore_client.available():
            docs = firestore_client.collection_docs("whatsapp_links")
            return {d.get("wa_id"): d for d in (docs or [])
                    if isinstance(d, dict) and d.get("wa_id")}
    except Exception:
        pass
    try:
        with open(_links_path(), encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def _write_link(link: dict) -> None:
    try:
        if firestore_client.available():
            firestore_client.doc_set(
                "whatsapp_links",
                hashlib.sha256(
                    (link["wa_id"]).encode("utf-8")).hexdigest(), link)
            return
    except Exception:
        pass
    try:
        path = _links_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = _read_links()
        data[link["wa_id"]] = link
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


def get_link(wa_id: str) -> dict:
    """The per-number record (history, last language, linked
    Gmail). Created on first contact. Never raises."""
    if not wa_id:
        return {"wa_id": "", "install_id": install_id_for_wa(""),
                "history": [], "last_lang": "ur-Latn",
                "linked_gmail": None}
    link = _read_links().get(wa_id)
    if isinstance(link, dict) and link.get("install_id"):
        link.setdefault("history", [])
        link.setdefault("last_lang", "ur-Latn")
        return link
    link = {"wa_id": wa_id, "install_id": install_id_for_wa(wa_id),
            "history": [], "last_lang": "ur-Latn",
            "linked_gmail": None,
            "created_at": _iso(time.time())}
    _write_link(link)
    return link


def _save_history(wa_id: str, history: list, lang: str) -> None:
    try:
        link = get_link(wa_id)
        link["history"] = (history or [])[-_MAX_HISTORY_TURNS:]
        link["last_lang"] = lang
        link["last_seen_at"] = _iso(time.time())
        _write_link(link)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Graph API (the only network seams — tests monkeypatch these)
# ---------------------------------------------------------------------------

def _http_post(url: str, json_body=None, files=None, headers=None):
    with http_client_mod.make_client(30) as client:
        return client.post(url, json=json_body, files=files,
                           headers=headers)


def _http_get(url: str, headers=None):
    with http_client_mod.make_client(30) as client:
        return client.get(url, headers=headers)


def _graph_url(path: str) -> str:
    return f"{_GRAPH}/{_graph_version()}/{path}"


def _auth_headers() -> dict:
    return {"Authorization": "Bearer " + _env(_ENV_TOKEN)}


def send_text(wa_id: str, text: str):
    """Send a text message. Returns (ok, error_code). Never raises.
    Long answers are split into <=4000-char chunks (WhatsApp's
    limit) and sent in order."""
    if not configured():
        return False, "whatsapp_not_configured"
    ok_all, last_err = True, None
    for chunk in _split_message(text):
        try:
            r = _http_post(
                _graph_url(f"{_env(_ENV_NUMBER_ID)}/messages"),
                json_body={"messaging_product": "whatsapp",
                           "recipient_type": "individual",
                           "to": wa_id, "type": "text",
                           "text": {"preview_url": False,
                                    "body": chunk}},
                headers=_auth_headers())
        except Exception:
            ok_all, last_err = False, "http_error"
            break
        if r.status_code not in (200, 201):
            ok_all, last_err = False, f"http_{r.status_code}"
            break
    _save_status({"last_outbound_at": _iso(time.time()),
                  "last_outbound_ok": ok_all,
                  "last_error": None if ok_all else last_err})
    return ok_all, last_err


def _split_message(text: str, limit: int = _MAX_TEXT_CHARS) -> list:
    """Split a long reply on sentence/word boundaries (never
    mid-word when avoidable). A single overlong word is hard-cut.
    Always returns at least one chunk, each <= limit chars
    (WhatsApp's text cap is 4096)."""
    text = (text or "").strip()
    if not text:
        return [""]
    if len(text) <= limit:
        return [text]
    chunks, cur = [], ""
    for word in text.replace("\n", " \n ").split(" "):
        while len(word) > limit:
            if cur.strip():
                chunks.append(cur.strip())
                cur = ""
            chunks.append(word[:limit])
            word = word[limit:]
        piece = word + " "
        if len(cur) + len(piece) > limit and cur.strip():
            chunks.append(cur.strip())
            cur = piece
        else:
            cur += piece
    if cur.strip():
        chunks.append(cur.strip())
    return chunks or [text[:limit]]


def upload_media(data: bytes, mime: str, filename: str):
    """Upload bytes to Meta and get a media id. Returns (id, error)."""
    if not configured():
        return None, "whatsapp_not_configured"
    try:
        r = _http_post(
            _graph_url(f"{_env(_ENV_NUMBER_ID)}/media"),
            files={"file": (filename, io.BytesIO(data), mime)},
            headers=_auth_headers())
    except Exception:
        return None, "http_error"
    if r.status_code not in (200, 201):
        return None, f"http_{r.status_code}"
    try:
        media_id = r.json().get("id")
    except ValueError:
        media_id = None
    return (media_id, None) if media_id else (None, "bad_response")


def send_audio(wa_id: str, media_id: str):
    """Send an audio message by uploaded media id."""
    if not configured():
        return False, "whatsapp_not_configured"
    try:
        r = _http_post(
            _graph_url(f"{_env(_ENV_NUMBER_ID)}/messages"),
            json_body={"messaging_product": "whatsapp",
                       "recipient_type": "individual",
                       "to": wa_id, "type": "audio",
                       "audio": {"id": media_id}},
            headers=_auth_headers())
    except Exception:
        return False, "http_error"
    ok = r.status_code in (200, 201)
    _save_status({"last_outbound_at": _iso(time.time()),
                  "last_outbound_ok": ok,
                  "last_error": None if ok else f"http_{r.status_code}"})
    return ok, None if ok else f"http_{r.status_code}"


def download_media(media_id: str):
    """Download a media object Meta sent us (voice note / photo).
    Returns (bytes, mime) or (None, error)."""
    if not configured():
        return None, "whatsapp_not_configured"
    try:
        r = _http_get(_graph_url(media_id), headers=_auth_headers())
        if r.status_code != 200:
            return None, f"http_{r.status_code}"
        url = r.json().get("url")
        if not url:
            return None, "bad_response"
        r2 = _http_get(url, headers=_auth_headers())
        if r2.status_code != 200:
            return None, f"http_{r2.status_code}"
        mime = r2.headers.get("content-type", "") or ""
        return bytes(r2.content), mime
    except Exception:
        return None, "http_error"


# ---------------------------------------------------------------------------
# Voice: STT (Groq Whisper) + TTS (our Fasih voice) -> ogg/opus
# ---------------------------------------------------------------------------

def transcribe(audio: bytes, mime: str = ""):
    """Speech -> text via Groq Whisper large-v3 (free tier, the
    GROQ_API_KEY already in Railway Variables — no new key).
    Returns (text, error). Never raises."""
    key = _env(_ENV_GROQ) or config.GROQ_API_KEY
    if not key:
        return None, "stt_not_configured"
    if not audio:
        return None, "empty_audio"
    filename = "voice.ogg" if "ogg" in (mime or "") else "voice.mp3"
    try:
        with http_client_mod.make_client(60) as client:
            r = client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                files={"file": (filename, io.BytesIO(audio),
                                mime or "audio/ogg")},
                data={"model": "whisper-large-v3",
                      "response_format": "json"},
                headers={"Authorization": "Bearer " + key})
    except Exception:
        return None, "http_error"
    if r.status_code != 200:
        return None, f"http_{r.status_code}"
    try:
        text = (r.json().get("text") or "").strip()
    except ValueError:
        text = ""
    return (text, None) if text else (None, "empty_transcript")


def _wav_to_ogg(wav_bytes: bytes):
    """Fasih speaks WAV; WhatsApp voice notes need ogg/opus.
    ffmpeg converts (it is in the server image). Returns ogg bytes
    or None when ffmpeg is missing/fails — the caller falls back
    to a text reply, never silence."""
    try:
        proc = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", "pipe:0",
             "-c:a", "libopus", "-b:a", "32k", "-f", "ogg", "pipe:1"],
            input=wav_bytes, capture_output=True, timeout=30)
    except (FileNotFoundError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    return proc.stdout


def voice_reply(wa_id: str, text: str, lang: str) -> bool:
    """Speak the answer as a WhatsApp voice note. Returns True
    when the voice note went out; False on any failure (the caller
    then sends the text instead). Never raises."""
    try:
        from . import tts as tts_mod
        wav, _dur = tts_mod.synthesize(text, lang)
    except Exception:
        return False
    ogg = _wav_to_ogg(wav)
    if ogg is None:
        return False
    media_id, err = upload_media(ogg, "audio/ogg", "reply.ogg")
    if not media_id:
        return False
    ok, _err = send_audio(wa_id, media_id)
    return bool(ok)


# ---------------------------------------------------------------------------
# Inbound parsing + routing
# ---------------------------------------------------------------------------

def parse_inbound(payload: dict) -> list:
    """Meta webhook payload -> [{wa_id, message_id, kind, text,
    media_id, caption}]. Statuses (delivery receipts) and unknown
    shapes are ignored, never crash. Never raises."""
    out = []
    try:
        entries = (payload or {}).get("entry") or []
        for entry in entries:
            for change in (entry or {}).get("changes") or []:
                value = (change or {}).get("value") or {}
                for msg in value.get("messages") or []:
                    if not isinstance(msg, dict):
                        continue
                    kind = msg.get("type") or ""
                    media = msg.get(kind) or {} \
                        if isinstance(msg.get(kind), dict) else {}
                    text = ""
                    if kind == "text":
                        text = (media.get("body") or "")
                    item = {
                        "wa_id": msg.get("from") or "",
                        "message_id": msg.get("id") or "",
                        "kind": kind,
                        "text": text,
                        "media_id": media.get("id") or "",
                        "caption": media.get("caption") or "",
                    }
                    if item["wa_id"] and item["message_id"]:
                        out.append(item)
    except Exception:
        return []
    return out


def _seen(message_id: str) -> bool:
    """True when this webhook message id was already processed
    (Meta redelivers) — the caller skips it. In-memory, newest
    2000 ids; a redeploy may re-process a redelivery (one duplicate
    reply at most, never a loop)."""
    with _seen_lock:
        if message_id in _seen_ids:
            return True
        _seen_ids.append(message_id)
        return False


def _engine_answer(wa_id: str, text: str, history: list):
    """The same /v1/answer brain, per-number session. Returns
    (reply_text, lang). Never raises — a failure becomes an honest
    limitation in the user's language, never silence."""
    try:
        detected = detect_language(text)
        lang = reply_language(detected, None, text)
        out = answer_mod.answer(text, lang, history or [],
                                install_id=install_id_for_wa(wa_id))
        reply = (out.get("answer") or "").strip()
        if not reply:
            raise ValueError("empty answer")
        return reply, lang
    except Exception:
        lang = "ur-Latn"
        try:
            lang = reply_language(detect_language(text), None, text)
        except Exception:
            pass
        from . import phrases as phrases_mod
        try:
            return phrases_mod.dont_know(lang), lang
        except Exception:
            return "Sorry, I could not answer that.", "en"


def _unsupported_reply(lang: str) -> str:
    """For message kinds we do not handle yet (video, document,
    sticker...). Plain, in the user's language."""
    if lang == "en":
        return ("I can read your text messages, voice notes and "
                "photos — please send one of those.")
    if lang == "ur":
        return ("میں آپ کے ٹیکسٹ، وائس نوٹ اور تصاویر پڑھ سکتا ہوں — براہ کرم انہی میں سے کچھ بھیجیں۔")
    return ("Main aap ke text messages, voice notes aur photos parh "
            "sakta hoon — please un mein se kuch bhejein.")


def handle_message(item: dict) -> None:
    """Process ONE inbound WhatsApp message and reply. Called in a
    background task (the webhook already returned 200). Never
    raises — a failure is recorded in status, never retried in a
    loop (Meta redelivers the webhook if we crash, and _seen()
    dedups it)."""
    try:
        wa_id = item.get("wa_id") or ""
        message_id = item.get("message_id") or ""
        if not wa_id or not message_id or _seen(message_id):
            return
        _save_status({"last_inbound_at": _iso(time.time())})
        link = get_link(wa_id)
        history = list(link.get("history") or [])
        lang = link.get("last_lang") or "ur-Latn"
        kind = item.get("kind") or ""

        if kind == "text" and (item.get("text") or "").strip():
            reply, lang = _engine_answer(
                wa_id, item["text"], history)
            send_text(wa_id, reply)
            history = (history + [
                {"role": "user", "text": item["text"]},
                {"role": "assistant", "text": reply}])[-_MAX_HISTORY_TURNS:]
            _save_history(wa_id, history, lang)
            return

        if kind == "audio":
            data, err = download_media(item.get("media_id") or "")
            if data is None:
                reply, lang = _engine_answer(
                    wa_id, "Voice note sunai nahi diya", history)
                send_text(wa_id, reply)
                return
            text, terr = transcribe(data)
            if not text:
                # STT failed: say so plainly, ask them to type it.
                msg = ("Voice note saaf sunai nahi diya — please "
                       "likh kar bhej dein.") if lang != "en" else (
                    "I could not hear that voice note clearly — "
                    "could you type it instead?")
                send_text(wa_id, msg)
                return
            reply, lang = _engine_answer(wa_id, text, history)
            if not voice_reply(wa_id, reply, lang):
                send_text(wa_id, reply)
            history = (history + [
                {"role": "user", "text": text},
                {"role": "assistant", "text": reply}])[-_MAX_HISTORY_TURNS:]
            _save_history(wa_id, history, lang)
            return

        if kind == "image":
            data, err = download_media(item.get("media_id") or "")
            if data is None:
                send_text(wa_id, _unsupported_reply(lang))
                return
            try:
                from . import vision as vision_mod
                out = vision_mod.answer_vision(
                    base64.b64encode(data).decode("ascii"),
                    item.get("caption") or "", lang)
                reply = (out.get("answer") or "").strip()
            except Exception:
                reply = ""
            if not reply:
                reply = _unsupported_reply(lang)
            send_text(wa_id, reply)
            return

        # Anything else (video, document, sticker, reaction...).
        send_text(wa_id, _unsupported_reply(lang))
    except Exception:
        try:
            _save_status({"last_error": "handle_error"})
        except Exception:
            pass


def handle_inbound(payload: dict) -> int:
    """Route every message in a webhook payload. Returns how many
    messages were accepted. Dedup lives in handle_message (one
    place only — a double _seen() call here would mark the id and
    make handle_message skip it)."""
    count = 0
    for item in parse_inbound(payload):
        if item.get("message_id"):
            count += 1
            handle_message(item)
    return count
