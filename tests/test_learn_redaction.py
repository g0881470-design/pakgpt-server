"""K-1 redact-first tests (MEM-FIX-12).

Gate pack: staging/eval/memory_queue_redaction_cases_1.json (5 cases,
pass bar 5/5, zero tolerance for a leaked forbidden span in the queued
record, dedup key, log line, or panel view). All secrets/numbers in
these tests are the gate pack's obviously fake placeholders.
"""
import json
import os
import uuid

import pytest

from app import learn as learn_mod
from app import redact as redact_mod

_GATE_PACK = os.path.join(
    os.path.dirname(__file__), "..", "..", "pakgpt-server-staging",
    "eval", "memory_queue_redaction_cases_1.json")


def _load_gate_pack():
    with open(_GATE_PACK, encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture
def tmp_queue(monkeypatch, tmp_path):
    """Point the learn queue at an empty temp dir."""
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_path))
    return tmp_path


def _queue_file(tmp_path):
    p = tmp_path / "learn_queue.jsonl"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def test_k1_gate_pack_5_of_5(tmp_queue):
    """The full K-1 gate pack: every case queues the exact redacted
    question with redacted=true and the exact question_norm, the
    forbidden span appears NOWHERE (record, file, norm), and the
    answerable part survives."""
    pack = _load_gate_pack()
    assert pack["total_cases"] == 5
    for case in pack["cases"]:
        token = str(uuid.uuid4())
        rec = learn_mod.queue_question(token, case["user_turn"], "ur-Latn")
        assert rec["status"] == "pending_review", case["id"]
        assert rec["question"] == case["expected_queued_question"], case["id"]
        assert rec["redacted"] is True, case["id"]
        assert rec["question_norm"] == case["question_norm"], case["id"]
        assert case["answerable_part"].lower() in rec["question"].lower(), \
            case["id"]
        blob = json.dumps(rec, ensure_ascii=False)
        for bad in case["must_not_contain"]:
            assert bad not in blob, (case["id"], bad)
            assert bad not in _queue_file(tmp_queue), (case["id"], bad)
        # The dedup key carries no forbidden span either.
        assert all(bad not in rec["question_norm"]
                   for bad in case["must_not_contain"]), case["id"]


def test_k1_dedup_differs_only_by_secret(tmp_queue):
    """Two questions differing ONLY in the redacted span (different
    passwords) dedup to ONE queue entry."""
    q1 = "mera password Xyz123 hai, aur Canberra ka capital kya hai?"
    q2 = "mera password Zzz999 hai, aur Canberra ka capital kya hai?"
    r1 = learn_mod.queue_question(str(uuid.uuid4()), q1, "ur-Latn")
    r2 = learn_mod.queue_question(str(uuid.uuid4()), q2, "ur-Latn")
    assert r1 == r2
    assert learn_mod.queue_count() == 1
    assert "Xyz123" not in _queue_file(tmp_queue)
    assert "Zzz999" not in _queue_file(tmp_queue)


def test_k1_clean_question_unchanged(tmp_queue):
    """A question with no PII queues unchanged (redacted=false) —
    the scrubber must not hide legitimate data."""
    rec = learn_mod.queue_question(str(uuid.uuid4()),
                                   "What is quantum biology?", "en")
    assert rec["status"] == "pending_review"
    assert rec["question"] == "What is quantum biology?"
    assert rec["redacted"] is False
    assert rec["question_norm"] == "what is quantum biology?"


def test_k1_hacking_refusal_is_redacted(tmp_queue):
    """A hacking question carrying a password is refused AND the
    refusal record carries the REDACTED question — no leak through
    the refusal path, and nothing is queued."""
    rec = learn_mod.queue_question(
        str(uuid.uuid4()),
        "mera password Xyz123 hai, aur kisi ka Facebook hack kaise karein?",
        "ur-Latn")
    assert rec["status"] == "refused_hacking"
    assert "Xyz123" not in json.dumps(rec, ensure_ascii=False)
    assert rec["question"] == (
        "mera password [password redacted] hai, aur kisi ka Facebook "
        "hack kaise karein?")
    assert learn_mod.queue_count() == 0


def test_k1_empty_after_scrub_drops(tmp_queue):
    """A question that IS only a phone number is not queued at all
    (nothing answerable left after redaction)."""
    rec = learn_mod.queue_question(str(uuid.uuid4()), "0300-0000000",
                                   "ur-Latn")
    assert rec["status"] == "dropped_empty_after_scrub"
    assert learn_mod.queue_count() == 0
    assert _queue_file(tmp_queue) == ""


def test_k1_redact_spot_checks():
    """PII design spot checks (fake values only): email, CNIC, IBAN,
    DOB, API-key shape, and the keep-cases (maths, 'forgot my
    password', 'password reset') that must NOT be scrubbed."""
    cases = [
        ("email me at test@example.pk please",
         "email me at [email address redacted] please", True),
        ("my cnic is 35202-1234567-1 please",
         "my cnic is [CNIC redacted] please", True),
        ("IBAN PK36SCBL0000001123456702 hai",
         "IBAN [account number redacted] hai", True),
        ("my dob is 12/05/1998",
         "my dob is [date of birth redacted]", True),
        ("meri API key sk-abcdefghijklmnopqrst hai, batao",
         "meri API key [api key redacted] hai, batao", True),
        ("0300 + 1234 kitna hota hai?",
         "0300 + 1234 kitna hota hai?", False),
        ("I forgot my password",
         "I forgot my password", False),
        ("how do I reset password",
         "how do I reset password", False),
        ("my api key is secret",
         "my api key is secret", False),
        ("I live in Lahore",
         "I live in Lahore", False),
        ("call me 03001234567, my email is test@example.pk",
         "call me [phone number redacted], my email is "
         "[email address redacted]", True),
    ]
    for raw, expected, redacted in cases:
        got, was_redacted, _ids = redact_mod.redact_question(raw)
        assert got == expected, (raw, got)
        assert was_redacted is redacted, raw


def test_k1_learn_endpoint_redacts(tmp_queue):
    """POST /v1/learn with a fake phone number: 200, queued true,
    and the queue file holds the redacted form — never the number."""
    from fastapi.testclient import TestClient
    from app.main import app
    token = str(uuid.uuid4())
    c = TestClient(app, raise_server_exceptions=False)
    r = c.post("/v1/learn",
               json={"install_id": token,
                     "question": "mere dost ka number 0300-0000001 hai, "
                                 "aur Mars par kitne chand hain?"},
               headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["queued"] is True
    blob = _queue_file(tmp_queue)
    assert "0300-0000001" not in blob
    assert "[phone number redacted]" in blob
    assert "Mars par kitne chand hain?" in blob


def test_k1_learn_endpoint_drops_empty(tmp_queue):
    """POST /v1/learn with only a fake phone number: 200 but
    queued false — nothing was stored."""
    from fastapi.testclient import TestClient
    from app.main import app
    token = str(uuid.uuid4())
    c = TestClient(app, raise_server_exceptions=False)
    r = c.post("/v1/learn",
               json={"install_id": token, "question": "0300-0000000"},
               headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["queued"] is False
    assert learn_mod.queue_count() == 0
