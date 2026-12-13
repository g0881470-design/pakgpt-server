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


def queue_question(install_id: str, question: str, language: str) -> dict:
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
    os.makedirs(os.path.dirname(config.LEARN_QUEUE_PATH), exist_ok=True)
    with open(config.LEARN_QUEUE_PATH, "a", encoding="utf-8") as f:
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
    try:
        with open(config.LEARN_QUEUE_PATH, encoding="utf-8") as f:
            return sum(1 for _ in f)
    except FileNotFoundError:
        return 0
