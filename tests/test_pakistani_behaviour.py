"""Pakistani behaviour system (owner order 2026-12-16 ~12:53 PKT).

The engine must behave like a warm Pakistani person — Assalamualaikum /
Walaikum Assalam, respectful Aap / Bhai Jan, polite humble tone, never
rude or cold, Pakistani cultural awareness (Eid, Ramadan, Pakistan Day).
This is a persona layer in the composer: it colours EVERY reply.

Tests:
- The persona rulebook is wired into the second brain's system prompt.
- The quality gate FAILS any reply with cold machine phrasing.
- Casual chats feel like talking to a warm Pakistani friend: greetings
  get Walaikum Assalam, replies carry warmth markers, zero cold
  phrasing, zero research calls, quality passed.
- Pakistani festival questions get cultural answers from the KB.

Run: .venv/bin/python -m pytest tests/test_pakistani_behaviour.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config as config_mod  # noqa: E402
from app import persona as persona_mod  # noqa: E402
from app import pipeline as pipeline_mod  # noqa: E402
from app import quality as quality_mod  # noqa: E402
from app import research_engine as research_engine_mod  # noqa: E402
from app import search as search_mod  # noqa: E402
from app import second_brain as second_brain_mod  # noqa: E402


# ---------------------------------------------------------------------------
# The rulebook itself
# ---------------------------------------------------------------------------

def test_persona_rules_cover_the_order():
    rules = persona_mod.PERSONA_RULES
    for must in ("Assalamualaikum", "Walaikum Assalam", "Aap",
                 "Bhai Jan", "Pakistani", "Eid", "Ramadan",
                 "Pakistan Day", "respect", "humble", "warm"):
        assert must in rules, must
    # Behaviour refinement (owner order 16 Dec ~13:01 PKT): the
    # Pakistani behaviour applies to ENGLISH users too — same warmth,
    # respect and hospitality, delivered IN ENGLISH.
    assert "When the user speaks English" in rules
    assert "language-independent" in rules
    for never in ("language model", "cold machine"):
        assert never in rules.lower() or "never" in rules.lower(), never


def test_second_brain_system_prompt_carries_persona():
    assert persona_mod.PERSONA_RULES in second_brain_mod._SYSTEM
    assert "Pak Nexus AI" in second_brain_mod._SYSTEM


def test_is_cold_detects_machine_phrasing():
    assert persona_mod.is_cold(
        "As an AI language model, I cannot help with that.")
    assert persona_mod.is_cold("I am just an AI, I have no feelings.")
    assert persona_mod.is_cold("Sorry, I don't have the ability to do that.")
    assert not persona_mod.is_cold(
        "Walaikum Assalam Bhai Jan! Kaise hain aap? Bataiye, kya madad karoon?")
    assert not persona_mod.is_cold(
        "Eid-ul-Fitr Ramadan ke rozaon ke baad manayi jane wali khushi ki Eid hai.")


# ---------------------------------------------------------------------------
# The quality gate enforces it
# ---------------------------------------------------------------------------

def test_quality_gate_fails_cold_reply():
    ok, failed, _gap = quality_mod.check(
        "As an AI language model, I cannot help with that.",
        question="Salam", language="en", category="GENERAL_KNOWLEDGE",
        confidence="verified", sources=[], origin="conversational",
        conversational=True)
    assert ok is False
    assert failed == "warmth"


def test_quality_gate_passes_warm_reply():
    ok, failed, _gap = quality_mod.check(
        "Walaikum Assalam Bhai Jan! Main theek hoon, aap bataiye — "
        "kya madad karoon?",
        question="Salam", language="ur-Latn",
        category="CASUAL_CONVERSATION", confidence="verified",
        sources=[], origin="conversational", conversational=True)
    assert ok is True, failed


# ---------------------------------------------------------------------------
# Live pipeline: casual chats feel Pakistani-warm
# ---------------------------------------------------------------------------

def _patch_all_search(monkeypatch):
    calls = []

    def _research_question(*a, **k):
        calls.append("research_question")
        return {"status": "no_sources", "reason": "no sources",
                "claim": "", "agreement": "none", "sources": [],
                "evidence": "", "hit": None}

    monkeypatch.setattr(research_engine_mod, "research_question",
                        _research_question)
    for name in ("collect_sources", "web_search", "tavily_search",
                 "tavily_search_news", "serper_search",
                 "ddg_instant_answer", "direct_page_fetch"):
        def _rec(*a, _n=name, **k):
            calls.append("search." + _n)
            return []
        monkeypatch.setattr(search_mod, name, _rec)
    return calls


CASUAL_CHATS = [
    ("Salam", "ur-Latn", "walaikum assalam"),
    ("Assalamualaikum", "ur-Latn", "walaikum assalam"),
    ("kya haal hai", "ur-Latn", None),
    ("shukriya", "ur-Latn", None),
    ("Hello Bhai Jan", "en", None),
    # English users get the SAME Pakistani warmth, in English
    # (owner order 16 Dec ~13:01 PKT). "How are you?" rotates
    # between "I'm doing great, thank you!" and "Hi there! I'm
    # doing great — how about you?" — "great" is in both variants,
    # "thank you" only in one, so the expectation is "great".
    ("How are you?", "en", "great"),
    ("Thank you", "en", "thank you"),
    ("Thank you so much", "en", "thank you"),
]


@pytest.mark.parametrize("message,lang,expect", CASUAL_CHATS)
def test_casual_chat_is_warm_pakistani(message, lang, expect, monkeypatch):
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    calls = _patch_all_search(monkeypatch)
    out = pipeline_mod.run(message, lang, [])
    ans = out["answer"]
    assert calls == [], (message, calls)
    assert out.get("quality_check") == "passed", (message, out)
    assert not persona_mod.is_cold(ans), (message, ans)
    assert persona_mod.has_warmth(ans, lang), (message, ans)
    if expect:
        assert expect in ans.lower(), (message, ans)


FESTIVAL_QUESTIONS = [
    ("Eid-ul-Fitr kya hai?", "ur-Latn", "Eid Mubarak"),
    ("Ramadan kya hai?", "ur-Latn", "roza"),
    ("14 August kya hai?", "ur-Latn", "Youm-e-Azadi"),
    ("23 March kya hai?", "ur-Latn", "Lahore Resolution"),
    ("Chaand Raat kya hai?", "ur-Latn", "mehndi"),
    ("What is Eid-ul-Fitr?", "en", "Eid Mubarak"),
    ("What is Ramadan?", "en", "fast"),
]


@pytest.mark.parametrize("message,lang,expect", FESTIVAL_QUESTIONS)
def test_pakistani_festival_questions_answered(
        message, lang, expect, monkeypatch):
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    calls = _patch_all_search(monkeypatch)
    out = pipeline_mod.run(message, lang, [])
    ans = out["answer"]
    assert calls == [], (message, calls)
    assert out.get("quality_check") == "passed", (message, out)
    assert not persona_mod.is_cold(ans), (message, ans)
    assert expect.lower() in ans.lower(), (message, ans)


def test_festival_entries_in_kb():
    assert len(persona_mod.PAKISTANI_FESTIVALS) >= 6
    for key, text in persona_mod.PAKISTANI_FESTIVALS.items():
        assert text and len(text) > 40, key
