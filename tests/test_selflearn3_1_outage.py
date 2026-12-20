"""selflearn3.1 regression tests: read-outage cold start and recovery.

The 08:39 20 Dec 2026 selflearn3 restart proved the failure: the
Firestore read quota was spent (every read 429 ResourceExhausted),
the worker treated the unreadable store as EMPTY — re-seeded all
76 topics, reset the lifetime stats (learned 30 -> 5, topics done
35 -> 5) — and a junk generated topic "What" ("What is What?")
went live. These tests prove the hotfix:

- a failed Firestore load is NEVER cached as empty, and never
  lets ensure_seeded() overwrite existing topic docs;
- the container keeps working on its own in-process writes during
  the outage, and SELF-HEALS when reads return (no restart);
- the expansion never turns a question word into a topic.
"""

import json
import time

import pytest

from app import firestore_client, learn, self_learn


# ----------------------------------------------------------------
# helpers
# ----------------------------------------------------------------

class FakeFirestore:
    """In-memory Firestore stand-in with a switchable read outage."""

    def __init__(self):
        self.outage = False
        self.queue_docs = []
        self.kb_docs = []
        self.topics_docs = []
        self.stats_doc = None

    # -- the functions the app calls -----------------------------
    def fetch_learn_queue(self):
        if self.outage:
            firestore_client._LAST_READ_ERROR = "ResourceExhausted"
            return []
        firestore_client._LAST_READ_ERROR = None
        return [dict(d) for d in self.queue_docs]

    def collection_docs(self, collection):
        if self.outage:
            firestore_client._LAST_READ_ERROR = "ResourceExhausted"
            return []
        firestore_client._LAST_READ_ERROR = None
        if collection == self_learn._TOPICS_COLLECTION:
            return [dict(d) for d in self.topics_docs]
        return []

    def doc_get(self, collection, doc_id):
        if self.outage:
            firestore_client._LAST_READ_ERROR = "ResourceExhausted"
            return None
        firestore_client._LAST_READ_ERROR = None
        if collection == self_learn._STATS_COLLECTION:
            return dict(self.stats_doc) if self.stats_doc else None
        return None

    def doc_set(self, collection, doc_id, doc):
        # Writes still succeed during a read outage (verified live).
        if collection == self_learn._TOPICS_COLLECTION:
            self.topics_docs = [d for d in self.topics_docs
                                if d.get("topic_id") != doc_id]
            self.topics_docs.append(dict(doc))
        elif collection == self_learn._STATS_COLLECTION:
            self.stats_doc = dict(doc)
        return True

    def upsert_learn_record(self, rec):
        # Queue writes also succeed during a read outage.
        self.queue_docs = [d for d in self.queue_docs
                           if d.get("question_norm")
                           != rec.get("question_norm")]
        self.queue_docs.append(dict(rec))
        return True


@pytest.fixture()
def fake_fs(monkeypatch):
    fake = FakeFirestore()
    monkeypatch.setattr(firestore_client, "available", lambda: True)
    monkeypatch.setattr(firestore_client, "fetch_learn_queue",
                        fake.fetch_learn_queue)
    monkeypatch.setattr(firestore_client, "collection_docs",
                        fake.collection_docs)
    monkeypatch.setattr(firestore_client, "doc_get", fake.doc_get)
    monkeypatch.setattr(firestore_client, "doc_set", fake.doc_set)
    monkeypatch.setattr(firestore_client, "upsert_learn_record",
                        fake.upsert_learn_record)
    monkeypatch.setattr(learn, "_use_firestore", lambda: True)
    monkeypatch.setattr(self_learn, "_use_firestore", lambda: True)
    # Pre-seed the durable store with real-looking state.
    fake.queue_docs = [
        {"question": "Who was Allama Iqbal?",
         "question_norm": "who was allama iqbal",
         "status": "learned", "verified": True,
         "answer": "Allama Iqbal was a poet-philosopher.",
         "queued_at": "2026-12-20T00:00:00Z"},
        {"question": "What is the Amazon River?",
         "question_norm": "what is the amazon river",
         "status": "learned", "verified": True,
         "answer": "The Amazon River is the largest river.",
         "queued_at": "2026-12-20T01:00:00Z"},
    ]
    fake.topics_docs = [
        {"topic_id": "allama-iqbal", "topic": "Allama Iqbal",
         "category": "people", "status": "done",
         "questions": ["Who was Allama Iqbal?"],
         "next_idx": 1, "learned": 1},
        {"topic_id": "amazon-river", "topic": "Amazon River",
         "category": "places", "status": "done",
         "questions": ["What is the Amazon River?"],
         "next_idx": 1, "learned": 1},
    ]
    fake.stats_doc = {"questions_learned": 30, "topics_done": 35,
                      "last_topic": "Amazon River",
                      "last_learned_at": "2026-12-20T01:00:00Z"}
    yield fake
    learn.reset_queue_cache()
    self_learn.reset_state()
    firestore_client._LAST_READ_ERROR = None


def _bump(monkeypatch, module, name):
    """Force the 60s load-retry throttle to allow a retry now."""
    monkeypatch.setattr(module, name, 0.0)


# ----------------------------------------------------------------
# queue: failed load is never cached as empty; recovery heals
# ----------------------------------------------------------------

def test_queue_outage_returns_empty_view_not_cached_state(
        fake_fs, monkeypatch):
    fake_fs.outage = True
    assert learn.read_queue() == []
    assert learn.queue_load_failed() is True
    # The cache is NOT marked complete: the next successful load
    # must still replace it (not short-circuit on "loaded empty").
    assert learn._QUEUE_CACHE_COMPLETE is False
    # A second call inside the throttle returns the same partial
    # view without burning another read.
    assert learn.read_queue() == []


def test_queue_outage_then_recovery_restores_durable_state(
        fake_fs, monkeypatch):
    fake_fs.outage = True
    assert learn.read_queue() == []
    assert learn.queue_load_failed() is True
    # Quota resets; the retry (throttle forced past) reloads the
    # durable queue — learned 2, not 0 — with no restart.
    fake_fs.outage = False
    _bump(monkeypatch, learn, "_QUEUE_LOAD_LAST_TRY")
    loaded = learn.read_queue()
    assert len(loaded) == 2
    assert learn.queue_load_failed() is False
    assert learn._QUEUE_CACHE_COMPLETE is True
    assert learn.learned_count() == 2


def test_queue_writes_during_outage_stay_visible_and_merge(
        fake_fs, monkeypatch):
    fake_fs.outage = True
    assert learn.read_queue() == []
    rec = {"question": "What is photosynthesis?",
           "question_norm": "what is photosynthesis",
           "status": "learned", "verified": True,
           "answer": "Photosynthesis is how plants make food.",
           "queued_at": "2026-12-20T02:00:00Z"}
    # The container's own write (writes succeed in an outage) is
    # visible in-process even though the load failed.
    assert learn._append_record(rec) is True
    assert learn.learned_count() == 1
    # Recovery: the fresh load (which already holds the written
    # record — the write succeeded) replaces the partial cache.
    fake_fs.outage = False
    _bump(monkeypatch, learn, "_QUEUE_LOAD_LAST_TRY")
    loaded = learn.read_queue()
    assert learn.learned_count() == 3
    assert {r["question_norm"] for r in loaded} == {
        "who was allama iqbal", "what is the amazon river",
        "what is photosynthesis"}


# ----------------------------------------------------------------
# topics/stats: no reseed, no stat reset, recovery restores
# ----------------------------------------------------------------

def test_topics_outage_never_reseeds_and_stats_never_zero(
        fake_fs, monkeypatch):
    fake_fs.outage = True
    topics = self_learn._read_topics()
    assert topics == {}
    assert self_learn.topics_load_failed() is True
    # ensure_seeded() must NOT overwrite the existing docs it
    # cannot see — the 08:39 restart did exactly this.
    seed = self_learn.ensure_seeded()
    assert seed["added"] == 0
    assert seed.get("reason") == "load_failed"
    assert len(fake_fs.topics_docs) == 2  # untouched
    # Stats stay on the partial view (zeros only because nothing
    # was written yet) and report the outage, never a fake 0.
    assert self_learn.stats()["load_failed"] is True


def test_topics_outage_then_recovery_restores_state(
        fake_fs, monkeypatch):
    fake_fs.outage = True
    self_learn._read_topics()
    self_learn._read_stats()
    assert self_learn.topics_load_failed() is True
    fake_fs.outage = False
    _bump(monkeypatch, self_learn, "_TOPICS_LOAD_LAST_TRY")
    _bump(monkeypatch, self_learn, "_STATS_LOAD_LAST_TRY")
    topics = self_learn._read_topics()
    assert len(topics) == 2
    assert topics["allama-iqbal"]["status"] == "done"
    stats = self_learn.stats()
    assert stats["load_failed"] is False
    assert stats["topics_done"] == 2
    assert stats["questions_learned"] == 30


def test_stats_written_during_outage_survive_recovery(
        fake_fs, monkeypatch):
    # Cold start into an outage, then this container learns one
    # thing: its own counter must not be wiped by the recovery
    # load — the durable doc already carries the merged value
    # because _write_stats wrote through.
    fake_fs.outage = True
    self_learn._read_stats()
    self_learn._write_stats({"questions_learned": 1,
                             "topics_done": 1,
                             "last_topic": "Photosynthesis"})
    assert self_learn.stats()["questions_learned"] == 1
    fake_fs.outage = False
    _bump(monkeypatch, self_learn, "_STATS_LOAD_LAST_TRY")
    assert self_learn.stats()["questions_learned"] == 1
    # Lifetime counter (topics_done_total), not the done-topic-doc
    # count (topics_done) — the topics view is still throttled in
    # this test, only the stats load was allowed to retry.
    assert self_learn.stats()["topics_done_total"] == 1


# ----------------------------------------------------------------
# expansion: question words never become topics
# ----------------------------------------------------------------

@pytest.mark.parametrize("evidence", [
    # A sentence that IS a question — the live junk case.
    "What is electricity? What is the capital of France?",
    "Who was Allama Iqbal? He was a poet.",
    "When was the Great Wall built? It was built long ago.",
    "Where is the Amazon River? It flows through South America.",
    "Which is the largest ocean? The Pacific Ocean is the largest.",
    "Why is the sky blue? Because of scattering.",
    "How does a computer work? It processes data.",
])
def test_expand_rejects_question_word_entities(monkeypatch, evidence):
    self_learn.reset_state()
    monkeypatch.setattr(self_learn, "_use_firestore", lambda: False)
    # add_topic queues its first question via learn — stub it so
    # the test never writes to the repo's real disk queue.
    monkeypatch.setattr(self_learn.learn_mod, "queue_question",
                        lambda *a, **k: {"status": "pending_review"})
    res = self_learn.expand_from_evidence(evidence,
                                           "What is electricity?")
    assert res["added"] == 0
    assert self_learn.stats()["generated_total"] == 0


def test_expand_still_finds_real_entities(monkeypatch):
    self_learn.reset_state()
    monkeypatch.setattr(self_learn, "_use_firestore", lambda: False)
    monkeypatch.setattr(self_learn.learn_mod, "queue_question",
                        lambda *a, **k: {"status": "pending_review"})
    # Quokka / Tardigrade verified absent from the bundled KB
    # (5,212 triggers) — Photosynthesis/Chlorophyll are already
    # answerable, so the dedup rightly skips them.
    res = self_learn.expand_from_evidence(
        "Quokka is a small marsupial native to Australia. "
        "Tardigrade is a microscopic animal known for survival.",
        "What is a quokka?")
    assert res["added"] == 2
    names = {d["topic"] for d in self_learn.topics_state()}
    assert "Quokka" in names
    assert "Tardigrade" in names


def test_expand_rejects_single_letter_and_short_entities(monkeypatch):
    self_learn.reset_state()
    monkeypatch.setattr(self_learn, "_use_firestore", lambda: False)
    monkeypatch.setattr(self_learn.learn_mod, "queue_question",
                        lambda *a, **k: {"status": "pending_review"})
    res = self_learn.expand_from_evidence(
        "A is a letter. It is the first letter of the alphabet.",
        "What is the letter A?")
    assert res["added"] == 0


# ----------------------------------------------------------------
# KB: a failed Firestore load is recorded, and the worker refresh
# merges the missed entries back with no restart once reads return
# ----------------------------------------------------------------

from app import kb as _kb_mod  # noqa: E402


@pytest.fixture()
def kb_fake(monkeypatch):
    """Fake the Firestore KB read side only; _KB is reloaded fresh
    per test from the real bundled KB file."""
    state = {"outage": False, "entries": []}
    _kb_mod.reload_kb()
    _kb_mod._KB_FIRESTORE_FAILED = False
    _kb_mod._KB_FIRESTORE_LAST_TRY = 0.0

    def fetch():
        if state["outage"]:
            firestore_client._LAST_READ_ERROR = "ResourceExhausted"
            return []
        firestore_client._LAST_READ_ERROR = None
        return [dict(e) for e in state["entries"]]

    monkeypatch.setattr(firestore_client, "available", lambda: True)
    monkeypatch.setattr(firestore_client, "fetch_kb_entries", fetch)
    yield state
    _kb_mod.reload_kb()
    _kb_mod._KB_FIRESTORE_FAILED = False
    _kb_mod._KB_FIRESTORE_LAST_TRY = 0.0
    firestore_client._LAST_READ_ERROR = None


def test_load_kb_records_firestore_failure(kb_fake):
    kb_fake["outage"] = True
    _kb_mod.load_kb()
    assert _kb_mod.firestore_failed() is True


def test_kb_refresh_noop_when_not_failed(kb_fake, monkeypatch):
    # Load succeeds with no entries; a LATER Firestore entry must
    # NOT be pulled in by the refresh — the flag is clear, so the
    # refresh never runs (entries arrive via promote, not polling).
    _kb_mod.load_kb()
    assert _kb_mod.firestore_failed() is False
    kb_fake["entries"] = [{"trigger": "What is Quokka?",
                           "answer": "Quokka is a small marsupial."}]
    assert _kb_mod.maybe_refresh_firestore_entries() == 0
    triggers = {e["trigger"].lower() for e in _kb_mod.load_kb()}
    assert "what is quokka?" not in triggers


def test_kb_refresh_outage_stays_failed(kb_fake):
    kb_fake["outage"] = True
    _kb_mod.load_kb()
    assert _kb_mod.firestore_failed() is True
    _kb_mod._KB_FIRESTORE_LAST_TRY = 0.0
    assert _kb_mod.maybe_refresh_firestore_entries() == 0
    assert _kb_mod.firestore_failed() is True


def test_kb_refresh_recovery_merges_with_no_restart(kb_fake):
    kb_fake["outage"] = True
    _kb_mod.load_kb()
    assert _kb_mod.firestore_failed() is True
    # Quota resets; the worker tick's refresh merges the missed
    # entries into the RUNNING container's live KB.
    kb_fake["outage"] = False
    kb_fake["entries"] = [{"trigger": "What is Quokka?",
                           "answer": "Quokka is a small marsupial.",
                           "learned_at": "2026-12-20T00:00:00Z"}]
    _kb_mod._KB_FIRESTORE_LAST_TRY = 0.0
    assert _kb_mod.maybe_refresh_firestore_entries() == 1
    assert _kb_mod.firestore_failed() is False
    triggers = {e["trigger"].lower() for e in _kb_mod.load_kb()}
    assert "what is quokka?" in triggers
    # Second refresh is a no-op (flag cleared) — no duplicate.
    assert _kb_mod.maybe_refresh_firestore_entries() == 0
    assert sum(1 for e in _kb_mod.load_kb()
               if e["trigger"].lower() == "what is quokka?") == 1
