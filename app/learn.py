"""Learning queue — PakGPT server (design §7.1, §7.3 POST /v1/learn).

An unknown question is QUEUED for research + admin approval — never
auto-written to the shared KB (poisoning risk; the owner's rule).

AUTO-LEARNING RULE (mandatory, ChatGPT follow-up audit 2026-12-13):
automatic learning does NOT mean saving every user statement into the
knowledge base without verification. A new fact enters the permanent
KB ONLY after verification — multi-source research, or admin approval
via this queue. This module ENFORCES that:
  - queue_question() stores status "pending_review" + verified False.
  - verify_and_promote() requires a verified answer AND >= 2 sources.
  - promote_to_kb() writes a learned entry ONLY after the worker
    verified it (research status "ok" + >= 2 distinct source domains
    + the answer composed strictly from the sources' evidence).
  - No user statement ever reaches the KB unverified.

OWNER ORDER 2026-12-16 ~08:02 PKT (the "achaar ya pakode" order):
noting a question is NOT enough — when the owner asks the SAME
question again, the REAL answer must come back, whatever the question
is. So the worker no longer stops at "approved, waiting for admin":
an approved record is PROMOTED into the live KB at once
(kb.add_learned_entry) so the re-ask answers in the same container,
and the durable copy goes to Firestore `kb` (when connected) so the
answer survives redeploys. The disk queue is only a fallback: it is
wiped on every Railway redeploy, and the harvest endpoint
(GET /v1/learn/export) lets the VM-side harvester commit learned
answers into the repo KB additions file between deploys.
S3 moves this to Firestore `auto_learn_queue` with the Admin Panel
approve/reject flow; the record shape is identical so the migration is
a storage swap, not a redesign.

Record: {"install_id", "question", "language", "queued_at",
          "status": "pending_review", "verified": false,
          "answer": null, "source": null,
          "redacted": bool, "question_norm": str,
          "learn_error": str | null, "attempts": int,
          "learned_at": str | null}
Status flow: pending_review -> approved -> learned. A record that
fails verification stays pending_review (up to 3 attempts, then
"failed_gave_up" — still visible for admin review). A time-sensitive
question (current leader, price, news) is "skipped_time_sensitive":
the KB must never learn a stale current fact.
No chat history is stored here — only the queued question.
"""
import hashlib
import json
import os
import re
import time

from . import config
from . import firestore_client
from . import identity as identity_mod
from . import redact as redact_mod
from . import safety as safety_mod
from . import text_safety as text_safety_mod

# Last failure reason, for /v1/health observability (metadata only —
# never a question's text in a log line the parent cannot see; the
# reason is a code like "agreement_single", not the question).
_LAST_ERROR = None

# FAST LANE stats (owner order 2026-12-20 ~16:25 PKT): how often
# the synchronous fast lane (learn.fast_learn) was attempted inside
# a /v1/answer turn, how often it learned + answered in that turn,
# and the last attempt's wall time in ms. Reported on /v1/health
# as fast_lane so the ~10s target is observable, not claimed.
_FAST_LANE_STATS = {"attempts": 0, "learned": 0, "missed": 0,
                    "last_ms": None}


def fast_lane_stats() -> dict:
    """Fast-lane counters for /v1/health (counts + timings only)."""
    return dict(_FAST_LANE_STATS)

# A question the worker gives up on after this many failed attempts
# (it stays visible in the queue for admin review; the worker stops
# burning free search quota on it every 30 minutes).
_MAX_ATTEMPTS = 3


def last_error():
    """Why the most recent learn-queue record failed (or None)."""
    return _LAST_ERROR

# Round 2 durability: the queue used to live only at
# config.LEARN_QUEUE_PATH (data/learn_queue.jsonl inside the repo) and
# was wiped on every Railway redeploy (the repo is re-cloned). Now:
#   - FIRESTORE (preferred): when firestore_client is available
#     (FIRESTORE_ENABLED=1 + service-account JSON in the host env),
#     the queue lives in Firestore collection `auto_learn_queue`
#     and learned answers go to Firestore `kb` — both survive
#     redeploys with no volume and no new service.
#   - DISK (fallback): LEARN_QUEUE_DIR env var points the queue at
#     a PERSISTENT directory (Railway Volume mounted at /data, or
#     any local dir); without the env var the default repo path is
#     used (same as before — the existing tests monkeypatch
#     config.LEARN_QUEUE_PATH and still pass, because queue_path()
#     reads it at call time). Disk records are ALSO harvested into
#     the repo KB additions file via GET /v1/learn/export, so a
#     learned answer survives the next deploy even on disk mode.
#   - queue_question() dedups by normalized question text, so a
#     repeated unknown question does not spam the queue.
_LEARN_QUEUE_FILENAME = "learn_queue.jsonl"


def _use_firestore() -> bool:
    """True when the durable Firestore queue is live."""
    try:
        return firestore_client.available()
    except Exception:
        return False


def queue_path() -> str:
    """Where the queue file lives (resolved on every call, so tests
    and env changes take effect without a restart)."""
    queue_dir = os.environ.get("LEARN_QUEUE_DIR")
    if queue_dir:
        return os.path.join(queue_dir, _LEARN_QUEUE_FILENAME)
    return config.LEARN_QUEUE_PATH


def queue_mode() -> str:
    """'firestore' — the queue is durable across redeploys.
    'disk' — the queue is a JSONL file on a persistent volume
    (or the repo default)."""
    return "firestore" if _use_firestore() else "disk"


# In-process queue cache — see read_queue(). None = not loaded yet.
_QUEUE_CACHE = None
# True only when the cache holds a COMPLETE load from the store.
# Writes during a read outage add records to a partial cache
# without setting this — the next successful load replaces the
# partial view (merging in any record whose durable write failed,
# so it is never silently dropped).
_QUEUE_CACHE_COMPLETE = False

# Load-failure state (selflearn3.1): when the Firestore read quota
# is spent, the first load returns [] — that empty result must NOT
# be cached as "the queue is empty" (the 08:39 20 Dec restart did
# exactly that and the worker re-learned from scratch). A failed
# load retries at most once a minute, and health reports it.
_QUEUE_LOAD_FAILED = False
_QUEUE_LOAD_LAST_TRY = 0.0


def queue_load_failed() -> bool:
    """True when the last Firestore queue load failed (read quota
    spent) — the live counts are a partial in-process view, not the
    durable state."""
    return bool(_QUEUE_LOAD_FAILED)


def read_queue() -> list[dict]:
    """All queued records (bad lines skipped). Firestore when
    available, else the disk JSONL file.

    READ-QUOTA CACHE (owner order 2026-12-20 ~07:52 PKT, real-time
    sync; root cause found live 20 Dec 2026 ~08:05 PKT): every
    read_queue() used to stream the whole Firestore collection, so
    the worker tick + every /v1/health check burned the 50k/day
    free read quota — then EVERY Firestore read started 429-ing
    (RESOURCE_EXHAUSTED, verified live via the REST API, even a
    single-doc GET), the worker went blind and the queue read as
    empty even though the writes had succeeded. The queue now loads
    ONCE per process into this cache, and every write goes through
    it (write-through): steady-state Firestore reads drop to ~zero,
    the quota lasts, and a read outage no longer blinds the worker
    — records it wrote itself stay visible in-process and keep being
    verified + promoted on schedule. Durability is unchanged: every
    write still goes to Firestore (or the disk file) first. A
    restart reloads from the durable store. Single process, single
    writer paths (_append_record / write_queue) — the cache cannot
    go stale. Callers get copies, so mutating a returned record
    never corrupts the cache.

    LOAD FAILURE (selflearn3.1): when the Firestore read quota is
    spent, the load fails — that empty result is NOT cached as
    "the queue is empty". The load retries at most once a minute
    until it succeeds, and the retry REPLACES the partial cache
    (merging in records whose durable write failed, so they are
    never silently dropped). The container self-heals when the
    quota resets, with no restart.
    """
    global _QUEUE_CACHE, _QUEUE_CACHE_COMPLETE
    global _QUEUE_LOAD_FAILED, _QUEUE_LOAD_LAST_TRY
    if _QUEUE_CACHE is not None and _QUEUE_CACHE_COMPLETE:
        return [dict(r) for r in _QUEUE_CACHE]
    if _QUEUE_LOAD_FAILED:
        # A failed load retries at most once a minute — a 429 storm
        # must not turn every health check into another read.
        if time.monotonic() - _QUEUE_LOAD_LAST_TRY < 60:
            return [dict(r) for r in (_QUEUE_CACHE or [])]
        _QUEUE_LOAD_LAST_TRY = time.monotonic()
    else:
        _QUEUE_LOAD_LAST_TRY = time.monotonic()
    if _use_firestore():
        firestore_client.clear_read_error()
        records = firestore_client.fetch_learn_queue()
        if firestore_client.read_error() is not None:
            # Unreadable, not empty: keep whatever partial view the
            # container wrote itself, and report it in health.
            _QUEUE_LOAD_FAILED = True
            return [dict(r) for r in (_QUEUE_CACHE or [])]
        _QUEUE_LOAD_FAILED = False
    else:
        path = queue_path()
        records = []
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        records.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        except FileNotFoundError:
            pass
    # Successful load: replace the cache, keeping any record the
    # container holds whose durable write failed (it is not in the
    # store yet — its failure is counted in health, and it must
    # stay visible until its write succeeds).
    fresh_norms = {(r.get("question_norm") or "").strip()
                   for r in records}
    kept = [dict(r) for r in (_QUEUE_CACHE or [])
            if (r.get("question_norm") or "").strip()
            and (r.get("question_norm") or "").strip()
            not in fresh_norms]
    _QUEUE_CACHE = [dict(r) for r in records] + kept
    _QUEUE_CACHE_COMPLETE = True
    return [dict(r) for r in _QUEUE_CACHE]


def reset_queue_cache() -> None:
    """Test-only: drop the in-process queue cache so the next
    read_queue() reloads from the durable store."""
    global _QUEUE_CACHE, _QUEUE_CACHE_COMPLETE
    global _QUEUE_LOAD_FAILED, _QUEUE_LOAD_LAST_TRY
    _QUEUE_CACHE = None
    _QUEUE_CACHE_COMPLETE = False
    _QUEUE_LOAD_FAILED = False
    _QUEUE_LOAD_LAST_TRY = 0.0


def write_queue(records: list[dict]) -> None:
    """Rewrite the queue with the given records. Firestore: upsert
    each record (doc id = sha1 of the normalised question). Disk:
    temp file + rename so a crash mid-write never corrupts the
    queue. Used by the auto-learner to persist approvals. Also
    refreshes the in-process queue cache (see read_queue)."""
    global _QUEUE_CACHE
    if _use_firestore():
        for rec in records:
            try:
                firestore_client.upsert_learn_record(rec)
            except Exception:
                pass
    else:
        path = queue_path()
        tmp = path + ".tmp"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    _QUEUE_CACHE = [dict(r) for r in records]


def _cache_put(record: dict) -> None:
    """Merge one record into the in-process queue cache (see
    read_queue) — replace by question_norm, else append. Never
    raises. Does NOT mark the cache complete: a cache built only
    from this container's writes is partial until a successful
    store load replaces it."""
    global _QUEUE_CACHE
    try:
        if _QUEUE_CACHE is None:
            _QUEUE_CACHE = []
        norm = (record.get("question_norm") or "").strip()
        for i, existing in enumerate(_QUEUE_CACHE):
            if norm and (existing.get("question_norm") or "") == norm:
                _QUEUE_CACHE[i] = dict(record)
                return
        _QUEUE_CACHE.append(dict(record))
    except Exception:
        pass


def write_records(records: list[dict]) -> list:
    """Persist ONLY the given records and return the ones whose
    durable write FAILED (after one retry each). Never raises.

    (selflearn3, 2026-12-20 ~08:20 PKT): write_queue() rewrote the
    WHOLE queue on every tick — O(queue) Firestore writes per tick,
    ~24k/day at batch 5, over the free 20k/day write quota — and
    swallowed every failure, so a learn that failed its record
    write vanished on the next restart with no trace (the 08:14
    Rushdie wipe). Per-record writes + a visible failure counter
    close both holes. A failed record is deliberately NOT put in
    the cache with its new state: the cache keeps the old
    (pending_review) state, so the next tick re-researches +
    re-promotes it (idempotent) instead of the loss going silent.
    Disk mode has no partial write — it rewrites the whole file
    (rare path; the counter covers a failure there too)."""
    global _QUEUE_WRITE_FAILURES
    failed = []
    if not records:
        return failed
    if _use_firestore():
        for rec in records:
            ok = False
            for attempt in range(2):
                try:
                    if firestore_client.upsert_learn_record(rec):
                        ok = True
                        break
                except Exception:
                    ok = False
                if attempt == 0:
                    time.sleep(1)
            if ok:
                _cache_put(rec)
            else:
                failed.append(rec)
    else:
        try:
            for rec in records:
                _cache_put(rec)
            write_queue(_QUEUE_CACHE)
        except Exception:
            failed = list(records)
    if failed:
        _QUEUE_WRITE_FAILURES += len(failed)
    return failed


def _append_record(record: dict) -> bool:
    """Persist one new record (Firestore upsert, else disk append).
    Also adds it to the in-process queue cache (see read_queue) —
    the cache is loaded first when cold, so an append never orphans
    records the durable store already holds. Returns True when the
    durable write succeeded. Never raises: a failed append is
    counted in queue_write_failures() so the loss is visible in
    /v1/health instead of killing the caller — the old raise made
    record_learned() return None AFTER the KB entry was already
    live in-process, so the fact was live until a restart, the
    record gone, and nothing said so. The record still enters the
    live cache on failure, so the worker gets its chance to learn
    it in this container's lifetime."""
    ok = False
    if _use_firestore():
        for attempt in range(2):
            try:
                if firestore_client.upsert_learn_record(record):
                    ok = True
                    break
            except Exception:
                ok = False
            if attempt == 0:
                time.sleep(1)
    else:
        try:
            path = queue_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            ok = True
        except Exception:
            ok = False
    if not ok:
        global _QUEUE_WRITE_FAILURES
        _QUEUE_WRITE_FAILURES += 1
    _cache_put(record)
    return ok


def _is_identity_question(question: str) -> bool:
    """True when the question is about PakGPT itself (who it is,
    who made it, how it was made, which tool was used, its
    mission, its company, its CEO, online status). The identity
    table already holds these answers — the learner must never
    research or learn them (POISONED FIRST LEARN, owner order
    2026-12-16 ~10:59 PKT)."""
    try:
        return (identity_mod.is_self_question(question)
                or identity_mod.detect(question) is not None)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# CASUAL CHAT — NEVER LEARNED (owner order 2026-12-16 ~14:42 PKT).
# Two casual small-talk turns were researched into TikTok/song dumps
# and LEARNED as verified facts: "Acha q nahii hy" -> "Nahii on
# TikTok | 87M Likes." and "Main bhii theek hoon" -> "Theek Hoon
# Main meri life par based hai." Small talk has no fact to learn:
# the web does not know how the user is doing, and a search result
# about a same-sounding song or creator is not an answer. A casual
# message is NEVER queued, NEVER learned, NEVER promoted and NEVER
# proposed to the SFT bank — it is answered from the warm
# conversational pools instead (router CASUAL_CONVERSATION).
# ---------------------------------------------------------------------------

# Whole-message small talk, in canonical form (fuzzy.canonicalize
# maps "q" -> "kya", "hy" -> "hai" and collapses doubled letters, so
# the raw "Acha q nahii hy" and the canonical "acha kya nahi hai"
# both hit).
_CASUAL_WHOLE = {
    # Well-being statements — "Main bhii theek hoon".
    "main bhi theek hoon", "main theek hoon", "mein theek hoon",
    "main theek hun", "main theek hon", "main bhi theek",
    "main theek", "i am fine", "i'm fine", "i am ok", "i'm ok",
    "i am good", "i'm good", "sab theek hai", "sab theek ha",
    "all good", "all fine",
    # "Okay, why not?" — a conversational response, never a fact.
    "acha kya nahi hai", "acha kya nahi", "acha kyun nahi",
    "acha kyun nahi hai", "ok why not", "why not",
    # Acknowledgements / closings / greetings.
    "acha", "acha ji", "ok", "okay", "theek hai", "theek ha",
    "shukriya", "thanks", "thank you", "kuch nahi",
    "kuch bhi nahi", "kuch nahi hai", "kuch bhi nahi hai",
    "bye", "allah hafiz", "khuda hafiz",
    "salam", "assalamualaikum", "assalam", "walaikum assalam",
    "hi", "hello", "hey",
}

# Short-message small-talk patterns (only applied to messages of
# <= 8 words, so a greeting opener on a real question — "Salam,
# diesel ka price kya hai?" — still reaches the fact).
_CASUAL_RE = re.compile(
    r"\b(kya haal hai|kaise ho|kaise hain|kaisa hai|kaisi ho|"
    r"how are you|how r u)\b"
    r"|\b(kya kar rahe ho|kya kar rahi ho|what are you doing)\b"
    r"|\b(theek hoon|theek hun|theek hon)\b"
    r"|\b(aur sunao|sunao)\b"
    r"|\b(mujhe nahi pata|mujhe nahi maloom|nahi pata|pata nahi)\b"
    r"|\b(acha kya nahi|acha kyun nahi|acha q nahi)\b",
    re.IGNORECASE)


def _is_casual_chat(text: str) -> bool:
    """True when the message is small talk with no fact to learn.

    Canonicalized first (spelling tolerance), an optional "bhai
    jan" / "bhai" tail stripped, then a whole-message match or a
    short-message pattern match. A genuine question never matches:
    "Aaj diesel ka price kya hai?" and "Who wrote The Name of the
    Rose?" both return False."""
    try:
        from . import fuzzy as _fuzzy
        canon = _fuzzy.canonicalize(text or "").lower()
    except Exception:
        canon = (text or "").lower()
    canon = " ".join(canon.split()).strip(" ?!.").strip()
    for tail in (" bhai jan", " bhai"):
        if canon.endswith(tail):
            canon = canon[:-len(tail)].strip()
            break
    if canon in _CASUAL_WHOLE:
        return True
    if len(canon.split()) <= 8 and _CASUAL_RE.search(canon):
        return True
    # fix/casual-chat-router (2026-12-20, owner order ~07:49 PKT):
    # the canonical casual definition is app/casual.py — a
    # meta-correction ("gaana nahi poocha"), teasing ("pagal hai
    # na tu") and a short casual fragment ("acha kitni baat") are
    # chat too, never a learnable fact and never a research
    # subject. Checked here so the research guard's
    # _is_casual_small_talk backstop and the learn queue both use
    # the SAME definition as the router (the 2026-12-20 failure was
    # exactly this detector missing all three while the router
    # missed them too). `canon` is already canonicalized, which is
    # what the classifier takes.
    try:
        from . import casual as _casual_mod
        if _casual_mod.is_casual_social(canon):
            return True
    except Exception:
        pass
    return False


# POISONED LEARNS (owner order 2026-12-16 ~14:42 PKT): the two
# casual-chat learns above were TikTok/song dumps served live as
# verified facts. They are denylisted by normalised question (the
# form stored in question_norm): they can never be learned again
# (kb.add_learned_entry refuses them) and purge_poison_denylist()
# removes them everywhere at startup. The canonical denylist lives
# in app/kb.py (POISON_DENYLIST) — the store is the enforcement
# point, so a harvested repo additions file can never re-serve them.
def purge_poison_denylist() -> dict:
    """Remove every denylisted poisoned learn everywhere (learn
    queue + live KB + SFT bank). Called at server startup so a
    redeploy deterministically purges poison even if the disk
    store survives it. Returns {"queue", "kb", "sft"} counts.
    Never raises."""
    removed = {"queue": 0, "kb": False, "sft": 0}
    try:
        from . import kb as _kb
        denylist = getattr(_kb, "POISON_DENYLIST", ())
        for q in denylist:
            res = remove_learned(q)
            removed["queue"] += int(res.get("removed_queue", 0) or 0)
            removed["kb"] = bool(removed["kb"]
                                 or res.get("removed_kb", False))
            removed["sft"] += int(res.get("removed_sft", 0) or 0)
    except Exception:
        pass
    return removed


def purge_debris_entries() -> dict:
    """Remove every live KB entry whose answer (any variant) carries
    video-title debris, and re-queue its question for a clean
    re-learn (selflearn4, 2026-12-20). The Rushdie learn of 20 Dec
    08:59 PKT put "Summary of Midnight's Children Way To Knowledge
    Auto-dubbed ..." into the live KB as the Roman Urdu variant,
    and the entry persisted because nothing ever re-checked a
    LEARNED answer. Called at server startup (next to
    purge_poison_denylist) so a redeploy deterministically purges
    debris even if the disk store survives it. The re-queued
    question goes through the SAME guards + the hardened debris
    strip, so it re-learns clean — a debris answer can never be
    re-promoted (verify_and_promote/promote_to_kb refuse it).
    Returns {"purged", "requeued"} counts. Never raises."""
    out = {"purged": 0, "requeued": 0}
    try:
        from . import kb as _kb
        entries = list(_kb.load_kb())
        for entry in entries:
            trigger = (entry.get("trigger") or "").strip()
            if not trigger:
                continue
            variants = [entry.get("answer") or "",
                        entry.get("answer_ur_latn") or "",
                        entry.get("answer_ur") or ""]
            if not any(_has_video_debris(v) for v in variants):
                continue
            lang = "ur-Latn" if (entry.get("answer_ur_latn")
                                 ) else "en"
            res = remove_learned(trigger)
            if not (res.get("removed_kb") or res.get("removed_queue")):
                continue
            out["purged"] += 1
            try:
                rec = queue_question("server", trigger, lang)
                if rec.get("status") in ("pending_review", "learned",
                                         "approved"):
                    out["requeued"] += 1
            except Exception:
                pass
    except Exception:
        pass
    return out


# Fast-path dump rejections (record_learned returns None and writes
# no record, so the queue scan in rejected_dump_count() cannot see
# them — this counter is the visible proof the guard fired).
_FAST_DUMP_REJECTS = 0

# Durable-write failures (owner order 2026-12-20 ~07:43 PKT): a
# verified learn whose Firestore `kb` write failed. The live KB
# still has it, but a restart would lose it — the 19->20 Dec wipe
# (kb_docs 5,216 -> 5,213, learned 5 -> 0) was exactly a silent
# write failure. promote_to_kb retries once; a failure that
# survives the retry lands here, visible on /v1/health as
# learn_kb_write_failures instead of vanishing silently.
_KB_WRITE_FAILURES = 0


def kb_write_failures() -> int:
    """Verified learns whose durable Firestore `kb` write failed
    after one retry (live KB still has them this container)."""
    return int(_KB_WRITE_FAILURES)


# Queue-write failures (selflearn3, 2026-12-20 ~08:20 PKT): a learn
# record whose durable queue write failed after retry. The 08:14
# Rushdie wipe was exactly this — the record was "learned" in the
# old container, its queue upsert failed silently (write_queue
# swallowed every per-record failure), and the restart had no
# record of it at all. A failure that survives the retry lands
# here, visible on /v1/health as learn_queue_write_failures.
_QUEUE_WRITE_FAILURES = 0


def queue_write_failures() -> int:
    """Learn records whose durable queue write failed after retry."""
    return int(_QUEUE_WRITE_FAILURES)


def _answer_is_verbatim_dump(answer: str, evidence_texts, sources=None) -> bool:
    """True when the answer is a verbatim DUMP of the evidence.

    This mirrors the live composer's rule (compose_teacher_answer):
    the LEAD sentence is exempt — completeness requires the claim /
    subject name, so a composed answer may reuse the lead evidence
    sentence word-for-word (the PROOF case: "The Shadow of the Wind
    is a 2001 novel by ... Carlos Ruiz Zafón."). A dump is a
    MULTI-sentence blob copied word-for-word: >= 2 answer sentences
    each with overlap >= 0.9 against some evidence sentence. The
    poisoned first learn was exactly that — several YouTube
    description sentences pasted verbatim. `evidence_texts` is a
    string, a list of strings, or a list of source dicts
    (snippet/content/title). `sources` is the research sources list
    (same dicts) — its titles feed the TITLE rule below.

    TITLE RULE (owner order 2026-12-16 ~14:42 PKT): a learned answer
    that IS a source title is a dump, not an answer — "Nahii on
    TikTok | 87M Likes." is a TikTok profile header, not a reply.
    The old hole: a SINGLE-sentence answer returned False before
    any check ran, so a one-sentence title sailed through as
    "verified" (learn_rejected_dump stayed 0). Similarity is
    Jaccard-style (|A∩B| / max(|A|,|B|)) so a long definition that
    merely CONTAINS a title's words (the Nobel case: the answer
    holds all 6 words of "Anne Carson Awarded the 2026 Nobel Prize
    in Literature" plus a dozen more) is NOT flagged — only an
    answer that IS essentially the title itself."""
    try:
        a = (answer or "").strip()
        if not a:
            return False
        texts = []
        titles = []
        if isinstance(evidence_texts, str):
            texts = [evidence_texts]
        elif isinstance(evidence_texts, (list, tuple)):
            for item in evidence_texts:
                if isinstance(item, str):
                    texts.append(item)
                elif isinstance(item, dict):
                    for key in ("snippet", "content", "evidence",
                                "title"):
                        val = item.get(key)
                        if isinstance(val, str) and val.strip():
                            texts.append(val)
                    t = item.get("title")
                    if isinstance(t, str) and t.strip():
                        titles.append(t)
        if sources:
            for src in sources:
                if isinstance(src, dict):
                    t = src.get("title")
                    if (isinstance(t, str) and t.strip()
                            and t not in titles):
                        titles.append(t)
        if not texts:
            return False
        # TITLE RULE — runs before the multi-sentence rule, so a
        # one-sentence title cannot slip through as "verified".
        a_words = _content_words(a)
        for title in titles:
            t_words = _content_words(title)
            if len(t_words) < 2 or len(a_words) < 2:
                continue
            sim = (len(a_words & t_words)
                   / max(len(a_words), len(t_words)))
            if sim >= 0.9:
                return True
        evidence_sents = []
        for text in texts:
            evidence_sents.extend(_clean_sentences(text))
        if not evidence_sents:
            return False
        sents = _clean_sentences(a)
        if len(sents) < 2:
            return False
        verbatim = 0
        for sent in sents:
            for ev in evidence_sents:
                if _verbatim_overlap(sent, ev) >= 0.9:
                    verbatim += 1
                    break
        return verbatim >= 2
    except Exception:
        return False


def queue_question(install_id: str, question: str, language: str) -> dict:
    # REDACT FIRST (K-1, MEM-FIX-12, parent decision 2026-12-14
    # ~16:23 PKT): a forbidden span is NEVER queued unredacted.
    # The redaction pass runs BEFORE the hacking check and BEFORE
    # the queue write, so no field, dedup key, log line or panel
    # view ever contains the raw span. The hacking check runs on
    # the REDACTED text (a credential inside a hacking question
    # cannot leak through the refusal record either). If redaction
    # fails, the write is DROPPED (fail closed) — never raw.
    # If nothing answerable is left after redaction (the question
    # WAS only a phone number), nothing is queued at all.
    try:
        redacted, was_redacted, _patterns = redact_mod.redact_question(
            question)
    except Exception:
        return {"install_id": install_id, "question": "",
                "language": language, "status": "dropped_scrub_error",
                "verified": False, "answer": None, "source": None,
                "redacted": False, "question_norm": ""}
    norm = " ".join(redacted.split()).lower()
    # HARD BAN — NO AI HACKER (owner's order 2026-12-13 ~21:43 PKT,
    # permanent): a hacking question is NEVER queued — it must not
    # reach the KB through the approval queue either. The caller
    # ignores the return value, so a refusal record is safe. The
    # refusal carries the REDACTED question, never the raw one.
    if safety_mod.is_hacking_request(redacted):
        return {"install_id": install_id, "question": redacted,
                "language": language, "status": "refused_hacking",
                "verified": False, "answer": None, "source": None,
                "redacted": was_redacted, "question_norm": norm}
    # TEXT SAFETY BACKSTOP (Deploy D: FC-115): a disallowed question
    # is NEVER queued — it must not reach the KB through the approval
    # queue either.
    if text_safety_mod.is_disallowed_text(redacted):
        return {"install_id": install_id, "question": redacted,
                "language": language, "status": "refused_text_safety",
                "verified": False, "answer": None, "source": None,
                "redacted": was_redacted, "question_norm": norm}
    if redact_mod.is_empty_after_scrub(redacted):
        return {"install_id": install_id, "question": redacted,
                "language": language,
                "status": "dropped_empty_after_scrub",
                "verified": False, "answer": None, "source": None,
                "redacted": was_redacted, "question_norm": norm}
    # IDENTITY — NEVER QUEUED (owner order 2026-12-16 ~10:59 PKT,
    # the POISONED FIRST LEARN): "Aapko bnaya kaisy gaya hy Bhai
    # Jan aur konsa tool use Kiya gya tha" (how were you made,
    # which tool was used) was queued, researched, and the worker
    # learned a verbatim YouTube dump about Google Gemini/music
    # videos — garbage that does not answer the question. The
    # identity table (app/identity.py) already holds the answer
    # (The Unknown Interactive made PakGPT, own engine): identity
    # and mission questions are NEVER queued, NEVER researched,
    # NEVER learned. Placed BEFORE dedup so an identity question
    # never returns a poisoned record that is already queued.
    if _is_identity_question(redacted):
        return {"install_id": install_id, "question": redacted,
                "language": language, "status": "refused_identity",
                "verified": False, "answer": None, "source": None,
                "redacted": was_redacted, "question_norm": norm}
    # CASUAL — NEVER QUEUED (owner order 2026-12-16 ~14:42 PKT):
    # "Acha q nahii hy" and "Main bhii theek hoon" were queued,
    # researched into TikTok/song dumps and LEARNED as verified
    # facts. Small talk has no fact to learn — the queue is for
    # questions with answers, never for how the user is doing.
    if _is_casual_chat(redacted):
        return {"install_id": install_id, "question": redacted,
                "language": language, "status": "refused_casual",
                "verified": False, "answer": None, "source": None,
                "redacted": was_redacted, "question_norm": norm}
    # CAPABILITY — NEVER QUEUED (fast lane 2026-12-20 ~16:25 PKT,
    # the "tum video edit kar sakte ho" regression): a capability
    # ask ("can you edit a video for me") is not a question with a
    # researchable fact — the chat path answers it from capability
    # knowledge. The research guard (research_guard.is_capability_ask)
    # already denies it for research; the queue must refuse it too,
    # or the fast lane would research it in the same turn and the
    # background worker would burn cap on it. A bare definition
    # ("video editing kya hai?") has no second-person opener, so
    # the detector leaves it alone and it still queues. Placed
    # BEFORE dedup, like the identity/casual refusals. A failed
    # import means "not a capability ask" — a genuine question is
    # never blocked.
    try:
        from . import research_guard as _guard_mod
        if _guard_mod.is_capability_ask(redacted):
            return {"install_id": install_id, "question": redacted,
                    "language": language,
                    "status": "refused_capability",
                    "verified": False, "answer": None, "source": None,
                    "redacted": was_redacted, "question_norm": norm}
    except Exception:
        pass
    # Dedup: the same REDACTED question (case/space-insensitive)
    # is already queued — return the existing record instead of
    # appending a second copy. Two questions differing ONLY in the
    # redacted span share a question_norm and dedup to ONE entry.
    # Legacy records (written before K-1) carry no question_norm;
    # their norm is derived from the stored question, as before.
    for existing in read_queue():
        existing_norm = existing.get("question_norm")
        if existing_norm is None:
            existing_norm = " ".join(
                str(existing.get("question", "")).split()).lower()
        if existing_norm == norm:
            return existing
    record = {
        "install_id": install_id,
        "question": redacted,
        "language": language,
        "queued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "pending_review",
        "verified": False,
        "answer": None,
        "source": None,
        "redacted": was_redacted,
        "question_norm": norm,
        "learn_error": None,
        "attempts": 0,
        "learned_at": None,
    }
    _append_record(record)
    return record


def verify_and_promote(record: dict, verified_answer: str,
                       sources: list, evidence=None) -> dict:
    """Approve a queued question for the KB — ONLY with verification.

    Requires a non-empty verified answer AND >= 2 independent sources.
    Anything less raises ValueError: the record stays pending_review.
    The promotion marks the queue record approved; the KB write is
    done by promote_to_kb() (live KB at once + Firestore `kb` when
    connected) — never by writing kb.json from here, and never with
    an unverified answer.

    POISONED FIRST LEARN (owner order 2026-12-16 ~10:59 PKT):
    the learner's verification now applies the SAME verbatim-overlap
    guard as the live composer — when `evidence` is given (the
    research result's evidence text), ANY answer sentence that is a
    verbatim copy of an evidence sentence (overlap >= 0.9) raises
    ValueError("verbatim_dump"): a dump can never be promoted as
    "verified". An identity question also raises here — it must
    never reach promotion at all.
    """
    if not verified_answer or not verified_answer.strip():
        raise ValueError("promotion needs a verified answer")
    if not sources or len(sources) < 2:
        raise ValueError("promotion needs >= 2 independent sources")
    # VIDEO DEBRIS (selflearn4, 2026-12-20): the Rushdie learn
    # carried a YouTube-title fragment into the live KB as its
    # Roman Urdu variant. A verified answer carrying debris is
    # not verified — it fails here, never reaches the KB.
    if _has_video_debris(verified_answer):
        raise ValueError("video_debris")
    if _is_identity_question(record.get("question") or ""):
        raise ValueError("identity_question_never_learned")
    # PROMOTION GATE (learner feed 2026-12-18): the verified answer
    # must actually answer THIS question (subject coverage + a year
    # for date questions) — multi-source agreement verifies the
    # FACTS, never the relevance, and the feed proved it: a flue-gas
    # answer for "what gas do plants absorb" and a year-less Olympics
    # answer both passed every earlier check.
    _gate = _promotion_answer_ok(record.get("question") or "",
                                 verified_answer)
    if _gate is not None:
        raise ValueError(_gate)
    # CASUAL — NEVER PROMOTED (owner order 2026-12-16 ~14:42 PKT):
    # small talk researched into a TikTok/song dump must fail
    # verification here, never reach "approved".
    if _is_casual_chat(record.get("question") or ""):
        raise ValueError("casual_chat_never_learned")
    if evidence is not None and _answer_is_verbatim_dump(
            verified_answer, evidence, sources):
        raise ValueError("verbatim_dump")
    record = dict(record)
    record["status"] = "approved"
    record["verified"] = True
    record["answer"] = verified_answer
    record["source"] = sources
    return record


def record_learned(question: str, language: str, answer: str,
                   sources: list, origin: str = "live_research") -> dict | None:
    """Record a VERIFIED answer as learned, immediately (Deploy G
    learner boost, owner order 2026-12-16 ~10:00 PKT): the
    background queue only ever filled on dead-ends, so a model
    that answers most questions learned NOTHING — the queue stayed
    empty, the worker idle, kb_docs stuck. A verified researched
    answer is long-held memory the moment it is composed: it goes
    straight into the live KB (promote_to_kb) AND a "learned"
    queue record (so /v1/health learn_learned moves and the
    harvester can commit it into the repo additions file).

    The caller guarantees the answer is verified (multi-source,
    claim-in-evidence) and the question already passed the
    pipeline's safety gates before research ran. Dedups by
    normalised question: an already-learned question is returned
    unchanged, never duplicated. Never raises."""
    try:
        q = (question or "").strip()
        a = (answer or "").strip()
        if not q or not a:
            return None
        if not sources or len(sources) < 2:
            return None
        # IDENTITY — NEVER LEARNED (POISONED FIRST LEARN, owner
        # order 2026-12-16 ~10:59 PKT): the identity table holds
        # these answers; a researched answer to one is a dump by
        # construction.
        if _is_identity_question(q):
            return None
        # CASUAL — NEVER LEARNED (owner order 2026-12-16 ~14:42
        # PKT): "Acha q nahii hy" / "Main bhii theek hoon" were
        # promoted here as verified TikTok/song dumps. Small talk
        # has no fact to learn — refuse before any KB or SFT write.
        if _is_casual_chat(q):
            return None
        # VERBATIM GUARD — same threshold as the live composer:
        # when the sources carry snippet/content text, an answer
        # that copies a source sentence verbatim is a dump, never
        # "verified", and is dropped here. (When no snippet text
        # is present the check cannot run — the composed-answer
        # path already guarded it upstream.) A refused dump is
        # COUNTED (see _FAST_DUMP_REJECTS): the old code returned
        # None silently, so learn_rejected_dump stayed 0 while
        # dumps sailed through as "verified".
        if _answer_is_verbatim_dump(a, sources):
            global _FAST_DUMP_REJECTS
            _FAST_DUMP_REJECTS += 1
            return None
        # VIDEO DEBRIS (selflearn4): a live researched answer
        # carrying a YouTube-title fragment must never be learned
        # — the Rushdie debris entered exactly here (20 Dec 08:59
        # PKT), via the live fast path, as the Roman Urdu variant.
        if _has_video_debris(a):
            return None
        # RELEVANCE (2026-12-17): same gate as the worker — a live
        # researched answer that is not ABOUT the question
        # ("mother ka Urdu matlab" -> an Urdu-language article)
        # must never be learned, even when it passed the other
        # guards. The live answer is unaffected (served through
        # the answer path's own gates); only the LEARN is refused.
        if not _answer_matches_question(a, q):
            return None
        # PROMOTION GATE (learner feed 2026-12-18): same bar as
        # verify_and_promote — the answer must actually answer THIS
        # question (subject coverage + a year for date questions).
        if _promotion_answer_ok(q, a) is not None:
            return None
        norm = " ".join(q.split()).lower()
        records = read_queue()
        for existing in records:
            en = existing.get("question_norm")
            if en is None:
                en = " ".join(
                    str(existing.get("question", "")).split()).lower()
            if en == norm and existing.get("status") == "learned":
                return existing
        composed = {"answer": a, "answer_ur_latn": None,
                    "answer_ur": None, "coverage": 1.0}
        if language in ("ur-Latn", "ur"):
            try:
                from . import en2ur as _en2ur
                translated, coverage = _en2ur.translate(a, language)
                if translated and translated.strip():
                    key = ("answer_ur_latn" if language == "ur-Latn"
                           else "answer_ur")
                    composed[key] = translated
                    composed["coverage"] = coverage
            except Exception:
                pass
        record = {
            "install_id": "server",
            "question": q,
            "language": language,
            "queued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                       time.gmtime()),
            "status": "learned",
            "verified": True,
            "answer": a,
            "source": sources,
            "redacted": False,
            "question_norm": norm,
            "learn_error": None,
            "attempts": 0,
            "learned_at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                        time.gmtime()),
            "learned_from": origin,
        }
        if composed.get("answer_ur_latn"):
            record["answer_ur_latn"] = composed["answer_ur_latn"]
        if composed.get("answer_ur"):
            record["answer_ur"] = composed["answer_ur"]
        entry = promote_to_kb(record, composed, sources)
        if entry is None:
            return None
        # A pending_review record for the same question (queued as
        # a dead-end earlier) becomes the learned record instead of
        # a duplicate line.
        replaced = False
        for i, existing in enumerate(records):
            en = existing.get("question_norm")
            if en is None:
                en = " ".join(
                    str(existing.get("question", "")).split()).lower()
            if en == norm:
                records[i] = record
                replaced = True
                break
        if replaced:
            try:
                write_queue(records)
            except Exception:
                pass
        else:
            try:
                _append_record(record)
            except Exception:
                pass
        return record
    except Exception:
        return None


def queue_count() -> int:
    return len(read_queue())


def approved_count() -> int:
    """Records verified by the auto-learner (approved, with an
    answer) — promoted to the KB by promote_to_kb()."""
    return sum(1 for r in read_queue()
               if r.get("status") in ("approved", "learned"))


def learned_count() -> int:
    """Records whose verified answer is LIVE in the KB (status
    "learned") — a re-asked question now gets the real answer."""
    return sum(1 for r in read_queue() if r.get("status") == "learned")


def learns_cap() -> int:
    """Daily SELF-learn cap (selflearn4) — the free-tier Firestore
    write guard (20k writes/day; ~5 writes per learn). User
    questions are never capped. Env LEARNER_MAX_LEARNS_PER_DAY."""
    try:
        from . import config as _config
        return max(0, int(_config.LEARNER_MAX_LEARNS_PER_DAY))
    except Exception:
        return 2000


def learns_today() -> int:
    """Self-learn records promoted to the KB today (UTC), counted
    from the in-process queue cache — no Firestore read. The
    count is the cap's meter (see learns_cap)."""
    try:
        today = time.strftime("%Y-%m-%d", time.gmtime())
        return sum(1 for r in read_queue()
                   if r.get("status") == "learned"
                   and str(r.get("learned_at") or "").startswith(today))
    except Exception:
        return 0


def export_records() -> dict:
    """Queue state for the harvester (GET /v1/learn/export): pending
    questions (so the repo queue survives a redeploy) and learned
    answers (so the repo KB additions survive a redeploy). The
    stored questions are REDACTED (K-1) — nothing raw ever leaves
    here."""
    records = read_queue()
    return {
        "pending": [r for r in records
                    if r.get("status") == "pending_review"],
        "learned": [r for r in records
                    if r.get("status") in ("approved", "learned")],
    }


def remove_learned(question: str) -> dict:
    """Remove a learned/queued entry EVERYWHERE, by question.

    POISONED FIRST LEARN (owner order 2026-12-16 ~10:59 PKT):
    the worker's first learn was a verbatim YouTube dump for an
    identity question — it must come OUT of the live KB and the
    queue, so kb_docs drops back and the re-ask returns the
    identity answer. Removes: (1) every queue record with the
    same normalised question (any status), (2) the learned entry
    from the live in-memory KB, (3) the Firestore `kb` doc and
    queue doc when Firestore is connected, (4) the SFT bank row
    — a learned row proposed to the training bank would otherwise
    poison the 1B model training data even after the KB entry is
    gone (owner order 2026-12-16 ~14:42 PKT: the two TikTok/song
    poison learns were in the bank). A redeploy alone
    would also wipe the disk copies, but this is the explicit,
    verifiable removal — and the only way to remove a Firestore
    copy. Never raises; returns {"removed_queue", "removed_kb",
    "removed_sft"}.
    """
    q = (question or "").strip()
    norm = " ".join(q.split()).lower()
    removed_queue = 0
    removed_kb = False
    if not norm:
        return {"removed_queue": 0, "removed_kb": False,
                "removed_sft": False}
    try:
        records = read_queue()
        matching = []
        kept = []
        for rec in records:
            en = rec.get("question_norm")
            if en is None:
                en = " ".join(
                    str(rec.get("question") or "").split()).lower()
            if en == norm:
                matching.append(rec)
            else:
                kept.append(rec)
        removed_queue = len(matching)
        if removed_queue:
            if _use_firestore():
                for rec in matching:
                    try:
                        firestore_client.delete_learn_record(norm)
                    except Exception:
                        pass
            else:
                try:
                    write_queue(kept)
                except Exception:
                    pass
    except Exception:
        pass
    try:
        from . import kb as _kb
        removed_kb = bool(_kb.remove_learned_entry(q))
    except Exception:
        pass
    try:
        firestore_client.delete_kb_entry(q)
    except Exception:
        pass
    removed_sft = False
    try:
        from . import sft_bank as _sft_bank
        removed_sft = bool(_sft_bank.remove(q))
    except Exception:
        pass
    return {"removed_queue": removed_queue, "removed_kb": removed_kb,
            "removed_sft": removed_sft}


# ---------------------------------------------------------------------------
# Answer composition + promotion (owner order 2026-12-16 ~08:02 PKT).
# ---------------------------------------------------------------------------

# A question about something that CHANGES (today's price, today's
# news, "who is the CURRENT X") must never be learned into the KB —
# the KB is for stable facts, and a learned stale fact is worse than
# no answer. These stay pending for admin review instead. The list
# is deliberately narrow — "who was the first prime minister" is a
# stable historical fact and CAN be learned; only explicit
# current/price/news wording is skipped.
_TIME_SENSITIVE_RE = re.compile(
    r"\b(current|present|latest|today|aaj|abhi|abhee|filhal|haal|"
    r"qeemat|price|rate|news|khabar|kab hoga|kis waqt|aaj ka|aaj ki)\b",
    re.IGNORECASE)


def _is_time_sensitive(question: str) -> bool:
    return bool(_TIME_SENSITIVE_RE.search(question or ""))


# Generic question words — they say HOW the question is asked, not
# WHAT it is about ("video", "song", "bhai jan", "mujhe", "batao").
# Used by the composer (evidence must answer the question, not a
# generic word) AND by the promotion gate below.
_GENERIC_Q_TOKENS = {
    "video", "song", "image", "picture", "photo", "music",
    "gaana", "gana", "geet", "film", "movie", "clip", "news",
    "khabar", "khabrein", "aaj", "today", "bhai", "jan",
    "hain", "hai", "hein", "mere", "meri", "mera", "liye",
    "mujhy", "mujhe", "btao", "batao", "krky", "karke",
    "aap", "tum", "yeh", "woh", "aur", "bhi", "kya", "kia",
}


def _distinctive_tokens(question: str) -> set:
    """Question words that say WHAT is asked (4+ letters, minus the
    generic words above)."""
    return {t for t in re.findall(r"[a-z]{4,}", (question or "").lower())
            if t not in _GENERIC_Q_TOKENS}


def _question_subject_tokens(question: str) -> set:
    """The tokens naming the SUBJECT of the question — distinctive
    words minus question-pattern words (wrote/novel/capital/...)
    and superlatives (first/largest/...), using the KB matcher's
    own sets (app/kb.py) so the promotion gate and the matcher
    agree on what counts as a subject."""
    from . import kb as _kb
    toks = _kb._tokens(question or "")
    distinctive = {t for t in toks if t not in _GENERIC_Q_TOKENS}
    return _kb._topic_tokens(distinctive) - _kb._PATTERN_WORDS


def _first_sentence_tokens(answer: str) -> set:
    """Tokens of the answer's first sentence. Hyphenated compounds
    stay whole ("flue-gas" is one token, not "gas") — a compound
    must not pose as the word it contains."""
    first = re.split(r"(?<=[.!?])\s+", (answer or "").strip())
    first = first[0] if first else ""
    return set(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", first.lower()))


_YEAR_RE = re.compile(r"\b(?:1[0-9]{3}|20[0-9]{2})\b")


def _promotion_answer_ok(question: str, answer: str) -> str | None:
    """Promotion gate (learner feed 2026-12-18): a composed answer
    may enter the KB ONLY when it actually answers THIS question.
    Returns an error code, or None when the answer may be promoted.
      - Subject coverage: the first sentence must carry >= 2 of the
        question's subject tokens, or all of them when there is one
        (a one-subject question). The live feed learned a flue-gas
        answer for "what gas do plants absorb" (only "plants" in
        the first sentence — the gas itself never named) and a
        Nobel-Prize answer for "who wrote War and Peace" (only
        "peace" — the book never named).
      - Date questions ("which year", "when", "kab"...) must carry
        a year in the answer — the feed learned an Olympics answer
        with no year in it.
    The gate is deliberately conservative: a correct answer it
    refuses simply stays unlearned (re-researched next time); a
    wrong answer it lets through poisons the KB."""
    if not (question or "").strip() or not (answer or "").strip():
        return "empty"
    subject = _question_subject_tokens(question)
    if not subject:
        return "no_subject"
    covered = subject & _first_sentence_tokens(answer)
    if len(covered) < 2 and covered != subject:
        return "answer_not_about_question"
    if _is_date_question(question) and not _YEAR_RE.search(answer):
        return "no_date_in_answer"
    return None


# VIDEO-TITLE DEBRIS (owner order 2026-12-20 ~08:15 PKT, the
# "Midnight's Children" wart): research evidence from Tavily/Serper
# carries YouTube result snippets — the video TITLE, the channel
# name, "Auto-dubbed" — and those fragments got stitched into the
# composed answer ("| Summary of Midnight's Children Way To
# Knowledge Auto-dubbed…"). A title fragment is not a fact: it
# scores high in _rank_sentences (it contains the question's words)
# and, when it lands as picked[0], the verbatim guard never touches
# it (the lead is exempt) — so the debris became the whole answer.
# Strip it from the evidence BEFORE composing, and drop any debris
# sentence that still slips through in _clean_sentences.
_VIDEO_DEBRIS_MARKERS = (
    "auto-dubbed", "auto-generated", "provided to youtube",
)


def _is_video_debris_sentence(sent: str) -> bool:
    """True when a sentence IS video-title/channel debris, not a
    fact: it carries a dub/platform marker, or it is a pipe-led
    title fragment ("| Summary of X Way To Knowledge")."""
    low = (sent or "").lower()
    if any(m in low for m in _VIDEO_DEBRIS_MARKERS):
        return True
    if (sent or "").strip().startswith("|"):
        return True
    return False


# Video-debris markers (selflearn4, 2026-12-20): the Rushdie
# learn of 20 Dec 08:59 PKT carried "Summary of Midnight's
# Children Way To Knowledge Auto-dubbed ..." into the LIVE KB as
# the Roman Urdu variant — the pipe-cut (cut #1 below) missed it
# because the variant was composed from a Serper snippet whose
# pipe sat in a different sentence than the marker. These markers
# never occur in legitimate prose: any sentence carrying one is
# video debris, pipe or not.
_VIDEO_DEBRIS_MARKERS = ("auto-dubbed", "auto-generated",
                         "provided to youtube by")


def _has_video_debris(text: str) -> bool:
    """True when the text carries video-title debris. Never raises."""
    try:
        low = (text or "").lower()
        return any(m in low for m in _VIDEO_DEBRIS_MARKERS)
    except Exception:
        return False


def strip_video_debris(text: str) -> str:
    """Remove video-title / channel-name / auto-dubbed debris from
    research evidence, before composing. Four cuts, all
    conservative — plain prose never contains these markers:
      1. A title segment ending in a pipe + platform marker
         ("Summary of X | Channel Auto-dubbed ...") up to the next
         sentence boundary, title text included.
      2. A "provided to YouTube by <Channel>" clause.
      3. A bare "(Auto-dubbed)" / "(Auto-generated)" parenthetical.
      4. A "| <Channel>" tail at the end of a sentence.
      5. (selflearn4) Any SENTENCE containing a debris marker is
         dropped whole — the Rushdie debris survived cut #1 because
         its pipe and its marker sat in different sentences.
    Returns cleaned text; never raises."""
    if not text:
        return text
    try:
        out = text
        # 1. Title segment + pipe + platform marker, to sentence end.
        out = re.sub(
            r"[^\n.!?]{0,160}?\|[^\n.!?]{0,200}?"
            r"(?:auto-dubbed|auto-generated|youtube)[^\n.!?]*",
            "", out, flags=re.IGNORECASE)
        # 2. "provided to YouTube by <Channel>" clause.
        out = re.sub(
            r",?\s*provided to youtube by [^\n.!?,;]{1,80}",
            "", out, flags=re.IGNORECASE)
        # 3. Bare dub parentheticals.
        out = re.sub(
            r"\([^)]*(?:auto-dubbed|auto-generated)[^)]*\)", "",
            out, flags=re.IGNORECASE)
        # 4. "| <Channel>" tail at the end of a sentence.
        out = re.sub(
            r"\s*\|\s*[A-Z][\w&'’\- ]{1,60}(?=[.!?]|$)", "",
            out)
        # 5. (selflearn4) Drop any sentence carrying a debris
        # marker whole — a marker in a sentence proves the
        # sentence is video-title/channel text, not prose.
        parts = re.split(r"(?<=[.!?])\s+", out)
        kept = [s for s in parts
                if not _has_video_debris(s)]
        out = " ".join(kept)
        out = re.sub(r"\s+", " ", out).strip()
        return out
    except Exception:
        return text


def _clean_sentences(text: str) -> list:
    """Split evidence into clean sentences, dropping citation
    markers, URLs, attribution junk and fragments. NOTHING that
    looks like research (a link, a "Source:", a "Wikipedia says")
    may survive into a learned answer — the owner forbids research
    dumps and links in chat (standing LEARN-DON'T-DUMP rule)."""
    if not text:
        return []
    text = re.sub(r"\[\d+(?:,\s*\d+)*\]", "", text)
    text = re.sub(r"https?://\S+|www\.\S+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    out = []
    for sent in re.split(r"(?<=[.!?])\s+", text):
        sent = sent.strip()
        if len(sent) < 20:
            continue
        low = sent.lower()
        if (low.startswith(("(", "[", '"', "“"))
                or "may refer to" in low or "disambiguation" in low
                or low.startswith("see also")
                or low.startswith("redirect")
                or "wikipedia" in low
                or "according to" in low
                or low.startswith("source:")
                or _is_video_debris_sentence(sent)):
            continue
        out.append(sent)
    return out


# REWRITE (owner order 2026-12-16 ~09:50): the composer must
# REWRITE research evidence into a natural friend-and-teacher
# answer — it must NEVER return a source paragraph verbatim (live
# 16 Dec ~09:50: "What is The Day Today TV show?" came back as
# the VERBATIM Wikipedia lead, broadcast dates and all).
#
# The rewrite is rule-based: for a definitional question the
# lead sentence's encyclopedic metadata tail (broadcast dates,
# release dates, credits) is cut, and a verbatim-overlap guard
# drops any SUPPORTING sentence that still copies >= 90% of an
# evidence sentence. The LEAD sentence is exempt from the guard:
# it carries the definition the user asked for, and the quality
# gate requires the claim (the subject name) to appear in the
# answer — reframing it away as "It is ..." fails the
# completeness check. A one-sentence clean definition is the
# natural answer shape; a pasted multi-sentence lead with a
# metadata tail is the dump, and the de-dump kills exactly that.
# A question that asks FOR the metadata ("When was it
# broadcast?") is NOT definitional, so its date-carrying
# sentence is kept — cutting it would destroy the answer.
_DEDUMP_CUTS = (
    ", broadcast", " broadcast ",
    ", first aired", ", first shown", ", first broadcast",
    ", released", " released ",
    ", published", " published ",
    ", written by", ", directed by", ", created by",
    ", based on", ", starring", ", featuring",
    ", born on", ", died on",
)

_DEFINITION_RE = re.compile(
    r"^\s*(what is|what are|what was|what were|tell me about|"
    r"define|kya hai|kya hota hai|kya hain|matlab kya|"
    r"meaning of|who is|who was|kis ka|kaun hai)",
    re.IGNORECASE)


def _is_definition_question(question: str) -> bool:
    return bool(_DEFINITION_RE.search(question or ""))


_DATE_Q_RE = re.compile(
    r"\b(when|kab|kis din|kis tareekh|tareekh|what date|which year|"
    r"kis saal|kab hua|kab hui)\b",
    re.IGNORECASE)


def _is_date_question(question: str) -> bool:
    """True when the question ASKS for a date — the metadata tail
    IS the answer (e.g. "When was The Day Today broadcast?"), so
    de-dumping must not cut it."""
    return bool(_DATE_Q_RE.search(question or ""))


def _dedump_sentence(sent: str) -> str:
    """Cut an evidence sentence's encyclopedic metadata tail so a
    definitional answer keeps the definition, not the pasted lead.
    Parenthetical asides are stripped; the sentence is cut at the
    first metadata clause (broadcast/release dates, credits)."""
    if not sent:
        return sent
    out = re.sub(r"\s*\([^)]*\)", "", sent).strip()
    low = out.lower()
    cut = None
    for marker in _DEDUMP_CUTS:
        i = low.find(marker)
        if i > 0 and (cut is None or i < cut):
            cut = i
    if cut is not None:
        out = out[:cut].rstrip(" ,;").strip()
    if out and not out.endswith((".", "!", "?")):
        out += "."
    return out


def _content_words(text: str) -> set:
    return {t for t in re.findall(r"[a-z]{4,}", (text or "").lower())}


def _verbatim_overlap(answer_sent: str, evidence_sent: str) -> float:
    """Fraction of an EVIDENCE sentence's content words that the
    answer sentence reproduces. >= 0.9 means the sentence is a
    copy of the source, not a rewrite — a trimmed definition
    scores ~0.7 (its words are a subset of the lead's), a
    verbatim copy scores 1.0."""
    a = _content_words(answer_sent)
    b = _content_words(evidence_sent)
    if not a or not b:
        return 0.0
    return len(a & b) / len(b)


def dedump_lead(text: str, question: str, claim: str = "") -> str:
    """Public fallback for the pipeline: the first sentence of a
    raw research answer, rewritten the same way (de-dump for
    definitional questions, first sentence only otherwise) so a
    raw lead can never reach the user even when the composer
    returns nothing. Returns "" when nothing survives — the
    caller then serves the honest limitation."""
    if not text:
        return ""
    sents = _clean_sentences(text)
    if not sents:
        return ""
    first = sents[0]
    if _is_definition_question(question):
        first = _dedump_sentence(first)
    return first


def _rank_sentences(sentences: list, question: str, claim: str) -> list:
    """Order evidence sentences by how directly they answer the
    question (claim present, question words present), then restore
    their original order — a teacher answers the point first, then
    adds supporting facts. Returns at most 3 sentences (2 when the
    first two already cover the question)."""
    q_tokens = {t for t in re.findall(r"[a-z]{4,}", question.lower())}

    def score(sent: str) -> int:
        low = sent.lower()
        words = set(re.findall(r"[a-z]{4,}", low))
        s = 0
        if claim and claim.lower() in low:
            s += 2
        s += len(q_tokens & words)
        return s

    scored = [(score(s), i, s) for i, s in enumerate(sentences)]
    scored.sort(key=lambda t: (-t[0], t[1]))
    # A teacher answers the point, not the paragraph: drop
    # sentences that say nothing about the question (score 0)
    # when at least one sentence does. Zero-score padding is what
    # makes a translated answer read like word salad — the extra
    # sentences translate badly and bury the answer.
    scored = [t for t in scored if t[0] > 0] or scored[:1]
    top = sorted(scored[:3], key=lambda t: t[1])
    picked = [s for _, _, s in top]
    if len(picked) == 3:
        covered = set()
        for s in picked[:2]:
            covered |= set(re.findall(r"[a-z]{4,}", s.lower()))
        if q_tokens and q_tokens <= covered:
            picked = picked[:2]
    return picked


def _distinct_domains(sources: list) -> set:
    """Distinct host domains among the sources (wikipedia.org and
    wikidata.org are two domains, even though both are Wikimedia —
    they are two independently curated stores)."""
    domains = set()
    for src in sources or []:
        url = (src.get("url") or "").strip().lower()
        m = re.match(r"https?://(?:www\.)?([^/]+)", url)
        if m:
            domains.add(m.group(1))
    return domains


def _distinct_non_social_domains(sources: list) -> set:
    """Distinct host domains EXCLUDING social sources. A social
    post NEVER satisfies the learner's 2-domain factual gate —
    the gate counts independent verifying stores, and hearsay is
    not one (owner order 2026-12-20 ~18:33 PKT)."""
    try:
        from . import social_research as _sr
        _social = set(_sr.SOCIAL_DOMAINS)
    except Exception:
        _social = {"mastodon.social"}
    return {d for d in _distinct_domains(sources)
            if d not in _social}


# "What are people saying" questions (owner order 2026-12-20
# ~18:33 PKT): the user asks for the social conversation, not a
# textbook fact. Only these may ever learn from social evidence —
# and only as an explicitly attributed answer (see
# _SOCIAL_ATTRIBUTION below), never as a plain fact.
_SOCIAL_QUESTION_RE = re.compile(
    r"(log\s+kya\s+keh|logon\s+ka\s+kya\s+kehna|social\s+media\s+par|"
    r"social\s+media\s+pe|trending|viral|what\s+are\s+people\s+saying|"
    r"people\s+saying|kya\s+chal\s+raha|kya\s+keh\s+rahe)",
    re.IGNORECASE)


def _is_social_question(question: str) -> bool:
    return bool(_SOCIAL_QUESTION_RE.search(question or ""))


# Attribution lines for a social-sourced learn, per answer
# language. A social answer is HEARSAY — the learned text must
# say so, in the answer itself, so it is never served later as
# a plain fact.
_SOCIAL_ATTRIBUTION = {
    "en": "People on social media are saying: ",
    "ur-Latn": "Social media par log keh rahe hain: ",
    "ur": "سوشل میڈیا پر لوگ کہہ رہے ہیں: ",
}


def _attribute_social_answer(composed: dict) -> dict:
    """Prefix a composed answer with its social attribution, in
    every language variant the composer produced. The English
    answer always gets the English line; each Urdu variant gets
    its own line."""
    composed = dict(composed)
    if composed.get("answer"):
        composed["answer"] = (
            _SOCIAL_ATTRIBUTION["en"] + composed["answer"])
    if composed.get("answer_ur_latn"):
        composed["answer_ur_latn"] = (
            _SOCIAL_ATTRIBUTION["ur-Latn"]
            + composed["answer_ur_latn"])
    if composed.get("answer_ur"):
        composed["answer_ur"] = (
            _SOCIAL_ATTRIBUTION["ur"] + composed["answer_ur"])
    return composed


# Public alias: the live answer path (pipeline step 11b) applies the
# same multi-source rule the background learner uses — at least 2
# independent domains must stand behind a researched answer.
distinct_domains = _distinct_domains


def _direct_author_lead(picked: list, question: str, claim: str):
    """COMBINE (owner order 2026-12-16 ~08:42): research grounds it,
    the engine generates it in its own words.

    For a "who wrote / author" question, the lead sentence is
    GENERATED from the verified facts (work title + author name),
    not quoted from the research text: "The Shadow of the Wind was
    written by Carlos Ruiz Zafón." The supporting sentences stay as
    the grounded evidence. Returns the lead, or None when the author
    cannot be extracted confidently — then the ranked sentences
    stand unchanged (never guess a name)."""
    if not picked or not claim:
        return None
    if not re.search(r"who wrote|author|kis ne likha|ka author|ne likha",
                     question, re.IGNORECASE):
        return None
    title = claim.strip()
    first = picked[0]
    _name = r"[A-Z][\w\-'áéíóúñ]+(?: [A-Z][\w\-'áéíóúñ]+)+"
    # AUTHOR-ROLE ONLY (2026-12-17, fix v2): a bare "by <Name>"
    # names ANYONE attached to the book — the publisher
    # ("published by Jonathan Cape", fixed v1), the COVER ARTIST
    # ("cover design by Bill Botten" was learned live 10:36 and
    # served as "Midnight's Children was written by Bill
    # Botten"), a translator, a reviewer, a foreword writer.
    # Only an explicit author role counts: "by <Nationality>
    # author|writer|novelist <Name>" (the nationality may be
    # hyphenated — "Indian-British writer" broke the old
    # [A-Za-z]+ token, so the Rushdie match never fired and the
    # scan fell through to the cover artist). A bare "by <Name>"
    # yields NO lead: the ranked sentence stands (it already
    # names the person correctly, e.g. "Midnight's Children by
    # Salman Rushdie"). Non-author contexts — publish, cover,
    # design, illustration, translation, foreword, preface,
    # introduction, review, adaptation, editor, narrator — are
    # skipped even when a role word is present ("translated by
    # the writer X", "foreword by the writer Y").
    _adj = r"[A-Za-z]+(?:-[A-Za-z]+)*"
    _non_author = ("publish", "cover", "design", "illustrat",
                   "translat", "foreword", "preface", "introduction",
                   "review", "adapt", "editor", "narrat")
    for m in re.finditer(
            r"by (?:the )?" + _adj +
            r" (?:writer|author|novelist) (" + _name + r")", first):
        before = first[max(0, m.start() - 30):m.start()].lower()
        if any(w in before for w in _non_author):
            continue
        author = m.group(1).strip()
        if author.lower() == title.lower():
            continue
        return f"{title} was written by {author}."
    m = re.search(r"(" + _name + r") is the author of", first)
    if not m:
        return None
    author = m.group(1).strip()
    if author.lower() == title.lower():
        return None
    return f"{title} was written by {author}."


# Question words that are never the SUBJECT of a learned fact —
# they ask how/who/what, they do not name the thing asked about.
_RELEVANCE_Q_WORDS = frozenset({
    "what", "when", "where", "which", "why", "how", "is", "are",
    "was", "were", "do", "does", "did", "can", "could", "would",
    "should", "tell", "about", "please", "mean", "means",
    "kya", "hai", "hain", "ka", "ki", "ke", "kis", "ko", "se",
    "aur", "yeh", "ye", "wo", "kaun", "kahan", "kaise", "kitna",
    "kitne", "kitni", "batao", "bata", "zara", "mujhe", "mujh",
})


def _answer_matches_question(answer: str, question: str) -> bool:
    """Learner-side RELEVANCE gate (2026-12-17, the two wrong
    learns): a composed answer may only be LEARNED when it is
    ABOUT the question. "mother ka Urdu matlab kya hai?" was
    learned as "Urdu is an Indo-Aryan language..." — an article
    about the LANGUAGE, not the word — because the old check
    passed on a single shared token ("urdu"). The answer must
    share at least TWO content words with the question (one
    suffices when the question has only one content word);
    anything less is not an answer to it, however well sourced.
    Applies to the LEARNER only (worker + fast path) — the live
    answer path still serves researched answers through its own
    quality gates, so a borderline question is never learned but
    can still be answered live. Never raises."""
    try:
        q_tokens = {t for t in re.findall(r"[a-z]{4,}",
                                           (question or "").lower())
                    if t not in _RELEVANCE_Q_WORDS}
        if not q_tokens:
            return True
        a_words = set(re.findall(r"[a-z]{4,}",
                                 (answer or "").lower()))
        matched = q_tokens & a_words
        # VERB FORM (selflearn4, 2026-12-20): "Who wrote X?" is
        # answered by leads that say "X is a novel by Y" or "X
        # was written by Y" — "written" is the same verb as
        # "wrote". Counting the participle as the same word fixes
        # a false negative (a CORRECT answer rejected: "Don
        # Quixote is a novel by Miguel de Cervantes" failed on
        # "wrote"); the >= 2 bar is unchanged, so this cannot
        # admit an answer that shares fewer content words.
        for _a, _b in (("wrote", "written"), ("written", "wrote")):
            if _a in q_tokens and _b in a_words:
                matched = matched | {_a}
        if len(q_tokens) == 1:
            return bool(matched)
        return len(matched) >= 2
    except Exception:
        return True


def compose_teacher_answer(result: dict, question: str, lang: str):
    """The ANALYZE + COMPOSE step of the Deep Research flow
    (owner order 2026-12-16 ~08:16: research -> analyze -> compose,
    like ChatGPT/DeepSeek — inside our own pipeline).

    Build a REAL answer from the research result — strictly from
    the sources' evidence, never invented. The research engine's
    `claim` is only a title or a subject token ("Samurai") — that
    is not an answer. The answer is the first 1–3 sentences of
    the best hit's evidence (a Wikipedia summary or a search
    snippet), ranked so the most directly answering sentences come
    first, which the engine already verified (claim-in-evidence +
    a dated source + no conflict). Returns {"answer",
    "answer_ur_latn", "answer_ur", "coverage"} or None when the
    evidence cannot answer the question.

    Shared by the background learner (process_pending) AND the
    live answer path (pipeline._research_retrieval) so a researched
    answer is composed the same way in both — a natural,
    teacher-style explanation in the engine's own words, never a
    pasted research paragraph, never links, never a source line."""
    hit = result.get("hit") or {}
    evidence = (hit.get("evidence") or result.get("evidence") or "")
    # VIDEO-TITLE DEBRIS (owner order 2026-12-20 ~08:15 PKT): strip
    # YouTube title / channel / auto-dubbed fragments from the
    # evidence BEFORE any sentence is ranked — a debris sentence
    # that becomes picked[0] is exempt from the verbatim guard and
    # would otherwise be served as the answer.
    evidence = strip_video_debris(evidence)
    sentences = _clean_sentences(evidence)
    if not sentences:
        return None
    claim = (result.get("claim") or "").strip()
    q_tokens = {t for t in re.findall(r"[a-z]{4,}", question.lower())}
    # The answer must be ABOUT the question: at least one
    # DISTINCTIVE question word must appear in the sentences. (The
    # claim alone cannot prove this — the claim comes from the
    # evidence itself, so it is trivially present even when the
    # evidence answers a different question, e.g. penguins for a
    # novel question.) Generic words ("video", "song", "news") and
    # Roman Urdu function words ("hain", "mere", "liye") do NOT
    # count as distinctive — the live "video edit" dump passed
    # this check on the single generic word "video" while the
    # evidence was about a song (2026-12-16). When the question
    # has no distinctive word at all, fall back to the
    # claim-in-evidence check.
    distinctive = _distinctive_tokens(question)
    joined = " ".join(sentences).lower()
    if distinctive:
        if not (distinctive
                & set(re.findall(r"[a-z]{4,}", joined))):
            return None
    elif q_tokens:
        # Only generic words: the claim must carry the relevance —
        # and a claim shorter than 4 letters cannot (the live BAK
        # case passed this check on the 3-letter claim "bak" while
        # the evidence was about BAK tonneau covers).
        if not (claim and len(claim) >= 4 and claim.lower() in joined):
            return None
    elif claim and claim.lower() not in joined:
        return None
    # Teacher-style: the most directly answering sentences first,
    # short and clear — an explanation in the engine's own words,
    # never a pasted research paragraph.
    picked = _rank_sentences(sentences, question, claim)
    # COMBINE (owner order 2026-12-16 ~08:42): the lead is the
    # engine's own generated sentence from the verified facts; the
    # rest is the grounded supporting evidence.
    lead = _direct_author_lead(picked, question, claim)
    if lead:
        picked = [lead] + picked[1:]
    # REWRITE (owner order 2026-12-16 ~09:50, extended ~10:52
    # after the "video edit" dump): a researched answer is
    # REWRITTEN, never a pasted source paragraph — for EVERY
    # question, not just definitional ones. The lead's metadata
    # tail is cut on every picked sentence — EXCEPT a date
    # question, which asks FOR the metadata ("When was The Day
    # Today broadcast?" needs "19 January"). Any SUPPORTING
    # sentence that still copies >= 90% of an evidence sentence
    # is dropped by the verbatim-overlap guard. The lead itself
    # is never dropped — it carries the definition, and the
    # quality gate requires the claim in the answer. When nothing
    # survives, compose returns None and the caller serves the
    # honest limitation — never a dump.
    if _is_date_question(question):
        de_dumped = [s for s in picked if s]
    else:
        de_dumped = [s for s in (_dedump_sentence(s) for s in picked)
                     if s]
    picked = de_dumped
    if picked:
        picked = [picked[0]] + [
            s for s in picked[1:]
            if not any(_verbatim_overlap(s, e) >= 0.9
                       for e in sentences)]
    if not picked:
        return None
    # Join sentence by sentence, never cutting mid-sentence: the
    # answer ends on a full stop, not "..." in the middle of a fact.
    # (A single over-long first sentence is the only case still cut
    # at a word boundary.)
    answer_en = ""
    for sent in picked:
        nxt = (answer_en + " " + sent).strip() if answer_en else sent
        if len(nxt) > 500 and answer_en:
            break
        answer_en = nxt
    if len(answer_en) > 500:
        answer_en = answer_en[:497].rsplit(" ", 1)[0] + "..."
    composed = {"answer": answer_en, "answer_ur_latn": None,
                "answer_ur": None, "coverage": 1.0}
    if lang in ("ur-Latn", "ur"):
        try:
            from . import en2ur as _en2ur
            translated, coverage = _en2ur.translate(answer_en, lang)
            if translated and translated.strip():
                key = ("answer_ur_latn" if lang == "ur-Latn"
                       else "answer_ur")
                composed[key] = translated
                composed["coverage"] = coverage
        except Exception:
            pass
    return composed


# Backwards-compatible alias (tests + older callers).
_compose_answer = compose_teacher_answer


def promote_to_kb(record: dict, composed: dict, sources: list):
    """Write a VERIFIED learned answer into the KB so the re-ask
    answers at once:
      1. Live in-process KB (kb.add_learned_entry) — the next
         /v1/answer in this container finds it, no restart.
      2. Durable Firestore `kb` when connected — survives redeploys.
      3. The queue record itself carries the answer, so the
         harvester (GET /v1/learn/export) can commit it into the
         repo KB additions file on disk mode.
    Returns the KB entry dict, or None when nothing could be
    promoted (empty trigger/answer). Never raises.

    Defense in depth (owner order 2026-12-16 ~11:49: NEVER learn
    wrong things again): identity questions are refused here too,
    even if a future caller skips the upstream guards — the
    upstream refusals in queue_question/process_pending/
    record_learned remain the primary gate.
    On success the verified answer is ALSO proposed to the SFT
    bank (app/sft_bank) as one training row for the next fine-tune
    — same verification, same answer, no second chance for a dump
    to slip in."""
    try:
        from . import kb as _kb
        from . import sft_bank as _sft_bank
        question = (record.get("question") or "").strip()
        answer_en = (composed.get("answer") or "").strip()
        if not question or not answer_en:
            return None
        if _is_identity_question(question):
            return None
        # VIDEO DEBRIS (selflearn4): a main answer carrying debris
        # is refused outright; a debris-carrying VARIANT is dropped
        # while the clean main answer still promotes (variants are
        # optional — the English answer is the fact).
        if _has_video_debris(answer_en):
            return None
        if composed.get("answer_ur_latn") and _has_video_debris(
                composed["answer_ur_latn"]):
            composed = dict(composed)
            composed["answer_ur_latn"] = None
        if composed.get("answer_ur") and _has_video_debris(
                composed["answer_ur"]):
            composed = dict(composed)
            composed["answer_ur"] = None
        # CASUAL — NEVER PROMOTED (owner order 2026-12-16 ~14:42
        # PKT): "Acha q nahii hy" / "Main bhii theek hoon" were
        # promoted here as verified TikTok/song dumps. Small talk
        # has no fact to learn — refuse before any KB or SFT write.
        # The denylist is the last defense for a harvested repo
        # additions file re-adding a poisoned trigger at load time.
        if _is_casual_chat(question):
            return None
        if (" ".join(question.strip().lower().split())
                in _kb.POISON_DENYLIST):
            return None
        urls = []
        for src in sources or []:
            url = (src.get("url") or "").strip()
            if url and url not in urls:
                urls.append(url)
        entry = {
            "trigger": question,
            "answer": answer_en,
            "source": urls,
            "learned_at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                        time.gmtime()),
            "learned_from": "auto_learn",
        }
        if composed.get("answer_ur_latn"):
            entry["answer_ur_latn"] = composed["answer_ur_latn"]
        if composed.get("answer_ur"):
            entry["answer_ur"] = composed["answer_ur"]
        # REAL-TIME SYNC (owner order 2026-12-20 ~07:52 PKT): what
        # the learner learns must go LIVE in the app the SAME
        # MOMENT it is learned — no batching, no delay. So the
        # live in-process KB add happens FIRST, before the durable
        # Firestore write: the next /v1/answer in this container
        # finds the fact within milliseconds of verification, even
        # if the Firestore round-trip is slow. The durable write
        # still runs in the same tick (retry + failure counter
        # below); if it fails, the fact is live until a restart
        # and the failure is visible in /v1/health as
        # learn_kb_write_failures — never silently wiped again.
        _kb.add_learned_entry(entry)
        try:
            ok = firestore_client.write_kb_entry(entry)
        except Exception:
            ok = False
        if not ok and firestore_client.available():
            # 20 Dec wipe: a failed Firestore write used to vanish
            # silently and the learn died on restart. Retry once.
            try:
                time.sleep(1)
                ok = firestore_client.write_kb_entry(entry)
            except Exception:
                ok = False
        if not ok and firestore_client.available():
            global _KB_WRITE_FAILURES
            _KB_WRITE_FAILURES += 1
        # Self-training feed: the same verified answer becomes one
        # SFT row for the next fine-tune (never identity — refused
        # above; never a dump — the upstream verifier already
        # rejected verbatim dumps before promotion).
        try:
            lang = (record.get("language") or "en").strip()
            bank_answer = answer_en
            if lang == "ur-Latn" and composed.get("answer_ur_latn"):
                bank_answer = composed["answer_ur_latn"]
            elif lang == "ur" and composed.get("answer_ur"):
                bank_answer = composed["answer_ur"]
            _sft_bank.propose(question, lang, bank_answer)
        except Exception:
            pass
        return entry
    except Exception:
        return None


def rejected_dump_count() -> int:
    """Queue records whose verification FAILED on the verbatim-dump
    guard — the visible proof the guard is working (owner order
    2026-12-16 ~11:49: never learn wrong things again). Includes
    the fast-path counter: record_learned() returns None and writes
    no record when it refuses a dump, so the queue scan alone
    cannot see those refusals."""
    try:
        queued = sum(1 for r in read_queue()
                     if r.get("learn_error") == "verbatim_dump")
    except Exception:
        queued = 0
    return queued + int(_FAST_DUMP_REJECTS)


def _fail(rec: dict, reason: str) -> None:
    """Record a verification failure on the queue record (visible
    in health as learn_last_error). The record stays pending_review
    so a later run with better sources can retry — until it has
    failed _MAX_ATTEMPTS times, when it is parked as
    failed_gave_up (still visible for admin review; the worker
    stops burning free search quota on it)."""
    global _LAST_ERROR
    _LAST_ERROR = reason
    rec["learn_error"] = reason
    rec["attempts"] = int(rec.get("attempts") or 0) + 1
    if rec["attempts"] >= _MAX_ATTEMPTS:
        rec["status"] = "failed_gave_up"


def _research_and_compose(rec: dict, engine, free_only=None,
                          deadline=None) -> dict:
    """Phase 1 of process_pending (parallel-safe): research one
    pending record + compose its answer. PURE — no mutation, no
    Firestore, no KB writes — so worker threads can run it
    concurrently. Returns {"outcome": "ok", "result": ...,
    "composed": ...} or {"outcome": <fail reason>}. The fail
    reasons match the old sequential codes exactly, so health's
    learn_last_error and the parked-after-3-attempts behaviour
    are unchanged. Never raises.

    free_only=None keeps the old rule (self-learn records research
    free-first; user questions keep the full mix); True forces the
    free-first path (the fast lane: Wikipedia + Wikidata + direct
    fetch, the fastest free path, no Serper/Tavily spend).
    deadline (monotonic seconds) is forwarded to the engine so a
    timed caller can bound the research instead of the engine's
    own RESEARCH_DEADLINE_S."""
    question = (rec.get("question") or "").strip()
    if not question:
        return {"outcome": "empty_question"}
    # FREE-FIRST (selflearn4): self-learn records (install_id
    # "server") research Wikipedia + Wikidata + direct fetch only
    # — no Serper/Tavily spend. User questions keep the full mix.
    if free_only is None:
        free_only = rec.get("install_id") == "server"
    try:
        result = engine.research_question(
            question, free_only=free_only, deadline=deadline)
    except TypeError as te:
        # Compatibility: a patched 1-arg research_question (older
        # tests / callers) rejects the free_only/deadline keywords.
        # Retry without them — the real engine always accepts them,
        # so this path only fires for a replacement that predates
        # them.
        if ("free_only" not in str(te)
                and "deadline" not in str(te)):
            return {"outcome": "research_error"}
        try:
            result = engine.research_question(question)
        except Exception:
            return {"outcome": "research_error"}
    except Exception:
        return {"outcome": "research_error"}
    if result.get("status") != "ok":
        return {"outcome": "research_" + str(
            result.get("reason") or "unverifiable")}
    claim = result.get("claim") or ""
    if not claim:
        return {"outcome": "no_verifiable_claim"}
    sources = result.get("sources") or []
    distinct = {s.get("url") or s.get("title")
                for s in sources if s.get("url") or s.get("title")}
    if len(distinct) < 2:
        return {"outcome": "fewer_than_2_sources"}
    # SOCIAL GATE (owner order 2026-12-20 ~18:33 PKT): the
    # 2-domain bar counts NON-social domains only — a social post
    # never verifies a fact. The ONE exception is a "what are
    # people saying" question whose claim >= 2 DISTINCT social
    # posts carry: that may learn, attributed only (below).
    _social = result.get("social") or {}
    _social_ok = bool(_social.get("agrees"))
    if len(_distinct_non_social_domains(sources)) < 2:
        if not (_is_social_question(question) and _social_ok):
            return {"outcome": "agreement_single"}
    composed = compose_teacher_answer(
        result, question, rec.get("language") or "en")
    if not composed:
        return {"outcome": "no_answer_in_evidence"}
    # RELEVANCE (2026-12-17): the composed answer must be ABOUT
    # the question — "mother ka Urdu matlab kya hai?" was learned
    # as "Urdu is an Indo-Aryan language..." (an article about
    # the language, not the word). A composed answer that shares
    # fewer than two content words with the question is not an
    # answer to it.
    if not _answer_matches_question(composed["answer"], question):
        return {"outcome": "answer_not_about_question"}
    # SOCIAL ATTRIBUTION (owner order 2026-12-20 ~18:33 PKT):
    # when the best evidence IS social (every other source
    # missed) and >= 2 distinct posts agree, the learned answer
    # carries its attribution in every language — hearsay is
    # never stored or served as a plain fact. Applied AFTER the
    # relevance check, so the check runs on the unprefixed text;
    # the phase-2 gates (verbatim, debris, promotion) then run
    # on the attributed text, which they all still accept.
    _hit = result.get("hit") or {}
    if _hit.get("origin") == "social" and _social_ok:
        composed = _attribute_social_answer(composed)
    return {"outcome": "ok", "result": result, "composed": composed}


def fast_learn(rec: dict, budget_s: float = 8.0) -> dict | None:
    """FAST LANE (owner order 2026-12-20 ~16:25 PKT): learn ONE
    just-dead-ended user question SYNCHRONOUSLY, inside the
    /v1/answer turn, so the user gets the answer in ~10 seconds
    instead of on the next ask.

    Researches free-first (Wikipedia + Wikidata + direct fetch —
    the fastest free path, no Serper/Tavily spend), composes, then
    runs the IDENTICAL phase-2 gates as process_pending
    (verify_and_promote + promote_to_kb + durable write_records)
    — no gate is weakened or skipped. On success the record is
    "learned" (live KB at once + Firestore `kb` durable, so the
    re-ask answers instantly and the learn survives restarts and
    redeploys — FOREVER, umar bhar ke liye) and the composed
    answer is returned for the pipeline to serve in this same
    turn: {"answer": composed, "result": engine result,
    "record": the learned record}.

    On ANY failure — or when the budget runs out — returns None
    and leaves the record EXACTLY as it was (pending_review,
    attempts untouched): the background worker retries it on its
    normal tick, so a fast-lane miss costs nothing and never
    parks a question after 3 fast tries. Never raises; never
    blocks longer than budget_s (plus a small join margin)."""
    _t0 = time.monotonic()
    try:
        from . import research_engine as _engine
    except Exception:
        return None
    question = (rec.get("question") or "").strip()
    if not question or rec.get("status") != "pending_review":
        return None
    # The research kill-switch covers the fast lane too: it IS live
    # research (Wikipedia + Wikidata + direct fetch). When research
    # is OFF — the test session (conftest forces RESEARCH_ENABLED=0
    # so the suite stays offline and deterministic), or an operator
    # kill-switch — the fast lane must not do live research; the
    # question stays queued for the worker. The production default
    # is ON, so live users are unaffected.
    if not config.RESEARCH_ENABLED:
        return None
    # Time-sensitive questions are never learned (a stale current
    # fact is worse than no answer) and capital questions stay
    # KB-only — the France hazard: Wikipedia search ranks
    # "Capital punishment in France" above "France" for "capital
    # france", so a fast-lane capital learn could poison the KB
    # (the proper fix is a Wikidata P36 capital lookup, not done
    # here). Both stay queued for the background worker instead.
    if _is_time_sensitive(question):
        return None
    try:
        from . import research_guard as _rg
        if _rg.is_capital_question(question):
            return None
    except Exception:
        pass
    # CAPABILITY / ASSISTANT CHAT — never researched (research
    # guard backstops, 2026-12-16): a capability ask ("can you edit
    # a video") or chat about the assistant's own speech ("kia bak
    # rahe ho") has no researchable fact. The queue refuses
    # capability asks, but a record queued before this deploy (or by
    # another path) must not be fast-learned either. A failed import
    # means "not one of these" — a genuine question is never
    # blocked.
    try:
        from . import research_guard as _guard_mod
        # SOCIAL-QUESTION EXEMPTION (selflearn6, 2026-12-20):
        # "log kya keh rahe hain" is about OTHER people on social
        # media — but the assistant-chat guard matches "kya keh"
        # ("kia bak rahe ho" pattern) and refuses it as chat about
        # the assistant itself. A social question is exempt from
        # the assistant-chat refusal ONLY; capability asks still
        # refuse, and every verification gate still applies.
        if (_guard_mod.is_capability_ask(question)
                or (_guard_mod.is_assistant_chat(question)
                    and not _is_social_question(question))):
            return None
    except Exception:
        pass
    try:
        budget = max(0.0, float(budget_s or 0))
    except Exception:
        return None
    if budget <= 0:
        return None
    deadline = time.monotonic() + budget
    # Phase 1 (pure work) in a worker thread so the budget is a
    # hard wall: research + compose never mutate anything, so an
    # abandoned thread is harmless (it finishes its HTTP calls
    # and dies; the engine's own deadline bounds it too).
    from concurrent.futures import ThreadPoolExecutor
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        fut = pool.submit(_research_and_compose, rec, _engine,
                          True, deadline)
        try:
            pre = fut.result(timeout=budget)
        except Exception:
            _FAST_LANE_STATS["attempts"] += 1
            _FAST_LANE_STATS["missed"] += 1
            _FAST_LANE_STATS["last_ms"] = int(
                (time.monotonic() - _t0) * 1000)
            return None
    finally:
        try:
            pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
    if not isinstance(pre, dict) or pre.get("outcome") != "ok":
        _FAST_LANE_STATS["attempts"] += 1
        _FAST_LANE_STATS["missed"] += 1
        _FAST_LANE_STATS["last_ms"] = int(
            (time.monotonic() - _t0) * 1000)
        return None
    result = pre["result"]
    composed = pre["composed"]
    sources = result.get("sources") or []
    # Phase 2 — the IDENTICAL gates as process_pending.
    try:
        promoted = verify_and_promote(
            rec, composed["answer"], sources,
            evidence=result.get("evidence"))
    except ValueError:
        _FAST_LANE_STATS["attempts"] += 1
        _FAST_LANE_STATS["missed"] += 1
        _FAST_LANE_STATS["last_ms"] = int(
            (time.monotonic() - _t0) * 1000)
        return None
    try:
        rec.update(promoted)
        if composed.get("answer_ur_latn"):
            rec["answer_ur_latn"] = composed["answer_ur_latn"]
        if composed.get("answer_ur"):
            rec["answer_ur"] = composed["answer_ur"]
        entry = promote_to_kb(rec, composed, sources)
        if entry is None:
            _FAST_LANE_STATS["attempts"] += 1
            _FAST_LANE_STATS["missed"] += 1
            _FAST_LANE_STATS["last_ms"] = int(
                (time.monotonic() - _t0) * 1000)
            return None
        rec["status"] = "learned"
        rec["learned_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                          time.gmtime())
        rec["learn_error"] = None
        failed = write_records([rec])
        if failed:
            # Durable write failed: the answer is live in this
            # container (promote_to_kb already wrote the KB), but
            # the record keeps its old pending_review state in
            # the cache (see write_records), so the next worker
            # tick re-researches + re-promotes it idempotently
            # instead of the learn vanishing on restart. The
            # caller still serves the composed answer this turn
            # — the user got the answer; durability is the
            # worker's retry.
            rec["status"] = "pending_review"
            rec["learned_at"] = None
        _FAST_LANE_STATS["attempts"] += 1
        _FAST_LANE_STATS["learned"] += 1
        _FAST_LANE_STATS["last_ms"] = int(
            (time.monotonic() - _t0) * 1000)
        return {"answer": composed, "result": result, "record": rec}
    except Exception:
        _FAST_LANE_STATS["attempts"] += 1
        _FAST_LANE_STATS["missed"] += 1
        _FAST_LANE_STATS["last_ms"] = int(
            (time.monotonic() - _t0) * 1000)
        return None


def process_pending(limit: int = 3) -> dict:
    """Background AUTO-LEARNER (owner order 2026-12-15 ~22:14 PKT,
    completed 2026-12-16 ~08:02 PKT): verify pending learn-queue
    records OUTSIDE the answer path, then PROMOTE the verified ones
    into the KB so the re-ask answers.

    For each pending record (oldest first, at most `limit`):
      1. Time-sensitive questions (current leader, price, news)
         are skipped — the KB must never learn a stale current fact.
      2. Research the question with the research engine; require
         status "ok" AND a real claim AND >= 2 DISTINCT SOURCE
         DOMAINS carrying it (the old "agreement == multi origins"
         gate failed every record once Tavily's quota died — one
         provider going dark must not stall all learning; two
         distinct domains is the same >= 2-sources bar, measured
         on the sources themselves).
      3. Compose the answer STRICTLY from the evidence sentences
         (never the bare claim token, never invented), translate
         it for ur-Latn/ur, then verify_and_promote + promote_to_kb.
    The research engine is used here, in the worker, never in the
    answer path — the owner's research-off order covers answering,
    not learning. Never raises; returns {"processed", "approved",
    "learned", "failed", "skipped"}.

    (selflearn4, 2026-12-20): three phases. Phase 0 — cheap
    skips, sequential. Phase 1 — research + compose in parallel
    (LEARNER_WORKERS threads; pure work only, all mutation stays
    in phase 2). Phase 2 — gates + verify + promote + expand,
    sequential, in queue order, with the IDENTICAL gates. Plus a
    daily SELF-learn cap (learns_cap): self-learn records stop for
    today once learns_today() hits it; user questions are never
    capped, and capped-out records stay pending_review for
    tomorrow instead of counting as processed/failed."""
    try:
        from . import research_engine as _engine
    except Exception:
        return {"processed": 0, "approved": 0, "learned": 0,
                "failed": 0, "skipped": 0}
    records = read_queue()
    pending = [r for r in records
               if r.get("status") == "pending_review"]
    if not pending:
        return {"processed": 0, "approved": 0, "learned": 0,
                "failed": 0, "skipped": 0}
    # FAST LANE PRIORITY (owner order 2026-12-20 ~16:25 PKT): a
    # user's own question jumps ahead of the seed curriculum — the
    # user asked it, so it is learned first. Stable sort, so the
    # order within each group (user / seed) is unchanged.
    pending = sorted(
        pending,
        key=lambda r: 0 if r.get("install_id") != "server" else 1)
    batch = pending[:max(1, limit)]
    # DAILY CAP (selflearn4): admit at most the remaining room
    # for self-learn records this call; user records always pass.
    cap_room = max(0, learns_cap() - learns_today())
    todo = []
    for rec in batch:
        if rec.get("install_id") == "server":
            if cap_room <= 0:
                continue
            cap_room -= 1
        todo.append(rec)
    processed = approved = learned = failed = skipped = 0
    changed_records = []
    # Phase 0 — cheap skips, sequential, in queue order.
    needs_research = []
    for rec in todo:
        processed += 1
        question = (rec.get("question") or "").strip()
        if not question:
            _fail(rec, "empty_question")
            failed += 1
            changed_records.append(rec)
            continue
        # IDENTITY — NEVER RESEARCHED OR LEARNED (POISONED FIRST
        # LEARN, owner order 2026-12-16 ~10:59 PKT): a queued
        # identity/mission question is skipped, never researched —
        # the identity table already holds the answer. The record
        # stays visible as skipped_identity for admin review.
        if _is_identity_question(question):
            rec["status"] = "skipped_identity"
            rec["learn_error"] = "identity"
            skipped += 1
            changed_records.append(rec)
            continue
        # CASUAL — NEVER RESEARCHED OR LEARNED (owner order
        # 2026-12-16 ~14:42 PKT): a queued small-talk turn is
        # skipped, never researched — there is no fact in it.
        # ("Acha q nahii hy" / "Main bhii theek hoon" were queued
        # before this guard existed and were researched into
        # TikTok/song dumps that were LEARNED as verified facts.)
        if _is_casual_chat(question):
            rec["status"] = "skipped_casual"
            rec["learn_error"] = "casual"
            skipped += 1
            changed_records.append(rec)
            continue
        if _is_time_sensitive(question):
            rec["status"] = "skipped_time_sensitive"
            rec["learn_error"] = "time_sensitive"
            skipped += 1
            changed_records.append(rec)
            continue
        needs_research.append(rec)
    # Phase 1 — research + compose, in parallel. Pure work only.
    try:
        from . import config as _config
        workers = max(1, int(getattr(_config, "LEARNER_WORKERS", 3)))
    except Exception:
        workers = 3
    pres = []
    if needs_research:
        if len(needs_research) > 1 and workers > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=workers) as pool:
                pres = list(pool.map(
                    lambda r: _research_and_compose(r, _engine),
                    needs_research))
        else:
            pres = [_research_and_compose(r, _engine)
                    for r in needs_research]
    # Phase 2 — gates + verify + promote + expand, sequential, in
    # queue order. Single-threaded mutations, identical gates.
    for rec, pre in zip(needs_research, pres):
        question = (rec.get("question") or "").strip()
        if pre.get("outcome") != "ok":
            _fail(rec, pre["outcome"])
            failed += 1
            changed_records.append(rec)
            continue
        result = pre["result"]
        composed = pre["composed"]
        sources = result.get("sources") or []
        # The learner's verification applies the SAME
        # verbatim-overlap guard as the live composer: the
        # research evidence is passed so a verbatim dump
        # raises ValueError("verbatim_dump") and the record
        # fails with that reason instead of being promoted.
        try:
            promoted = verify_and_promote(
                rec, composed["answer"], sources,
                evidence=result.get("evidence"))
        except ValueError as ve:
            _fail(rec, str(ve) or "verify_failed")
            failed += 1
            changed_records.append(rec)
            continue
        try:
            rec.update(promoted)
            # Keep the per-language variants on the record too, so
            # the harvester (GET /v1/learn/export) can commit them
            # into the repo KB additions file with the answer.
            if composed.get("answer_ur_latn"):
                rec["answer_ur_latn"] = composed["answer_ur_latn"]
            if composed.get("answer_ur"):
                rec["answer_ur"] = composed["answer_ur"]
            entry = promote_to_kb(rec, composed, sources)
            if entry is not None:
                rec["status"] = "learned"
                rec["learned_at"] = time.strftime(
                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                rec["learn_error"] = None
                learned += 1
                # SELF-DRIVEN EXPANSION (selflearn3, owner order
                # 2026-12-20 ~08:15 PKT): grow the frontier from
                # this learn's evidence — new entities become new
                # topics through the same guards. (selflearn4: the
                # FULL extract is used now, not the 400-char slice
                # — expansion yielded ~0 topics from it.) Local
                # import: the module-level direction is self_learn
                # -> learn. Never raises; a failure here must never
                # lose the learn itself.
                try:
                    from . import self_learn as _self_learn
                    _self_learn.expand_from_evidence(
                        result.get("evidence_full")
                        or result.get("evidence") or "", question)
                except Exception:
                    pass
            approved += 1
            changed_records.append(rec)
        except Exception:
            _fail(rec, "promote_error")
            failed += 1
            changed_records.append(rec)
            continue
    if changed_records:
        # DURABLE PER-RECORD WRITES (selflearn3): only the records
        # this tick processed are upserted — O(processed), not
        # O(queue) — so the free Firestore write quota survives a
        # 24/7 learner. (selflearn4: only CHANGED records are
        # written, not the whole batch slice.) A record whose write
        # still fails after retry keeps its old (pending_review)
        # state in the cache, so the next tick re-researches +
        # re-promotes it (idempotent) instead of the learn
        # vanishing on restart. The returned learned count stays
        # honest: failed records do not count as learned.
        write_failed = write_records(changed_records)
        if write_failed:
            failed_norms = {(r.get("question_norm") or "").strip()
                            for r in write_failed}
            learned -= sum(
                1 for r in changed_records
                if r.get("status") == "learned"
                and (r.get("question_norm") or "").strip()
                in failed_norms)
    return {"processed": processed, "approved": approved,
            "learned": learned, "failed": failed, "skipped": skipped}
