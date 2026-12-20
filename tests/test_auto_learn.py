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

# Deploy G G1: an unverifiable question no longer gets the bare
# limitation — it gets the guided reply (honest + a question back).
# Owner order 2026-12-16 ~09:27: the guide is INVISIBLE — it never
# names the mechanism (no "researching", no "learning"). Tests
# below assert the guide shape, not the bare fallback.
_GUIDE_EN = "I don't have a verified answer for that yet"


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


def test_auto_learn_runs_every_minute():
    """Owner order 2026-12-16 ~09:27: the learner runs
    CONTINUOUSLY — every minute, all day ("har minute seekhta
    rahe"). The worker loop in main.py never stops while the
    server runs; the default cadence is 60 seconds."""
    from app import config as config_mod
    assert config_mod.AUTO_LEARN_ENABLED is True
    # 10s cadence (SPEEDUP #3, owner order 2026-12-20 ~17:53 PKT:
    # 1,000+ learns per 30 min — was 30s in selflearn4, 60s before
    # that). The 30s sleep was pure idle: measured live 18:02 PKT,
    # tick cycle ~41s (30s sleep + ~11s work), ~380 researched/hour.
    assert config_mod.AUTO_LEARN_INTERVAL_S == 10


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
    # Deploy G G1 guide, not the bare limitation — and still no
    # fabricated claim from the single source.
    assert _GUIDE_EN in out["answer"], out["answer"]
    assert out["answer"].rstrip().endswith("?")
    # Invisible (owner order 2026-12-16 ~09:27): the guide never
    # names research or learning.
    assert "research" not in out["answer"].lower()
    assert "learn" not in out["answer"].lower()
    assert "Zafón" not in out["answer"]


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
    # Deploy G G1 guide: honest, no invented answer.
    assert _GUIDE_EN in out["answer"], out["answer"]
    assert out["answer"].rstrip().endswith("?")
    # Invisible (owner order 2026-12-16 ~09:27): the guide never
    # names research or learning.
    assert "research" not in out["answer"].lower()
    assert "learn" not in out["answer"].lower()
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
    # Deploy G G1 guide: never answered from one source alone,
    # never "ask again".
    assert _GUIDE_EN in out["answer"], out["answer"]
    assert out["answer"].rstrip().endswith("?")
    # Invisible (owner order 2026-12-16 ~09:27): the guide never
    # names research or learning.
    assert "research" not in out["answer"].lower()
    assert "learn" not in out["answer"].lower()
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
    # Deploy G G1 guide: never picks one side silently.
    assert _GUIDE_EN in out["answer"], out["answer"]
    assert out["answer"].rstrip().endswith("?")
    # Invisible (owner order 2026-12-16 ~09:27): the guide never
    # names research or learning.
    assert "research" not in out["answer"].lower()
    assert "learn" not in out["answer"].lower()
    assert "Zafón" not in out["answer"]


# ---------------------------------------------------------------------------
# Deploy G learner boost (owner order 2026-12-16 ~10:00 PKT):
# /v1/health proved the background learner NEVER RAN — enabled=true
# but last_run=null, processed=0, learned=0, queue=0, kb_docs stuck
# at 5,194. The queue only filled on dead-ends, so a model that
# answers most questions learned NOTHING. The fix: a verified
# researched answer is promoted into the KB AT ONCE (live path),
# and the worker loop records a heartbeat every tick so health
# proves it is alive even with an empty queue.
# ---------------------------------------------------------------------------

_AMBER_Q = "Who wrote the novel 'The Amber Citadel'?"
_AMBER_EVIDENCE = (
    "The Amber Citadel is a 2019 novel by the British writer "
    "Elena Marsh. It was published in London in 2019 and became a "
    "bestseller in the United Kingdom."
)


def _amber_engine_result():
    sources = [
        {"url": "https://en.wikipedia.org/wiki/The_Amber_Citadel",
         "title": "The Amber Citadel", "published": "15 Dec 2026"},
        {"url": "https://www.wikidata.org/wiki/Q999",
         "title": "The Amber Citadel", "published": "15 Dec 2026"},
    ]
    return {
        "status": "ok", "reason": None, "claim": "Elena Marsh",
        "agreement": "single", "sources": sources,
        "evidence": _AMBER_EVIDENCE,
        "hit": {"title": "The Amber Citadel",
                "evidence": _AMBER_EVIDENCE, "origin": "wikipedia",
                "sources": sources},
    }


def _unverifiable_engine(q, **kw):
    return {"status": "unverifiable", "reason": "no_sources",
            "hit": None, "sources": [], "evidence": "",
            "claim": None, "agreement": "single", "conflict": None,
            "freshness": {"newest": None, "stale": False}}


def test_live_researched_answer_promoted_and_reasked(
        tmp_queue, clean_kb, monkeypatch):
    """The parent's proof criterion: a fresh question asked twice
    returns the learned answer on the second ask — WITHOUT
    re-researching. The first ask researches (mock called once)
    and promotes at once; the second ask answers from the KB
    even though the research engine now returns nothing."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    calls = []
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q, **kw: (calls.append(q), _amber_engine_result())[1])
    out = pipeline.run(_AMBER_Q, "en", [])
    assert out.get("quality_check") == "passed", out
    assert "Elena Marsh" in out["answer"], out["answer"]
    assert len(calls) == 1, calls
    assert learn_mod.learned_count() == 1
    # Second ask: the engine is dead — the KB must answer.
    monkeypatch.setattr(
        "app.research_engine.research_question", _unverifiable_engine)
    out2 = pipeline.run(_AMBER_Q, "en", [])
    assert out2.get("quality_check") == "passed", out2
    assert "Elena Marsh" in out2["answer"], out2["answer"]
    # The composed answer is the author lead only (the second
    # evidence sentence scores 0 on the question words and is
    # dropped by the ranker) — the re-ask returns exactly the
    # learned lead, no re-research.


def test_record_learned_dedups(tmp_queue, clean_kb):
    srcs = [{"url": "https://en.wikipedia.org/wiki/X",
             "title": "X"},
            {"url": "https://www.wikidata.org/wiki/Q1",
             "title": "X"}]
    first = learn_mod.record_learned(
        _AMBER_Q, "en",
        "The Amber Citadel was written by Elena Marsh.", srcs)
    assert first is not None
    assert first["status"] == "learned"
    again = learn_mod.record_learned(
        _AMBER_Q, "en",
        "The Amber Citadel was written by Elena Marsh.", srcs)
    assert again["question_norm"] == first["question_norm"]
    assert learn_mod.learned_count() == 1
    assert learn_mod.queue_count() == 1


def test_live_promotion_skips_time_sensitive(tmp_queue, clean_kb):
    """A price question's researched answer must NEVER be promoted
    — the KB must never learn a stale current fact."""
    from app.pipeline import Retrieval
    srcs = [{"url": "https://example.com/gold",
             "title": "Gold", "publisher": "Kitco"},
            {"url": "https://example.org/gold",
             "title": "Gold", "publisher": "Reuters"}]
    ret = Retrieval(
        text="", confidence="partial", sources=srcs,
        origin="research_serper", evidence="Gold is $3,710.",
        claim="$3,710", render="research",
        render_data={"hit": {"answer": "Gold is $3,710 per ounce."},
                     "subject": "gold", "composed": True})
    pipeline._promote_live_researched(
        "What is the price of gold today?", "en",
        "GENERAL_KNOWLEDGE", ret)
    assert learn_mod.learned_count() == 0
    assert learn_mod.queue_count() == 0


def test_live_promotion_skips_uncomposed_fallback(tmp_queue, clean_kb):
    """The dedump fallback (compose failed) is not a verified
    answer — it must not be promoted."""
    from app.pipeline import Retrieval
    srcs = [{"url": "https://en.wikipedia.org/wiki/The_Day_Today",
             "title": "The Day Today"},
            {"url": "https://www.wikidata.org/wiki/Q123",
             "title": "The Day Today"}]
    ret = Retrieval(
        text="", confidence="partial", sources=srcs,
        origin="research_wikipedia",
        evidence="The Day Today is a British comedy show.",
        claim="The Day Today", render="research",
        render_data={"hit": {"answer": "The Day Today is a show."},
                     "subject": "The Day Today",
                     "composed": False})
    pipeline._promote_live_researched(
        "What is The Day Today TV show?", "en",
        "GENERAL_KNOWLEDGE", ret)
    assert learn_mod.learned_count() == 0


def test_worker_tick_heartbeat(tmp_queue, monkeypatch):
    """The worker loop records a heartbeat on EVERY tick, even with
    an empty queue — /v1/health last_run must move, so a live loop
    can never again look identical to a dead one.

    SELF-LEARN (owner order 2026-12-20 ~07:43 PKT): an empty USER
    queue no longer means an idle tick — the tick fills the batch
    with the learner's OWN curriculum questions, so processed is
    the full batch even when no user ever asked anything. The
    research stub below makes the run deterministic (no network):
    every self-learn question fails verification and stays
    pending, but the tick still processed them and the heartbeat
    still moved.
    """
    from app import self_learn as self_learn_mod
    self_learn_mod.reset_state()
    self_learn_mod.ensure_seeded()
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q: {"status": "unverifiable", "reason": "no_evidence",
                   "claim": None, "sources": [], "evidence": "",
                   "hit": {}})
    before_ticks = main_mod._LEARN_STATS.get("ticks", 0)
    before_run = main_mod._LEARN_STATS.get("last_run")
    stats = main_mod._auto_learn_tick()
    # Batch is 12 (SPEEDUP #3, owner order 2026-12-20 ~17:53 PKT:
    # was 6 in selflearn4, 5 before that).
    assert stats["processed"] == 12
    assert main_mod._LEARN_STATS.get("ticks", 0) == before_ticks + 1
    assert main_mod._LEARN_STATS.get("last_run") is not None
    assert main_mod._LEARN_STATS["last_run"] != before_run

# ---------------------------------------------------------------------------
# POISONED FIRST LEARN (owner order 2026-12-16 ~10:59 PKT).
# The auto-learner's FIRST learned item (queued 10:20 PKT) was for
# "Aapko bnaya kaisy gaya hy Bhai Jan aur konsa tool use Kiya gya
# tha" (how were you made, which tool was used?). The learned
# answer was a VERBATIM YouTube description dump about Google
# Gemini / music videos — it does not answer the question. The
# correct answer is the identity rule (The Unknown Interactive
# made Pak Nexus AI, own engine). Root causes: (1) identity.detect()
# did not recognise the "how were you made" shape, so the
# question was researched; (2) the learner's verification never
# checked for verbatim dumps. Standing watch from the owner
# (~11:01 PKT): "ye cheezein SAHI seekhe" — a dump must never
# count as "verified".
# ---------------------------------------------------------------------------

POISONED_Q = ("Aapko bnaya kaisy gaya hy Bhai Jan aur konsa tool "
              "use Kiya gya tha")
POISONED_DUMP = ("is video mein maine bataya hai ki kaise aap AI ki "
                 "madad se bilkul free mein apne khud ke Music Videos, "
                 "Albums aur Songs create kar sakte hain. Hello & "
                 "Namaste Everyone, Google Gemini Kya Hai aur Kaise "
                 "Use Kare | Google Gemini Full Tutorial For Beginners "
                 "... SUBSCRIBE FOR MORE VIDEO ...")


def test_poisoned_question_is_identity_not_researched(
        tmp_queue, clean_kb, monkeypatch):
    """The exact poisoned question is an identity/mission question:
    detect() returns "mission", the research guard denies it, and
    the pipeline answers from the identity table (The Unknown
    Interactive, own engine) with ZERO research calls."""
    from app import identity as identity_mod
    from app import research_guard as guard_mod
    assert identity_mod.detect(POISONED_Q) == "mission"
    assert guard_mod.is_identity_question(POISONED_Q) is True
    # The parent's LIVE probe wording (11:13 PKT) — the one being
    # SERVED the dump from the live KB — is identity too.
    live_probe = "aap ko kisny bnaya hai aur konsa tool use kiya gya tha"
    assert identity_mod.detect(live_probe) == "mission"
    assert guard_mod.is_identity_question(live_probe) is True
    d = guard_mod.decide_research(
        intent="question", category="GENERAL_KNOWLEDGE",
        message=POISONED_Q, effective=POISONED_Q, kb_missed=True)
    assert d.allowed is False, d
    assert d.reason == "denied_identity_kb_only", d

    def _boom(*args, **kwargs):
        raise AssertionError("research must not run for identity")
    monkeypatch.setattr("app.research_engine.research_question", _boom)
    out = pipeline.run(POISONED_Q, "ur-Latn", [])
    assert out.get("quality_check") == "passed", out
    ans = out["answer"]
    assert "Unknown Interactive" in ans, ans
    for bad in ("Gemini", "Music Videos", "SUBSCRIBE", "Namaste"):
        assert bad not in ans, ans
    # The parent's live-probe wording gets the same direct identity
    # answer — never the "wazeh kar ke poochhein / kis mulk, kis
    # saal" dodge the owner's phone got.
    out2 = pipeline.run(
        "aap ko kisny bnaya hai aur konsa tool use kiya gya tha",
        "ur-Latn", [])
    assert out2.get("quality_check") == "passed", out2
    ans2 = out2["answer"]
    assert "Unknown Interactive" in ans2, ans2
    for bad in ("wazeh", "kis mulk", "kis saal", "Gemini", "SUBSCRIBE"):
        assert bad not in ans2, ans2


def test_poisoned_question_never_queued_or_learned(tmp_queue, clean_kb):
    """An identity question is refused at the queue, refused by
    record_learned, and never reaches the KB."""
    rec = learn_mod.queue_question(INSTALL, POISONED_Q, "ur-Latn")
    assert rec.get("status") == "refused_identity", rec
    assert learn_mod.queue_count() == 0
    sources = [{"url": "https://a.example/x", "title": "A"},
               {"url": "https://b.example/y", "title": "B"}]
    assert learn_mod.record_learned(
        POISONED_Q, "ur-Latn",
        "The Unknown Interactive made Pak Nexus AI.", sources) is None
    assert learn_mod.learned_count() == 0


def test_worker_skips_identity_question(tmp_queue, clean_kb, monkeypatch):
    """A poisoned record that is ALREADY queued (the live state
    at 10:59 PKT) is skipped by the worker — never researched,
    never promoted. The research engine must not be called."""
    learn_mod._append_record({
        "install_id": INSTALL, "question": POISONED_Q,
        "language": "ur-Latn",
        "queued_at": "2026-12-16T10:20:00Z",
        "status": "pending_review", "verified": False, "answer": None,
        "source": None, "redacted": False,
        "question_norm": " ".join(POISONED_Q.split()).lower(),
        "learn_error": None, "attempts": 0, "learned_at": None,
    })

    def _boom(*args, **kwargs):
        raise AssertionError("worker must not research identity")
    monkeypatch.setattr("app.research_engine.research_question", _boom)
    stats = learn_mod.process_pending(3)
    assert stats["processed"] == 1
    assert stats["skipped"] == 1
    assert stats["learned"] == 0
    assert stats["approved"] == 0
    recs = learn_mod.read_queue()
    assert len(recs) == 1
    assert recs[0]["status"] == "skipped_identity"
    assert recs[0]["learn_error"] == "identity"


def test_verify_and_promote_rejects_verbatim_dump(tmp_queue):
    """The learner's verification applies the SAME verbatim-overlap
    guard as the live composer: an answer that copies an evidence
    sentence word-for-word is refused, never promoted."""
    rec = {"install_id": INSTALL, "question": "Who wrote the novel "
           "'The Amber Citadel'?", "language": "en",
           "status": "pending_review", "verified": False,
           "answer": None, "source": None}
    sources = [{"url": "https://a.example/x", "title": "A"},
               {"url": "https://b.example/y", "title": "B"}]
    # A multi-sentence verbatim blob (the poisoned-learn shape) is
    # refused; the lead sentence alone is exempt, exactly like the
    # live composer's rule.
    dump = ("The Amber Citadel is a 2019 novel by Elena Marsh. "
            "It was published in London in the spring of 2019.")
    with pytest.raises(ValueError, match="verbatim_dump"):
        learn_mod.verify_and_promote(
            rec, dump, sources,
            evidence="The Amber Citadel is a 2019 novel by Elena Marsh. "
                     "It was published in London in the spring of 2019. "
                     "The novel won several awards.")
    # A single verbatim lead sentence passes (the composer's lead
    # exemption — completeness requires the claim/subject name).
    ok = learn_mod.verify_and_promote(
        rec, "The Amber Citadel is a 2019 novel by Elena Marsh.",
        sources,
        evidence="The Amber Citadel is a 2019 novel by Elena Marsh. "
                 "It was published in London.")
    assert ok["status"] == "approved"
    assert ok["verified"] is True
    # A genuinely rewritten answer passes the same gate.
    ok2 = learn_mod.verify_and_promote(
        rec, "Elena Marsh wrote The Amber Citadel, published in 2019.",
        sources,
        evidence="The Amber Citadel is a 2019 novel by Elena Marsh. "
                 "It was published in London.")
    assert ok2["status"] == "approved"


def test_record_learned_rejects_dump_from_snippets(tmp_queue, clean_kb):
    """record_learned also refuses a dump when the sources carry
    the copied text as snippets — the promotion path for live
    researched answers."""
    sources = [{"url": "https://a.example/x", "title": "A",
                "snippet": "The Amber Citadel is a 2019 novel by "
                           "Elena Marsh. It was published in London "
                           "in the spring of 2019."},
               {"url": "https://b.example/y", "title": "B",
                "snippet": "Elena Marsh wrote The Amber Citadel."}]
    assert learn_mod.record_learned(
        "Who wrote the novel 'The Amber Citadel'?", "en",
        "The Amber Citadel is a 2019 novel by Elena Marsh. It was "
        "published in London in the spring of 2019.",
        sources) is None
    assert learn_mod.learned_count() == 0


def test_remove_learned_removes_kb_and_queue(tmp_queue, clean_kb):
    """remove_learned() pulls a learned entry OUT of the live KB
    and the queue — kb_docs drops back and the re-ask no longer
    finds it. This is the removal the parent runs live against
    the poisoned first learn."""
    q = "Who wrote the novel 'The Amber Citadel'?"
    sources = [{"url": "https://a.example/x", "title": "A"},
               {"url": "https://b.example/y", "title": "B"}]
    rec = learn_mod.record_learned(
        q, "en", "Elena Marsh wrote The Amber Citadel.", sources)
    assert rec is not None
    assert learn_mod.learned_count() == 1
    assert kb_mod.lookup(q) is not None
    docs_before = len(kb_mod.load_kb())
    res = learn_mod.remove_learned(q)
    assert res == {"removed_queue": 1, "removed_kb": True,
                   "removed_sft": True}, res
    assert learn_mod.learned_count() == 0
    assert learn_mod.queue_count() == 0
    assert kb_mod.lookup(q) is None
    assert len(kb_mod.load_kb()) == docs_before - 1
    # Removing again is a harmless no-op.
    assert learn_mod.remove_learned(q) == {"removed_queue": 0,
                                           "removed_kb": False,
                                           "removed_sft": False}


def test_learn_remove_endpoint_requires_admin(tmp_queue, clean_kb, client):
    """POST /v1/learn/remove is admin-gated; without the token it
    is 401 and nothing is removed."""
    q = "Who wrote the novel 'The Amber Citadel'?"
    sources = [{"url": "https://a.example/x", "title": "A"},
               {"url": "https://b.example/y", "title": "B"}]
    learn_mod.record_learned(
        q, "en", "Elena Marsh wrote The Amber Citadel.", sources)
    resp = client.post("/v1/learn/remove", json={"question": q})
    assert resp.status_code == 401
    assert learn_mod.learned_count() == 1


# ---------------------------------------------------------------------------
# POISON FIX — casual small talk must NEVER be learned (owner order
# 2026-12-16 ~14:42 PKT). "Acha q nahii hy" and "Main bhii theek
# hoon" were researched into TikTok/song dumps and LEARNED as
# verified facts; both were served live. The fix refuses casual
# chat at every layer: queue intake, worker, verification,
# promotion, research gate — and purges the two poisoned learns
# everywhere (queue + KB + SFT bank) at startup.
# ---------------------------------------------------------------------------

POISON_CASUAL_Q1 = "Acha q nahii hy"
POISON_CASUAL_Q2 = "Main bhii theek hoon"
_POISON_A1 = "Nahii on TikTok | 87M Likes."
_POISON_A2 = "Theek Hoon Main meri life par based hai."
_NOBEL_Q = "Who won the 2026 Nobel Prize in Literature?"
_NOBEL_A = ("The 2026 Nobel Prize in Literature has been awarded "
            "to Canadian poet Anne Carson.")
_NOBEL_SOURCES = [
    {"url": "https://www.nobelprize.org/x",
     "title": "Anne Carson Awarded the 2026 Nobel Prize in Literature"},
    {"url": "https://en.wikipedia.org/y",
     "title": "Nobel Prize in Literature 2026"},
]


def _tiktok_sources():
    return [
        {"url": "https://www.tiktok.com/@nahii",
         "title": "Nahii on TikTok | 87M Likes."},
        {"url": "https://www.instagram.com/nahii",
         "title": "Nahii (@nahii) • Instagram"},
    ]


def test_casual_chat_never_queued(tmp_queue, clean_kb):
    """Both poisoned casual questions are refused at the queue —
    status refused_casual, queue count unchanged."""
    for q in (POISON_CASUAL_Q1, POISON_CASUAL_Q2):
        rec = learn_mod.queue_question(INSTALL, q, "ur-Latn")
        assert rec.get("status") == "refused_casual", rec
    assert learn_mod.queue_count() == 0


def test_casual_chat_never_learned(tmp_queue, clean_kb):
    """record_learned returns None for casual chat, even with two
    plausible sources — no KB entry, no SFT row."""
    sources = [{"url": "https://a.example/x",
                "title": "Nahii on TikTok | 87M Likes."},
               {"url": "https://b.example/y",
                "title": "Theek Hoon Main | Official Music Video"}]
    for q, a in ((POISON_CASUAL_Q1, _POISON_A1),
                 (POISON_CASUAL_Q2, _POISON_A2)):
        assert learn_mod.record_learned(q, "ur-Latn", a, sources) is None
    assert learn_mod.learned_count() == 0
    assert kb_mod.lookup(POISON_CASUAL_Q1) is None
    assert kb_mod.lookup(POISON_CASUAL_Q2) is None


def test_verify_and_promote_rejects_casual(tmp_queue):
    """The worker's verification raises on a casual question — it
    can never be marked approved/verified."""
    rec = {"install_id": INSTALL, "question": POISON_CASUAL_Q2,
           "language": "ur-Latn", "status": "pending_review",
           "verified": False, "answer": None, "source": None}
    sources = [{"url": "https://a.example/x", "title": "A"},
               {"url": "https://b.example/y", "title": "B"}]
    with pytest.raises(ValueError, match="casual_chat_never_learned"):
        learn_mod.verify_and_promote(
            rec, _POISON_A2, sources,
            evidence="Theek Hoon Main is a song.")


def test_title_dump_rejected_but_nobel_answer_passes(
        tmp_queue, clean_kb):
    """TITLE RULE: a learned answer that IS a source title is a
    dump ("Nahii on TikTok | 87M Likes." == the TikTok profile
    title) and is rejected; a real Nobel-style answer that merely
    contains the title's words is NOT flagged."""
    assert learn_mod._answer_is_verbatim_dump(
        _POISON_A1, _tiktok_sources()) is True
    assert learn_mod.record_learned(
        POISON_CASUAL_Q1, "ur-Latn", _POISON_A1,
        _tiktok_sources()) is None
    # The correct Nobel learn: a single sentence that holds all of
    # a title's words plus a dozen more must NOT be flagged.
    assert learn_mod._answer_is_verbatim_dump(
        _NOBEL_A, _NOBEL_SOURCES) is False
    rec = learn_mod.record_learned(
        _NOBEL_Q, "en", _NOBEL_A, _NOBEL_SOURCES)
    assert rec is not None
    assert learn_mod.learned_count() == 1


def test_research_guard_denies_casual_small_talk(tmp_queue, clean_kb):
    """The research gate denies both poisoned inputs — no Serper
    call, no dump — while genuine questions are not casual."""
    from app import research_guard as guard_mod
    for q in (POISON_CASUAL_Q1, POISON_CASUAL_Q2):
        d = guard_mod.decide_research(
            intent="question", category="GENERAL_KNOWLEDGE",
            message=q, effective=q, kb_missed=True)
        assert d.allowed is False, d
        assert d.reason == "denied_casual_small_talk", d
    # Genuine questions are NOT casual.
    for q in ("Aaj diesel ka price kya hai?",
              "Lahore ki population kitni hai?",
              "Who wrote The Name of the Rose?"):
        assert learn_mod._is_casual_chat(q) is False, q


def test_worker_skips_casual_question(tmp_queue, clean_kb, monkeypatch):
    """A casual record already queued (the live state at 14:18
    PKT) is skipped by the worker — never researched."""
    learn_mod._append_record({
        "install_id": INSTALL, "question": POISON_CASUAL_Q1,
        "language": "ur-Latn",
        "queued_at": "2026-12-16T09:18:38Z",
        "status": "pending_review", "verified": False, "answer": None,
        "source": None, "redacted": False,
        "question_norm": " ".join(POISON_CASUAL_Q1.split()).lower(),
        "learn_error": None, "attempts": 0, "learned_at": None,
    })

    def _boom(*args, **kwargs):
        raise AssertionError("worker must not research casual chat")
    monkeypatch.setattr("app.research_engine.research_question", _boom)
    stats = learn_mod.process_pending(3)
    assert stats["processed"] == 1
    assert stats["skipped"] == 1
    assert stats["learned"] == 0
    recs = learn_mod.read_queue()
    assert recs[0]["status"] == "skipped_casual"
    assert recs[0]["learn_error"] == "casual"


def test_live_promotion_skips_casual(tmp_queue, clean_kb):
    """A live researched casual answer is never promoted into the
    KB — even if the research gate was bypassed."""
    from app.pipeline import Retrieval
    ret = Retrieval(
        text="", confidence="partial", sources=_tiktok_sources(),
        origin="research_serper", evidence="Nahii is a creator.",
        claim="Nahii", render="research",
        render_data={"hit": {"answer": _POISON_A1},
                     "subject": "Nahii", "composed": True})
    pipeline._promote_live_researched(
        POISON_CASUAL_Q1, "ur-Latn", "GENERAL_KNOWLEDGE", ret)
    assert learn_mod.learned_count() == 0
    assert learn_mod.queue_count() == 0


def test_kb_refuses_poison_denylist(clean_kb):
    """The store itself refuses a denylisted trigger — a harvested
    repo additions file can never re-serve the poison."""
    for q in (POISON_CASUAL_Q1, POISON_CASUAL_Q2):
        assert kb_mod.add_learned_entry(
            {"trigger": q, "answer": "x"}) is False
        assert kb_mod.lookup(q) is None


def test_purge_poison_denylist_removes_everywhere(
        tmp_queue, clean_kb, monkeypatch):
    """purge_poison_denylist() removes the two poisoned learns
    from the queue, the live KB and the SFT bank (the live 14:42
    PKT state) — and leaves a correct Nobel learn untouched."""
    from app import sft_bank as sft_mod
    kb_mod.load_kb()  # _KB is None until first load.
    # Point the SFT bank at the temp dir: bank_path() reads
    # SFT_BANK_DIR at call time, so the test never touches the
    # real local bank file.
    monkeypatch.setenv("SFT_BANK_DIR", str(tmp_queue))
    # Seed the live poisoned state: learned queue records, live
    # KB entries and SFT bank rows.
    for q, a in ((POISON_CASUAL_Q1, _POISON_A1),
                 (POISON_CASUAL_Q2, _POISON_A2)):
        learn_mod._append_record({
            "install_id": "server", "question": q,
            "language": "ur-Latn",
            "queued_at": "2026-12-16T09:18:38Z",
            "status": "learned", "verified": True, "answer": a,
            "source": [], "redacted": False,
            "question_norm": " ".join(q.split()).lower(),
            "learn_error": None, "attempts": 0,
            "learned_at": "2026-12-16T09:18:38Z",
            "learned_from": "worker",
        })
        kb_mod._KB.append({
            "trigger": q, "answer": a,
            "learned_at": "2026-12-16T09:18:38Z",
            "learned_from": "worker",
            "_tokens": kb_mod._tokens(q),
        })
        sft_mod.propose(q, "ur-Latn", a)
    # A correct learn stays.
    rec = learn_mod.record_learned(
        _NOBEL_Q, "en", _NOBEL_A, _NOBEL_SOURCES)
    assert rec is not None
    assert learn_mod.learned_count() == 3
    assert sft_mod.count() == 3
    purged = learn_mod.purge_poison_denylist()
    assert purged == {"queue": 2, "kb": True, "sft": 2}, purged
    assert learn_mod.learned_count() == 1
    assert sft_mod.count() == 1
    assert kb_mod.lookup(_NOBEL_Q) is not None
    assert kb_mod.lookup(POISON_CASUAL_Q1) is None
    assert kb_mod.lookup(POISON_CASUAL_Q2) is None
    # A second purge is a harmless no-op.
    assert learn_mod.purge_poison_denylist() == {
        "queue": 0, "kb": False, "sft": 0}


# ---------------------------------------------------------------------------
# WRONG LEARNS (2026-12-17 ~10:07 PKT). The worker DID run — it
# processed two queued records within a minute of them arriving —
# but it learned WRONG answers, served live as "verified":
#   1. "Who wrote the novel Midnight's Children?" ->
#      "Midnight's Children was written by Jonathan Cape."
#      (Jonathan Cape is the PUBLISHER; Salman Rushdie wrote it.
#      The author extractor took "by <Name>" from a publication
#      sentence.)
#   2. "mother ka Urdu matlab kya hai?" ->
#      "Urdu is an Indo-Aryan language of the Indo-European
#      language family spoken primarily in South Asia."
#      (An article about the LANGUAGE, not the word — the old
#      relevance check passed on the single shared token "urdu";
#      and the dictionary never saw the question, because
#      "X ka Urdu matlab" matched no meaning pattern.)
# Fix: the author extractor skips publisher-context "by <Name>"
# matches (and handles the Wikipedia "by <Nationality> author
# <Name>" shape); the learner refuses any composed answer that
# is not ABOUT the question (>= 2 shared content words); the
# dictionary catches "X ka <language> matlab".
# ---------------------------------------------------------------------------

_MIDNIGHT_Q = "Who wrote the novel Midnight's Children?"
# The REAL Wikipedia lead (2026-12-17 live run): it names the
# author, the publisher AND the cover artist in one sentence —
# the v1 fix caught the publisher but fell through to the cover
# artist ("written by Bill Botten") because "Indian-British"
# broke the nationality token.
_MIDNIGHT_EVIDENCE = (
    "Midnight's Children is the second novel by Indian-British "
    "writer Salman Rushdie, published in 1981 by Jonathan Cape "
    "with cover design by Bill Botten, about India's transition "
    "from British colonial rule to independence and partition."
)
_MOTHER_Q = "mother ka Urdu matlab kya hai?"
_MOTHER_EVIDENCE = (
    "Urdu is an Indo-Aryan language of the Indo-European "
    "language family spoken primarily in South Asia."
)


def _midnight_engine_result():
    sources = [
        {"url": "https://en.wikipedia.org/wiki/Midnight%27s_Children",
         "title": "Midnight's Children", "published": "17 Dec 2026"},
        {"url": "https://thebookerprizes.com/the-booker-library/"
                "books/midnights-children",
         "title": "Midnight's Children", "published": "17 Dec 2026"},
    ]
    return {
        "status": "ok", "reason": None,
        "claim": "Midnight's Children", "agreement": "single",
        "sources": sources, "evidence": _MIDNIGHT_EVIDENCE,
        "hit": {"title": "Midnight's Children",
                "evidence": _MIDNIGHT_EVIDENCE, "origin": "wikipedia",
                "sources": sources},
    }


def _mother_engine_result():
    sources = [
        {"url": "https://en.wikipedia.org/wiki/Urdu",
         "title": "Urdu", "published": "17 Dec 2026"},
        {"url": "https://www.wikidata.org/wiki/Q1617",
         "title": "Wikidata: Urdu", "published": "17 Dec 2026"},
    ]
    return {
        "status": "ok", "reason": None, "claim": "Urdu",
        "agreement": "single", "sources": sources,
        "evidence": _MOTHER_EVIDENCE,
        "hit": {"title": "Urdu", "evidence": _MOTHER_EVIDENCE,
                "origin": "wikipedia", "sources": sources},
    }


def test_author_lead_skips_publisher_name():
    """The live bug: "published by Jonathan Cape" produced the
    lead "Midnight's Children was written by Jonathan Cape."
    A publisher-context 'by <Name>' must never be the author."""
    pub = ["Midnight's Children was first published by "
           "Jonathan Cape in 1981."]
    assert learn_mod._direct_author_lead(
        pub, _MIDNIGHT_Q, "Midnight's Children") is None
    # The Wikipedia shape "by Indian author <Name>" still works.
    lead = learn_mod._direct_author_lead(
        ["Midnight's Children is a 1981 novel by Indian author "
         "Salman Rushdie."],
        _MIDNIGHT_Q, "Midnight's Children")
    assert lead == ("Midnight's Children was written by "
                    "Salman Rushdie."), lead
    # The older shapes are untouched.
    assert learn_mod._direct_author_lead(
        ["The Shadow of the Wind is a 2001 novel by the Spanish "
         "writer Carlos Ruiz Zafón."],
        PROOF_Q, "The Shadow of the Wind") == (
        "The Shadow of the Wind was written by Carlos Ruiz Zafón.")


def test_author_lead_skips_cover_artist_and_needs_role():
    """Fix v2 (live 2026-12-17 10:36): the real Wikipedia lead
    names author, publisher AND cover artist in one sentence —
    v1 caught the publisher but learned "written by Bill
    Botten" (the cover artist), because "Indian-British"
    broke the nationality token and a bare 'by <Name>' counted.
    Only an explicit author role counts now."""
    # The exact live sentence -> Rushdie, never Cape or Botten.
    lead = learn_mod._direct_author_lead(
        [_MIDNIGHT_EVIDENCE], _MIDNIGHT_Q, "Midnight's Children")
    assert lead == ("Midnight's Children was written by "
                    "Salman Rushdie."), lead
    # A cover credit alone yields no lead at all.
    assert learn_mod._direct_author_lead(
        ["Midnight's Children was published with cover design "
         "by Bill Botten."],
        _MIDNIGHT_Q, "Midnight's Children") is None
    # A bare "by <Name>" (Goodreads title shape) yields no lead
    # — the ranked sentence stands instead of an invented one.
    assert learn_mod._direct_author_lead(
        ["Midnight's Children by Salman Rushdie"],
        _MIDNIGHT_Q, "Midnight's Children") is None
    # Non-author roles with a role word are still refused.
    assert learn_mod._direct_author_lead(
        ["The novel was translated into Urdu by the writer "
         "Ahmed Raza."],
        "Who wrote the novel?", "The Novel") is None
    assert learn_mod._direct_author_lead(
        ["With a foreword by the writer Margaret Atwood, the "
         "novel was reissued in 1999."],
        "Who wrote the novel?", "The Novel") is None
    # Another author shape still works.
    assert learn_mod._direct_author_lead(
        ["Dune is a 1965 science fiction novel by American "
         "author Frank Herbert."],
        "Who wrote the book 'Dune'?", "Dune") == (
        "Dune was written by Frank Herbert.")


def test_answer_matches_question_gate():
    """The relevance gate: the Urdu-language article is not an
    answer to 'mother ka Urdu matlab kya hai?' (one shared
    token); the Rushdie and Eco answers are."""
    assert learn_mod._answer_matches_question(
        _MOTHER_EVIDENCE, _MOTHER_Q) is False
    assert learn_mod._answer_matches_question(
        "Midnight's Children was written by Salman Rushdie.",
        _MIDNIGHT_Q) is True
    assert learn_mod._answer_matches_question(
        "The Name of the Rose was written by Umberto Eco.",
        "Who wrote The Name of the Rose?") is True
    # One content word is enough when the question has only one.
    assert learn_mod._answer_matches_question(
        "Gravity is a force that attracts masses.",
        "What is gravity?") is True
    assert learn_mod._answer_matches_question(
        "The Amber Citadel was written by Elena Marsh.",
        "Who wrote the novel 'The Amber Citadel'?") is True


def test_worker_rejects_answer_not_about_question(
        tmp_queue, clean_kb, monkeypatch):
    """The mother record must FAIL verification with a visible
    reason — never learned, never served."""
    learn_mod.queue_question(INSTALL, _MOTHER_Q, "ur-Latn")
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q, **kw: _mother_engine_result())
    stats = learn_mod.process_pending(3)
    assert stats == {"processed": 1, "approved": 0, "learned": 0,
                     "failed": 1, "skipped": 0}, stats
    assert learn_mod.last_error() == "answer_not_about_question"
    assert learn_mod.learned_count() == 0
    recs = learn_mod.read_queue()
    assert recs[0]["status"] == "pending_review"
    assert recs[0]["attempts"] == 1


def test_record_learned_rejects_irrelevant_answer(
        tmp_queue, clean_kb):
    """The fast path refuses the same irrelevant answer — the
    live-research promotion cannot learn it either."""
    sources = _mother_engine_result()["sources"]
    assert learn_mod.record_learned(
        _MOTHER_Q, "ur-Latn", _MOTHER_EVIDENCE, sources) is None
    assert learn_mod.learned_count() == 0


def test_worker_learns_midnight_correctly_after_fix(
        tmp_queue, clean_kb, monkeypatch):
    """The re-learn: the worker now learns Rushdie (not Cape),
    and the re-ask answers from the KB."""
    learn_mod.queue_question(INSTALL, _MIDNIGHT_Q, "en")
    monkeypatch.setattr(
        "app.research_engine.research_question",
        lambda q, **kw: _midnight_engine_result())
    stats = learn_mod.process_pending(3)
    assert stats == {"processed": 1, "approved": 1, "learned": 1,
                     "failed": 0, "skipped": 0}, stats
    assert learn_mod.learned_count() == 1
    out = pipeline.run(_MIDNIGHT_Q, "en", [])
    assert out.get("quality_check") == "passed", out
    assert "Salman Rushdie" in out["answer"], out["answer"]
    assert "Jonathan Cape" not in out["answer"], out["answer"]
    assert "Bill Botten" not in out["answer"], out["answer"]


def test_dictionary_catches_urdu_matlab_form():
    """"mother ka Urdu matlab kya hai?" must reach the
    dictionary — it dead-ended before because no meaning
    pattern matched 'X ka <language> matlab'."""
    from app import dictionary as dictionary_mod
    assert dictionary_mod.detect_meaning_question(
        "mother ka Urdu matlab kya hai?") == "mother"
    assert dictionary_mod.detect_meaning_question(
        "love ka English matlab kya hai?") == "love"
    # The old forms still work.
    assert dictionary_mod.detect_meaning_question(
        "mother ka matlab kya hai?") == "mother"
    assert dictionary_mod.detect_meaning_question(
        "meaning of love") == "love"
    # And the dictionary answers mother from its own bank.
    ans = dictionary_mod.answer("mother", "ur-Latn")
    assert ans is not None
    assert "maa" in ans or "Ammi" in ans, ans


# ---------------------------------------------------------------------------
# Promotion gate (learner feed 2026-12-18): the answer must actually
# answer THIS question before it may enter the KB.
# ---------------------------------------------------------------------------

_FLUE_GAS_Q = "What gas do plants absorb from the air?"
_FLUE_GAS_A = ("Flue-gas desulfurization is a set of technologies used "
               "to remove sulfur dioxide from exhaust flue gases of "
               "fossil-fuel power plants.")
_PILLAY_Q = "Who wrote the novel War and Peace?"
_PILLAY_A = ("Navanethem \"Navi\" Pillay, the South African jurist and "
             "former UN High Commissioner for Human Rights, won the "
             "2026 Nobel Peace Prize.")
_OLYMPICS_Q = "In which year was the first modern Olympic Games held?"
_OLYMPICS_A = ("The modern Olympic Games, also known as the Olympics, "
               "are a series of international multi-sport events.")
_TWO_SOURCES = [{"url": "https://en.wikipedia.org/wiki/X", "title": "X"},
                {"url": "https://www.wikidata.org/wiki/X", "title": "X"}]


def test_promotion_gate_rejects_wrong_sense_answer(tmp_queue):
    """Live feed 2026-12-18: a flue-gas answer was LEARNED for 'what
    gas do plants absorb' — 'gas' matched inside 'Flue-gas' and
    'plants' inside 'power plants'. The first sentence carries only
    one subject token ('plants'); the gas itself is never named."""
    rec = learn_mod.queue_question(INSTALL, _FLUE_GAS_Q, "en")
    with pytest.raises(ValueError, match="answer_not_about_question"):
        learn_mod.verify_and_promote(rec, _FLUE_GAS_A, _TWO_SOURCES)
    assert learn_mod.record_learned(_FLUE_GAS_Q, "en", _FLUE_GAS_A,
                                    _TWO_SOURCES) is None


def test_promotion_gate_rejects_irrelevant_answer(tmp_queue):
    """Live feed 2026-12-18: a Nobel-Prize answer was composed for
    'who wrote War and Peace' — only 'peace' overlaps the question;
    the book is never named."""
    rec = learn_mod.queue_question(INSTALL, _PILLAY_Q, "en")
    with pytest.raises(ValueError, match="answer_not_about_question"):
        learn_mod.verify_and_promote(rec, _PILLAY_A, _TWO_SOURCES)
    assert learn_mod.record_learned(_PILLAY_Q, "en", _PILLAY_A,
                                    _TWO_SOURCES) is None


def test_promotion_gate_rejects_dateless_answer(tmp_queue):
    """Live feed 2026-12-18: an Olympics answer with NO year in it
    was LEARNED for 'in which year...'. A date question must carry
    a year in the answer."""
    rec = learn_mod.queue_question(INSTALL, _OLYMPICS_Q, "en")
    with pytest.raises(ValueError, match="no_date_in_answer"):
        learn_mod.verify_and_promote(rec, _OLYMPICS_A, _TWO_SOURCES)
    assert learn_mod.record_learned(_OLYMPICS_Q, "en", _OLYMPICS_A,
                                    _TWO_SOURCES) is None


def test_promotion_gate_allows_real_answer(tmp_queue, clean_kb):
    """The gate must not block a genuine learn: the Shadow of the
    Wind proof answer carries both subject tokens (shadow, wind)."""
    rec = learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    promoted = learn_mod.verify_and_promote(
        rec, "The Shadow of the Wind was written by Carlos Ruiz Zafón.",
        _TWO_SOURCES)
    assert promoted["status"] == "approved"


# ---------------------------------------------------------------------------
# READ-QUOTA CACHE (owner order 2026-12-20 ~07:52 PKT, real-time sync).
# Root cause found live 20 Dec 2026 ~08:05 PKT: Firestore reads 429-ed
# (50k/day free quota burned by streaming whole collections on every
# tick + health check), so the worker went blind although the writes
# had succeeded. The queue now loads ONCE per process and every write
# goes through the cache (write-through).
# ---------------------------------------------------------------------------

def test_queue_cache_survives_store_outage(tmp_queue):
    """Queue a question, then destroy the durable store — as if
    Firestore reads 429. read_queue() must still return the record
    from the cache, so the worker keeps verifying + promoting."""
    learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    assert learn_mod.queue_count() == 1
    os.unlink(os.path.join(str(tmp_queue), "learn_queue.jsonl"))
    assert learn_mod.queue_count() == 1
    assert learn_mod.read_queue()[0]["question"] == PROOF_Q
    # A cold cache reloads from the (now empty) store.
    learn_mod.reset_queue_cache()
    assert learn_mod.queue_count() == 0


def test_queue_cache_write_through(tmp_queue):
    """Status changes persisted via write_queue are visible at once,
    and the durable file agrees (write-through really persisted)."""
    learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    recs = learn_mod.read_queue()
    recs[0]["status"] = "learned"
    learn_mod.write_queue(recs)
    assert learn_mod.learned_count() == 1
    assert learn_mod.read_queue()[0]["status"] == "learned"
    learn_mod.reset_queue_cache()
    assert learn_mod.read_queue()[0]["status"] == "learned"


def test_queue_cache_dedup_without_store_read(tmp_queue):
    """Queueing the same question twice returns the existing record
    even when the store file is gone — dedup reads the cache."""
    learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    os.unlink(os.path.join(str(tmp_queue), "learn_queue.jsonl"))
    again = learn_mod.queue_question(INSTALL, PROOF_Q, "en")
    assert again["status"] == "pending_review"
    assert learn_mod.queue_count() == 1
