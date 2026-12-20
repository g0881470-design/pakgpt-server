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
POST /v1/learn/topic endpoint are the only sources. A topic whose
question fails verification 3 times parks as failed_gave_up (the
worker stops burning free search quota on it) and the topic moves
on — never a retry loop.

STORAGE: Firestore collection `self_learn_topics` (doc id = sha1 of
the topic, lowercased) when connected; in-memory round-robin
fallback when Firestore is off (local tests + disk mode — progress
then lives only in the process). Lifetime stats live in Firestore
doc `config/self_learn_stats` so /v1/health shows lifetime numbers
even after a restart (the old in-memory-only counters reset to 0 on
every redeploy and hid the wipe).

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


def _seed_path() -> str:
    return os.path.join(config.BASE_DIR, "data", _SEED_FILENAME)


def _topic_doc_id(topic: str) -> str:
    return hashlib.sha1((topic or "").strip().lower().encode("utf-8")
                        ).hexdigest()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _blank_topic(topic: str, category: str, questions: list) -> dict:
    return {"topic_id": _topic_doc_id(topic), "topic": topic.strip(),
            "category": (category or "general").strip() or "general",
            "questions": list(questions), "status": "pending",
            "next_idx": 0, "learned": 0, "skipped": 0,
            "last_learned_at": None, "created_at": _now()}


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


def _use_firestore() -> bool:
    try:
        return firestore_client.available()
    except Exception:
        return False


def _read_topics() -> dict:
    """All topic docs as {topic_id: doc}. Firestore or memory."""
    if _use_firestore():
        try:
            docs = firestore_client.collection_docs(_TOPICS_COLLECTION)
        except Exception:
            docs = []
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
                                    "created_at")})
            merged["topic_id"] = tid
            out[tid] = merged
        return out
    global _MEM_TOPICS
    if _MEM_TOPICS is None:
        # Unseeded: return empty, never auto-seed here — seeding
        # is ensure_seeded()'s job (startup + tests call it
        # explicitly), so its "added" count stays honest.
        return {}
    return dict(_MEM_TOPICS)


def _write_topic(doc: dict) -> bool:
    """Upsert one topic doc. Never raises."""
    try:
        if _use_firestore():
            return bool(firestore_client.doc_set(
                _TOPICS_COLLECTION, doc["topic_id"], dict(doc)))
        global _MEM_TOPICS
        if _MEM_TOPICS is None:
            _MEM_TOPICS = {}
        _MEM_TOPICS[doc["topic_id"]] = dict(doc)
        return True
    except Exception:
        return False


def ensure_seeded() -> dict:
    """Upsert seed topics missing from the store. New topics only —
    never resets progress on existing ones. Returns
    {"total": n, "added": n}. Never raises."""
    global _SEEDED
    try:
        seed = load_seed_topics()
        existing = _read_topics()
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
    """Lifetime counters (durable). Firestore doc, else memory."""
    base = {"questions_learned": 0, "topics_done": 0,
            "last_topic": None, "last_learned_at": None}
    try:
        if _use_firestore():
            doc = firestore_client.doc_get(_STATS_COLLECTION, _STATS_DOC)
            if isinstance(doc, dict):
                for key in base:
                    if doc.get(key) is not None:
                        base[key] = doc[key]
            return base
        return dict(_MEM_STATS)
    except Exception:
        return base


def _write_stats(patch: dict) -> None:
    """Merge lifetime counters. Never raises."""
    try:
        if _use_firestore():
            firestore_client.doc_set(_STATS_COLLECTION, _STATS_DOC,
                                     dict(patch))
            return
        _MEM_STATS.update(patch)
    except Exception:
        pass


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
            doc = docs.get(item.get("topic_id") or "")
            if not doc:
                continue
            status = by_norm.get(item.get("norm") or "")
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


def add_topic(topic: str, category=None, questions=None) -> dict:
    """Manual training path: add one topic now. Validates, upserts,
    and queues its first question for the next tick. Returns
    {"ok", "topic", "queued", "reason"}. Never raises."""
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
        doc = _blank_topic(topic, category, cleaned)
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


def stats() -> dict:
    """Health-visible progress: curriculum size, done/pending,
    lifetime learns (durable across restarts). Never raises."""
    try:
        docs = topics_state()
        total = len(docs)
        done = sum(1 for d in docs if d.get("status") == "done")
        lifetime = _read_stats()
        return {"enabled": True, "topics_total": total,
                "topics_pending": total - done, "topics_done": done,
                "questions_learned":
                    int(lifetime.get("questions_learned") or 0),
                "topics_done_total":
                    int(lifetime.get("topics_done") or 0),
                "last_topic": lifetime.get("last_topic"),
                "last_learned_at": lifetime.get("last_learned_at"),
                "seed_version": 1}
    except Exception:
        return {"enabled": True, "topics_total": 0, "topics_pending": 0,
                "topics_done": 0, "questions_learned": 0,
                "topics_done_total": 0, "last_topic": None,
                "last_learned_at": None, "seed_version": 1}


def reset_state() -> None:
    """Test-only: drop the in-memory fallback state."""
    global _MEM_TOPICS, _MEM_STATS, _SEEDED
    _MEM_TOPICS = None
    _MEM_STATS = {"questions_learned": 0, "topics_done": 0,
                  "last_topic": None, "last_learned_at": None}
    _SEEDED = False
