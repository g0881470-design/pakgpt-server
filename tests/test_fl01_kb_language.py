"""FL-01 KB language fix (2026-12-14): core KB entries existed only
in English, so a Roman Urdu user got a full English reply — a
language-purity failure, not a missing fact.

Covered here:
  * Q32  "Cricket ke baare mein kuch batao" -> Roman Urdu cricket facts
  * Q67  "Pakistan kab bana?" -> Roman Urdu, 14 August 1947 (and NOT
         the State Bank answer — the fuzzy "bana"~"bank" hijack)
  * Q68  "Quaid-e-Azam kaun thay?" -> Roman Urdu
  * Q69  "Allama Iqbal kaun thay?" -> Roman Urdu
  * Q70  "Pakistan ki sab se bari masjid kaun si hai?" -> Roman Urdu,
         one language only ("Faisal Masjid")
  * Q32-V4 "Cricket kab shuru hua?" -> no dead-end
  * Q67-V5 "Pakistan kab wajood mein aaya?" -> no dead-end
  * Q69-V2 "Iqbal ko Shair-e-Mashriq kyun kehte hain?" -> no dead-end
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/apk-build/pakgpt-server")

from fastapi.testclient import TestClient  # noqa: E402

from app.language import detect_language, english_strength  # noqa: E402
from app.main import app  # noqa: E402
from app.pipeline import TRANSLATE  # noqa: E402

TOKEN = "11111111-2222-3333-4444-555555555555"
client = TestClient(app)

DEAD_ENDS = [
    "I didn't quite catch that",
    "Is ka jawab mere paas abhi nahi hai",
    "Is ka jawab bhi mere paas abhi nahi hai",
    "اس کا جواب میرے پاس ابھی نہیں ہے",
]


def _ask(message, lang="ur-Latn"):
    r = client.post(
        "/v1/answer",
        json={"install_id": TOKEN, "message": message, "history": [],
              "language": lang},
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    assert r.status_code == 200, (message, r.text)
    return r.json()["answer"]


def _assert_roman_urdu(message, *must_contain):
    ans = _ask(message)
    for dead in DEAD_ENDS:
        assert dead not in ans, (message, ans)
    # detect_language alone is NOT enough: it calls an English
    # overview full of Pakistani proper nouns "ur-Latn" (the
    # "Pakistan kab bana?" regression). The battery scorer's
    # measure — english_strength < 2 — is the real check.
    assert english_strength(ans) < 2, (message, ans)
    assert detect_language(ans) == "ur-Latn", (message, ans)
    for needle in must_contain:
        assert needle in ans, (message, ans, needle)
    return ans


def test_fl01_q32_cricket_roman_urdu():
    _assert_roman_urdu(
        "Cricket ke baare mein kuch batao",
        "Cricket", "England", "Test", "ODI", "T20", "1992")


def test_fl01_q67_pakistan_founded_roman_urdu_not_state_bank():
    ans = _assert_roman_urdu("Pakistan kab bana?", "14 August 1947")
    assert "State Bank" not in ans, ans
    assert "central bank" not in ans, ans
    # The generic "pakistan" overview entry used to win over the
    # founding entry — its Roman Urdu variant must be the answer,
    # never the English overview.
    assert "is a country in South Asia" not in ans, ans


def test_fl01_cricket_rules_and_team_roman_urdu():
    _assert_roman_urdu("Cricket ke rules batao", "11 khiladion",
                       "batting", "bowling")
    _assert_roman_urdu("Pakistan cricket team ke baare mein batao",
                       "1952", "1992", "2009")


def test_fl01_asal_naam_not_mark_twain():
    # "X ka asal naam kya tha?" hijacked to Mark Twain (the
    # "asal naam kya tha" phrasing out-scored the person). A
    # dedicated entry per person must win.
    _assert_roman_urdu("Quaid-e-Azam ka asal naam kya tha?",
                       "Muhammad Ali Jinnah")
    ans = _ask("Quaid-e-Azam ka asal naam kya tha?")
    assert "Mark Twain" not in ans, ans
    assert "Samuel" not in ans, ans
    _assert_roman_urdu("Allama Iqbal ka asal naam kya tha?",
                       "Muhammad Iqbal")
    ans = _ask("Allama Iqbal ka asal naam kya tha?")
    assert "Mark Twain" not in ans, ans


def test_fl01_pakistan_ke_bani_not_state_bank():
    # "bani"~"bank" fuzzy hijack (same class as "bana"~"bank").
    ans = _assert_roman_urdu("Pakistan ke bani kaun thay?",
                            "Muhammad Ali Jinnah")
    assert "State Bank" not in ans, ans


def test_fl01_q68_quaid_roman_urdu():
    _assert_roman_urdu(
        "Quaid-e-Azam kaun thay?",
        "Muhammad Ali Jinnah", "Pakistan ke bani")


def test_fl01_q69_iqbal_roman_urdu():
    _assert_roman_urdu(
        "Allama Iqbal kaun thay?",
        "Iqbal", "Shair-e-Mashriq", "qaumi shair")


def test_fl01_q70_faisal_masjid_roman_urdu_one_language():
    ans = _assert_roman_urdu(
        "Pakistan ki sab se bari masjid kaun si hai?",
        "Faisal Masjid", "Islamabad")
    assert "The Faisal Mosque" not in ans, ans
    assert "is the largest mosque" not in ans, ans


def test_fl01_dead_end_variants_now_answered():
    _assert_roman_urdu("Cricket kab shuru hua?", "Cricket", "England")
    _assert_roman_urdu("Pakistan kab wajood mein aaya?",
                       "14 August 1947")
    _assert_roman_urdu("Iqbal ko Shair-e-Mashriq kyun kehte hain?",
                       "Shair-e-Mashriq")


def test_fl01_translate_founding_verbs():
    assert TRANSLATE["bana"] == "made"
    assert TRANSLATE["banaya"] == "made"
    assert TRANSLATE["wajood"] == "founded"
    assert TRANSLATE["shuru"] == "started"
    assert TRANSLATE["kyun"] == "why"
    assert TRANSLATE["kehte"] == "called"
