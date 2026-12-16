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
    # Research gate (FC-118, 2026-12-15, Rule 4): the summary quote
    # is stated WITHOUT naming its provider — the old assertion
    # encoded the attribution the owner reported. The four-part
    # standard is unchanged.
    assert "Wikipedia ke mutabiq" not in text and summary in text
    assert "Wikipedia" not in text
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
    # ka capital Paris hai') must never render garbage again.
    # Round 2b (100-question battery fix): the renderer now matches
    # the FIRST sentence only, so a clean first sentence renders
    # CORRECTLY ("Urdu is the national language of Pakistan." ->
    # "Pakistan ka qomi zuban Urdu hai.") and a clause-swallowed
    # first sentence still returns None.
    garbage_cases = [
        "Peshawar is the capital of Khyber Pakhtunkhwa and one of the oldest cities in South Asia. It is famous for Qissa Khwani Bazaar.",
        "Sundar Pichai is the CEO of Google and Alphabet. He was born in India and joined Google in 2004.",
        # A clause as the 'thing' is not a clean template hit either.
        "Pakistan International Airlines was founded in 1955, and it is the national airline of Pakistan.",
    ]
    for answer in garbage_cases:
        for lang in ("ur-Latn", "ur", "pa-Latn", "ps-Latn"):
            assert translator.render_kb_answer(answer, lang) is None, (
                answer, lang, translator.render_kb_answer(answer, lang))
    # Clean first sentences render correctly (not None, not garbage).
    assert translator.render_kb_answer(
        "Urdu is the national language of Pakistan. English is the official language.",
        "ur-Latn") == "Pakistan ka qomi zuban Urdu hai."
    assert translator.render_kb_answer(
        "Field hockey is the national sport of Pakistan. Pakistan has won the Hockey World Cup 4 times.",
        "ur-Latn") == "Pakistan ka qomi khel Field hockey hai."
    assert translator.render_kb_answer(
        "The capital of India is New Delhi. Mumbai is its largest city and financial centre.",
        "ur-Latn") == "India ka capital New Delhi hai."


def test_kb_coverage_measured_and_clean():
    """count_translatable is the measured number, never a claim.
    Round 2: 68 correct renders / 2,596 (2.6%) for ur-Latn/ur/
    pa-Latn — up from 44 correct before (the old 71 included 27
    multi-sentence garbage renders, fixed by the guard). Round 2b
    (100-question battery fix): the renderer now matches the FIRST
    sentence of a multi-sentence answer, so 97 / 2,596 (3.7%) render
    — the extra 28 are multi-sentence capital/national answers whose
    first sentence is a clean fact (e.g. "The capital of India is
    New Delhi. Mumbai is its largest city..."). Deploy B
    (2026-12-14, Everest language gap): the height template
    ("X is 8,849 metres high" -> "X 8,849 meter uncha hai") adds
    2 more — K2 + Everest — so 99 / 2,596 (3.8%) render for
    ur-Latn/ur/pa-Latn and 98 for sd/ps/bal/skr-Latn. And NO rendered
    answer anywhere in the KB may contain a swallowed sentence or
    clause."""
    import json as _json
    kb = _json.load(open(os.path.join(ROOT, "data", "kb.json"),
                         encoding="utf-8"))
    counts = translator.count_translatable(kb)
    assert counts["_total"] == 2596
    assert counts["ur-Latn"] == 99, counts
    assert counts["ur"] == 99, counts
    assert counts["pa-Latn"] == 99, counts
    assert counts["sd-Latn"] == 98, counts
    assert counts["ps-Latn"] == 98, counts
    assert counts["bal-Latn"] == 98, counts
    assert counts["skr-Latn"] == 98, counts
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
# Round 2b: one-word + casual inputs (owner's order 2026-12-13 ~19:51 PKT).
# EVERY input gets a reply — even one word. "acha" -> "Theek hai, koi
# baat nahi". No dead-end deflection ever for a casual word.
# ---------------------------------------------------------------------------

_ACK_BATTERY_UR_LATN = [
    "acha", "achha", "accha", "acha ji", "acha theek hai",
    "theek hai", "theek", "sahi hai", "sahi", "bilkul",
    "ok", "okay", "okey", "ok ji",
    "haan", "han", "han ji", "ji", "ji haan",
    "hmm", "hmmm", "umm",
    "wah", "zabardast", "shukriya", "thanks",
    "chalo", "chalo theek hai", "koi baat nahi",
    "samajh gaya", "na", "acha acha", "oh", "good", "yes", "yeah",
    "haha", "hahaha",
]

_DEAD_ENDS = [
    "samajh nahi aaya", "i didn't quite catch that",
    "is ka jawab mere paas abhi nahi hai",
    "mahaul theek hai", "research kar raha hoon",
]

# English words that must NEVER appear in a Roman Urdu reply.
_ENGLISH_LEAK = [
    "hello", "got it", "okay", "thank you", "i didn't", "could you",
    "what else", "alright", "sure", "no problem", "i'm here",
    "please", "sorry", "welcome", "great job",
]

# Any natural acknowledgement / praise / compliment / interjection
# reply in Roman Urdu contains one of these.
_ACK_MARKERS = [
    "Theek hai", "Acha", "samajh gaya", "Ji Bhai Jan", "Shukriya",
    "Bohat shukriya", "koi baat nahi",
]


def test_acknowledge_routes_casual():
    """Every one-word / short casual input routes CASUAL_CONVERSATION
    — never AMBIGUOUS. The router's acknowledge rule (<= 3 words)
    is what stands between 'acha' and the 'Samajh nahi aaya'
    dead end."""
    from app import router as _router
    for word in _ACK_BATTERY_UR_LATN:
        decision = _router.route(word, "ur-Latn", [])
        assert decision.category == "CASUAL_CONVERSATION", (
            word, decision)
        assert decision.intent in (
            "acknowledge", "praise", "compliment", "interjection"), (
            word, decision)
    # "phir kya?" is small talk, not a dead end either.
    decision = _router.route("phir kya", "ur-Latn", [])
    assert decision.category == "CASUAL_CONVERSATION", decision
    # A factual request with a casual opener still reaches the KB.
    decision = _router.route(
        "theek hai, Pakistan ka capital batao", "ur-Latn", [])
    assert decision.category == "GENERAL_KNOWLEDGE", decision


def test_one_word_casual_battery():
    """The 30+ input one-word/casual battery: every input gets a
    natural Roman Urdu reply — (a) no dead-end template, (b) no
    English leakage, (c) an acknowledgement marker. The owner's
    exact example: 'acha' -> 'Theek hai, koi baat nahi'."""
    assert len(_ACK_BATTERY_UR_LATN) >= 30
    for word in _ACK_BATTERY_UR_LATN:
        out = run(word, "ur-Latn", [])
        answer = out["answer"]
        assert out["quality_check"] == "passed", (word, out)
        lowered = answer.lower()
        for dead in _DEAD_ENDS:
            assert dead not in lowered, (word, answer)
        for leak in _ENGLISH_LEAK:
            assert leak not in lowered, (word, answer)
        assert any(m in answer for m in _ACK_MARKERS), (word, answer)
    # The owner's exact example, word for word (case-insensitive —
    # the pool rotates, and one variant starts "Acha, theek hai!"
    # while another says "Ji Bhai Jan, samajh gaya" — all three are
    # the acknowledgement the owner asked for).
    out = run("acha", "ur-Latn", [])
    lowered = out["answer"].lower()
    assert "theek hai" in lowered or "acha" in lowered \
        or "samajh gaya" in lowered, out["answer"]
    out = run("ok", "ur-Latn", [])
    lowered = out["answer"].lower()
    assert "theek hai" in lowered or "koi baat nahi" in out["answer"] \
        or "samajh gaya" in lowered, out["answer"]
    # "phir kya?" starts a topic — conversation, never a dead end.
    out = run("phir kya", "ur-Latn", [])
    assert out["quality_check"] == "passed", out
    lowered = out["answer"].lower()
    for dead in _DEAD_ENDS:
        assert dead not in lowered, out["answer"]
    assert any(t in out["answer"] for t in
               ("Kahani", "Cricket", "Science", "quiz")), out["answer"]


def test_acha_theek_hai_not_a_film():
    """Regression: 'acha theek hai' once went to research and came
    back as the film 'Mahaul Theek Hai'. A casual acknowledgement
    must never become a research subject."""
    out = run("acha theek hai", "ur-Latn", [])
    assert "Mahaul" not in out["answer"], out["answer"]
    assert "film" not in out["answer"].lower(), out["answer"]
    assert out["quality_check"] == "passed", out


def test_acknowledge_english_and_urdu_script():
    """Language purity both ways: English in -> an English
    acknowledgement (never a dead end, never Roman Urdu); Urdu
    script in -> an Urdu-script reply (never Latin letters, never
    a dead end)."""
    for word in ("ok", "okay", "yes", "thanks"):
        out = run(word, "en", [])
        assert out["quality_check"] == "passed", (word, out)
        lowered = out["answer"].lower()
        for dead in _DEAD_ENDS:
            assert dead not in lowered, (word, out["answer"])
        assert any(m in out["answer"] for m in
                   ("Got it", "Okay", "Alright", "Thank you")), (
            word, out["answer"])
    for word in ("اچھا", "ٹھیک ہے", "شکریہ"):
        out = run(word, "ur", [])
        assert out["quality_check"] == "passed", (word, out)
        assert "سمجھ نہیں آیا" not in out["answer"], out["answer"]
        assert not re.search(r"[a-zA-Z]", out["answer"]), out["answer"]


def test_detect_language_inconclusive_returns_other():
    """Round 2b: a message with no marker in ANY language is
    inconclusive ('other'), not English. Before this fix the
    fallthrough returned 'en' for every marker-less message, so a
    Roman Urdu user typing 'ok' got an English reply even though
    the app sent language='ur-Latn'."""
    from app import language as _lang
    for word in ("ok", "okay", "achha", "accha", "France", "bbbb"):
        assert _lang.detect_language(word) == "other", word
    # Casual battery 2026-12-14: "haan" / "ji" / "han" / "sahi" /
    # "bas" / "Allah Hafiz" ARE Roman Urdu words — they are markers
    # now, so they detect as Roman Urdu even with no client hint
    # (before this they were "other" and came back English).
    for word in ("haan", "ji", "han", "sahi", "bas", "Allah Hafiz",
                 "Kuch bhii nahii", "Kia baat hy"):
        assert _lang.detect_language(word) == "ur-Latn", word
    # Positive signals still detect confidently.
    assert _lang.detect_language("What is the capital of France?") == "en"
    assert _lang.detect_language("Kaisy Hain aap") == "ur-Latn"
    assert _lang.detect_language("theek hai") == "ur-Latn"
    # The hint wins exactly when detection is inconclusive, or when
    # detection is English (Roman Urdu speakers greet in English
    # words; the app's chat language governs — battery #2).
    assert _lang.reply_language("other", "ur-Latn") == "ur-Latn"
    assert _lang.reply_language("other", "en") == "en"
    assert _lang.reply_language("other", None) == "en"
    assert _lang.reply_language("en", "ur-Latn") == "ur-Latn"
    assert _lang.reply_language("en", "en") == "en"
    assert _lang.reply_language("en", None) == "en"
    # A confident NON-ENGLISH detection still beats the hint.
    assert _lang.reply_language("ur-Latn", "en") == "ur-Latn"
    assert _lang.reply_language("ur", "ur-Latn") == "ur"


def test_endpoint_one_word_casual_language():
    """End-to-end through /v1/answer (detection + hint): this is the
    path the unit tests bypass and the live battery caught. The app
    sends language='ur-Latn' for a Roman Urdu chat, so 'ok' and
    'achha' must come back Roman Urdu — never English. With a
    language='en' hint the same words come back English."""
    import uuid as _uuid
    from fastapi.testclient import TestClient
    from app.main import app as _app
    client = TestClient(_app)

    def ask(message, lang):
        token = str(_uuid.uuid4())
        return client.post("/v1/answer", json={
            "install_id": token, "message": message,
            "history": [], "language": lang},
            headers={"Authorization": "Bearer " + token})

    for word in ("ok", "achha", "acha", "haan"):
        r = ask(word, "ur-Latn")
        assert r.status_code == 200, (word, r.status_code, r.text[:200])
        answer = r.json()["answer"]
        lowered = answer.lower()
        assert "theek hai" in lowered or "acha" in lowered \
            or "samajh gaya" in lowered, (word, answer)
        assert "got it" not in lowered and "alright" not in lowered, (
            word, answer)
    r = ask("ok", "en")
    assert r.status_code == 200
    answer = r.json()["answer"]
    assert any(m in answer for m in ("Got it", "Okay", "Alright")), answer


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


# ---------------------------------------------------------------------------
# 6. 100-question battery fixes (2026-12-13 evening). The owner is
# testing Pak Nexus AI on his phone with 100 questions; the first run was
# 63/100. Every failure below is one of those 37, with the question
# number in the comment.
# ---------------------------------------------------------------------------

def _run100(q, lang="ur-Latn", history=None):
    out = run(q, lang, history or [])
    assert out.get("quality_check") == "passed", (q, out)
    return out["answer"]


def test_roman_maths_battery():
    # #58-62: the solver only knew English patterns.
    assert "81" in _run100("9 squared kitna hota hai?")
    assert "62.5" in _run100("125 ka half kitna hai?")
    assert "50" in _run100("250 ka 20 percent kitna hai?")
    assert "56" in _run100("7 multiply 8 kitna hota hai?")
    assert "78.5" in _run100(
        "Aik circle ka area kya hota hai agar radius 5 ho?")


def test_greeting_kaise_hain_and_aur_sunao():
    # #3: "Aap kaise hain?" came back as a Malayalam film article.
    a = _run100("Aap kaise hain?")
    assert "film" not in a.lower() and "maloomat mili" not in a
    assert any(w in a for w in ("theek", "Alhamdulillah", "Assalamualaikum"))
    # #9: "Aur sunao" got the dead-end.
    a = _run100("Aur sunao")
    assert "Samajh nahi aaya" not in a
    # #5: "Aaj ka din kaisa guzra?" got the honest limitation.
    a = _run100("Aaj ka din kaisa guzra?")
    assert "Samajh nahi aaya" not in a
    assert any(w in a for w in ("theek", "Alhamdulillah", "Assalamualaikum"))


def test_compliment_pasand_and_awaz():
    # #24: "Mujhe aap pasand hain" came back as a village in Iran.
    a = _run100("Mujhe aap pasand hain")
    assert "village" not in a.lower() and "Panj Hezareh" not in a
    assert "shukriya" in a.lower() or "khushi" in a.lower()
    # #25: "Aap ki awaz achi hai" got the honest limitation.
    a = _run100("Aap ki awaz achi hai")
    assert "Is ka jawab mere paas abhi nahi hai" not in a
    assert "shukriya" in a.lower()


def test_feelings_thak_udaas_neend():
    # #26/#28/#7: tired / sad / sleepy got the dead-end, the honest
    # limitation, and a FILM article ("Neend").
    for q in ("Main thak gaya hoon", "Main udaas hoon",
              "Mujhe neend nahi aa rahi"):
        a = _run100(q)
        assert "Samajh nahi aaya" not in a, (q, a)
        assert "film" not in a.lower() and "maloomat mili" not in a, (q, a)
        assert "Is ka jawab mere paas abhi nahi hai" not in a, (q, a)


def test_dont_bore_not_a_revolver():
    # #92: "Mujhe bore mat karo" came back as the LeMat revolver.
    a = _run100("Mujhe bore mat karo")
    assert "revolver" not in a.lower() and "LeMat" not in a
    assert "bore nahi karunga" in a or "maaf" in a.lower()


def test_language_switch_battery():
    # #79-84: dead-ends, and "'brother' ka matlab 'bhai' hai".
    assert "Urdu mein baat karunga" in _run100("Speak Urdu")
    assert "Urdu mein baat karunga" in _run100("Bhai Urdu mein baat karo")
    assert "English" in _run100("Speak English", "en")
    # Sindhi / Punjabi: the reply is IN that language (verbatim GREET),
    # never a research article about hip-hop / a singer.
    a = _run100("Mujhe Sindhi mein jawab do")
    assert "hip-hop" not in a.lower() and "maloomat mili" not in a
    a = _run100("Punjabi mein baat karo")
    assert "Hardavinder" not in a and "maloomat mili" not in a
    # Urdu script: the reply is in Urdu script.
    a = _run100("Urdu script mein jawab do")
    assert "اردو" in a
    assert "maloomat mili" not in a


def test_followup_us_ki_and_president(monkeypatch):
    # #48: "Us ki population kitni hai?" (after Delhi) got the honest
    # limitation — "us ki" was not a pronoun the resolver knew.
    # The live Wikipedia lookup is mocked here (the live battery
    # proves it end to end); the resolution + render are what's
    # under test.
    from app import research as _research
    monkeypatch.setattr(
        _research, "research_population",
        lambda place, client=None: {
            "place": place, "amount": "1.45 billion",
            "sentence": "India has a population of 1.45 billion.",
            "sources": [{"title": "Wikipedia",
                         "url": "https://en.wikipedia.org/wiki/India",
                         "published": "2026-12-13",
                         "publisher": "Wikipedia"}],
            "evidence": "India population 1.45 billion"})
    # Owner order 2026-12-15 ~22:14 PKT (research OFF): the mocked
    # research_population no longer runs — "us ki" resolves to New
    # Delhi (the capital just named, FL-03 Q48) and the KB answers
    # Delhi's population (~33 million). The old mock returned India's
    # 1.45 billion for ANY place, which papered over the resolution.
    h = []
    out = run("India ka capital kya hai?", "ur-Latn", h)
    h.append({"role": "user", "text": "India ka capital kya hai?"})
    h.append({"role": "assistant", "text": out["answer"]})
    a = run("Us ki population kitni hai?", "ur-Latn", h)["answer"]
    assert "33" in a and "million" in a.lower(), a
    assert "1.45" not in a, a
    # #50: "Wahan ka president kaun hai?" (after Ankara) must resolve
    # to the COUNTRY (Turkey -> Erdogan), not the city (Ankara).
    h = []
    out = run("Turkey ka capital kya hai?", "ur-Latn", h)
    h.append({"role": "user", "text": "Turkey ka capital kya hai?"})
    h.append({"role": "assistant", "text": out["answer"]})
    a = run("Wahan ka president kaun hai?", "ur-Latn", h)["answer"]
    assert "erdogan" in a.lower() or "erdoğan" in a.lower() or \
        "recep" in a.lower(), a


def test_date_today():
    # #98: "Aaj ki date kya hai?" came back as a stale news dump.
    from datetime import datetime, timedelta, timezone as _tz
    now = datetime.now(_tz(timedelta(hours=5)))
    a = _run100("Aaj ki date kya hai?")
    assert f"{now.day} " in a and str(now.year) in a, a
    assert "khabrein" not in a


def test_motivational_and_cricket():
    # #29: "Aik motivational line sunao" got the dead-end.
    a = _run100("Aik motivational line sunao")
    assert "Samajh nahi aaya" not in a
    assert "Is ka jawab mere paas abhi nahi hai" not in a
    # #32: "Cricket ke baare mein kuch batao" got the dead-end.
    a = _run100("Cricket ke baare mein kuch batao")
    assert "Samajh nahi aaya" not in a
    assert "1992" in a or "Cricket" in a


def test_identity_kis_ne_banaya():
    # #65: "Pak Nexus AI ko kis ne banaya?" matched the Pakistan-creation
    # entry ("kis ne banaya" overlap) — Jinnah / Pakistan Movement.
    a = _run100("Pak Nexus AI ko kis ne banaya?")
    assert "Unknown Interactive" in a
    assert "Muzamil" in a
    assert "Jinnah" not in a and "Pakistan Movement" not in a


def test_sunrise_and_mosque():
    # #72: no entry at all for the sunrise direction.
    a = _run100("Suraj kis taraf se nikalta hai?")
    assert "mashriq" in a.lower() or "east" in a.lower()
    # #70: "Pakistan ki sab se bari masjid" matched the largest CITY.
    a = _run100("Pakistan ki sab se bari masjid kaun si hai?")
    assert "Faisal" in a, a
    assert "Karachi" not in a


def test_advice_kb_roman():
    # #75/#76/#77/#78/#96: advice questions got English answers or
    # the honest limitation. Roman Urdu question -> Roman Urdu answer.
    cases = [
        ("Time manage kaise karun?", "waqt"),
        ("Paisa kaise bachayein?", "bachat"),
        ("Business kaise shuru karun?", "Business"),
        ("CV kaise banayein?", "CV"),
        ("Subah jaldi uthne ka tareeqa batao", "subah"),
        ("Aaj khana kya banayein?", "daal"),
        ("Mujhe aik acha naam suggest karo", "Ayaan"),
        ("Kal kya karun?", "zaroori kaam"),
    ]
    for q, needle in cases:
        a = _run100(q)
        assert needle.lower() in a.lower(), (q, a)
        assert "Is ka jawab mere paas abhi nahi hai" not in a, (q, a)


def test_chai_biryani_roman():
    # #94/#95: English recipe answers for Roman Urdu questions.
    a = _run100("Chai kaise banate hain?")
    assert "patti" in a, a
    assert "boiling tea leaves" not in a
    a = _run100("Biryani ki recipe batao")
    assert "chawal" in a, a
    assert "Fry onions" not in a


def test_favourite_colour_roman():
    # #66: the English favourite-colour answer for a Roman question.
    a = _run100("Tumhara favourite colour kya hai?")
    assert "Pakistan green" in a
    assert "hai" in a


def test_capitals_roman_not_english():
    # #47/#49: two-sentence capital answers came back in English.
    a = _run100("India ka capital kya hai?")
    assert a.startswith("India ka capital"), a
    a = _run100("Turkey ka capital kya hai?")
    assert a.startswith("Turkey ka capital"), a


def test_negation_nhii_spelling():
    # #90: "Kuch bhii nhii hy seekhna" — "nhii" was not a negation
    # word, so it got the honest limitation instead of the
    # negated-learn acknowledgement.
    a = _run100("Kuch bhii nhii hy seekhna")
    assert "roadmap" not in a.lower() or "nahi dunga" in a
    assert "Theek hai" in a or "nahi dunga" in a


def test_learn_boost_python():
    # #73: "Python seekhna hai" routed CODING (dead-end) — a
    # learn-request must outrank a bare tech keyword.
    from app import router as _router
    d = _router.route("Python seekhna hai", "ur-Latn", [])
    assert d.category == "EDUCATIONAL" and d.intent == "learn_request", d
    # #74: "Mujhe English seekhni hai" — "seekhni" was not a learn word.
    d = _router.route("Mujhe English seekhni hai", "ur-Latn", [])
    assert d.category == "EDUCATIONAL" and d.intent == "learn_request", d


def test_weather_roman_and_rain():
    # #51: "Lahore ka weather kaisa hai?" asked which city (the
    # "X ka weather" pattern was missing).
    from app import weather as _w
    assert _w.detect_weather_question("Lahore ka weather kaisa hai?") == "lahore"
    assert _w.detect_weather_question("Lahore ka mausam kaisa hai?") == "lahore"
    # #52: "Karachi mein aaj barish hogi?" — "barish" was not a trigger.
    assert _w.detect_rain_question("Karachi mein aaj barish hogi?") == "karachi"
    assert _w.detect_rain_question("Will it rain in Lahore today?") == "lahore"
    # Rain render thresholds (verified numbers, never invented).
    from app import translator as _t
    assert "hogi" in _t.render_rain(
        {"place": "Karachi", "prob": 80}, "ur-Latn")
    assert "kam hai" in _t.render_rain(
        {"place": "Karachi", "prob": 10}, "ur-Latn")


def test_news_generic_topic():
    # #53: "Aaj ki taza khabar kya hai?" searched Google News for the
    # Roman Urdu question string and got nothing. Generic -> "".
    from app.pipeline import _news_search_topic
    assert _news_search_topic("Aaj ki taza khabar kya hai?") == ""
    assert _news_search_topic("Aaj kya naya hai?") == ""
    assert _news_search_topic("Pakistan mein aaj kya ho raha hai?") == "pakistan"


def test_mosque_superlative_render():
    a = translator.render_kb_answer(
        "The Faisal Mosque in Islamabad is the largest mosque in Pakistan and one of the largest in the world. It was completed in 1986.",
        "ur-Latn")
    # Thing-first, like every other superlative render ("Mount Everest
    # duniya ka sab se uncha pahar hai.").
    assert a == "The Faisal Mosque in Islamabad Pakistan ka sab se bari masjid hai.", a


def test_circle_area_render():
    from app import math_solver as _m
    assert _m.solve_structured("9 squared kitna hota hai?")[1]["result"] == "81"
    assert _m.solve_structured("125 ka half kitna hai?")[1]["result"] == "62.5"
    assert _m.solve_structured("250 ka 20 percent kitna hai?")[1]["result"] == "50"
    assert _m.solve_structured("7 multiply 8 kitna hota hai?")[1]["result"] == "56"
    kind, data = _m.solve_structured(
        "Aik circle ka area kya hota hai agar radius 5 ho?")
    assert kind == "circle_area" and data["result"] == "78.54"
    assert translator.render_math("circle_area", data, "ur-Latn") == \
        "Radius 5 wale circle ka area 78.54 hai."


def test_greeting_english_words_ur_latn_chat():
    """Battery #2 (REVISED 2026-12-14, FL-01 — this test was
    REVERSED): 'Hi, how are you?' typed into a ur-Latn chat comes
    back ENGLISH. The reply is in the language the user actually
    typed (owner rule: reply in the SAME language asked; 1M battery
    spec §3; FL-01 Q2). The 2026-12-13 version of this test expected
    Roman Urdu (the app's chat language governs — "Roman Urdu
    speakers greet in English words"), and it directly contradicts
    FL-01 Q2, which sends the SAME message with the SAME ur-Latn
    hint and expects English. FL-01 (newer, and the shipping gate)
    wins: a STRONG English detection (2+ English function words)
    beats the hint. A bare 'Hi' / 'Hello' (no function word) still
    follows the hint."""
    import uuid as _uuid
    from fastapi.testclient import TestClient
    from app.main import app as _app
    client = TestClient(_app)
    token = "anon-" + str(_uuid.uuid4())
    r = client.post("/v1/answer", json={
        "install_id": token, "message": "Hi, how are you?",
        "history": [], "language": "ur-Latn"},
        headers={"Authorization": "Bearer " + token})
    assert r.status_code == 200, r.text[:200]
    a = r.json()["answer"].lower()
    # The reply must be ENGLISH (FL-01: the language actually
    # typed wins over the hint). The greeting pool's English
    # variants are "I'm doing well" / "How are things going" /
    # "I'm great" / "Hi there" / "How are you" — accept any of
    # them; the point is the language, not one fixed phrase.
    # (Widened 2026-12-14: the live reply "Hello! I'm doing
    # well, thank you! How are things going with you?" is
    # correct English but matched none of the old needles.)
    assert ("i'm great" in a or "hi there" in a
            or "how are you" in a or "i'm doing well" in a
            or "how are things going" in a), \
        r.json()["answer"]
    assert "alhamdulillah" not in a and "theek" not in a, \
        r.json()["answer"]


def test_feelings_match_the_feeling():
    """Battery #28: 'Main udaas hoon' (sad) must not get the
    tiredness reply ('thakawat door ho jayegi'). Sadness gets
    himmat/sabr; tiredness keeps the rest reply."""
    a = run("Main udaas hoon", "ur-Latn", [])["answer"].lower()
    assert "udaas" in a or "himmat" in a or "sabr" in a, a
    assert "thakawat" not in a, a
    a = run("Main thak gaya hoon", "ur-Latn", [])["answer"].lower()
    assert "aram" in a or "thakawat" in a, a
    a = run("Mujhe neend nahi aa rahi", "ur-Latn", [])["answer"].lower()
    assert "neend" in a or "aram" in a, a
    a = run("Main pareshan hoon", "ur-Latn", [])["answer"].lower()
    assert "pareshan" in a or "fikar" in a or "sabr" in a, a


def test_population_evidence_contains_claim():
    """Battery #48: the QC gate requires the claimed amount to appear
    verbatim in the evidence. When the population figure sits deep
    in the Wikipedia extract (past the old 400-char cut), the gate
    rejected a correct answer. Evidence is now the sentence the
    figure came from."""
    from app import research as _research

    class _FakeResp:
        status_code = 200

        def __init__(self, payload):
            self._payload = payload
        def json(self):
            return self._payload

    class _FakeClient:
        def get(self, url, headers=None):
            filler = ("Testland is a country in the north. " * 12)
            extract = (filler + "Testland has a population of "
                       "2.75 million people as of 2024. It is known "
                       "for its lakes.")
            return _FakeResp({
                "extract": extract, "timestamp": "2026-12-13T00:00:00Z",
                "content_urls": {"desktop": {"page":
                    "https://en.wikipedia.org/wiki/Testland"}},
                "title": "Testland", "wikibase_item": "Q1"})

    found = _research.research_population("Testland",
                                          client=_FakeClient())
    assert found is not None
    assert found["amount"] == "2.75 million", found
    assert found["amount"] in found["evidence"], found


def test_learn_request_roadmap():
    """Battery #73-74: a positive learn request gets a curated
    4-week roadmap in the user's language — never the honest
    limitation. The negated form must still never get one."""
    a = run("Python seekhna hai", "ur-Latn", [])["answer"]
    assert "python" in a.lower() and "roadmap" in a.lower(), a
    assert "hafta 1" in a.lower(), a
    a = run("Mujhe English seekhni hai", "ur-Latn", [])["answer"]
    assert "english" in a.lower() and "roadmap" in a.lower(), a
    a = run("Mujhe English seekhni hai", "en", [])["answer"]
    assert "week 1" in a.lower(), a
    a = run("Guitar seekhna hai", "ur-Latn", [])["answer"]
    assert "roadmap" in a.lower() and "guitar" in a.lower(), a
    # Negated: no roadmap, ever.
    a = run("Roadmap matt do", "ur-Latn", [])["answer"].lower()
    assert "roadmap nahi" in a or "nahi dunga" in a, a
    assert "hafta 1" not in a, a


def test_rhetorical_denial_is_not_a_learn_request():
    """Battery #87: 'Mainy roadmap kab manga aapsy' (when did I ask
    you for a roadmap?) is a rhetorical denial — it must get the
    negated acknowledgement, never a roadmap. 'kab' alone is NOT a
    negation ('Roadmap kab milega?' is a real question)."""
    a = run("Mainy roadmap kab manga aapsy", "ur-Latn", [])["answer"].lower()
    assert "hafta 1" not in a, a
    assert "roadmap nahi" in a or "nahi dunga" in a, a
    a = run("Mainy ye kab bola", "ur-Latn", [])["answer"].lower()
    assert "hafta 1" not in a, a
