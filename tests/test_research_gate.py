"""Research gate (FC-118 systemic fix, 2026-12-15) — staging doc
staging/brain-training/RESEARCH-GATE-RULES-2026-12-15.md, 12 rules.

Owner directive 15 Dec ~13:32 PKT: "Capital wala to fix ho gaya hai
Bhai Jan, but jo masla hai na, woh research wala hai — woh nahi fix
ho raha." Every fix so far patched ONE trigger (capital guard FC-112,
identity guard FC-118) while the research-dump disease kept
reappearing in new question types. This file tests the SYSTEMIC gate:

  Rule 8 — classify before researching: CASUAL / GREETING / IDENTITY /
    MISSION / SIMPLE_FACT never touch research (the deny-classes in
    research_guard.decide_research: ack-only FC-105, capitals FC-112,
    identity FC-118, self-features FC-106, personal-advice FC-108,
    capability/creative/casual intents).
  Rule 3/4/5 — a researched answer is the verified fact stated
    directly in the model's own voice: no "{subject} ke baare mein:
    <web text>" dump framing, no "(Source: ...)" / "(Zariya: ...)"
    line, no search-provider name anywhere in chat.
  Rule 9 — research that returns nothing useful falls through to the
    honest limitation, never a paste (the engine's status=="ok"
    requirement in pipeline step 11b).
  Rule 12 — the gate decision is logged (trace research_decision);
    the final scrub in pipeline.run() guarantees no source line
    leaves the server whatever path produced it.

The old behaviour this replaces (answer_gen.compose research branch):
  "{subject} ke baare mein: {translated web summary up to 600 chars}
   (Zariya: Serper — 15 Dec 2026)" — the exact format the owner
reported for FC-112 ("What is the capital of Malaysia") and FC-118
("Kon ho aap" -> SoundCloud artist "Kon Ho").
"""
import pytest

from app import answer_gen as answer_gen_mod
from app import pipeline as pipeline_mod
from app import prices as prices_mod
from app import quality as quality_mod
from app import research_engine as research_engine_mod


def _fake_hit():
    return {
        "origin": "serper",
        "answer": ("William Shakespeare wrote the play Hamlet in the "
                   "early 1600s."),
        "results": [],
        "sources": [{"title": "Hamlet",
                     "url": "https://en.wikipedia.org/wiki/Hamlet",
                     "published": "2026-12-10",
                     "publisher": "Serper"}],
        "evidence": "William Shakespeare wrote the play Hamlet.",
        "title": "Hamlet",
    }


def _research_material(lang="ur-Latn"):
    hit = _fake_hit()
    return answer_gen_mod.Material(
        kind="research", text="", claim="William Shakespeare",
        evidence=hit["evidence"], sources=hit["sources"],
        confidence="partial", provenance="research:serper",
        render="research",
        render_data={"hit": hit, "subject": "hamlet",
                     "is_medicine": False},
        origin="research_serper")


# --- Rule 4: the composed research answer has no source line. ---

@pytest.mark.parametrize("lang", ["en", "ur-Latn", "ur"])
def test_research_render_has_no_source_line(lang):
    text, _gap, _rep = answer_gen_mod.compose(_research_material(), lang)
    assert "(Source:" not in text, text
    assert "(Zariya:" not in text, text
    assert "Serper" not in text, text
    assert "Tavily" not in text, text
    assert "Wikipedia" not in text, text
    assert "ke baare mein:" not in text, text
    assert "کے بارے میں:" not in text, text


def test_research_render_states_the_fact():
    text, _gap, _rep = answer_gen_mod.compose(_research_material(), "en")
    assert "Shakespeare" in text, text
    assert "Hamlet" in text, text


# --- Rule 4: the quality gate fails ANY answer with a source line. ---

@pytest.mark.parametrize("answer", [
    "Theek hai, koi baat nahi. (Source: Serper — 15 Dec 2026)",
    "Kon ho ke baare mein: Khelna Con Ho SoundCloud par. "
    "(Zariya: Serper — 15 Dec 2026)",
    "The capital is Paris. (Source: Wikipedia — 10 Dec 2026)",
    "Serper ke mutabiq, aaj ka rate Rs 311 hai.",
])
def test_quality_gate_fails_source_line_any_intent(answer):
    # The old gate only checked conversational intents — a
    # GENERAL_KNOWLEDGE research answer shipped its source line
    # live (FC-118). Now every intent fails it. (check_intent_match
    # directly: the full check() also runs relevance, which needs a
    # matching question + evidence and is not what is tested here.)
    for intent, category in (("direct_question", "GENERAL_KNOWLEDGE"),
                            ("chat", "CASUAL_CONVERSATION"),
                            ("identity_self", "IDENTITY")):
        assert quality_mod.check_intent_match(
            answer, intent, category, "ur-Latn", False, None) is False, \
            (intent, category, answer)


def test_quality_gate_passes_clean_research_answer():
    assert quality_mod.check_intent_match(
        "William Shakespeare ne Hamlet likha tha.",
        "direct_question", "GENERAL_KNOWLEDGE", "ur-Latn",
        False, None) is True


# --- Rule 4: the final scrubber strips any survivor. ---

@pytest.mark.parametrize("raw,want", [
    ("Hello. (Source: Serper — 15 Dec 2026)", "Hello."),
    ("Aaj diesel ka price Rs 323 per litre hai. (15 Dec 2026 — Serper)",
     "Aaj diesel ka price Rs 323 per litre hai. (15 Dec 2026)"),
    ("Kon ho ke baare mein: xyz (Zariya: Serper — 15 Dec 2026)",
     "Kon ho ke baare mein: xyz"),
    ("Clean reply, no source line.", "Clean reply, no source line."),
])
def test_strip_source_lines(raw, want):
    assert answer_gen_mod.strip_source_lines(raw) == want, raw


# --- Rule 4: the price suffix never names a search provider. ---

def test_price_suffix_no_provider_name():
    found = {"value": "Rs 311", "unit": "per litre",
             "date": "15 Dec 2026",
             "sources": [{"publisher": "Serper"}]}
    assert prices_mod._suffix(found) == " (15 Dec 2026)", found
    found["sources"] = [{"publisher": "OGRA"}]
    assert prices_mod._suffix(found) == " (15 Dec 2026 — OGRA)", found
    found["sources"] = [{"publisher": "Tavily News"}]
    assert prices_mod._suffix(found) == " (15 Dec 2026)", found


# --- Rule 8/9: end-to-end — a researched factual answer is composed,
# never dumped; an unverifiable one is an honest limitation. ---

def _engine_ok(hit):
    return {"status": "ok", "reason": None, "hit": hit,
            "sources": hit["sources"], "evidence": hit["evidence"],
            "claim": "William Shakespeare", "agreement": "multi",
            "conflict": None,
            "freshness": {"newest": "2026-12-10", "stale": False}}


def _engine_unverifiable():
    return {"status": "unverifiable", "reason": "no_sources",
            "hit": None, "sources": [], "evidence": "", "claim": None,
            "agreement": "single", "conflict": None,
            "freshness": {"newest": None, "stale": False}}


def test_end_to_end_research_answer_is_composed(monkeypatch):
    # Owner order 2026-12-15 ~22:14 PKT (research OFF): Hamlet's
    # author is a pinned KB fact now — the composed answer comes from
    # the KB, and the mocked research engine must not be called.
    hit = _fake_hit()
    called = []
    def _guarded(subject, **k):
        called.append(subject)
        return _engine_ok(hit)
    monkeypatch.setattr(research_engine_mod, "research_question",
                        _guarded)
    out = pipeline_mod.run(
        "Hamlet kis ne likha tha?", "ur-Latn", [])
    ans = out["answer"]
    assert called == [], "research must not run in the answer path"
    for bad in ("(Source:", "(Zariya:", "Serper", "Tavily",
                "Wikipedia", "ke baare mein:", "http"):
        assert bad not in ans, (bad, ans)
    assert "Shakespeare" in ans, ans


def test_end_to_end_unverifiable_is_limitation(monkeypatch):
    # Owner order 2026-12-15 ~22:14 PKT (research OFF): Hamlet has a
    # pinned KB entry now, so the unverifiable case uses a question
    # with NO KB entry — the mocked engine returns unverifiable and
    # the answer is the honest limitation, never a guess.
    monkeypatch.setattr(research_engine_mod, "research_question",
                        lambda *a, **k: _engine_unverifiable())
    out = pipeline_mod.run(
        "Who wrote the novel 'Zarnak the Unwritten'?", "en", [])
    assert "Shakespeare" not in out["answer"], out["answer"]
    assert out["confidence"] == "unverified", out
