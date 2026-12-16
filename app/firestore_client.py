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
            entry = {"trigger": trigger, "answer": answer}
            # Learned entries (auto-learner) and Admin Panel entries
            # may carry per-language variants — keep them, so a
            # Roman Urdu / Urdu-script question gets its own answer
            # instead of the English fallback.
            for variant in ("answer_ur_latn", "answer_ur"):
                if (data.get(variant) or "").strip():
                    entry[variant] = data[variant]
            out.append(entry)
    return out


def fetch_announcement():
    """Read the server announcement (config/app). Returns dict or {}."""
    if not available():
        return {}
    doc = _client.collection("config").document("app").get()
    return doc.to_dict() or {} if doc.exists else {}


# ---------------------------------------------------------------------------
# Auto-learner durable store (owner order 2026-12-16 ~08:02 PKT: a
# noted question MUST be answered on re-ask — the disk learn queue
# is wiped on every Railway redeploy, so the queue and the learned
# answers live here once Firestore is connected. Disabled until
# FIRESTORE_ENABLED=1 + credentials (see init()); every helper
# below returns a safe empty value when Firestore is off, and the
# caller (app/learn.py) falls back to the disk queue.)
# ---------------------------------------------------------------------------
_LEARN_QUEUE_COLLECTION = "auto_learn_queue"


def _learn_doc_id(question_norm: str) -> str:
    """Stable doc id for a queued question: sha1 of the redacted,
    normalised question (no PII in the id itself)."""
    import hashlib
    return hashlib.sha1(question_norm.encode("utf-8")).hexdigest()


def fetch_learn_queue() -> list:
    """All auto-learn queue records from Firestore, oldest first."""
    if not available():
        return []
    try:
        docs = _client.collection(_LEARN_QUEUE_COLLECTION).stream()
        out = [doc.to_dict() or {} for doc in docs]
        out.sort(key=lambda r: str(r.get("queued_at") or ""))
        return out
    except Exception:  # noqa: BLE001 - disk fallback owns the error.
        return []


def upsert_learn_record(record: dict) -> bool:
    """Insert/update one queue record in Firestore. Returns False
    when Firestore is off or the write fails (caller falls back)."""
    if not available():
        return False
    try:
        norm = (record.get("question_norm") or "").strip()
        if not norm:
            norm = " ".join(str(record.get("question") or "")
                            .split()).lower()
        if not norm:
            return False
        _client.collection(_LEARN_QUEUE_COLLECTION).document(
            _learn_doc_id(norm)).set(dict(record), merge=True)
        return True
    except Exception:  # noqa: BLE001 - disk fallback owns the error.
        return False


def write_kb_entry(entry: dict) -> bool:
    """Write one learned KB entry to the Firestore `kb` collection
    (the same collection the Admin Panel writes and kb.load_kb()
    reads). Doc id is the sha1 of the trigger, so re-promoting the
    same question overwrites instead of duplicating. Returns False
    when Firestore is off or the write fails."""
    if not available():
        return False
    try:
        import hashlib
        trigger = (entry.get("trigger") or "").strip().lower()
        if not trigger or not (entry.get("answer") or "").strip():
            return False
        doc_id = hashlib.sha1(trigger.encode("utf-8")).hexdigest()
        _client.collection("kb").document(doc_id).set(
            dict(entry), merge=True)
        return True
    except Exception:  # noqa: BLE001 - disk fallback owns the error.
        return False


def delete_kb_entry(entry_trigger: str) -> bool:
    """Delete one learned KB entry from Firestore `kb` (doc id is
    the sha1 of the trigger, mirroring write_kb_entry). Used by
    the poisoned-learn removal (owner order 2026-12-16 ~10:59
    PKT). Returns False when Firestore is off or the delete
    fails."""
    if not available():
        return False
    try:
        import hashlib
        trigger = (entry_trigger or "").strip().lower()
        if not trigger:
            return False
        doc_id = hashlib.sha1(trigger.encode("utf-8")).hexdigest()
        _client.collection("kb").document(doc_id).delete()
        return True
    except Exception:  # noqa: BLE001 - disk fallback owns the error.
        return False


def delete_learn_record(question_norm: str) -> bool:
    """Delete one auto-learn queue record from Firestore (doc id
    is the sha1 of the normalised question, mirroring
    upsert_learn_record). Used by the poisoned-learn removal.
    Returns False when Firestore is off or the delete fails."""
    if not available():
        return False
    try:
        norm = (question_norm or "").strip()
        if not norm:
            return False
        _client.collection(_LEARN_QUEUE_COLLECTION).document(
            _learn_doc_id(norm)).delete()
        return True
    except Exception:  # noqa: BLE001 - disk fallback owns the error.
        return False


# ---------------------------------------------------------------------------
# Generic document helpers (account + OTP system, owner order
# 2026-12-16 ~10:06 PKT). Same safe-empty contract as the helpers
# above: {} / False when Firestore is off or a call fails, and the
# caller (app/accounts.py) falls back to the disk store.
# ---------------------------------------------------------------------------

def doc_get(collection: str, doc_id: str):
    """One document as a dict, or None when missing/off/error."""
    if not available():
        return None
    try:
        doc = _client.collection(collection).document(doc_id).get()
        return doc.to_dict() if doc.exists else None
    except Exception:  # noqa: BLE001 - disk fallback owns the error.
        return None


def doc_set(collection: str, doc_id: str, data: dict) -> bool:
    """Upsert one document (merge). Returns False when off/error."""
    if not available():
        return False
    try:
        _client.collection(collection).document(doc_id).set(
            dict(data), merge=True)
        return True
    except Exception:  # noqa: BLE001 - disk fallback owns the error.
        return False


def doc_delete(collection: str, doc_id: str) -> bool:
    """Delete one document. Returns False when off/error."""
    if not available():
        return False
    try:
        _client.collection(collection).document(doc_id).delete()
        return True
    except Exception:  # noqa: BLE001 - disk fallback owns the error.
        return False


def collection_docs(collection: str) -> list:
    """All documents in a collection as dicts, or [] when off."""
    if not available():
        return []
    try:
        return [doc.to_dict() or {}
                for doc in _client.collection(collection).stream()]
    except Exception:  # noqa: BLE001 - disk fallback owns the error.
        return []
