"""SFT bank — the server-side training feed (owner order 2026-12-16
~11:49 PKT: training through the server + self-training roadmap).

Every answer the auto-learner VERIFIES and promotes into the KB is
also proposed here as one training row in the exact chat format the
1B training builder consumes — so the next fine-tune trains on what
the live engine actually learned. Guards: only verified answers
reach the bank (the upstream verifier already refused verbatim
dumps, identity questions and time-sensitive facts); rows dedupe
by question; empty/too-long answers are refused; nothing raises.

Run: .venv/bin/python -m pytest tests/test_sft_bank.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import kb as kb_mod  # noqa: E402
from app import learn as learn_mod  # noqa: E402
from app import sft_bank as sft_mod  # noqa: E402

INSTALL = "11111111-2222-3333-4444-555555555555"

PROOF_Q = "Who wrote the novel 'The Shadow of the Wind'?"
PROOF_A = ("The Shadow of the Wind is a 2001 novel by the Spanish "
           "writer Carlos Ruiz Zafón.")
IDENTITY_Q = "Aapko bnaya kaisy gaya hy Bhai Jan aur konsa tool use Kiya gya tha"


@pytest.fixture
def tmp_bank(monkeypatch, tmp_path):
    """Point the SFT bank at an empty temp dir (disk mode)."""
    monkeypatch.setenv("SFT_BANK_DIR", str(tmp_path))
    monkeypatch.setattr(sft_mod.firestore_client, "available",
                        lambda: False)
    return tmp_path


@pytest.fixture
def clean_kb():
    yield
    kb_mod.reload_kb()


def _bank_file(tmp_path):
    p = tmp_path / "sft_bank.jsonl"
    return p.read_text(encoding="utf-8") if p.exists() else ""


# ---------------------------------------------------------------------------
# Row shape — must match the 1B training export exactly
# ---------------------------------------------------------------------------

def test_propose_row_matches_training_format(tmp_bank):
    row = sft_mod.propose(PROOF_Q, "en", PROOF_A)
    assert row is not None
    assert row["family"] == "LEARNED"
    assert row["language"] == "en"
    assert row["id"].startswith("learned-")
    msgs = row["messages"]
    assert [m["role"] for m in msgs] == ["system", "user", "assistant"]
    assert "The Unknown Interactive" in msgs[0]["content"]
    assert "Never paste raw research" in msgs[0]["content"]
    assert msgs[1]["content"] == PROOF_Q
    assert msgs[2]["content"] == PROOF_A
    assert sft_mod.count() == 1
    assert "Shadow of the Wind" in _bank_file(tmp_bank)


def test_propose_dedupes_same_question(tmp_bank):
    sft_mod.propose(PROOF_Q, "en", PROOF_A)
    again = sft_mod.propose("  who wrote the novel 'The Shadow of the Wind'? ",
                            "en", PROOF_A)
    assert again is not None
    assert sft_mod.count() == 1
    # One row only ("Shadow of the Wind" appears in both the
    # question and the answer of that single row, so count lines).
    assert len(_bank_file(tmp_bank).strip().splitlines()) == 1


def test_propose_refuses_empty_and_too_long(tmp_bank):
    assert sft_mod.propose("", "en", PROOF_A) is None
    assert sft_mod.propose(PROOF_Q, "en", "") is None
    assert sft_mod.propose(PROOF_Q, "en", "x" * 2001) is None
    assert sft_mod.count() == 0


def test_propose_never_raises(tmp_bank, monkeypatch):
    monkeypatch.setattr(sft_mod, "_disk_append",
                        lambda row: (_ for _ in ()).throw(OSError("disk")))
    row = sft_mod.propose(PROOF_Q, "en", PROOF_A)
    assert row is not None  # row built; storage failure swallowed
    assert sft_mod.count() == 0


# ---------------------------------------------------------------------------
# Promotion hook — verified learn -> KB + one SFT row
# ---------------------------------------------------------------------------

def test_promote_to_kb_also_banks_row(tmp_bank, clean_kb, monkeypatch):
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_bank))
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: False)
    record = {"question": PROOF_Q, "language": "en"}
    composed = {"answer": PROOF_A}
    entry = learn_mod.promote_to_kb(record, composed, [])
    assert entry is not None
    assert sft_mod.count() == 1
    row = sft_mod.read_rows()[0]
    assert row["messages"][1]["content"] == PROOF_Q
    assert row["messages"][2]["content"] == PROOF_A


def test_promote_to_kb_banks_roman_urdu_answer(tmp_bank, clean_kb,
                                              monkeypatch):
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_bank))
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: False)
    record = {"question": "The Shadow of the Wind kis ne likhi?",
              "language": "ur-Latn"}
    composed = {"answer": PROOF_A,
                "answer_ur_latn": "The Shadow of the Wind Carlos Ruiz Zafón ne likhi thi."}
    learn_mod.promote_to_kb(record, composed, [])
    row = sft_mod.read_rows()[0]
    assert row["language"] == "ur-Latn"
    assert "Zafón" in row["messages"][2]["content"]
    assert row["messages"][2]["content"] != PROOF_A


def test_promote_to_kb_refuses_identity_no_row(tmp_bank, clean_kb,
                                              monkeypatch):
    """Defense in depth: even if a caller skips the upstream
    identity guards, promote_to_kb must never KB-promote — and
    never bank — an identity question (poisoned-learn rule)."""
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_bank))
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: False)
    record = {"question": IDENTITY_Q, "language": "ur-Latn"}
    composed = {"answer": "Some tool built me."}
    assert learn_mod.promote_to_kb(record, composed, []) is None
    assert sft_mod.count() == 0


def test_rejected_dump_count(tmp_bank, monkeypatch):
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_bank))
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: False)
    # Baseline-relative: the fast-path dump counter is process
    # lifetime (a dump refused by record_learned in an earlier
    # test in this session still counts), so assert the delta
    # from the queue-scan record, not an absolute 0.
    before = learn_mod.rejected_dump_count()
    rec = learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    learn_mod._fail(rec, "verbatim_dump")
    learn_mod.write_queue([rec])
    assert learn_mod.rejected_dump_count() == before + 1
