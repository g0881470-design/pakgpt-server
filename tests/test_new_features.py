"""Deploy G new features (owner orders 2026-12-16 ~22:55 / ~23:03 /
~23:09 PKT): FILE PARHNA (PDF/kitab), KAROBAR HELPER, PHOTO
SAMAJHNA (own pixel description), PARHAI HELPER (teacher bank —
science / physics / mathematics / biology strongest), NAMAZ + NEWS
LIVE (already live — probe only), TRANSLATE (offline + online),
APNI DICTIONARY (own bank, 418 words; 10,000-word target list).

Deterministic + offline: no live web, no MyMemory, no AlAdhan.
Run: .venv/bin/python -m pytest tests/test_new_features.py -q
"""
import base64
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import business as business_mod  # noqa: E402
from app import dictionary as dictionary_mod  # noqa: E402
from app import documents as documents_mod  # noqa: E402
from app import study as study_mod  # noqa: E402
from app import translate_api as translate_mod  # noqa: E402
from app import vision as vision_mod  # noqa: E402
from app import main as main_mod  # noqa: E402

INSTALL = "22222222-3333-4444-5555-666666666666"
AUTH = {"Authorization": f"Bearer {INSTALL}"}
TXT = ("Allama Iqbal was a great poet. He wrote Shikwa and Jawab-e-Shikwa. "
       "Iqbal was born in Sialkot in 1877. His poetry inspires the nation.")
B64_TXT = base64.b64encode(TXT.encode()).decode()


@pytest.fixture
def tmp_docs(monkeypatch, tmp_path):
    """Isolate the per-install document store."""
    monkeypatch.setenv("USER_DOCUMENTS_PATH", str(tmp_path / "docs.json"))
    return tmp_path


@pytest.fixture
def client():
    return TestClient(main_mod.app)


# --- 1. FILE PARHNA ---

def test_documents_save_and_list(tmp_docs):
    doc, err = documents_mod.save_document(INSTALL, "iqbal.txt", B64_TXT)
    assert err is None
    assert doc["title"] == "iqbal.txt"
    assert doc["chars"] == len(TXT)
    docs = documents_mod.list_documents(INSTALL)
    assert len(docs) == 1
    assert docs[0]["id"] == doc["id"]


def test_documents_invalid_and_unsupported(tmp_docs):
    assert documents_mod.save_document(INSTALL, "x.txt", "!!!")[1] == "not_base64"
    assert documents_mod.save_document(
        INSTALL, "x.jpg", base64.b64encode(b"abc").decode())[1] == "unsupported_type"


def test_documents_question_from_text(tmp_docs):
    documents_mod.save_document(INSTALL, "iqbal.txt", B64_TXT)
    ans = documents_mod.answer_question(
        "Iqbal Sialkot mein paida hua?", "ur-Latn", INSTALL)
    assert ans is not None
    assert "Sialkot" in ans
    assert "1877" in ans


def test_documents_no_doc_honest(tmp_docs):
    assert documents_mod.answer_question(
        "meri kitab mein kya likha hai?", "ur-Latn", INSTALL) is None
    assert "kitab" in documents_mod.no_doc_reply("ur-Latn").lower()


def test_documents_delete(tmp_docs):
    doc, _ = documents_mod.save_document(INSTALL, "iqbal.txt", B64_TXT)
    assert documents_mod.delete_document(INSTALL, doc["id"]) is True
    assert documents_mod.list_documents(INSTALL) == []


def test_documents_summary(tmp_docs):
    doc, _ = documents_mod.save_document(INSTALL, "iqbal.txt", B64_TXT)
    out = documents_mod.answer_question(
        "meri kitab ka khulasa batao", "ur-Latn", INSTALL, kind="summary")
    assert out is not None
    assert "Iqbal" in out


# --- 2. KAROBAR HELPER ---

def test_business_profit():
    kind, nums = business_mod.detect_business(
        "maine 100 rupay mein khareeda, 150 mein becha, munafa kitna hua?")
    assert kind == "profit"
    out = business_mod.render(kind, nums, "ur-Latn")
    assert "50" in out and "munafa" in out.lower()


def test_business_loss_and_pricing():
    kind, nums = business_mod.detect_business(
        "200 mein khareeda, 150 mein becha")
    assert kind == "profit"
    assert "Nuksaan" in business_mod.render(kind, nums, "ur-Latn")
    kind, nums = business_mod.detect_business(
        "khareed 100, munafa 20% chahiye, daam kya ho?")
    assert kind == "pricing"
    assert "120" in business_mod.render(kind, nums, "ur-Latn")


def test_business_discount_and_unit():
    kind, nums = business_mod.detect_business(
        "500 par 10% discount kitna hoga?")
    assert kind == "discount"
    assert "50" in business_mod.render(kind, nums, "ur-Latn")
    kind, nums = business_mod.detect_business(
        "250 rupay mein 5 kilo aata hai, aik kilo ka daam kya hai?")
    assert kind == "unit"
    assert "50" in business_mod.render(kind, nums, "ur-Latn")


def test_business_urdu_digits():
    kind, nums = business_mod.detect_business(
        "میں نے ۱۰۰ میں خریدا، ۱۵۰ میں بیچا")
    assert kind == "profit"
    assert nums["buy"] == 100 and nums["sell"] == 150


def test_business_no_false_positive():
    assert business_mod.detect_business("aaj ka mausam kaisa hai?") is None
    assert business_mod.detect_business("100 + 50 kitna hota hai?") is None
    assert business_mod.detect_business("salam, kaise ho?") is None


# --- 3. PHOTO SAMAJHNA (own pixel description) ---

def test_vision_basic_description_green():
    from PIL import Image
    img = Image.new("RGB", (200, 100), (20, 160, 50))
    out = vision_mod._basic_description(img, "ur-Latn")
    assert "200×100" in out
    assert "sabz" in out
    assert "nahi bata sakta" in out


def test_vision_basic_description_dark_square():
    from PIL import Image
    img = Image.new("RGB", (50, 50), (10, 10, 10))
    out = vision_mod._basic_description(img, "en")
    assert "50×50" in out
    assert "dark" in out


# --- 4. PARHAI HELPER ---

def test_study_photosynthesis_roman_urdu():
    out = study_mod.detect_study("photosynthesis kya hai? samjhao", "ur-Latn")
    assert out is not None
    assert "Photosynthesis" in out or "photosynthesis" in out.lower()
    assert "Misaal" in out
    assert "oxygen" in out.lower()


def test_study_physics_newton():
    out = study_mod.detect_study("Newton's laws kya hain?", "ur-Latn")
    assert out is not None and "F = ma" in out


def test_study_maths_pythagoras():
    out = study_mod.detect_study("Pythagoras theorem kya hai?", "en")
    assert out is not None and "a² + b² = c²" in out


def test_study_biology_cells():
    out = study_mod.detect_study("cell kya hai?", "ur-Latn")
    assert out is not None and "nucleus" in out.lower()


def test_study_exclusions():
    # "meaning" must reach the dictionary, not the mean lesson.
    assert study_mod.detect_study(
        "what is the meaning of love", "en") is None
    # A phone question must not get the biology cell lesson.
    assert study_mod.detect_study("cell phone kya hai?", "ur-Latn") is None
    # Weather temperature must not get the heat lesson.
    assert study_mod.detect_study(
        "aaj Lahore ka temperature kya hai?", "ur-Latn") is None
    # Unknown topic falls through.
    assert study_mod.detect_study("quantum entanglement kya hai?", "en") is None


def test_study_bank_strong_subjects():
    keys = set(study_mod.BANK)
    assert len(keys) >= 53
    for topic in ("photosynthesis", "gravity", "newton_laws", "force",
                  "energy", "fractions", "pythagoras", "algebra",
                  "cells", "dna", "digestion"):
        assert topic in keys


def test_study_eight_subjects():
    keys = set(study_mod.BANK)
    assert len(keys) >= 53
    for topic in ("periodic_table", "chemical_reaction",
                  "metals_nonmetals", "carbon", "ph_scale",
                  "pakistan_provinces",
                  "national_symbols", "continents", "oceans",
                  "democracy", "constitution", "indus_valley",
                  "mughal_empire"):
        assert topic in keys
    # The capital is a KB fact, not a lesson (Batch 2 discipline:
    # "What is the capital of Pakistan?" must get the KB answer).
    assert "pakistan_capital" not in keys


def test_study_chemistry_gk_social():
    out = study_mod.detect_study("periodic table kya hai?", "ur-Latn")
    assert out is not None and "118" in out
    out = study_mod.detect_study(
        "Pakistan ke soobe kitne hain?", "en")
    assert out is not None and "Punjab" in out
    out = study_mod.detect_study("jamhooriyat kya hai?", "ur-Latn")
    assert out is not None and "vote" in out.lower()
    out = study_mod.detect_study("Mohenjo-daro kya hai?", "ur-Latn")
    assert out is None  # KB owns Mohenjo-daro; the lesson is Indus Valley
    out = study_mod.detect_study(
        "Indus Valley Civilisation kya hai?", "ur-Latn")
    assert out is not None and "Mohenjo-daro" in out


def test_study_sindhi_all_topics():
    # Every topic must have a Sindhi answer (inline "sd" or SD_TEXTS).
    for key, topic in study_mod.BANK.items():
        assert ("sd" in topic or key in study_mod.SD_TEXTS), key


def test_study_sindhi_answers():
    out = study_mod.detect_study("photosynthesis chha aahe?", "sd-Latn")
    assert out is not None
    assert out.startswith("Halo samjhoon")
    assert "oxygen" in out.lower()
    out = study_mod.detect_study("Newton ke qawaneen samjhao", "sd")
    assert out is not None and "F = ma" in out
    out = study_mod.detect_study(
        "Pakistan ke soobe kitne hain?", "sd")
    assert out is not None and "Punjab" in out
    # A Sindhi-script question also routes to Sindhi.
    out = study_mod.detect_study("gravity chha aahe?", "sd")
    assert out is not None and "gravity" in out.lower()


# --- 5. TRANSLATE ---

def test_translate_phrase_bank():
    out, method = translate_mod.translate("How are you?", "en", "ur-Latn")
    assert out == "Aap kaise hain?" and method == "phrase"


def test_translate_nine_languages_offline():
    out, method = translate_mod.translate("How are you?", "en", "sd")
    assert out == "Tawhan kiyan aahyo?" and method == "phrase"
    out, method = translate_mod.translate("How are you?", "en", "bn")
    assert "কেমন" in out and method == "phrase"
    out, method = translate_mod.translate("Thank you very much.", "en", "ps")
    assert out == "Dera manana." and method == "phrase"


def test_translate_dictionary_word():
    out, method = translate_mod.translate("love", "en", "ur")
    assert out == "پیار" and method == "dictionary"


def test_translate_transliteration():
    out, method = translate_mod.translate("salam", "ur-Latn", "ur")
    assert out == "سلام" and method == "transliteration"


def test_translate_offline_only_blocks_online():
    out, method = translate_mod.translate(
        "This is a complicated sentence about quantum physics and the stars",
        "en", "ur", offline_only=True)
    assert out is None and method is None


def test_translate_detect_request():
    text, target = translate_mod.detect_translate_request(
        "'I love Pakistan' ka Urdu mein tarjuma karo")
    assert text == "I love Pakistan" and target == "ur"
    assert translate_mod.detect_translate_request(
        "'love' ka matlab kya hai") is None


# --- 6. APNI DICTIONARY ---

def test_dictionary_coverage():
    cov = dictionary_mod.coverage()
    assert cov["words"] == len(dictionary_mod.WORDS)
    assert cov["words"] >= 400
    assert cov["per_language"]["ur"] == cov["words"]
    assert cov["per_language"]["sd"] == cov["words"]
    assert cov["per_language"]["bn"] == cov["words"]


def test_dictionary_lookup_all_languages():
    entry = dictionary_mod.lookup("mother")
    assert entry is not None and entry[0] == "mother"
    assert dictionary_mod.lookup("maa")[0] == "mother"
    assert dictionary_mod.lookup("ماں")[0] == "mother"
    assert dictionary_mod.lookup("মা")[0] == "mother"


def test_dictionary_render():
    out = dictionary_mod.answer("mother", "ur-Latn")
    assert "maa" in out
    assert "Sindhi" in out and "Pashto" in out and "Bengali" in out
    out_en = dictionary_mod.answer("mother", "en")
    assert "female parent" in out_en


def test_dictionary_unknown_honest():
    assert dictionary_mod.answer("xylophone", "ur-Latn") is None
    assert dictionary_mod.detect_meaning_question(
        "'love' ka matlab kya hai") == "love"


# --- HTTP end-to-end ---

def test_http_document_flow(client, tmp_docs):
    r = client.post("/v1/document", json={
        "install_id": INSTALL, "filename": "iqbal.txt",
        "file_base64": B64_TXT}, headers=AUTH)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    r = client.get("/v1/document", params={"install_id": INSTALL},
                   headers=AUTH)
    assert r.status_code == 200 and len(r.json()["docs"]) == 1
    doc_id = r.json()["docs"][0]["id"]
    r = client.delete(f"/v1/document/{doc_id}",
                      params={"install_id": INSTALL}, headers=AUTH)
    assert r.status_code == 200 and r.json()["ok"] is True


def test_http_translate_and_dictionary(client):
    r = client.post("/v1/translate", json={
        "text": "How are you?", "source": "en", "target": "ur-Latn"})
    assert r.status_code == 200, r.text
    assert r.json()["translation"] == "Aap kaise hain?"
    assert r.json()["method"] == "phrase"
    r = client.post("/v1/translate", json={
        "text": "How are you?", "source": "en", "target": "sd",
        "offline_only": True})
    assert r.json()["translation"] == "Tawhan kiyan aahyo?"
    r = client.get("/v1/dictionary", params={"word": "mother",
                                             "lang": "ur-Latn"})
    assert r.status_code == 200, r.text
    assert r.json()["found"] is True
    assert r.json()["meanings"]["sd"] == "maa"
    r = client.get("/v1/dictionary", params={"word": "xylophone"})
    assert r.json()["found"] is False


def test_http_answer_business_study_dictionary(client, tmp_docs):
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "maine 100 rupay mein khareeda, 150 mein becha, munafa kitna hua?"},
        headers=AUTH)
    assert r.status_code == 200, r.text
    assert "50" in r.json()["answer"]
    assert "munafa" in r.json()["answer"].lower()
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "photosynthesis kya hai? samjhao"}, headers=AUTH)
    assert r.status_code == 200, r.text
    assert "Misaal" in r.json()["answer"]
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "'mother' ka matlab kya hai?"}, headers=AUTH)
    assert r.status_code == 200, r.text
    assert "maa" in r.json()["answer"]
    assert "Sindhi" in r.json()["answer"]
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "'I love Pakistan' ka Urdu mein tarjuma karo"},
        headers=AUTH)
    assert r.status_code == 200, r.text
    assert "Tarjuma" in r.json()["answer"] or "ترجمہ" in r.json()["answer"]


def test_http_no_hijack_maths_light_velocity(client):
    # The study bank must never hijack a computation, a KB fact or
    # an honest-limitation question (Deploy G, 2026-12-16 ~23:30 PKT).
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "What is 15 percent of 240?"}, headers=AUTH)
    assert r.status_code == 200, r.text
    assert "36" in r.json()["answer"]
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "Aik circle ka area kya hota hai agar radius 5 ho?"},
        headers=AUTH)
    assert r.status_code == 200, r.text
    assert "78.5" in r.json()["answer"]
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "What is the speed of light?"}, headers=AUTH)
    assert r.status_code == 200, r.text
    assert "299,792,458" in r.json()["answer"]
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "What is the airspeed velocity of a purple quantum banana?"},
        headers=AUTH)
    assert r.status_code == 200, r.text
    assert r.json()["confidence"] == "unverified"


def test_http_dictionary_kb_words_keep_old_answers(client):
    # Batch 2 discipline: the KB dictionary's exact answers stay
    # exact ("acha" -> "theek", "school" -> "Madrasa"), with the
    # other languages added around them.
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "\"acha\" ka matlab kya hai?"}, headers=AUTH)
    assert r.status_code == 200, r.text
    assert "theek" in r.json()["answer"]
    assert r.json()["category"] == "MULTILINGUAL"
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "aur 'school' ko Urdu mein kya kehte hain?"},
        headers=AUTH)
    assert r.status_code == 200, r.text
    assert "Madrasa" in r.json()["answer"]
    assert "'and'" not in r.json()["answer"]


def test_http_capital_is_kb_answer(client):
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "What is the capital of Pakistan? mujhe jaldi batao"},
        headers=AUTH)
    assert r.status_code == 200, r.text
    assert "Pakistan ka capital Islamabad hai" in r.json()["answer"]


def test_http_answer_document_qa(client, tmp_docs):
    client.post("/v1/document", json={
        "install_id": INSTALL, "filename": "iqbal.txt",
        "file_base64": B64_TXT}, headers=AUTH)
    r = client.post("/v1/answer", json={
        "install_id": INSTALL,
        "message": "meri kitab mein Iqbal kahan paida hua tha?"}, headers=AUTH)
    assert r.status_code == 200, r.text
    assert "Sialkot" in r.json()["answer"]


def test_http_health_new_counts(client):
    r = client.get("/v1/health")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dictionary_words"] == len(dictionary_mod.WORDS)
    assert body["study_topics"] == len(study_mod.BANK)
