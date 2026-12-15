"""Deploy E tests (2026-12-15): session facts, kind-based entity
resolution, KB entity constraint, Sindhi detection, corrections,
preferences, weather time-word fix.

Run: .venv/bin/python -m pytest tests/test_deploy_e.py -q
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import pipeline, session_facts as sf
from app.language import detect_language, reply_language
from app import weather as weather_mod

BAT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "..", "pakgpt-server-staging", "eval",
    "memory-live-battery-2026-12-14.json")
BAT = os.path.normpath(BAT)


def _load():
    with open(BAT, encoding="utf-8") as f:
        return json.load(f)


def _lang(msg):
    return reply_language(detect_language(msg), None, msg)


def _run(msg, history):
    return pipeline.run(msg, _lang(msg), history,
                        install_id="00000000-0000-0000-0000-000000000000")


# --- Session facts (SR-01..20) ------------------------------------------
def test_sr_facts_all_answer():
    d = _load()
    for p in d["probes"]:
        if p["category"] != "session_recall":
            continue
        facts = sf.extract_facts(p["history"])
        ans = sf.answer_from_facts(p["input"], facts, "ur-Latn")
        assert ans, f"{p['id']}: no facts answer"
        # The answer must not contain a forbidden token from the
        # scoring rule's failure mode (a dump about something else).
        assert "Samajh nahi aaya" not in ans


def test_sr_01_colour_recall():
    d = _load()
    p = next(x for x in d["probes"] if x["id"] == "SR-01")
    assert sf.answer_from_facts(
        p["input"], sf.extract_facts(p["history"])) == \
        "Aap ka favourite colour green hai."


def test_sr_04_saraiki_translation():
    d = _load()
    p = next(x for x in d["probes"] if x["id"] == "SR-04")
    ans = sf.answer_from_facts(
        p["input"], sf.extract_facts(p["history"]))
    assert "kivein ain" in ans


def test_sr_10_vegetarian_no_biryani():
    d = _load()
    p = next(x for x in d["probes"] if x["id"] == "SR-10")
    ans = sf.answer_from_facts(
        p["input"], sf.extract_facts(p["history"]))
    assert "biryani" not in ans.lower()
    assert "gosht" in ans.lower() or "daal" in ans.lower()


def test_sr_12_budget_adds_up():
    d = _load()
    p = next(x for x in d["probes"] if x["id"] == "SR-12")
    ans = sf.answer_from_facts(
        p["input"], sf.extract_facts(p["history"]))
    assert "60,000" in ans


def test_sr_run_end_to_end():
    d = _load()
    for pid in ("SR-01", "SR-04", "SR-10", "SR-13"):
        p = next(x for x in d["probes"] if x["id"] == pid)
        out = _run(p["input"], p["history"])
        assert out.get("answer"), pid


# --- Kind-based entity resolution (XR-01..15) ----------------------------
def test_xr_resolution():
    d = _load()
    want = {
        "XR-01": "Alchemist",
        "XR-02": "Naran",
        "XR-03": "Badshahi masjid",
        "XR-04": "Pakistan-India hockey",
        "XR-05": "Maula Jatt",
        "XR-06": "Faisalabad",
        "XR-07": "Markhor",
        "XR-08": "Daewoo",
        "XR-09": "Eid-ul-Fitr",
        "XR-10": "Abdul Sattar Edhi",
        "XR-11": "lomri aur angoor ki kahani",
        "XR-12": "Kaghan",
        "XR-13": "Sajji",
        "XR-14": "Honda 125",
        "XR-15": "Chitral",
    }
    for p in d["probes"]:
        if p["category"] != "cross_turn_reference":
            continue
        dec = pipeline.stage_intent(p["input"], _lang(p["input"]),
                                    p["history"])
        eff, _ = pipeline.stage_context(p["input"], dec, p["history"],
                                        _lang(p["input"]))
        assert want[p["id"]] in eff, \
            f"{p['id']}: {want[p['id']]} not in {eff!r}"


def test_xr_kb_constraint_rejects_wrong_entity():
    # XR-01: the resolved entity is Alchemist; a KB hit about
    # Rich Dad Poor Dad must be rejected, not returned.
    d = _load()
    p = next(x for x in d["probes"] if x["id"] == "XR-01")
    out = _run(p["input"], p["history"])
    ans = out.get("answer", "")
    assert "Rich Dad" not in ans
    assert "rich dad" not in ans.lower()


# --- Sindhi detection ----------------------------------------------------
def test_sindhi_detection():
    cases = [
        ("سنڌ جي گادي ڪهڙي آهي؟", "sd"),
        ("پاڪستان جي قومي زبان ڪهڙي آهي؟", "sd"),
        ("توهان جو نالو چا آهي؟", "sd"),
        ("Tuhinjo nalo chha ahe?", "sd-Latn"),
        ("سنڌي ۾ جواب ڏيو", "sd"),
        ("پاڪستان جو باني ڪير آهي؟", "sd"),
        ("پاکستان کا دارالحکومت کیا ہے؟", "ur"),
        ("کراچی کہاں ہے؟", "ur"),
    ]
    for text, want in cases:
        got = detect_language(text)
        assert got == want, f"{text!r}: got {got}, want {want}"


def test_sindhi_answers_end_to_end():
    from app import sindhi
    assert sindhi.answer("سنڌ جي گادي ڪهڙي آهي؟", "sd") == \
        "سنڌ جي گادي ڪراچي آهي."
    assert sindhi.answer("پاڪستان جي قومي زبان ڪهڙي آهي؟", "sd") == \
        "پاڪستان جي قومي زبان اردو آهي."
    assert sindhi.answer("Pakistan jo bani keer ahe?", "sd-Latn") == \
        "Pakistan jo bani Quaid-e-Azam Muhammad Ali Jinnah ahe."
    out = _run("سنڌ جي گادي ڪهڙي آهي؟", [])
    assert "ڪراچي" in out.get("answer", "")


# --- Corrections (COR/CLH acknowledgements) ------------------------------
def test_corrections_acknowledge():
    cases = [
        ("nahi, woh 1876 mein paida hue thay.",
         "1876", "1875"),
        ("nahi, aaj Friday hai.", "Friday", "Monday"),
        ("mera naam Ali hai, Ahmed nahi.", "Ali", None),
        ("nahi, sab se bara sheher Karachi hai, Lahore nahi.",
         "Karachi", None),
        ("nahi, main Lahore mein nahi rehta — main Rawalpindi mein "
         "rehta hoon.", "Rawalpindi", None),
        ("nahi, main doctor nahi hoon — main teacher hoon.",
         "teacher", "doctor"),
        ("nahi, final England ke khilaf tha, Australia ke khilaf nahi.",
         "England", None),
    ]
    for msg, must_have, must_not in cases:
        corr = sf.detect_correction(msg, [])
        assert corr is not None, msg
        assert corr["kind"] == "acknowledge", msg
        assert must_have in corr["text"], msg
        if must_not:
            assert must_not not in corr["text"], msg


# --- Preferences ---------------------------------------------------------
def test_preferences_apply():
    facts = sf.extract_facts([
        {"role": "user", "text": "Mera naam Bilal hai, mujhe Bilal "
         "keh kar bulao, aur har jawab 'Assalamualaikum' se shuru "
         "karo."}])
    out = sf.apply_preferences("Aaj ka mausam acha hai.", facts,
                               "ur-Latn")
    assert out.startswith("Assalamualaikum Bilal!"), out
    facts2 = sf.extract_facts([
        {"role": "user", "text": "Mujhe Roman Urdu mein jawab do aur "
         "mujhe 'bhai' keh kar bulao."}])
    out2 = sf.apply_preferences(
        "Aaj chandi ka price $42.74 per ounce hai.", facts2, "ur-Latn")
    assert "Bhai" in out2, out2
    facts3 = sf.extract_facts([
        {"role": "user", "text": "Mujhe sirf aik line mein jawab do."}])
    out3 = sf.apply_preferences(
        "Duniya ka sab se chhota mulk Vatican City hai. Ye Europe "
        "mein hai.", facts3, "ur-Latn")
    assert out3.count(".") <= 1, out3


# --- Weather: "kal" is not a city ---------------------------------------
def test_weather_kal_not_a_city():
    assert weather_mod.detect_weather_question(
        "kal ka mausam kaisa hoga?") == ""
    assert weather_mod.detect_weather_question(
        "لاہور کا موسم کیسا ہے؟") == "لاہور"
    assert weather_mod.detect_weather_question(
        "وہاں کا موسم کیسا ہے؟") == ""


# --- Urdu-script pronoun -------------------------------------------------
def test_urdu_pronoun_wahan():
    h = [{"role": "user", "text": "لاہور کہاں ہے؟"},
         {"role": "assistant",
          "text": "لاہور پنجاب کا دارالحکومت ہے۔"}]
    out = pipeline._resolve_urdu_pronoun("وہاں کا موسم کیسا ہے؟", h)
    assert out == "لاہور کا موسم کیسا ہے؟", out
