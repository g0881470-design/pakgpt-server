"""Batch 1 (2026-12-15) — joke-language fix, R4-16 Modern Times,
R4-12 code-switch + dua.

- Joke-language: "joke" is an English loanword, not a Roman Urdu
  marker. "tell me a joke" must answer in English; "mujhe aik
  joke sunao" must answer in Roman Urdu.
- R4-16 (R4-R-08): "Modern Times" is Chaplin's 1936 film, not
  arithmetic and not the Modern Era. A bare "times" with no
  digits must never route to MATHEMATICAL.
- R4-12: a turn that switches language AND asks for a dua must
  do both — switch acknowledgement + the dua in the target
  language, mentioning the purpose (interview).
"""
import uuid

from fastapi.testclient import TestClient

from app.main import app
from app import kb
from app.language import detect_language, reply_language
from app.router import route

TOKEN = "anon-" + str(uuid.uuid4())
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
client = TestClient(app)


def ask(message, history=None, lang=None):
    body = {"install_id": TOKEN, "message": message, "history": history or []}
    if lang:
        body["language"] = lang
    return client.post("/v1/answer", json=body, headers=HEADERS)


# ---------------------------------------------------------------------------
# Joke-language.
# ---------------------------------------------------------------------------

def test_detect_language_tell_me_a_joke_is_english():
    assert detect_language("tell me a joke") == "en"


def test_detect_language_tell_me_a_funny_joke_is_english():
    assert detect_language("Tell me a funny joke") == "en"


def test_detect_language_roman_urdu_joke_stays_roman():
    assert detect_language("mujhe aik joke sunao") == "ur-Latn"
    assert detect_language("joke sunao") == "ur-Latn"
    assert detect_language("aik latifa sunao") == "ur-Latn"


def test_reply_language_english_joke_beats_roman_hint():
    # FL-01 rule: strong English detection wins over a ur-Latn hint.
    assert reply_language("en", "ur-Latn", "tell me a joke") == "en"


def test_english_joke_request_gets_english_joke():
    r = ask("tell me a joke")
    assert r.status_code == 200
    ans = r.json()["answer"]
    # One of the three English pool jokes, in English.
    assert any(s in ans for s in (
        "Why did the scarecrow win an award",
        "Why don't scientists trust atoms",
        "I told my computer I needed a break"))
    # And NOT a Roman Urdu joke.
    assert "bhoolne ki bemari" not in ans
    assert "paani bahut thanda" not in ans


def test_roman_urdu_joke_request_gets_roman_joke():
    r = ask("mujhe aik joke sunao")
    assert r.status_code == 200
    ans = r.json()["answer"]
    assert any(s in ans for s in (
        "bhoolne ki bemari hai",
        "ghar par light nahi thi",
        "aaj paani bahut thanda hai"))


# ---------------------------------------------------------------------------
# R4-16 — Modern Times.
# ---------------------------------------------------------------------------

def test_kb_search_modern_times_finds_film():
    hits = kb.search("Modern Times kya hai?")
    assert hits
    entry, score, _conf = hits[0]
    assert entry["trigger"] == "modern times"
    assert "1936" in entry["answer"]


def test_kb_search_modern_times_english_finds_film():
    hits = kb.search("What is Modern Times?")
    assert hits
    entry, _score, _conf = hits[0]
    assert entry["trigger"] == "modern times"


def test_modern_times_roman_urdu_answers_film_not_era():
    r = ask("Modern Times kya hai?")
    assert r.status_code == 200
    ans = r.json()["answer"]
    assert "1936" in ans and "Chaplin" in ans
    assert "Modern Era" not in ans and "modern era" not in ans


def test_modern_times_english_answers_film_not_era():
    r = ask("What is Modern Times?")
    assert r.status_code == 200
    ans = r.json()["answer"]
    assert "1936" in ans and "Chaplin" in ans
    assert "Modern Era" not in ans


def test_router_modern_times_not_mathematical():
    assert route("Modern Times kya hai?", "ur-Latn", []).category != "MATHEMATICAL"
    assert route("What is Modern Times?", "en", []).category != "MATHEMATICAL"


def test_router_times_with_digits_still_mathematical():
    # "times" with a number present still counts as maths.
    assert route("5 times 6 kitna hota hai?", "ur-Latn", []).category == "MATHEMATICAL"
    # NOTE: "What is 5 times 6?" routes GENERAL_KNOWLEDGE
    # (pre-existing "what is" GK boost, unchanged by this batch)
    # — it is not asserted here.


# ---------------------------------------------------------------------------
# Volcano sibling (R4-16 follow-up, found live 2026-12-15): the
# short superlative forms "largest volcano?" / "Sab se bara volcano
# konsa hai?" got a generic volcano definition, and the Roman Urdu
# full form got the English Mauna Loa answer (no answer_ur_latn).
# ---------------------------------------------------------------------------

def test_kb_search_largest_volcano_short_form():
    hits = kb.search("largest volcano?")
    assert hits
    entry, _score, _conf = hits[0]
    assert entry["trigger"] == "largest volcano"
    assert "Mauna Loa" in entry["answer"]


def test_largest_volcano_short_form_names_mauna_loa():
    r = ask("largest volcano?")
    assert r.status_code == 200
    ans = r.json()["answer"]
    assert "Mauna Loa" in ans and "Tamu Massif" in ans


def test_largest_volcano_roman_urdu_answers_in_roman_urdu():
    r = ask("Sab se bara volcano konsa hai?")
    assert r.status_code == 200
    ans = r.json()["answer"]
    assert "Mauna Loa" in ans
    assert "is the largest active volcano on Earth" not in ans


def test_largest_volcano_full_roman_form_answers_in_roman_urdu():
    r = ask("duniya ka sab se bara volcano konsa hai?")
    assert r.status_code == 200
    ans = r.json()["answer"]
    assert "Mauna Loa" in ans
    assert "is the largest active volcano on Earth" not in ans


# ---------------------------------------------------------------------------
# R4-12 — code-switch + dua in one turn.
# ---------------------------------------------------------------------------

def test_code_switch_with_dua_does_both():
    msg = ("bhai ab Urdu mein baat karte hain, English mein to main "
           "thak gaya, interview ke liye aik dua bhi bata do")
    r = ask(msg)
    assert r.status_code == 200
    ans = r.json()["answer"]
    # Switch acknowledgement, in Roman Urdu.
    assert "Urdu" in ans
    # A real dua in the target language.
    assert any(s in ans for s in ("Allah", "Ameen", "ameen"))
    # The purpose (interview) is mentioned, not dropped.
    assert "interview" in ans.lower()
