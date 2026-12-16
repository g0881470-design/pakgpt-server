"""Account + OTP login — PakGPT server (owner orders 2026-12-16
~10:06 and ~10:09 PKT).

  (1) ONE Gmail = ONE account: the Gmail is canonicalised
      (dots removed, '+tag' removed, googlemail.com -> gmail.com
      — Gmail itself treats those as the same mailbox) and the
      canonical form is the account key — creating the same Gmail
      twice, in ANY typed form, returns the SAME account, never a
      duplicate. A signup attempt with an existing Gmail goes to
      LOGIN (OTP verify), never a new account.
  (2) All user data lives SERVER-SIDE under the account (chat
      history, memory/facts, settings, voice choice). App deleted
      + reinstalled + same Gmail login = FULL restore via
      GET /v1/account/data, nothing lost.
  (3) OTP login: the app sends the Gmail, PakGPT emails a 6-digit
      code (app/mailer.py — free routes only), the user enters the
      code, a session token is issued. Codes expire in 10 minutes,
      max 5 attempts per code, max 5 sends per Gmail per hour,
      60-second resend cooldown. Codes and session tokens are
      stored as SHA-256 hashes only — never plaintext.

Storage: Firestore collections `accounts`, `otp_codes`,
`sessions`, `account_meta`, `install_links` when connected (durable across
redeploys); otherwise disk JSON files under ACCOUNT_DATA_DIR
(default: the data/ dir next to the KB). Disk mode does NOT
survive a Railway redeploy — Firestore is the durable store
(same caveat as the learn queue; same Railway variables enable
it: FIRESTORE_ENABLED=1 + FIREBASE_SERVICE_ACCOUNT_JSON).

The app-side login screen is NOT here (needs an APK version);
this module is the server half + the API contract the app
builder implements (docs/account-api-contract.md).
"""
import hashlib
import json
import os
import re
import secrets
import threading
import time
import uuid

try:
    import bcrypt as _bcrypt
except Exception:  # pragma: no cover - missing dep is a deploy error
    _bcrypt = None

from . import config, firestore_client, mailer

OTP_TTL_S = 600                    # 10 minutes
OTP_MAX_ATTEMPTS = 5
OTP_SENDS_PER_HOUR = 5
OTP_RESEND_COOLDOWN_S = 60
SESSION_TTL_S = 30 * 24 * 3600     # 30 days
DATA_MAX_BYTES = 2_000_000         # 2 MB per account data blob
BROADCAST_MIN_GAP_S = 72 * 3600   # a few times a week at most

# Owner order 2026-12-16 ~12:49 PKT (login spec update #2): passwords
# are stored ONLY as bcrypt hashes — never plaintext, never in logs.
# bcrypt truncates past 72 bytes, so the max is 72 bytes, not chars.
PASSWORD_MIN_LEN = 8
PASSWORD_MAX_LEN_BYTES = 72
# Login rate limit (owner order): 5 failed password attempts ->
# temporary lockout (15 minutes). A successful login or a password
# reset clears the counter.
LOGIN_MAX_FAILS = 5
LOGIN_LOCKOUT_S = 900

_GMAIL_RE = re.compile(
    r"^[a-z0-9._%+\-]+@(?:gmail\.com|googlemail\.com)$")

_DEFAULT_DATA = {"chats": [], "memory": {}, "settings": {},
                 "voice": None}


def _now() -> float:
    return time.time()


def _iso(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def canonical_gmail(gmail: str) -> str | None:
    """The ONE canonical form of a Gmail address — the uniqueness
    key. Gmail itself ignores dots in the local part, ignores
    everything after '+', and treats googlemail.com as gmail.com,
    so `M.U.Z+tag@googlemail.com` and `muz@gmail.com` are the SAME
    mailbox. The old normalize kept dots exact, so those variants
    each created a separate account — that is the duplicate-account
    bug the owner reported (16 Dec ~10:36 PKT). Returns None when
    the address is not a Gmail address."""
    if not gmail or not isinstance(gmail, str):
        return None
    norm = gmail.strip().lower()
    if "@" not in norm:
        return None
    local, domain = norm.rsplit("@", 1)
    if domain == "googlemail.com":
        domain = "gmail.com"
    if domain != "gmail.com":
        return None
    local = local.split("+", 1)[0].replace(".", "")
    if not local or not re.fullmatch(r"[a-z0-9._%+\-]+",
                                     norm.rsplit("@", 1)[0]):
        return None
    if not re.fullmatch(r"[a-z0-9]+", local):
        return None
    return f"{local}@{domain}"


def normalize_gmail(gmail: str) -> str | None:
    """Canonical Gmail (see canonical_gmail) — lowercase, dots
    removed, '+tag' removed, googlemail.com -> gmail.com. This is
    the account key everywhere: one Gmail = one account, no matter
    how the user types it. Returns None when not a Gmail address."""
    return canonical_gmail(gmail)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _new_code() -> str:
    return f"{secrets.randbelow(900000) + 100000:06d}"


# ---------------------------------------------------------------------------
# Stores: Firestore when connected, else disk JSON files.
# ---------------------------------------------------------------------------

def _data_dir() -> str:
    return (os.environ.get("ACCOUNT_DATA_DIR") or "").strip() or (
        os.path.dirname(config.KB_PATH))


# Disk-read cache (memory upgrade 2026-12-16): path -> (mtime_ns,
# size, parsed dict). Module-level so it survives _DiskStore use
# across calls; keyed by full path, so a test that re-points
# ACCOUNT_DATA_DIR gets a fresh entry automatically.
_READ_CACHE: dict = {}
_CACHE_STATS = {"reads": 0, "hits": 0}


def store_cache_stats() -> dict:
    """Disk-read cache counters for /v1/health — counts only."""
    reads = _CACHE_STATS["reads"]
    return {"reads": reads,
            "hits": _CACHE_STATS["hits"],
            "hit_rate": round(_CACHE_STATS["hits"] / reads, 3)
                        if reads else 0.0}


class _DiskStore:
    """JSON files: accounts.json / otp_codes.json / sessions.json /
    account_meta.json under _data_dir(). Temp file + rename so a
    crash mid-write never corrupts the store.

    In-process read cache (memory upgrade, owner order 2026-12-16
    ~16:03 PKT): every /v1/answer loads the account memory (link
    read + account read, twice — memory_for_install AND
    address_for_install), each a whole-file JSON parse. Parsed files
    are cached by (path, mtime_ns, size); a write refreshes the
    entry. Reads return a shallow copy, so a caller mutating the
    top level (the only mutation pattern: data[key] = / pop) can
    never corrupt the cache; nested dicts are copied by callers
    before mutation (save_memory_for_install, set_address_for_install,
    save_data all dict() their inputs)."""

    def __init__(self):
        self._lock = threading.Lock()

    def _path(self, name: str) -> str:
        return os.path.join(_data_dir(), name)

    def _read(self, name: str) -> dict:
        path = self._path(name)
        try:
            st = os.stat(path)
        except OSError:
            _READ_CACHE.pop(path, None)
            return {}
        _CACHE_STATS["reads"] += 1
        ent = _READ_CACHE.get(path)
        if ent and ent[0] == st.st_mtime_ns and ent[1] == st.st_size:
            _CACHE_STATS["hits"] += 1
            return dict(ent[2])
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
                data = data if isinstance(data, dict) else {}
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {}
        _READ_CACHE[path] = (st.st_mtime_ns, st.st_size, data)
        return dict(data)

    def _write(self, name: str, data: dict) -> None:
        path = self._path(name)
        tmp = path + ".tmp"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.replace(tmp, path)
        try:
            st = os.stat(path)
        except OSError:
            _READ_CACHE.pop(path, None)
            return
        _READ_CACHE[path] = (st.st_mtime_ns, st.st_size, dict(data))

    def _update(self, name: str, key: str, value: dict | None) -> None:
        with self._lock:
            data = self._read(name)
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
            self._write(name, data)

    def get_account(self, gmail: str):
        return self._read("accounts.json").get(gmail)

    def put_account(self, account: dict) -> None:
        self._update("accounts.json", account["gmail"], account)

    def delete_account(self, gmail: str) -> None:
        self._update("accounts.json", gmail, None)

    def list_gmails(self) -> list:
        return sorted(self._read("accounts.json").keys())

    def list_accounts(self) -> list:
        return list(self._read("accounts.json").values())

    def get_otp(self, gmail: str):
        return self._read("otp_codes.json").get(gmail)

    def put_otp(self, record: dict) -> None:
        self._update("otp_codes.json", record["gmail"], record)

    def delete_otp(self, gmail: str) -> None:
        self._update("otp_codes.json", gmail, None)

    def get_login_attempts(self, gmail: str):
        return self._read("login_attempts.json").get(gmail)

    def put_login_attempts(self, record: dict) -> None:
        self._update("login_attempts.json", record["gmail"], record)

    def delete_login_attempts(self, gmail: str) -> None:
        self._update("login_attempts.json", gmail, None)

    def get_session(self, token_hash: str):
        return self._read("sessions.json").get(token_hash)

    def put_session(self, session: dict) -> None:
        self._update("sessions.json", session["token_hash"], session)

    def delete_session(self, token_hash: str) -> None:
        self._update("sessions.json", token_hash, None)

    def get_meta(self, key: str):
        return self._read("account_meta.json").get(key)

    def put_meta(self, key: str, value) -> None:
        with self._lock:
            data = self._read("account_meta.json")
            data[key] = value
            self._write("account_meta.json", data)

    def get_link(self, install_hash: str):
        return self._read("install_links.json").get(install_hash)

    def put_link(self, install_hash: str, link: dict) -> None:
        self._update("install_links.json", install_hash, link)


class _FirestoreStore:
    """Firestore collections: accounts / otp_codes / sessions /
    account_meta. Doc ids are hashes (no Gmail in a doc id)."""

    def get_account(self, gmail: str):
        return firestore_client.doc_get("accounts", _hash(gmail))

    def put_account(self, account: dict) -> None:
        firestore_client.doc_set("accounts", _hash(account["gmail"]),
                                 account)

    def delete_account(self, gmail: str) -> None:
        firestore_client.doc_delete("accounts", _hash(gmail))

    def list_gmails(self) -> list:
        docs = firestore_client.collection_docs("accounts")
        return sorted(d.get("gmail", "") for d in docs if d.get("gmail"))

    def list_accounts(self) -> list:
        return firestore_client.collection_docs("accounts")

    def get_otp(self, gmail: str):
        return firestore_client.doc_get("otp_codes", _hash(gmail))

    def put_otp(self, record: dict) -> None:
        firestore_client.doc_set("otp_codes", _hash(record["gmail"]),
                                 record)

    def delete_otp(self, gmail: str) -> None:
        firestore_client.doc_delete("otp_codes", _hash(gmail))

    def get_login_attempts(self, gmail: str):
        return firestore_client.doc_get("login_attempts", _hash(gmail))

    def put_login_attempts(self, record: dict) -> None:
        firestore_client.doc_set("login_attempts",
                                 _hash(record["gmail"]), record)

    def delete_login_attempts(self, gmail: str) -> None:
        firestore_client.doc_delete("login_attempts", _hash(gmail))

    def get_session(self, token_hash: str):
        return firestore_client.doc_get("sessions", token_hash)

    def put_session(self, session: dict) -> None:
        firestore_client.doc_set("sessions", session["token_hash"],
                                 session)

    def delete_session(self, token_hash: str) -> None:
        firestore_client.doc_delete("sessions", token_hash)

    def get_meta(self, key: str):
        doc = firestore_client.doc_get("account_meta", key)
        return (doc or {}).get("value") if doc else None

    def put_meta(self, key: str, value) -> None:
        firestore_client.doc_set("account_meta", key, {"value": value})

    def get_link(self, install_hash: str):
        return firestore_client.doc_get("install_links", install_hash)

    def put_link(self, install_hash: str, link: dict) -> None:
        firestore_client.doc_set("install_links", install_hash, link)


_DISK_STORE = _DiskStore()
_FS_STORE = _FirestoreStore()


def _store():
    try:
        if firestore_client.available():
            return _FS_STORE
    except Exception:
        pass
    return _DISK_STORE


def store_mode() -> str:
    """'firestore' — durable across redeploys. 'disk' — local files."""
    try:
        if firestore_client.available():
            return "firestore"
    except Exception:
        pass
    return "disk"


# ---------------------------------------------------------------------------
# Accounts: one Gmail = one account.
# ---------------------------------------------------------------------------

def list_accounts() -> list:
    """Every account dict (admin Users view). Never raises."""
    try:
        docs = _store().list_accounts()
        return [d for d in (docs or []) if isinstance(d, dict)]
    except Exception:
        return []


def normalize_country(value) -> str | None:
    """Coarse country for the admin Users view: an ISO 3166-1
    alpha-2 code ("PK", "US", ...) or None. The app sends it from
    the device SIM/locale — the server NEVER geo-locates an IP and
    never stores anything finer than the country. Garbage in ->
    None out, never guessed."""
    if not value or not isinstance(value, str):
        return None
    v = value.strip().upper()
    if re.fullmatch(r"[A-Z]{2}", v):
        return v
    return None


def normalize_display_name(value) -> str | None:
    """The name the user chose for themselves (Settings >
    display_name). Plain text, max 50 chars. None when missing /
    invalid — never substitute the Gmail local-part."""
    if not value or not isinstance(value, str):
        return None
    v = " ".join(value.strip().split())
    if not v or len(v) > 50:
        return None
    return v


def normalize_full_name(value) -> str | None:
    """The user's REAL full name (owner order 2026-12-16 ~12:35
    PKT: collected at Gmail signup, like on passport/ID, and
    taken from the Google profile on Google sign-up). Any script,
    max 100 chars, must contain at least one letter. None when
    missing / invalid — never guessed, never the Gmail
    local-part."""
    if not value or not isinstance(value, str):
        return None
    v = " ".join(value.strip().split())
    if not v or len(v) > 100:
        return None
    if not any(ch.isalpha() for ch in v):
        return None
    return v


def display_name_for_account(account: dict) -> str | None:
    """Display name for the admin Users view: the name the user
    set in Settings first, else the REAL full name from signup,
    else the name they stated in chat (memory), else None."""
    if not isinstance(account, dict):
        return None
    data = account.get("data") or {}
    name = normalize_display_name(
        (data.get("settings") or {}).get("display_name"))
    if name:
        return name
    name = normalize_full_name(account.get("full_name"))
    if name:
        return name
    mem = data.get("memory") or {}
    return normalize_display_name(mem.get("name"))


def country_for_account(account: dict) -> str | None:
    """Coarse country for the admin Users view (see
    normalize_country). None when the app never sent one."""
    if not isinstance(account, dict):
        return None
    data = account.get("data") or {}
    return normalize_country((data.get("settings") or {}).get("country"))


def get_account(gmail: str):
    """The account for a Gmail (canonicalised), or None. Also
    heals legacy duplicates: an account created before the
    canonical fix under a dotted / +tagged / googlemail key is
    found by scanning for the same canonical form and re-keyed
    under the canonical Gmail, so its data is never lost and
    never duplicated again."""
    norm = normalize_gmail(gmail)
    if norm is None:
        return None
    store = _store()
    account = store.get_account(norm)
    if account is not None:
        return account
    return _heal_legacy_account(store, norm)


def _heal_legacy_account(store, canonical: str):
    """Find an account stored under a pre-canonical key (dots /
    +tag / googlemail) whose canonical form matches, re-key it
    under the canonical Gmail, and return it. None when no such
    account exists. Best-effort; never raises."""
    try:
        for acc in (store.list_accounts() or []):
            if not isinstance(acc, dict) or not acc.get("gmail"):
                continue
            if acc["gmail"] == canonical:
                continue
            if canonical_gmail(acc["gmail"]) == canonical:
                healed = dict(acc)
                healed["gmail"] = canonical
                if not healed.get("gmail_display"):
                    healed["gmail_display"] = acc["gmail"]
                store.put_account(healed)
                try:
                    store.delete_account(acc["gmail"])
                except Exception:
                    pass
                return healed
    except Exception:
        pass
    return None


def account_exists(gmail: str) -> bool:
    """True when this Gmail (any typed form) already has an
    account — the v1.16.30 login screen uses this to show LOGIN
    instead of SIGNUP for a returning Gmail."""
    return get_account(gmail) is not None


def _get_or_create_account(gmail: str, install_id: str,
                           full_name: str | None = None) -> dict:
    """The single account for this Gmail — created once, then
    returned unchanged on every later login (no duplicates, ever).
    The install_id is linked (a reinstall links a new one).
    full_name (owner order 2026-12-16 ~12:35 PKT: the real full
    name, collected at signup / from the Google profile) is stored
    on creation; on an existing account it is filled only when
    empty — a later login never overwrites the signup-time name."""
    norm = normalize_gmail(gmail)
    store = _store()
    account = store.get_account(norm) or _heal_legacy_account(store, norm)
    now = _now()
    if account is None:
        account = {
            "account_id": str(uuid.uuid4()),
            "gmail": norm,
            "gmail_display": gmail.strip(),
            "full_name": normalize_full_name(full_name),
            "created_at": _iso(now),
            "last_login_at": None,
            "install_ids": [],
            "data": dict(_DEFAULT_DATA),
            "data_updated_at": None,
        }
        is_new = True
    else:
        is_new = False
        if not account.get("full_name"):
            filled = normalize_full_name(full_name)
            if filled:
                account["full_name"] = filled
    account["last_login_at"] = _iso(now)
    ids = account.get("install_ids") or []
    if install_id and install_id not in ids:
        ids.append(install_id)
    account["install_ids"] = ids
    store.put_account(account)
    if install_id:
        # Install -> account link (one doc read to resolve the
        # account for an install_id — the pipeline's memory path
        # uses this on every answer, so it must not scan accounts).
        try:
            store.put_link(_hash(install_id),
                           {"account_id": account["account_id"],
                            "gmail": norm})
        except Exception:
            pass
    account["_is_new"] = is_new
    return account


# ---------------------------------------------------------------------------
# OTP: send + verify.
# ---------------------------------------------------------------------------

def send_otp(gmail: str, install_id: str = "") -> dict:
    """Send a 6-digit login code to the Gmail. Returns
    {"ok": True, "resend_after_s": 60, "account_exists": bool} or
    {"ok": False, "error": "invalid_gmail" | "rate_limited" |
    "email_not_configured" | "send_failed", "retry_after_s": ...}.
    "account_exists" tells the app whether this is a LOGIN (True —
    the Gmail already has an account, never show signup again) or
    a first SIGNUP (False). The code is NEVER in the response —
    it travels only inside the email."""
    norm = normalize_gmail(gmail)
    if norm is None:
        return {"ok": False, "error": "invalid_gmail"}
    store = _store()
    # account_exists (not a raw store lookup): a legacy dotted
    # account (muz.a.mil@gmail.com) must report exists=True on
    # send — and get_account() heals it onto the canonical key.
    exists = account_exists(gmail)
    now = _now()
    rec = store.get_otp(norm) or {}
    sends = [t for t in (rec.get("sends_hour") or [])
             if now - float(t) < 3600]
    if len(sends) >= OTP_SENDS_PER_HOUR:
        oldest = min(sends)
        return {"ok": False, "error": "rate_limited",
                "retry_after_s": int(3600 - (now - oldest)) + 1}
    last_sent = rec.get("last_sent_at")
    if last_sent is not None and now - float(last_sent) < OTP_RESEND_COOLDOWN_S:
        return {"ok": False, "error": "rate_limited",
                "retry_after_s": int(
                    OTP_RESEND_COOLDOWN_S - (now - float(last_sent))) + 1}
    code = _new_code()
    ok, err = mailer.send_otp_email(norm, code)
    if not ok:
        return {"ok": False, "error": err or "send_failed"}
    sends.append(now)
    store.put_otp({
        "gmail": norm,
        "code_hash": _hash(code),
        "expires_at": now + OTP_TTL_S,
        "attempts": 0,
        "created_at": now,
        "last_sent_at": now,
        "sends_hour": sends,
    })
    return {"ok": True, "resend_after_s": OTP_RESEND_COOLDOWN_S,
            "account_exists": exists}


def _issue_session(account: dict, install_id: str) -> dict:
    """Create a 30-day session for an already-authenticated
    account (OTP-verified or Google-verified) and return the
    login payload. Shared by verify_otp and google_login so both
    auth methods return the same shape."""
    now = _now()
    store = _store()
    token = secrets.token_urlsafe(32)
    store.put_session({
        "token_hash": _hash(token),
        "account_id": account["account_id"],
        "gmail": account["gmail"],
        "install_id": install_id or "",
        "created_at": now,
        "expires_at": now + SESSION_TTL_S,
    })
    return {"ok": True, "session_token": token,
            "account_id": account["account_id"],
            "gmail": account["gmail"],
            "full_name": account.get("full_name"),
            "is_new_account": bool(account.get("_is_new")),
            "expires_at": _iso(now + SESSION_TTL_S)}


def _consume_otp_code(norm: str, code: str) -> dict:
    """Check a 6-digit code against the stored hash and CONSUME it
    on success (one use). Shared by verify_otp (login/signup) and
    reset_password (forgot-password) so both enforce the same
    expiry / attempts rules. Returns {"ok": True} or the failure
    dict (invalid_code / no_code / expired / too_many_attempts)."""
    code = (code or "").strip()
    if not re.fullmatch(r"\d{6}", code or ""):
        return {"ok": False, "error": "invalid_code"}
    store = _store()
    rec = store.get_otp(norm)
    if rec is None:
        return {"ok": False, "error": "no_code"}
    now = _now()
    if now > float(rec.get("expires_at") or 0):
        store.delete_otp(norm)
        return {"ok": False, "error": "expired"}
    attempts = int(rec.get("attempts") or 0)
    if attempts >= OTP_MAX_ATTEMPTS:
        return {"ok": False, "error": "too_many_attempts"}
    if _hash(code) != rec.get("code_hash"):
        rec["attempts"] = attempts + 1
        store.put_otp(rec)
        if rec["attempts"] >= OTP_MAX_ATTEMPTS:
            return {"ok": False, "error": "too_many_attempts"}
        return {"ok": False, "error": "invalid_code",
                "attempts_left": OTP_MAX_ATTEMPTS - rec["attempts"]}
    store.delete_otp(norm)
    return {"ok": True}


def verify_otp(gmail: str, code: str, install_id: str = "",
               full_name: str | None = None) -> dict:
    """Verify the code. On success returns {"ok": True,
    "session_token", "account_id", "gmail", "full_name",
    "is_new_account", "expires_at"}; on failure {"ok": False,
    "error": "invalid_gmail" | "no_code" | "expired" |
    "too_many_attempts" | "invalid_code"}. A verified code is
    consumed (one use).

    OTP AT SIGNUP IS MANDATORY (owner order 2026-12-16 ~12:35
    PKT): the account is created HERE, only after the code
    verifies — send_otp never creates an account, so an unverified
    signup leaves nothing behind. full_name (the real full name
    collected at signup) is stored with the new account."""
    norm = normalize_gmail(gmail)
    if norm is None:
        return {"ok": False, "error": "invalid_gmail"}
    consumed = _consume_otp_code(norm, code)
    if not consumed.get("ok"):
        return consumed
    account = _get_or_create_account(norm, install_id or "",
                                     full_name=full_name)
    _note_auth_method(account, "otp")
    out = _issue_session(account, install_id or "")
    out["auth_method"] = "otp"
    return out


def google_login(gmail: str, full_name: str | None,
                 install_id: str = "",
                 google_sub: str | None = None) -> dict:
    """Login / signup with a Google-verified Gmail (owner order
    2026-12-16 ~12:35 PKT: "Sign up with Google"). The Gmail here
    MUST already be verified by google_auth.verify_id_token —
    this function never trusts a raw client claim. Same
    one-Gmail-one-account rule as OTP: an existing Gmail returns
    its ONE account (login, is_new_account False, data safe);
    a new Gmail creates exactly one account, with the real full
    name from the Google profile. Returns the same payload shape
    as verify_otp, plus auth_method + account_exists."""
    norm = normalize_gmail(gmail)
    if norm is None:
        return {"ok": False, "error": "invalid_gmail"}
    account = _get_or_create_account(norm, install_id or "",
                                     full_name=full_name)
    if google_sub:
        account["google_sub"] = google_sub
        _store().put_account(account)
    _note_auth_method(account, "google")
    out = _issue_session(account, install_id or "")
    out["auth_method"] = "google"
    out["account_exists"] = not bool(account.get("_is_new"))
    return out


# ---------------------------------------------------------------------------
# Passwords: Gmail + password signup / login / OTP reset.
# Owner order 2026-12-16 ~12:49 PKT (login spec update #2): login
# and signup each support THREE ways — Google, Gmail+OTP,
# Gmail+password. One Gmail = one account ACROSS all methods: a
# Gmail that signed up with a password cannot sign up again with
# Google/OTP (and vice versa) — it goes to the login path.
# Passwords are stored ONLY as bcrypt hashes (never plaintext,
# never in logs — no code path here ever logs a password value).
# ---------------------------------------------------------------------------

def password_available() -> bool:
    """True when bcrypt is importable (requirements.txt pins it).
    When False the password endpoints answer 503, never a
    plaintext fallback."""
    return _bcrypt is not None


def validate_password(password) -> str | None:
    """None when the password is acceptable, else the error code
    ("password_too_short" | "password_too_long" | "invalid_password").
    Minimum length 8 (owner order); max 72 bytes (bcrypt limit)."""
    if not password or not isinstance(password, str):
        return "invalid_password"
    if len(password) < PASSWORD_MIN_LEN:
        return "password_too_short"
    if len(password.encode("utf-8")) > PASSWORD_MAX_LEN_BYTES:
        return "password_too_long"
    return None


def _hash_password(password: str) -> str:
    return _bcrypt.hashpw(password.encode("utf-8"),
                          _bcrypt.gensalt()).decode("ascii")


def _check_password(password: str, stored_hash: str) -> bool:
    try:
        return _bcrypt.checkpw(password.encode("utf-8"),
                               stored_hash.encode("ascii"))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Admin Panel Users view — safe Firestore `users` records (owner order
# 2026-12-16 ~16:15 PKT): the panel's Users list was EMPTY (manual
# records only). The panel reads Firestore with the public web key,
# so on every signup AND login the server upserts a SAFE record to
# collection `users` — Gmail + the name the user set ONLY. The panel
# can then list real users without ever seeing a password, DOB,
# phone number, chat text or API key. Written with the Admin SDK
# (bypasses Firestore rules); the panel reads through the public
# `users` rule (read: true, write: false — same pattern as kb).
# Best-effort: when Firestore is off the write is a no-op and the
# account itself is unaffected (the disk store keeps working).
# ---------------------------------------------------------------------------

USER_RECORD_COLLECTION = "users"

_USER_RECORD_FIELDS = {"email", "name", "provider", "joined",
                       "lastActive", "country"}

_PROVIDER_LABELS = {"otp": "otp", "google": "google",
                    "password": "password"}


def build_user_record(account: dict) -> dict | None:
    """The SAFE panel record for one account: email, name,
    provider, joined, lastActive, country — and NOTHING else.
    No password (not even a hash), no DOB, no phone, no chat
    text, no install ids, no API keys. None when the account
    has no usable Gmail."""
    if not isinstance(account, dict):
        return None
    gmail = account.get("gmail")
    if not gmail or not isinstance(gmail, str):
        return None
    methods = account.get("auth_methods") or []
    provider = None
    for m in reversed(methods):
        if m in _PROVIDER_LABELS:
            provider = _PROVIDER_LABELS[m]
            break
    record = {
        "email": gmail,
        "name": display_name_for_account(account),
        "joined": account.get("created_at"),
        "lastActive": (account.get("last_login_at")
                       or account.get("created_at")),
    }
    if provider:
        record["provider"] = provider
    country = country_for_account(account)
    if country:
        record["country"] = country
    return record


def sync_user_record(account: dict) -> bool:
    """Upsert the safe panel record to Firestore `users` (doc id
    is the sha1 of the Gmail — no Gmail in a doc id, same as the
    `accounts` collection). Returns False when Firestore is off
    or the write fails; never raises, never touches the account."""
    try:
        record = build_user_record(account)
        if record is None:
            return False
        return bool(firestore_client.doc_set(
            USER_RECORD_COLLECTION, _hash(record["email"]), record))
    except Exception:
        return False


def user_count() -> int:
    """Number of accounts (any store) — health endpoint only."""
    try:
        return len(list_accounts())
    except Exception:
        return 0


def _note_auth_method(account: dict, method: str) -> None:
    """Record that this account has used an auth method ("otp" /
    "google" / "password") — informational only, used by the admin
    view and by the one-Gmail rule. Best-effort; never raises."""
    try:
        methods = account.get("auth_methods") or []
        if method not in methods:
            methods = list(methods) + [method]
        account["auth_methods"] = methods
        _store().put_account(account)
    except Exception:
        pass
    # Every login/signup refreshes the safe panel record (email +
    # name + provider + lastActive) in Firestore `users`.
    sync_user_record(account)


def _record_login_fail(norm: str) -> dict:
    """One failed password attempt. Returns the updated record.
    At LOGIN_MAX_FAILS the Gmail locks for LOGIN_LOCKOUT_S."""
    store = _store()
    now = _now()
    rec = store.get_login_attempts(norm) or {"gmail": norm, "fails": 0,
                                            "locked_until": None}
    rec["fails"] = int(rec.get("fails") or 0) + 1
    if rec["fails"] >= LOGIN_MAX_FAILS:
        rec["locked_until"] = now + LOGIN_LOCKOUT_S
    store.put_login_attempts(rec)
    return rec


def _clear_login_attempts(norm: str) -> None:
    try:
        _store().delete_login_attempts(norm)
    except Exception:
        pass


def _lockout_remaining(norm: str):
    """Seconds left on the password lockout, or 0 when not locked."""
    try:
        rec = _store().get_login_attempts(norm) or {}
        until = rec.get("locked_until")
        if until is None:
            return 0
        return max(0, int(float(until) - _now()))
    except Exception:
        return 0


def password_signup(gmail: str, full_name: str | None,
                    password: str, install_id: str = "") -> dict:
    """Signup with Gmail + full name + password. Returns the same
    session payload as verify_otp on success, plus
    auth_method="password". An EXISTING Gmail returns
    {"ok": False, "error": "account_exists"} — never a second
    account, never an overwrite of the existing password: the app
    shows its "Already have an account? Log in" path and the user
    logs in instead (owner order: the server must accept a login
    right after a signup attempt on an existing Gmail)."""
    if not password_available():
        return {"ok": False, "error": "password_unavailable"}
    norm = normalize_gmail(gmail)
    if norm is None:
        return {"ok": False, "error": "invalid_gmail"}
    name = normalize_full_name(full_name)
    if name is None:
        return {"ok": False, "error": "invalid_full_name"}
    pw_err = validate_password(password)
    if pw_err:
        return {"ok": False, "error": pw_err}
    if get_account(norm) is not None:
        return {"ok": False, "error": "account_exists",
                "account_exists": True}
    account = _get_or_create_account(norm, install_id or "",
                                     full_name=name)
    account["password_hash"] = _hash_password(password)
    _store().put_account(account)
    _note_auth_method(account, "password")
    out = _issue_session(account, install_id or "")
    out["auth_method"] = "password"
    out["account_exists"] = False
    return out


def password_login(gmail: str, password: str,
                   install_id: str = "") -> dict:
    """Login with Gmail + password. On success the session payload
    (auth_method="password"). On failure {"ok": False, "error":
    "invalid_credentials"} — the SAME error for an unknown Gmail,
    an account with no password, and a wrong password, so the
    endpoint never reveals whether a Gmail exists or has a
    password. 5 fails lock the Gmail for 15 minutes
    ("account_locked" + retry_after_s)."""
    if not password_available():
        return {"ok": False, "error": "password_unavailable"}
    norm = normalize_gmail(gmail)
    if norm is None:
        return {"ok": False, "error": "invalid_gmail"}
    if not password or not isinstance(password, str):
        return {"ok": False, "error": "invalid_credentials"}
    remaining = _lockout_remaining(norm)
    if remaining > 0:
        return {"ok": False, "error": "account_locked",
                "retry_after_s": remaining}
    account = get_account(norm)
    stored = (account or {}).get("password_hash")
    if not stored or not _check_password(password, stored):
        rec = _record_login_fail(norm)
        if int(rec.get("fails") or 0) >= LOGIN_MAX_FAILS:
            return {"ok": False, "error": "account_locked",
                    "retry_after_s": LOGIN_LOCKOUT_S}
        return {"ok": False, "error": "invalid_credentials",
                "attempts_left": LOGIN_MAX_FAILS - int(rec["fails"])}
    _clear_login_attempts(norm)
    account = _get_or_create_account(norm, install_id or "")
    _note_auth_method(account, "password")
    out = _issue_session(account, install_id or "")
    out["auth_method"] = "password"
    out["account_exists"] = True
    return out


def reset_password(gmail: str, code: str, new_password: str,
                   install_id: str = "") -> dict:
    """Forgot-password via Gmail OTP reset (owner order 2026-12-16
    ~12:49 PKT): the app first sends a code with the existing
    POST /v1/auth/otp/send, then calls this endpoint with the
    code + the new password. The code is verified with the same
    expiry/attempts/one-use rules as login. The account must
    already exist (a reset never creates one); a Google-only or
    OTP-only account GAINS a password this way. On success the
    user is logged straight in (session payload) and any password
    lockout is cleared."""
    if not password_available():
        return {"ok": False, "error": "password_unavailable"}
    norm = normalize_gmail(gmail)
    if norm is None:
        return {"ok": False, "error": "invalid_gmail"}
    pw_err = validate_password(new_password)
    if pw_err:
        return {"ok": False, "error": pw_err}
    account = get_account(norm)
    if account is None:
        return {"ok": False, "error": "account_not_found"}
    consumed = _consume_otp_code(norm, code)
    if not consumed.get("ok"):
        return consumed
    account["password_hash"] = _hash_password(new_password)
    _store().put_account(account)
    _note_auth_method(account, "password")
    _clear_login_attempts(norm)
    out = _issue_session(account, install_id or "")
    out["auth_method"] = "password"
    out["account_exists"] = True
    return out


# ---------------------------------------------------------------------------
# Sessions + per-account data.
# ---------------------------------------------------------------------------

def get_account_by_token(token: str):
    """The account for a session token, or None (bad/expired)."""
    if not token or not isinstance(token, str):
        return None
    store = _store()
    sess = store.get_session(_hash(token.strip()))
    if sess is None:
        return None
    if _now() > float(sess.get("expires_at") or 0):
        store.delete_session(_hash(token.strip()))
        return None
    return store.get_account(sess.get("gmail") or "")


def logout(token: str) -> bool:
    """Invalidate one session token. Returns False when unknown."""
    if not token or not isinstance(token, str):
        return False
    store = _store()
    if store.get_session(_hash(token.strip())) is None:
        return False
    store.delete_session(_hash(token.strip()))
    return True


def save_data(account_id: str, data: dict) -> dict:
    """Replace the account's data blob (chats / memory / settings /
    voice). Returns {"ok": True, "updated_at": ...} or
    {"ok": False, "error": ...}. The blob is stored opaquely, with
    a 2 MB cap."""
    if not isinstance(data, dict):
        return {"ok": False, "error": "invalid_data"}
    try:
        size = len(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        return {"ok": False, "error": "invalid_data"}
    if size > DATA_MAX_BYTES:
        return {"ok": False, "error": "data_too_large"}
    store = _store()
    account = None
    for gmail in store.list_gmails():
        acc = store.get_account(gmail)
        if acc and acc.get("account_id") == account_id:
            account = acc
            break
    if account is None:
        return {"ok": False, "error": "account_not_found"}
    merged = dict(_DEFAULT_DATA)
    merged.update({k: data.get(k, merged[k]) for k in _DEFAULT_DATA})
    for k, v in data.items():
        if k not in merged:
            merged[k] = v
    account["data"] = merged
    # Full-name edit via Settings (owner order 2026-12-16 ~12:35
    # PKT): settings.full_name is an explicit user correction, so
    # it overwrites the signup-time name on the account record.
    settings = merged.get("settings") or {}
    if isinstance(settings, dict) and settings.get("full_name"):
        fixed = normalize_full_name(settings.get("full_name"))
        if fixed:
            account["full_name"] = fixed
    account["data_updated_at"] = _iso(_now())
    # Durable chat archive: rebuild the per-chat summaries from
    # the synced chats on every save, so old chats are remembered
    # by topic even if the app later trims the verbatim list.
    _refresh_chat_summaries(account)
    store.put_account(account)
    # A Settings change (display name / country / full name) also
    # refreshes the safe panel record in Firestore `users`.
    sync_user_record(account)
    return {"ok": True, "updated_at": account["data_updated_at"]}


def load_data(account_id: str) -> dict:
    """The account's data blob for restore (or the empty defaults
    when nothing was saved yet)."""
    store = _store()
    for gmail in store.list_gmails():
        acc = store.get_account(gmail)
        if acc and acc.get("account_id") == account_id:
            data = acc.get("data") or {}
            merged = dict(_DEFAULT_DATA)
            merged.update(data)
            return {"data": merged,
                    "updated_at": acc.get("data_updated_at")}
    return {"data": dict(_DEFAULT_DATA), "updated_at": None}


# ---------------------------------------------------------------------------
# Per-account CHAT ARCHIVE + per-chat summaries (owner follow-up
# 2026-12-16 ~16:20 PKT): memory must NOT be just the name — ALL
# old chats must be remembered. The app already syncs its verbatim
# chats opaquely in data["chats"] (POST /v1/account/data) and
# restores them with GET /v1/account/data after a reinstall — that
# IS the verbatim archive, per-account, restored whole. But the
# blob has a 2 MB cap and the app may trim old chats, so on every
# save the server ALSO derives a bounded per-chat summary
# (data["chat_summaries"]: title + first-question snippet + key
# topics + turn count, newest 50) — the durable record of WHAT
# past chats were about, which survives trimming. The recall step
# reads past_chat_summaries_for_install(); the verbatim chats
# stay in the blob for full restore. Summaries live ONLY in the
# account blob (server-side, per-account) — never in the admin
# panel, never in health, never sent anywhere else.
# ---------------------------------------------------------------------------

_CHAT_SUMMARY_MAX = 50
_CHAT_SUMMARY_ABOUT_MAX = 200
_CHAT_SUMMARY_TITLE_MAX = 60
_CHAT_SUMMARY_TOPICS_MAX = 8

# Small multilingual stopword set for topic extraction (Roman
# Urdu / Urdu-script / English glue words — never topics).
_CHAT_STOPWORDS = frozenset([
    "kya", "hai", "hain", "mein", "main", "mera", "meri", "mere",
    "mujhe", "tum", "tumhe", "aap", "ka", "ki", "ke", "ko", "se",
    "aur", "batao", "bataiye", "karo", "karein", "chahiye", "theek",
    "acha", "accha", "nahi", "nahin", "bhai", "jan", "salam",
    "hello", "please", "the", "and", "for", "what", "how", "why",
    "when", "with", "this", "that", "tell", "about", "please",
])


def _chat_turn_texts(chat: dict) -> tuple[list, int]:
    """(user-visible texts, turn count) for one stored chat.
    Turns may be a list of {q/a}, {role/content} or plain strings
    — or just a NUMBER (older app shape) with no text at all."""
    turns = chat.get("turns")
    if isinstance(turns, int):
        return [], turns
    if not isinstance(turns, list):
        return [], 0
    texts = []
    for t in turns:
        if isinstance(t, dict):
            for key in ("q", "question", "user", "message",
                        "content", "text"):
                v = t.get(key)
                if isinstance(v, str) and v.strip():
                    texts.append(v.strip())
                    break
        elif isinstance(t, str) and t.strip():
            texts.append(t.strip())
    return texts, len(turns)


def _chat_topics(texts: list) -> list:
    """Most frequent distinctive words across the chat's texts
    (lowercased, length >= 4, stopwords removed). Heuristic only
    — a recall aid, never a verdict about the chat."""
    counts = {}
    order = []
    for text in texts:
        for word in re.findall(r"[^\W\d_]+", text.lower(),
                               flags=re.UNICODE):
            if len(word) < 4 or word in _CHAT_STOPWORDS:
                continue
            if word not in counts:
                counts[word] = 0
                order.append(word)
            counts[word] += 1
    ranked = sorted(order, key=lambda w: (-counts[w], order.index(w)))
    return ranked[:_CHAT_SUMMARY_TOPICS_MAX]


def build_chat_summary(chat: dict, index: int = 0) -> dict | None:
    """One durable summary for one stored chat: title, a short
    'about' snippet (the first user message), key topics, turn
    count. None for a non-dict entry. Never raises."""
    if not isinstance(chat, dict):
        return None
    try:
        texts, n_turns = _chat_turn_texts(chat)
        title = (chat.get("title") or "").strip()
        if not title and texts:
            title = texts[0]
        if not title:
            title = f"Chat {index + 1}"
        summary = {
            "title": title[:_CHAT_SUMMARY_TITLE_MAX],
            "about": (texts[0][:_CHAT_SUMMARY_ABOUT_MAX]
                      if texts else ""),
            "topics": _chat_topics(texts),
            "turns": n_turns,
        }
        for key in ("created_at", "updated_at"):
            if chat.get(key):
                summary[key] = chat[key]
        return summary
    except Exception:
        return None


def _refresh_chat_summaries(account: dict) -> None:
    """Rebuild data["chat_summaries"] + data["chat_archive_meta"]
    from data["chats"] (newest 50). Called on every save_data so
    the durable record never goes stale. Never raises."""
    try:
        data = account.get("data") or {}
        chats = data.get("chats")
        if not isinstance(chats, list):
            return
        summaries = [build_chat_summary(c, i)
                     for i, c in enumerate(chats)
                     if isinstance(c, dict)]
        summaries = [s for s in summaries if s is not None]
        kept = summaries[-_CHAT_SUMMARY_MAX:]
        data["chat_summaries"] = kept
        data["chat_archive_meta"] = {
            "total_chats": len(summaries),
            "total_turns": sum(s.get("turns") or 0 for s in summaries),
            "updated_at": account.get("data_updated_at"),
        }
    except Exception:
        pass


def past_chat_summaries_for_install(install_id: str) -> list:
    """The account's durable per-chat summaries for this install
    ([] when none). The recall step reads these so the bot
    remembers what past chats were about — topics + key points,
    not just the name. Per-account: never another user's
    summaries. Never raises."""
    acc = get_account_by_install_id(install_id)
    if not acc:
        return []
    summaries = (acc.get("data") or {}).get("chat_summaries")
    if not isinstance(summaries, list):
        return []
    return [dict(s) for s in summaries if isinstance(s, dict)]


def forget_chat_history_for_install(install_id: str,
                                    title: str | None = None) -> bool:
    """Forget the account's chat history for this install: one
    chat (by title, case-insensitive) or the WHOLE archive +
    summaries when title is None. The summaries are rebuilt from
    the remaining chats on save, so a forgotten chat leaves no
    trace. Best-effort; never raises. False when no account /
    nothing stored."""
    acc = get_account_by_install_id(install_id)
    if not acc:
        return False
    try:
        data = dict(acc.get("data") or {})
        chats = data.get("chats")
        if not isinstance(chats, list) or not chats:
            if not data.get("chat_summaries"):
                return False
            data["chat_summaries"] = []
            data["chat_archive_meta"] = {"total_chats": 0,
                                         "total_turns": 0,
                                         "updated_at": None}
            return bool(save_data(acc["account_id"], data).get("ok"))
        if title is None:
            data["chats"] = []
        else:
            want = " ".join(str(title).strip().split()).lower()
            kept = [c for c in chats
                    if not isinstance(c, dict)
                    or " ".join(str(c.get("title") or "")
                                .strip().split()).lower() != want]
            if len(kept) == len(chats):
                return False
            data["chats"] = kept
        return bool(save_data(acc["account_id"], data).get("ok"))
    except Exception:
        return False


def chat_archive_stats() -> dict:
    """Counts only (health endpoint): how many accounts have
    chats, total chats, total summaries. Never any chat text,
    title or topic."""
    try:
        accounts_with = 0
        total_chats = 0
        total_summaries = 0
        for acc in list_accounts():
            data = (acc or {}).get("data") or {}
            chats = data.get("chats")
            summaries = data.get("chat_summaries")
            if isinstance(chats, list) and chats:
                accounts_with += 1
                total_chats += len(chats)
            if isinstance(summaries, list):
                total_summaries += len(summaries)
        return {"accounts_with_chats": accounts_with,
                "total_chats": total_chats,
                "total_summaries": total_summaries}
    except Exception:
        return {"accounts_with_chats": 0, "total_chats": 0,
                "total_summaries": 0}


# ---------------------------------------------------------------------------
# Cross-chat memory + "what PakGPT calls you" (owner order 2026-12-16
# ~10:12 PKT). The per-install session facts (app/session_store.py)
# live on the container's disk and are wiped by every Railway
# redeploy — that is why a new chat forgot the user's name. The
# account is the durable copy: every answer mirrors the merged
# facts into data["memory"] here (app/answer.py), and the pipeline
# loads them back when the disk record is gone (app/pipeline.py).
# "address_as" (Boss / Sir / Brother / custom) lives in
# data["settings"] so the app Settings screen can change it; a
# title stated in chat ("Mujhe Boss bulao") is written there too.
# ---------------------------------------------------------------------------

_KNOWN_TITLES = {"boss": "Boss", "sir": "Sir", "brother": "Brother",
                 "bhai jan": "Bhai Jan", "bhai": "Bhai"}


def normalize_address(value) -> str | None:
    """Canonical form of 'what PakGPT calls you': a known title
    (Boss/Sir/Brother/Bhai Jan/Bhai) or a custom name (letters,
    spaces, hyphens, apostrophes; max 30 chars). None when invalid."""
    if not value or not isinstance(value, str):
        return None
    v = " ".join(str(value).strip().split())
    if not v or len(v) > 30:
        return None
    known = _KNOWN_TITLES.get(v.lower())
    if known:
        return known
    if not re.fullmatch(r"[A-Za-z][A-Za-z .'\-]*", v):
        return None
    return v.title()


def get_account_by_install_id(install_id: str):
    """The account linked to this install_id (via install_links),
    or None. One link read + one account read — no scans."""
    if not install_id or not isinstance(install_id, str):
        return None
    try:
        link = _store().get_link(_hash(install_id))
    except Exception:
        return None
    if not isinstance(link, dict) or not link.get("gmail"):
        return None
    try:
        return _store().get_account(link["gmail"])
    except Exception:
        return None


def memory_for_install(install_id: str) -> dict:
    """The account's durable memory facts for this install
    ({} when no account / nothing stored)."""
    acc = get_account_by_install_id(install_id)
    if not acc:
        return {}
    mem = (acc.get("data") or {}).get("memory")
    return dict(mem) if isinstance(mem, dict) else {}


def save_memory_for_install(install_id: str, facts: dict) -> bool:
    """Merge session facts into the account's durable memory.
    Per-key merge (prefs merge key-wise); never raises."""
    acc = get_account_by_install_id(install_id)
    if not acc or not isinstance(facts, dict):
        return False
    try:
        data = dict(acc.get("data") or {})
        mem = dict(data.get("memory") or {})
        for key, value in facts.items():
            if key == "prefs" and isinstance(value, dict):
                prefs = dict(mem.get("prefs") or {})
                prefs.update(value)
                mem["prefs"] = prefs
            else:
                mem[key] = value
        data["memory"] = mem
        return bool(save_data(acc["account_id"], data).get("ok"))
    except Exception:
        return False


def clear_memory_for_install(install_id: str, key: str | None = None) -> bool:
    """Forget account memory for this install: one fact key, or the
    whole memory when key is None.

    Memory bug (2026-12-16): a "bhool jao" cleared the disk session
    store, but the account's durable memory kept the fact — and the
    pipeline reloads account memory when the disk record is gone —
    so the name came back in the next chat after being forgotten.
    The forget path must clear BOTH copies (app/answer.py calls
    this alongside the disk clear). The address_as SETTING is not
    memory and survives; only data["memory"] is touched.
    A dotted key (``people.ami``) drops one named person from the
    people dict; the dict itself is dropped when it becomes empty.
    Returns False when no account / nothing stored. Never raises."""
    acc = get_account_by_install_id(install_id)
    if not acc:
        return False
    try:
        data = dict(acc.get("data") or {})
        mem = dict(data.get("memory") or {})
        if not mem:
            return False
        if key is None:
            mem = {}
        elif "." in key:
            top, sub = key.split(".", 1)
            if not isinstance(mem.get(top), dict) \
                    or sub not in mem[top]:
                return False
            mem[top] = {k: v for k, v in mem[top].items()
                        if k != sub}
            if not mem[top]:
                mem.pop(top, None)
        else:
            if key not in mem:
                return False
            mem.pop(key, None)
        data["memory"] = mem
        return bool(save_data(acc["account_id"], data).get("ok"))
    except Exception:
        return False


def address_for_install(install_id: str) -> str | None:
    """What PakGPT calls this user: the account setting first,
    else a title stated in chat and mirrored into memory prefs."""
    acc = get_account_by_install_id(install_id)
    if not acc:
        return None
    data = acc.get("data") or {}
    addr = normalize_address((data.get("settings") or {}).get(
        "address_as"))
    if addr:
        return addr
    mem = data.get("memory") or {}
    return normalize_address((mem.get("prefs") or {}).get("address_as"))


def set_address_for_install(install_id: str, value) -> bool:
    """Set the account's address_as (user-changeable in Settings
    or by saying it in chat). Returns False when invalid / no
    account. Never raises."""
    addr = normalize_address(value)
    if addr is None:
        return False
    acc = get_account_by_install_id(install_id)
    if not acc:
        return False
    try:
        data = dict(acc.get("data") or {})
        settings = dict(data.get("settings") or {})
        settings["address_as"] = addr
        data["settings"] = settings
        return bool(save_data(acc["account_id"], data).get("ok"))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Occasional PakGPT emails (owner order 2026-12-16 ~10:09 PKT):
# sometimes — a few times a week at most, only when there is
# something real to share. Broadcasts are guarded server-side
# (min 72h between broadcasts); single-user emails are not.
# ---------------------------------------------------------------------------

def broadcast_allowed() -> tuple[bool, int]:
    """(allowed, retry_after_s) for a broadcast right now."""
    last = _store().get_meta("last_broadcast_at")
    if last is None:
        return True, 0
    gap = _now() - float(last)
    if gap >= BROADCAST_MIN_GAP_S:
        return True, 0
    return False, int(BROADCAST_MIN_GAP_S - gap) + 1


def send_announcement(subject: str, body: str, gmail: str | None = None,
                      broadcast: bool = False) -> dict:
    """Send one announcement email. Single-gmail sends go to that
    account's Gmail; broadcast=True sends to EVERY account (min
    72h gap enforced — a few times a week at most). Returns {"ok",
    "sent", "failed", "recipients"} or {"ok": False, "error": ...}."""
    subject = (subject or "").strip()
    body = (body or "").strip()
    if not subject or not body:
        return {"ok": False, "error": "empty_content"}
    store = _store()
    if broadcast:
        allowed, retry = broadcast_allowed()
        if not allowed:
            return {"ok": False, "error": "too_soon",
                    "retry_after_s": retry}
        targets = store.list_gmails()
        if not targets:
            return {"ok": False, "error": "no_accounts"}
    else:
        norm = normalize_gmail(gmail or "")
        if norm is None or store.get_account(norm) is None:
            return {"ok": False, "error": "account_not_found"}
        targets = [norm]
    sent, failed = 0, 0
    for target in targets:
        ok, _err = mailer.send_announcement_email(target, subject, body)
        if ok:
            sent += 1
        else:
            failed += 1
    if broadcast and sent:
        store.put_meta("last_broadcast_at", _now())
    return {"ok": True, "sent": sent, "failed": failed,
            "recipients": len(targets)}
