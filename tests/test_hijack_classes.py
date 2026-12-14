"""Class-coverage battery: the hijack classes found by the intent audit
(merge 2026-12-14). Owner order 2026-12-14 ~07:33 PKT: fix by DESIGN so
the mistake can never happen again — every fix covers the WHOLE class
(all variants, spellings, similar intents), with a battery proving the
class is fixed, not one phrase.

Audit baseline (900 staging questions, rounds 5-13, REAL router):
28 hijacked (3.1%) in 6 classes:
  C1 whats-up/history  "kya hua" in history questions  (4)
  C2 compliment        "great" in proper nouns         (5)
  C3 news words        "aaj"/"match"/"jeeta"/"present" (12)
  C4 greeting words    "salam" in a name, "kaisa hai"  (2)
  C5 creative words    "ghazal"/"shayari"/"kahani"     (4)
  C6 weather           bare "mausam" (season)          (1 live, class)

Router-level for ALL classes (no network). HTTP-level only for
questions whose KB answers are already live (rounds 5-9); rounds
10-13 HTTP checks are covered by the per-round live verification
after their merge.
"""
from fastapi.testclient import TestClient
import pytest
from app.router import route
from app.weather import detect_weather_question
from app.main import app
import uuid

FACTUAL = {"GENERAL_KNOWLEDGE", "HISTORICAL", "EDUCATIONAL", "TECHNICAL",
           "ANALYTICAL", "MATHEMATICAL", "CODING", "MIXED", "MULTILINGUAL"}

CLIENT = TestClient(app)


def _cat(msg):
    return route(msg, "ur-Latn", []).category


def _tok():
    return "anon-" + str(uuid.uuid4())


# --- C1: "kya hua" is a history question, not whats-up --------------
@pytest.mark.parametrize("msg", [
    "Sarajevo mein 28 June 1914 ko kya hua tha jis se Pehli Jang-e-Azeem shuru hui?",
    "Mount St Helens ke 1980 ke dhamake mein kya hua tha?",
    "1947 mein kya hua tha?",
    "Matterhorn pehli baar kab sar hua tha aur is din kya hua tha?",
    "11 November 1918 ko kya hua aur Versailles ka muahida kab hua?",
])
def test_c1_history_kya_hua_is_factual(msg):
    assert _cat(msg) in FACTUAL


# --- C2: "great" inside a proper noun is not a compliment -----------
@pytest.mark.parametrize("msg", [
    "Great Salt Lake ka pani khara kyun hai?",
    "Great Britain jazeera kitna bara hai aur is par kaun se mulk hain?",
    "Serengeti mein Great Migration mein kitne janwar hissa lete hain?",
    "Great Victoria Desert Australia ka sab se bara registan kyun hai?",
    "Great Sandy Desert kahan hai aur kitna bara hai?",
    "Duniya ki sab se khoobsurat jagah kaun si hai?",
    "Sab se zabardast player kaun hai?",
])
def test_c2_great_proper_noun_is_factual(msg):
    assert _cat(msg) in FACTUAL


# --- C3: news words inside a factual question -----------------------
@pytest.mark.parametrize("msg", [
    "Hockey ka match kitni der ka hota hai?",
    "Football ka match kitni der ka hota hai?",
    "Present simple tense kya hota hai?",
    "Kya aaj bhi dinosaur zinda hain?",
    "Pakistan hockey team ne aakhri dafa World Cup kab jeeta tha?",
    "Eiffel Tower kahan hai, kab bana tha aur aaj is ki unchai kitni hai?",
    "FIFA World Cup 2026 kahan hua aur final kis ne jeeta?",
    "Arshad Nadeem se pehle Pakistan ka aakhri Olympic medal kis ne jeeta tha?",
])
def test_c3_news_words_in_factual_question(msg):
    assert _cat(msg) in FACTUAL


# --- C4: greeting words inside a name / a "kaisa hai" question ------
@pytest.mark.parametrize("msg", [
    "Dr Abdus Salam kaun the?",
    "Chai ya coffee zyada peena sehat ke liye kaisa hai?",
])
def test_c4_greeting_word_in_factual_question(msg):
    assert _cat(msg) in FACTUAL


# --- C5: creative words ABOUT a topic are factual -------------------
@pytest.mark.parametrize("msg", [
    "Ghazal ka har sher alag mazmoon par kyun ho sakta hai jabke nazm mein nahi?",
    "Shayari mein takhallus kya hota hai?",
    "Bran Castle Dracula ki kahani se kyun jora jata hai?",
])
def test_c5_creative_word_about_topic_is_factual(msg):
    assert _cat(msg) in FACTUAL


# --- C6: bare "mausam" is a season, not a weather question ----------
@pytest.mark.parametrize("msg", [
    "Pakistan ki sab se ahem fasal kaun si hai aur ye kis mausam mein boi jati hai?",
    "Aam kis mausam mein pakta hai?",
    "Mausam ki tabdeeli se sehat par kya asar hota hai?",
    "Mausami phal kaun se hain?",
    "Temperature kya hoti hai?",
    # "Barish ka mausam kab aata hai?" is NOT here: the rain detector
    # treats rain-timing as a weather question by design.
])
def test_c6_season_questions_not_weather(msg):
    assert detect_weather_question(msg) is None


@pytest.mark.parametrize("msg,expected", [
    ("Mausam kaisa hai?", ""),
    ("Aaj mausam kaisa hai?", ""),
    ("Lahore ka mausam kaisa hai?", "lahore"),
    ("Kal mausam kaisa hoga?", ""),
    ("Lahore ka mosam kaisa hai?", "lahore"),
    ("Temperature kitni hai?", ""),
])
def test_c6_real_weather_questions_still_work(msg, expected):
    assert detect_weather_question(msg) == expected


# --- No-regression: real casual talk still routes casual ------------
@pytest.mark.parametrize("msg,cat", [
    ("Kia baat hy", "CASUAL_CONVERSATION"),
    ("Bhai q ab kia hogya hy", "CASUAL_CONVERSATION"),
    ("Kya hua?", "CASUAL_CONVERSATION"),
    ("Mujhe bhook lagi hai", "CASUAL_CONVERSATION"),
    ("Main udaas hoon", "CASUAL_CONVERSATION"),
    ("Mujhe gussa aa raha hai", "CASUAL_CONVERSATION"),
    ("Shukriya Bhai Jan", "CASUAL_CONVERSATION"),
    ("Behtareen!", "CASUAL_CONVERSATION"),
    ("wah kya baat hai, bohat acha kaam kiya", "CASUAL_CONVERSATION"),
    ("Mujhe aap pasand hain", "CASUAL_CONVERSATION"),
    ("Joke sunao", "CASUAL_CONVERSATION"),
    ("Kal ka match kaun jeeta?", "CURRENT_AFFAIRS"),
    ("Aaj ki khabar batao", "CURRENT_AFFAIRS"),
])
def test_no_regression_casual_still_casual(msg, cat):
    assert _cat(msg) == cat


@pytest.mark.parametrize("msg", [
    "Mujhe aik kahani sunao",
])
def test_no_regression_creative_request_still_creative(msg):
    assert _cat(msg) == "CREATIVE"


def test_no_regression_bare_kahani_sunao_is_interjection():
    # CHANGED 2026-12-15 (discipline CD2-RV-01/04): the bare form
    # "Kahani sunao" is a creative request, not an interjection —
    # the discipline gate requires a story. "Sher sunao" routes
    # GENERAL_KNOWLEDGE (not CREATIVE — the FB regression test
    # requires exactly that category, since "sher" is also a lion;
    # the pipeline's step 5b still composes the sher via composer
    # detection). The FL-04-era behaviour (CASUAL) is superseded.
    assert _cat("Kahani sunao") == "CREATIVE"
    assert _cat("Sher sunao") == "GENERAL_KNOWLEDGE"
    assert _cat("sunao") == "CASUAL_CONVERSATION"


# --- HTTP-level: KB-backed factual cases reach the KB answer --------
@pytest.mark.parametrize("msg,needle", [
    ("Hockey ka match kitni der ka hota hai?", "60 minute"),
    ("Present simple tense kya hota hai?", "present simple"),
    ("Sarajevo mein 28 June 1914 ko kya hua tha jis se Pehli Jang-e-Azeem shuru hui?",
     "Sarajevo"),
    ("Dr Abdus Salam kaun the?", "Abdus Salam"),
    ("Ghazal ka har sher alag mazmoon par kyun ho sakta hai jabke nazm mein nahi?",
     "ghazal"),
    ("Pakistan ki sab se ahem fasal kaun si hai aur ye kis mausam mein boi jati hai?",
     "Gandum"),
])
def test_http_class_questions_reach_kb(msg, needle):
    tok = _tok()
    r = CLIENT.post("/v1/answer",
                    json={"message": msg, "install_id": tok,
                          "language": "ur-Latn", "history": []},
                    headers={"Authorization": "Bearer " + tok})
    assert r.status_code == 200, r.text
    body = r.json()
    # The point is the question REACHES the KB answer (verified or
    # partial — the Ghazal question's long overlap scores "partial"
    # while returning the exact staging answer).
    assert body.get("confidence") in ("verified", "partial"), body
    assert body.get("fallback") is False, body
    assert needle.lower() in body.get("answer", "").lower(), body
