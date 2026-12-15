"""Learning queue — PakGPT server (design §7.1, §7.3 POST /v1/learn).

An unknown question is QUEUED for research + admin approval — never
auto-written to the shared KB (poisoning risk; the owner's rule).

AUTO-LEARNING RULE (mandatory, ChatGPT follow-up audit 2026-12-13):
automatic learning does NOT mean saving every user statement into the
knowledge base without verification. A new fact enters the permanent
KB ONLY after verification — multi-source research, or admin approval
via this queue. This module ENFORCES that:
  - queue_question() stores status "pending_review" + verified False.
  - There is NO code path here that writes to the KB. The only
    promotion path is verify_and_promote(), which requires a verified
    answer AND >= 2 sources — and even then it only marks the queue
    record approved; the actual KB write is the admin's action (Admin
    Panel / Firestore `kb` collection). The server never writes
    kb.json, and no user statement reaches the KB unverified.
S3 moves this to Firestore `auto_learn_queue` with the Admin Panel
approve/reject flow; the record shape is identical so the migration is
a storage swap, not a redesign.

Record: {"install_id", "question", "language", "queued_at",
          "status": "pending_review", "verified": false,
          "answer": null, "source": null,
          "redacted": bool, "question_norm": str}
The stored "question" is the REDACTED text (K-1, MEM-FIX-12):
no forbidden span is ever queued unredacted, and the dedup key
"question_norm" is derived from the redacted text. Legacy records
written before K-1 carry no "redacted"/"question_norm" fields;
readers derive the norm from the stored question.
No chat history is stored here — only the queued question.
"""
import json
import os
import time

from . import config
from . import redact as redact_mod
from . import safety as safety_mod
from . import text_safety as text_safety_mod

# Round 2 durability: the queue used to live only at
# config.LEARN_QUEUE_PATH (data/learn_queue.jsonl inside the repo) and
# was wiped on every Railway redeploy (the repo is re-cloned). Now:
#   - LEARN_QUEUE_DIR env var points the queue at a PERSISTENT
#     directory (Railway Volume mounted at /data, or any local dir);
#     the queue file survives redeploys there.
#   - Without the env var the default repo path is used (same as
#     before — the existing tests monkeypatch config.LEARN_QUEUE_PATH
#     and still pass, because queue_path() reads it at call time).
#   - queue_question() dedups by normalized question text, so a
#     repeated unknown question does not spam the queue.
# Firestore (S3) is still the owner's step (FIRESTORE_ENABLED=1 +
# FIREBASE_SERVICE_ACCOUNT_JSON in Railway Variables); until then
# "disk" is the durable mode and health reports it.
_LEARN_QUEUE_FILENAME = "learn_queue.jsonl"


def queue_path() -> str:
    """Where the queue file lives (resolved on every call, so tests
    and env changes take effect without a restart)."""
    queue_dir = os.environ.get("LEARN_QUEUE_DIR")
    if queue_dir:
        return os.path.join(queue_dir, _LEARN_QUEUE_FILENAME)
    return config.LEARN_QUEUE_PATH


def queue_mode() -> str:
    """'disk' — the queue is a JSONL file on a persistent volume
    (or the repo default). 'firestore' once S3 lands."""
    return "disk"


def read_queue() -> list[dict]:
    """All queued records (bad lines skipped)."""
    path = queue_path()
    records: list[dict] = []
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
    return records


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
    }
    path = queue_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def verify_and_promote(record: dict, verified_answer: str,
                       sources: list) -> dict:
    """Approve a queued question for the KB — ONLY with verification.

    Requires a non-empty verified answer AND >= 2 independent sources.
    Anything less raises ValueError: the record stays pending_review.
    The promotion marks the queue record approved; the actual KB write
    is the admin's action (Admin Panel), never this module's.
    """
    if not verified_answer or not verified_answer.strip():
        raise ValueError("promotion needs a verified answer")
    if not sources or len(sources) < 2:
        raise ValueError("promotion needs >= 2 independent sources")
    record = dict(record)
    record["status"] = "approved"
    record["verified"] = True
    record["answer"] = verified_answer
    record["source"] = sources
    return record


def queue_count() -> int:
    return len(read_queue())


def approved_count() -> int:
    """Records already verified by the auto-learner (approved, with
    an answer) — waiting on the admin's KB promotion."""
    return sum(1 for r in read_queue() if r.get("status") == "approved")


def write_queue(records: list[dict]) -> None:
    """Rewrite the queue file with the given records (one JSON object
    per line). Used by the auto-learner to persist approvals. The
    write goes through a temp file + rename so a crash mid-write
    never corrupts the queue."""
    path = queue_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def process_pending(limit: int = 3) -> dict:
    """Background AUTO-LEARNER (owner order 2026-12-15 ~22:14 PKT):
    verify pending learn-queue records OUTSIDE the answer path.

    For each pending record (oldest first, at most `limit`): research
    the question with the dormant research engine, require status
    "ok" AND multi-source agreement (>= 2 independent origins
    carrying the claim) AND >= 2 distinct sources, then mark the
    record approved via verify_and_promote() and persist it. The KB
    write itself stays the ADMIN's action (Admin Panel) — this module
    never writes kb.json, and no user statement reaches the KB
    unverified (the standing VERIFIED-LEARNING-ONLY rule).

    The research engine is used here, in the worker, never in the
    answer path — the owner's research-off order covers answering,
    not learning. Never raises; returns
    {"processed": n, "approved": n, "failed": n}."""
    try:
        from . import research_engine as _engine
    except Exception:
        return {"processed": 0, "approved": 0, "failed": 0}
    records = read_queue()
    pending = [r for r in records
               if r.get("status") == "pending_review"]
    if not pending:
        return {"processed": 0, "approved": 0, "failed": 0}
    processed = approved = failed = 0
    changed = False
    for rec in pending[:max(1, limit)]:
        processed += 1
        question = (rec.get("question") or "").strip()
        if not question:
            failed += 1
            continue
        try:
            result = _engine.research_question(question)
        except Exception:
            failed += 1
            continue
        try:
            if result.get("status") != "ok":
                failed += 1
                continue
            if result.get("agreement") != "multi":
                failed += 1
                continue
            sources = result.get("sources") or []
            distinct = {s.get("url") or s.get("title")
                        for s in sources if s.get("url")
                        or s.get("title")}
            if len(distinct) < 2:
                failed += 1
                continue
            claim = result.get("claim") or ""
            if not claim:
                failed += 1
                continue
            promoted = verify_and_promote(rec, claim, sources)
            rec.update(promoted)
            approved += 1
            changed = True
        except Exception:
            failed += 1
            continue
    if changed:
        try:
            write_queue(records)
        except Exception:
            pass
    return {"processed": processed, "approved": approved,
            "failed": failed}
