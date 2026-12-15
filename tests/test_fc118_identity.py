"""FC-118 (identity "who are you" -> research dump / random topic change) —
2026-12-15, owner phone test ~13:28 PKT, parent-verified with own
curls ~13:29 PKT.

Live bug:
  - "Kon ho aap" -> "Kon ho ke baare mein: Khelna Con Ho SoundCloud
    par aur discover followers SoundCloud | Stream tracks par, albums,
    playlists desktop par aur mobile. (Zariya: Serper — 15 Dec 2026)".
    Correct: the approved identity answer.
  - "Tum kaun ho" -> random topic change ("Cricket ki baat: Pakistan
    ne 1992 ka World Cup Imran Khan ki captaincy mein jeeta tha..." /
    "Science ki baat: Sooraj ki roshni..."). Correct: identity.
  - "Who are you" -> dead-end honest limitation. Correct: "I'm PakGPT".

Root cause: identity.detect() never returned "self" — the IDENTITY
table holds the "self" answers in 14 languages, but no rule matched
"who are you" phrasings, so the questions fell through to research
(a SoundCloud artist named "Kon Ho") or the composer's random topic
change.

Fixes by design (two layers, same as FC-112):
  1. IDENTITY FIRST: identity.detect() gains the "self" rule
     (is_self_question, the shared canonical check): "who are you" /
     "Kon ho aap" / "Tum kaun ho" / "Aap kaun hain" / "Tum kya ho" /
     Urdu-script "آپ کون ہیں" / "apne baare mein batao" / "Tell me
     about yourself". The router's step 1a then returns IDENTITY/self
     and the pipeline answers verbatim from the identity table.
  2. RESEARCH GUARD: research_guard.is_identity_question() +
     decide_research denies research for any identity question
     (denied_identity_kb_only) — the backstop for phrasings detect()
     misses or follow-up resolutions.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import identity as identity_mod
from app import research_guard as guard_mod

TOKEN = str(uuid.uuid4())
HEADERS = {"Authorization": f"Bearer {TOKEN}"}

client = TestClient(app)


def _ask(message, lang=None):
    body = {"install_id": TOKEN, "message": message, "history": []}
    if lang:
        body["language"] = lang
    r = client.post("/v1/answer", json=body, headers=HEADERS)
    assert r.status_code == 200, (message, r.status_code, r.text[:200])
    assert r.json()["quality_check"] == "passed", (message, r.json())
    return r.json()["answer"]


# ---------------------------------------------------------------------------
# Layer 1 — detect() returns "self" for "who are you" phrasings.
# ---------------------------------------------------------------------------

SELF_POSITIVES = [
    "Kon ho aap",
    "Tum kaun ho",
    "Who are you",
    "Who are you?",
    "Aap kaun hain",
    "Aap kaun hain?",
    "Tum kya ho",
    "Aap kya hain?",
    "Tu kaun hai?",
    "Kaun ho?",
    "Kaun ho bhai?",
    "Who r u?",
    "آپ کون ہیں؟",
    "تم کون ہو؟",
    "Apne baare mein batao",
    "Mujhe apne baare mein batao",
    "Tell me about yourself",
    "Introduce yourself",
    "What are you?",
]


@pytest.mark.parametrize("msg", SELF_POSITIVES)
def test_identity_detect_self_positives(msg):
    assert identity_mod.detect(msg) == "self", msg
    assert identity_mod.is_self_question(msg) is True, msg


# Negatives: third-person / other-person / "which" questions are NOT
# identity — they must not steal the identity answer.
SELF_NEGATIVES = [
    ("Pakistan ke baani kaun hain?", None),   # KB founder (Jinnah)
    ("Woh kaun hain?", None),                # who is HE?
    ("Us ka naam kya hai?", None),           # third person's name
    ("Apple ka CEO kaun hai?", None),        # other company
    ("Tum kaun se sheher se ho?", None),     # "kaun se" = which
    ("What are you doing?", None),           # doing, not being
    ("Mere baare mein kya jante ho?", None),  # about ME, the user
    ("Quaid-e-Azam kaun the?", None),        # historical person
    ("Tum kahan se ho?", "from"),            # where-from (identity, other topic)
]


@pytest.mark.parametrize("msg,want", SELF_NEGATIVES)
def test_identity_detect_self_negatives(msg, want):
    assert identity_mod.detect(msg) == want, msg
    assert identity_mod.is_self_question(msg) is False, msg


# ---------------------------------------------------------------------------
# Layer 2 — the research guard denies identity questions outright.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("msg", SELF_POSITIVES)
def test_identity_guard_denies(msg):
    assert guard_mod.is_identity_question(msg) is True, msg
    d = guard_mod.decide_research(
        intent="direct_question", category="GENERAL_KNOWLEDGE",
        message=msg, effective=msg, kb_missed=True)
    assert d.allowed is False, msg
    assert d.reason == "denied_identity_kb_only", msg


@pytest.mark.parametrize("msg,want", SELF_NEGATIVES)
def test_identity_guard_allows_non_identity(msg, want):
    # The guard must not deny a non-identity question (the founder /
    # which-city / third-person cases still research normally).
    assert guard_mod.is_identity_question(msg) is False, msg


# ---------------------------------------------------------------------------
# Live endpoint — the identity answer, never a dump or a topic change.
# ---------------------------------------------------------------------------

LIVE_CASES = [
    ("Kon ho aap", "ur-Latn", "Main PakGPT hoon"),
    ("Tum kaun ho", "ur-Latn", "Main PakGPT hoon"),
    ("Who are you?", "en", "I'm PakGPT"),
    ("Aap kaun hain", "ur-Latn", "Main PakGPT hoon"),
    ("Tum kya ho", "ur-Latn", "Main PakGPT hoon"),
    ("آپ کون ہیں؟", "ur", "میں PakGPT ہوں"),
    ("Apne baare mein batao", "ur-Latn", "Main PakGPT hoon"),
    ("Tell me about yourself", "en", "I'm PakGPT"),
]

FORBIDDEN = ("SoundCloud", "Serper", "Zariya", "Source:", "Cricket",
             "1992", "Sooraj ki roshni", "http")


@pytest.mark.parametrize("msg,lang,want", LIVE_CASES)
def test_fc118_live_identity_answer(msg, lang, want):
    ans = _ask(msg, lang=lang)
    assert want in ans, (msg, ans)
    assert "Unknown Interactive" in ans, (msg, ans)
    for bad in FORBIDDEN:
        assert bad not in ans, (msg, bad, ans)
