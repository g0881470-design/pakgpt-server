"""Past-chat recall (Deploy G, 2026-12-16): the account's durable
per-chat summaries must be ANSWERABLE — "meri purani chats mein
kya tha?" lists what past chats were about (titles + topics +
turn counts), a topic word names one chat, "pehli chat" lists the
oldest first. No summaries answers honestly instead of inventing
a chat. Per-account: never another user's summaries.

Run: .venv/bin/python -m pytest tests/test_past_chat_recall.py -q
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import accounts as accounts_mod  # noqa: E402
from app import mailer as mailer_mod  # noqa: E402
from app import memory as memory_mod  # noqa: E402
from app import pipeline  # noqa: E402
from app import session_store as store_mod  # noqa: E402

INSTALL_A = "11111111-2222-3333-4444-555555555555"
INSTALL_B = "99999999-8888-7777-6666-555555555555"
GMAIL = "pastchat.test@gmail.com"
GMAIL_2 = "pastchat2.test@gmail.com"
NAME = "Muzamil Hussain Gupchani"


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


def _login(gmail, install_id, captured):
    res = accounts_mod.send_otp(gmail, install_id)
    assert res.get("ok"), res
    code = captured["otp"][accounts_mod.normalize_gmail(gmail)]
    out = accounts_mod.verify_otp(gmail, code, install_id,
                                  full_name=NAME)
    assert out.get("ok"), out
    return out


def _chat(title, questions):
    return {"title": title,
            "turns": [{"q": q, "a": "jawab"} for q in questions]}


def _summaries():
    return [
        {"title": "Cricket", "about": "cricket match kab hai",
         "topics": ["cricket", "match"], "turns": 2},
        {"title": "Cooking", "about": "biryani recipe batao",
         "topics": ["biryani", "recipe"], "turns": 3},
    ]


def _install():
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Detector: only real past-chat questions fire
# ---------------------------------------------------------------------------

def test_detector_matches_past_chat_questions():
    for q in ("Meri purani chats mein kya tha?",
              "meri purani chat mein kya tha",
              "pehli chat mein kya baat hui thi?",
              "pichli chat mein kya tha?",
              "kal kya poochha tha?",
              "maine kal kya poochha tha?",
              "What did I ask yesterday?",
              "what did we talk about?",
              "show my old chats",
              "meri purani baat batao"):
        assert memory_mod.recall_past_chats(q, "ur-Latn", []) is not None, q


def test_detector_ignores_other_questions():
    for q in ("kal kya hoga?",
              "mera naam kya hai?",
              "cricket match kab hai?",
              "ye purani baat hai",
              "mujhe biryani pasand hai",
              "Who won the Nobel Prize in 2026?"):
        assert memory_mod.recall_past_chats(q, "ur-Latn",
                                            _summaries()) is None, q


# ---------------------------------------------------------------------------
# Composer: list / oldest-first / topic-specific / empty
# ---------------------------------------------------------------------------

def test_empty_summaries_answer_honestly():
    ans = memory_mod.recall_past_chats("meri purani chats mein kya tha?",
                                       "ur-Latn", [])
    assert ans is not None
    assert "koi purani chat" in ans
    assert "Cricket" not in ans
    ans_en = memory_mod.recall_past_chats("what did we talk about?",
                                          "en", [])
    assert "don't have any past chats" in ans_en


def test_list_newest_first_capped_at_six():
    many = [{"title": f"Chat {i}", "about": f"sawal {i}",
             "topics": [], "turns": 1} for i in range(1, 9)]
    ans = memory_mod.recall_past_chats("meri purani chats mein kya tha?",
                                       "ur-Latn", many)
    assert "Chat 8" in ans and "Chat 3" in ans
    assert "Chat 2" not in ans  # only newest 6
    assert ans.index("Chat 8") < ans.index("Chat 7")


def test_pehli_chat_lists_oldest_first():
    ans = memory_mod.recall_past_chats("pehli chat mein kya tha?",
                                       "ur-Latn", _summaries())
    assert ans.index("Cricket") < ans.index("Cooking")


def test_topic_word_names_one_chat():
    ans = memory_mod.recall_past_chats(
        "cricket wali chat mein kya tha?", "ur-Latn", _summaries())
    assert "Cricket" in ans
    assert "Cooking" not in ans
    ans2 = memory_mod.recall_past_chats(
        "biryani wali purani chat batao", "ur-Latn", _summaries())
    assert "Cooking" in ans2
    assert "Cricket" not in ans2


# ---------------------------------------------------------------------------
# Full pipeline: account summaries answer; isolation holds
# ---------------------------------------------------------------------------

def test_pipeline_lists_account_chats(tmp_env, mail_capture):
    acc = _login(GMAIL, INSTALL_A, mail_capture)
    assert accounts_mod.save_data(acc["account_id"], {
        "chats": [_chat("Cricket", ["cricket match kab hai"]),
                  _chat("Cooking", ["biryani recipe batao",
                                    "masale konsay"])],
        "memory": {}, "settings": {}, "voice": None})["ok"]
    out = pipeline.run("meri purani chats mein kya tha?", "ur-Latn",
                       [], install_id=INSTALL_A)
    ans = out["answer"]
    assert "Cricket" in ans and "Cooking" in ans
    assert out["quality_check"] == "passed"
    assert out["sources"] == []


def test_pipeline_topic_chat_only(tmp_env, mail_capture):
    acc = _login(GMAIL, INSTALL_A, mail_capture)
    assert accounts_mod.save_data(acc["account_id"], {
        "chats": [_chat("Cricket", ["cricket match kab hai"]),
                  _chat("Cooking", ["biryani recipe batao"])],
        "memory": {}, "settings": {}, "voice": None})["ok"]
    out = pipeline.run("cricket wali chat mein kya tha?", "ur-Latn",
                       [], install_id=INSTALL_A)
    assert "Cricket" in out["answer"]
    assert "Cooking" not in out["answer"]


def test_pipeline_no_account_answers_honestly(tmp_env):
    out = pipeline.run("meri purani chats mein kya tha?", "ur-Latn",
                       [], install_id=_install())
    assert "koi purani chat" in out["answer"]
    assert out["quality_check"] == "passed"


def test_pipeline_other_user_chats_never_leak(tmp_env, mail_capture):
    a = _login(GMAIL, INSTALL_A, mail_capture)
    _login(GMAIL_2, INSTALL_B, mail_capture)
    assert accounts_mod.save_data(a["account_id"], {
        "chats": [_chat("Cricket", ["cricket match kab hai"])],
        "memory": {}, "settings": {}, "voice": None})["ok"]
    out = pipeline.run("meri purani chats mein kya tha?", "ur-Latn",
                       [], install_id=INSTALL_B)
    assert "Cricket" not in out["answer"]
    assert "koi purani chat" in out["answer"]


def test_pipeline_forgotten_chat_leaves_no_trace(tmp_env, mail_capture):
    acc = _login(GMAIL, INSTALL_A, mail_capture)
    assert accounts_mod.save_data(acc["account_id"], {
        "chats": [_chat("Cricket", ["cricket match kab hai"]),
                  _chat("Cooking", ["biryani recipe batao"])],
        "memory": {}, "settings": {}, "voice": None})["ok"]
    assert accounts_mod.forget_chat_history_for_install(
        INSTALL_A, title="cricket") is True
    out = pipeline.run("meri purani chats mein kya tha?", "ur-Latn",
                       [], install_id=INSTALL_A)
    assert "Cricket" not in out["answer"]
    assert "Cooking" in out["answer"]
