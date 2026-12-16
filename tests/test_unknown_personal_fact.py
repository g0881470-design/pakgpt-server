"""Unknown personal fact (Deploy G, 2026-12-16): a recall question
about something the user never told us must get the honest "I don't
know yet" reply — NEVER a research dump.

Live failure, 2026-12-16 ~22:05 PKT: a fresh install asking "mera
favourite khana kya hai?" got a YouTube/Pinterest dump ("Travelling
Paaji...") because every recall branch in answer_from_facts returned
None when the fact was unknown and the question fell through to
research. The learned-poison denylist (app/kb.py) only stops the
LEARNED dump; this guard stops the LIVE research dump at the source.
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/apk-build/pakgpt-server")

from app import pipeline  # noqa: E402
from app import session_facts as sf  # noqa: E402


def _run(msg, hist=None, lang="ur-Latn"):
    return pipeline.run(msg, lang, hist or [])


# --- answer_from_facts, empty facts --------------------------------------
def test_unknown_fav_food_honest():
    ans = sf.answer_from_facts("Mera favourite khana kya hai?", {},
                               "ur-Latn")
    assert ans is not None, "empty facts must still answer honestly"
    assert "nahi pata" in ans.lower(), ans
    assert "favourite khana" in ans.lower(), ans
    for bad in ("Travelling", "Pinterest", "YouTube", "nibandh"):
        assert bad.lower() not in ans.lower(), ans


def test_unknown_name_honest():
    ans = sf.answer_from_facts("mera naam kya hai?", {}, "ur-Latn")
    assert ans is not None
    assert "nahi" in ans.lower(), ans
    assert "etymology" not in ans.lower(), ans


def test_unknown_fav_food_english():
    ans = sf.answer_from_facts("What is my favourite food?", {}, "en")
    assert ans is not None
    assert "don't know" in ans.lower(), ans
    assert "favourite food" in ans.lower(), ans


def test_unknown_person_name_honest():
    ans = sf.answer_from_facts("Meri ami ka naam kya hai?", {},
                               "ur-Latn")
    assert ans is not None
    assert "nahi pata" in ans.lower(), ans
    assert "ami" in ans.lower(), ans


def test_unknown_sleep_honest():
    ans = sf.answer_from_facts("Main kab sota hoon?", {}, "ur-Latn")
    assert ans is not None
    assert "nahi pata" in ans.lower(), ans


def test_unknown_fav_food_urdu_script():
    ans = sf.answer_from_facts("میرا پسندیدہ کھانا کیا ہے", {}, "ur")
    assert ans is not None
    assert "نہیں پتا" in ans, ans


# --- Known facts still answer from the fact ------------------------------
def test_known_fav_food_still_answers():
    ans = sf.answer_from_facts("Mera favourite khana kya hai?",
                               {"fav_food": "biryani"}, "ur-Latn")
    assert ans == "Aap ka favourite khana biryani hai.", ans


def test_known_name_still_answers():
    ans = sf.answer_from_facts("mera naam kya hai?", {"name": "Ali"},
                               "ur-Latn")
    assert ans == "Aap ka naam Ali hai.", ans


def test_known_one_favourite_likes_answered():
    # "mujhe kya pasand hai" with one known favourite still answers
    # from the facts, never the honest "don't know".
    ans = sf.answer_from_facts("mujhe kya pasand hai",
                               {"fav_music": "qawwali"}, "ur-Latn")
    assert ans is not None and "qawwali" in ans, ans


# --- Pipeline end to end (fresh install, no facts) ------------------------
def test_pipeline_unknown_fav_food_honest_not_dump():
    out = _run("Mera favourite khana kya hai?", [])
    ans = out["answer"]
    assert "nahi pata" in ans.lower(), ans
    assert "favourite khana" in ans.lower(), ans
    for bad in ("Travelling", "Pinterest", "YouTube", "views",
                "nibandh"):
        assert bad.lower() not in ans.lower(), ans


def test_pipeline_unknown_name_honest():
    out = _run("mera naam kya hai?", [])
    assert "nahi" in out["answer"].lower(), out["answer"]


def test_pipeline_unknown_fav_food_english():
    out = _run("What is my favourite food?", [], lang="en")
    ans = out["answer"]
    assert "don't know" in ans.lower(), ans
