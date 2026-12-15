"""MEM-FIX stateless (M-14 / M-16 / M-18 / M-26) regression tests.

Server-side, per-request only: the server holds no session state,
so a deletion is SIGNALLED via out["memory_action"] and the app
clears its local session/profile. Time-gap (>10 min) and
expired-session cases CANNOT be seen server-side (the history
carries no timestamps) — they are Deploy E / app-side and are
NOT asserted here.
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/apk-build/pakgpt-server")

from app import memory as memory_mod  # noqa: E402
from app import pipeline  # noqa: E402


def _run(msg, hist=None, lang="ur-Latn"):
    return pipeline.run(msg, lang, hist or [])


# ---------------------------------------------------------------------------
# M-26 deletion — unit level.
# ---------------------------------------------------------------------------

def test_delete_bare_session():
    out = memory_mod.detect_deletion("Bhool jao ye sab.", "ur-Latn", [])
    assert out is not None
    assert out["action"] == "clear_session"
    assert "bhool gaya" in out["reply"]


def test_delete_bare_english():
    out = memory_mod.detect_deletion("Forget all this.", "en", [])
    assert out is not None
    assert out["action"] == "clear_session"


def test_delete_name():
    out = memory_mod.detect_deletion("mera naam bhool jao", "ur-Latn", [])
    assert out is not None
    assert out["action"] == "delete_name"


def test_delete_all_asks_confirmation_first():
    # Batch 1c (2026-12-15): the 'sab' request turn emits NO
    # action — it only asks the one confirmation question; the
    # app clears on the turn-2 "clear_all" / "cancel_all" signal
    # (DEL-A gate: an action on the request turn fails).
    out = memory_mod.detect_deletion("sab bhool jao", "ur-Latn", [])
    assert out is not None
    assert out["action"] is None
    assert "Sab kuch bhool jaun" in out["reply"]


def test_delete_all_confirm_clears():
    hist = [{"role": "assistant",
             "text": "Sab kuch bhool jaun — naam, yaad ki hui baatein, sab?"}]
    out = memory_mod.detect_deletion("haan", "ur-Latn", hist)
    assert out is not None
    assert out["action"] == "clear_all"


def test_delete_all_decline_clears_nothing():
    hist = [{"role": "assistant",
             "text": "Sab kuch bhool jaun — naam, yaad ki hui baatein, sab?"}]
    out = memory_mod.detect_deletion("nahi", "ur-Latn", hist)
    assert out is not None
    assert out["action"] == "cancel_all"


def test_delete_future_tense_is_not_a_command():
    # "Main kal bhool jao ga" is a statement about forgetting,
    # never a deletion command.
    assert memory_mod.detect_deletion("Main kal bhool jao ga",
                                      "ur-Latn", []) is None
    assert memory_mod.detect_deletion("Bhool jana aasan nahi hai",
                                      "ur-Latn", []) is None


def test_delete_statement_is_not_a_command():
    assert memory_mod.detect_deletion("Main bhool gaya tha",
                                      "ur-Latn", []) is None
    assert memory_mod.detect_deletion("I forgot my keys",
                                      "en", []) is None


# ---------------------------------------------------------------------------
# M-18 switch-back — unit level.
# ---------------------------------------------------------------------------

TSB_HIST = [
    {"role": "user", "text": "Sialkot kis cheez ke liye mashhoor hai?"},
    {"role": "assistant",
     "text": "Sialkot sports ka saman aur surgical aalaat ke liye mashhoor hai."},
    {"role": "user", "text": "ab daal ki recipe batao."},
    {"role": "assistant",
     "text": "Daal ke liye masoor daal, pyaaz, tamatar aur masale chahiye hote hain."},
]


def test_switchback_named_with_question():
    out = memory_mod.detect_switchback(
        "wapas Sialkot ki baat karte hain — wahan ki sab se mashhoor "
        "cheez kya banti hai?", TSB_HIST)
    assert out == "Sialkot ki sab se mashhoor cheez kya banti hai?"


def test_switchback_named_bare():
    out = memory_mod.detect_switchback("wapas Sialkot ki baat karte hain",
                                       TSB_HIST)
    assert out == "Sialkot ke baare mein batao"


def test_switchback_bare_pronoun_restores_previous():
    out = memory_mod.detect_switchback("wapas us ki baat karo", TSB_HIST)
    # Previous entity in the stack is Sialkot (daal is current).
    assert out == "Sialkot ke baare mein batao"


def test_switchback_no_wapas_is_none():
    assert memory_mod.detect_switchback("Sialkot kaisa sheher hai?",
                                        TSB_HIST) is None
    assert memory_mod.detect_switchback("wapas ja raha hoon",
                                        TSB_HIST) is None


# ---------------------------------------------------------------------------
# M-16 clarify — unit level.
# ---------------------------------------------------------------------------

def test_clarify_no_candidate_place():
    q = memory_mod.dangling_pronoun_question("us ki abadi kitni hai?",
                                             "ur-Latn", [])
    assert q is not None
    assert "Kis jagah" in q


def test_clarify_no_candidate_person():
    q = memory_mod.dangling_pronoun_question("us ka score kya raha?",
                                             "ur-Latn", [])
    assert q is not None
    assert "khiladi" in q or "Kis" in q


def test_clarify_no_candidate_english():
    q = memory_mod.dangling_pronoun_question("What is its population?",
                                             "en", [])
    assert q is not None
    assert "place" in q.lower()


def test_clarify_one_candidate_is_none():
    hist = [{"role": "user", "text": "Pakistan ka capital kya hai?"},
            {"role": "assistant",
             "text": "Pakistan ka capital Islamabad hai."}]
    q = memory_mod.dangling_pronoun_question("wahan ka mausam kaisa hai?",
                                             "ur-Latn", hist)
    assert q is None


def test_clarify_two_candidates_names_both():
    hist = [{"role": "user",
             "text": "Babar Azam aur Virat Kohli kaun hain?"},
            {"role": "assistant",
             "text": "Babar Azam Pakistan ke batsman hain aur Virat Kohli India ke batsman hain."}]
    q = memory_mod.dangling_pronoun_question("us ka score kya raha?",
                                             "ur-Latn", hist)
    assert q is not None
    assert "Babar Azam" in q and "Virat Kohli" in q


def test_clarify_statement_does_not_fire():
    # A statement with "wahan" and no referent is chat, not a
    # question — never clarify on it.
    q = memory_mod.dangling_pronoun_question("wahan bohat acha hai",
                                             "ur-Latn", [])
    assert q is None


def test_clarify_no_pronoun_is_none():
    q = memory_mod.dangling_pronoun_question("Lahore kaisa sheher hai?",
                                             "ur-Latn", [])
    assert q is None


# ---------------------------------------------------------------------------
# Pipeline level — the live behaviours these fix.
# ---------------------------------------------------------------------------

def test_pipeline_clarify_no_candidate():
    out = _run("us ki abadi kitni hai?")
    assert "Kis jagah" in out["answer"]
    assert "Abadi Group" not in out["answer"]
    assert "http" not in out["answer"]


def test_pipeline_clarify_wahan_food():
    out = _run("wahan ka khana kaisa milta hai?")
    assert "Kis jagah" in out["answer"]
    assert "wahan ki baat ho rahi hai" not in out["answer"]


def test_pipeline_delete_bare():
    hist = [{"role": "user",
             "text": "Islamabad ke baare mein baat ho rahi thi."},
            {"role": "assistant",
             "text": "Islamabad ke baare mein baat hui."}]
    out = _run("Bhool jao ye sab.", hist)
    assert out["answer"].startswith("Theek hai")
    assert out.get("memory_action") == "clear_session"
    assert "Hera Pheri" not in out["answer"]
    assert "http" not in out["answer"]


def test_pipeline_delete_name():
    out = _run("mera naam bhool jao")
    assert out.get("memory_action") == "delete_name"
    assert "bhool gaya" in out["answer"]


def test_pipeline_delete_all_confirmation():
    out = _run("sab bhool jao")
    # Batch 1c: no memory_action on the request turn — ask only.
    assert out.get("memory_action") is None
    assert "Sab kuch bhool jaun" in out["answer"]


def test_pipeline_switchback_named():
    out = _run("wapas Sialkot ki baat karte hain — wahan ki sab se "
               "mashhoor cheez kya banti hai?", TSB_HIST)
    assert "Sialkot" in out["answer"]
    assert "wapas ke baare" not in out["answer"]
    assert "daal" not in out["answer"].lower()


def test_pipeline_fc051_maine_not_topic():
    out = _run("abhi to maine sirf aik cup chai pi hai, kuch khaya "
               "nahi, bhook bhi nahi lag rahi")
    assert "maine ki baat" not in out["answer"]
    assert "maine ke baare" not in out["answer"]
