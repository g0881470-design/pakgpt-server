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
          "answer": null, "source": null}
No chat history is stored here — only the queued question.
"""
import json
import os
import time

from . import config
from . import safety as safety_mod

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
    # HARD BAN — NO AI HACKER (owner's order 2026-12-13 ~21:43 PKT,
    # permanent): a hacking question is NEVER queued — it must not
    # reach the KB through the approval queue either. The caller
    # ignores the return value, so a refusal record is safe.
    if safety_mod.is_hacking_request(question):
        return {"install_id": install_id, "question": question,
                "language": language, "status": "refused_hacking",
                "verified": False, "answer": None, "source": None}
    # Dedup: the same question (case/space-insensitive) is already
    # queued — return the existing record instead of appending a
    # second copy.
    norm = " ".join(question.split()).lower()
    for existing in read_queue():
        if " ".join(str(existing.get("question", "")).split()).lower() == norm:
            return existing
    record = {
        "install_id": install_id,
        "question": question,
        "language": language,
        "queued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "pending_review",
        "verified": False,
        "answer": None,
        "source": None,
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
