"""Deploy E follow-up (E9, 2026-12-15): per-install session facts +
Sindhi identity double-a spellings.

Gate (parent-verified live 2026-12-15 ~23:24 PKT):
  T1 "Mera naam Muzamil hai, main Sindh se hoon." (no history) ->
      warm ack repeating name + origin (never the limitation, never
      queued for learning).
  T2 "Mera naam kya hai aur main kahan se hoon?" (no history, same
      install) -> "Aap ka naam Muzamil hai aur aap Sindh se hain."
Sindhi:
  "توهان ڪير آهيو؟" -> sd self answer (was Sindhi "don't know").
  "Tuhinjo naalo chha aahe?" -> sd-Latn name answer (double-a
  spelling; single-a "nalo/ahe" already worked).

Run: .venv/bin/python -m pytest tests/test_deploy_e9.py -q
"""
import json
import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import answer as answer_mod  # noqa: E402
from app import fuzzy as fuzzy_mod  # noqa: E402
from app import identity as identity_mod  # noqa: E402
from app import pipeline  # noqa: E402
from app import session_facts as sf  # noqa: E402
from app import session_store as store_mod  # noqa: E402
from app.language import detect_language, reply_language  # noqa: E402

_LIMIT = "Us sawal ka jawab mere paas abhi nahi hai"


@pytest.fixture
def _store(tmp_path, monkeypatch):
    """Point the session store + learn queue at temp files so tests
    never touch the real data/ directory."""
    monkeypatch.setenv("SESSION_FACTS_PATH", str(tmp_path / "facts.json"))
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_path))
    return tmp_path


def _lang(msg):
    return reply_language(detect_language(msg), None, msg)


def _ans(msg, install_id, history=None):
    return answer_mod.answer(msg, _lang(msg), history or [],
                             install_id=install_id)["answer"]


def _iid():
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Gate pair (no history, same install).
# ---------------------------------------------------------------------------

def test_gate_pair_no_history(_store):
    iid = _iid()
    t1 = _ans("Mera naam Muzamil hai, main Sindh se hoon.", iid)
    assert "Muzamil" in t1, t1
    assert "Sindh" in t1, t1
    assert _LIMIT not in t1, t1
    # Never queued for learning: the queue file must not exist.
    assert not ( _store / "learn_queue.jsonl").exists()
    # The facts are stored for this install.
    stored = store_mod.load(iid)
    assert stored.get("name") == "Muzamil", stored
    assert stored.get("origin") == "Sindh", stored
    t2 = _ans("Mera naam kya hai aur main kahan se hoon?", iid)
    assert "Muzamil" in t2, t2
    assert "Sindh" in t2, t2
    assert _LIMIT not in t2, t2


def test_gate_pair_name_only(_store):
    iid = _iid()
    t1 = _ans("Mera naam Muzamil hai.", iid)
    assert "Muzamil" in t1, t1
    assert _LIMIT not in t1, t1
    t2 = _ans("Mera naam kya hai?", iid)
    assert "Muzamil" in t2, t2


# ---------------------------------------------------------------------------
# Isolation, deletion, expiry, pollution guard.
# ---------------------------------------------------------------------------

def test_cross_install_isolation(_store):
    a = _iid()
    b = _iid()
    _ans("Mera naam Muzamil hai, main Sindh se hoon.", a)
    got = _ans("Mera naam kya hai?", b)
    assert "Muzamil" not in got, got
    assert "Aap ne apna naam abhi bataya nahi hai." in got, got


def test_delete_name_clears_stored(_store):
    iid = _iid()
    _ans("Mera naam Muzamil hai, main Sindh se hoon.", iid)
    out = answer_mod.answer("mera naam bhool jao", _lang("mera naam bhool jao"),
                            [], install_id=iid)
    assert out.get("memory_action") == "delete_name", out
    assert store_mod.load(iid).get("name") is None
    # Origin survives a name-only deletion.
    assert store_mod.load(iid).get("origin") == "Sindh"
    got = _ans("Mera naam kya hai?", iid)
    assert "Aap ne apna naam abhi bataya nahi hai." in got, got


def test_clear_all_clears_stored(_store):
    iid = _iid()
    _ans("Mera naam Muzamil hai, main Sindh se hoon.", iid)
    out = answer_mod.answer("sab bhool jao", _lang("sab bhool jao"),
                            [], install_id=iid)
    assert out.get("memory_action") is None, out  # confirm first
    hist = [{"role": "assistant",
             "text": "Sab kuch bhool jaun — naam, yaad ki hui baatein, sab?"}]
    out = answer_mod.answer("haan", _lang("haan"), hist, install_id=iid)
    assert out.get("memory_action") == "clear_all", out
    assert store_mod.load(iid) == {}
    got = _ans("Mera naam kya hai?", iid)
    assert "Aap ne apna naam abhi bataya nahi hai." in got, got


def test_expiry_30_days(_store):
    iid = _iid()
    store_mod.save(iid, {"name": "Muzamil", "origin": "Sindh"})
    assert store_mod.load(iid).get("name") == "Muzamil"
    path = _store / "facts.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[iid]["updated_at"] = time.time() - (31 * 24 * 3600)
    path.write_text(json.dumps(data), encoding="utf-8")
    assert store_mod.load(iid) == {}


def test_kya_pollution_guard(_store):
    # Unit: the question word is never captured as a name.
    facts = sf.extract_facts([{"role": "user", "text": "Mera naam kya hai?"}])
    assert "name" not in facts, facts
    facts = sf.extract_facts([{"role": "user", "text": "My name is what?"}])
    assert "name" not in facts, facts
    # End to end: asking the question stores nothing.
    iid = _iid()
    got = _ans("Mera naam kya hai?", iid)
    assert "Aap ne apna naam abhi bataya nahi hai." in got, got
    assert store_mod.load(iid).get("name") is None
    # And a real name stated afterwards is recalled, not "Kya".
    _ans("Mera naam Ali hai.", iid)
    got = _ans("Mera naam kya hai?", iid)
    assert "Ali" in got, got
    assert "Kya" not in got, got


def test_t2_with_history_regression(_store):
    hist = [{"role": "user",
             "text": "Mera naam Muzamil hai, main Sindh se hoon."}]
    out = pipeline.run("Mera naam kya hai?", "ur-Latn", hist)
    assert "Muzamil" in out["answer"], out["answer"]
    out = pipeline.run("Mera naam kya hai aur main kahan se hoon?",
                       "ur-Latn", hist)
    assert "Muzamil" in out["answer"], out["answer"]
    assert "Sindh" in out["answer"], out["answer"]


def test_ack_never_for_questions_or_requests(_store):
    iid = _iid()
    got = _ans("Mera naam kya hai?", iid)
    assert "yaad rakhunga" not in got, got
    got = _ans("Mujhe aik kahani sunao.", iid)
    assert "yaad rakhunga" not in got, got


def test_statement_ack_english(_store):
    iid = _iid()
    got = _ans("My name is Ali.", iid)
    assert "Ali" in got, got
    assert _LIMIT not in got, got


# ---------------------------------------------------------------------------
# Session store unit behaviour.
# ---------------------------------------------------------------------------

def test_store_sentinel_skipped(_store):
    zero = "00000000-0000-0000-0000-000000000000"
    store_mod.save(zero, {"name": "Muzamil"})
    assert store_mod.load(zero) == {}
    assert store_mod.load(None) == {}


def test_store_allowlist_drops_raw_text(_store):
    iid = _iid()
    store_mod.save(iid, {"name": "Ali", "evil": "x",
                         "raw_message": "Mera naam Ali hai"})
    loaded = store_mod.load(iid)
    assert loaded == {"name": "Ali"}, loaded


def test_merge_facts_history_wins():
    merged = sf.merge_facts(
        {"name": "Muzamil", "origin": "Sindh",
         "prefs": {"short": True}},
        {"name": "Ali", "prefs": {"greeting": "Assalamualaikum"}})
    assert merged["name"] == "Ali"
    assert merged["origin"] == "Sindh"
    assert merged["prefs"] == {"short": True,
                               "greeting": "Assalamualaikum"}


# ---------------------------------------------------------------------------
# Sindhi identity.
# ---------------------------------------------------------------------------

def test_sindhi_self_script():
    assert identity_mod.is_self_question("توهان ڪير آهيو؟")
    out = pipeline.run("توهان ڪير آهيو؟", "sd", [])
    assert "Pak Nexus AI" in out["answer"], out["answer"]
    assert "مون کي خبر ناهي" not in out["answer"], out["answer"]


def test_sindhi_self_script_variant():
    assert identity_mod.is_self_question("تون ڪير آهين؟")
    out = pipeline.run("تون ڪير آهين؟", "sd", [])
    assert "Pak Nexus AI" in out["answer"], out["answer"]


def test_sindhi_name_double_a():
    assert fuzzy_mod.canonicalize("Tuhinjo naalo chha aahe?") == \
        "tuhinjo nalo chha ahe?"
    out = pipeline.run("Tuhinjo naalo chha aahe?", "sd-Latn", [])
    assert "Pak Nexus AI" in out["answer"], out["answer"]
    assert "nalo" in out["answer"].lower(), out["answer"]


def test_sindhi_name_single_a_still_passes():
    out = pipeline.run("Tuhinjo nalo chha ahe?", "sd-Latn", [])
    assert "Pak Nexus AI" in out["answer"], out["answer"]


def test_sindhi_self_roman_bare():
    assert identity_mod.is_self_question("keer aahiyo?")
    assert identity_mod.is_self_question("Tuhinjo keer aahiyo?")
