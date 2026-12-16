"""FC-110 (Pakistan founder confusion) + FC-111 (qaumi zaban answers
Punjabi) — 2026-12-15, owner phone tests, parent-verified with own
curls ~12:10 PKT.

Live bugs:
  - "Pakistan ke baani kaun hain?" -> on his phone: "The Unknown
    Interactive ke founder Muzamil Hussain Gupchani hain"; parent
    curl: a generic Pakistan overview with NO founder at all.
    Correct: Quaid-e-Azam Muhammad Ali Jinnah.
  - "Pakistan ki qaumi zaban kaun si hai?" -> "Punjabi duniya mein
    taqreeban 14 crore log bolte hain..." (identical on parent curl).
    Correct: Urdu.

Root causes (same identity-routing family as FC-059):
  - "baani" (long-vowel spelling of "bani") was not in the
    pipeline translation map, so the founder KB entries could never
    match and the generic "pakistan" entry won.
  - "qaumi"/"zaban" were not translated either, so "national
    language of pakistan" never matched and research answered
    about Punjabi.
  - "The Unknown Interactive ke founder kaun hain?" routed
    IDENTITY but hit the generic "company" topic, whose answer
    never names the founder.

Fixes by design:
  - pipeline translation map: baani/baany -> founder, qaumi/qomi/
    qoumi -> national, zaban/zuban/zubaan -> language.
  - router _SCRIPT_WORDS: "بانی" -> baani, "زبان" -> zaban.
  - kb_server_additions.json: Roman-Urdu triggers for both exact
    owner wordings + answer_ur_latn for "national language of
    pakistan" (it had none — a Roman Urdu user got English).
  - identity.py: NEW "founder" topic, fired ONLY when the company
    is named; "Pakistan ke baani" never reaches identity.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import identity as identity_mod
from app import pipeline as pipeline_mod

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
# Translation map: the by-design fix (generalises to variants).
# ---------------------------------------------------------------------------

def test_fc110_baani_translates_to_founder():
    topic = pipeline_mod._to_english_topic("Pakistan ke baani kaun hain?")
    assert "founder" in topic, topic
    assert "baani" not in topic, topic


def test_fc111_qaumi_zaban_translates_to_national_language():
    topic = pipeline_mod._to_english_topic(
        "Pakistan ki qaumi zaban kaun si hai?")
    assert "national" in topic and "language" in topic, topic
    assert "qaumi" not in topic and "zaban" not in topic, topic


@pytest.mark.parametrize("text", [
    "Pakistan ka baani kaun hai?",
    "Pakistan ke bani kaun thay?",
    "Pakistan ki qomi zaban kya hai?",
    "Pakistan ki qaumi zuban kaun si hai?",
])
def test_fc110_111_spelling_variants_translate(text):
    topic = pipeline_mod._to_english_topic(text)
    assert "baani" not in topic and "qaumi" not in topic, topic


def test_fc111_boli_jati_translate_to_spoken():
    topic = pipeline_mod._to_english_topic("Sindhi kahan boli jati hai?")
    assert "spoken" in topic, topic
    assert "boli" not in topic and "jati" not in topic, topic


@pytest.mark.parametrize("text, needle", [
    ("Punjabi kis mulk mein boli jati hai?", "Punjabi"),
    ("Pakistan mein sab se zyada kaun si zaban boli jati hai?", "Punjabi"),
    ("Sindhi kahan boli jati hai?", "Sindhi"),
    ("Pakistan ki qaumi zaban Urdu hai ya Punjabi?", "Urdu"),
])
def test_fc111_language_guards(text, needle):
    d = _ask(text)
    assert needle in d["answer"], (text, d["answer"])
    if needle == "Urdu":
        assert "14 crore" not in d["answer"], d["answer"]


# ---------------------------------------------------------------------------
# Exact owner wordings, end to end.
# ---------------------------------------------------------------------------

def test_fc110_founder_exact_owner_wording():
    d = _ask("Pakistan ke baani kaun hain?")
    ans = d["answer"]
    assert "Jinnah" in ans, ans
    assert "Quaid-e-Azam" in ans, ans
    assert "Muzamil" not in ans, ans
    assert "Unknown Interactive" not in ans, ans
    assert "(Source:" not in ans and "(Zariya:" not in ans, ans


def test_fc111_qaumi_zaban_exact_owner_wording():
    d = _ask("Pakistan ki qaumi zaban kaun si hai?")
    ans = d["answer"]
    assert "Urdu" in ans, ans
    assert "Punjabi" not in ans, ans
    assert "(Source:" not in ans and "(Zariya:" not in ans, ans


@pytest.mark.parametrize("text", [
    "Pakistan ka baani kaun hai?",
    "Pakistan ke bani kaun hain?",
    "Who founded Pakistan?",
    "Who is the founder of Pakistan?",
    "Pakistan kis ne banaya?",
])
def test_fc110_founder_variants(text):
    d = _ask(text)
    assert "Jinnah" in d["answer"], (text, d["answer"])


@pytest.mark.parametrize("text", [
    "Pakistan ki qomi zaban kya hai?",
    "What is the national language of Pakistan?",
    "Pakistan ki national language kya hai?",
])
def test_fc111_qaumi_zaban_variants(text):
    d = _ask(text)
    assert "Urdu" in d["answer"], (text, d["answer"])
    assert "Punjabi" not in d["answer"], (text, d["answer"])


def test_fc110_111_urdu_script():
    d = _ask("پاکستان کے بانی کون ہیں؟")
    assert "Jinnah" in d["answer"] or "جناح" in d["answer"], d["answer"]
    d = _ask("پاکستان کی قومی زبان کون سی ہے؟")
    assert "Urdu" in d["answer"] or "اردو" in d["answer"], d["answer"]


# ---------------------------------------------------------------------------
# Company founder is a DIFFERENT question — only when named.
# ---------------------------------------------------------------------------

def test_fc110_company_founder_names_muzamil():
    assert identity_mod.detect(
        "The Unknown Interactive ke founder kaun hain?") == "founder"
    d = _ask("The Unknown Interactive ke founder kaun hain?")
    assert "Muzamil Hussain Gupchani" in d["answer"], d["answer"]


def test_fc110_pakistan_founder_never_reaches_identity():
    assert identity_mod.detect("Pakistan ke baani kaun hain?") is None
    assert identity_mod.detect("Pakistan ka baani kaun hai?") is None
    assert identity_mod.detect("Who founded Pakistan?") is None


def test_fc110_company_founder_english():
    d = _ask("Who is the founder of The Unknown Interactive?")
    assert "Muzamil Hussain Gupchani" in d["answer"], d["answer"]


# ---------------------------------------------------------------------------
# Regressions: mission, maker, Everest, greeting still correct.
# ---------------------------------------------------------------------------

def test_fc110_111_no_regression_mission_and_maker():
    d = _ask("PakGPT ko kyun banaya gaya hai? Koi khaas wajah?")
    # New mission framing (owner 2026-12-16 ~09:16 PKT): fed up
    # with paid subscriptions — never "gareeb" / "poor".
    assert "bezaar" in d["answer"], d["answer"]
    assert "ghareeb" not in d["answer"], d["answer"]
    assert "poor" not in d["answer"].lower(), d["answer"]
    d = _ask("PakGPT ko kis ne banaya?")
    assert "Unknown Interactive" in d["answer"], d["answer"]


def test_fc110_111_no_regression_everest_and_greeting():
    d = _ask("Mount Everest ki unchai kitni hai?")
    assert "8,849" in d["answer"], d["answer"]
    d = _ask("Assalamualaikum")
    assert d["answer"], d["answer"]


# ---------------------------------------------------------------------------
# Hand-written slice follow-up (2026-12-15): HW-07 "Badshahi Masjid
# kahan hai?" answered in English live — the "badshahi mosque"
# entry had no answer_ur_latn (the FL-01 pattern). Variant fill.
# ---------------------------------------------------------------------------

def test_hw07_badshahi_masjid_roman_urdu():
    d = _ask("Badshahi Masjid kahan hai?")
    assert "Lahore" in d["answer"], d["answer"]
    assert "The Badshahi Mosque" not in d["answer"], d["answer"]


# ---------------------------------------------------------------------------
# Regression-gate follow-ups (2026-12-15, live gate after hotfix):
# E3 FC-084-P02 "Duniya ka sab se zyada pani wala darya kaun sa
# hai?" answered about Portuguese — the raw path let the generated
# trigger "duniya mein portuguese bolne wale sab se zyada kahan
# hain brazil" (topic overlap 4) beat every river entry. Fix by
# design: a canonical most-water-river entry (Roman + English
# triggers). And CD2-FU-07 ("Aur English ka kya status hai?")
# wants ONE sentence — the qaumi-zaban answer_ur_latn is now a
# single sentence carrying both facts.
# ---------------------------------------------------------------------------

def test_e3_amazon_most_water_river():
    d = _ask("Duniya ka sab se zyada pani wala darya kaun sa hai?")
    assert "Amazon" in d["answer"], d["answer"]
    assert "Portuguese" not in d["answer"], d["answer"]
    assert "2,09,000" in d["answer"], d["answer"]


# ---------------------------------------------------------------------------
# FL-01 Q69-V4 (Batch 2 gate, 2026-12-15): "Iqbal ke baare mein
# kuch batao" returned a Serper dump about an X user "Iqbal
# Baloch" — the KB never matched. Root cause: the translated topic
# is just {iqbal}, and the 2-token "allama iqbal" trigger scores
# 1/2 = 0.5, which the two-token rule rejects. Single-name figures
# (Iqbal / Jinnah / Ghalib) need single-token triggers; the more
# specific multi-token entries still win whenever the question
# names more (university / real name / birthplace), verified below.
# ---------------------------------------------------------------------------

def test_fl01_iqbal_about_question():
    d = _ask("Iqbal ke baare mein kuch batao")
    assert "Iqbal" in d["answer"], d["answer"]
    assert "Baloch" not in d["answer"], d["answer"]
    assert "(Zariya:" not in d["answer"] and "(Source:" not in d["answer"]


@pytest.mark.parametrize("text, needle", [
    ("Jinnah kaun thay?", "Jinnah"),
    ("Ghalib kaun tha?", "Ghalib"),
    ("Iqbal ka asal naam kya tha?", "Muhammad Iqbal"),
    ("Allama Iqbal Open University kahan hai?", "Islamabad"),
    ("Jinnah kab paida hue?", "1876"),
])
def test_single_name_figures_no_steal(text, needle):
    d = _ask(text)
    assert needle in d["answer"], (text, d["answer"])


def test_fc111_qaumi_answer_is_one_sentence():
    d = _ask("Pakistan ki qaumi zaban kaun si hai?")
    assert "Urdu" in d["answer"] and "English" in d["answer"], d["answer"]
    assert d["answer"].count(".") <= 1, d["answer"]
