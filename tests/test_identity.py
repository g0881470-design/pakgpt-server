"""PakGPT server — identity in EVERY language + Bengali support.

Owner orders 2026-12-13 ~20:53 PKT ("Pakistan ki har language
samjhe") and ~20:55 PKT (pure native-script Sindhi / Punjabi /
Bengali): identity questions (name, who made me, CEO, company,
where from) must work in English, Roman Urdu, Urdu script, Punjabi
(Gurmukhi + Roman), Sindhi (script + Roman), Pashto (script +
Roman), Balochi (script + Roman), Saraiki (script + Roman) and
Bengali (script + Roman) — each answered VERBATIM in the user's own
language and script.

Failures that drove this file:
- Roman Sindhi "Tuhinjo nalo chha ahe?" -> English honest limitation
  (wrong language AND wrong content; detection returned "other").
- Sindhi script / Punjabi Roman identity -> in-language honest
  limitation (language right, content wrong).
- Roman Urdu "Tumhara naam kya hai?" -> research hijacked it with a
  FILM article ("Dekha Pyar Tumhara", 1985).
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import identity as identity_mod
from app.language import detect_language

TOKEN = f"anon-{uuid.uuid4()}"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}

client = TestClient(app)


def ask(message, lang=None):
    body = {"install_id": TOKEN, "message": message, "history": []}
    if lang:
        body["language"] = lang
    r = client.post("/v1/answer", json=body, headers=HEADERS)
    assert r.status_code == 200, (message, r.status_code, r.text[:200])
    assert r.json()["quality_check"] == "passed", (message, r.json())
    return r.json()["answer"]


# --- Detection: Roman Sindhi / Balochi / Pashto / Saraiki / Bengali. ---

@pytest.mark.parametrize("msg,want", [
    ("Tuhinjo nalo chha ahe?", "sd-Latn"),
    ("Tuhada naa ki hai?", "pa-Latn"),
    ("Sta num tsa de?", "ps-Latn"),
    ("Taw naam chi ent?", "bal-Latn"),
    ("Tuhada naa ke hai?", "skr-Latn"),
    ("Apni kemon achhen?", "bn-Latn"),
    ("আপনার নাম কী?", "bn"),
    ("توهانجو نالو ڇا آهي؟", "sd"),
    ("ਤੁਹਾਡਾ ਨਾਮ ਕੀ ਹੈ?", "pa"),
    ("تمہارا نام کیا ہے؟", "ur"),
])
def test_identity_detection(msg, want):
    assert detect_language(msg) == want, (msg, detect_language(msg))


# --- Name in every language (via the live endpoint). ---
# The answer must contain "PakGPT" and be in the user's script.

NAME_CASES = [
    ("What is your name?", "en", "My name is PakGPT"),
    ("Tumhara naam kya hai?", "ur-Latn", "Mera naam PakGPT hai"),
    ("تمہارا نام کیا ہے؟", "ur", "میرا نام PakGPT ہے"),
    ("ਤੁਹਾਡਾ ਨਾਮ ਕੀ ਹੈ?", "pa", "ਮੇਰਾ ਨਾਮ PakGPT ਹੈ"),
    ("Tuhada naa ki hai?", "pa-Latn", "Mera naa PakGPT hai"),
    ("توهانجو نالو ڇا آهي؟", "sd", "منهنجو نالو PakGPT آهي"),
    ("Tuhinjo nalo chha ahe?", "sd-Latn", "Munhjo nalo PakGPT ahe"),
    ("ستا نوم څه دی؟", "ps", "زما نوم PakGPT دی"),
    ("Sta num tsa de?", "ps-Latn", "Zma num PakGPT de"),
    ("تئی نام چی انت؟", "bal", "منی نام PakGPT انت"),
    ("Taw naam chi ent?", "bal-Latn", "Mani naam PakGPT ent"),
    ("تیڈا ناں کی ہے؟", "skr", "میڈا ناں PakGPT ہے"),
    ("Tuhada naa ke hai?", "skr-Latn", "Meda naa PakGPT hai"),
    ("আপনার নাম কী?", "bn", "আমার নাম PakGPT"),
    ("Apnar naam ki?", "bn-Latn", "Amar naam PakGPT"),
]


@pytest.mark.parametrize("msg,lang,want", NAME_CASES)
def test_identity_name_all_languages(msg, lang, want):
    a = ask(msg, lang=lang)
    assert want in a, (msg, lang, a)


def test_identity_detect_all_name_cases():
    for msg, _lang, _want in NAME_CASES:
        assert identity_mod.detect(msg) == "name", msg


# --- Maker / CEO / company / where-from. ---

def test_identity_maker():
    a = ask("PakGPT ko kis ne banaya?", lang="ur-Latn")
    assert "Unknown Interactive" in a and "Muzamil" in a, a
    a = ask("Who made you?", lang="en")
    assert "Unknown Interactive" in a and "Muzamil" in a, a
    a = ask("তোমাকে কে তৈরি করেছে?", lang="bn")
    assert "Unknown Interactive" in a, a


def test_identity_ceo():
    a = ask("The Unknown Interactive ke CEO kaun hain?", lang="ur-Latn")
    assert "Muzamil Hussain Gupchani" in a, a
    a = ask("The Unknown Interactive-এর CEO কে?", lang="bn")
    assert "Muzamil Hussain Gupchani" in a, a


def test_identity_company():
    a = ask("The Unknown Interactive kya hai?", lang="ur-Latn")
    assert "PakGPT" in a and "company" in a, a


def test_identity_from():
    a = ask("Tum kahan se ho?", lang="ur-Latn")
    assert "Pakistan" in a, a
    a = ask("Where are you from?", lang="en")
    assert "Pakistan" in a, a


# --- Negatives: third-person / other-company / thing questions are
# NOT identity — they must not steal the identity answer.

@pytest.mark.parametrize("msg", [
    "Us ka naam kya hai?",
    "Mera naam Ali hai",
    "Ye kis ne banaya?",
    "Apple ka CEO kaun hai?",
    "Pakistan ka capital kya hai?",
])
def test_identity_negative(msg):
    assert identity_mod.detect(msg) is None, msg


# --- Bengali: greeting + honest limitation in Bengali script. ---

def test_bengali_greeting():
    a = ask("আসসালামু আলাইকুম", lang="bn")
    assert "ওয়ালাইকুম আসসালাম" in a, a


def test_bengali_dont_know():
    a = ask("ঢাকার জনসংখ্যা কত?", lang="bn")
    # Either a Bengali answer or the Bengali honest limitation —
    # never English.
    assert "ঢাকা" in a or "দুঃখিত" in a, a
    assert "I don't have" not in a, a


def test_bengali_switch():
    a = ask("Bengali mein baat karo", lang="ur-Latn")
    assert "ওয়ালাইকুম আসসালাম" in a or "আসসালামু" in a, a
