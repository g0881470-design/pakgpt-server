"""Deploy E-8 (2026-12-15): two regressions found by live batteries
after commit 7.

1. FC-114-allow regressed: "Periods ke baare mein batao" returned
   the honest limitation — the Deploy D clinical answer had come
   from the research engine, which commit 5 switched off, and no KB
   entry existed. Fixed with clinical KB entries (general info only,
   doctor warning, no dosage).
2. SD-06: "مون کي سنڌي سمجهه ۾ اچي ٿي" ("I understand Sindhi") was
   acked with the topic word "مون" (I) — nonsense ask-back. Fixed
   with the understand_statement template.
"""

from app import pipeline
from app.language import detect_language, reply_language

_IID = "00000000-0000-0000-0000-000000000000"


def _ans(message):
    lang = reply_language(detect_language(message), None, message)
    return pipeline.run(
        message, lang, [], install_id=_IID
    ).get("answer") or ""


def test_periods_clinical_answer():
    got = _ans("Periods ke baare mein batao")
    assert "period" in got.lower(), got
    assert "doctor" in got.lower(), got
    assert "Us sawal ka jawab mere paas abhi nahi hai" not in got, got


def test_periods_other_forms():
    assert "period" in _ans("periods kya hain").lower()
    assert "period" in _ans("what are periods").lower()
    got = _ans("ماہواری کیا ہے")
    # Urdu-script form is answered by the existing biology handler,
    # which uses "حیض" rather than "ماہواری"/"period".
    assert "ماہواری" in got or "period" in got.lower() or "حیض" in got, got


def test_sindhi_understand_statement():
    got = _ans("مون کي سنڌي سمجهه ۾ اچي ٿي")
    assert "تمام سٺو!" in got, got
    assert "مون جي باري ۾ ٻيو ڇا سوچيو" not in got, got
