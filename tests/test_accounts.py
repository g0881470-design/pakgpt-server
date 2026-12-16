"""Account + OTP login (owner orders 2026-12-16 ~10:06 and ~10:09 PKT).

ONE Gmail = ONE account (no duplicates, ever); OTP login (6-digit
code, 10-min expiry, max 5 attempts, 5 sends/hour, 60s resend
cooldown); all user data server-side with full restore after a
reinstall (new install_id + same Gmail = same data); occasional
Pak Nexus AI emails (a few times a week at most — 72h broadcast guard).

Run: .venv/bin/python -m pytest tests/test_accounts.py -q
"""
import os
import sys
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import accounts as accounts_mod  # noqa: E402
from app import config as config_mod  # noqa: E402
from app import google_auth as google_auth_mod  # noqa: E402
from app import mailer as mailer_mod  # noqa: E402
from app import main as main_mod  # noqa: E402

INSTALL_A = "11111111-2222-3333-4444-555555555555"
INSTALL_B = "99999999-8888-7777-6666-555555555555"
AUTH_A = {"Authorization": f"Bearer {INSTALL_A}"}
GMAIL = "muzamil.test@gmail.com"
CANON = "muzamiltest@gmail.com"  # canonical: dots removed
GMAIL_2 = "second.test@gmail.com"


@pytest.fixture
def tmp_accounts(monkeypatch, tmp_path):
    """Disk store in a temp dir; Firestore forced off."""
    monkeypatch.setenv("ACCOUNT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(accounts_mod.firestore_client, "available",
                        lambda: False)
    return tmp_path


@pytest.fixture
def mail_capture(monkeypatch):
    """Fake mailer: captures OTP codes + announcement sends."""
    captured = {"otp": {}, "announcements": []}

    def _send_otp(to, code):
        captured["otp"][to] = code
        return True, None

    def _send_ann(to, subject, body):
        captured["announcements"].append((to, subject, body))
        return True, None

    monkeypatch.setattr(mailer_mod, "send_otp_email", _send_otp)
    monkeypatch.setattr(mailer_mod, "send_announcement_email", _send_ann)
    return captured


@pytest.fixture(scope="module")
def client():
    return TestClient(main_mod.app)


def _login(gmail, install_id, captured):
    """Send + verify an OTP; returns the verify result dict."""
    res = accounts_mod.send_otp(gmail, install_id)
    assert res.get("ok"), res
    # The mailer is called with the CANONICAL gmail.
    code = captured["otp"][accounts_mod.normalize_gmail(gmail)]
    assert len(code) == 6 and code.isdigit()
    out = accounts_mod.verify_otp(gmail, code, install_id)
    assert out.get("ok"), out
    return out


# ---------------------------------------------------------------------------
# One Gmail = one account
# ---------------------------------------------------------------------------

def test_duplicate_gmail_same_account(tmp_accounts, mail_capture):
    first = _login(GMAIL, INSTALL_A, mail_capture)
    assert first["is_new_account"] is True
    second = _login(GMAIL, INSTALL_B, mail_capture)
    assert second["account_id"] == first["account_id"]
    assert second["is_new_account"] is False
    assert second["gmail"] == CANON
    assert accounts_mod._store().list_gmails() == [CANON]
    acc = accounts_mod.get_account(GMAIL)
    assert set(acc["install_ids"]) == {INSTALL_A, INSTALL_B}


def test_invalid_gmail_rejected(tmp_accounts, mail_capture):
    assert accounts_mod.send_otp("not-an-email") == {
        "ok": False, "error": "invalid_gmail"}
    assert accounts_mod.send_otp("someone@yahoo.com") == {
        "ok": False, "error": "invalid_gmail"}
    assert accounts_mod.verify_otp("someone@yahoo.com", "123456") == {
        "ok": False, "error": "invalid_gmail"}


# ---------------------------------------------------------------------------
# Canonical Gmail: dots / +tag / googlemail / case are the SAME
# mailbox — one Gmail = one account, in ANY typed form (owner
# order 16 Dec ~10:36 PKT, top priority; v1.16.30 login flow
# 16 Dec ~10:41 PKT: signup once, then LOGIN only).
# ---------------------------------------------------------------------------

def test_canonical_variants_same_account(tmp_accounts, mail_capture):
    first = _login(GMAIL, INSTALL_A, mail_capture)
    assert first["is_new_account"] is True
    for variant in ("MUZAMILTEST@gmail.com",
                    "muzamiltest+promo@gmail.com",
                    "muzamil.test@googlemail.com",
                    "M.U.Z.A.M.I.L.T.E.S.T@gmail.com"):
        out = _login(variant, INSTALL_B, mail_capture)
        assert out["account_id"] == first["account_id"], variant
        assert out["is_new_account"] is False, variant
        assert out["gmail"] == CANON, variant
    assert accounts_mod._store().list_gmails() == [CANON]


def test_legacy_dotted_account_healed(tmp_accounts):
    # An account created BEFORE the canonical fix, stored under
    # the dotted key: it must be found and re-keyed, not duplicated.
    store = accounts_mod._store()
    store.put_account({"account_id": "legacy-1", "gmail": GMAIL,
                       "created_at": "2026-12-16T00:00:00Z",
                       "last_login_at": None, "install_ids": [],
                       "data": {"chats": [{"title": "old"}],
                                "memory": {}, "settings": {},
                                "voice": None},
                       "data_updated_at": None})
    acc = accounts_mod.get_account("muzamiltest@gmail.com")
    assert acc is not None and acc["account_id"] == "legacy-1"
    assert acc["data"]["chats"] == [{"title": "old"}]
    assert store.list_gmails() == [CANON]


def test_otp_send_account_exists_flag(tmp_accounts, mail_capture):
    out = accounts_mod.send_otp(GMAIL, INSTALL_A)
    assert out["ok"] is True and out["account_exists"] is False
    # Clear the cooldown so the login send is allowed.
    store = accounts_mod._store()
    rec = store.get_otp(CANON)
    rec["last_sent_at"] = time.time() - 120
    rec["sends_hour"] = []
    store.put_otp(rec)
    _login(GMAIL, INSTALL_A, mail_capture)
    # After login the OTP record is consumed; a fresh send for a
    # variant of the same mailbox reports the account exists.
    out = accounts_mod.send_otp("muzamiltest+again@gmail.com", INSTALL_B)
    assert out["ok"] is True and out["account_exists"] is True


def test_account_exists_endpoint(client, tmp_accounts, mail_capture):
    r = client.get("/v1/auth/account-exists",
                   params={"gmail": GMAIL}, headers=AUTH_A)
    assert r.status_code == 200 and r.json() == {"ok": True,
                                                 "exists": False}
    _login(GMAIL, INSTALL_A, mail_capture)
    r = client.get("/v1/auth/account-exists",
                   params={"gmail": "M.U.Z.A.M.I.L.T.E.S.T+shop"
                           "@googlemail.com"},
                   headers=AUTH_A)
    assert r.status_code == 200 and r.json()["exists"] is True
    r = client.get("/v1/auth/account-exists",
                   params={"gmail": "someone@yahoo.com"}, headers=AUTH_A)
    assert r.status_code == 422


def test_data_preserved_across_variant_relogin(tmp_accounts, mail_capture):
    sess_a = _login(GMAIL, INSTALL_A, mail_capture)
    blob = {"chats": [{"title": "Physics", "turns": 12}],
            "memory": {"name": "Muzamil"},
            "settings": {"address_as": "Boss"}, "voice": "fasih"}
    assert accounts_mod.save_data(sess_a["account_id"], blob)["ok"]
    accounts_mod.logout(sess_a["session_token"])
    # Reinstall + the same mailbox typed a DIFFERENT way:
    # still LOGIN (not signup), same account, same data.
    sess_b = _login("M.U.Z.A.M.I.L.T.E.S.T+shopping@googlemail.com",
                    INSTALL_B, mail_capture)
    assert sess_b["account_id"] == sess_a["account_id"]
    assert sess_b["is_new_account"] is False
    restored = accounts_mod.load_data(sess_b["account_id"])
    # The saved blob is preserved verbatim; the server ALSO
    # derives the durable per-chat summaries on save (chat
    # archive, owner follow-up 2026-12-16 ~16:20 PKT), so the
    # restored blob carries those two extra keys.
    for key, value in blob.items():
        assert restored["data"][key] == value
    assert restored["data"]["chat_summaries"] == [{
        "title": "Physics", "about": "", "topics": [],
        "turns": 12}]
    assert restored["data"]["chat_archive_meta"]["total_chats"] == 1


def test_v11630_login_flow_fresh_install(client, tmp_accounts,
                                         mail_capture):
    # v1.16.30: signup ONCE; every fresh install after that shows
    # LOGIN for the same Gmail — signup must never appear again.
    sess = _login(GMAIL, INSTALL_A, mail_capture)
    blob = {"chats": [{"title": "Keep me"}], "memory": {},
            "settings": {}, "voice": None}
    accounts_mod.save_data(sess["account_id"], blob)
    accounts_mod.logout(sess["session_token"])
    # Fresh install, no session: the app checks existence first.
    r = client.get("/v1/auth/account-exists",
                   params={"gmail": GMAIL}, headers=AUTH_A)
    assert r.json()["exists"] is True  # -> show LOGIN, not SIGNUP
    sess_b = _login(GMAIL, INSTALL_B, mail_capture)
    assert sess_b["is_new_account"] is False
    assert accounts_mod.load_data(
        sess_b["account_id"])["data"]["chats"] == [{"title": "Keep me"}]


# ---------------------------------------------------------------------------
# OTP: wrong code / expiry / attempts / rate limits
# ---------------------------------------------------------------------------

def test_otp_wrong_code_attempts_left(tmp_accounts, mail_capture):
    assert accounts_mod.send_otp(GMAIL, INSTALL_A)["ok"] is True
    out = accounts_mod.verify_otp(GMAIL, "000000", INSTALL_A)
    assert out == {"ok": False, "error": "invalid_code",
                   "attempts_left": 4}
    out = accounts_mod.verify_otp(GMAIL, "000000", INSTALL_A)
    assert out["attempts_left"] == 3


def test_otp_expiry(tmp_accounts, mail_capture):
    assert accounts_mod.send_otp(GMAIL, INSTALL_A)["ok"] is True
    store = accounts_mod._store()
    rec = store.get_otp(CANON)
    rec["expires_at"] = time.time() - 1
    store.put_otp(rec)
    out = accounts_mod.verify_otp(GMAIL, mail_capture["otp"][CANON],
                                  INSTALL_A)
    assert out == {"ok": False, "error": "expired"}


def test_otp_max_attempts(tmp_accounts, mail_capture):
    assert accounts_mod.send_otp(GMAIL, INSTALL_A)["ok"] is True
    for _ in range(4):
        out = accounts_mod.verify_otp(GMAIL, "000000", INSTALL_A)
        assert out["error"] == "invalid_code"
    out = accounts_mod.verify_otp(GMAIL, "000000", INSTALL_A)
    assert out == {"ok": False, "error": "too_many_attempts"}
    # Even the RIGHT code is refused after max attempts.
    out = accounts_mod.verify_otp(GMAIL, mail_capture["otp"][CANON],
                                  INSTALL_A)
    assert out["error"] == "too_many_attempts"


def test_otp_resend_cooldown_and_hourly(tmp_accounts, mail_capture):
    assert accounts_mod.send_otp(GMAIL, INSTALL_A)["ok"] is True
    out = accounts_mod.send_otp(GMAIL, INSTALL_A)
    assert out["error"] == "rate_limited"
    assert out["retry_after_s"] > 0
    # 5 sends in the last hour -> the 6th is refused.
    store = accounts_mod._store()
    rec = store.get_otp(CANON)
    now = time.time()
    rec["sends_hour"] = [now - 60 * i for i in range(5)]
    rec["last_sent_at"] = now - 120
    store.put_otp(rec)
    out = accounts_mod.send_otp(GMAIL, INSTALL_A)
    assert out["error"] == "rate_limited"


def test_otp_no_code(tmp_accounts):
    out = accounts_mod.verify_otp(GMAIL, "123456", INSTALL_A)
    assert out == {"ok": False, "error": "no_code"}


def test_email_not_configured_no_fake_success(tmp_accounts, monkeypatch):
    monkeypatch.setattr(
        mailer_mod, "send_otp_email",
        lambda to, code: (False, "email_not_configured"))
    out = accounts_mod.send_otp(GMAIL, INSTALL_A)
    assert out == {"ok": False, "error": "email_not_configured"}
    # No code is stored — nothing to verify, no fake login.
    assert accounts_mod._store().get_otp(CANON) is None


# ---------------------------------------------------------------------------
# Sessions: logout + expiry
# ---------------------------------------------------------------------------

def test_logout_and_expiry(tmp_accounts, mail_capture):
    sess = _login(GMAIL, INSTALL_A, mail_capture)
    token = sess["session_token"]
    assert accounts_mod.get_account_by_token(token) is not None
    assert accounts_mod.logout(token) is True
    assert accounts_mod.get_account_by_token(token) is None
    assert accounts_mod.logout(token) is False
    # Expired session is refused (and cleaned up).
    sess2 = _login(GMAIL, INSTALL_A, mail_capture)
    token2 = sess2["session_token"]
    store = accounts_mod._store()
    rec = store.get_session(accounts_mod._hash(token2))
    rec["expires_at"] = time.time() - 1
    store.put_session(rec)
    assert accounts_mod.get_account_by_token(token2) is None


# ---------------------------------------------------------------------------
# Data restore after reinstall (new install_id + same Gmail)
# ---------------------------------------------------------------------------

def test_data_restore_after_reinstall(tmp_accounts, mail_capture):
    sess_a = _login(GMAIL, INSTALL_A, mail_capture)
    blob = {"chats": [{"title": "Physics", "turns": 12}],
            "memory": {"name": "Muzamil", "city": "Karachi"},
            "settings": {"address_as": "Boss"},
            "voice": "fasih"}
    res = accounts_mod.save_data(sess_a["account_id"], blob)
    assert res["ok"] is True
    accounts_mod.logout(sess_a["session_token"])
    # App deleted + reinstalled: a NEW install_id, same Gmail.
    sess_b = _login(GMAIL, INSTALL_B, mail_capture)
    assert sess_b["account_id"] == sess_a["account_id"]
    restored = accounts_mod.load_data(sess_b["account_id"])
    assert restored["data"]["chats"] == blob["chats"]
    assert restored["data"]["memory"] == blob["memory"]
    assert restored["data"]["settings"] == blob["settings"]
    assert restored["data"]["voice"] == "fasih"


def test_save_data_too_large(tmp_accounts, mail_capture):
    sess = _login(GMAIL, INSTALL_A, mail_capture)
    res = accounts_mod.save_data(sess["account_id"],
                                 {"chats": ["x" * 2_000_001]})
    assert res == {"ok": False, "error": "data_too_large"}


# ---------------------------------------------------------------------------
# "What Pak Nexus AI calls you" — the address setting
# ---------------------------------------------------------------------------

def test_address_setting(tmp_accounts, mail_capture):
    sess = _login(GMAIL, INSTALL_A, mail_capture)
    assert accounts_mod.address_for_install(INSTALL_A) is None
    assert accounts_mod.set_address_for_install(INSTALL_A, "boss") is True
    assert accounts_mod.address_for_install(INSTALL_A) == "Boss"
    assert accounts_mod.set_address_for_install(INSTALL_A, "Sir") is True
    assert accounts_mod.address_for_install(INSTALL_A) == "Sir"
    # Invalid values are refused, the old one stays.
    assert accounts_mod.set_address_for_install(INSTALL_A, "x" * 31) is False
    assert accounts_mod.set_address_for_install(INSTALL_A, "") is False
    assert accounts_mod.address_for_install(INSTALL_A) == "Sir"
    # The Settings screen writes it through the data blob.
    data = accounts_mod.load_data(sess["account_id"])["data"]
    data["settings"] = {"address_as": "Brother"}
    assert accounts_mod.save_data(sess["account_id"], data)["ok"] is True
    assert accounts_mod.address_for_install(INSTALL_A) == "Brother"
    # No account for this install -> None / False.
    assert accounts_mod.address_for_install(INSTALL_B) is None
    assert accounts_mod.set_address_for_install(INSTALL_B, "Boss") is False


def test_memory_mirror_roundtrip(tmp_accounts, mail_capture):
    _login(GMAIL, INSTALL_A, mail_capture)
    facts = {"name": "Muzamil", "prefs": {"address_as": "Boss"}}
    assert accounts_mod.save_memory_for_install(INSTALL_A, facts) is True
    assert accounts_mod.memory_for_install(INSTALL_A) == facts
    assert accounts_mod.address_for_install(INSTALL_A) == "Boss"
    # A later merge keeps the old name, updates the title.
    assert accounts_mod.save_memory_for_install(
        INSTALL_A, {"prefs": {"address_as": "Sir"}}) is True
    mem = accounts_mod.memory_for_install(INSTALL_A)
    assert mem["name"] == "Muzamil"
    assert mem["prefs"]["address_as"] == "Sir"


# ---------------------------------------------------------------------------
# Occasional emails: single + broadcast guard (72h = a few/week)
# ---------------------------------------------------------------------------

def test_announcement_single_and_broadcast_guard(tmp_accounts, mail_capture):
    _login(GMAIL, INSTALL_A, mail_capture)
    _login(GMAIL_2, INSTALL_B, mail_capture)
    res = accounts_mod.send_announcement("New feature", "Hello!", gmail=GMAIL)
    assert res == {"ok": True, "sent": 1, "failed": 0, "recipients": 1}
    res = accounts_mod.send_announcement("Update", "Big news!",
                                         broadcast=True)
    assert res == {"ok": True, "sent": 2, "failed": 0, "recipients": 2}
    # A second broadcast right away is refused (72h guard).
    res = accounts_mod.send_announcement("Update 2", "More news!",
                                         broadcast=True)
    assert res["ok"] is False and res["error"] == "too_soon"
    assert res["retry_after_s"] > 3600
    # Single-user emails are NOT guarded by the broadcast gap.
    res = accounts_mod.send_announcement("Hi again", "Hello!", gmail=GMAIL)
    assert res["ok"] is True and res["sent"] == 1
    # Unknown Gmail / empty content are refused.
    assert accounts_mod.send_announcement(
        "x", "y", gmail="ghost@gmail.com")["error"] == "account_not_found"
    assert accounts_mod.send_announcement(
        "", "y", gmail=GMAIL)["error"] == "empty_content"


# ---------------------------------------------------------------------------
# HTTP endpoints (the app builder's contract)
# ---------------------------------------------------------------------------

def test_otp_send_endpoint_invalid_gmail(client, tmp_accounts):
    r = client.post("/v1/auth/otp/send",
                    json={"gmail": "someone@yahoo.com",
                          "install_id": INSTALL_A},
                    headers=AUTH_A)
    assert r.status_code == 422


def test_otp_send_endpoint_not_configured(client, tmp_accounts, monkeypatch):
    monkeypatch.setattr(
        mailer_mod, "send_otp_email",
        lambda to, code: (False, "email_not_configured"))
    r = client.post("/v1/auth/otp/send",
                    json={"gmail": GMAIL, "install_id": INSTALL_A},
                    headers=AUTH_A)
    assert r.status_code == 503
    assert r.json()["detail"].startswith("email_not_configured")


def test_account_endpoints_session_token(client, tmp_accounts, mail_capture):
    sess = _login(GMAIL, INSTALL_A, mail_capture)
    token = sess["session_token"]
    headers = {"Authorization": f"Bearer {token}"}
    # /v1/account/me works with the opaque session token (not a
    # UUID install token — _session_bearer must not 401 it).
    r = client.get("/v1/account/me", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["account_id"] == sess["account_id"]
    assert r.json()["gmail"] == CANON
    # Restore (empty defaults) + save + restore again.
    r = client.get("/v1/account/data", headers=headers)
    assert r.status_code == 200
    assert r.json()["data"]["chats"] == []
    r = client.post("/v1/account/data",
                    json={"data": {"chats": [{"title": "t"}],
                                  "settings": {"address_as": "Boss"}}},
                    headers=headers)
    assert r.status_code == 200, r.text
    r = client.get("/v1/account/data", headers=headers)
    assert r.json()["data"]["settings"] == {"address_as": "Boss"}
    # Bad session token -> 401 everywhere.
    bad = {"Authorization": "Bearer nonsense-token"}
    assert client.get("/v1/account/me", headers=bad).status_code == 401
    assert client.get("/v1/account/data", headers=bad).status_code == 401
    # Logout invalidates the token.
    r = client.post("/v1/auth/logout", headers=headers)
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert client.get("/v1/account/me", headers=headers).status_code == 401


def test_admin_announce_requires_token(client, tmp_accounts):
    r = client.post("/v1/admin/announce",
                    json={"subject": "Hi", "body": "Hello",
                          "broadcast": False, "admin_token": ""})
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# OTP at signup (MANDATORY) + real full name + Google Sign-Up
# (owner order 2026-12-16 ~12:35-12:36 PKT).
# ---------------------------------------------------------------------------

def test_otp_at_signup_no_account_before_verify(tmp_accounts, mail_capture):
    res = accounts_mod.send_otp(GMAIL, INSTALL_A)
    assert res["ok"] is True and res["account_exists"] is False
    # Sending the code creates NOTHING — the account exists only
    # after the code verifies.
    assert accounts_mod.account_exists(GMAIL) is False
    assert accounts_mod.get_account(GMAIL) is None
    code = mail_capture["otp"][CANON]
    out = accounts_mod.verify_otp(GMAIL, code, INSTALL_A,
                                  full_name="Muzamil Hussain Gupchani")
    assert out["ok"] is True and out["is_new_account"] is True
    assert out["full_name"] == "Muzamil Hussain Gupchani"
    acc = accounts_mod.get_account(GMAIL)
    assert acc is not None and acc["gmail"] == CANON
    assert acc["full_name"] == "Muzamil Hussain Gupchani"


def test_full_name_kept_on_relogin_not_overwritten(tmp_accounts,
                                                   mail_capture):
    # First login stores the signup-time full name.
    res = accounts_mod.send_otp(GMAIL, INSTALL_A)
    assert res["ok"] is True
    code = mail_capture["otp"][CANON]
    first = accounts_mod.verify_otp(GMAIL, code, INSTALL_A,
                                    full_name="Muzamil Hussain Gupchani")
    assert first["is_new_account"] is True
    # A later login with a DIFFERENT name must NOT overwrite the
    # name stored at signup (fill-only-if-empty).
    res = accounts_mod.send_otp(GMAIL, INSTALL_B)
    assert res["ok"] is True and res["account_exists"] is True
    code = mail_capture["otp"][CANON]
    out = accounts_mod.verify_otp(GMAIL, code, INSTALL_B,
                                  full_name="Some Other Name")
    assert out["ok"] is True and out["is_new_account"] is False
    assert out["account_id"] == first["account_id"]
    assert accounts_mod.get_account(GMAIL)["full_name"] == \
        "Muzamil Hussain Gupchani"


def test_full_name_signup_then_settings_update_and_me(
        client, tmp_accounts, mail_capture):
    res = accounts_mod.send_otp(GMAIL, INSTALL_A)
    code = mail_capture["otp"][CANON]
    out = accounts_mod.verify_otp(GMAIL, code, INSTALL_A,
                                  full_name="Muzamil Hussain Gupchani")
    headers = {"Authorization": f"Bearer {out['session_token']}"}
    r = client.get("/v1/account/me", headers=headers)
    assert r.status_code == 200
    assert r.json()["full_name"] == "Muzamil Hussain Gupchani"
    # gmail_display is the address as first presented to account
    # creation — the OTP path passes the canonical form, so it
    # equals CANON here (the Google path keeps the dotted form).
    assert r.json()["gmail_display"] == CANON
    # Explicit Settings edit overwrites the name.
    r = client.post("/v1/account/data",
                    json={"data": {"settings": {
                        "full_name": "Muzamil H. Gupchani"}}},
                    headers=headers)
    assert r.status_code == 200, r.text
    assert accounts_mod.get_account(GMAIL)["full_name"] == \
        "Muzamil H. Gupchani"


def test_display_name_falls_back_to_full_name(tmp_accounts, mail_capture):
    res = accounts_mod.send_otp(GMAIL, INSTALL_A)
    code = mail_capture["otp"][CANON]
    accounts_mod.verify_otp(GMAIL, code, INSTALL_A,
                            full_name="Muzamil Hussain Gupchani")
    acc = accounts_mod.get_account(GMAIL)
    # No chosen display name, no memory name — the real full name
    # is what the admin Users view shows.
    assert accounts_mod.display_name_for_account(acc) == \
        "Muzamil Hussain Gupchani"
    assert accounts_mod.normalize_full_name("  ") is None
    assert accounts_mod.normalize_full_name("x" * 101) is None
    assert accounts_mod.normalize_full_name("12345") is None


def test_otp_verify_endpoint_accepts_full_name(client, tmp_accounts,
                                               mail_capture):
    res = client.post("/v1/auth/otp/send", headers=AUTH_A,
                      json={"gmail": GMAIL, "install_id": INSTALL_A})
    assert res.status_code == 200, res.text
    assert res.json()["account_exists"] is False
    code = mail_capture["otp"][CANON]
    r = client.post("/v1/auth/otp/verify", headers=AUTH_A,
                    json={"gmail": GMAIL, "code": code,
                          "install_id": INSTALL_A,
                          "full_name": "Muzamil Hussain Gupchani"})
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert r.json()["is_new_account"] is True
    assert r.json()["full_name"] == "Muzamil Hussain Gupchani"
    # Second signup attempt with the same Gmail is LOGIN, never a
    # second account — and the signup-time name survives.
    res = client.post("/v1/auth/otp/send", headers=AUTH_A,
                      json={"gmail": GMAIL, "install_id": INSTALL_B})
    assert res.json()["account_exists"] is True
    code = mail_capture["otp"][CANON]
    r = client.post("/v1/auth/otp/verify", headers=AUTH_A,
                    json={"gmail": GMAIL, "code": code,
                          "install_id": INSTALL_B,
                          "full_name": "Some Other Name"})
    assert r.json()["is_new_account"] is False
    assert accounts_mod.get_account(GMAIL)["full_name"] == \
        "Muzamil Hussain Gupchani"


# ---------------------------------------------------------------------------
# Google Sign-Up (owner order 2026-12-16 ~12:35 PKT).
# ---------------------------------------------------------------------------

def _mock_google(monkeypatch, gmail=CANON,
                 name="Muzamil Hussain Gupchani",
                 sub="google-sub-1", verified=True):
    def _verify(token):
        if token != "good-google-token":
            raise ValueError("invalid_token")
        if not verified:
            raise ValueError("email_not_verified")
        return {"gmail": gmail, "full_name": name, "google_sub": sub}
    monkeypatch.setattr(google_auth_mod, "verify_id_token", _verify)


def test_google_signup_creates_one_account_with_real_name(
        client, tmp_accounts, monkeypatch):
    _mock_google(monkeypatch)
    r = client.post("/v1/auth/google", headers=AUTH_A,
                    json={"id_token": "good-google-token",
                          "install_id": INSTALL_A})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["is_new_account"] is True
    assert body["auth_method"] == "google"
    assert body["gmail"] == CANON
    assert body["full_name"] == "Muzamil Hussain Gupchani"
    assert body["session_token"]
    acc = accounts_mod.get_account(GMAIL)
    assert acc["full_name"] == "Muzamil Hussain Gupchani"
    assert acc["google_sub"] == "google-sub-1"
    # Second Google login with the same Gmail is LOGIN — same
    # account, data safe, never a duplicate.
    r = client.post("/v1/auth/google", headers=AUTH_A,
                    json={"id_token": "good-google-token",
                          "install_id": INSTALL_B})
    assert r.status_code == 200
    assert r.json()["account_id"] == body["account_id"]
    assert r.json()["is_new_account"] is False
    assert r.json()["account_exists"] is True
    assert accounts_mod._store().list_gmails() == [CANON]


def test_google_existing_otp_account_logs_in_no_duplicate(
        client, tmp_accounts, mail_capture, monkeypatch):
    first = _login(GMAIL, INSTALL_A, mail_capture)
    _mock_google(monkeypatch)
    r = client.post("/v1/auth/google", headers=AUTH_A,
                    json={"id_token": "good-google-token",
                          "install_id": INSTALL_B})
    assert r.status_code == 200, r.text
    assert r.json()["account_id"] == first["account_id"]
    assert r.json()["is_new_account"] is False
    assert accounts_mod._store().list_gmails() == [CANON]


def test_google_invalid_token_401_and_unverified_422(
        client, tmp_accounts, monkeypatch):
    _mock_google(monkeypatch)
    r = client.post("/v1/auth/google", headers=AUTH_A,
                    json={"id_token": "bad-token",
                          "install_id": INSTALL_A})
    assert r.status_code == 401
    _mock_google(monkeypatch, verified=False)
    r = client.post("/v1/auth/google", headers=AUTH_A,
                    json={"id_token": "good-google-token",
                          "install_id": INSTALL_A})
    assert r.status_code == 422
    assert accounts_mod.account_exists(GMAIL) is False


def test_google_not_configured_503(client, tmp_accounts, monkeypatch):
    monkeypatch.setattr(google_auth_mod, "verify_id_token",
                        lambda token: (_ for _ in ()).throw(
                            ValueError("google_not_configured")))
    r = client.post("/v1/auth/google", headers=AUTH_A,
                    json={"id_token": "good-google-token",
                          "install_id": INSTALL_A})
    assert r.status_code == 503
    assert "google_not_configured" in r.json()["detail"]


def test_google_verify_unit(monkeypatch):
    # Unit: the verifier itself (the google-auth call mocked —
    # verify_id_token imports google.oauth2.id_token inside the
    # function, so patch the library attribute itself).
    monkeypatch.setattr(config_mod, "GOOGLE_CLIENT_ID", "test-client-id")
    calls = {}

    def _fake_verify(token, request, audience):
        calls["token"] = token
        calls["audience"] = audience
        assert audience == "test-client-id"
        return {"iss": "accounts.google.com",
                "email": "Some.One@Gmail.com",
                "email_verified": True,
                "name": "Some One",
                "sub": "sub-9"}

    monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token",
                        _fake_verify)
    out = google_auth_mod.verify_id_token("tok-123")
    assert out == {"gmail": "some.one@gmail.com",
                   "full_name": "Some One", "google_sub": "sub-9"}
    assert calls["token"] == "tok-123"
    # No client ID -> not configured, never a fake login.
    monkeypatch.setattr(config_mod, "GOOGLE_CLIENT_ID", "")
    with pytest.raises(ValueError, match="google_not_configured"):
        google_auth_mod.verify_id_token("tok-123")
    # Unverified Gmail -> refused.
    monkeypatch.setattr(config_mod, "GOOGLE_CLIENT_ID", "test-client-id")

    def _fake_unverified(token, request, audience):
        return {"iss": "accounts.google.com",
                "email": "x@gmail.com", "email_verified": False,
                "name": "X", "sub": "s"}

    monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token",
                        _fake_unverified)
    with pytest.raises(ValueError, match="email_not_verified"):
        google_auth_mod.verify_id_token("tok-123")


# ---------------------------------------------------------------------------
# Passwords: Gmail + password signup / login / OTP reset
# (owner order 2026-12-16 ~12:49 PKT, login spec update #2)
# ---------------------------------------------------------------------------

PW = "s3cret-Password"
PW2 = "another-Secret9"


def _pw_signup(client, gmail=GMAIL, name="Muzamil Hussain",
               password=PW, install_id=INSTALL_A):
    return client.post("/v1/auth/signup", headers=AUTH_A, json={
        "gmail": gmail, "full_name": name, "password": password,
        "install_id": install_id})


def _pw_login(client, gmail=GMAIL, password=PW, install_id=INSTALL_A):
    return client.post("/v1/auth/login", headers=AUTH_A, json={
        "gmail": gmail, "password": password, "install_id": install_id})


def test_password_signup_creates_account_hashed(tmp_accounts, client):
    res = _pw_signup(client)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ok"] is True
    assert body["is_new_account"] is True
    assert body["auth_method"] == "password"
    assert body["full_name"] == "Muzamil Hussain"
    assert body["session_token"]
    acc = accounts_mod.get_account(GMAIL)
    assert acc is not None
    assert acc["gmail"] == CANON
    # ONLY a bcrypt hash is stored — never the plaintext password.
    stored = acc.get("password_hash")
    assert stored and stored != PW
    assert stored.startswith("$2")
    import json as _json
    assert PW not in _json.dumps(acc)
    assert "password" not in acc  # no plaintext key anywhere
    assert "password" in (acc.get("auth_methods") or [])


def test_password_signup_short_password_rejected(tmp_accounts, client):
    res = _pw_signup(client, password="short")
    assert res.status_code == 422
    assert res.json()["detail"] == "password_too_short"
    assert accounts_mod.get_account(GMAIL) is None


def test_password_signup_missing_full_name_rejected(tmp_accounts, client):
    res = client.post("/v1/auth/signup", headers=AUTH_A, json={
        "gmail": GMAIL, "full_name": "   ", "password": PW,
        "install_id": INSTALL_A})
    assert res.status_code == 422
    assert accounts_mod.get_account(GMAIL) is None


def test_password_signup_existing_gmail_goes_to_login(
        tmp_accounts, mail_capture, client):
    # The Gmail already has an OTP account: signup must NOT create
    # a second account and must NOT set/overwrite a password.
    first = _login(GMAIL, INSTALL_A, mail_capture)
    assert first["is_new_account"] is True
    res = _pw_signup(client)
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is False
    assert body["error"] == "account_exists"
    assert body["account_exists"] is True
    acc = accounts_mod.get_account(GMAIL)
    assert acc["account_id"] == first["account_id"]
    assert not acc.get("password_hash")
    # The server accepts a login right after the signup attempt:
    # OTP login still works on the same account, data safe.
    second = _login(GMAIL, INSTALL_B, mail_capture)
    assert second["account_id"] == first["account_id"]


def test_password_login_success_and_wrong_password(
        tmp_accounts, client):
    _pw_signup(client)
    ok = _pw_login(client)
    assert ok.status_code == 200 and ok.json()["ok"] is True
    assert ok.json()["is_new_account"] is False
    assert ok.json()["auth_method"] == "password"
    bad = _pw_login(client, password="wrong-password")
    assert bad.status_code == 200
    assert bad.json() == {"ok": False, "error": "invalid_credentials",
                          "attempts_left": 4}
    # Same error for an unknown Gmail — no existence leak.
    unknown = _pw_login(client, gmail="nobody.here@gmail.com",
                        password="whatever-1")
    assert unknown.json()["error"] == "invalid_credentials"


def test_password_login_lockout_after_five_fails(tmp_accounts, client):
    _pw_signup(client)
    for i in range(5):
        res = _pw_login(client, password="wrong-password")
        if i < 4:
            assert res.json()["error"] == "invalid_credentials"
        else:
            assert res.status_code == 429
            assert res.json()["detail"] == "account_locked"
    # Even the RIGHT password is refused while locked.
    locked = _pw_login(client)
    assert locked.status_code == 429
    assert locked.json()["detail"] == "account_locked"


def test_password_reset_via_otp(tmp_accounts, mail_capture, client):
    _pw_signup(client)
    # Lock the account first with 5 wrong attempts...
    for _ in range(5):
        _pw_login(client, password="wrong-password")
    assert _pw_login(client).status_code == 429
    # ...then reset via a Gmail OTP code (existing otp/send).
    sent = client.post("/v1/auth/otp/send", headers=AUTH_A, json={
        "gmail": GMAIL, "install_id": INSTALL_A})
    assert sent.status_code == 200 and sent.json()["ok"] is True
    code = mail_capture["otp"][CANON]
    res = client.post("/v1/auth/password/reset", headers=AUTH_A, json={
        "gmail": GMAIL, "code": code, "new_password": PW2,
        "install_id": INSTALL_A})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ok"] is True and body["session_token"]
    # The reset cleared the lockout; the new password works, the
    # old one does not.
    assert _pw_login(client, password=PW2).json()["ok"] is True
    assert _pw_login(client, password=PW).json()["error"] == \
        "invalid_credentials"


def test_password_reset_unknown_gmail_404(tmp_accounts, mail_capture,
                                         client):
    res = client.post("/v1/auth/password/reset", headers=AUTH_A, json={
        "gmail": "ghost.account@gmail.com", "code": "123456",
        "new_password": PW2, "install_id": INSTALL_A})
    assert res.status_code == 404
    assert res.json()["detail"] == "account_not_found"


def test_password_reset_wrong_code_fails(tmp_accounts, mail_capture,
                                        client):
    _pw_signup(client)
    sent = client.post("/v1/auth/otp/send", headers=AUTH_A, json={
        "gmail": GMAIL, "install_id": INSTALL_A})
    assert sent.json()["ok"] is True
    res = client.post("/v1/auth/password/reset", headers=AUTH_A, json={
        "gmail": GMAIL, "code": "000000", "new_password": PW2,
        "install_id": INSTALL_A})
    assert res.status_code == 200
    assert res.json()["error"] == "invalid_code"
    # The old password still works — the reset never landed.
    assert _pw_login(client).json()["ok"] is True


def test_one_gmail_across_password_and_google(
        tmp_accounts, monkeypatch, client):
    # Password signup, then a Google login for the SAME Gmail must
    # return the SAME account (no duplicate) and keep the password.
    _pw_signup(client)
    calls = {}

    def _fake_verify(token, request, audience):
        return {"iss": "accounts.google.com",
                "email": GMAIL, "email_verified": True,
                "name": "Muzamil Hussain", "sub": "sub-pw"}

    monkeypatch.setattr(config_mod, "GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token",
                        _fake_verify)
    res = client.post("/v1/auth/google", headers=AUTH_A, json={
        "id_token": "tok-x", "install_id": INSTALL_B})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ok"] is True
    assert body["is_new_account"] is False
    assert body["account_exists"] is True
    assert len(accounts_mod.list_accounts()) == 1
    # The password still works on that one account.
    assert _pw_login(client).json()["ok"] is True


def test_otp_login_into_password_account_same_account(
        tmp_accounts, mail_capture, client):
    first = _pw_signup(client).json()
    second = _login(GMAIL, INSTALL_B, mail_capture)
    assert second["account_id"] == first["account_id"]
    assert second["is_new_account"] is False
    # The password is untouched by the OTP login.
    assert _pw_login(client).json()["ok"] is True


def test_password_login_clears_fail_counter(tmp_accounts, client):
    _pw_signup(client)
    _pw_login(client, password="wrong-password")
    _pw_login(client, password="wrong-password")
    assert _pw_login(client).json()["ok"] is True
    # After a success the counter restarts: the next wrong attempts
    # give attempts_left 4, 3, 2 — not a lockout on the 3rd.
    for i, left in enumerate((4, 3, 2)):
        res = _pw_login(client, password="wrong-password")
        assert res.json()["attempts_left"] == left, (i, res.json())
