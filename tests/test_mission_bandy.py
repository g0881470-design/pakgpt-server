"""The "ess bandy" mission case (owner phone test 2026-12-14 ~17:40 PKT).

The user asked: "Aur q bnaya hy aapko ess bandy ny koi khaas
wajah" (why did THIS PERSON make you, any special reason?).
The live server parsed Roman Urdu "ess bandy" (this person) as
the proper noun "Bandy" and dumped web research about "Bandy
Incorporated, Garland, Texas, stainless steel furniture".

Correct behaviour (owner order): "why was I made" answers ONLY
with the MISSION — The Unknown Interactive, CEO Muzamil Hussain
Gupchani, FREE for people fed up with ChatGPT's paid
subscription. A Roman Urdu common word must NEVER be parsed as a
proper noun or trigger a web search. STANDING RULE (owner
2026-12-14 ~17:41 PKT): "LEARN, DON'T DUMP" — research is for
learning only, never raw to the user.
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/apk-build/pakgpt-server")

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
TOKEN = "11111111-2222-3333-4444-555555555555"


def _ask(message, lang="ur-Latn"):
    r = client.post(
        "/v1/answer",
        json={"install_id": TOKEN, "message": message, "history": [],
              "language": lang},
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    assert r.status_code == 200, r.text
    return r.json().get("answer") or ""


def test_owner_question_answers_mission():
    ans = _ask("Aur q bnaya hy aapko ess bandy ny koi khaas wajah")
    assert "Unknown Interactive" in ans
    assert "Muzamil Hussain Gupchani" in ans
    assert "FREE" in ans or "free" in ans.lower()
    # REWORDED mission (owner 2026-12-16 ~09:16 PKT): made for
    # people FED UP with ChatGPT's paid subscription — "gareeb" /
    # "poor" is OUT of the mission, it sounds like charity.
    assert "bezaar" in ans
    assert "ghareeb" not in ans
    assert "poor" not in ans.lower()
    # CORRECTED mission (owner 2026-12-14 ~17:43 PKT): ONLY two
    # reasons — people fed up with paid subscriptions (free for
    # everyone), and representing Pakistan to the world. "yaad
    # rakhenge" is WRONG and must never appear in any answer.
    assert "yaad rakhenge" not in ans
    assert "yaad rakhange" not in ans
    assert "Pakistan" in ans
    assert "Bandy" not in ans
    assert "Texas" not in ans
    assert "Incorporated" not in ans


def test_pakgpt_why_made_never_researched():
    # Parent probe 2026-12-14 ~17:46 PKT: "PakGPT ko kyun banaya
    # gaya hai? Koi khaas wajah?" got a Tavily dump about an
    # unrelated same-named "PakGPT" platform. The mission answer
    # is a KB/identity answer that NEVER goes to web research.
    ans = _ask("PakGPT ko kyun banaya gaya hai? Koi khaas wajah?")
    assert "Unknown Interactive" in ans
    assert "Muzamil Hussain Gupchani" in ans
    assert "yaad rakhenge" not in ans
    assert "Tavily" not in ans
    assert "2023" not in ans
    assert "Zariya" not in ans


def test_bandy_variants_route_identity():
    for m in ["ess bandy ne q bnaya", "is banday ne kyun banaya",
              "tumhe kis ne banaya aur kyun"]:
        ans = _ask(m)
        assert "Unknown Interactive" in ans, m
        assert "Bandy" not in ans, m
        assert "Texas" not in ans, m


def test_english_why_made():
    ans = _ask("why did he make you", lang="en")
    assert "Unknown Interactive" in ans
    assert "FREE" in ans
    assert "Muzamil Hussain Gupchani" in ans


def test_maker_still_works():
    ans = _ask("Tumhe kis ne banaya hai?")
    assert "Unknown Interactive" in ans
    assert "Muzamil Hussain Gupchani" in ans


def test_bandy_statement_not_identity():
    # "is banday ne ghar banaya" is a statement (no question
    # word) — it must NOT route to identity.
    ans = _ask("is banday ne ghar banaya")
    assert "Unknown Interactive" not in ans


def test_bandy_never_researched():
    # Even if the identity route were bypassed, the research
    # subject must never contain "bandy" as a pseudo-proper-noun.
    from app import research
    assert "bandy" in research._DROP_WORDS
    assert "banday" in research._DROP_WORDS
    assert "banda" in research._DROP_WORDS


def test_maker_questions_go_to_mission():
    # FC-059 (2026-12-14): the fix case expects the MISSION answer
    # for every "who/why made you" question — the mission answer
    # contains the maker PLUS the two reasons, so it subsumes the
    # short maker answer.
    for m in ["aapko kis ne banaya", "aapko banane wala kaun hai",
              "tumhe kis bandy ne banaya"]:
        ans = _ask(m)
        assert "Unknown Interactive" in ans, m
        assert "Pakistan" in ans, m
        # New mission framing (2026-12-16): "bezaar" / "fed up",
        # never "gareeb" / "poor".
        assert "bezaar" in ans or "fed up" in ans.lower(), m
        assert "ghareeb" not in ans, m
        assert "poor" not in ans.lower(), m
        assert "yaad rakhenge" not in ans, m


def test_bandy_name_question_gives_maker_name():
    # FC-059 P12: "is banday ka naam kya hai" — what is this
    # person's name? Answer with the maker's name (CEO), never a
    # web search, never "Bandy Incorporated".
    ans = _ask("is banday ka naam kya hai")
    assert "Muzamil Hussain Gupchani" in ans
    assert "Unknown Interactive" in ans
    assert "Bandy" not in ans
    assert "Texas" not in ans


def test_bandy_proper_noun_kept_in_research_subject():
    # FC-059 negatives (2026-12-14): the blanket bandy strip broke
    # every legitimate Bandy question — "Bandy Incorporated" lost
    # its subject ("incorporated" alone finds nothing). With a
    # proper-noun marker present, "bandy" must stay in the subject
    # AND in the translated topic.
    from app import research
    from app import pipeline
    assert "bandy" in research.extract_subject(
        "Bandy Incorporated kya hai")
    assert "bandy" in research.extract_subject(
        "bandy sport kaise khela jata hai")
    assert "bandy" in pipeline._to_english_topic(
        "Bandy Incorporated kya hai")
    assert "bandy" in pipeline._to_english_topic(
        "hockey mein bandy kya hota hai")
    # Plain Roman Urdu common noun still drops it.
    assert "bandy" not in (
        research.extract_subject("ess bandy ne ghar banaya") or "")
    assert "person" in pipeline._to_english_topic(
        "ess bandy ne ghar banaya")


def test_mission_never_says_poor_new_framing_all_languages():
    # Owner order 2026-12-16 ~09:16 PKT: the mission's Reason 1
    # is "people fed up with ChatGPT's paid subscription — free
    # for everyone". The word "gareeb" / "poor people" must NEVER
    # appear in the mission answer in ANY language — it sounds
    # like charity ("bheek"). Reason 2 (represent Pakistan) is
    # unchanged.
    cases = [
        ("PakGPT kis liye banaya gaya?", "ur-Latn", "bezaar"),
        ("What is the mission of PakGPT?", "en", "fed up"),
        ("پاک جی پی ٹی کیوں بنایا گیا؟", "ur", "بیزار"),
    ]
    for q, lang, marker in cases:
        ans = _ask(q, lang=lang)
        assert marker in ans, (q, ans)
        assert "ghareeb" not in ans, (q, ans)
        assert "gareeb" not in ans, (q, ans)
        assert "poor" not in ans.lower(), (q, ans)
        assert "غریب" not in ans, (q, ans)
        assert "Pakistan" in ans or "پاکستان" in ans, (q, ans)
        assert "Unknown Interactive" in ans, (q, ans)
