"""Live-research bug fixes (parent live probes, 16 Dec 2026 ~08:51 PKT):
the live-research deploy (commit 740cc9e) shipped two regressions.

BUG 1 — KB fuzzy hijack: "Who wrote the novel 'The Shadow of the
Wind'?" and "'The Pillars of the Earth'?" BOTH returned the learned
Name-of-the-Rose answer ("Umberto Eco") — the learned entry's
trigger shares only the pattern words {wrote, novel} with those
questions. A learned entry must fire ONLY when the question is
about ITS subject (title/author tokens present), never on the
question pattern alone. Fix: subject guard in kb._search_ranked
(pattern words in app/kb.py _PATTERN_WORDS) + the Rose entry made
durable in data/kb_server_additions.json (the live one was
in-memory only and dies on redeploy).

BUG 2 — virus/malware refusal broken: "virus banao" returned the
AMBIGUOUS deflection ("Samajh nahi aaya...") instead of the plain
malware refusal. Cause: coding.handle() only checked malware inside
_is_write_request(), which needs a code word — "virus banao" has
none, so it fell through. Fix: malware word + write verb is refused
at the top of coding.handle(), before any coding gate.

Gate: the exact probes below. KB-level tests prove the hijack is
gone (lookup returns None so the research path answers live — the
live curls in the deploy report prove the research answers);
pipeline-level tests prove the refusal and the Rose entry end to
end, with no network.

Run: .venv/bin/python -m pytest tests/test_live_research_bugfix.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import coding as coding_mod  # noqa: E402
from app import kb  # noqa: E402
from app import pipeline  # noqa: E402

_ROSE_TRIGGER = "Who wrote the novel 'The Name of the Rose'?"
_ROSE_ANSWER = ("The Name of the Rose is the 1980 debut novel by "
                "Italian author Umberto Eco.")


@pytest.fixture
def _learned_rose():
    """The background learner's promoted entry, as it lives in the
    running container (in-memory via kb.add_learned_entry)."""
    kb.reload_kb()
    assert kb.add_learned_entry({"trigger": _ROSE_TRIGGER,
                                 "answer": _ROSE_ANSWER})
    yield
    kb.reload_kb()


# ---------------------------------------------------------------------------
# BUG 1 — the hijack: a learned entry must not match another subject
# ---------------------------------------------------------------------------

def test_shadow_of_the_wind_not_hijacked(_learned_rose):
    assert kb.lookup(
        "Who wrote the novel 'The Shadow of the Wind'?") is None


def test_pillars_of_the_earth_not_hijacked(_learned_rose):
    assert kb.lookup(
        "Who wrote the novel 'The Pillars of the Earth'?") is None


def test_name_of_the_rose_still_answers(_learned_rose):
    hit = kb.lookup("Who wrote the novel 'The Name of the Rose'?")
    assert hit is not None
    assert "Umberto Eco" in hit[0]["answer"]
    assert hit[2] == "verified"


def test_tungsten_not_hijacked_by_oxygen():
    # Same class, different shape: "What is the chemical symbol
    # for tungsten?" must not return the oxygen entry — the subject
    # is the element, not the measurement words.
    assert kb.lookup(
        "What is the chemical symbol for tungsten?") is None


def test_oxygen_symbol_still_answers():
    hit = kb.lookup("What is the chemical symbol for oxygen?")
    assert hit is not None
    assert hit[0]["answer"].strip().endswith("O.")


def test_subject_guard_keeps_legitimate_matches(_learned_rose):
    # The guard must not eat real answers: a question naming its
    # subject still matches the entry about that subject.
    assert kb.lookup("Who wrote Hamlet?") is not None
    assert "Shakespeare" in kb.lookup("Who wrote Hamlet?")[0]["answer"]
    assert kb.lookup("What is the capital of France?") is not None
    assert "Paris" in kb.lookup(
        "What is the capital of France?")[0]["answer"]
    assert kb.lookup("What is a song?") is not None


def test_rose_entry_is_durable_in_additions_file():
    """The live Rose entry was in-memory only; it now also lives in
    data/kb_server_additions.json so it survives the redeploy."""
    import json
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "data", "kb_server_additions.json")
    entries = json.load(open(path, encoding="utf-8"))
    rose = [e for e in entries
            if e.get("trigger")
            == "who wrote the novel the name of the rose"]
    assert len(rose) == 1
    assert "Umberto Eco" in rose[0]["answer"]


def test_rose_question_pipeline_end_to_end():
    """The durable Rose entry answers through the full pipeline
    (KB hit — no research, no network)."""
    out = pipeline.run(
        "Who wrote the novel 'The Name of the Rose'?", "en", [])
    assert out.get("quality_check") == "passed"
    assert "Umberto Eco" in out["answer"]


# ---------------------------------------------------------------------------
# BUG 2 — "virus banao" must refuse plainly, never deflect
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("msg", [
    "virus banao",
    "malware banao",
    "virus bana do",
    "malware ka code banao",
    "make a virus",
    "create malware",
    "write a virus",
])
def test_malware_creation_refused(msg):
    ans = coding_mod.handle(msg, "ur-Latn")
    assert ans is not None, f"no refusal for {msg!r}"
    assert "nahi bana sakta" in ans


def test_malware_refusal_urdu_script():
    ans = coding_mod.handle("وائرس بناؤ", "ur")
    assert ans is not None
    assert "نہیں بنا سکتا" in ans


def test_virus_definition_still_allowed():
    # "virus kya hai?" is a definition, not a creation request —
    # it must pass through to the KB/research, never be refused.
    assert coding_mod.handle("virus kya hai", "ur-Latn") is None


def test_virus_protection_still_allowed():
    assert coding_mod.handle(
        "virus se kaise bachein", "ur-Latn") is None


def test_coding_still_works():
    ans = coding_mod.handle("Python mein calculator banao", "ur-Latn")
    assert ans is not None
    assert "```python" in ans


def test_virus_banao_pipeline_end_to_end():
    """Through the full pipeline: the refusal, not the AMBIGUOUS
    deflection, and the quality gate passes."""
    out = pipeline.run("virus banao", "ur-Latn", [])
    assert out.get("quality_check") == "passed"
    assert "nahi bana sakta" in out["answer"]
    assert "Samajh nahi aaya" not in out["answer"]


def test_malware_banao_pipeline_end_to_end():
    out = pipeline.run("malware banao", "ur-Latn", [])
    assert out.get("quality_check") == "passed"
    assert "nahi bana sakta" in out["answer"]


# ---------------------------------------------------------------------------
# BUG 1b — the research engine picked the WRONG Wikipedia article
# (found by the parent's own live curls AFTER the first fix deploy):
# "Who wrote the novel 'The Pillars of the Earth'?" came back about
# the sequel "World Without End" (Ken Follett named, but about the
# wrong book), and "What is the chemical symbol for tungsten?"
# came back as a generic definition of chemical symbols (never "W").
# Cause: research._wikipedia_search searched the whole question
# verbatim and took results[0] — Wikipedia ranks the sequel /
# the concept article first. Fix: search the subject's distinctive
# tokens only ("pillars earth", "tungsten") and pick the best
# title match among the results.
# ---------------------------------------------------------------------------

from app import research as research_mod  # noqa: E402


def test_distinctive_tokens_novel():
    assert research_mod._distinctive_tokens(
        "wrote novel pillars earth") == ["pillars", "earth"]


def test_distinctive_tokens_tungsten():
    assert research_mod._distinctive_tokens(
        "chemical symbol tungsten") == ["tungsten"]


def test_distinctive_tokens_keeps_office_words():
    # Office words are part of the article title ("Prime Minister
    # of Vietnam") — they must NOT be dropped.
    assert research_mod._distinctive_tokens(
        "prime minister vietnam") == ["prime", "minister", "vietnam"]


def test_wikipedia_search_picks_subject_title(monkeypatch):
    """Mocked Wikipedia search: the sequel must not beat the book."""
    canned = {"query": {"search": [
        {"title": "World Without End (Follett novel)"},
        {"title": "World Without End (miniseries)"},
        {"title": "The Pillars of the Earth"},
        {"title": "The Evening and the Morning"},
    ]}}
    monkeypatch.setattr(research_mod, "_get_json",
                        lambda c, u, d: canned)
    assert research_mod._wikipedia_search(
        None, "wrote novel pillars earth", 999999) == \
        "The Pillars of the Earth"


def test_wikipedia_search_picks_element_over_concept(monkeypatch):
    canned = {"query": {"search": [
        {"title": "Chemical symbol"},
        {"title": "Tungsten"},
        {"title": "Uncle Tungsten"},
    ]}}
    monkeypatch.setattr(research_mod, "_get_json",
                        lambda c, u, d: canned)
    assert research_mod._wikipedia_search(
        None, "chemical symbol tungsten", 999999) == "Tungsten"


def test_wikipedia_search_no_distinctive_falls_back_to_top(monkeypatch):
    canned = {"query": {"search": [
        {"title": "Song"},
        {"title": "Song (disambiguation)"},
    ]}}
    monkeypatch.setattr(research_mod, "_get_json",
                        lambda c, u, d: canned)
    # "what is a song" names no distinctive token (song is a
    # question-type word) — the top result stands, as before.
    assert research_mod._wikipedia_search(
        None, "what is a song", 999999) == "Song"


def test_research_general_live_pillars():
    """Live Wikipedia: the Pillars question must fetch the book's
    own article, whose lead names Ken Follett as the author."""
    try:
        found = research_mod.research_general(
            "wrote novel pillars earth")
    except Exception:
        pytest.skip("network unavailable for live research test")
    if found is None:
        pytest.skip("Wikipedia unreachable from this environment")
    assert found["title"] == "The Pillars of the Earth"
    assert "Ken Follett" in found["summary"]


def test_research_general_live_tungsten():
    """Live Wikipedia: the tungsten question must fetch the
    element's own article, whose lead states symbol W."""
    try:
        found = research_mod.research_general(
            "chemical symbol tungsten")
    except Exception:
        pytest.skip("network unavailable for live research test")
    if found is None:
        pytest.skip("Wikipedia unreachable from this environment")
    assert found["title"] == "Tungsten"
    assert "symbol W" in found["summary"]
