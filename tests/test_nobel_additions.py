"""Nobel harvest (Deploy G, 2026-12-16): the two verified 2026 Nobel
learns (Literature: Anne Carson, Peace: Navi Pillay) were wiped by
a redeploy because the learn store is disk-only. They now live in
data/kb_server_additions.json so no redeploy can wipe them again,
plus the 2025 Literature winner (Krasznahorkai) so a year question
can never again be answered with another year's laureate. The
poisoned recall-question learn ("mera favourite khana kya hai?",
verbatim YouTube dump, verified:true) is denylisted so it can
never be learned or served again.

Run: .venv/bin/python -m pytest tests/test_nobel_additions.py -q
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import kb  # noqa: E402
from app import pipeline  # noqa: E402


def _install():
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# KB lookup: year + subject distinct, no stale year
# ---------------------------------------------------------------------------

def test_nobel_literature_2026_is_carson():
    hit = kb.lookup("Who won the Nobel Prize in Literature in 2026?")
    assert hit is not None
    assert "Anne Carson" in hit[0]["answer"]
    assert "2026" in hit[0]["answer"]


def test_nobel_peace_2026_is_pillay():
    hit = kb.lookup("Who won the 2026 Nobel Peace Prize?")
    assert hit is not None
    assert "Pillay" in hit[0]["answer"]
    assert "2026" in hit[0]["answer"]


def test_nobel_literature_2025_is_krasznahorkai():
    hit = kb.lookup("Who won the Nobel Prize in Literature in 2025?")
    assert hit is not None
    assert "Krasznahorkai" in hit[0]["answer"]
    assert "2025" in hit[0]["answer"]


def test_nobel_unknown_year_has_no_stale_hit():
    assert kb.lookup(
        "Who won the Nobel Prize in Literature in 2024?") is None


def test_nobel_subjects_never_swap():
    lit = kb.lookup("Who won the Nobel Prize in Literature in 2026?")
    peace = kb.lookup("Who won the 2026 Nobel Peace Prize?")
    assert "Pillay" not in lit[0]["answer"]
    assert "Carson" not in peace[0]["answer"]


# ---------------------------------------------------------------------------
# Poison denylist: the recall-question dump can never be learned
# ---------------------------------------------------------------------------

def test_poison_question_is_denylisted():
    assert "mera favourite khana kya hai?" in kb.POISON_DENYLIST


def test_poison_learn_refused_at_store():
    assert kb.add_learned_entry(
        {"trigger": "Mera favourite khana kya hai?",
         "answer": "mera priya bhojan nibandh"}) is False


# ---------------------------------------------------------------------------
# Full pipeline: English + Roman Urdu both answer from the KB
# ---------------------------------------------------------------------------

def test_pipeline_answers_nobel_literature_english():
    out = pipeline.run("Who won the Nobel Prize in Literature in 2026?",
                       "en", [], install_id=_install())
    assert "Anne Carson" in out["answer"]
    assert out["quality_check"] == "passed"


def test_pipeline_answers_nobel_peace_roman_urdu():
    out = pipeline.run("2026 ka Nobel Peace Prize kis ne jeeta?",
                       "ur-Latn", [], install_id=_install())
    assert "Pillay" in out["answer"]
    assert out["quality_check"] == "passed"


def test_pipeline_answers_nobel_literature_roman_urdu():
    out = pipeline.run("2026 ka Nobel Prize Literature kis ne jeeta?",
                       "ur-Latn", [], install_id=_install())
    assert "Anne Carson" in out["answer"]
    assert out["quality_check"] == "passed"
