"""Per-account CHAT ARCHIVE + per-chat summaries (owner follow-up
2026-12-16 ~16:20 PKT): memory must NOT be just the name — ALL
old chats must be remembered. The app syncs verbatim chats in
data["chats"]; on every save the server ALSO derives a bounded
per-chat summary (title + first-question snippet + key topics +
turn count, newest 50) — the durable record of WHAT past chats
were about, which survives trimming. Recall reads the summaries
per-account; forgetting one chat (or all) leaves no trace.

Run: .venv/bin/python -m pytest tests/test_chat_archive.py -q
"""
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import accounts as accounts_mod  # noqa: E402
from app import admin_users as admin_users_mod  # noqa: E402
from app import mailer as mailer_mod  # noqa: E402
from app import main as main_mod  # noqa: E402

INSTALL_A = "11111111-2222-3333-4444-555555555555"
INSTALL_B = "99999999-8888-7777-6666-555555555555"
GMAIL = "muzamil.test@gmail.com"
GMAIL_2 = "second.test@gmail.com"
NAME = "Muzamil Hussain Gupchani"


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


def _chat(title, questions, turns_count=None):
    turns = ([{"q": q, "a": "jawab"} for q in questions]
             if turns_count is None else turns_count)
    return {"title": title, "turns": turns}


# ---------------------------------------------------------------------------
# Summary building
# ---------------------------------------------------------------------------

def test_build_summary_from_chat():
    chat = _chat("Cricket", ["cricket cricket cricket match",
                             "cricket world cup final"])
    s = accounts_mod.build_chat_summary(chat, 0)
    assert s["title"] == "Cricket"
    assert s["turns"] == 2
    assert s["about"].startswith("cricket cricket cricket")
    assert s["topics"][0] == "cricket"
    assert "world" in s["topics"]


def test_build_summary_title_fallback():
    s = accounts_mod.build_chat_summary(
        {"turns": [{"q": "mera sawal yeh hai", "a": "x"}]}, 2)
    assert s["title"] == "mera sawal yeh hai"
    s2 = accounts_mod.build_chat_summary({"turns": []}, 4)
    assert s2["title"] == "Chat 5"
    assert s2["about"] == ""
    assert s2["topics"] == []


def test_build_summary_turns_as_number():
    s = accounts_mod.build_chat_summary({"title": "Old",
                                         "turns": 12}, 0)
    assert s["turns"] == 12
    assert s["about"] == ""


def test_build_summary_about_truncated():
    long_q = "x" * 500
    s = accounts_mod.build_chat_summary(
        {"turns": [{"q": long_q, "a": "y"}]}, 0)
    assert len(s["about"]) == 200


def test_build_summary_non_dict_none():
    assert accounts_mod.build_chat_summary(None) is None
    assert accounts_mod.build_chat_summary("not a chat") is None


# ---------------------------------------------------------------------------
# Save refreshes summaries; restore brings them back
# ---------------------------------------------------------------------------

def test_save_refreshes_summaries(tmp_accounts, mail_capture):
    acc = _login(GMAIL, INSTALL_A, mail_capture)
    blob = {"chats": [
        _chat("Cricket", ["cricket match kab hai"]),
        _chat("Cooking", ["biryani recipe batao", "masale konsay"]),
    ], "memory": {}, "settings": {}, "voice": None}
    assert accounts_mod.save_data(acc["account_id"], blob)["ok"]
    restored = accounts_mod.load_data(acc["account_id"])["data"]
    assert restored["chats"] == blob["chats"]  # verbatim archive kept
    summaries = restored["chat_summaries"]
    assert len(summaries) == 2
    assert [s["title"] for s in summaries] == ["Cricket", "Cooking"]
    assert summaries[0]["topics"] == ["cricket", "match"]
    meta = restored["chat_archive_meta"]
    assert meta["total_chats"] == 2
    assert meta["total_turns"] == 3


def test_summaries_capped_at_50(tmp_accounts, mail_capture):
    acc = _login(GMAIL, INSTALL_A, mail_capture)
    chats = [_chat(f"Chat {i}", [f"sawal {i}"]) for i in range(1, 61)]
    assert accounts_mod.save_data(
        acc["account_id"],
        {"chats": chats, "memory": {}, "settings": {},
         "voice": None})["ok"]
    summaries = accounts_mod.load_data(
        acc["account_id"])["data"]["chat_summaries"]
    assert len(summaries) == 50
    # Newest 50 kept: Chat 11 .. Chat 60.
    assert summaries[0]["title"] == "Chat 11"
    assert summaries[-1]["title"] == "Chat 60"
    meta = accounts_mod.load_data(
        acc["account_id"])["data"]["chat_archive_meta"]
    assert meta["total_chats"] == 60


def test_restore_after_reinstall(tmp_accounts, mail_capture):
    acc = _login(GMAIL, INSTALL_A, mail_capture)
    accounts_mod.save_data(acc["account_id"], {
        "chats": [_chat("Cricket", ["cricket match kab hai"])],
        "memory": {"name": "Muzamil"}, "settings": {},
        "voice": None})
    # Reinstall: new install_id, same Gmail = same account.
    acc2 = _login(GMAIL, INSTALL_B, mail_capture)
    assert acc2["account_id"] == acc["account_id"]
    restored = accounts_mod.load_data(acc2["account_id"])["data"]
    assert len(restored["chats"]) == 1
    assert len(restored["chat_summaries"]) == 1
    assert restored["chat_summaries"][0]["title"] == "Cricket"


# ---------------------------------------------------------------------------
# Recall is per-account; forgetting leaves no trace
# ---------------------------------------------------------------------------

def test_recall_helper_per_account(tmp_accounts, mail_capture):
    a = _login(GMAIL, INSTALL_A, mail_capture)
    b = _login(GMAIL_2, INSTALL_B, mail_capture)
    accounts_mod.save_data(a["account_id"], {
        "chats": [_chat("Cricket", ["cricket match"])],
        "memory": {}, "settings": {}, "voice": None})
    accounts_mod.save_data(b["account_id"], {
        "chats": [_chat("Cooking", ["biryani recipe"])],
        "memory": {}, "settings": {}, "voice": None})
    mine = accounts_mod.past_chat_summaries_for_install(INSTALL_A)
    assert [s["title"] for s in mine] == ["Cricket"]
    other = accounts_mod.past_chat_summaries_for_install(INSTALL_B)
    assert [s["title"] for s in other] == ["Cooking"]
    assert accounts_mod.past_chat_summaries_for_install(
        "00000000-0000-0000-0000-000000000000") == []


def test_forget_one_chat(tmp_accounts, mail_capture):
    acc = _login(GMAIL, INSTALL_A, mail_capture)
    accounts_mod.save_data(acc["account_id"], {
        "chats": [_chat("Cricket", ["cricket match"]),
                  _chat("Cooking", ["biryani recipe"])],
        "memory": {}, "settings": {}, "voice": None})
    assert accounts_mod.forget_chat_history_for_install(
        INSTALL_A, title="cricket") is True
    restored = accounts_mod.load_data(acc["account_id"])["data"]
    assert [c["title"] for c in restored["chats"]] == ["Cooking"]
    assert [s["title"] for s in restored["chat_summaries"]] == [
        "Cooking"]
    assert restored["chat_archive_meta"]["total_chats"] == 1
    # Unknown title forgets nothing.
    assert accounts_mod.forget_chat_history_for_install(
        INSTALL_A, title="No Such Chat") is False


def test_forget_all_chats(tmp_accounts, mail_capture):
    acc = _login(GMAIL, INSTALL_A, mail_capture)
    accounts_mod.save_data(acc["account_id"], {
        "chats": [_chat("Cricket", ["cricket match"])],
        "memory": {}, "settings": {}, "voice": None})
    assert accounts_mod.forget_chat_history_for_install(
        INSTALL_A) is True
    restored = accounts_mod.load_data(acc["account_id"])["data"]
    assert restored["chats"] == []
    assert restored["chat_summaries"] == []
    assert restored["chat_archive_meta"]["total_chats"] == 0
    assert accounts_mod.past_chat_summaries_for_install(
        INSTALL_A) == []


# ---------------------------------------------------------------------------
# No leak: summaries never reach the admin row or health
# ---------------------------------------------------------------------------

def test_no_summary_leak(tmp_accounts, mail_capture, client):
    acc = _login(GMAIL, INSTALL_A, mail_capture)
    accounts_mod.save_data(acc["account_id"], {
        "chats": [_chat("Cricket", ["cricket match kab hai"])],
        "memory": {}, "settings": {}, "voice": None})
    row = admin_users_mod.user_row(
        accounts_mod.get_account(GMAIL))
    assert "chat_summaries" not in row
    assert "cricket match kab hai" not in str(row)
    assert row["chat_titles"] == ["Cricket"]
    health = client.get("/v1/health").json()
    assert health["chat_archive"] == {
        "accounts_with_chats": 1, "total_chats": 1,
        "total_summaries": 1}
    assert "cricket" not in str(health["chat_archive"])
