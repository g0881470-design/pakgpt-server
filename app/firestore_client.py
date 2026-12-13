"""Firestore client — PakGPT server (design §7.1).

State lives in Firestore project `pakgpt-63669`; no new database.
S1 STATUS: implemented, DISABLED by default. It activates only when
  FIRESTORE_ENABLED=1 AND credentials are available on the HOST:
  - a service-account FILE via GOOGLE_APPLICATION_CREDENTIALS
    (ApplicationDefault), OR
  - the service-account JSON itself in FIREBASE_SERVICE_ACCOUNT_JSON
    (Railway/Render variable — the JSON is a secret, never in the
    repo, never printed, never logged).
Local S1 runs use the bundled KB (data/kb.json) instead; the Firestore
read path is verified at deploy time (S0 account step), not here.

Collections used (same as the app and the Admin Panel): `kb` (server
knowledge entries — the Admin Panel writes here), `config/app`
(announcements), `config/news` (daily news). Writes
(auto_learn_queue approvals) are S3, not S1.
"""
import json
import os

from . import config

_client = None
_init_error = None


def available() -> bool:
    return _client is not None


def init_error():
    return _init_error


def init():
    """Initialise the Admin SDK from host credentials. Safe to call when
    disabled — it simply does nothing. Never logs credential material."""
    global _client, _init_error
    if not config.FIRESTORE_ENABLED:
        return False
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
        sa_json = os.environ.get(
            "FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
        if sa_json:
            # Railway/Render: no service-account FILE on the host, so the
            # JSON itself comes in as a variable (set in the dashboard).
            cred = credentials.Certificate(json.loads(sa_json))
        else:
            cred = credentials.ApplicationDefault()
        firebase_admin.initialize_app(
            cred, {"projectId": config.FIREBASE_PROJECT_ID})
        _client = firestore.client()
        return True
    except Exception as exc:  # noqa: BLE001 - report, never crash boot.
        _init_error = f"{type(exc).__name__}"
        return False


def fetch_kb_entries(limit: int = 500):
    """Read server KB entries from Firestore `kb`. Returns a list of
    {"trigger", "answer"} dicts, or [] when Firestore is off."""
    if not available():
        return []
    docs = _client.collection("kb").limit(limit).stream()
    out = []
    for doc in docs:
        data = doc.to_dict() or {}
        trigger = (data.get("trigger") or data.get("question") or "").strip()
        answer = (data.get("answer") or "").strip()
        if trigger and answer:
            out.append({"trigger": trigger, "answer": answer})
    return out


def fetch_announcement():
    """Read the server announcement (config/app). Returns dict or {}."""
    if not available():
        return {}
    doc = _client.collection("config").document("app").get()
    return doc.to_dict() or {} if doc.exists else {}
