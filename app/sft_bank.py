# SFT bank — the server-side training feed (owner order 2026-12-16
# ~11:49 PKT: "training through the server" + self-training roadmap).
#
# Every answer the auto-learner VERIFIES and promotes into the KB is
# ALSO proposed here as one training row in the exact chat format the
# 1B training builder consumes (same system prompt, same fields as
# ~/workspace/pakgpt-model-training/kb-sft-data.jsonl), so the next
# fine-tune can be trained on what the live engine actually learned.
#
# This is the closest real version of "self-training" on the server:
#   learner proposes row -> verification guards already ran upstream
#   (multi-source, composed, no verbatim dump, never identity,
#   never time-sensitive) -> row lands in the bank -> the training
#   builder merges it into the next SFT dataset -> next fine-tune.
#
# What it is NOT: neural training itself. Full model training needs
# a GPU (Colab) and cannot run on the Railway free tier (no GPU,
# tiny RAM). The bank is the server-side half; the Colab notebook
# is the training half. Neither half pretends to be the other.
#
# Durability mirrors the learn queue: Firestore collection
# `sft_bank` when connected (survives redeploys), else disk JSONL
# under SFT_BANK_DIR / the learn-queue data dir (wiped on redeploy
# without a persistent volume — same caveat as the learn queue).
# Rows are deduped by normalized question; a row is never written
# twice. Never raises.

import hashlib
import json
import os

from . import config
from . import firestore_client

# Must stay byte-identical to the system prompt used by the 1B
# training export (kb-sft-data.jsonl) so bank rows merge cleanly.
SYSTEM_PROMPT = (
    "You are Pak Nexus AI, a friendly and intelligent AI assistant made "
    "by The Unknown Interactive (CEO Muzamil Hussain Gupchani). "
    "Answer in the same language the user writes in — Roman Urdu, "
    "Urdu script, English, Sindhi, Saraiki, Punjabi, Pashto or "
    "Balochi. Be natural, like a friend and a teacher. Never paste "
    "raw research, never add links, never guess a number you do "
    "not know."
)

_COLLECTION = "sft_bank"
_FILENAME = "sft_bank.jsonl"
_FAMILY = "LEARNED"
_MAX_ANSWER_CHARS = 2000


def _norm(question: str) -> str:
    return " ".join((question or "").strip().lower().split())


def _row_id(question: str) -> str:
    return "learned-" + hashlib.sha1(
        _norm(question).encode("utf-8")).hexdigest()[:12]


def bank_path() -> str:
    """Disk path for the SFT bank JSONL."""
    bank_dir = os.environ.get("SFT_BANK_DIR")
    if bank_dir:
        return os.path.join(bank_dir, _FILENAME)
    return os.path.join(os.path.dirname(config.LEARN_QUEUE_PATH),
                        _FILENAME)


def _row(question: str, language: str, answer: str) -> dict:
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": question.strip()},
            {"role": "assistant", "content": answer.strip()},
        ],
        "language": language or "en",
        "family": _FAMILY,
        "id": _row_id(question),
    }


def _disk_rows() -> list:
    try:
        path = bank_path()
        if not os.path.exists(path):
            return []
        rows = []
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows
    except Exception:
        return []


def _disk_has(row_id: str) -> bool:
    return any(r.get("id") == row_id for r in _disk_rows())


def _disk_append(row: dict) -> bool:
    try:
        path = bank_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False


def propose(question: str, language: str, answer: str):
    """Propose one VERIFIED learned Q&A as a training row.

    Callers must only pass answers that already passed the learner
    verification (multi-source, composed, no verbatim dump, never
    identity, never time-sensitive). This function still refuses
    empty/too-long answers and dedupes — a second proposal of the
    same question returns the existing row, never a duplicate.
    Returns the row dict, or None when refused. Never raises."""
    try:
        question = (question or "").strip()
        answer = (answer or "").strip()
        if not question or not answer:
            return None
        if len(answer) > _MAX_ANSWER_CHARS:
            return None
        row = _row(question, language, answer)
        if firestore_client.available():
            try:
                if firestore_client.doc_get(_COLLECTION, row["id"]):
                    return row
                firestore_client.doc_set(_COLLECTION, row["id"], row)
                return row
            except Exception:
                pass
        if _disk_has(row["id"]):
            return row
        try:
            _disk_append(row)
        except Exception:
            pass
        return row
    except Exception:
        return None


def remove(question: str) -> bool:
    """Remove one banked training row, by question.

    POISON REMOVAL (owner order 2026-12-16 ~14:42 PKT): the two
    TikTok/song poison learns were proposed to the bank — a row
    here would flow into the 1B model training data even after
    the KB entry is gone. learn.remove_learned() calls this so a
    poisoned learn is removed everywhere at once. Deletes the
    Firestore doc when connected AND rewrites the disk JSONL
    without the row (tmp + os.replace, so a crash cannot corrupt
    the bank). Returns True when a row was removed. Never raises.
    """
    try:
        row_id = _row_id(question)
        removed = False
        if firestore_client.available():
            try:
                if firestore_client.doc_get(_COLLECTION, row_id):
                    firestore_client.doc_delete(_COLLECTION, row_id)
                    removed = True
            except Exception:
                pass
        try:
            path = bank_path()
            if os.path.exists(path):
                rows = _disk_rows()
                kept = [r for r in rows if r.get("id") != row_id]
                if len(kept) != len(rows):
                    tmp = path + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as fh:
                        for r in kept:
                            fh.write(json.dumps(r, ensure_ascii=False)
                                     + "\n")
                    os.replace(tmp, path)
                    removed = True
        except Exception:
            pass
        return removed
    except Exception:
        return False


def count() -> int:
    """Total banked training rows (Firestore when connected)."""
    try:
        if firestore_client.available():
            try:
                return len(firestore_client.collection_docs(_COLLECTION))
            except Exception:
                pass
        return len(_disk_rows())
    except Exception:
        return 0


def read_rows(limit: int = 1000) -> list:
    """Banked rows, oldest first, capped for the export endpoint."""
    try:
        if firestore_client.available():
            try:
                docs = firestore_client.collection_docs(_COLLECTION)
                rows = sorted(docs, key=lambda d: d.get("id", ""))
                return rows[:limit]
            except Exception:
                pass
        return _disk_rows()[:limit]
    except Exception:
        return []
