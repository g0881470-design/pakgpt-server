"""Learning queue — PakGPT server (design §7.1, §7.3 POST /v1/learn).

An unknown question is QUEUED for research + admin approval — never
auto-written to the shared KB (poisoning risk; the owner's rule).
S1 storage is a local JSONL queue file (data/learn_queue.jsonl).
S3 moves this to Firestore `auto_learn_queue` with the Admin Panel
approve/reject flow; the record shape is identical so the migration is
a storage swap, not a redesign.

Record: {"install_id", "question", "language", "queued_at",
          "status": "queued", "answer": null, "source": null}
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
        "status": "queued",
        "answer": None,
        "source": None,
    }
    os.makedirs(os.path.dirname(config.LEARN_QUEUE_PATH), exist_ok=True)
    with open(config.LEARN_QUEUE_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def queue_count() -> int:
    try:
        with open(config.LEARN_QUEUE_PATH, encoding="utf-8") as f:
            return sum(1 for _ in f)
    except FileNotFoundError:
        return 0
