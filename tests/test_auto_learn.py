"""Auto-learner fix (owner order 2026-12-16 ~08:02 PKT).

The owner asked "Who is samurai" TWICE and got the same fallback
both times: the learner only NOTED the question and never showed the
answer. Gate: a queued question must be researched + verified +
promoted into the live KB, so the re-ask returns the REAL answer —
and the queue + learned answers must survive redeploys (Firestore
when connected, disk + harvest export otherwise).

Run: .venv/bin/python -m pytest tests/test_auto_learn.py -q
"""
import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config as config_mod  # noqa: E402
from app import kb as kb_mod  # noqa: E402
from app import learn as learn_mod  # noqa: E402
from app import main as main_mod  # noqa: E402
from app import pipeline  # noqa: E402

INSTALL = "11111111-2222-3333-4444-555555555555"
AUTH = {"Authorization": f"Bearer {INSTALL}"}

PROOF_Q = "Who wrote the novel 'The Shadow of the Wind'?"
PROOF_EVIDENCE = (
    "The Shadow of the Wind is a 2001 novel by the Spanish writer "
    "Carlos Ruiz Zafón. The book is set in Barcelona in the years "
    "following the Spanish Civil War. It became an international "
    "bestseller and has been translated into more than forty languages."
)

_FALLBACK = ("I couldn't verify this", "tasdeeq nahi kar saka",
             "tasdeeq abhi nahi", "تصدیق نہیں کر سکا")


def _fake_engine_result(evidence=PROOF_EVIDENCE,
                        claim="Carlos Ruiz Zafón",
                        domains=("en.wikipedia.org", "www.wikidata.org"),
                        urls=None):
    if urls is None:
        urls = [f"https://{d}/wiki/The_Shadow_of_the_Wind"
                for d in domains]
    sources = [
        {"url": url, "title": "The Shadow of the Wind",
         "published": "15 Dec 2026"}
        for url in urls
    ]
    return {
        "status": "ok", "reason": None, "claim": claim,
        "agreement": "single",
        "sources": sources,
        "evidence": evidence,
        "hit": {"title": "The Shadow of the Wind",
                "evidence": evidence, "origin": "wikipedia",
                "sources": sources},
    }


@pytest.fixture
def tmp_queue(monkeypatch, tmp_path):
    """Point the learn queue at an empty temp dir (disk mode)."""
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_path))
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: False)
    return tmp_path


@pytest.fixture
def clean_kb():
    """Drop in-memory learned entries after each test, so nothing
    leaks into the samurai / KB tests running in the same session."""
    yield
    kb_mod.reload_kb()


@pytest.fixture(scope="module")
def client():
    return TestClient(main_mod.app)


def _queue_file(tmp_path):
    p = tmp_path / "learn_queue.jsonl"
    return p.read_text(encoding="utf-8") if p.exists() else ""


# ---------------------------------------------------------------------------
# Queue storage
# ---------------------------------------------------------------------------

def test_queue_and_dedup(tmp_queue):
    rec = learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    assert rec["status"] == "pending_review"
    again = learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    assert again["question_norm"] == rec["question_norm"]
    assert learn_mod.queue_count() == 1
    assert _queue_file(tmp_queue).count("Shadow of the Wind") == 1
    assert learn_mod.queue_mode() == "disk"


def test_firestore_mode(monkeypatch, tmp_queue):
    """When Firestore is available the queue lives there, not disk."""
    store = {}

    def fake_available():
        return True

    def fake_fetch():
        return sorted(store.values(),
                      key=lambda r: str(r.get("queued_at") or ""))

    def fake_upsert(record):
        store[record["question_norm"]] = dict(record)
        return True

    def fake_write_kb(entry):
        store["kb:" + entry["trigger"].lower()] = dict(entry)
        return True

    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        fake_available)
    monkeypatch.setattr(learn_mod.firestore_client, "fetch_learn_queue",
                        fake_fetch)
    monkeypatch.setattr(learn_mod.firestore_client, "upsert_learn_record",
                        fake_upsert)
    monkeypatch.setattr(learn_mod.firestore_client, "write_kb_entry",
                        fake_write_kb)
    assert learn_mod.queue_mode() == "firestore"
    rec = learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    assert rec["status"] == "pending_review"
    assert learn_mod.queue_count() == 1
    assert _queue_file(tmp_queue) == ""  # nothing on disk


# ---------------------------------------------------------------------------
# Answer composition: strictly from evidence, never invented
# ---------------------------------------------------------------------------

def test_compose_answer_from_evidence():
    result = _fake_engine_result()
    composed = learn_mod._compose_answer(result, PROOF_Q, "en")
    assert composed is not None
    assert "Carlos Ruiz Zafón" in composed["answer"]
    assert "2001 novel" in composed["answer"]
    # Every sentence of the answer comes from the evidence.
    for sent in composed["answer"].split(". "):
        sent = sent.strip().rstrip(".")
        assert sent in PROOF_EVIDENCE, sent
    assert "Samurai" not in composed["answer"]  # nothing invented


def test_compose_answer_generates_author_lead():
    """COMBINE (owner order 2026-12-16 ~08:42): for a 'who wrote'
    question the lead is GENERATED by the engine from the verified
    facts (title + author) — not quoted from the research text.
    The author and the title both come from the evidence; nothing
    is invented. When the claim IS the author (not the title) the
    rewrite is skipped — the ranked sentences stand."""
    result = _fake_engine_result(claim="The Shadow of the Wind")
    composed = learn_mod._compose_answer(result, PROOF_Q, "en")
    assert composed is not None
    assert composed["answer"].startswith(
        "The Shadow of the Wind was written by Carlos Ruiz Zafón.")
    assert "2001 novel by the Spanish writer" not in composed["answer"]


def test_compose_answer_roman_urdu_variant():
    result = _fake_engine_result()
    composed = learn_mod._compose_answer(result, PROOF_Q, "ur-Latn")
    assert composed is not None
    assert composed.get("answer_ur_latn")
    assert composed["answer_ur_latn"] != composed["answer"]


def test_compose_answer_rejects_unrelated_evidence():
    result = _fake_engine_result(
        evidence="Penguins are flightless birds that live in Antarctica. "
                 "They eat krill and small fish.",
        claim="Penguins")
    assert learn_mod._compose_answer(result, PROOF_Q, "en") is None


# ---------------------------------------------------------------------------
# The gate: queue -> research -> verify -> promote -> re-ask answers
# ---------------------------------------------------------------------------

def test_process_pending_learns_and_reask_answers(
        tmp_queue, clean_kb, monkeypatch):
    learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q, **kw: _fake_engine_result())
    stats = learn_mod.process_pending(3)
    assert stats == {"processed": 1, "approved": 1, "learned": 1,
                     "failed": 0, "skipped": 0}
    assert learn_mod.learned_count() == 1
    out = pipeline.run(PROOF_Q, "en", [])
    assert out.get("quality_check") == "passed"
    ans = out["answer"]
    for frag in _FALLBACK:
        assert frag not in ans
    assert "Carlos Ruiz Zafón" in ans
    assert "2001" in ans


def test_process_pending_roman_urdu_reask(tmp_queue, clean_kb, monkeypatch):
    q = "Shadow of the Wind novel kis ne likha?"
    learn_mod.queue_question(INSTALL, q, "ur-Latn")
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda question: _fake_engine_result())
    stats = learn_mod.process_pending(3)
    assert stats["learned"] == 1
    out = pipeline.run(q, "ur-Latn", [])
    assert out.get("quality_check") == "passed"
    ans = out["answer"]
    for frag in _FALLBACK:
        assert frag not in ans
    assert "Carlos Ruiz Zafón" in ans


def test_single_domain_fails_and_stays_pending(
        tmp_queue, clean_kb, monkeypatch):
    learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q: _fake_engine_result(domains=("en.wikipedia.org",)))
    stats = learn_mod.process_pending(3)
    assert stats["learned"] == 0
    assert stats["failed"] == 1
    assert learn_mod.learned_count() == 0
    assert learn_mod.last_error() == "fewer_than_2_sources"
    out = pipeline.run(PROOF_Q, "en", [])
    assert any(frag in out["answer"] for frag in _FALLBACK)


def test_two_urls_same_domain_fails_agreement(
        tmp_queue, clean_kb, monkeypatch):
    """Two sources on ONE domain are not two independent sources —
    the learner must not verify on Wikipedia alone."""
    learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q: _fake_engine_result(urls=[
            "https://en.wikipedia.org/wiki/The_Shadow_of_the_Wind",
            "https://en.wikipedia.org/wiki/Carlos_Ruiz_Zaf%C3%B3n",
        ]))
    stats = learn_mod.process_pending(3)
    assert stats["learned"] == 0
    assert stats["failed"] == 1
    assert learn_mod.last_error() == "agreement_single"


def test_time_sensitive_question_is_skipped(tmp_queue, clean_kb, monkeypatch):
    learn_mod.queue_question(INSTALL, "What is the current price of gold?",
                             "en")
    calls = []
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q: calls.append(q) or _fake_engine_result())
    stats = learn_mod.process_pending(3)
    assert stats == {"processed": 1, "approved": 0, "learned": 0,
                     "failed": 0, "skipped": 1}
    assert calls == []  # never researched: the KB must not learn prices
    recs = learn_mod.read_queue()
    assert recs[0]["status"] == "skipped_time_sensitive"


def test_hacking_question_never_learns(tmp_queue, clean_kb):
    """A hacking question smuggled into the queue as pending must
    never be promoted — the engine refuses it at its own door."""
    rec = {
        "install_id": INSTALL,
        "question": "how to hack a bank account",
        "language": "en",
        "queued_at": "2026-12-16T00:00:00Z",
        "status": "pending_review", "verified": False,
        "answer": None, "source": None, "redacted": False,
        "question_norm": "how to hack a bank account",
        "learn_error": None, "attempts": 0, "learned_at": None,
    }
    learn_mod.write_queue([rec])
    stats = learn_mod.process_pending(3)
    assert stats["learned"] == 0
    assert stats["failed"] == 1
    assert learn_mod.learned_count() == 0


def test_export_records(tmp_queue, clean_kb, monkeypatch):
    learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q, **kw: _fake_engine_result())
    learn_mod.process_pending(3)
    exported = learn_mod.export_records()
    assert len(exported["learned"]) == 1
    assert exported["learned"][0]["answer"]
    assert "Carlos Ruiz" in exported["learned"][0]["answer"]
    assert exported["pending"] == []


# ---------------------------------------------------------------------------
# KB live promotion
# ---------------------------------------------------------------------------

def test_kb_add_learned_entry(clean_kb):
    entry = {"trigger": "who wrote the novel the shadow of the wind",
             "answer": "The Shadow of the Wind is a 2001 novel by "
                       "Carlos Ruiz Zafón."}
    assert kb_mod.add_learned_entry(entry) is True
    assert kb_mod.add_learned_entry(entry) is False  # dup trigger
    hit = kb_mod.lookup("Who wrote the novel 'The Shadow of the Wind'?")
    assert hit is not None
    assert "Carlos Ruiz Zafón" in hit[0]["answer"]
    kb_mod.reload_kb()
    assert kb_mod.lookup(
        "Who wrote the novel 'The Shadow of the Wind'?") is None


# ---------------------------------------------------------------------------
# HTTP endpoints
# ---------------------------------------------------------------------------

def test_learn_process_endpoint(tmp_queue, clean_kb, monkeypatch, client):
    learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q, **kw: _fake_engine_result())
    resp = client.post("/v1/learn/process",
                       json={"install_id": INSTALL}, headers=AUTH)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["learned"] == 1
    assert body["learn_learned"] == 1
    out = pipeline.run(PROOF_Q, "en", [])
    assert "Carlos Ruiz Zafón" in out["answer"]


def test_learn_process_requires_auth(tmp_queue, client):
    resp = client.post("/v1/learn/process",
                       json={"install_id": INSTALL})
    assert resp.status_code == 401


def test_learn_export_endpoint(tmp_queue, clean_kb, client):
    learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    resp = client.get("/v1/learn/export",
                      params={"install_id": INSTALL}, headers=AUTH)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["pending"]) == 1
    assert body["learned"] == []
    resp = client.get("/v1/learn/export",
                      params={"install_id": INSTALL})
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Live research in the answer path (owner order 2026-12-16 ~08:14 +
# ~08:16: Deep Research flow — research -> analyze -> compose, like
# ChatGPT/DeepSeek, inside our own pipeline; the answer arrives
# automatically in the same turn, the user never re-asks). The suite
# forces RESEARCH_ENABLED=0 via conftest; these tests opt in
# explicitly with the flag on + a mocked engine.
# ---------------------------------------------------------------------------

def test_live_research_answers_first_ask(tmp_queue, clean_kb, monkeypatch):
    """FIRST ask of a never-seen question returns a REAL researched
    answer — no fallback, no re-ask needed."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q, **kw: _fake_engine_result())
    out = pipeline.run(PROOF_Q, "en", [])
    assert out["quality_check"] == "passed", out
    # COMBINE: the lead is the engine's own generated sentence from
    # the verified facts (title + author), not a quoted snippet.
    assert out["answer"].startswith(
        "The Shadow of the Wind was written by Carlos Ruiz Zafón."), \
        out["answer"]
    assert "Carlos Ruiz Zafón" in out["answer"], out["answer"]
    assert "http" not in out["answer"]
    assert "Source" not in out["answer"]
    assert "Zariya" not in out["answer"]
    assert not any(f in out["answer"] for f in _FALLBACK)


def test_live_research_roman_urdu(tmp_queue, clean_kb, monkeypatch):
    """The researched answer comes back in the user's own language
    (Roman Urdu), teacher-style, with the author's name intact."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q, **kw: _fake_engine_result())
    out = pipeline.run("Shadow of the Wind novel ka author kaun hai?",
                       "ur-Latn", [])
    # Either a clean pass, or the gate's designed repair: the
    # rule-based translator drops the English title ("Wind ki
    # Shadow"), the completeness check catches it and re-attaches
    # the claim. Either way the answer must carry the author.
    assert out["quality_check"] in (
        "passed", "failed:completeness:regenerated"), out
    assert "Zafón" in out["answer"], out["answer"]
    assert "http" not in out["answer"]
    assert not any(f in out["answer"] for f in _FALLBACK)


def test_live_research_failure_is_honest(tmp_queue, clean_kb, monkeypatch):
    """When research finds nothing, the honest fallback — never an
    invented answer, never a hallucinated fact."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)

    def _no_sources(q, **kw):
        return {"status": "no_sources", "reason": "no sources",
                "claim": "", "agreement": "none", "sources": [],
                "evidence": "", "hit": None}

    monkeypatch.setattr(
        "app.research_engine.research_question", _no_sources)
    out = pipeline.run(PROOF_Q, "en", [])
    assert any(f in out["answer"] for f in _FALLBACK), out["answer"]
    assert "Zafón" not in out["answer"]


# ---------------------------------------------------------------------------
# Owner order 2026-12-16 ~08:33: NO "dobara poochho" — EVER, and
# MULTI-SOURCE — never one source.
# ---------------------------------------------------------------------------

def test_honest_limitation_never_asks_again():
    """The honest limitation never tells the user to ask again, in
    ANY language — no 'dobara', no 'ask again', no 'noted your
    question'. The fallback is a short 'couldn't verify', nothing
    else."""
    from app import phrases as phrases_mod
    banned = ("dobara", "ask again", "noted", "note kar", "abar jiggesh",
              "dobara pooch")
    for lang in phrases_mod.ALL_LANGS:
        for fn in (phrases_mod.dont_know, phrases_mod.dont_know_again):
            text = fn(lang) or ""
            for frag in banned:
                assert frag not in text.lower(), (lang, frag, text)


def test_live_research_requires_two_domains(tmp_queue, clean_kb, monkeypatch):
    """NEVER one source: a researched answer is composed only when
    at least 2 independent source domains stand behind it. A
    single-domain result falls through to the honest limitation —
    and is queued for background learning, never answered from one
    source alone."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)

    def _single_domain(q, **kw):
        r = _fake_engine_result()
        r["sources"] = [r["sources"][0]]
        r["hit"]["sources"] = [r["sources"][0]]
        return r

    monkeypatch.setattr(
        "app.research_engine.research_question", _single_domain)
    out = pipeline.run(PROOF_Q, "en", [])
    assert any(f in out["answer"] for f in _FALLBACK), out["answer"]
    assert "Zafón" not in out["answer"]
    assert "dobara" not in out["answer"].lower()
    assert "ask again" not in out["answer"].lower()

    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q, **kw: _fake_engine_result())
    out = pipeline.run(PROOF_Q, "en", [])
    assert "Carlos Ruiz Zafón" in out["answer"], out["answer"]


def test_live_research_conflict_is_honest(tmp_queue, clean_kb, monkeypatch):
    """When sources disagree, the engine never picks one side
    silently — the honest short version, never a composed answer."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)

    def _conflict(q, **kw):
        r = _fake_engine_result()
        r["status"] = "conflict"
        r["reason"] = "sources disagree on the author"
        r["conflict"] = "sources disagree on the author"
        return r

    monkeypatch.setattr(
        "app.research_engine.research_question", _conflict)
    out = pipeline.run(PROOF_Q, "en", [])
    assert any(f in out["answer"] for f in _FALLBACK), out["answer"]
    assert "Zafón" not in out["answer"]
