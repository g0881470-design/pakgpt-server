"""Pak Nexus AI server — Roman Urdu music-request safety net (rule 1e18).

Owner-tested failure 2026-12-14 ~16:20 PKT (parent-verified by own
curls): "GANA bnao" AND "gaana banao" both returned the ENGLISH
dead-end "I didn't quite catch that — could you say a little more
about what you'd like to know?" from /v1/answer. Two faults:
  (1) a Roman Urdu music request dead-ended at all — the app client
      (v1.16.17) should intercept it, but the server must ALSO never
      dead-end on it;
  (2) language purity — a Roman Urdu input got a full ENGLISH reply.
The app side ("bnao" spelling missing from TRIGGERS_RU) is fixed
separately in v1.16.18. This battery is the SERVER side: every music
request (all spelling variants incl. "bnao") routes to
music_request and gets the music guide IN THE MESSAGE'S OWN
language — never the English dead-end template for a Roman Urdu
input. The battery runs twice: router-level (intent) and
HTTP-level (live reply text), including the exact live failure
mode: language="en" sent with a Roman Urdu message.
"""
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.router import route

TOKEN = "anon-" + str(uuid.uuid4())
client = TestClient(app)

DEAD_ENDS = (
    "I don't have a verified answer",
    "Is ka jawab mere paas abhi nahi hai",
    "Samajh nahi aaya",
    "سمجھ نہیں آیا",
    "I didn't quite catch that",
    "don't know everything",
    "built-in knowledge",
    "tafseel nahi hai",
)

# GSD denylist English-word list (live_verify_round4_gsd.py):
# a Roman Urdu reply must not contain any of these.
EN_WORDS = re.compile(
    r"\b(the|with|from|about|this|that|and|for|was|were|information|"
    r"sources|powered|supporting|designed|describes|mentions|according|"
    r"provides|focus|entire|various|it's|i'm|don't|can't|let's|"
    r"federal|effect|december|container|offers|including)\b", re.I)

# (message, language-hint, expected reply language)
MUSIC_CASES = [
    ("GANA bnao", "ur-Latn", "ur-Latn"),
    ("gaana banao", "ur-Latn", "ur-Latn"),
    ("gaana bnao", "ur-Latn", "ur-Latn"),
    ("gana banao", "ur-Latn", "ur-Latn"),
    ("geet banao", "ur-Latn", "ur-Latn"),
    ("song banao", "ur-Latn", "ur-Latn"),
    ("mujhe gaana sunao", "ur-Latn", "ur-Latn"),
    ("ghazal gaana banao", "ur-Latn", "ur-Latn"),
    ("gaana bana do", "ur-Latn", "ur-Latn"),
    ("gaana bana dein", "ur-Latn", "ur-Latn"),
    ("mujhe gaana chahiye", "ur-Latn", "ur-Latn"),
    ("make a song", "en", "en"),
    ("گانا بناؤ", "ur", "ur"),
    ("گانا سناؤ", "ur", "ur"),
    ("گیت بناؤ", "ur", "ur"),
]

# Must NOT route to music_request: lyrics (composer), factual
# (research), play-an-existing-song (chat).
NOT_MUSIC = [
    ("gaana likh do", "ur-Latn"),
    ("gaana kya hai", "ur-Latn"),
    ("gaana kaise banta hai", "ur-Latn"),
    ("wo gaana sunao", "ur-Latn"),
    ("yeh gaana sunao", "ur-Latn"),
    ("how is a song made", "en"),
    ("گانا لکھ دو", "ur"),
    ("گانا کیا ہے", "ur"),
]


def _answer(msg, language):
    r = client.post(
        "/v1/answer",
        json={"message": msg, "install_id": TOKEN,
              "language": language, "history": []},
        headers={"Authorization": "Bearer " + TOKEN})
    assert r.status_code == 200, r.text
    return r.json()["answer"]


@pytest.mark.parametrize("msg,lang,_expected", MUSIC_CASES)
def test_music_request_router(msg, lang, _expected):
    d = route(msg, lang, [])
    assert d.category == "CASUAL_CONVERSATION", d
    assert d.intent == "music_request", d


@pytest.mark.parametrize("msg,lang", NOT_MUSIC)
def test_not_music_request_router(msg, lang):
    d = route(msg, lang, [])
    assert d.intent != "music_request", d


@pytest.mark.parametrize("msg,lang,expected", MUSIC_CASES)
def test_music_request_http(msg, lang, expected):
    ans = _answer(msg, lang)
    for dead in DEAD_ENDS:
        assert dead not in ans, ans
    assert "gaana" in ans or "song" in ans or "گانا" in ans, ans
    # The guide names the genres and asks which one.
    assert "ghazal" in ans or "غزل" in ans, ans
    if expected == "ur-Latn":
        assert not EN_WORDS.search(ans), ans
        assert not re.search(r"[\u0600-\u06FF]", ans), ans
    elif expected == "en":
        assert "song" in ans.lower(), ans
        assert not re.search(r"[\u0600-\u06FF]", ans), ans
    elif expected == "ur":
        assert re.search(r"[\u0600-\u06FF]", ans), ans
        assert not re.search(r"[A-Za-z]", ans), ans


def test_music_request_http_wrong_hint_still_roman_urdu():
    # The exact live failure mode: the app sent a Roman Urdu message
    # and the server answered in English. The handler replies in the
    # MESSAGE'S detected language, never the hint.
    ans = _answer("GANA bnao", "en")
    for dead in DEAD_ENDS:
        assert dead not in ans, ans
    assert not EN_WORDS.search(ans), ans
    assert "gaana" in ans, ans


def test_music_request_http_no_hint_still_roman_urdu():
    r = client.post(
        "/v1/answer",
        json={"message": "gaana banao", "install_id": TOKEN,
              "history": []},
        headers={"Authorization": "Bearer " + TOKEN})
    assert r.status_code == 200, r.text
    ans = r.json()["answer"]
    for dead in DEAD_ENDS:
        assert dead not in ans, ans
    assert not EN_WORDS.search(ans), ans
    assert "gaana" in ans, ans
