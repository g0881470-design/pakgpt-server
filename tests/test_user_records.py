"""Admin Panel Users view — safe Firestore `users` records
(owner order 2026-12-16 ~16:15 PKT): the panel's Users list was
EMPTY (manual records only). On every signup AND login the server
upserts a SAFE record (email + name + provider + joined +
lastActive + country) to Firestore collection `users` — never a
password, DOB, phone number, chat text or API key.

Run: .venv/bin/python -m pytest tests/test_user_records.py -q
"""
import hashlib
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import accounts as accounts_mod  # noqa: E402
from app import mailer as mailer_mod  # noqa: E402
from app import main as main_mod  # noqa: E402

INSTALL_A = "11111111-2222-3333-4444-555555555555"
INSTALL_B = "99999999-8888-7777-6666-555555555555"
AUTH_A = {"Authorization": f"Bearer {INSTALL_A}"}
GMAIL = "muzamil.test@gmail.com"
CANON = "muzamiltest@gmail.com"  # canonical: dots removed
GMAIL_2 = "second.test@gmail.com"
CANON_2 = "secondtest@gmail.com"
NAME = "Muzamil Hussain Gupchani"

ALLOWED_KEYS = {"email", "name", "provider", "joined",
                "lastActive", "country"}
FORBIDDEN_KEYS = {"password_hash", "password", "dob", "date_of_birth",
                  "phone", "phone_number", "chats", "chat", "memory",
                  "install_ids", "install_id", "google_sub",
                  "auth_methods", "account_id", "api_key", "data",
                  "gmail_display", "token", "session"}


@pytest.fixture
def tmp_accounts(monkeypatch, tmp_path):
    """Disk store in a temp dir; Firestore forced off."""
    monkeypatch.setenv("ACCOUNT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(accounts_mod.firestore_client, "available",
                        lambda: False)
    return tmp_path


@pytest.fixture
def mail_capture(monkeypatch):
    """Fake mailer: captures OTP codes."""
    captured = {"otp": {}}

    def _send_otp(to, code):
        captured["otp"][to] = code
        return True, None

    monkeypatch.setattr(mailer_mod, "send_otp_email", _send_otp)
    return captured


@pytest.fixture
def doc_capture(monkeypatch):
    """Fake Firestore doc_set: captures every write."""
    captured = []

    def _doc_set(collection, doc_id, data):
        captured.append((collection, doc_id, dict(data)))
        return True

    monkeypatch.setattr(accounts_mod.firestore_client, "doc_set",
                        _doc_set)
    return captured


@pytest.fixture(scope="module")
def client():
    return TestClient(main_mod.app)


def _login(gmail, install_id, captured):
    """Send + verify an OTP; returns the verify result dict."""
    res = accounts_mod.send_otp(gmail, install_id)
    assert res.get("ok"), res
    code = captured["otp"][accounts_mod.normalize_gmail(gmail)]
    out = accounts_mod.verify_otp(gmail, code, install_id,
                                  full_name=NAME)
    assert out.get("ok"), out
    return out


def _rich_account():
    """An account carrying everything the panel must NEVER see."""
    return {
        "account_id": "acc-1",
        "gmail": CANON,
        "gmail_display": GMAIL,
        "full_name": NAME,
        "created_at": "2026-12-16T10:00:00Z",
        "last_login_at": "2026-12-16T11:00:00Z",
        "install_ids": [INSTALL_A],
        "password_hash": "$2b$12$never_in_a_panel_record",
        "google_sub": "123456789",
        "auth_methods": ["otp", "google"],
        "data": {
            "chats": [{"title": "private chat",
                       "turns": [{"q": "secret", "a": "secret"}]}],
            "memory": {"name": "Muzamil", "secret_fact": "x"},
            "settings": {"country": "pk",
                         "display_name": "Muzamil"},
            "voice": "fasih",
        },
    }


# ---------------------------------------------------------------------------
# The record shape: safe fields only
# ---------------------------------------------------------------------------

def test_build_record_only_safe_fields():
    rec = accounts_mod.build_user_record(_rich_account())
    assert rec is not None
    assert set(rec.keys()) <= ALLOWED_KEYS
    assert not (set(rec.keys()) & FORBIDDEN_KEYS)
    assert rec["email"] == CANON
    assert rec["provider"] == "google"  # last auth method wins
    assert rec["joined"] == "2026-12-16T10:00:00Z"
    assert rec["lastActive"] == "2026-12-16T11:00:00Z"
    assert rec["country"] == "PK"
    # Display name (the name the user set) wins over full_name.
    assert rec["name"] == "Muzamil"


def test_build_record_full_name_fallback():
    acc = _rich_account()
    acc["data"]["settings"] = {}
    rec = accounts_mod.build_user_record(acc)
    assert rec["name"] == NAME


def test_build_record_provider_unknown_omitted():
    acc = _rich_account()
    acc["auth_methods"] = []
    rec = accounts_mod.build_user_record(acc)
    assert "provider" not in rec


def test_build_record_country_omitted_when_none():
    acc = _rich_account()
    acc["data"]["settings"] = {}
    rec = accounts_mod.build_user_record(acc)
    assert "country" not in rec


def test_build_record_none_without_gmail():
    assert accounts_mod.build_user_record({}) is None
    assert accounts_mod.build_user_record({"full_name": NAME}) is None
    assert accounts_mod.build_user_record(None) is None


# ---------------------------------------------------------------------------
# The write: correct collection, hashed doc id, no-op when off
# ---------------------------------------------------------------------------

def test_sync_writes_users_collection(doc_capture):
    assert accounts_mod.sync_user_record(_rich_account()) is True
    assert len(doc_capture) == 1
    collection, doc_id, data = doc_capture[0]
    assert collection == "users"
    assert doc_id == hashlib.sha256(CANON.encode()).hexdigest()
    assert set(data.keys()) <= ALLOWED_KEYS
    assert data["email"] == CANON


def test_sync_noop_when_firestore_off(tmp_accounts):
    # Real doc_set with Firestore off returns False; the account
    # itself is untouched and no exception escapes.
    assert accounts_mod.sync_user_record(_rich_account()) is False


# ---------------------------------------------------------------------------
# Login/signup flows sync the record; logins refresh lastActive
# ---------------------------------------------------------------------------

def test_otp_login_syncs_record(tmp_accounts, mail_capture,
                                doc_capture):
    _login(GMAIL, INSTALL_A, mail_capture)
    users_writes = [w for w in doc_capture if w[0] == "users"]
    assert len(users_writes) == 1
    _, doc_id, data = users_writes[0]
    assert doc_id == hashlib.sha256(CANON.encode()).hexdigest()
    assert data["email"] == CANON
    assert data["name"] == NAME
    assert data["provider"] == "otp"
    assert data["joined"]
    assert data["lastActive"]


def test_password_signup_and_login_sync(tmp_accounts, doc_capture):
    out = accounts_mod.password_signup(GMAIL, NAME, "secretpass123",
                                       INSTALL_A)
    assert out.get("ok"), out
    out2 = accounts_mod.password_login(GMAIL, "secretpass123",
                                       INSTALL_B)
    assert out2.get("ok"), out2
    users_writes = [w for w in doc_capture if w[0] == "users"]
    # One write per auth event (signup + login); same doc id.
    assert len(users_writes) == 2
    assert all(w[1] == users_writes[0][1] for w in users_writes)
    assert users_writes[-1][2]["provider"] == "password"
    assert users_writes[-1][2]["email"] == CANON
    assert "password_hash" not in users_writes[-1][2]


def test_login_updates_last_active(tmp_accounts, mail_capture,
                                   doc_capture, monkeypatch):
    t0 = 1797417600.0  # 2026-12-16 12:00 UTC
    monkeypatch.setattr(accounts_mod, "_now", lambda: t0)
    _login(GMAIL, INSTALL_A, mail_capture)
    first = [w for w in doc_capture if w[0] == "users"][-1][2]
    monkeypatch.setattr(accounts_mod, "_now", lambda: t0 + 3600)
    _login(GMAIL, INSTALL_B, mail_capture)
    second = [w for w in doc_capture if w[0] == "users"][-1][2]
    assert second["lastActive"] > first["lastActive"]
    assert second["joined"] == first["joined"]


def test_two_users_isolated(tmp_accounts, mail_capture, doc_capture):
    _login(GMAIL, INSTALL_A, mail_capture)
    _login(GMAIL_2, INSTALL_B, mail_capture)
    users_writes = [w for w in doc_capture if w[0] == "users"]
    assert len(users_writes) == 2
    ids = {w[1] for w in users_writes}
    assert len(ids) == 2  # different doc ids
    for _, doc_id, data in users_writes:
        # Each record holds ONLY its own Gmail, under its own hash.
        assert data["email"] in {CANON, CANON_2}
        assert doc_id == hashlib.sha256(
            data["email"].encode()).hexdigest()


# ---------------------------------------------------------------------------
# Health reports the honest user count
# ---------------------------------------------------------------------------

def test_health_reports_user_count(tmp_accounts, mail_capture, client):
    assert client.get("/v1/health").json()["users"] == 0
    _login(GMAIL, INSTALL_A, mail_capture)
    _login(GMAIL_2, INSTALL_B, mail_capture)
    health = client.get("/v1/health").json()
    assert health["users"] == 2
    assert health["users_store"] == "disk"
    assert health["users_firestore"] is False
