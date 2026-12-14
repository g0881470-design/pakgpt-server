"""Tests for the invisible doctor (standing requirement #39).

The doctor is detected from plain chat text only. Every answer carries
the physical-doctor guardrail and ZERO dosage. Emergency answers start
with the 1122 first line.
"""
import pytest

from app import doctor


def test_pack_loads_17_entries():
    assert doctor.count() == 17
    kinds = [e["kind"] for e in doctor.entries()]
    assert kinds.count("symptom") == 10
    assert kinds.count("emergency") == 5
    assert kinds.count("general") == 2


def test_self_check_clean():
    assert doctor.self_check() == []


@pytest.mark.parametrize("message,key", [
    ("mujhe bukhar hai", "fever"),
    ("mujhe typhoid hai", "typhoid"),
    ("mujhe sardi aur zukam hai", "cold_flu"),
    ("mujhe khansi ho rahi hai", "cough"),
    ("sir mein dard hai", "headache"),
    ("pait mein dard hai", "stomach_pain"),
    ("mujhe ulti aur dast hai", "vomiting_diarrhea"),
    ("meri sugar zyada hai", "high_sugar"),
    ("mera BP zyada hai", "high_bp"),
    ("tabiyat kharab hai", "unwell"),
    ("I have a fever", "fever"),
    ("bukhar hai aur pait mein dard hai", "stomach_pain"),
])
def test_detect_symptoms(message, key):
    entry = doctor.detect(message)
    assert entry is not None
    assert entry["key"] == key


@pytest.mark.parametrize("message,key", [
    ("seene mein dard hai", "chest_pain"),
    ("dil ka dora par gaya", "chest_pain"),
    ("saans phool rahi hai", "breathless"),
    ("bhai behosh ho gaya", "unconscious"),
    ("khoon zyada beh raha hai", "bleeding"),
    ("sugar bohat zyada hai, ulti ho rahi hai", "sugar_crisis"),
    ("I have chest pain", "chest_pain"),
    ("heart attack ho gaya hai, hospital door hai", "chest_pain"),
    ("meri sugar 450 hai", "sugar_crisis"),
])
def test_detect_emergencies(message, key):
    entry = doctor.detect(message)
    assert entry is not None
    assert entry["key"] == key
    assert entry["kind"] == "emergency"


def test_definition_questions_do_not_fire_doctor():
    # "typhoid kya hai?" wants a definition (KB/research), not a
    # symptom consultation.
    assert doctor.detect("typhoid kya hai?") is None
    assert doctor.detect("heart attack kya hai?") is None
    assert doctor.detect("bukhar kya hota hai?") is None


def test_general_info_fires_on_kya_hai():
    # Keto/autophagy ARE asked as "kya hai?" — that is their trigger.
    assert doctor.detect("keto kya hai?")["key"] == "keto"
    assert doctor.detect("autophagy kya hai?")["key"] == "autophagy"


def test_greeting_does_not_fire_doctor():
    assert doctor.detect("Assalamualaikum") is None
    assert doctor.detect("Walaikum asslam brother") is None
    assert doctor.detect("salam, kya haal hai?") is None


def test_render_guardrail_every_entry_both_languages():
    pack = doctor.load_pack()
    for entry in doctor.entries():
        for lang, guard in (("ur-Latn", pack["guardrail_ur_latn"]),
                            ("en", pack["guardrail_en"])):
            text = doctor.render(entry, lang)
            assert text, f"{entry['key']}/{lang}: no render"
            assert guard in text, f"{entry['key']}/{lang}: guardrail missing"
            assert "physical doctor" in text


def test_render_emergency_starts_with_1122():
    pack = doctor.load_pack()
    for entry in doctor.entries():
        if entry["kind"] != "emergency":
            continue
        for lang, first in (("ur-Latn", pack["emergency_first_ur_latn"]),
                            ("en", pack["emergency_first_en"])):
            text = doctor.render(entry, lang)
            assert text.startswith(first), f"{entry['key']}/{lang}"
            assert "1122" in text[:80]


def test_render_no_dosage_tokens():
    for entry in doctor.entries():
        for lang in ("ur-Latn", "en"):
            text = (doctor.render(entry, lang) or "").lower()
            for tok in doctor.DOSAGE_TOKENS:
                assert tok not in " " + text + " ", \
                    f"{entry['key']}/{lang}: dosage token {tok!r}"


def test_render_ur_script_returns_none():
    # v1 has no Urdu-script answers: the caller falls back to the
    # existing path instead of serving a wrong-language doctor answer.
    entry = doctor.detect("mujhe bukhar hai")
    assert doctor.render(entry, "ur") is None
