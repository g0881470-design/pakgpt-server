"""Deploy E-5 tests (2026-12-15, owner order ~22:14 PKT): prices from
the pinned KB table, country-mismatch KB guard, bullet-list collapse
for short preferences, and the background auto-learner (verify
pending queue records outside the answer path).

Live research in the answer path was OFF here (2026-12-15 ~22:14)
and is BACK ON by owner order 2026-12-16 ~08:14 (Deep Research
flow: research -> analyze -> compose). The suite forces the flag
OFF via conftest (deterministic, offline tests); the live path is
covered by tests/test_auto_learn.py with the flag explicitly on.

Run: .venv/bin/python -m pytest tests/test_deploy_e5.py -q
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config, kb, learn, pipeline, research, session_facts as sf
from app import prices as prices_mod
from app import research_engine as research_engine_mod
from app.language import detect_language, reply_language


def _lang(msg):
    return reply_language(detect_language(msg), None, msg)


def _run(msg, history=None):
    return pipeline.run(msg, _lang(msg), history or [],
                        install_id="00000000-0000-0000-0000-000000000000")


# --- Live research: ON by default, OFF in the test session -----------
def test_research_flag_on_by_default():
    # Production default is ON (owner order 2026-12-16 ~08:14,
    # reversing the 2026-12-15 removal): with no env var, a fresh
    # interpreter sees research on. The suite itself forces the
    # flag off via conftest (deterministic, offline tests).
    import subprocess
    env = {k: v for k, v in os.environ.items()
           if k != "RESEARCH_ENABLED"}
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = subprocess.run(
        [sys.executable, "-c",
         "from app import config; print(config.RESEARCH_ENABLED)"],
        capture_output=True, text=True, cwd=root, env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "True"


def test_research_flag_off_in_test_session():
    # conftest forces RESEARCH_ENABLED=0 so the suite stays
    # deterministic and offline; live-research tests opt in
    # explicitly (tests/test_auto_learn.py).
    assert config.RESEARCH_ENABLED is False


def test_research_first_returns_none_when_off():
    # With the flag off (suite-forced), the research-first path
    # returns nothing — the answer path runs KB-only.
    assert config.RESEARCH_ENABLED is False
    assert pipeline._research_first(
        "Who is the current Prime Minister of Vietnam?", "en") is None
    assert pipeline._research_first("What is its population?",
                                    "en") is None


def test_no_research_calls_in_answer_path(monkeypatch):
    """Identity, greeting, capital, price, joke and general knowledge
    all answer with ZERO research-engine / search calls."""
    calls = []
    monkeypatch.setattr(
        research_engine_mod, "research_question",
        lambda *a, **k: calls.append(a[0] if a else "?") or {
            "status": "unverifiable", "reason": "must_not_run",
            "hit": None, "sources": [], "evidence": "", "claim": None,
            "agreement": "single", "conflict": None,
            "freshness": {"newest": None, "stale": False}})
    monkeypatch.setattr(
        research, "research_leader",
        lambda *a, **k: calls.append("leader") or None)
    monkeypatch.setattr(
        research, "research_population",
        lambda *a, **k: calls.append("population") or None)
    monkeypatch.setattr(
        prices_mod, "research_price",
        lambda *a, **k: calls.append("price") or None)
    for msg in ("tumhe kis ne banaya?",
                "Assalamualaikum",
                "Malaysia ka capital kya hai?",
                "aaj petrol ka price kya hai?",
                "mujhe aik joke sunao",
                "Quaid-e-Azam kaun thay?"):
        out = _run(msg)
        assert out.get("answer"), msg
    assert calls == [], f"research ran in the answer path: {calls}"


def test_news_fallback_returns_none_when_off():
    assert pipeline._news_fallback_retrieval(
        "Pakistan news", "aaj ki khabrein", "ur-Latn") is None


# --- Prices come from the table, with dates -------------------------------
def test_prices_from_table_when_off():
    r = prices_mod.resolve_price("petrol", "petrol",
                                 "aaj petrol ka price kya hai?", "ur-Latn")
    assert r["source"] == "table"
    assert r["found"]["value"] == "Rs 311"
    # OGRA 16 Dec 2026: petrol 311 effective 16 Dec (unchanged).
    assert "16 December 2026" in r["found"]["date"]
    r = prices_mod.resolve_price("diesel", "diesel",
                                 "aaj diesel ka price kya hai?", "ur-Latn")
    assert r["source"] == "table"
    assert r["found"]["value"] == "Rs 319"
    r = prices_mod.resolve_price("gold", "gold",
                                 "aaj sone ka price kya hai?", "ur-Latn")
    assert r["source"] == "table"
    assert r["found"]["value"] == "$3,694"
    assert "15 December 2026" in r["found"]["date"]
    r = prices_mod.resolve_price("silver", "silver",
                                 "aaj chandi ka price kya hai?", "ur-Latn")
    assert r["source"] == "table"
    assert r["found"]["value"] == "$42.76"


def test_price_answers_live_via_pipeline():
    out = _run("aaj petrol ka price kya hai?")
    assert "Rs 311" in out["answer"]
    assert "16 December 2026" in out["answer"]
    out = _run("aaj diesel ka rate kya hai?")
    assert "Rs 319" in out["answer"]
    out = _run("aaj sone ka price kya hai?")
    assert "$3,694" in out["answer"]


def test_population_and_leader_from_kb_when_off():
    out = _run("What is the population of Islamabad?")
    assert "1.1" in out["answer"]
    out = _run("Islamabad ki abadi kitni hai?")
    assert "1.1" in out["answer"]
    out = _run("Who is the current Prime Minister of Vietnam?")
    assert "Pham Minh Chinh" in out["answer"]
    assert "Shehbaz Sharif" not in out["answer"]
    out = _run("India ki abadi kitni hai?")
    assert "1.45" in out["answer"]


def test_country_mismatch_guard_rejects_wrong_country():
    # The KB lookup for a Vietnam leader question fuzzy-matches the
    # Pakistan PM entry; the guard must reject it, never serve it.
    assert pipeline._countries_in(
        "Who is the prime minister of Vietnam?") == {"vietnam"}
    assert pipeline._countries_in(
        "who is the prime minister of pakistan") == {"pakistan"}
    out = _run("Who is the prime minister of Testlandia?")
    assert "Shehbaz Sharif" not in out["answer"]
    assert "Pham Minh Chinh" not in out["answer"]


# --- Short preference collapses bullet lists ------------------------------
def test_short_pref_collapses_sibling_list():
    facts = {"prefs": {"short": True}}
    text = ("More about football:\n\n• Football is the most popular "
            "sport in the world, played in almost every country. "
            "• The FIFA World Cup is watched by billions of people.")
    out = sf.apply_preferences(text, facts, "ur-Latn")
    assert "•" not in out
    assert "More about" not in out
    assert out.startswith("Football is the most popular sport")
    assert out.count(".") == 1


def test_mango_season_kb_entry():
    h = [{"role": "user", "text": "Multan kis cheez ke liye mashhoor hai?"},
         {"role": "assistant", "text": "Multan aam, sohan halwa aur apne darbaron ke liye mashhoor hai."}]
    out = pipeline.run("us aam ka season kab hota hai?", "ur-Latn", h,
                       install_id="00000000-0000-0000-0000-000000000000")
    assert "May" in out["answer"] or "garmiyon" in out["answer"]
    assert "darakht" not in out["answer"]


# --- Auto-learner: verify pending records outside the answer path --------
def _ok_engine(question):
    return {"status": "ok", "claim": "Test City is the capital of Testland.",
            "agreement": "multi",
            "sources": [{"title": "A", "url": "https://a.example/x",
                         "published": "2026-12-15"},
                        {"title": "B", "url": "https://b.example/y",
                         "published": "2026-12-15"}],
            "evidence": "Test City is the capital of Testland.",
            "hit": {"title": "Testland"}, "freshness": {"newest": "2026-12-15", "stale": False}}


def _single_engine(question):
    r = _ok_engine(question)
    r["agreement"] = "single"
    r["sources"] = r["sources"][:1]
    return r


def test_auto_learn_approves_multi_source_only(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "LEARN_QUEUE_PATH",
                        str(tmp_path / "learn_queue.jsonl"))
    learn.queue_question("i1", "Testland ka capital kaun sa sheher hai?",
                         "ur-Latn")
    monkeypatch.setattr(research_engine_mod, "research_question",
                        _ok_engine)
    try:
        stats = learn.process_pending(limit=3)
        assert stats == {"processed": 1, "approved": 1, "learned": 1,
                         "failed": 0, "skipped": 0}
        recs = learn.read_queue()
        assert recs[0]["status"] == "learned"
        assert recs[0]["verified"] is True
        assert "Test City" in recs[0]["answer"]
        assert learn.approved_count() == 1
        assert learn.learned_count() == 1
    finally:
        # Promotion writes into the live in-memory KB; drop it so
        # no later test in this session sees the Testland entry.
        kb.reload_kb()


def test_auto_learn_skips_single_source(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "LEARN_QUEUE_PATH",
                        str(tmp_path / "learn_queue.jsonl"))
    learn.queue_question("i1", "Testland ka capital kaun sa sheher hai?",
                         "ur-Latn")
    monkeypatch.setattr(research_engine_mod, "research_question",
                        _single_engine)
    stats = learn.process_pending(limit=3)
    assert stats["approved"] == 0
    assert learn.read_queue()[0]["status"] == "pending_review"


def test_auto_learn_never_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "LEARN_QUEUE_PATH",
                        str(tmp_path / "learn_queue.jsonl"))
    learn.queue_question("i1", "Testland ka capital kaun sa sheher hai?",
                         "ur-Latn")
    def _boom(q):
        raise RuntimeError("network down")
    monkeypatch.setattr(research_engine_mod, "research_question", _boom)
    stats = learn.process_pending(limit=3)
    assert stats == {"processed": 1, "approved": 0, "learned": 0,
                     "failed": 1, "skipped": 0}


def test_health_reports_research_flag_and_auto_learn(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    # Live research is ON in production (owner order 2026-12-16
    # ~08:14); the health flag must report it truthfully when on.
    monkeypatch.setattr(config, "RESEARCH_ENABLED", True)
    r = TestClient(app).get("/v1/health")
    assert r.status_code == 200
    data = r.json()
    assert data["research_enabled"] is True
    assert "auto_learn" in data
    assert "learn_approved" in data
    assert "learn_learned" in data
    assert "learn_last_error" in data
