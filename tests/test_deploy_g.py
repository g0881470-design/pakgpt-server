"""Deploy G — first complete Muse-like engine (owner order 2026-12-16
~09:04 PKT). G1: unified full-answer composer (answer_gen step 2) —
`answer` shape (fact + one question back) + `guide` shape (honest
limitation -> guided reply, never a dead end). G2: proper-noun
preservation in en2ur (no-mangle).

Gates (docs/DEPLOY-G-PLAN.md):
- G1 ask-back on KB/research answers in en/ur-Latn/ur; NEVER on
  prices, medicines, doctor, identity, maths, code, or an answer
  that already ends in a question.
- G1 guide: an unverifiable question gets the guided reply (honest
  + a question back, never a word about HOW the engine learns —
  owner order 2026-12-16 ~09:27), never the bare limitation, never
  "ask again" / "dobara poochho". Second consecutive unknown gets
  the "again" variant.
- G2: "The Shadow of the Wind", "The Name of the Rose",
  "The Pillars of the Earth" survive translation verbatim; "In
  Lahore" still translates its preposition (no regression).

Run: .venv/bin/python -m pytest tests/test_deploy_g.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import answer_gen, en2ur, phrases, pipeline  # noqa: E402
from app import research_engine  # noqa: E402


def _run(msg, lang="en", history=None):
    out = pipeline.run(msg, lang, history or [])
    assert out.get("quality_check") == "passed", \
        f"quality gate failed for {msg!r}: {out}"
    return out["answer"]


def _engine_unverifiable():
    return {"status": "unverifiable", "reason": "no_sources",
            "hit": None, "sources": [], "evidence": "", "claim": None,
            "agreement": "single", "conflict": None,
            "freshness": {"newest": None, "stale": False}}


# ---------------------------------------------------------------------------
# G1 — `answer` shape: one question back on factual answers
# ---------------------------------------------------------------------------

def test_g1_kb_answer_asks_back_english():
    ans = _run("Who is ninja?", "en")
    assert "ninja" in ans.lower()
    assert ans.rstrip().endswith("Want to know more about it?")


def test_g1_kb_answer_asks_back_roman_urdu():
    ans = _run("Ninja kya hota hai?", "ur-Latn")
    assert "ninja" in ans.lower() or "Ninja" in ans
    # Deploy G: the Roman Urdu ask-back is the short pure form
    # ("Aur kuch poochna hai?") — the long "Is ke baare mein..."
    # fails the language-purity bar (answer_gen._ASK_BACK).
    assert ans.rstrip().endswith("Aur kuch poochna hai?")


def test_g1_kb_answer_asks_back_urdu_script():
    ans = _run("ننجا کیا ہوتا ہے؟", "ur")
    assert "ننجا" in ans
    assert ans.rstrip().endswith("اس کے بارے میں اور کچھ پوچھنا ہے؟")


def test_g1_price_answer_never_asks_back():
    ans = _run("Petrol ki qeemat kya hai?", "ur-Latn")
    assert "311" in ans
    assert "Is ke baare mein aur kuch poochna hai?" not in ans
    ans = _run("What is the price of diesel?", "en")
    assert "319" in ans
    assert "Want to know more about it?" not in ans


def test_g1_math_answer_never_asks_back():
    ans = _run("200 ka 25% kitna hai?", "ur-Latn")
    assert "50" in ans
    assert "Is ke baare mein aur kuch poochna hai?" not in ans


def test_g1_research_answer_asks_back():
    # Offline: a fabricated research Material through compose().
    hit = {"answer": "The Shadow of the Wind was written by Carlos "
                     "Ruiz Zafón.",
           "origin": "wikipedia", "title": "The Shadow of the Wind",
           "evidence": "The Shadow of the Wind is a 2001 novel by "
                       "Spanish author Carlos Ruiz Zafón.",
           "sources": [{"url": "https://en.wikipedia.org/wiki/The_Shadow_of_the_Wind",
                        "published": "10 Dec 2026"}]}
    mat = answer_gen.Material(
        kind="research", text="", claim="The Shadow of the Wind",
        evidence=hit["evidence"], sources=hit["sources"],
        confidence="partial", provenance="research:wikipedia",
        render="research",
        render_data={"hit": hit, "subject": "shadow of the wind"})
    text, gap, _ = answer_gen.compose(mat, "en")
    assert "Carlos Ruiz Zafón" in text
    assert text.rstrip().endswith("Want to know more about it?")


# ---------------------------------------------------------------------------
# G1 — `guide` shape: never a dead end
# ---------------------------------------------------------------------------

def test_g1_unverifiable_gets_guided_reply(monkeypatch):
    monkeypatch.setattr(research_engine, "research_question",
                        lambda *a, **k: _engine_unverifiable())
    ans = _run("What is the capital of Blorptonia?", "en")
    bare = phrases.dont_know("en")
    assert ans != bare
    # Owner order 2026-12-16 ~09:27: the guide is INVISIBLE — it
    # never names the mechanism (no "researching", no "learning").
    assert "I don't have a verified answer for that yet" in ans
    assert "research" not in ans.lower()
    assert "learn" not in ans.lower()
    assert ans.rstrip().endswith("?")
    assert "ask again" not in ans.lower()
    assert "dobara" not in ans.lower()


def test_g1_unverifiable_guided_reply_roman_urdu(monkeypatch):
    monkeypatch.setattr(research_engine, "research_question",
                        lambda *a, **k: _engine_unverifiable())
    ans = _run("Blorptonia ka dar-ul-hakumat kya hai?", "ur-Latn")
    bare = phrases.dont_know("ur-Latn")
    assert ans != bare
    # Invisible guide: no "research", no "seekh raha".
    assert "Is ka jawab mere paas abhi nahi hai" in ans
    assert "research" not in ans.lower()
    assert "seekh" not in ans
    assert ans.rstrip().endswith("?")
    assert "dobara poochho" not in ans.lower()
    assert "dobara pooch" not in ans.lower()


def test_g1_two_unknowns_get_different_guides(monkeypatch):
    monkeypatch.setattr(research_engine, "research_question",
                        lambda *a, **k: _engine_unverifiable())
    history = []
    out1 = _run("blorptron zanzibar kis group ki hai?", "ur-Latn",
                history)
    history.append({"role": "user",
                    "text": "blorptron zanzibar kis group ki hai?"})
    history.append({"role": "assistant", "text": out1})
    out2 = _run("flibberty gibbet ka matlab kya hai?", "ur-Latn",
                history)
    assert out1 != out2
    assert "Samajh nahi aaya" not in out2


def test_g1_guide_shape_unit():
    en_first = answer_gen.guide_shape(phrases.dont_know("en"), "en")
    assert en_first != phrases.dont_know("en")
    # Invisible: the guided reply never mentions research/learning.
    assert "research" not in en_first.lower()
    assert "learn" not in en_first.lower()
    assert en_first.rstrip().endswith("?")
    en_again = answer_gen.guide_shape(
        phrases.dont_know_again("en"), "en")
    assert en_again != en_first
    assert "research" not in en_again.lower()
    assert "learn" not in en_again.lower()
    assert en_again.rstrip().endswith("?")
    # Other languages keep the bare limitation for now (G3).
    assert answer_gen.guide_shape(
        phrases.dont_know("pa"), "pa") == phrases.dont_know("pa")
    # Non-limitation text passes through unchanged.
    assert answer_gen.guide_shape("Kuala Lumpur hai.", "en") == \
        "Kuala Lumpur hai."


def test_g1_ask_back_unit():
    assert answer_gen.with_ask_back(
        "Kuala Lumpur hai.", "ur-Latn", False).endswith(
        "Aur kuch poochna hai?")
    # Already a question: no second question.
    assert answer_gen.with_ask_back(
        "Kya aap theek hain?", "ur-Latn", False) == \
        "Kya aap theek hain?"
    # Price answer: never.
    assert answer_gen.with_ask_back(
        "Petrol Rs 311 hai (15 Dec 2026, OGRA).", "ur-Latn",
        False) == "Petrol Rs 311 hai (15 Dec 2026, OGRA)."
    # English-gap answer (stayed English for a non-English request):
    # no mixed-language question appended.
    assert answer_gen.with_ask_back(
        "Kuala Lumpur is the capital.", "ur-Latn",
        True) == "Kuala Lumpur is the capital."


# ---------------------------------------------------------------------------
# G2 — proper nouns survive translation (no-mangle)
# ---------------------------------------------------------------------------

def test_g2_book_titles_survive_translation():
    out, _ = en2ur.translate(
        "The Shadow of the Wind was written by Carlos Ruiz Zafón.",
        "ur-Latn")
    assert "The Shadow of the Wind" in out
    assert "Carlos Ruiz Zafón" in out
    assert "Wind ki Shadow" not in out
    out, _ = en2ur.translate(
        "The Name of the Rose is a novel by Umberto Eco.", "ur-Latn")
    assert "The Name of the Rose" in out
    assert "Umberto Eco" in out
    out, _ = en2ur.translate(
        "The Pillars of the Earth was written by Ken Follett.",
        "ur-Latn")
    assert "The Pillars of the Earth" in out
    assert "Ken Follett" in out


def test_g2_quoted_title_survives():
    out, _ = en2ur.translate(
        "He wrote 'The Shadow of the Wind' in 2001.", "ur-Latn")
    assert "The Shadow of the Wind" in out


def test_g2_preposition_still_translates():
    # No regression: "In Lahore" is NOT frozen — the preposition
    # must still become "mein", and the city name stays.
    out, _ = en2ur.translate("The weather in Lahore is hot.",
                             "ur-Latn")
    assert "In Lahore" not in out
    assert "Lahore" in out
    assert "mein" in out
