"""Pak Nexus AI server — casual one-word / short-input regression battery.

Owner phone test 2026-12-14 ~06:05 PKT (v1.16.15, server live):
  "Kia baat hy"      -> praise pool ("Shukriya... tareef") — WRONG, it is
                          a check-in ("what's up?"), not praise.
  "Kuch bhii nahii"  -> English dead-end ("I don't have a verified
                          answer...") — WRONG twice: "kuch bhi nahi" is
                          conversational "nothing", never a knowledge
                          question; and the reply was English while the
                          user wrote Roman Urdu.
  "Acha"             -> correct, kept ("Theek hai Bhai Jan, koi baat nahi").

Every case below must get a warm conversational reply in the user's own
language — never a dead-end, never English when the input is Roman Urdu.
The battery runs twice: router-level (intent) and HTTP-level (live reply
text). A separate live script (scripts/casual_battery_live.py) runs the
same 30 cases against the deployed Railway URL after every deploy.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.router import route

TOKEN = str(uuid.uuid4())
client = TestClient(app)

DEAD_ENDS = (
    "I don't have a verified answer",
    "Is ka jawab mere paas abhi nahi hai",
    "Us sawal ka jawab mere paas abhi nahi hai",
    "Us sawal ka jawab mere paas abhi bhi nahi hai",
    "Samajh nahi aaya",
    "I didn't quite catch that",
    "don't know everything",
    "built-in knowledge",
    "tafseel nahi hai",
)

# Distinctive Roman Urdu words — every ur-Latn casual pool contains at
# least one of these, so a reply containing one proves the reply is in
# Roman Urdu, not English.
ROMAN_URDU_MARKERS = ("Bhai Jan", "Bataiye", "kya", "theek", "acha",
                      "sunao", "batao", "khayal", "milte")

# (message, expected category, expected intent, reply must be Roman Urdu)
CASES = [
    ("acha", "CASUAL_CONVERSATION", "acknowledge", True),
    ("theek hai", "CASUAL_CONVERSATION", "acknowledge", True),
    ("kuch nahi", "CASUAL_CONVERSATION", "nothing", True),
    ("kuch bhi nahi", "CASUAL_CONVERSATION", "nothing", True),
    ("kia baat hy", "CASUAL_CONVERSATION", "whats_up", True),
    ("kya haal hai", "GREETING", "greeting", True),
    ("salam", "GREETING", "greeting", True),
    ("assalamualaikum", "GREETING", "greeting", True),
    ("shukriya", "CASUAL_CONVERSATION", "praise", True),
    ("bye", "CASUAL_CONVERSATION", "farewell", False),
    ("Allah Hafiz", "CASUAL_CONVERSATION", "farewell", True),
    ("han", "CASUAL_CONVERSATION", "acknowledge", True),
    ("nahi", "CASUAL_CONVERSATION", "acknowledge", True),
    ("sahi", "CASUAL_CONVERSATION", "acknowledge", True),
    ("ok", "CASUAL_CONVERSATION", "acknowledge", False),
    ("good", "CASUAL_CONVERSATION", "acknowledge", False),
    ("theek", "CASUAL_CONVERSATION", "acknowledge", True),
    ("bas", "CASUAL_CONVERSATION", "acknowledge", True),
    ("kuch nahi bas", "CASUAL_CONVERSATION", "nothing", True),
    ("kya kar rahe ho", "CASUAL_CONVERSATION", "doing", True),
    ("sunao", "CASUAL_CONVERSATION", "interjection", True),
    ("bolo", "CASUAL_CONVERSATION", "interjection", True),
    ("ji", "CASUAL_CONVERSATION", "acknowledge", True),
    ("haan ji", "CASUAL_CONVERSATION", "acknowledge", True),
    ("kya baat hai", "CASUAL_CONVERSATION", "whats_up", True),
    ("Kuch bhii nahii", "CASUAL_CONVERSATION", "nothing", True),
    ("kuch nahi hai", "CASUAL_CONVERSATION", "nothing", True),
    ("kya baat hy", "CASUAL_CONVERSATION", "whats_up", True),
    ("kuch bhi nahi hai", "CASUAL_CONVERSATION", "nothing", True),
    ("khuda hafiz", "CASUAL_CONVERSATION", "farewell", True),
    # POISON FIX (owner order 2026-12-16 ~14:42 PKT): both were
    # researched into TikTok/song dumps and LEARNED as verified
    # facts. They must route as warm casual replies, never as
    # knowledge questions.
    ("Main bhii theek hoon", "CASUAL_CONVERSATION", "wellbeing", True),
    ("Acha q nahii hy", "CASUAL_CONVERSATION", "acknowledge", True),
]


def _is_roman_urdu(answer: str) -> bool:
    return any(m in answer for m in ROMAN_URDU_MARKERS)


@pytest.mark.parametrize("message,category,intent,_roman", CASES)
def test_casual_battery_router(message, category, intent, _roman):
    d = route(message, "ur-Latn", [])
    assert d.category == category, message
    assert d.intent == intent, message


@pytest.mark.parametrize("message,category,intent,roman", CASES)
def test_casual_battery_http(message, category, intent, roman):
    r = client.post("/v1/answer",
                    json={"install_id": TOKEN, "message": message,
                          "history": []},
                    headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200, message
    data = r.json()
    assert data["category"] == category, (message, data)
    assert data["confidence"] == "verified", (message, data)
    ans = data["answer"]
    assert ans, message
    for dead in DEAD_ENDS:
        assert dead not in ans, (message, ans)
    if roman:
        assert _is_roman_urdu(ans), (message, ans)


def test_meal_question_is_chat_not_research():
    # C10T1 (live Round 5, 2026-12-14): "Good morning! I had a very
    # nice breakfast today, parathas with chai, what did you eat?"
    # went to Tavily and dumped breakfast articles in English.
    # "what did you eat" is a personal meal question about the
    # assistant — CHAT, never research. Same for the short forms.
    for m in ["Good morning! I had a very nice breakfast today, "
              "parathas with chai, what did you eat?",
              "what did you eat today?",
              "what did you have for lunch?",
              "have you eaten breakfast?"]:
        d = route(m, "en", [])
        assert d.category == "CASUAL_CONVERSATION", (m, d)
        assert d.intent == "chat", (m, d)
        r = client.post("/v1/answer",
                        json={"install_id": TOKEN, "message": m,
                              "history": []},
                        headers={"Authorization": f"Bearer {TOKEN}"})
        assert r.status_code == 200, m
        data = r.json()
        assert data["category"] == "CASUAL_CONVERSATION", (m, data)
        ans = data["answer"]
        for dead in DEAD_ENDS:
            assert dead not in ans, (m, ans)
        assert "Tavily" not in ans, (m, ans)
        assert "sources mention" not in ans.lower(), (m, ans)
        assert "the sources" not in ans.lower(), (m, ans)


def test_owner_phrases_exact():
    """The three exact owner phone phrases (2026-12-14 ~06:05 PKT)."""
    r = client.post("/v1/answer",
                    json={"install_id": TOKEN, "message": "Kia baat hy",
                          "history": []},
                    headers={"Authorization": f"Bearer {TOKEN}"})
    ans = r.json()["answer"]
    assert "tareef" not in ans.lower(), ans
    assert "Shukriya" not in ans, ans
    assert _is_roman_urdu(ans), ans

    r = client.post("/v1/answer",
                    json={"install_id": TOKEN, "message": "Kuch bhii nahii",
                          "history": []},
                    headers={"Authorization": f"Bearer {TOKEN}"})
    ans = r.json()["answer"]
    assert "I don't have a verified answer" not in ans, ans
    assert _is_roman_urdu(ans), ans

    r = client.post("/v1/answer",
                    json={"install_id": TOKEN, "message": "Acha",
                          "history": []},
                    headers={"Authorization": f"Bearer {TOKEN}"})
    ans = r.json()["answer"]
    assert _is_roman_urdu(ans), ans


def test_praise_still_works_for_real_praise():
    """Guard: a longer praise sentence keeps routing as praise —
    only the STANDALONE check-in moved to whats_up."""
    d = route("wah kya baat hai, bohat acha kaam kiya", "ur-Latn", [])
    assert d.category == "CASUAL_CONVERSATION"
    assert d.intent == "praise"
    d = route("Bhai Jan acha research kr rhy Hain aap", "ur-Latn", [])
    assert d.intent == "praise"


def test_nothing_with_hint_is_roman_urdu():
    """The app sends language='ur-Latn' — the reply must be Roman Urdu
    even for the neutral English forms of the battery."""
    for message in ("bye", "ok", "good"):
        r = client.post("/v1/answer",
                        json={"install_id": TOKEN, "message": message,
                              "history": [], "language": "ur-Latn"},
                        headers={"Authorization": f"Bearer {TOKEN}"})
        assert r.status_code == 200, message
        ans = r.json()["answer"]
        for dead in DEAD_ENDS:
            assert dead not in ans, (message, ans)
        assert _is_roman_urdu(ans), (message, ans)


def test_language_detection_spelling_variants():
    """F3: the dead-end path must detect Roman Urdu even for misspelled
    inputs — 'Kuch bhii nahii' detected as 'other' (then English)
    before the marker/canonical fixes."""
    from app.language import detect_language
    assert detect_language("Kuch bhii nahii") == "ur-Latn"
    assert detect_language("Kia baat hy") == "ur-Latn"
    assert detect_language("kuch nahi") == "ur-Latn"
    assert detect_language("kuch bhi nahi hai") == "ur-Latn"


def test_superlative_question_not_praise():
    """Round-5 merge live check 2026-12-14: "Hunza ghoomne ka behtareen
    waqt kaun sa hai?" got the PRAISE pool — bare "behtareen" in _PRAISE
    scored +3.0 casual and the KB never got the question. A superlative
    inside a factual question is not praise; only a short standalone
    compliment ("Behtareen!") or a directed phrase ("behtareen kaam")
    is praise."""
    for q in ("Hunza ghoomne ka behtareen waqt kaun sa hai?",
              "Pakistan ghoomne ka behtareen waqt kaun sa hai?",
              "Chai banane ka behtareen tareeqa kya hai?"):
        d = route(q, "ur-Latn", [])
        assert d.category == "GENERAL_KNOWLEDGE", (q, d.category, d.intent)
        assert d.intent == "question", (q, d.intent)
    # Short standalone compliment still routes praise.
    for msg in ("Behtareen!", "Umda!", "Behtareen bhai"):
        d = route(msg, "ur-Latn", [])
        assert d.category == "CASUAL_CONVERSATION", (msg, d.category)
        assert d.intent == "praise", (msg, d.intent)
    # Directed praise in a longer sentence still routes praise.
    d = route("Bhai Jan behtareen kaam kiya hai aap ne", "ur-Latn", [])
    assert d.intent == "praise", d
    # End-to-end: the Hunza question must return the round-5 KB answer.
    r = client.post("/v1/answer",
                    json={"install_id": TOKEN,
                          "message": "Hunza ghoomne ka behtareen waqt kaun sa hai?",
                          "history": []},
                    headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200
    ans = r.json()["answer"]
    assert "Hunza" in ans and "April" in ans, ans
    assert r.json()["confidence"] == "verified", r.json()
