"""Self-driven auto-learning — PakGPT server.

Owner order 2026-12-20 ~07:43 PKT (voice note): the auto-learner
must learn UNLIMITED things per day, 24/7, never stop — and
everything it learns must go LIVE in the app via the server, never
just sit inside the learner. Manual training by us + self-training
both; Muse keeps a DEEP watch on it and tells him at once on any
movement.

PROBLEM (verified live 20 Dec 2026 ~07:36 PKT via /v1/health):
auto_learn enabled=true, ticking (155 ticks since restart, last run
1 minute before the check), BUT learn_queued 0, learn_approved 0,
learn_learned 0, kb_docs 5,213 (down from 5,216 the day before).
Users 0, chats 0 — so no unknown question ever arrived to queue,
and the worker had nothing to verify. The learner only ever learned
from questions users asked; it never drove its own research. With
no users it learned nothing, forever — and the learned Rushdie
fact ("Midnight's Children" -> Salman Rushdie) was wiped by the
restart, so the live re-ask answered "Hamlet William Shakespeare".

FIX (this module): the learner carries its OWN topic queue — a
durable list of factual topics (Pakistan GK, science, history,
Islam, geography, maths, technology, literature, health) that it
researches from the live internet on its own, every tick, 24/7.
It never waits for a user question. Each tick it queues the next
topic questions into the SAME learn queue user questions use, and
the SAME verification + promotion pipeline (app/learn.py
process_pending) verifies (>= 2 source domains, evidence-grounded
compose, verbatim-dump guard, relevance gate, promotion gate) and
promotes them — verified facts go LIVE into the KB at once and
durably into Firestore `kb`, so a redeploy never wipes them.

GUARDRAILS (unchanged, non-negotiable — 16 Dec poison incident):
verified-learning only; every fact verified first via the /v1/learn
approval flow; casual chat NEVER queued/learned; identity questions
NEVER researched; no verbatim dumps; time-sensitive questions
skipped. Self-learn questions are CURATED seed topics, never user
chat — the topic file (data/self_learn_topics.json) and the manual
POST /v1/learn/topic endpoint are the sources, plus (selflearn3)
self-driven expansion: after each verified learn, definitional
entities in the research evidence become new topics of their own
(expand_from_evidence), through the same guards and verification.
A topic whose question fails verification 3 times parks as
failed_gave_up (the worker stops burning free search quota on it)
and the topic moves on — never a retry loop.

STORAGE: Firestore collection `self_learn_topics` (doc id = sha1 of
the topic, lowercased) when connected; in-memory round-robin
fallback when Firestore is off (local tests + disk mode — progress
then lives only in the process). Lifetime stats live in Firestore
doc `config/self_learn_stats` so /v1/health shows lifetime numbers
even after a restart (the old in-memory-only counters reset to 0 on
every redeploy and hid the wipe).

READ-QUOTA CACHE (owner order 2026-12-20 ~07:52 PKT, real-time
sync; root cause found live 20 Dec 2026 ~08:05 PKT): Firestore's
free tier allows 50k reads/day, and every topics/queue read used to
stream a whole collection — ticks + health checks burned the quota,
then EVERY Firestore read 429-ed (RESOURCE_EXHAUSTED, verified live
via the REST API, even a single-doc GET) and the learner went blind
although the writes had succeeded (server log: "self_learn_startup
topics=76 added=76", yet health showed topics_total 0). So topics,
stats AND the learn queue (app/learn.py) now load ONCE per process
into in-process write-through caches: steady-state Firestore reads
drop to ~zero, the quota lasts, and a read outage no longer blinds
the worker — what it wrote itself stays visible and keeps being
verified + promoted on schedule. A restart reloads from the durable
store. The data was never wiped — it was unreadable; the cache is
the fix, and the quota resets daily (~13:00 PKT).

MANUAL TRAINING PATH (owner + Muse feed it topics):
  1. Edit data/self_learn_topics.json (add {"topic", "category",
     "questions": [...]}) and deploy — startup seeds only the NEW
     topics, never resets progress on the old ones.
  2. POST /v1/learn/topic {"topic", "category", "questions": [...]}
     with an install-token Bearer (same auth as /v1/learn) — the
     topic is added at once and its first question is queued for
     the next tick.
  3. GET /v1/learn/topics lists every topic with its progress.
Never raises: every helper fails closed to an empty result.
"""
import hashlib
import json
import os
import re
import time

from . import config
from . import firestore_client
from . import learn as learn_mod

_TOPICS_COLLECTION = "self_learn_topics"
_STATS_COLLECTION = "config"
_STATS_DOC = "self_learn_stats"
_SEED_FILENAME = "self_learn_topics.json"
_MAX_QUESTIONS_PER_TOPIC = 5

# In-memory fallback state (Firestore off). Keys are topic doc ids.
_MEM_TOPICS = None
_MEM_STATS = {"questions_learned": 0, "topics_done": 0,
              "last_topic": None, "last_learned_at": None}
_SEEDED = False

# SEED-FILE FALLBACK (SPEEDUP #3, owner order 2026-12-20 ~17:53 PKT,
# "the learner must never stop"). A Firestore READ outage (free tier
# 50k reads/day spent — ResourceExhausted since 16:45 PKT 20 Dec,
# quota resets ~13:00 PKT) must not stall the learner: the old
# container kept learning on warm in-process caches, but ANY restart
# during the outage starts cold (empty queue, empty topics, bundled
# KB only) and ensure_seeded() deliberately refuses to re-seed while
# the load fails (a re-seed would overwrite real progress — the
# 08:39 20 Dec restart reset 35 done topics to 0). The seed file IS
# in the repo, so while the Firestore topics load fails, the worker
# serves questions straight from the file with in-memory progress.
# Research + verify + promote + every durable WRITE is unchanged
# (Firestore WRITES still work — only reads are spent), so learns go
# LIVE at once. When reads recover, _read_topics() reloads the real
# docs; the learn-queue cache dedups by question_norm, so a question
# learned during the outage is never researched twice. Fallback
# progress is in-memory only and is NEVER written to Firestore topic
# docs (a stale write could regress a real doc's next_idx).
_FILE_TOPICS = None
_FILE_NEXT = {}


def _seed_path() -> str:
    return os.path.join(config.BASE_DIR, "data", _SEED_FILENAME)


def _topic_doc_id(topic: str) -> str:
    return hashlib.sha1((topic or "").strip().lower().encode("utf-8")
                        ).hexdigest()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _blank_topic(topic: str, category: str, questions: list,
                 generated: bool = False) -> dict:
    return {"topic_id": _topic_doc_id(topic), "topic": topic.strip(),
            "category": (category or "general").strip() or "general",
            "questions": list(questions), "status": "pending",
            "next_idx": 0, "learned": 0, "skipped": 0,
            "last_learned_at": None, "created_at": _now(),
            "generated": bool(generated)}


def load_seed_topics() -> list:
    """Curated topics from the repo file. Never raises."""
    try:
        with open(_seed_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        topics = data.get("topics") or []
        out = []
        for item in topics:
            if not isinstance(item, dict):
                continue
            topic = (item.get("topic") or "").strip()
            questions = [str(q).strip() for q in
                         (item.get("questions") or []) if str(q).strip()]
            if not topic or not questions:
                continue
            out.append({"topic": topic,
                        "category": (item.get("category") or "general"),
                        "questions": questions[:_MAX_QUESTIONS_PER_TOPIC]})
        return out
    except Exception:
        return []


def _file_topics() -> list:
    """Seed topics straight from the repo file, as topic docs
    (same shape as _read_topics() entries, sorted by topic name).
    Loaded once per process. The fallback's curriculum when the
    Firestore topics load has failed — see _FILE_TOPICS above."""
    global _FILE_TOPICS
    if _FILE_TOPICS is None:
        out = []
        for item in load_seed_topics():
            tid = _topic_doc_id(item["topic"])
            out.append({"topic_id": tid, "topic": item["topic"],
                        "category": item.get("category") or "general",
                        "questions": list(item.get("questions") or []),
                        "next_idx": 0, "status": "pending"})
        out.sort(key=lambda d: (d.get("topic") or "").lower())
        _FILE_TOPICS = out
    return list(_FILE_TOPICS)


def _in_file_fallback() -> bool:
    """True while the Firestore topics load has failed: the worker
    must serve the seed file instead of stalling on an empty
    curriculum. Deactivates on its own the moment a load succeeds
    (_read_topics clears _TOPICS_LOAD_FAILED)."""
    try:
        if not _TOPICS_LOAD_FAILED:
            return False
        return True
    except Exception:
        return False


def _advance_file_topic(topic_id: str, status) -> None:
    """Advance the in-memory seed-file fallback progress for one
    queued question (see _FILE_TOPICS). Learned / skipped / failed
    questions move past; anything still pending_review stays so the
    next tick re-queues it. Lifetime stats are bumped exactly like
    _advance_topic does. Never writes a Firestore topic doc and
    never raises."""
    try:
        if not topic_id:
            return
        item = None
        for cand in _file_topics():
            if cand.get("topic_id") == topic_id:
                item = cand
                break
        if item is None:
            return
        if status not in ("learned", "skipped_identity",
                          "skipped_casual", "skipped_time_sensitive",
                          "failed_gave_up", None):
            return
        idx = int(_FILE_NEXT.get(topic_id) or 0) + 1
        _FILE_NEXT[topic_id] = idx
        done_now = idx >= len(item.get("questions") or [])
        if status == "learned":
            stats = _read_stats()
            patch = {
                "questions_learned":
                    int(stats.get("questions_learned") or 0) + 1,
                "last_topic": item.get("topic"),
                "last_learned_at": _now(),
            }
            if done_now:
                patch["topics_done"] = \
                    int(stats.get("topics_done") or 0) + 1
            _write_stats(patch)
        elif done_now:
            stats = _read_stats()
            _write_stats({"topics_done":
                          int(stats.get("topics_done") or 0) + 1})
    except Exception:
        pass


def _use_firestore() -> bool:
    try:
        return firestore_client.available()
    except Exception:
        return False


# In-process topic cache — see _read_topics(). None = not loaded
# yet; {} = loaded, empty. Populated once per process, kept correct
# by write-through in _write_topic(). _TOPICS_CACHE_COMPLETE is
# True only when the cache holds a full load from the store — writes
# during a read outage add docs to a partial cache without setting
# it, so the next successful load replaces the partial view.
_TOPICS_CACHE = None
_TOPICS_CACHE_COMPLETE = False
# In-process lifetime-stats cache — see _read_stats(). Same pattern.
_STATS_CACHE = None
_STATS_CACHE_COMPLETE = False

# Load-failure state (selflearn3.1 — same outage as the queue, see
# app/learn.py): a failed Firestore load must never be cached as
# "empty", and ensure_seeded() must never overwrite existing topic
# docs when it cannot see them. Failed loads retry at most once a
# minute; health reports the outage.
_TOPICS_LOAD_FAILED = False
_TOPICS_LOAD_LAST_TRY = 0.0
_STATS_LOAD_FAILED = False
_STATS_LOAD_LAST_TRY = 0.0


def topics_load_failed() -> bool:
    """True when the last Firestore topics/stats load failed."""
    return bool(_TOPICS_LOAD_FAILED or _STATS_LOAD_FAILED)


def _read_topics() -> dict:
    """All topic docs as {topic_id: doc}. Firestore or memory.

    READ-QUOTA CACHE (owner order 2026-12-20 ~07:52 PKT, real-time
    sync; root cause found live 20 Dec 2026 ~08:05 PKT): every call
    used to stream the whole `self_learn_topics` collection, so the
    worker tick (up to 5 next_question calls) + every /v1/health
    check burned the 50k/day free Firestore read quota — then every
    read 429-ed and the curriculum read as empty even though the
    startup seed had written all 76 topics successfully (server log:
    "self_learn_startup topics=76 added=76"). The topics now load
    ONCE per process into this cache; _write_topic keeps it correct
    (write-through). Steady-state Firestore reads drop to ~zero, so
    the quota lasts and a read outage no longer blinds the learner.
    A restart reloads from the durable store and ensure_seeded()
    reconciles the seed (idempotent upserts). Single process, single
    writer path (_write_topic) — the cache cannot go stale.
    """
    global _TOPICS_CACHE, _TOPICS_CACHE_COMPLETE
    global _TOPICS_LOAD_FAILED, _TOPICS_LOAD_LAST_TRY
    if _TOPICS_CACHE is not None and _TOPICS_CACHE_COMPLETE:
        return dict(_TOPICS_CACHE)
    if _TOPICS_LOAD_FAILED:
        if time.monotonic() - _TOPICS_LOAD_LAST_TRY < 60:
            return dict(_TOPICS_CACHE or {})
        _TOPICS_LOAD_LAST_TRY = time.monotonic()
    else:
        _TOPICS_LOAD_LAST_TRY = time.monotonic()
    if _use_firestore():
        try:
            firestore_client.clear_read_error()
            docs = firestore_client.collection_docs(_TOPICS_COLLECTION)
        except Exception:
            docs = []
        if firestore_client.read_error() is not None:
            # Unreadable, not empty: keep whatever partial view the
            # container wrote itself, and never let ensure_seeded()
            # treat this as "no topics exist".
            _TOPICS_LOAD_FAILED = True
            return dict(_TOPICS_CACHE or {})
        _TOPICS_LOAD_FAILED = False
        out = {}
        for doc in docs:
            if not isinstance(doc, dict):
                continue
            tid = doc.get("topic_id") or _topic_doc_id(
                doc.get("topic") or "")
            if not tid or not (doc.get("topic") or "").strip():
                continue
            merged = _blank_topic(doc.get("topic") or "",
                                  doc.get("category") or "general",
                                  doc.get("questions") or [])
            merged.update({k: v for k, v in doc.items()
                           if k in ("status", "next_idx", "learned",
                                    "skipped", "last_learned_at",
                                    "created_at", "generated")})
            merged["topic_id"] = tid
            out[tid] = merged
        _TOPICS_CACHE = out
        _TOPICS_CACHE_COMPLETE = True
        return dict(out)
    global _MEM_TOPICS
    if _MEM_TOPICS is None:
        # Unseeded: return empty, never auto-seed here — seeding
        # is ensure_seeded()'s job (startup + tests call it
        # explicitly), so its "added" count stays honest.
        _MEM_TOPICS = {}
    _TOPICS_CACHE = dict(_MEM_TOPICS)
    _TOPICS_CACHE_COMPLETE = True
    return dict(_TOPICS_CACHE)


def _write_topic(doc: dict) -> bool:
    """Upsert one topic doc. Never raises. On a successful store
    write, also updates the in-process cache (see _read_topics)."""
    global _TOPICS_CACHE
    try:
        if _use_firestore():
            ok = bool(firestore_client.doc_set(
                _TOPICS_COLLECTION, doc["topic_id"], dict(doc)))
        else:
            global _MEM_TOPICS
            if _MEM_TOPICS is None:
                _MEM_TOPICS = {}
            _MEM_TOPICS[doc["topic_id"]] = dict(doc)
            ok = True
    except Exception:
        ok = False
    if ok:
        if _TOPICS_CACHE is None:
            _TOPICS_CACHE = {}
        _TOPICS_CACHE[doc["topic_id"]] = dict(doc)
    return ok


def ensure_seeded() -> dict:
    """Upsert seed topics missing from the store. New topics only —
    never resets progress on existing ones. Returns
    {"total": n, "added": n}. Never raises.

    (selflearn3.1): when the topics load FAILED, the store is
    unreadable, not empty — seeding then would OVERWRITE every
    existing topic doc with a fresh pending one (the 08:39 20 Dec
    restart reset 35 done topics to 0). So a failed load skips
    seeding entirely until the load succeeds."""
    global _SEEDED
    try:
        seed = load_seed_topics()
        existing = _read_topics()
        if _TOPICS_LOAD_FAILED:
            return {"total": len(seed), "added": 0,
                    "reason": "load_failed"}
        added = 0
        for item in seed:
            tid = _topic_doc_id(item["topic"])
            if tid in existing:
                continue
            if _write_topic(_blank_topic(item["topic"], item["category"],
                                         item["questions"])):
                added += 1
        _SEEDED = True
        return {"total": len(seed), "added": added}
    except Exception:
        return {"total": 0, "added": 0}


def topics_state() -> list:
    """Every topic with progress, sorted by topic name."""
    try:
        docs = list(_read_topics().values())
        docs.sort(key=lambda d: (d.get("topic") or "").lower())
        return docs
    except Exception:
        return []


def _read_stats() -> dict:
    """Lifetime counters (durable). Firestore doc, else memory.
    Cached in-process (see _read_topics): the health endpoint reads
    these on every check, and a Firestore read outage must not zero
    them — the counters this container wrote stay visible."""
    global _STATS_CACHE, _STATS_CACHE_COMPLETE
    global _STATS_LOAD_FAILED, _STATS_LOAD_LAST_TRY
    if _STATS_CACHE is not None and _STATS_CACHE_COMPLETE:
        return dict(_STATS_CACHE)
    base = {"questions_learned": 0, "topics_done": 0,
            "last_topic": None, "last_learned_at": None}
    try:
        if _use_firestore():
            if _STATS_LOAD_FAILED:
                if time.monotonic() - _STATS_LOAD_LAST_TRY < 60:
                    return dict(_STATS_CACHE) if _STATS_CACHE else dict(base)
                _STATS_LOAD_LAST_TRY = time.monotonic()
            else:
                _STATS_LOAD_LAST_TRY = time.monotonic()
            firestore_client.clear_read_error()
            doc = firestore_client.doc_get(_STATS_COLLECTION, _STATS_DOC)
            if firestore_client.read_error() is not None:
                # Unreadable, not empty: keep the partial view this
                # container wrote itself — never zero the counters.
                _STATS_LOAD_FAILED = True
                return dict(_STATS_CACHE) if _STATS_CACHE else dict(base)
            _STATS_LOAD_FAILED = False
            if isinstance(doc, dict):
                for key in base:
                    if doc.get(key) is not None:
                        base[key] = doc[key]
        else:
            base = dict(_MEM_STATS)
    except Exception:
        pass
    _STATS_CACHE = base
    _STATS_CACHE_COMPLETE = True
    return dict(base)


def _write_stats(patch: dict) -> None:
    """Merge lifetime counters. Never raises. Updates the
    in-process cache as well as the durable store, so the counters
    stay visible even while Firestore reads are down."""
    global _STATS_CACHE
    try:
        if _use_firestore():
            firestore_client.doc_set(_STATS_COLLECTION, _STATS_DOC,
                                     dict(patch))
        else:
            _MEM_STATS.update(patch)
    except Exception:
        pass
    if _STATS_CACHE is None:
        _STATS_CACHE = {"questions_learned": 0, "topics_done": 0,
                        "last_topic": None, "last_learned_at": None}
    _STATS_CACHE.update(patch)


def next_question(skip_norms=None) -> tuple:
    """Next (topic doc, question) to learn: first pending topic
    (alphabetical, deterministic), first unlearned question.
    `skip_norms` are questions already queued this tick — pick a
    different topic instead of queueing the same question twice.
    Returns (None, None) when the curriculum is done. Never raises.
    """
    try:
        skip = set(skip_norms or ())
        for doc in topics_state():
            if doc.get("status") == "done":
                continue
            questions = doc.get("questions") or []
            idx = int(doc.get("next_idx") or 0)
            if idx >= len(questions):
                continue
            question = (questions[idx] or "").strip()
            if not question:
                continue
            norm = " ".join(question.split()).lower()
            if norm in skip:
                continue
            return doc, question
        # SEED-FILE FALLBACK (see _FILE_TOPICS): the Firestore
        # topics load failed, so the real curriculum is empty — serve
        # the repo seed file with in-memory progress instead of
        # returning nothing and stalling the worker for the whole
        # outage. Topics already present in the real docs are never
        # served from the file (their progress lives in Firestore).
        if _in_file_fallback():
            real_ids = {d.get("topic_id") for d in topics_state()}
            for item in _file_topics():
                tid = item.get("topic_id") or ""
                if tid in real_ids:
                    continue
                questions = item.get("questions") or []
                idx = int(_FILE_NEXT.get(tid) or 0)
                if idx >= len(questions):
                    continue
                question = (questions[idx] or "").strip()
                if not question:
                    continue
                norm = " ".join(question.split()).lower()
                if norm in skip:
                    continue
                doc = {"topic_id": tid, "topic": item.get("topic"),
                       "category": item.get("category") or "general",
                       "questions": list(questions), "next_idx": idx,
                       "status": "pending"}
                return doc, question
        return None, None
    except Exception:
        return None, None


def queue_next_questions(batch: int) -> list:
    """Queue up to `batch` self-learn questions — only the room the
    user queue leaves (batch minus pending user questions), so user
    questions always get priority. Each question goes through
    learn.queue_question, so ALL guards apply (identity, casual,
    hacking, text safety, redaction, dedup). Returns the queued
    items [{"topic_id", "question", "norm"}] for advance().
    Never raises."""
    queued = []
    try:
        batch = max(0, int(batch or 0))
        if batch <= 0:
            return queued
        try:
            pending_user = sum(
                1 for r in learn_mod.read_queue()
                if r.get("status") == "pending_review")
        except Exception:
            pending_user = 0
        room = max(0, batch - pending_user)
        if room <= 0:
            return queued
        picked = set()
        for _ in range(room):
            doc, question = next_question(skip_norms=picked)
            if doc is None or not question:
                break
            norm = " ".join(question.split()).lower()
            picked.add(norm)
            try:
                learn_mod.queue_question("server", question, "en")
            except Exception:
                pass
            queued.append({"topic_id": doc.get("topic_id"),
                           "question": question, "norm": norm})
        return queued
    except Exception:
        return queued


def _advance_topic(doc: dict, learned: bool) -> None:
    """Move a topic past its current question. A learned question
    counts toward the lifetime stats; a skipped/failed one is
    passed over so the worker never burns quota retrying it.
    When the last question is passed, the topic is done."""
    try:
        questions = doc.get("questions") or []
        idx = int(doc.get("next_idx") or 0) + 1
        doc["next_idx"] = idx
        if learned:
            doc["learned"] = int(doc.get("learned") or 0) + 1
            doc["last_learned_at"] = _now()
        else:
            doc["skipped"] = int(doc.get("skipped") or 0) + 1
        done_now = False
        if idx >= len(questions):
            if doc.get("status") != "done":
                done_now = True
            doc["status"] = "done"
        _write_topic(doc)
        if learned:
            stats = _read_stats()
            patch = {
                "questions_learned":
                    int(stats.get("questions_learned") or 0) + 1,
                "last_topic": doc.get("topic"),
                "last_learned_at": doc.get("last_learned_at"),
            }
            if done_now:
                patch["topics_done"] = \
                    int(stats.get("topics_done") or 0) + 1
            _write_stats(patch)
        elif done_now:
            stats = _read_stats()
            _write_stats({"topics_done":
                          int(stats.get("topics_done") or 0) + 1})
    except Exception:
        pass


def advance(queued: list) -> dict:
    """After process_pending: advance each queued topic by the
    outcome of its question. learned -> next question, counted.
    skipped_* / failed_gave_up / no record (refused at queue time)
    -> pass the question over, never retry it. pending_review /
    approved -> leave it for the next tick. Returns
    {"advanced": n, "learned": n}. Never raises."""
    out = {"advanced": 0, "learned": 0}
    try:
        if not queued:
            return out
        try:
            by_norm = {}
            for rec in learn_mod.read_queue():
                norm = rec.get("question_norm")
                if norm is None:
                    norm = " ".join(
                        str(rec.get("question") or "").split()).lower()
                by_norm[norm] = rec.get("status")
        except Exception:
            by_norm = {}
        docs = _read_topics()
        for item in queued:
            status = by_norm.get(item.get("norm") or "")
            doc = docs.get(item.get("topic_id") or "")
            if not doc:
                # SEED-FILE FALLBACK (see _FILE_TOPICS): no real
                # topic doc while the Firestore load fails — advance
                # the in-memory file progress instead of dropping
                # the outcome (dropping it would re-queue the same
                # question on every tick for the whole outage).
                if _in_file_fallback():
                    _advance_file_topic(item.get("topic_id") or "",
                                      status)
                    if status == "learned":
                        out["advanced"] += 1
                        out["learned"] += 1
                    elif status in ("skipped_identity",
                                    "skipped_casual",
                                    "skipped_time_sensitive",
                                    "failed_gave_up", None):
                        out["advanced"] += 1
                continue
            if status == "learned":
                _advance_topic(doc, learned=True)
                out["advanced"] += 1
                out["learned"] += 1
            elif status in ("skipped_identity", "skipped_casual",
                            "skipped_time_sensitive", "failed_gave_up",
                            None):
                # No record at all (refused at queue time) counts
                # as a pass-over too — the topic must never stall
                # the worker on a question it cannot learn.
                _advance_topic(doc, learned=False)
                out["advanced"] += 1
            # pending_review / approved: still in flight, leave it.
        return out
    except Exception:
        return out


def add_topic(topic: str, category=None, questions=None,
              generated: bool = False) -> dict:
    """Manual training path: add one topic now. Validates, upserts,
    and queues its first question for the next tick. `generated`
    marks a topic the learner derived itself (see
    expand_from_evidence) — same guards, same verification, only
    the origin differs. Returns {"ok", "topic", "queued", "reason"}.
    Never raises."""
    try:
        topic = (topic or "").strip()
        if len(topic) < 2:
            return {"ok": False, "topic": topic, "queued": False,
                    "reason": "topic_too_short"}
        if questions is None:
            questions = ["What is %s?" % topic]
        cleaned = []
        for q in questions:
            q = str(q or "").strip()
            if q and q not in cleaned:
                cleaned.append(q)
        cleaned = cleaned[:_MAX_QUESTIONS_PER_TOPIC]
        if not cleaned:
            return {"ok": False, "topic": topic, "queued": False,
                    "reason": "no_questions"}
        tid = _topic_doc_id(topic)
        existing = _read_topics().get(tid)
        if existing is not None:
            return {"ok": False, "topic": topic, "queued": False,
                    "reason": "already_exists",
                    "status": existing.get("status")}
        doc = _blank_topic(topic, category, cleaned,
                           generated=generated)
        if not _write_topic(doc):
            return {"ok": False, "topic": topic, "queued": False,
                    "reason": "store_unavailable"}
        queued = False
        try:
            rec = learn_mod.queue_question("server", cleaned[0], "en")
            queued = rec.get("status") in ("pending_review", "learned",
                                           "approved")
        except Exception:
            pass
        return {"ok": True, "topic": topic, "queued": queued,
                "reason": None, "status": "pending"}
    except Exception:
        return {"ok": False, "topic": (topic or ""), "queued": False,
                "reason": "error"}


# TOPIC EXPANSION (selflearn3, owner order 2026-12-20 ~08:15 PKT:
# "auto-learner ko aur advanced banao"): the 76-topic curriculum is
# finite — at the live pace it empties in days, and the learner must
# never stop. After each verified learn, the learner grows its own
# frontier from the research evidence: definitional sentences name
# related entities ("Oliver Twist is a novel by Charles Dickens"),
# and each new entity becomes a topic of its own. Generated topics
# go through the SAME queue guards and verification as curated ones
# (identity/casual/time-sensitive refusals, >= 2 domains, relevance
# + verbatim gates) — a junk entity fails verification and parks,
# it never reaches the KB. Caps keep the frontier bounded: at most
# 2 new topics per learn, at most 200 generated topics pending.
_EXPAND_PER_LEARN = 3
_GENERATED_MAX_PENDING = 200
_PERSON_ROLES = (
    "writer", "author", "novelist", "poet", "king", "queen",
    "president", "scientist", "artist", "composer", "leader",
    "founder", "philosopher", "emperor", "general", "singer",
    "actor", "politician", "inventor", "scholar", "painter",
    "physicist", "mathematician", "playwright", "historian",
)
_DEFINITIONAL_RE = re.compile(
    r"^\s*([A-Z][\w'’\-]+(?: [A-Z][\w'’\-]+){0,2})"
    r"\s+(?:is|was|are|were)\s+(.*)$")
_SENTENCE_START_STOP = frozenset({
    "the", "this", "that", "it", "he", "she", "they", "we", "you",
    "in", "on", "at", "for", "with", "and", "but", "when", "where",
    "there", "here", "his", "her", "their", "its", "an", "a",
    "one", "two", "also", "after", "before", "during", "between",
    # Question words (selflearn3.1): a sentence that IS a question
    # ("What is electricity?") is not a definitional subject — the
    # live learner made a junk topic "What" ("What is What?") from
    # one. Same for who/when/where/which/why/how.
    "what", "who", "when", "where", "which", "why", "how",
})


def _extract_entities(evidence: str) -> list:
    """Entities named as the subject of a definitional sentence in
    the evidence — [(entity, sentence)] in first-seen order.
    Evidence is debris-stripped first, so a video title never
    becomes a topic. Only sentence-leading Capitalized names count
    (Wikipedia-lead style: "Oliver Twist is a novel by ..."), and
    sentence-start stopwords ("The", "This", "It", "He") are
    dropped — they are positions, not names."""
    out = []
    seen = set()
    try:
        clean = learn_mod.strip_video_debris(evidence or "")
        for sent in re.split(r"(?<=[.!?])\s+", clean):
            sent = sent.strip()
            if len(sent) < 12:
                continue
            m = _DEFINITIONAL_RE.match(sent)
            if not m:
                continue
            entity = " ".join(m.group(1).split())
            if len(entity) < 2 or len(entity) > 60:
                continue
            first = entity.split()[0].lower()
            if first in _SENTENCE_START_STOP:
                continue
            if entity.lower() in seen:
                continue
            seen.add(entity.lower())
            out.append((entity, sent))
    except Exception:
        return out
    return out


def _question_for_entity(entity: str, sentence: str) -> str:
    """The definitional question for a new entity: "Who was X?"
    when the sentence names a person role, else "What is X?"."""
    low = (sentence or "").lower()
    if any(role in low for role in _PERSON_ROLES):
        return "Who was %s?" % entity
    return "What is %s?" % entity


def _generated_pending_count() -> int:
    try:
        return sum(1 for d in topics_state()
                   if d.get("generated") and d.get("status") != "done")
    except Exception:
        return 0


def _is_known_entity(entity: str, question: str) -> bool:
    """True when the entity is already covered: an existing topic,
    an already-queued/learned question, or a KB trigger (the fact
    is already answerable — learning it again adds nothing)."""
    try:
        name = (entity or "").strip().lower()
        qnorm = " ".join((question or "").split()).lower()
        for doc in _read_topics().values():
            if (doc.get("topic") or "").strip().lower() == name:
                return True
        for rec in learn_mod.read_queue():
            norm = (rec.get("question_norm") or "").strip().lower()
            if norm and norm == qnorm:
                return True
        try:
            from . import kb as _kb
            triggers = {(e.get("trigger") or "").strip().lower()
                        for e in _kb.load_kb()}
            if name in triggers or qnorm in triggers:
                return True
        except Exception:
            pass
    except Exception:
        pass
    return False


def expand_from_evidence(evidence: str, question: str) -> dict:
    """Grow the learner's frontier from one verified learn's
    research evidence: definitional sentences name related
    entities, each becomes a new (generated) topic in the source
    topic's category, queued through the same guards as curated
    topics. Returns {"added": n, "skipped": n}. Never raises."""
    out = {"added": 0, "skipped": 0}
    try:
        if not (evidence or "").strip() or not (question or "").strip():
            return out
        if _generated_pending_count() >= _GENERATED_MAX_PENDING:
            out["reason"] = "frontier_full"
            return out
        qnorm = " ".join(question.split()).lower()
        category = "general"
        source_topic = ""
        for doc in _read_topics().values():
            if any(" ".join(q.split()).lower() == qnorm
                   for q in doc.get("questions") or []):
                category = doc.get("category") or "general"
                source_topic = (doc.get("topic") or "").strip()
                break
        for entity, sentence in _extract_entities(evidence):
            if out["added"] >= _EXPAND_PER_LEARN:
                break
            if entity.lower() == source_topic.lower():
                out["skipped"] += 1
                continue
            q = _question_for_entity(entity, sentence)
            if _is_known_entity(entity, q):
                out["skipped"] += 1
                continue
            res = add_topic(entity, category, [q], generated=True)
            if res.get("ok"):
                out["added"] += 1
            else:
                out["skipped"] += 1
        return out
    except Exception:
        return out


def stats() -> dict:
    """Health-visible progress: curriculum size, done/pending,
    lifetime learns (durable across restarts). Never raises."""
    try:
        docs = topics_state()
        total = len(docs)
        done = sum(1 for d in docs if d.get("status") == "done")
        # SEED-FILE FALLBACK (see _FILE_TOPICS): while the Firestore
        # load fails, the file curriculum counts here too, so health
        # shows the work the fallback is actually doing instead of
        # an empty curriculum.
        file_fallback = False
        if _TOPICS_LOAD_FAILED:
            file_fallback = True
            real_ids = {d.get("topic_id") for d in docs}
            for item in _file_topics():
                tid = item.get("topic_id") or ""
                if tid in real_ids:
                    continue
                total += 1
                if int(_FILE_NEXT.get(tid) or 0) >= len(
                        item.get("questions") or []):
                    done += 1
        lifetime = _read_stats()
        generated_total = sum(1 for d in docs if d.get("generated"))
        generated_pending = sum(
            1 for d in docs
            if d.get("generated") and d.get("status") != "done")
        return {"enabled": True, "topics_total": total,
                "topics_pending": total - done, "topics_done": done,
                "questions_learned":
                    int(lifetime.get("questions_learned") or 0),
                "topics_done_total":
                    int(lifetime.get("topics_done") or 0),
                "last_topic": lifetime.get("last_topic"),
                "last_learned_at": lifetime.get("last_learned_at"),
                "generated_total": generated_total,
                "generated_pending": generated_pending,
                "load_failed": bool(
                    _TOPICS_LOAD_FAILED or _STATS_LOAD_FAILED),
                "file_fallback": bool(file_fallback),
                "seed_version": 1,
                "store": "firestore" if _use_firestore() else "memory"}
    except Exception:
        return {"enabled": True, "topics_total": 0, "topics_pending": 0,
                "topics_done": 0, "questions_learned": 0,
                "topics_done_total": 0, "last_topic": None,
                "last_learned_at": None, "generated_total": 0,
                "generated_pending": 0, "load_failed": False,
                "file_fallback": False,
                "seed_version": 1}


def reset_state() -> None:
    """Test-only: drop the in-memory fallback state + both caches."""
    global _MEM_TOPICS, _MEM_STATS, _SEEDED, _TOPICS_CACHE, _STATS_CACHE
    global _TOPICS_CACHE_COMPLETE, _STATS_CACHE_COMPLETE
    global _TOPICS_LOAD_FAILED, _TOPICS_LOAD_LAST_TRY
    global _STATS_LOAD_FAILED, _STATS_LOAD_LAST_TRY
    global _FILE_TOPICS, _FILE_NEXT
    _FILE_TOPICS = None
    _FILE_NEXT = {}
    _MEM_TOPICS = None
    _MEM_STATS = {"questions_learned": 0, "topics_done": 0,
                  "last_topic": None, "last_learned_at": None}
    _SEEDED = False
    _TOPICS_CACHE = None
    _TOPICS_CACHE_COMPLETE = False
    _STATS_CACHE = None
    _STATS_CACHE_COMPLETE = False
    _TOPICS_LOAD_FAILED = False
    _TOPICS_LOAD_LAST_TRY = 0.0
    _STATS_LOAD_FAILED = False
    _STATS_LOAD_LAST_TRY = 0.0
