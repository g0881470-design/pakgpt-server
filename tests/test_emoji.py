"""Pak Nexus AI server — emoji understanding battery.

Owner phone test 2026-12-16 ~16:26 PKT (screenshot): he sent ONLY
emojis and the bot answered BOTH times with the dead-end
"Samajh nahi aaya Bhai Jan — thoda tafseel se batayein, kya poochna
hai?" His order: the bot must UNDERSTAND and RECOGNIZE ALL emojis.

Every case below must get a warm conversational reply in the user's
own language — never a dead-end, never English when the input is
Roman Urdu. The battery runs at three levels: emoji module units,
router-level (intent), and HTTP-level (live reply text).
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app import emoji as emoji_mod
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

# Exact failing inputs from the owner's screenshot (16 Dec ~16:26).
FAILING_1 = "🤣😂"
FAILING_2 = "✌️😍❤️✅😊🤗✋🤝😎🆗✌️😱"

ROMAN_URDU_MARKERS = ("Bhai Jan", "Bataiye", "kya", "theek", "acha",
                      "sunao", "batao", "khayal", "milte", "MashaAllah",
                      "Allah")


def _is_roman_urdu(text: str) -> bool:
    return any(m in text for m in ROMAN_URDU_MARKERS)


def _post(message: str, language: str = "ur-Latn"):
    r = client.post(
        "/v1/answer",
        json={"install_id": TOKEN, "message": message,
              "history": [], "language": language},
        headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200, (message, r.status_code, r.text[:200])
    return r.json()["answer"]


# --- module units ---------------------------------------------------

def test_is_emoji_only():
    assert emoji_mod.is_emoji_only("😂")
    assert emoji_mod.is_emoji_only(FAILING_1)
    assert emoji_mod.is_emoji_only(FAILING_2)
    assert emoji_mod.is_emoji_only("😂😂😂😂")  # 4 identical: the gibberish trap
    assert emoji_mod.is_emoji_only("😂!")  # attached punctuation
    assert emoji_mod.is_emoji_only("👨‍👩‍👧")  # ZWJ family sequence
    assert emoji_mod.is_emoji_only("👍🏽")  # skin tone
    assert emoji_mod.is_emoji_only("🇵🇰")  # flag pair
    assert emoji_mod.is_emoji_only("1️⃣")  # keycap
    assert emoji_mod.is_emoji_only("❤️🙏")
    assert not emoji_mod.is_emoji_only("😂 hello")
    assert not emoji_mod.is_emoji_only("hello")
    assert not emoji_mod.is_emoji_only("")
    assert not emoji_mod.is_emoji_only("123")
    assert not emoji_mod.is_emoji_only("😂 123")


def test_detect_emoji_mood_all_families():
    cases = {
        "😂": "laughing", "🤣😂": "laughing",
        "❤️": "love", "😍🥰": "love",
        "😊": "happy", "🙂": "happy",
        "👍": "ok", "✅": "ok",
        "👋": "greeting",
        "😢": "sad", "😭": "sad",
        "😡": "angry",
        "😱": "scared",
        "😲": "surprised",
        "🙏": "thanks",
        "🎉": "party", "🥳": "party",
        "😎": "cool",
        "🔥": "awesome", "💯": "awesome",
        "🤢": "sick",
        "😴": "tired",
        "🤔": "confused",
        "🇵🇰": "proud",
    }
    for text, mood in cases.items():
        assert emoji_mod.detect_emoji_mood(text) == mood, (text, mood)
    # The owner's long row: OK wins (5 ok-votes).
    assert emoji_mod.detect_emoji_mood(FAILING_2) == "ok"
    # An unmapped emoji votes for no mood.
    assert emoji_mod.detect_emoji_mood("🌀") is None
    assert emoji_mod.detect_emoji_mood("hello") is None


def test_extract_emojis_zwj_and_tones():
    assert len(emoji_mod.extract_emojis("👨‍👩‍👧")) == 1
    assert len(emoji_mod.extract_emojis("👍🏽👍🏻")) == 2
    assert len(emoji_mod.extract_emojis("🇵🇰🇵🇰")) == 2
    assert emoji_mod.extract_emojis("hello") == []


def test_emoji_reply_pools():
    for mood in emoji_mod._MOODS:
        for lang in ("en", "ur-Latn", "ur"):
            text = emoji_mod.emoji_reply(mood, lang)
            assert text, (mood, lang)
            assert "Samajh nahi aaya" not in text
            assert "I didn't quite catch that" not in text
        # Pak languages get a warm verbatim in-language reply.
        for lang in ("sd", "pa", "ps", "skr", "bal", "bn"):
            text = emoji_mod.emoji_reply(mood, lang)
            assert text, (mood, lang)


# --- router level ---------------------------------------------------

def test_router_emoji_only_is_casual():
    for message in (FAILING_1, FAILING_2, "😂", "😢", "👍", "🙏",
                    "🇵🇰", "😡", "😴", "🤔", "🎉", "❤️", "😂😂😂😂"):
        d = route(message, "ur-Latn", [])
        assert d.category == "CASUAL_CONVERSATION", (message, d.category)
        assert d.intent == "emoji", (message, d.intent)
    d = route(FAILING_1, "ur-Latn", [])
    assert d.topic == "emoji_laughing", d.topic
    d = route(FAILING_2, "ur-Latn", [])
    assert d.topic == "emoji_ok", d.topic


def test_router_emoji_plus_text_is_not_ambiguous():
    # Emoji + words must never fall to the AMBIGUOUS dead-end.
    for message in ("😂 aaj bohat maza aaya", "😢 match haar gaye",
                    "👍 theek hai", "😡 mujhe gussa aa raha hai",
                    "🙏 shukriya bhai jan"):
        d = route(message, "ur-Latn", [])
        assert d.category != "AMBIGUOUS", (message, d.category, d.intent)


def test_router_no_regression_on_plain_text():
    d = route("Pakistan ka dar-ul-hakumat kya hai?", "ur-Latn", [])
    assert d.category == "GENERAL_KNOWLEDGE", (d.category, d.intent)
    d = route("salam", "ur-Latn", [])
    assert d.category == "GREETING", (d.category, d.intent)


# --- HTTP level -----------------------------------------------------

def test_http_exact_failing_inputs_roman_urdu():
    for message in (FAILING_1, FAILING_2):
        ans = _post(message, "ur-Latn")
        for dead in DEAD_ENDS:
            assert dead not in ans, (message, ans)
        assert _is_roman_urdu(ans), (message, ans)


def test_http_exact_failing_inputs_english():
    for message in (FAILING_1, FAILING_2):
        ans = _post(message, "en")
        for dead in DEAD_ENDS:
            assert dead not in ans, (message, ans)


def test_http_emoji_only_battery():
    # Single emoji, pairs, long rows, mixed moods — 20 cases.
    cases = ["😂", "😭", "😡", "👍", "🙏", "🇵🇰", "😴", "🤔", "🎉",
             "❤️", "😱", "🔥", "😎", "🤢", "👋", "😲", "💯", "🥳",
             "😊😊😊", "😢😢😢😢"]
    for message in cases:
        ans = _post(message, "ur-Latn")
        for dead in DEAD_ENDS:
            assert dead not in ans, (message, ans)
        assert _is_roman_urdu(ans), (message, ans)


def test_http_emoji_plus_text_colours_reply():
    # Sad emoji + sad words: the empathy lead must colour the reply.
    ans = _post("😢 main udaas hoon", "ur-Latn")
    for dead in DEAD_ENDS:
        assert dead not in ans, ans
    assert "udaas" in ans, ans
    # Laughing emoji + happy words: warm, never a dead-end.
    ans = _post("😂 main bohat khush hoon", "ur-Latn")
    for dead in DEAD_ENDS:
        assert dead not in ans, ans
    assert _is_roman_urdu(ans), ans


def test_emotion_detect_mood_emoji_with_words():
    from app.emotion import detect_mood
    assert detect_mood("😢 match haar gaye") == "sad"
    assert detect_mood("😡 mujhe gussa aa raha hai") == "angry"
    # Emoji-only has no words: no lead (the router pool reply fits).
    assert detect_mood("😢") is None
    assert detect_mood("😂") is None
