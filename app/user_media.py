"""Photos/videos the user VOLUNTARILY sent in chat — admin Users
view (owner order 2026-12-16 ~10:22 PKT).

BOUNDARY (the owner's own principle — "Pakistani user ko khatra
mere se nahi hoga... zameer ka sauda nahi kar sakta"):
- ONLY media the user sent in chat (via /v1/vision) is ever
  recorded here. There is NO remote camera viewing and NO
  activating a user's camera — this service has no such
  capability at all, anywhere.
- Only a small THUMBNAIL is stored (max 320 px, JPEG) — enough
  for the admin to see what was sent (support/moderation), never
  the full-resolution photo, never exact location, never
  contacts, never any other personal data.

Storage: Firestore collection `user_media` when connected
(durable across redeploys); otherwise a disk JSON file under
ACCOUNT_DATA_DIR (same dir as the accounts store). Records are
keyed by a random media id; listing is newest-first, capped at
50 per account.
"""
import base64
import binascii
import io
import json
import os
import threading
import time
import uuid

from . import accounts as accounts_mod
from . import config, firestore_client

_MAX_PX = 320
_LIST_LIMIT = 50

_lock = threading.Lock()


def _data_dir() -> str:
    return accounts_mod._data_dir()


def _disk_path() -> str:
    return os.path.join(_data_dir(), "user_media.json")


def _read_disk() -> dict:
    try:
        with open(_disk_path(), encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def _write_disk(data: dict) -> None:
    path = _disk_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, path)


def make_thumbnail(image_b64: str):
    """Downscale a base64 photo to a small JPEG thumbnail.
    Returns (thumb_b64, width, height) or (None, 0, 0) when the
    image cannot be decoded. Never raises."""
    try:
        raw = base64.b64decode(image_b64, validate=False)
        from PIL import Image
        img = Image.open(io.BytesIO(raw))
        img = img.convert("RGB")
        img.thumbnail((_MAX_PX, _MAX_PX))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=60)
        return (base64.b64encode(buf.getvalue()).decode("ascii"),
                img.width, img.height)
    except (binascii.Error, ValueError, OSError, ImportError):
        return None, 0, 0


def record_photo(install_id: str, image_b64: str,
                 caption: str = "") -> dict | None:
    """Record a photo the user sent in chat. Returns the record
    (without re-reading the store) or None when nothing could be
    stored. Best-effort — never raises, never breaks /v1/vision.
    The account link is resolved when the install is logged in;
    pre-login photos are stored unattributed (account_id None)
    and never appear under any user."""
    if not image_b64 or not isinstance(image_b64, str):
        return None
    thumb, width, height = make_thumbnail(image_b64)
    if thumb is None:
        return None
    account = None
    try:
        account = accounts_mod.get_account_by_install_id(install_id)
    except Exception:
        account = None
    now = time.time()
    record = {
        "media_id": str(uuid.uuid4()),
        "account_id": (account or {}).get("account_id"),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                    time.gmtime(now)),
        "created_ts": now,
        "caption": (caption or "")[:200],
        "thumbnail_b64": thumb,
        "width": width,
        "height": height,
        "format": "jpeg",
    }
    try:
        if firestore_client.available():
            firestore_client.doc_set("user_media", record["media_id"],
                                     record)
        else:
            with _lock:
                data = _read_disk()
                data[record["media_id"]] = record
                _write_disk(data)
    except Exception:
        return None
    return record


def _all_records() -> list:
    """Every media record, newest first. Never raises."""
    try:
        if firestore_client.available():
            docs = firestore_client.collection_docs("user_media")
        else:
            docs = list(_read_disk().values())
    except Exception:
        return []
    docs = [d for d in (docs or []) if isinstance(d, dict)]
    docs.sort(key=lambda d: float(d.get("created_ts") or 0),
              reverse=True)
    return docs


def list_for_account(account_id: str, limit: int = _LIST_LIMIT) -> list:
    """Sent-media records for one account, newest first."""
    if not account_id:
        return []
    return [d for d in _all_records()
            if d.get("account_id") == account_id][:limit]


def count_for_account(account_id: str) -> int:
    if not account_id:
        return 0
    return sum(1 for d in _all_records()
               if d.get("account_id") == account_id)
