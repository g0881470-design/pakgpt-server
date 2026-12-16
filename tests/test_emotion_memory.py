"""Emotional intelligence + "what Pak Nexus AI calls you" + cross-chat
memory (owner order 2026-12-16 ~10:12 PKT, 96s voice note).

(1) Pak Nexus AI senses the user's feelings while chatting and answers
with matching warmth ("main bohat udaas hoon" -> a warm, human
reply, never a research dump, never a "learning" hint).
(2) The user sets what Pak Nexus AI calls them (Boss / Sir / Brother /
custom, changeable in Settings or in chat) — "Hi Pak Nexus AI" ->
"Hello Boss".
(3) Memory persists ACROSS chats: a name learned in chat A must
be recalled in a brand-new chat B with no history — even after
the disk session store is wiped (a redeploy), because the
account's durable memory is the source of truth.

Run: .venv/bin/python -m pytest tests/test_emotion_memory.py -q
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import accounts as accounts_mod  # noqa: E402
from app import answer as answer_mod  # noqa: E402
from app import emotion as emotion_mod  # noqa: E402
from app import mailer as mailer_mod  # noqa: E402
from app import pipeline  # noqa: E402
from app import session_facts as session_facts_mod  # noqa: E402


@pytest.fixture
def tmp_env(monkeypatch, tmp_path):
    """All server-side stores in temp dirs; Firestore forced off."""
    monkeypatch.setenv("ACCOUNT_DATA_DIR", str(tmp_path / "accounts"))
    monkeypatch.setenv("SESSION_FACTS_PATH",
                       str(tmp_path / "session_facts.json"))
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_path / "learnq"))
    monkeypatch.setattr(accounts_mod.firestore_client, "available",
                        lambda: False)
    return tmp_path


@pytest.fixture
def mail_capture(monkeypatch):
    captured = {"otp": {}}

    def _send_otp(to, code):
        captured["otp"][to] = code
        return True, None

    monkeypatch.setattr(mailer_mod, "send_otp_email", _send_otp)
    return captured


def _install_id():
    return str(uuid.uuid4())


def _login(gmail, install_id, captured):
    """Create/link the account for this install (mocked OTP)."""
    assert accounts_mod.send_otp(gmail, install_id)["ok"]
    # The code is captured under the CANONICAL Gmail (dots/+
    # stripped by the canonical-Gmail rule) — look it up that
    # way, or a dotted Gmail ("boss.test@...") KeyErrors here.
    out = accounts_mod.verify_otp(
        gmail, captured["otp"][accounts_mod.normalize_gmail(gmail)],
        install_id)
    assert out.get("ok"), out
    return out


def _set_address(gmail, install_id, captured, title):
    _login(gmail, install_id, captured)
    assert accounts_mod.set_address_for_install(install_id, title) is True


# ---------------------------------------------------------------------------
# Emotion detection (unit)
# ---------------------------------------------------------------------------

def test_detect_mood_matrix():
    assert emotion_mod.detect_mood("main bohat udaas hoon") == "sad"
    assert emotion_mod.detect_mood("mujhe gussa aa raha hai") == "angry"
    assert emotion_mod.detect_mood("main bohat thak gaya hoon") == "tired"
    assert emotion_mod.detect_mood("I am very happy today") == "happy"
    assert emotion_mod.detect_mood("mujhe tension ho rahi hai") == "stressed"
    assert emotion_mod.detect_mood("main akela mehsoos kar raha hoon") == "lonely"
    assert emotion_mod.detect_mood("bore ho raha hoon") == "bored"
    assert emotion_mod.detect_mood("main pareshan hoon") == "worried"
    assert emotion_mod.detect_mood("Salam") is None
    assert emotion_mod.detect_mood("Diesel ki price kitni hai?") is None
    # A question ABOUT an emotion is not the user feeling it.
    assert emotion_mod.detect_mood("udaas hone par kya karein?") is None


def test_empathy_lead_never_names_research_or_learning():
    for mood in ("sad", "happy", "angry", "stressed", "tired",
                 "worried", "lonely", "bored", "sick"):
        for lang in ("en", "ur-Latn", "ur"):
            lead = emotion_mod.empathy_lead(mood, lang, "Boss")
            assert lead, (mood, lang)
            low = lead.lower()
            assert "research" not in low
            assert "learn" not in low
            assert "seekh" not in low
            assert "internet" not in low
    assert emotion_mod.empathy_lead("nope", "ur-Latn") == ""


def test_address_greeting_unit():
    f = session_facts_mod.address_greeting
    assert f("Hello! I'm doing well, thank you!", "Boss") == \
        "Hello Boss! I'm doing well, thank you!"
    assert f("Hi there! I'm great!", "Sir") == "Hi Sir! I'm great!"
    assert f("Walaikum Assalam! I'm doing well!", "Boss") == \
        "Walaikum Assalam Boss! I'm doing well!"
    assert f("Alhamdulillah Bhai Jan! Walaikum assalam — main theek hoon.",
             "Boss") == "Alhamdulillah Boss! Walaikum assalam — main theek hoon."
    # Never doubled, no-op without a title.
    assert f("Hello Boss! I'm doing well!", "Boss") == \
        "Hello Boss! I'm doing well!"
    assert f("Hello! Hi!", None) == "Hello! Hi!"


# ---------------------------------------------------------------------------
# Emotion in live replies (full pipeline, gate included)
# ---------------------------------------------------------------------------

def test_sad_user_gets_warm_reply_no_research(tmp_env):
    out = pipeline.run("main bohat udaas hoon", "ur-Latn", [],
                       install_id=_install_id())
    ans = out["answer"]
    assert "dil halka" in ans
    assert out["sources"] == []
    assert out["quality_check"] == "passed"
    low = ans.lower()
    assert "research" not in low and "seekh" not in low


def test_happy_and_angry_get_matching_warmth(tmp_env):
    out = pipeline.run("I am very happy today", "en", [],
                       install_id=_install_id())
    assert "happy" in out["answer"].lower()
    assert out["quality_check"] == "passed"
    out = pipeline.run("mujhe gussa aa raha hai", "ur-Latn", [],
                       install_id=_install_id())
    assert "gussa" in out["answer"]
    assert out["quality_check"] == "passed"


def test_plain_greeting_gets_no_empathy_lead(tmp_env):
    out = pipeline.run("Salam", "ur-Latn", [], install_id=_install_id())
    ans = out["answer"]
    assert "dil halka" not in ans
    assert "udaas" not in ans
    assert out["sources"] == []


def test_sad_user_addressed_by_title(tmp_env, mail_capture):
    install = _install_id()
    _set_address("boss.test@gmail.com", install, mail_capture, "Boss")
    out = pipeline.run("main bohat udaas hoon", "ur-Latn", [],
                       install_id=install)
    assert out["answer"].startswith("Boss, ")
    assert "dil halka" in out["answer"]


# ---------------------------------------------------------------------------
# "What Pak Nexus AI calls you" in greetings
# ---------------------------------------------------------------------------

def test_greeting_uses_boss(tmp_env, mail_capture):
    install = _install_id()
    _set_address("boss.test@gmail.com", install, mail_capture, "Boss")
    # Greeting mirroring (FC-119): the reply uses the same kind of
    # greeting the user used, with the title in it — the owner's
    # "Hello Boss" / "Hi Boss". The pool rotates between variants,
    # so assert the shape, not one variant.
    out = pipeline.run("Hi Pak Nexus AI", "en", [], install_id=install)
    assert out["answer"].startswith(("Hello Boss", "Hi Boss"))
    assert "Bhai Jan" not in out["answer"]
    assert out["quality_check"] == "passed"
    out2 = pipeline.run("Hello Pak Nexus AI", "en", [], install_id=install)
    assert "Boss" in out2["answer"]
    assert out2["answer"].startswith(("Hello Boss", "Hi Boss"))


def test_greeting_uses_sir_roman_urdu(tmp_env, mail_capture):
    install = _install_id()
    _set_address("sir.test@gmail.com", install, mail_capture, "Sir")
    out = pipeline.run("Salam", "ur-Latn", [], install_id=install)
    assert "Sir" in out["answer"]
    assert "Bhai Jan" not in out["answer"]


def test_title_stated_in_chat_persists_across_chats(tmp_env, mail_capture):
    install = _install_id()
    _login("chat.test@gmail.com", install, mail_capture)
    # Chat A: the user sets the title in plain words.
    answer_mod.answer("Mujhe Boss bulao", "ur-Latn", [],
                      install_id=install)
    assert accounts_mod.address_for_install(install) == "Boss"
    # Chat B: a brand-new chat, no history at all. The greeting
    # mirrors the user's "Hi" (FC-119) with the title in it — the
    # pool rotates, so assert the shape, not one variant.
    out = pipeline.run("Hi Pak Nexus AI", "en", [], install_id=install)
    assert out["answer"].startswith(("Hello Boss", "Hi Boss"))
    assert "Bhai Jan" not in out["answer"]


def test_title_never_pollutes_name_recall(tmp_env, mail_capture):
    install = _install_id()
    _login("name.test@gmail.com", install, mail_capture)
    answer_mod.answer("Mera naam Muzamil hai", "ur-Latn", [],
                      install_id=install)
    answer_mod.answer("Mujhe Boss bulao", "ur-Latn", [],
                      install_id=install)
    out = pipeline.run("Mera naam kya hai?", "ur-Latn", [],
                       install_id=install)
    assert "Muzamil" in out["answer"]


# ---------------------------------------------------------------------------
# Cross-chat memory (the required regression test)
# ---------------------------------------------------------------------------

def test_cross_chat_name_recall_after_disk_wipe(tmp_env, mail_capture):
    """Chat A learns the name; the disk session store is then
    WIPED (a Railway redeploy); chat B, with no history, must
    still recall it — from the account's durable memory."""
    install = _install_id()
    _login("memory.test@gmail.com", install, mail_capture)
    # Chat A.
    answer_mod.answer("Mera naam Muzamil hai", "ur-Latn", [],
                      install_id=install)
    # The account mirror holds the name even before the wipe.
    assert accounts_mod.memory_for_install(install).get("name") == "Muzamil"
    # Simulate a redeploy: the disk session store is gone.
    facts_path = tmp_env / "session_facts.json"
    assert facts_path.exists()
    facts_path.unlink()
    assert not facts_path.exists()
    # Chat B: brand-new chat, NO history.
    out = pipeline.run("Mera naam kya hai?", "ur-Latn", [],
                       install_id=install)
    assert "Muzamil" in out["answer"], out
    assert out["quality_check"] == "passed"


def test_cross_chat_name_recall_same_container(tmp_env, mail_capture):
    install = _install_id()
    _login("memory2.test@gmail.com", install, mail_capture)
    answer_mod.answer("Mera naam Muzamil hai", "ur-Latn", [],
                      install_id=install)
    out = pipeline.run("Mera naam kya hai?", "ur-Latn", [],
                       install_id=install)
    assert "Muzamil" in out["answer"]
