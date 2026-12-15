"""FC-119 (greeting mirroring) — 2026-12-15, owner phone test
~14:04 PKT, parent-verified with own curls.

Live bug:
  - "hi bhai kaise ho" -> "Assalamualaikum Bhai Jan! Main theek
    hoon, shukriya. Aap sunao, kya ho raha hai aaj?" — the bot
    injected a salaam the user NEVER said. Correct: a casual
    reply ("Hi Bhai Jan! Main theek hoon, aap kaise ho?").

Owner's rule (his words): "Main is ko salaam kehta hi nahi
hoon, main kehta 'hi bhai, kaise ho' — ye kehta hai
'Assalamualaikum, main theek hoon'. Jab main Assalamualaikum
kahoon to ye tab Walaikum Assalam kahe."

Fix — GREETING MIRRORING (two sites):
  1. app/phrases.py: greeting_kind() classifies the greeting the
     USER used (salaam / morning / evening / casual; default
     casual — never inject salaam) and per-kind pools
     (_GREETING_SALAAM / _GREETING_CASUAL / _GREETING_MORNING /
     _GREETING_EVENING) hold only replies of that kind. The
     pipeline's GREETING step picks "greeting_" + kind first.
  2. app/pipeline.py _news_list_retrieval: the greeting prefix
     for a greeting opener + news question mirrors too
     (greeting_prefix) — "hi bhai, aaj kya naya hai?" gets
     "Hi Bhai Jan! ", while "Assalam-o-Alaikum Bhai Jan, aaj kya
     naya hai?" (Round 4 G-13) still gets "Walaikum Assalam
     Bhai Jan! ".
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import phrases

TOKEN = "3a8c8f7d-6b5a-4f2e-9d1c-8e7b6a5d4f3c"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _ask(text, history=None, language=None):
    body = {"install_id": TOKEN, "message": text,
            "history": history or []}
    if language is not None:
        body["language"] = language
    with TestClient(app) as client:
        resp = client.post(
            "/v1/answer", json=body, headers=HEADERS)
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# Layer 1 — the classifier: the greeting the USER used.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Assalamualaikum",
    "assalamualaikum bhai",
    "salam",
    "salam brother",
    "salaam",
    "aoa",
    "walaikum assalam",
    "Walaikum asslam brother",
    "slam",
    "wsalam",
    "assalam o alaikum",
    "assalam o alaikum bhai",
    "salam-o-alaikum bhai",
    "ji walaikum assalam",
    "Assalam-o-Alaikum Bhai Jan, aaj kya naya hai?",
    "السلام علیکم",
    "وعلیکم السلام",
])
def test_fc119_kind_salaam(text):
    assert phrases.greeting_kind(text) == "salaam", text


@pytest.mark.parametrize("text", [
    "hi bhai kaise ho",
    "hi",
    "hello",
    "hello bhai",
    "hey",
    "hey bhai",
    "good day",
    "ہیلو",
])
def test_fc119_kind_casual(text):
    assert phrases.greeting_kind(text) == "casual", text


@pytest.mark.parametrize("text", [
    "good morning",
    "Good morning bhai",
    "subah bakhair",
    "صبح بخیر",
    "Gud morning",
    "good moring",
])
def test_fc119_kind_morning(text):
    assert phrases.greeting_kind(text) == "morning", text


@pytest.mark.parametrize("text", [
    # Misspelled salaam (spelling tolerance, owner order
    # 2026-12-13): the canonicalizer maps these to
    # "assalamualaikum" / "alhamdulillah" before matching.
    "Assalamualikum",
    "Salamualikum",
    "Alhamdulliah",
    "Allhamdulliah",
    "Alhamdulillah",
])
def test_fc119_kind_salaam_misspelled(text):
    assert phrases.greeting_kind(text) == "salaam", text


@pytest.mark.parametrize("text", [
    # A bare how-are-you question has NO greeting word: it is
    # neither casual nor salaam — the natural Roman Urdu answer
    # is Alhamdulillah + "main theek hoon", with no salaam
    # injected. "hi bhai kaise ho" stays casual (the "hi" wins).
    "Kya hal hai?",
    "Aap kaisay hain?",
    "kaise ho",
    "bhai kaise ho",
    "How are you?",
    "کیا حال ہے؟",
])
def test_fc119_kind_howareyou(text):
    assert phrases.greeting_kind(text) == "howareyou", text


def test_fc119_hi_with_kaise_ho_stays_casual():
    assert phrases.greeting_kind("hi bhai kaise ho") == "casual"
    assert phrases.greeting_kind("hello, how are you?") == "casual"


@pytest.mark.parametrize("text", [
    "good evening",
    "good afternoon",
    "sham bakhair",
])
def test_fc119_kind_evening(text):
    assert phrases.greeting_kind(text) == "evening", text


# ---------------------------------------------------------------------------
# Layer 2 — the pools: no salaam word may appear in a non-salaam pool.
# ---------------------------------------------------------------------------

_SALAAM_WORDS = ("assalam", "salam", "salaam", "walaikum",
                 "wailaikum", "aoa", "السلام", "وعلیکم")


@pytest.mark.parametrize("kind,lang", [
    ("greeting_casual", "en"),
    ("greeting_casual", "ur-Latn"),
    ("greeting_casual", "ur"),
    ("greeting_morning", "en"),
    ("greeting_morning", "ur-Latn"),
    ("greeting_morning", "ur"),
    ("greeting_evening", "en"),
    ("greeting_evening", "ur-Latn"),
    ("greeting_evening", "ur"),
    # The how-are-you pool may say Alhamdulillah (the natural
    # answer to "kya hal hai?") but never Assalamualaikum /
    # Walaikum Assalam — the user never said salaam.
    ("greeting_howareyou", "en"),
    ("greeting_howareyou", "ur-Latn"),
    ("greeting_howareyou", "ur"),
])
def test_fc119_non_salaam_pools_have_no_salaam(kind, lang):
    variants = phrases.pool(kind, lang)
    assert isinstance(variants, list) and variants, (kind, lang)
    for v in variants:
        low = v.lower()
        assert not any(w in low for w in _SALAAM_WORDS), (kind, lang, v)


@pytest.mark.parametrize("lang", ["en", "ur-Latn", "ur"])
def test_fc119_salaam_pool_has_salaam(lang):
    variants = phrases.pool("greeting_salaam", lang)
    assert isinstance(variants, list) and variants, lang
    assert any(any(w in v.lower() for w in ("assalam", "salam",
                                            "walaikum", "السلام",
                                            "وعلیکم"))
               for v in variants), (lang, variants)


def test_fc119_news_prefix_mirrors():
    assert phrases.greeting_prefix("salaam", "ur-Latn") == \
        "Walaikum Assalam Bhai Jan! "
    assert phrases.greeting_prefix("casual", "ur-Latn") == \
        "Hi Bhai Jan! "
    assert phrases.greeting_prefix("morning", "ur-Latn") == \
        "Good morning Bhai Jan! "
    assert phrases.greeting_prefix("salaam", "ur") == \
        "وعلیکم السلام بھائی جان! "
    assert phrases.greeting_prefix("casual", "ur") == \
        "ہیلو بھائی جان! "
    assert "salam" not in phrases.greeting_prefix("casual", "en").lower()
    assert "assalam" not in phrases.greeting_prefix("casual", "en").lower()


# ---------------------------------------------------------------------------
# Layer 3 — end to end: the owner regression list.
# "hi bhai kaise ho" must NEVER get Assalamualaikum; salaam inputs
# must get Walaikum Assalam; "good morning" must get Good morning.
# ---------------------------------------------------------------------------

def test_fc119_hi_never_gets_salaam():
    for _ in range(5):
        d = _ask("hi bhai kaise ho")
        ans = d["answer"]
        low = ans.lower()
        assert "assalam" not in low and "salam" not in low \
            and "walaikum" not in low, ans
        assert low.startswith("hi"), ans


@pytest.mark.parametrize("text", [
    "Assalamualaikum",
    "salam",
    "aoa",
])
def test_fc119_salaam_gets_walaikum_assalam(text):
    d = _ask(text)
    ans = d["answer"]
    assert "assalam" in ans.lower() or "salaam" in ans.lower(), ans


@pytest.mark.parametrize("text", ["hello", "hey"])
def test_fc119_english_casual_stays_english(text):
    d = _ask(text)
    ans = d["answer"]
    assert ans.lower().startswith(("hello", "hi")), ans
    assert "assalam" not in ans.lower(), ans


def test_fc119_good_morning_mirrors():
    d = _ask("good morning")
    ans = d["answer"]
    assert ans.lower().startswith("good morning"), ans


# ---------------------------------------------------------------------------
# Layer 4 — the no_echo gate must not kill mirrored greetings.
# Live FC-070 P03 ("Walaikum assalam bhai") dead-ended: the salaam
# variant "Walaikum Assalam Bhai Jan! ..." starts with the user's
# exact greeting words, and quality.check_no_echo (the composer
# echo-hijack guard) rejected it — verification failed:no_echo.
# A conversational pool reply that mirrors the greeting is correct
# behaviour, not an echo-hijack, so the gate exempts conversational
# replies; the gate itself must still block KB/composer echoes.
# ---------------------------------------------------------------------------

def test_fc119_walaikum_assalam_bhai_with_language_hint():
    # The exact failing request shape (live battery runner sends
    # "language": "ur-Latn"). Rotation picks either salaam
    # variant; both must survive the quality gate.
    for _ in range(4):
        d = _ask("Walaikum assalam bhai", language="ur-Latn")
        ans = d["answer"]
        assert d.get("quality_check") == "passed", d
        assert "assalam" in ans.lower(), ans


def test_fc119_no_echo_exempts_conversational():
    from app import quality
    passed, failed, _ = quality.check(
        "Walaikum Assalam Bhai Jan! Alhamdulillah, main theek hoon.",
        question="Walaikum assalam bhai",
        language="ur-Latn", category="GREETING", confidence="verified",
        sources=[], origin="conversational", conversational=True)
    assert passed is True, failed


def test_fc119_no_echo_still_blocks_kb_echo():
    from app import quality
    passed, failed, _ = quality.check(
        "What is the speed of light? The speed of light is fast.",
        question="What is the speed of light?",
        language="en", category="GENERAL_KNOWLEDGE", confidence="verified",
        sources=[], origin="kb", score=1.0)
    assert passed is False
    assert failed == "no_echo"
