"""FC-105 (acknowledgement goes to research) + FC-106 (self-features
go to research) — 2026-12-15, owner phone tests.

Live bugs (parent-verified with own curls 2026-12-15 ~10:17 PKT):
  - "OK, no problem brother" -> GENERAL_KNOWLEDGE, Serper dump about
    a "no problem" meme + source line.
  - "And which one is your core feature can I know about your core
    features" -> GENERAL_KNOWLEDGE, Serper dump inventing features
    PakGPT does not have (ZYTE call, geo locate*).

Fixes by design:
  - FC-105: router rule 1d strips an address tail before the word
    count + "no problem"/"no worries" join _ACKNOWLEDGE; the research
    guard denies acknowledgement-only messages (second layer).
  - FC-106: NEW app/features.py is the curated source of truth;
    intent SELF_FEATURES answers from it at step 0h, never research.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import features as features_mod
from app import intent as intent_mod
from app import research_guard as guard_mod
from app.router import route

TOKEN = str(uuid.uuid4())
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _ask(text, history=None):
    with TestClient(app) as client:
        resp = client.post(
            "/v1/answer",
            json={"install_id": TOKEN, "message": text,
                  "history": history or []},
            headers=HEADERS)
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# FC-105 — acknowledgement routing (local, no network)
# ---------------------------------------------------------------------------

ACK_VARIANTS = [
    "OK, no problem brother",
    "OK, no problem",
    "No problem bhai jan",
    "No worries brother",
    "koi masla nahi bhai",
    "Theek hai, koi baat nahi",
    "OK bro",
    "All good bhai",
    "کوئی مسئلہ نہیں",
    "You're welcome",
]


@pytest.mark.parametrize("text", ACK_VARIANTS)
def test_fc105_ack_routes_casual(text):
    d = route(text, "ur-Latn", [])
    assert d.category == "CASUAL_CONVERSATION", text


# The core variants must land on the acknowledge INTENT (and its
# warm pool reply). "All good bhai" is the exception by design:
# it contains "bhai", so the interjection rule (1c) wins over
# acknowledge where they overlap — the category is still
# CASUAL_CONVERSATION, which is what the live battery gates on.
@pytest.mark.parametrize("text", [
    "OK, no problem brother",
    "OK, no problem",
    "No problem bhai jan",
    "No worries brother",
    "koi masla nahi bhai",
    "Theek hai, koi baat nahi",
    "OK bro",
    "کوئی مسئلہ نہیں",
    "You're welcome",
])
def test_fc105_ack_intent(text):
    d = route(text, "ur-Latn", [])
    assert d.intent == "acknowledge", text


def test_fc105_ack_prefix_keeps_question():
    # "theek hai, capital batao" — acknowledgement prefix + real
    # question keeps its answer; the <= 3-word guard must not steal it.
    d = route("theek hai, capital batao", "ur-Latn", [])
    assert d.category == "GENERAL_KNOWLEDGE"


def test_fc105_meaning_question_not_ack():
    # "no problem ka matlab kya hai?" is a DEFINITION, not an
    # acknowledgement — the ack rule must not swallow it.
    d = route("no problem ka matlab kya hai?", "ur-Latn", [])
    assert d.intent != "acknowledge"
    assert d.category in ("MULTILINGUAL", "GENERAL_KNOWLEDGE")


def test_fc105_guard_denies_ack_only_research():
    dec = guard_mod.decide_research(
        intent="question", category="GENERAL_KNOWLEDGE",
        message="OK, no problem brother", effective="OK, no problem brother",
        kb_missed=True)
    assert dec.allowed is False
    assert dec.reason == "denied_acknowledgement_only"


def test_fc105_guard_allows_real_question():
    dec = guard_mod.decide_research(
        intent="question", category="GENERAL_KNOWLEDGE",
        message="no problem ka matlab kya hai?",
        effective="no problem ka matlab kya hai?", kb_missed=True)
    assert dec.allowed is True


# ---------------------------------------------------------------------------
# FC-106 — self-features detection (local, no network)
# ---------------------------------------------------------------------------

FEATURE_VARIANTS = [
    "And which one is your core feature can I know about your core features",
    "What are your core features?",
    "tum kya kya kar sakte ho?",
    "What can you do?",
    "tumhari khasiyat kya hai?",
    "aap kya kar sakte hain?",
    "PakGPT ki features kya hain?",
    "Can you tell me about your features?",
    "تمہاری خصوصیات کیا ہیں؟",
    "tum mein kya khaas hai?",
]


@pytest.mark.parametrize("text", FEATURE_VARIANTS)
def test_fc106_detects_self_features(text):
    assert features_mod.detect_self_features(text) is True, text


@pytest.mark.parametrize("text", [
    "What is a feature?",                    # definition, no self-ref
    "iPhone ke features kya hain?",          # someone else's features
    "What are your phone's features?",       # third-party object
    "Your features are great",              # praise, no question shape
    "tum mein kuch khaas nahi",              # negated put-down
    "PakGPT ko kyun banaya gaya hai? Koi khaas wajah?",  # MISSION (why-made), never features
    "why did he make you",                  # mission, English
    "Tumhe kis ne banaya hai?",             # maker question, never features
])
def test_fc106_does_not_fire_on_guards(text):
    assert features_mod.detect_self_features(text) is False, text


@pytest.mark.parametrize("text", FEATURE_VARIANTS)
def test_fc106_intent_is_self_features(text):
    d = intent_mod.detect_intent(text, "ur-Latn", [])
    assert d is not None, text
    assert d.intent == "SELF_FEATURES", text
    assert d.category == "CASUAL_CONVERSATION", text


def test_fc106_features_text_has_no_dump_markers():
    for lang in ("en", "ur-Latn", "ur"):
        t = features_mod.features_text(lang)
        assert "Source:" not in t
        assert "Serper" not in t
        assert "Tavily" not in t
        assert "ZYTE" not in t
        assert "yaad rakhenge" not in t
        # Honest about the image engine: being built, not live.
        assert "ban rah" in t or "being built" in t or "بن رہی" in t


def test_fc106_guard_denies_self_features_research():
    dec = guard_mod.decide_research(
        intent="self_features", category="CASUAL_CONVERSATION",
        message="What are your core features?",
        effective="What are your core features?", kb_missed=True)
    assert dec.allowed is False
    assert dec.reason == "denied_intent:self_features"


# ---------------------------------------------------------------------------
# API level — the exact owner inputs, end to end (no research fires)
# ---------------------------------------------------------------------------

def test_fc105_api_ok_no_problem_brother():
    data = _ask("OK, no problem brother")
    assert data["category"] == "CASUAL_CONVERSATION"
    reply = data["answer"]
    assert "Source:" not in reply
    assert "Serper" not in reply
    assert "Tavily" not in reply
    assert "meme" not in reply.lower()


def test_fc106_api_core_features():
    data = _ask(
        "And which one is your core feature can I know about your core features")
    assert data["category"] == "CASUAL_CONVERSATION"
    reply = data["answer"]
    assert "Chat with you" in reply
    assert "Make music" in reply
    assert "Source:" not in reply
    assert "Serper" not in reply
    assert "Tavily" not in reply
    assert "ZYTE" not in reply
    assert "geo locate" not in reply.lower()


def test_fc106_api_roman_urdu_features():
    data = _ask("tum kya kya kar sakte ho?")
    assert data["category"] == "CASUAL_CONVERSATION"
    reply = data["answer"]
    assert "Gaana banana" in reply
    assert "Source:" not in reply
    assert "Serper" not in reply


# ---------------------------------------------------------------------------
# Deploy E-9 — live-battery criteria (2026-12-15)
# ---------------------------------------------------------------------------

def test_e9_features_text_names_pakgpt():
    # FC-106 live battery: "PakGPT ki khaas baatein kya hain?" must
    # be answered with the name in it, in every language.
    for lang in ("en", "ur-Latn", "ur"):
        assert "PakGPT" in features_mod.features_text(lang), lang


def test_e9_ack_brother_answers_theek():
    # FC-105 live battery: "OK, no problem brother" must get a warm
    # Roman Urdu acknowledgement containing "theek".
    data = _ask("OK, no problem brother")
    assert data["category"] == "CASUAL_CONVERSATION"
    assert "theek" in data["answer"].lower(), data["answer"]
