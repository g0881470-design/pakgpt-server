"""Unanswered-question feedback loop + fast lane (owner order
2026-12-20 ~16:25 PKT, refined 16:26 PKT).

When the model CANNOT answer a question, that question must go to
the auto-learner AUTOMATICALLY, be researched + verified + learned,
and the answer must reach the user in ~10 seconds in the SAME turn
(the fast lane) — or, failing that, on the next ask from the KB,
instantly, FOREVER (durable in Firestore + live KB).

Gates:
- A researched answer that is not ABOUT the question is not an
  answer: step 11 demotes it to step 12 (queue + fast lane).
- The fast lane researches free-first (Wikipedia + Wikidata +
  direct fetch), verifies with the IDENTICAL gates as the
  background worker, and promotes durably. A miss leaves the
  record pending_review for the worker — attempts untouched.
- User questions jump the worker queue ahead of seed topics.
- Casual / greeting / one-word inputs are never queued or learned;
  time-sensitive and capital questions never fast-learn.

Run: .venv/bin/python -m pytest tests/test_fast_lane.py -q
"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config as config_mod  # noqa: E402
from app import kb as kb_mod  # noqa: E402
from app import learn as learn_mod  # noqa: E402
from app import pipeline  # noqa: E402
from app import research_engine as engine_mod  # noqa: E402

INSTALL = "11111111-2222-3333-4444-555555555555"
SERVER = "server"

OCTOPUS_Q = "How many hearts does an octopus have?"
OCTOPUS_EVIDENCE_GOOD = (
    "Like all cephalopods, the octopus has three hearts. "
    "An octopus is a soft-bodied, eight-limbed mollusc of the order "
    "Octopoda. The three hearts serve different roles in the octopus "
    "body, pumping blood through the gills and the rest of the body."
)
OCTOPUS_EVIDENCE_BAD = (
    "The octopus is a soft-bodied, eight-limbed mollusc of the order "
    "Octopoda. It lives in oceans around the world. Octopuses are "
    "known for their intelligence and their ability to change colour."
)
SHADOW_Q = "Who wrote the novel 'The Shadow of the Wind'?"
SHADOW_EVIDENCE = (
    "The Shadow of the Wind is a 2001 novel by the Spanish writer "
    "Carlos Ruiz Zafón. The book is set in Barcelona in the years "
    "following the Spanish Civil War. It became an international "
    "bestseller and has been translated into more than forty languages."
)

_GUIDE_EN = "I don't have a verified answer for that yet"


def _fake_result(evidence, claim,
                 domains=("en.wikipedia.org", "www.wikidata.org")):
    urls = [f"https://{d}/wiki/Topic" for d in domains]
    sources = [{"url": url, "title": "Topic",
                "published": "15 Dec 2026"} for url in urls]
    return {
        "status": "ok", "reason": None, "claim": claim,
        "agreement": "multi",
        "sources": sources,
        "evidence": evidence,
        "hit": {"title": "Topic", "evidence": evidence,
                "origin": "wikipedia", "sources": sources},
    }


class _FakeEngine:
    """research_question returning a canned result per subject."""

    def __init__(self, mapping=None):
        self.mapping = mapping or {}
        self.calls = []

    def research_question(self, subject, *args, **kwargs):
        self.calls.append(subject)
        for key, result in self.mapping.items():
            if key.lower() in str(subject).lower():
                return result
        return {"status": "unverifiable", "reason": "no_sources",
                "hit": None, "sources": [], "evidence": "",
                "claim": None, "agreement": "single",
                "conflict": None,
                "freshness": {"newest": None, "stale": False}}


@pytest.fixture(autouse=True)
def _research_on(monkeypatch):
    """The fast lane IS live research: conftest forces
    RESEARCH_ENABLED=0 for the suite, so these tests opt in
    explicitly (mocked engine, no network)."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)


@pytest.fixture
def tmp_queue(monkeypatch, tmp_path):
    """Point the learn queue at an empty temp dir (disk mode)."""
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_path))
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: False)
    return tmp_path


@pytest.fixture
def clean_kb():
    """Drop in-memory learned entries after each test."""
    yield
    kb_mod.reload_kb()


@pytest.fixture
def fake_engine(monkeypatch):
    eng = _FakeEngine({
        "octopus": _fake_result(OCTOPUS_EVIDENCE_GOOD, "octopus"),
        "shadow": _fake_result(SHADOW_EVIDENCE,
                               "Carlos Ruiz Zafón"),
    })
    monkeypatch.setattr(engine_mod, "research_question",
                        eng.research_question)
    return eng


# ---------------------------------------------------------------------------
# Fast lane: learn + answer in the same turn
# ---------------------------------------------------------------------------

def test_fast_learn_learns_in_turn(tmp_queue, clean_kb, fake_engine):
    rec = learn_mod.queue_question(INSTALL, OCTOPUS_Q, "en")
    assert rec["status"] == "pending_review"
    out = learn_mod.fast_learn(rec, budget_s=8.0)
    assert out is not None
    assert "three hearts" in out["answer"]["answer"].lower()
    assert rec["status"] == "learned"
    assert rec.get("learned_at")
    # Live in the KB at once: the re-ask answers instantly.
    hit = kb_mod.lookup(OCTOPUS_Q)
    assert hit is not None
    assert "three hearts" in hit[0]["answer"].lower()
    # One durable record, status learned.
    assert learn_mod.learned_count() == 1
    assert learn_mod.queue_count() == 1


def test_fast_learn_stats_recorded(tmp_queue, clean_kb, fake_engine):
    before = learn_mod.fast_lane_stats()
    rec = learn_mod.queue_question(INSTALL, OCTOPUS_Q, "en")
    learn_mod.fast_learn(rec, budget_s=8.0)
    after = learn_mod.fast_lane_stats()
    assert after["attempts"] == before["attempts"] + 1
    assert after["learned"] == before["learned"] + 1
    assert after["last_ms"] is not None
    assert after["last_ms"] < 8000


def test_fast_learn_respects_budget(tmp_queue, clean_kb, monkeypatch):
    class _SlowEngine:
        def research_question(self, subject, *args, **kwargs):
            time.sleep(1.5)
            return {"status": "unverifiable", "reason": "no_sources",
                    "hit": None, "sources": [], "evidence": "",
                    "claim": None, "agreement": "single",
                    "conflict": None,
                    "freshness": {"newest": None, "stale": False}}

    monkeypatch.setattr(engine_mod, "research_question",
                        _SlowEngine().research_question)
    rec = learn_mod.queue_question(INSTALL, OCTOPUS_Q, "en")
    started = time.monotonic()
    out = learn_mod.fast_learn(rec, budget_s=0.3)
    elapsed = time.monotonic() - started
    assert out is None
    assert elapsed < 1.5
    # Untouched for the background worker: still pending, no
    # attempt consumed.
    assert rec["status"] == "pending_review"
    assert int(rec.get("attempts") or 0) == 0


def test_fast_learn_respects_research_kill_switch(
        tmp_queue, clean_kb, fake_engine, monkeypatch):
    # RESEARCH_ENABLED=0 (the test-session default, and the
    # operator kill-switch): the fast lane does no live research at
    # all — the engine is never called, the record stays queued.
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", False)
    rec = learn_mod.queue_question(INSTALL, OCTOPUS_Q, "en")
    assert learn_mod.fast_learn(rec, budget_s=8.0) is None
    assert fake_engine.calls == []
    assert rec["status"] == "pending_review"


def test_fast_learn_failure_leaves_record_pending(
        tmp_queue, clean_kb, monkeypatch):
    eng = _FakeEngine({})
    monkeypatch.setattr(engine_mod, "research_question",
                        eng.research_question)
    rec = learn_mod.queue_question(INSTALL, OCTOPUS_Q, "en")
    out = learn_mod.fast_learn(rec, budget_s=8.0)
    assert out is None
    assert rec["status"] == "pending_review"
    assert int(rec.get("attempts") or 0) == 0


def test_fast_learn_skips_time_sensitive(tmp_queue, clean_kb, fake_engine):
    rec = learn_mod.queue_question(INSTALL,
                                   "What is the current price of gold?",
                                   "en")
    assert rec["status"] == "pending_review"
    assert learn_mod.fast_learn(rec, budget_s=8.0) is None
    assert rec["status"] == "pending_review"


def test_fast_learn_skips_capital(tmp_queue, clean_kb, fake_engine):
    rec = learn_mod.queue_question(INSTALL,
                                   "What is the capital of France?",
                                   "en")
    assert rec["status"] == "pending_review"
    assert learn_mod.fast_learn(rec, budget_s=8.0) is None
    assert rec["status"] == "pending_review"


def test_fast_learn_never_touches_casual(tmp_queue, clean_kb, fake_engine):
    rec = learn_mod.queue_question(INSTALL, "hi", "en")
    assert rec["status"] == "refused_casual"
    assert learn_mod.fast_learn(rec, budget_s=8.0) is None


def test_queue_refuses_capability_ask(tmp_queue, clean_kb, fake_engine):
    # "tum video edit kar sakte ho" — the chat path answers it from
    # capability knowledge; it is never queued, never researched,
    # never learned. The genuine definition still queues.
    rec = learn_mod.queue_question(INSTALL, "tum video edit kar sakte ho",
                                   "ur-Latn")
    assert rec["status"] == "refused_capability"
    assert learn_mod.queue_count() == 0
    genuine = learn_mod.queue_question(INSTALL, "video editing kya hai",
                                       "ur-Latn")
    assert genuine["status"] == "pending_review"


def test_fast_learn_refuses_capability_ask(tmp_queue, clean_kb,
                                           fake_engine):
    # A capability record queued before this deploy (or by another
    # path) must not be fast-learned either — and the engine is
    # never even called.
    rec = {"install_id": INSTALL,
           "question": "tum video edit kar sakte ho",
           "language": "ur-Latn", "status": "pending_review",
           "verified": False, "answer": None, "source": None,
           "redacted": False, "question_norm":
               "tum video edit kar sakte ho",
           "learn_error": None, "attempts": 0, "learned_at": None}
    assert learn_mod.fast_learn(rec, budget_s=8.0) is None
    assert fake_engine.calls == []


def test_fast_learn_dedupes(tmp_queue, clean_kb, fake_engine):
    rec = learn_mod.queue_question(INSTALL, OCTOPUS_Q, "en")
    again = learn_mod.queue_question(INSTALL, OCTOPUS_Q, "en")
    assert again["question_norm"] == rec["question_norm"]
    assert learn_mod.queue_count() == 1
    assert learn_mod.fast_learn(rec, budget_s=8.0) is not None
    # A second fast-lane call on the learned record is a no-op,
    # never a duplicate learn.
    assert learn_mod.fast_learn(rec, budget_s=8.0) is None
    assert learn_mod.queue_count() == 1
    assert learn_mod.learned_count() == 1


# ---------------------------------------------------------------------------
# Queue priority: user questions ahead of seed topics
# ---------------------------------------------------------------------------

def test_user_questions_jump_the_queue(tmp_queue, clean_kb, fake_engine):
    seed_rec = learn_mod.queue_question(SERVER, SHADOW_Q, "en")
    user_rec = learn_mod.queue_question(INSTALL, OCTOPUS_Q, "en")
    assert seed_rec["status"] == "pending_review"
    assert user_rec["status"] == "pending_review"
    stats = learn_mod.process_pending(1)
    assert stats["learned"] == 1
    # The USER record was processed first, not the older seed one.
    queued = {r["question_norm"]: r for r in learn_mod.read_queue()}
    user_norm = " ".join(OCTOPUS_Q.split()).lower()
    seed_norm = " ".join(SHADOW_Q.split()).lower()
    assert queued[user_norm]["status"] == "learned"
    assert queued[seed_norm]["status"] == "pending_review"


# ---------------------------------------------------------------------------
# Pipeline: a non-answering research result is demoted to step 12
# ---------------------------------------------------------------------------

def test_pipeline_demotes_non_answer(tmp_queue, clean_kb, monkeypatch):
    eng = _FakeEngine({
        "octopus": _fake_result(OCTOPUS_EVIDENCE_BAD, "octopus"),
    })
    monkeypatch.setattr(engine_mod, "research_question",
                        eng.research_question)
    # The fast lane is stubbed off here: this test proves the
    # DEMOTION (step 11 -> step 12), not the fast lane itself.
    monkeypatch.setattr(learn_mod, "fast_learn",
                        lambda rec, budget_s=8.0: None)
    out = pipeline.run(OCTOPUS_Q, "en", [], install_id=INSTALL)
    assert "mollusc" not in out["answer"]
    assert _GUIDE_EN in out["answer"]
    # ... and the question IS queued for learning.
    queued = [r for r in learn_mod.read_queue()
              if r.get("status") == "pending_review"]
    assert len(queued) == 1
    assert "octopus" in queued[0]["question"].lower()


def test_pipeline_good_research_answer_still_served(
        tmp_queue, clean_kb, monkeypatch):
    eng = _FakeEngine({
        "octopus": _fake_result(OCTOPUS_EVIDENCE_GOOD, "octopus"),
    })
    monkeypatch.setattr(engine_mod, "research_question",
                        eng.research_question)
    out = pipeline.run(OCTOPUS_Q, "en", [], install_id=INSTALL)
    assert "heart" in out["answer"].lower()
    assert _GUIDE_EN not in out["answer"]


def test_pipeline_fast_lane_answers_in_turn(
        tmp_queue, clean_kb, monkeypatch):
    """End to end: step 11 is demoted, the fast lane learns with
    the fake free-first engine, and the SAME turn returns the real
    answer — no re-ask needed."""
    eng = _FakeEngine({
        "octopus": _fake_result(OCTOPUS_EVIDENCE_GOOD, "octopus"),
    })
    monkeypatch.setattr(engine_mod, "research_question",
                        eng.research_question)
    # The step-11 full-mix research returns the NON-answer (a
    # definition), so the pipeline demotes it to step 12...
    bad = _FakeEngine({
        "octopus": _fake_result(OCTOPUS_EVIDENCE_BAD, "octopus"),
    })
    calls = {"n": 0}

    def _step11(subject, *args, **kwargs):
        # First research call (step 11) gets the bad evidence;
        # later calls (fast lane, free-first) get the good one.
        calls["n"] += 1
        if calls["n"] == 1:
            return bad.research_question(subject, *args, **kwargs)
        return eng.research_question(subject, *args, **kwargs)

    monkeypatch.setattr(engine_mod, "research_question", _step11)
    started = time.monotonic()
    out = pipeline.run(OCTOPUS_Q, "en", [], install_id=INSTALL)
    elapsed_ms = int((time.monotonic() - started) * 1000)
    assert "three hearts" in out["answer"].lower()
    assert _GUIDE_EN not in out["answer"]
    # Learned durably in the same turn: the re-ask is a KB hit.
    hit = kb_mod.lookup(OCTOPUS_Q)
    assert hit is not None
    assert "three hearts" in hit[0]["answer"].lower()
    # And it was fast (fake engine: no network; the budget path is
    # what is timed live, not here).
    assert elapsed_ms < 8000
