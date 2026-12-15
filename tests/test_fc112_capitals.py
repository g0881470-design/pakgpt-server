"""FC-112 (capital of Malaysia -> CapitaLand research dump) —
2026-12-15, owner phone test ~13:01 PKT, parent-verified with own
curl ~13:03 PKT (identical answer).

Live bug:
  - "What is the capital of Malaysia" -> "CapitaLand Malaysia
    Trust's net profit for the third quarter ended Sept 30, 2026
    (Q3 2026) rose to RM47.02 million from RM34.69 million in the
    ... (Source: Serper — 15 Dec 2026)". Correct: Kuala Lumpur.

Root cause: the KB held only 19 country capitals (plus 6 Pakistan
provinces). Malaysia was missing, so the question fell through to
research — and Serper returned the similarly-named company
(CapitaLand Malaysia Trust, a REIT), which the pipeline pasted
into the chat with a source line. Same research-dump class as
FC-105/106.

Owner reinforcement (voice ~13:03 PKT): "Ye to main ne is ko
research ka bola bhi nahi hai!" — the hard rule: the bot NEVER
does research on a question the user did not ask it to research,
and NEVER shows raw research results. Research grows the model's
OWN knowledge (learn, don't dump) and is invisible to the user.
A simple factual question is answered from the KB, period; if the
KB lacks the fact, the bot says so briefly / learns it silently.

Fixes by design (two layers):
  1. KB FIRST: the world capitals table — every UN member state +
     Vatican City, Palestine, Taiwan, Kosovo (195 new "capital of
     <country>" triggers in kb_server_additions.json, built by
     staging/merge-tools/build_capitals_fc112.py). One sentence
     each: "X is the capital of Y." — the translator's _CAPITAL_RE
     renders it into Roman Urdu, so no answer_ur_latn is needed.
     Volatile cases verified by web search 2026-12-15: Kazakhstan
     = Astana (renamed back Sep 2022); Indonesia = Jakarta
     (Nusantara is the future capital, no transfer decree issued).
  2. RESEARCH GUARD: app/research_guard.py denies research for ANY
     "capital of X" question (reason denied_capital_kb_only) — the
     KB is the only source for capitals. A capital the KB misses
     falls through to the honest limitation (step 12), which also
     queues it for verified learning. "Capital punishment" /
     "capital letter" carry no "of"/"ka", so they still research.
  3. Urdu-script capitals: "dar-ul-hakumat" -> "capital" in
     _to_english_topic, so "پاکستان کا دارالحکومت کیا ہے؟" reaches
     the KB table (it dead-ended before).
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import pipeline as pipeline_mod
from app import research_guard as guard_mod

TOKEN = str(uuid.uuid4())
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _ask(text, history=None):
    with TestClient(app) as client:
        resp = client.post(
            "/v1/answer",
            json={"install_id": TOKEN, "message": text,
                  "history": history or []},
            headers=HEADERS)
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# Layer 2 — the research guard denies capital questions outright.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "What is the capital of Malaysia",
    "What is the capital city of Australia?",
    "Malaysia ka capital kya hai?",
    "Malaysia ka capital kya hai",
    "Pakistan ka darul hakumat kya hai?",
    "پاکستان کا دارالحکومت کیا ہے؟",
    "Bharat ki rajdhani kya hai?",
])
def test_fc112_guard_detects_capital_questions(text):
    assert guard_mod.is_capital_question(text), text


@pytest.mark.parametrize("text", [
    "What is capital punishment?",
    "What is a capital letter?",
    "How much capital do I need to start a shop?",
])
def test_fc112_guard_allows_non_capital_questions(text):
    assert not guard_mod.is_capital_question(text), text


def test_fc112_guard_denies_research_for_capitals():
    d = guard_mod.decide_research(
        intent="question", category="GENERAL_KNOWLEDGE",
        message="What is the capital of Malaysia",
        effective="What is the capital of Malaysia", kb_missed=True)
    assert d.allowed is False, d
    assert d.reason == "denied_capital_kb_only", d


def test_fc112_guard_allows_other_factual_research():
    d = guard_mod.decide_research(
        intent="question", category="GENERAL_KNOWLEDGE",
        message="What is capital punishment?",
        effective="What is capital punishment?", kb_missed=True)
    assert d.allowed is True, d


def test_fc112_dar_ul_hakumat_translates_to_capital():
    topic = pipeline_mod._to_english_topic(
        "پاکستان کا دارالحکومت کیا ہے؟")
    assert "capital" in topic, topic


# ---------------------------------------------------------------------------
# Layer 1 — exact owner wording + capital table, end to end.
# ---------------------------------------------------------------------------

def test_fc112_malaysia_exact_owner_wording():
    d = _ask("What is the capital of Malaysia")
    assert "Kuala Lumpur" in d["answer"], d["answer"]
    assert "CapitaLand" not in d["answer"], d["answer"]
    assert "(Source:" not in d["answer"], d["answer"]
    assert "(Zariya:" not in d["answer"], d["answer"]


@pytest.mark.parametrize("text, needle", [
    ("Malaysia ka capital kya hai?", "Kuala Lumpur"),
    ("What is the capital of Singapore?", "Singapore"),
    ("What is the capital of Indonesia?", "Jakarta"),
    ("What is the capital of Kazakhstan?", "Astana"),
    ("What is the capital of Bolivia?", "Sucre"),
    ("What is the capital of South Africa?", "Pretoria"),
    ("What is the capital of Sri Lanka?", "Sri Jayawardenepura Kotte"),
    ("What is the capital of Tanzania?", "Dodoma"),
    ("What is the capital of Nauru?", "Yaren"),
    ("What is the capital of Palau?", "Ngerulmud"),
    ("What is the capital of the United States?", "Washington"),
    ("What is the capital of Turkiye?", "Ankara"),
    ("What is the capital of Czech Republic?", "Prague"),
    ("What is the capital of France?", "Paris"),
    ("What is the capital of Australia?", "Canberra"),
    ("What is the capital city of Australia?", "Canberra"),
    ("What is the capital of Vatican City?", "Vatican City"),
    ("What is the capital of Palestine?", "Ramallah"),
    ("What is the capital of Taiwan?", "Taipei"),
    ("What is the capital of Kosovo?", "Pristina"),
    ("What is the capital of Myanmar?", "Naypyidaw"),
    ("What is the capital of Eswatini?", "Mbabane"),
    ("Punjab ka capital kya hai?", "Lahore"),
    ("What is the capital of England?", "London"),
])
def test_fc112_capital_table(text, needle):
    d = _ask(text)
    assert needle in d["answer"], (text, d["answer"])
    assert "CapitaLand" not in d["answer"], d["answer"]
    assert "(Source:" not in d["answer"], d["answer"]


def test_fc112_unknown_capital_is_honest_not_a_dump():
    # A capital the KB does not hold (fictional place) must get the
    # honest limitation — never a research dump about a company.
    d = _ask("What is the capital of Atlantis?")
    assert "CapitaLand" not in d["answer"], d["answer"]
    assert "(Source:" not in d["answer"], d["answer"]
    assert "(Zariya:" not in d["answer"], d["answer"]


def test_fc112_script_capital_question():
    d = _ask("پاکستان کا دارالحکومت کیا ہے؟")
    assert "Islamabad" in d["answer"], d["answer"]


# ---------------------------------------------------------------------------
# Owner-verification set: none of these may show a research dump or
# a source line (reinforcement 15 Dec ~13:03 PKT).
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "What is the capital of Malaysia",
    "OK, no problem brother",
    "Pakistan ke baani kaun hain?",
])
def test_fc112_no_dump_verification_set(text):
    d = _ask(text)
    assert "(Source:" not in d["answer"], (text, d["answer"])
    assert "(Zariya:" not in d["answer"], (text, d["answer"])
    assert "(ذریعہ:" not in d["answer"], (text, d["answer"])
    assert "CapitaLand" not in d["answer"], (text, d["answer"])
