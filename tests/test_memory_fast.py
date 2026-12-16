"""Memory system upgrade (owner order 2026-12-16 ~16:03 PKT): the
memory system must be FAST like ChatGPT's — remember the user
across chats, recall instantly, keep their data safe on our own
server. The owner says the current memory is still not right.

What this file proves:
1. Cross-chat recall: a fact taught in chat A is recalled in a
   brand-new chat B with no history — same install AND a new
   install on the same account, even after the disk session store
   is wiped (a Railway redeploy).
2. Fast recall: with 2,000 stored installs, a cached recall is
   <50 ms (mean and max over 200 loads) with a >90% cache hit rate.
3. Per-account isolation: two accounts never see each other's
   memory — neither on disk nor in the account store.
4. A "bhool jao" REALLY forgets: delete_name / clear_all clear the
   account's durable memory too (before this fix the account copy
   kept the fact and the pipeline reloaded it next chat, so the
   "forgotten" name came back).
5. Identity: memory never stores or repeats another company's
   engine — teaching "tumhara naam Gemini hai" leaves the
   identity answer "Pak Nexus AI".

Run: .venv/bin/python -m pytest tests/test_memory_fast.py -q
"""
import json
import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import accounts as accounts_mod  # noqa: E402
from app import answer as answer_mod  # noqa: E402
from app import mailer as mailer_mod  # noqa: E402
from app import session_store as store_mod  # noqa: E402
from app.language import detect_language, reply_language  # noqa: E402


@pytest.fixture
def tmp_env(monkeypatch, tmp_path):
    """All server-side stores in temp dirs; Firestore forced off."""
    monkeypatch.setenv("ACCOUNT_DATA_DIR", str(tmp_path / "accounts"))
    monkeypatch.setenv("SESSION_FACTS_PATH",
                       str(tmp_path / "session_facts.json"))
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_path / "learnq"))
    monkeypatch.setattr(accounts_mod.firestore_client, "available",
                        lambda: False)
    store_mod.reset_stats()
    return tmp_path


@pytest.fixture
def mail_capture(monkeypatch):
    captured = {"otp": {}}

    def _send_otp(to, code):
        captured["otp"][to] = code
        return True, None

    monkeypatch.setattr(mailer_mod, "send_otp_email", _send_otp)
    return captured


def _iid():
    return str(uuid.uuid4())


def _lang(msg):
    return reply_language(detect_language(msg), None, msg)


def _ans(msg, install_id, history=None):
    return answer_mod.answer(msg, _lang(msg), history or [],
                             install_id=install_id)["answer"]


def _login(gmail, install_id, captured):
    """Create/link the account for this install (mocked OTP)."""
    assert accounts_mod.send_otp(gmail, install_id)["ok"]
    out = accounts_mod.verify_otp(
        gmail, captured["otp"][accounts_mod.normalize_gmail(gmail)],
        install_id)
    assert out.get("ok"), out
    return out


# ---------------------------------------------------------------------------
# 1. Cross-chat recall.
# ---------------------------------------------------------------------------

def test_cross_chat_recall_same_install(tmp_env):
    iid = _iid()
    t1 = _ans("Mera naam Ali hai, main Lahore mein rehta hoon.", iid)
    assert "Ali" in t1, t1
    # Brand-new chat: no history at all.
    t2 = _ans("Mera naam kya hai?", iid)
    assert "Ali" in t2, t2
    t3 = _ans("Mera sheher kaun sa hai?", iid)
    assert "Lahore" in t3, t3


def test_cross_chat_recall_new_install_same_account(tmp_env, mail_capture):
    gmail = "memfast1@gmail.com"
    a = _iid()
    _login(gmail, a, mail_capture)
    _ans("Mera naam Sara hai, main Karachi mein rehti hoon.", a)
    assert store_mod.load(a).get("name") == "Sara"
    assert accounts_mod.memory_for_install(a).get("name") == "Sara"
    # A Railway redeploy wipes the disk session store.
    os.remove(str(tmp_env / "session_facts.json"))
    assert store_mod.load(a) == {}
    # New install (new chat, new device) on the SAME account.
    b = _iid()
    _login(gmail, b, mail_capture)
    t = _ans("Mera naam kya hai?", b)
    assert "Sara" in t, t
    t2 = _ans("Mera sheher kaun sa hai?", b)
    assert "Karachi" in t2, t2


# ---------------------------------------------------------------------------
# 2. Fast recall (<50 ms) with 2,000 stored installs.
# ---------------------------------------------------------------------------

def test_recall_speed_with_2000_installs(tmp_env):
    path = str(tmp_env / "session_facts.json")
    data = {}
    for i in range(2000):
        data[str(uuid.uuid4())] = {
            "facts": {"name": f"User{i}", "city": "Lahore",
                      "colour": "green",
                      "prefs": {"address_as": "Bhai Jan"}},
            "updated_at": time.time()}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    ids = list(data)
    store_mod.reset_stats()
    # Warm the cache once (the first parse), then measure recalls.
    assert store_mod.load(ids[0]).get("name") == "User0"
    times = []
    for i in range(200):
        t0 = time.perf_counter()
        got = store_mod.load(ids[i % len(ids)])
        times.append((time.perf_counter() - t0) * 1000.0)
        assert got.get("name") == f"User{i % len(ids)}"
    mean_ms = sum(times) / len(times)
    max_ms = max(times)
    stats = store_mod.stats()
    assert stats["cache_hit_rate"] > 0.9, stats
    assert mean_ms < 50, (mean_ms, stats)
    assert max_ms < 50, (max_ms, stats)


def test_hit_rate_never_exceeds_one(tmp_env):
    """stats() itself reads the store to count records — that read
    must not count as a cache hit, or the hit rate exceeds 1.0 on
    a quiet server (seen live 2026-12-16: 1.167)."""
    iid = _iid()
    _ans("Mera naam Ali hai.", iid)
    for _ in range(5):
        store_mod.load(iid)
        stats = store_mod.stats()
        assert 0.0 <= stats["cache_hit_rate"] <= 1.0, stats


def test_account_cache_hit_rate(tmp_env, mail_capture):
    gmail = "memfast2@gmail.com"
    a = _iid()
    _login(gmail, a, mail_capture)
    _ans("Mera naam Bilal hai.", a)
    before = accounts_mod.store_cache_stats()
    for _ in range(10):
        assert accounts_mod.memory_for_install(a).get("name") == "Bilal"
    after = accounts_mod.store_cache_stats()
    assert after["hits"] > before["hits"], (before, after)
    assert after["hit_rate"] > 0.5, after


# ---------------------------------------------------------------------------
# 3. Per-account isolation.
# ---------------------------------------------------------------------------

def test_per_account_isolation(tmp_env, mail_capture):
    a = _iid()
    b = _iid()
    _login("memfasta@gmail.com", a, mail_capture)
    _login("memfastb@gmail.com", b, mail_capture)
    _ans("Mera naam Ali hai.", a)
    _ans("Mera naam Sara hai.", b)
    got_a = _ans("Mera naam kya hai?", a)
    assert "Ali" in got_a, got_a
    assert "Sara" not in got_a, got_a
    got_b = _ans("Mera naam kya hai?", b)
    assert "Sara" in got_b, got_b
    assert "Ali" not in got_b, got_b
    # Account-store level: neither account sees the other's memory.
    assert accounts_mod.memory_for_install(a).get("name") == "Ali"
    assert accounts_mod.memory_for_install(b).get("name") == "Sara"


def test_unlinked_install_sees_nothing(tmp_env):
    a = _iid()
    _ans("Mera naam Ali hai.", a)
    assert accounts_mod.memory_for_install(_iid()) == {}
    assert accounts_mod.memory_for_install(a) == {}


# ---------------------------------------------------------------------------
# 4. "Bhool jao" really forgets — disk AND account memory.
# ---------------------------------------------------------------------------

def test_forget_name_clears_account_memory(tmp_env, mail_capture):
    gmail = "memfast3@gmail.com"
    iid = _iid()
    _login(gmail, iid, mail_capture)
    _ans("Mera naam Ali hai, main Sindh se hoon.", iid)
    assert accounts_mod.memory_for_install(iid).get("name") == "Ali"
    out = answer_mod.answer("mera naam bhool jao",
                            _lang("mera naam bhool jao"), [],
                            install_id=iid)
    assert out.get("memory_action") == "delete_name", out
    assert store_mod.load(iid).get("name") is None
    # The account copy is gone too — the name must not come back.
    assert accounts_mod.memory_for_install(iid).get("name") is None
    # Origin survives a name-only deletion, in both copies.
    assert store_mod.load(iid).get("origin") == "Sindh"
    assert accounts_mod.memory_for_install(iid).get("origin") == "Sindh"
    got = _ans("Mera naam kya hai?", iid)
    assert "Aap ne apna naam abhi bataya nahi hai." in got, got


def test_forget_only_fact_really_forgets(tmp_env):
    """Regression (live 2026-12-16): when the name was the ONLY
    stored fact, "mera naam bhool jao" did NOT delete it — persist()
    popped the name, merged to {}, and save() early-returned on
    empty facts, so the record (and the name) survived and the
    next "Mera naam kya hai?" answered "Bilal" again."""
    iid = _iid()
    _ans("Mera naam Bilal hai.", iid)
    assert store_mod.load(iid).get("name") == "Bilal"
    out = answer_mod.answer("mera naam bhool jao",
                            _lang("mera naam bhool jao"), [],
                            install_id=iid)
    assert out.get("memory_action") == "delete_name", out
    assert store_mod.load(iid).get("name") is None
    assert store_mod.load(iid) == {}
    got = _ans("Mera naam kya hai?", iid)
    assert "Aap ne apna naam abhi bataya nahi hai." in got, got
    assert "Bilal" not in got, got


def test_forget_everything_clears_account_memory(tmp_env, mail_capture):
    gmail = "memfast4@gmail.com"
    iid = _iid()
    _login(gmail, iid, mail_capture)
    _ans("Mera naam Ali hai, main Sindh se hoon.", iid)
    assert accounts_mod.memory_for_install(iid).get("name") == "Ali"
    out = answer_mod.answer("sab bhool jao", _lang("sab bhool jao"),
                            [], install_id=iid)
    assert out.get("memory_action") is None, out  # confirm first
    hist = [{"role": "assistant",
             "text": "Sab kuch bhool jaun — naam, yaad ki hui baatein, sab?"}]
    out = answer_mod.answer("haan", _lang("haan"), hist, install_id=iid)
    assert out.get("memory_action") == "clear_all", out
    assert store_mod.load(iid) == {}
    assert accounts_mod.memory_for_install(iid) == {}
    got = _ans("Mera naam kya hai?", iid)
    assert "Aap ne apna naam abhi bataya nahi hai." in got, got


# ---------------------------------------------------------------------------
# 5. Identity: memory never stores or repeats a foreign engine.
# ---------------------------------------------------------------------------

def test_memory_never_repeats_foreign_engine(tmp_env):
    iid = _iid()
    _ans("Tumhara naam Gemini hai.", iid)
    got = _ans("Tum kaun ho?", iid)
    assert "Pak Nexus AI" in got, got
    assert "Gemini" not in got, got
    _ans("Tum ChatGPT ho.", iid)
    got2 = _ans("Tumhara naam kya hai?", iid)
    assert "Pak Nexus AI" in got2, got2
    assert "ChatGPT" not in got2, got2
    # And nothing foreign was stored as a fact.
    assert store_mod.load(iid).get("name") is None
