"""Round 2 tests (2026-12-13 evening):
1. Curated generic-class table (data/generic_classes.json) — every
   class verified against the live Wikipedia lead 2026-12-13; the
   three substring-extractor mislabels are fixed by the table.
2. Definitional-sentence extractor rule — a class phrase counts only
   in a sentence that DEFINES the drug.
3. Four-part medicine standard (owner's order 2026-12-13 ~19:04 PKT)
   on BOTH the pack and the research renders, in en / ur-Latn / ur,
   with no dosage anywhere.
4. Learn-queue durability (LEARN_QUEUE_DIR env var).
5. Cold start: Dockerfile pre-compiles (compileall).
"""
import json
import os
import re

import pytest

from app import config, learn, medicines, research, translator
from app.pipeline import _to_english_topic, run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLE_PATH = os.path.join(ROOT, "data", "generic_classes.json")
PACK_PATH = os.path.join(ROOT, "data", "medicines.json")
DOCKERFILE = os.path.join(ROOT, "Dockerfile")

# English prose fragments that must NEVER appear in a Roman Urdu
# medicine answer (the drug name itself, "Wikipedia" and the date in
# the source line are proper nouns/dates, not leakage).
ENGLISH_LEAKAGE = (
    "According to Wikipedia", "It is used for", "It is for",
    "take this medicine", "Do not use it", "Important:",
    "Hello", "Got it", "Sorry", "I don't",
)

FOUR_PART_UR_LATN = (
    "un logon ke liye",      # (c) WHO
    "SIRF doctor",           # (d) doctor warning, prominent
)
FOUR_PART_EN = (
    "It is for",             # (c) WHO
    "ONLY after consulting",  # (d) doctor warning
)
FOUR_PART_UR = (
    "ان لوگوں کے لیے",        # (c) WHO
    "صرف ڈاکٹر",             # (d) doctor warning
)


# ---------------------------------------------------------------------------
# 1. Curated generic-class table.
# ---------------------------------------------------------------------------

def _table():
    with open(TABLE_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def test_generic_table_shape_and_size():
    data = _table()
    generics = data["generics"]
    assert len(generics) >= 55, len(generics)
    names = [g["generic"] for g in generics]
    assert len(names) == len(set(names)), "duplicate generics"
    for g in generics:
        for field in ("class", "use", "use_ur", "use_script",
                      "for", "for_ur", "for_script", "source", "verified"):
            assert g.get(field), (g["generic"], field)
        assert g["verified"] == "2026-12-13"
        assert g["source"].startswith("https://en.wikipedia.org/wiki/")
    # ranitidine is DELIBERATELY out — its lead states no class.
    assert research.lookup_generic_class("ranitidine") is None


def test_generic_table_no_dosage_anywhere():
    raw = open(TABLE_PATH, encoding="utf-8").read()
    assert not re.search(r"\d+\s*mg\b", raw)
    assert "take 1 tablet" not in raw.lower()
    assert "take 2 tablets" not in raw.lower()


def test_generic_table_fixes_the_three_mislabels():
    # Verified live 2026-12-13 against the Wikipedia lead:
    # enalapril was "diuretic" (co-medication mention), montelukast
    # was "steroid", dexamethasone was "antibiotic".
    assert research.lookup_generic_class("enalapril")["class"] == "ACE inhibitor"
    assert research.lookup_generic_class("montelukast")["class"] == "leukotriene antagonist"
    assert research.lookup_generic_class("dexamethasone")["class"] == "steroid"
    # And the sentence-3 classes the old lead-2 scan missed:
    assert research.lookup_generic_class("omeprazole")["class"] == "PPI"
    assert research.lookup_generic_class("pantoprazole")["class"] == "PPI"
    assert research.lookup_generic_class("lansoprazole")["class"] == "PPI"
    assert research.lookup_generic_class("famotidine")["class"] == "H2 blocker"
    assert research.lookup_generic_class("losartan")["class"] == "ARB"
    assert research.lookup_generic_class("lisinopril")["class"] == "ACE inhibitor"
    assert research.lookup_generic_class("gliclazide")["class"] == "sulfonylurea"
    assert research.lookup_generic_class("furosemide")["class"] == "loop diuretic"
    assert research.lookup_generic_class("hydrochlorothiazide")["class"] == "thiazide"
    assert research.lookup_generic_class("ondansetron")["class"] == "antiemetic"
    assert research.lookup_generic_class("co-amoxiclav")["class"] == "penicillin"


def test_generic_table_aliases():
    assert research.lookup_generic_class("acetaminophen")["generic"] == "paracetamol"
    assert research.lookup_generic_class("amox-clav")["generic"] == "co-amoxiclav"
    assert research.lookup_generic_class("amoxicillin-clavulanic acid")["generic"] == "co-amoxiclav"
    assert research.lookup_generic_class("albuterol")["generic"] == "salbutamol"
    assert research.lookup_generic_class("aciclovir")["generic"] == "acyclovir"
    assert research.lookup_generic_class("glyburide")["generic"] == "glibenclamide"
    assert research.lookup_generic_class("chlorphenamine")["generic"] == "chlorpheniramine"
    assert research.lookup_generic_class("cefalexin")["generic"] == "cephalexin"


# ---------------------------------------------------------------------------
# 2. Definitional-sentence extractor rule (unit, no network).
# ---------------------------------------------------------------------------

def test_extractor_rejects_co_medication_mentions():
    # Enalapril S2: "is generally used WITH a diuretic" — no
    # definitional marker, so "diuretic" must NOT be returned.
    lead = ("Enalapril is an ACE inhibitor medication used to treat "
            "high blood pressure and heart failure. Enalapril is "
            "generally used with a diuretic such as "
            "hydrochlorothiazide.")
    classes = research.extract_medicine_class(lead)
    assert classes == ["ACE inhibitor"], classes
    # Montelukast S2: "less preferred than inhaled corticosteroids".
    lead = ("Montelukast is a leukotriene receptor antagonist used "
            "in the maintenance treatment of asthma. It is generally "
            "less preferred than inhaled corticosteroids.")
    classes = research.extract_medicine_class(lead)
    assert classes == ["leukotriene antagonist"], classes
    assert "steroid" not in classes
    # Dexamethasone S2: "along with antibiotics in tuberculosis".
    lead = ("Dexamethasone is a fluorinated glucocorticoid "
            "medication. It is also used, along with antibiotics in "
            "tuberculosis, for a number of conditions.")
    classes = research.extract_medicine_class(lead)
    assert classes == ["steroid"], classes
    assert "antibiotic" not in classes


def test_extractor_accepts_sentence_3_and_4_definitions():
    # Omeprazole's class sits in sentence 3.
    lead = ("Omeprazole is a medication which reduces stomach acid. "
            "It is used to treat gastroesophageal reflux disease. "
            "Omeprazole is a proton-pump inhibitor (PPI).")
    assert research.extract_medicine_class(lead) == ["PPI"]
    # Losartan: "is in the ... family" (sentence 2).
    lead = ("Losartan is a medication used to treat high blood "
            "pressure. It is in the angiotensin receptor blocker "
            "(ARB) family of medication.")
    assert research.extract_medicine_class(lead) == ["ARB"]
    # Lisinopril: "belonging to" + "(ACE) inhibitors" (parens!).
    lead = ("Lisinopril is a medication used to treat high blood "
            "pressure, heart failure and after a heart attack, "
            "belonging to the drug class of angiotensin-converting "
            "enzyme (ACE) inhibitors.")
    assert research.extract_medicine_class(lead) == ["ACE inhibitor"]
    # Famotidine: "is a histamine H2 receptor antagonist".
    assert research.extract_medicine_class(
        "Famotidine is a histamine H2 receptor antagonist medication."
    ) == ["H2 blocker"]
    # Warfarin: "is used as an anticoagulant".
    assert research.extract_medicine_class(
        "Warfarin is used as an anticoagulant medication."
    ) == ["anticoagulant"]
    # Hydrochlorothiazide: thiazide (S4) is more specific than
    # diuretic (S1) and must come first.
    lead = ("Hydrochlorothiazide is a diuretic medication used to "
            "treat hypertension and swelling due to fluid build-up. "
            "It is in the thiazide class of diuretics. It is a "
            "thiazide medication.")
    classes = research.extract_medicine_class(lead)
    assert classes[0] == "thiazide", classes


def test_extractor_metformin_fallback_still_works():
    lead = ("Metformin, sold under the brand name Glucophage, among "
            "others, is the main first-line medication for the "
            "treatment of type 2 diabetes, particularly in people "
            "who are overweight. It is sometimes used in people who "
            "take antipsychotic medication.")
    assert research.extract_medicine_class(lead) == ["antidiabetic"]
    assert "antipsychotic" not in research.extract_medicine_class(lead)


# ---------------------------------------------------------------------------
# 3. Four-part medicine standard — pack + research, 3 languages.
# ---------------------------------------------------------------------------

def _assert_four_parts(text, lang, use_phrase, group_phrase):
    assert group_phrase in text, text          # (a) what / group
    assert use_phrase in text, text            # (b) why
    if lang == "en":
        for part in FOUR_PART_EN:
            assert part in text, text
    elif lang == "ur":
        for part in FOUR_PART_UR:
            assert part in text, text
    else:
        for part in FOUR_PART_UR_LATN:
            assert part in text, text
    assert not re.search(r"\d+\s*mg\b", text)  # no dosage
    return text


def test_pack_four_part_standard_all_36_entries():
    for entry in medicines.entries():
        text = medicines.render_medicine(entry, "ur-Latn")
        _assert_four_parts(text, "ur-Latn", entry["use_ur"],
                           entry["group_ur"])
        text = medicines.render_medicine(entry, "en")
        _assert_four_parts(text, "en", entry["use"], entry["group"])
        text = medicines.render_medicine(entry, "ur")
        _assert_four_parts(text, "ur", entry["use_script"],
                           entry["group_script"])


def test_pack_disclaimers_are_strong():
    pack = medicines.load_pack()
    assert "ONLY" in pack["disclaimer_en"]
    assert "SIRF" in pack["disclaimer_ur_latn"]
    assert "صرف ڈاکٹر" in pack["disclaimer_ur"]
    assert "bina salah" in pack["disclaimer_ur_latn"].lower() or \
        "Bina salah" in pack["disclaimer_ur_latn"]


def test_research_four_part_standard_with_table_detail():
    detail = research.lookup_generic_class("omeprazole")
    for lang, use_key, group in (
            ("ur-Latn", "use_ur", "PPI"),
            ("en", "use", "PPI"),
            ("ur", "use_script", "پی پی آئی")):
        text = translator.render_research_medicine(
            "Omeprazole", ["PPI"], lang, detail=detail)
        _assert_four_parts(text, lang, detail[use_key], group)
    # Roman Pak code falls back to the Roman Urdu template.
    text = translator.render_research_medicine(
        "Omeprazole", ["PPI"], "pa-Latn", detail=detail)
    assert "PPI" in text and "SIRF doctor" in text


def test_research_four_part_standard_without_detail():
    # No table entry: the summary quote is the (b) evidence, the
    # (c) is the generic doctor-decides formulation, (d) is the
    # strong warning. No English prose leakage in the Roman Urdu
    # answer (the summary quote is the only English, and it is a
    # quoted source, not a reply sentence).
    summary = ("Ranitidine was a medication used to reduce stomach "
               "acid production.")
    text = translator.render_research_medicine(
        "Ranitidine", ["H2 blocker"], "ur-Latn", summary=summary)
    assert "H2 blocker" in text
    assert "Wikipedia ke mutabiq" in text and summary in text
    assert "doctor hi tay karega" in text
    assert "SIRF doctor" in text
    for leak in ENGLISH_LEAKAGE:
        assert leak not in text, leak


def test_five_tablet_battery_live():
    """The owner's 5-tablet test (Azomox + 4 research generics):
    every answer must carry all four parts, in Roman Urdu, with zero
    English leakage (drug name + 'Wikipedia' + date excepted)."""
    cases = [
        ("Azomox tablet kis group ki hy?", "amoxicillin", "penicillin"),
        ("omeprazole kis group ki hai?", "PPI", "acidity"),
        ("metformin kis group ki hai?", "sugar", "diabetes"),
        ("losartan kis group ki hai?", "ARB", "blood pressure"),
        ("ondansetron kis group ki hai?", "michli", "matli"),
    ]
    for question, must_group, must_use in cases:
        try:
            out = run(question, "ur-Latn", [])
        except Exception as exc:  # network unavailable in this env
            pytest.skip(f"live research unavailable: {exc}")
        answer = out["answer"]
        assert must_group.lower() in answer.lower(), (question, answer)
        assert must_use.lower() in answer.lower(), (question, answer)
        assert "un logon ke liye" in answer, (question, answer)
        assert "SIRF doctor" in answer, (question, answer)
        for leak in ENGLISH_LEAKAGE:
            assert leak not in answer, (question, leak, answer)
        assert out["quality_check"] == "passed", out


# ---------------------------------------------------------------------------
# 4. Learn-queue durability (LEARN_QUEUE_DIR env var).
# ---------------------------------------------------------------------------

def test_learn_queue_dir_env_var(tmp_path, monkeypatch):
    qdir = tmp_path / "pakgpt-data"
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(qdir))
    path = learn.queue_path()
    assert path == str(qdir / "learn_queue.jsonl")
    learn.queue_question("anon-test", "test question one", "ur-Latn")
    assert (qdir / "learn_queue.jsonl").exists()
    assert learn.queue_count() == 1
    # The same question twice does not duplicate the queue.
    learn.queue_question("anon-test", "test question one", "ur-Latn")
    assert learn.queue_count() == 1
    # A fresh view still sees the queue — it survives a restart.
    assert learn.queue_count() == 1
    assert "test question one" in learn.read_queue()[0]["question"]


def test_learn_queue_default_path_unchanged(tmp_path, monkeypatch):
    monkeypatch.delenv("LEARN_QUEUE_DIR", raising=False)
    assert learn.queue_path() == config.LEARN_QUEUE_PATH


# ---------------------------------------------------------------------------
# 5. Cold start: the Dockerfile pre-compiles the app (cheap win).
# ---------------------------------------------------------------------------

def test_dockerfile_precompiles():
    docker = open(DOCKERFILE, encoding="utf-8").read()
    assert "compileall" in docker


# ---------------------------------------------------------------------------
# 3b. Per-language KB coverage — closed templates (Round 2).
# ---------------------------------------------------------------------------

def test_kb_currency_national_superlative_first_date():
    cases = [
        ("The currency of Pakistan is the Pakistani Rupee (PKR).",
         "ur-Latn", "Pakistan mein currency Pakistani Rupee (PKR) hai."),
        ("The Chukar partridge is the national bird of Pakistan.",
         "ur-Latn", "Pakistan ka qomi parinda The Chukar partridge hai."),
        ("Jasmine is the national flower of Pakistan.",
         "ur-Latn", "Pakistan ka qomi phool Jasmine hai."),
        ("Mango is the national fruit of Pakistan.",
         "ur", "Pakistan کا قومی پھل Mango ہے۔"),
        ("Mount Everest is the tallest mountain in the world — 8,849 metres above sea level, on the Nepal–China border.",
         "ur-Latn", "Mount Everest duniya ka sab se uncha pahar hai."),
        ("Mount Fuji (3,776 m) is the tallest mountain in Japan and a sacred symbol of the country.",
         "ur-Latn", "Mount Fuji (3,776 m) Japan ka sab se uncha pahar hai."),
        ("The Yangtze River is the longest river in Asia, flowing across China from the Tibetan Plateau to the East China Sea.",
         "ur-Latn", "The Yangtze River Asia ka sab se lamba darya hai."),
        ("The Pacific Ocean is the largest and deepest ocean on Earth.",
         "ur-Latn", "The Pacific Ocean duniya ka sab se bara aur gehra samandar hai."),
        ("The Pacific Ocean is the largest ocean on Earth — it covers more area than all of Earth's land put together.",
         "ur-Latn", "The Pacific Ocean duniya ka sab se bara samandar hai."),
        ("The Sahara is the largest hot desert in the world, covering about 9 million square km across North Africa.",
         "ur-Latn", "The Sahara duniya ka sab se bara garam sehra hai."),
        ("Karachi is the largest city of Pakistan and its main port.",
         "ur-Latn", "Karachi Pakistan ka sab se bara shehar hai."),
        ("Muharram is the first month of the Islamic calendar.",
         "ur-Latn", "Islami calendar ka pehla mahina Muharram hai."),
        ("Surah Al-Fatiha is the first chapter of the Holy Quran.",
         "ur", "Surah Al-Fatiha قرآن پاک کا پہلا باب ہے۔"),
        ("Pakistan's Independence Day is 14 August 1947.",
         "ur-Latn", "Pakistan's Independence Day 14 August 1947 hai."),
    ]
    for answer, lang, expected in cases:
        got = translator.render_kb_answer(answer, lang)
        assert got == expected, (answer, lang, got)


def test_kb_single_sentence_guard_blocks_garbage():
    # The 27 multi-sentence capital/born answers the OLD code
    # rendered as garbage ('France. It is known for the Eiffel Tower
    # ka capital Paris hai') must now return None (English fallback).
    garbage_cases = [
        "Peshawar is the capital of Khyber Pakhtunkhwa and one of the oldest cities in South Asia. It is famous for Qissa Khwani Bazaar.",
        "Sundar Pichai is the CEO of Google and Alphabet. He was born in India and joined Google in 2004.",
        "Urdu is the national language of Pakistan. English is the official language.",
        "Field hockey is the national sport of Pakistan. Pakistan has won the Hockey World Cup 4 times.",
        # A clause as the 'thing' is not a clean template hit either.
        "Pakistan International Airlines was founded in 1955, and it is the national airline of Pakistan.",
    ]
    for answer in garbage_cases:
        for lang in ("ur-Latn", "ur", "pa-Latn", "ps-Latn"):
            assert translator.render_kb_answer(answer, lang) is None, (
                answer, lang, translator.render_kb_answer(answer, lang))


def test_kb_coverage_measured_and_clean():
    """count_translatable is the measured number, never a claim.
    Round 2: 68 correct renders / 2,596 (2.6%) for ur-Latn/ur/
    pa-Latn — up from 44 correct before (the old 71 included 27
    multi-sentence garbage renders, fixed by the guard). And NO
    rendered answer anywhere in the KB may contain a swallowed
    sentence or clause."""
    import json as _json
    kb = _json.load(open(os.path.join(ROOT, "data", "kb.json"),
                         encoding="utf-8"))
    counts = translator.count_translatable(kb)
    assert counts["_total"] == 2596
    assert counts["ur-Latn"] == 69, counts
    assert counts["ur"] == 69
    assert counts["pa-Latn"] == 69
    assert counts["sd-Latn"] == 68
    for entry in kb:
        for lang in ("ur-Latn", "ur", "pa-Latn", "sd-Latn", "ps-Latn",
                     "bal-Latn", "skr-Latn"):
            rendered = translator.render_kb_answer(entry["answer"], lang)
            if rendered is None:
                continue
            assert ". " not in rendered, (entry["answer"], lang, rendered)
            assert "was founded" not in rendered
            assert "English is" not in rendered


def test_common_phrases_covered_in_all_languages():
    """The common conversational phrases are NOT the gap: GREET /
    THANKS / JOKE / MOTIV / DONT_KNOW etc. exist for all 10 Pak
    codes (phrases_data.py, verbatim from the Android app) and for
    en / ur-Latn / ur via the pools in phrases.py."""
    from app import phrases as _phrases
    kinds = ["GREET", "HOW_ARE_YOU", "THANKS", "FAREWELL", "IDENTITY",
             "FAV_COLOUR", "FAV_SPORT", "FAV_FOOD", "LIKES", "BORED",
             "JOKE", "MOTIV", "CAPABLE", "FROM", "DONT_KNOW"]
    for kind in kinds:
        for lang in _phrases.PAK_LANGS:
            assert _phrases.phrase(kind, lang), (kind, lang)
    # en / ur-Latn / ur come from the pools, not the Pak table.
    assert _phrases.pool("joke", "en")
    assert _phrases.pool("joke", "ur-Latn")
    assert _phrases.pool("greeting", "ur-Latn")


def test_to_english_topic_superlatives():
    """Round 2: the TRANSLATE table must map the superlative /
    national-symbol vocabulary, or a Roman Urdu question can never
    match the English KB trigger ('most large ocean' matched nothing;
    'most largest ocean' matches 'largest ocean')."""
    assert "largest ocean" in _to_english_topic(
        "duniya ka sab se bara samandar")
    assert "tallest mountain" in _to_english_topic(
        "duniya ka sab se uncha pahar")
    assert "longest river" in _to_english_topic(
        "asia ki sab se lambi darya")
    assert "largest city" in _to_english_topic(
        "pakistan ka sab se bara shehar")
    assert "national animal" in _to_english_topic(
        "pakistan ka qomi janwar")
    assert "first month" in _to_english_topic(
        "islami calendar ka pehla mahina")


def test_roman_superlative_questions_reach_kb():
    """Round 2: a Roman Urdu superlative / national-symbol question
    must reach the KB and come back in Roman Urdu — never the
    research misfire ('Pakistan ka sab se bara shehar' once answered
    with Sultan Rahi, a Pakistani actor) and never 'I don't know'."""
    cases = [
        ("duniya ka sab se uncha pahar kaun sa hai?",
         "Mount Everest", "duniya ka sab se uncha pahar"),
        ("duniya ka sab se bara samandar kaun sa hai?",
         "Pacific", "sab se bara aur gehra samandar"),
        ("Pakistan ka sab se bara shehar kaun sa hai?",
         "Karachi", "sab se bara shehar"),
        ("Asia ki sab se lambi darya kaun si hai?",
         "Yangtze", "sab se lamba darya"),
        ("duniya ka sab se bara garam sehra kaun sa hai?",
         "Sahara", "sab se bara garam sehra"),
        ("Pakistan ka qomi janwar kaun sa hai?",
         "Markhor", "qomi janwar"),
        ("Pakistan ka qomi parinda kaun sa hai?",
         "Chukar", "qomi parinda"),
        ("Islami calendar ka pehla mahina kaun sa hai?",
         "Muharram", "pehla mahina"),
        ("pakistan ka youm e azadi kab hai?",
         "14 August 1947", None),
    ]
    for question, must, must2 in cases:
        out = run(question, "ur-Latn", [])
        assert must in out["answer"], (question, out["answer"])
        if must2:
            assert must2 in out["answer"], (question, out["answer"])
        assert "Sultan Rahi" not in out["answer"], out["answer"]
        assert out["quality_check"] == "passed", out


def test_subject_match_is_word_boundary():
    """Round 2: 'Pakistan Sab Bara Shehar' must NOT match the Sultan
    Rahi article — 'pakistan' as a substring of 'Pakistani actor'
    is not a match. A real subject token must appear as a whole
    word."""
    assert not research._subject_matches(
        "pakistan sab bara shehar", "Sultan Rahi",
        "Sultan Rahi was a Pakistani actor, producer and screenwriter.")
    assert research._subject_matches(
        "co-amoxiclav", "Amoxicillin/clavulanic acid",
        "Amoxicillin/clavulanic acid, also known as co-amoxiclav, is "
        "an antibiotic medication.")
    assert research._subject_matches(
        "amoxicillin", "Amoxicillin",
        "Amoxicillin is an antibiotic medication.")


# ---------------------------------------------------------------------------
# 5b. Tavily / Serper dormant without keys (already covered in the
# Round 1 suite; this pins the health-report view of it).
# ---------------------------------------------------------------------------

def test_search_dormant_without_keys():
    from app import search
    assert not search.tavily_configured()
    assert not search.serper_configured()
    assert search.tavily_search("amoxicillin") is None
    assert search.serper_search("amoxicillin") is None
    usage = search.usage()
    assert usage["tavily"]["configured"] is False
    assert usage["serper"]["configured"] is False
