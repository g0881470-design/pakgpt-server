"""Self-driven auto-learner (owner order 2026-12-20 ~07:43 PKT).

The learner must learn UNLIMITED things per day, 24/7, never stop —
and everything it learns must go LIVE via the server. The old
learner only learned from user questions; with 0 users the queue
stayed empty and it learned nothing (verified live 20 Dec 2026:
learn_queued 0, learn_approved 0, learn_learned 0, kb_docs down
5,216 -> 5,213). Gate: the worker tick queues the learner's OWN
curriculum topics into the same learn queue, the same verification
+ promotion runs, and the learned facts go live + durable.

Run: .venv/bin/python -m pytest tests/test_self_learn.py -q
"""
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import kb as kb_mod  # noqa: E402
from app import learn as learn_mod  # noqa: E402
from app import main as main_mod  # noqa: E402
from app import self_learn as self_mod  # noqa: E402

INSTALL = "11111111-2222-3333-4444-555555555555"
AUTH = {"Authorization": f"Bearer {INSTALL}"}


@pytest.fixture
def tmp_queue(monkeypatch, tmp_path):
    """Point the learn queue at an empty temp dir (disk mode)."""
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_path))
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: False)
    monkeypatch.setattr(self_mod.firestore_client, "available",
                        lambda: False)
    self_mod.reset_state()
    return tmp_path


@pytest.fixture
def clean_kb():
    """Drop in-memory learned entries after each test."""
    yield
    kb_mod.reload_kb()


@pytest.fixture(scope="module")
def client():
    return TestClient(main_mod.app)


def _generic_fake(question):
    """Research stub that answers ANY seed question from its own
    words, so the tick test proves the MECHANISM (queue -> verify
    -> promote -> re-ask) without network. The evidence carries
    the question's own subject words, so the compose + relevance +
    promotion gates pass exactly as they would for real evidence.
    """
    import re as _re
    core = question.strip().rstrip("?")
    core = _re.sub(r"^(what is|what was|what are|what were|who was|"
                   r"who is|who wrote|where is|when was|"
                   r"tell me about)\s+", "", core, flags=_re.I)
    words = _re.findall(r"[A-Za-z']{4,}", core)
    claim = " ".join(words[:3]).title() or core
    evidence = (f"{core} is a well-known topic. {core} has been "
                f"studied widely. People ask about {core} often.")
    urls = ["https://en.wikipedia.org/wiki/X",
            "https://www.wikidata.org/wiki/X"]
    sources = [{"url": u, "title": "X",
                "published": "15 Dec 2026"} for u in urls]
    return {"status": "ok", "reason": None, "claim": claim,
            "agreement": "single", "sources": sources,
            "evidence": evidence,
            "hit": {"title": "X", "evidence": evidence,
                    "origin": "wikipedia", "sources": sources}}


# ---------------------------------------------------------------------------
# Seed curriculum
# ---------------------------------------------------------------------------

def test_seed_loads_and_is_safe():
    """76+ curated topics, each with a real question; none
    time-sensitive, none casual, none identity — the guards must
    never have to refuse a seed question."""
    topics = self_mod.load_seed_topics()
    assert len(topics) >= 50
    for item in topics:
        assert item["topic"].strip()
        assert item["questions"], item["topic"]
        for q in item["questions"]:
            assert not learn_mod._is_time_sensitive(q), q
            assert not learn_mod._is_casual_chat(q), q
            assert not self_mod.learn_mod._is_identity_question(q), q


def test_ensure_seeded_is_idempotent(tmp_queue):
    first = self_mod.ensure_seeded()
    assert first["total"] >= 50
    assert first["added"] == first["total"]
    second = self_mod.ensure_seeded()
    assert second["added"] == 0
    assert second["total"] == first["total"]


def test_next_question_round_robin(tmp_queue):
    self_mod.ensure_seeded()
    seen = set()
    for _ in range(5):
        doc, q = self_mod.next_question(skip_norms=seen)
        assert doc is not None and q
        seen.add(" ".join(q.split()).lower())
    assert len(seen) == 5


def test_advance_marks_learned_and_done(tmp_queue):
    self_mod.ensure_seeded()
    doc, q = self_mod.next_question()
    norm = " ".join(q.split()).lower()
    # Simulate the worker: question learned.
    rec = learn_mod.queue_question("server", q, "en")
    assert rec["status"] == "pending_review"
    out = self_mod.advance([{"topic_id": doc["topic_id"],
                             "question": q, "norm": norm}])
    assert out["advanced"] == 0  # still pending -> not advanced
    # Now mark it learned in the queue and advance again.
    records = learn_mod.read_queue()
    for r in records:
        if r.get("question_norm") == norm:
            r["status"] = "learned"
    learn_mod.write_queue(records)
    out = self_mod.advance([{"topic_id": doc["topic_id"],
                             "question": q, "norm": norm}])
    assert out["advanced"] == 1 and out["learned"] == 1
    stats = self_mod.stats()
    assert stats["questions_learned"] == 1
    assert stats["topics_total"] >= 50


def test_add_topic_and_dedup(tmp_queue):
    res = self_mod.add_topic("Quantum computing", "technology",
                             ["What is quantum computing?"])
    assert res["ok"] is True
    again = self_mod.add_topic("Quantum computing", "technology",
                               ["What is quantum computing?"])
    assert again["ok"] is False
    assert again["reason"] == "already_exists"
    bad = self_mod.add_topic("x")
    assert bad["ok"] is False


def test_queue_next_questions_fills_batch(tmp_queue):
    self_mod.ensure_seeded()
    queued = self_mod.queue_next_questions(3)
    assert len(queued) == 3
    assert learn_mod.queue_count() == 3
    # A second call queues nothing new — the batch is already full
    # of pending questions, so there is no room to fill.
    queued2 = self_mod.queue_next_questions(3)
    assert queued2 == []
    assert learn_mod.queue_count() == 3


# ---------------------------------------------------------------------------
# Worker tick learns on its own (no user question ever arrives)
# ---------------------------------------------------------------------------

def test_tick_learns_self_topic_without_users(
        tmp_queue, clean_kb, monkeypatch):
    """The core regression: with an empty user queue the tick must
    still learn — from its own curriculum, through the same
    verification + promotion, into the live KB."""
    self_mod.ensure_seeded()
    monkeypatch.setattr(
        "app.research_engine.research_question",
        _generic_fake)
    # The tick queues the first 5 alphabetical topics and learns
    # them — the first is Albert Einstein.
    stats = main_mod._auto_learn_tick()
    assert stats.get("processed", 0) >= 1
    assert stats.get("learned", 0) >= 1
    assert learn_mod.learned_count() >= 1
    # Re-ask returns the learned answer from the live KB.
    found = kb_mod.search("Who was Albert Einstein?")
    assert found is not None
    assert "Einstein" in str(found)


def test_tick_skips_time_sensitive_seed(tmp_queue, clean_kb, monkeypatch):
    """A time-sensitive topic question is skipped, never learned,
    and the topic moves on instead of stalling the worker."""
    self_mod.add_topic("Gold price today", "general",
                       ["What is the gold price today?"])
    monkeypatch.setattr(
        "app.research_engine.research_question",
        _generic_fake)
    rec = learn_mod.queue_question("server",
                                   "What is the gold price today?",
                                   "en")
    assert rec["status"] == "pending_review"
    stats = learn_mod.process_pending(5)
    assert stats.get("skipped", 0) >= 1
    assert learn_mod.learned_count() == 0
    docs = {d["topic"]: d for d in self_mod.topics_state()}
    tid = docs["Gold price today"]["topic_id"]
    out = self_mod.advance([{"topic_id": tid,
                             "question": "What is the gold price today?",
                             "norm": "what is the gold price today?"}])
    assert out["advanced"] == 1
    docs = {d["topic"]: d for d in self_mod.topics_state()}
    assert docs["Gold price today"]["status"] == "done"


# ---------------------------------------------------------------------------
# Endpoints (manual training path)
# ---------------------------------------------------------------------------

def test_learn_topic_endpoint(tmp_queue, client):
    res = client.post("/v1/learn/topic",
                      json={"topic": "Black holes",
                            "category": "science",
                            "questions": ["What is a black hole?"]},
                      headers=AUTH)
    assert res.status_code == 200, res.text
    assert res.json()["ok"] is True
    dup = client.post("/v1/learn/topic",
                      json={"topic": "Black holes"},
                      headers=AUTH)
    assert dup.status_code == 422


def test_learn_topics_endpoint(tmp_queue, client):
    self_mod.ensure_seeded()
    res = client.get("/v1/learn/topics", headers=AUTH)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["stats"]["topics_total"] >= 50
    assert len(body["topics"]) == body["stats"]["topics_total"]


def test_learn_topic_endpoint_requires_auth(tmp_queue, client):
    res = client.post("/v1/learn/topic",
                      json={"topic": "Black holes"})
    assert res.status_code == 401


def test_health_reports_self_learn(tmp_queue, client):
    self_mod.ensure_seeded()
    res = client.get("/v1/health")
    assert res.status_code == 200
    body = res.json()
    assert body["self_learn"]["topics_total"] >= 50
    assert body["self_learn"]["topics_pending"] >= 50
    assert "learn_kb_write_failures" in body


def test_learned_fact_is_live_in_app_immediately(
        tmp_queue, clean_kb, monkeypatch, client):
    """REAL-TIME SYNC (owner order 2026-12-20 ~07:52 PKT): what
    the learner learns must go LIVE in the app the SAME MOMENT it
    is learned — seekhte hi live, koi batching ya delay nahi. The
    tick learns a self topic, and the VERY NEXT /v1/answer call —
    no restart, no redeploy, no reload, no wait — must return the
    learned fact. This is the proof the promotion path is
    immediate, not batched."""
    self_mod.ensure_seeded()
    monkeypatch.setattr(
        "app.research_engine.research_question",
        _generic_fake)
    stats = main_mod._auto_learn_tick()
    assert stats.get("learned", 0) >= 1
    res = client.post("/v1/answer",
                      json={"message": "Who was Albert Einstein?",
                            "language": "en",
                            "install_id": INSTALL,
                            "history": []},
                      headers=AUTH)
    assert res.status_code == 200, res.text
    body = res.json()
    assert "Einstein" in body.get("answer", ""), body


# ---------------------------------------------------------------------------
# READ-QUOTA OUTAGE (root cause found live 20 Dec 2026 ~08:05 PKT).
# Firestore's free tier allows 50k reads/day; every topics/queue
# read streamed a whole collection, so ticks + health checks burned
# the quota and EVERY read 429-ed (RESOURCE_EXHAUSTED — verified via
# the REST API, even a single-doc GET) while writes still succeeded.
# The live proof: server log "self_learn_startup topics=76 added=76"
# yet /v1/health showed topics_total 0. The write-through cache is
# the fix: what the process wrote stays visible without re-reading.
# ---------------------------------------------------------------------------

@pytest.fixture
def firestore_read_outage(monkeypatch):
    """Simulate the live failure exactly: Firestore reads return
    nothing (helpers swallow the 429 and return []/None), writes
    still succeed."""
    monkeypatch.setattr(self_mod.firestore_client, "available",
                        lambda: True)
    monkeypatch.setattr(self_mod.firestore_client, "collection_docs",
                        lambda *a, **k: [])
    monkeypatch.setattr(self_mod.firestore_client, "doc_get",
                        lambda *a, **k: None)
    monkeypatch.setattr(self_mod.firestore_client, "doc_set",
                        lambda *a, **k: True)
    monkeypatch.setattr(self_mod.firestore_client, "fetch_learn_queue",
                        lambda: [])
    monkeypatch.setattr(self_mod.firestore_client, "upsert_learn_record",
                        lambda *a, **k: True)
    self_mod.reset_state()
    learn_mod.reset_queue_cache()


def test_topics_visible_during_read_outage(firestore_read_outage):
    """Seeding writes 76 topics while every Firestore read returns
    nothing — the curriculum must still be visible (cache), the
    tick must still queue, and a manual topic added mid-outage
    must appear at once."""
    seeded = self_mod.ensure_seeded()
    assert seeded["total"] >= 50
    assert seeded["added"] == seeded["total"]
    stats = self_mod.stats()
    assert stats["topics_total"] >= 50
    assert stats["topics_pending"] >= 50
    assert stats["store"] == "firestore"
    doc, question = self_mod.next_question()
    assert doc is not None and question
    res = self_mod.add_topic("Black holes", "science",
                             ["What is a black hole?"])
    assert res["ok"] is True
    assert self_mod.stats()["topics_total"] >= 51
    queued = self_mod.queue_next_questions(5)
    assert len(queued) >= 1
    assert learn_mod.queue_count() >= 1


def test_tick_learns_during_read_outage(
        firestore_read_outage, clean_kb, monkeypatch):
    """End to end under the outage: the tick queues a self topic
    from the cache, verifies it (stubbed research), promotes it
    live into the KB — all without one successful Firestore read.
    This is the exact live failure that used to leave the learner
    at learned 0 forever."""
    self_mod.ensure_seeded()
    monkeypatch.setattr(
        "app.research_engine.research_question",
        _generic_fake)
    stats = main_mod._auto_learn_tick()
    assert stats.get("processed", 0) >= 1
    assert stats.get("learned", 0) >= 1
    assert learn_mod.learned_count() >= 1
    found = kb_mod.search("Who was Albert Einstein?")
    assert found is not None
    assert "Einstein" in str(found)


# ---------------------------------------------------------------------------
# SEED-FILE FALLBACK (SPEEDUP #3, owner order 2026-12-20 ~17:53 PKT).
# The outage tests above simulate reads returning EMPTY — then the
# worker seeds the cache by writing. The live failure that actually
# stalled the learner on 20 Dec ~18:06 PKT is worse: reads FAIL
# (ResourceExhausted), so ensure_seeded() deliberately refuses to
# re-seed (it would overwrite real progress) and a restarted
# container sits with an empty curriculum, an empty queue and the
# bundled KB only — processed 0 forever, until the quota resets
# (~13:00 PKT). The seed file IS in the repo, so the worker must
# serve questions straight from it (in-memory progress) while the
# Firestore load fails. Writes still work, so learns go live at
# once; when reads recover, the queue cache dedups by question_norm.
# ---------------------------------------------------------------------------

@pytest.fixture
def firestore_reads_fail(monkeypatch):
    """Simulate the live cold-restart failure exactly: Firestore
    reads FAIL (ResourceExhausted — the helpers record the error
    and return []/None), writes still succeed."""
    import time as _time

    def _fail_read(*a, **k):
        self_mod.firestore_client._LAST_READ_ERROR = \
            "ResourceExhausted"
        return []

    def _fail_doc(*a, **k):
        self_mod.firestore_client._LAST_READ_ERROR = \
            "ResourceExhausted"
        return None

    monkeypatch.setattr(self_mod.firestore_client, "available",
                        lambda: True)
    monkeypatch.setattr(self_mod.firestore_client, "collection_docs",
                        _fail_read)
    monkeypatch.setattr(self_mod.firestore_client, "doc_get",
                        _fail_doc)
    monkeypatch.setattr(self_mod.firestore_client, "fetch_learn_queue",
                        _fail_read)
    monkeypatch.setattr(self_mod.firestore_client, "doc_set",
                        lambda *a, **k: True)
    monkeypatch.setattr(self_mod.firestore_client, "upsert_learn_record",
                        lambda *a, **k: True)
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: True)
    monkeypatch.setattr(learn_mod.firestore_client, "fetch_learn_queue",
                        _fail_read)
    monkeypatch.setattr(learn_mod.firestore_client, "upsert_learn_record",
                        lambda *a, **k: True)
    self_mod.reset_state()
    learn_mod.reset_queue_cache()
    # Force the failed-load state without waiting for a retry tick.
    self_mod._TOPICS_LOAD_FAILED = True
    self_mod._TOPICS_LOAD_LAST_TRY = _time.monotonic()


def test_seed_file_fallback_serves_and_advances(firestore_reads_fail):
    """Cold restart during a read outage: seeding refuses (load
    failed — it must not overwrite progress), yet the worker still
    serves seed questions from the file, and advancing moves past
    them. Health shows the fallback instead of an empty
    curriculum."""
    seeded = self_mod.ensure_seeded()
    assert seeded["added"] == 0
    assert seeded.get("reason") == "load_failed"
    stats = self_mod.stats()
    assert stats["file_fallback"] is True
    assert stats["topics_total"] >= 50
    assert stats["topics_pending"] >= 50
    doc, q1 = self_mod.next_question()
    assert doc is not None and q1
    queued = [{"topic_id": doc["topic_id"], "question": q1,
               "norm": " ".join(q1.split()).lower()}]
    out = self_mod.advance(queued)
    assert out["advanced"] == 1
    _doc2, q2 = self_mod.next_question()
    assert q2 and q2 != q1


def test_tick_learns_from_seed_file_during_read_outage(
        firestore_reads_fail, clean_kb, monkeypatch):
    """End to end under the cold-restart outage: the tick queues
    seed-file questions (batch 12), verifies them (stubbed
    research), promotes them live into the KB — without one
    successful Firestore read."""
    self_mod.ensure_seeded()
    monkeypatch.setattr(
        "app.research_engine.research_question",
        _generic_fake)
    stats = main_mod._auto_learn_tick()
    assert stats.get("processed", 0) == 12
    assert stats.get("learned", 0) >= 5
    assert learn_mod.learned_count() >= 5
    assert self_mod.stats()["file_fallback"] is True
    learned = [r for r in learn_mod.read_queue()
               if r.get("status") == "learned"]
    assert learned, "no learned record to re-ask"
    found = kb_mod.search(learned[0]["question"])
    assert found is not None
