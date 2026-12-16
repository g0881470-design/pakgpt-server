"""Deploy E-7: Sindhi battery fixes (2026-12-15, live battery 15/20
detection / 6/9 content after commit 6).

Fixes covered:
- Roman Sindhi markers kaehri/keer/munhji/tuhin (SD-08/09/10/17/19).
- Identity name: Sindhi "chha" spelled with U+0686 (SD-04).
- Sindhi templates: help, my_city, learn_sindhi, understand,
  sindh_famous_city, sindhi_speakers, pakistan_founded (SD-12/13/
  16/17/18/19/20).
- Chat ack/body/echo in sd / sd-Latn, so casual Sindhi statements
  (SD-05/06/20) no longer get a Roman Urdu echo (SD-05/06/20).
- Karachi answer_ur: Urdu-script "کراچی کہاں ہے؟" (SD-15) gets a
  Urdu answer, not the English sibling list.
"""

from app import pipeline
from app import sindhi as sindhi_mod
from app.identity import answer as identity_answer
from app.identity import detect as identity_detect
from app.language import detect_language, reply_language

_IID = "00000000-0000-0000-0000-000000000000"


def _ans(message, history=None):
    lang = reply_language(detect_language(message), None, message)
    return pipeline.run(
        message, lang, history or [], install_id=_IID
    ).get("answer") or ""


def test_roman_sindhi_detection():
    for msg in (
        "Sindh ji gadi kaehri ahe?",
        "Pakistan ji qaumi zaban kaehri ahe?",
        "Pakistan jo bani keer ahe?",
        "Maan Sindhi aahiyan, munhji madad karo.",
        "Chha tuhin Sindhi samjho tha?",
    ):
        assert detect_language(msg) == "sd-Latn", msg


def test_sindhi_name_identity():
    assert identity_detect("توهان جو نالو چا آهي؟") == "name"
    assert "Pak Nexus AI" in identity_answer("name", "sd")


def test_sindhi_templates():
    cases = [
        ("Maan Sindhi aahiyan, munhji madad karo.",
         "Zaroor! Maan Sindhi mein tuhinji madad kandan tho"),
        ("Tuhinjo sheher kehrho ahe?",
         "Munhjo ko sheher naahi"),
        ("مون کي سنڌي سکڻي آهي", "تمام سٺو!"),
        ("Maan Sindhi sikhni ahe", "Tamaam sutho!"),
        ("Chha tuhin Sindhi samjho tha?",
         "Haan, maan Sindhi samjhan tho"),
        ("سنڌ جي مشهور شهر ڪهڙو آهي؟",
         "سنڌ جو سڀ کان مشهور شهر ڪراچي آهي"),
        ("سنڌي ٻولي ڪيترا ماڻهو ڳالهائين ٿا؟",
         "سنڌي ٻولي تقريباً 30 ملين ماڻهو ڳالهائين ٿا"),
        ("پاڪستان ڪڏهن ٺهيو؟", "پاڪستان 14 آگسٽ 1947 تي ٺهيو."),
    ]
    for msg, expect in cases:
        got = _ans(msg)
        assert expect in got, (msg, got)


def test_sindhi_chat_ack_in_sindhi():
    # SD-05 / SD-06 / SD-20: casual Sindhi statements must be
    # acknowledged in Sindhi, never with a Roman Urdu echo.
    for msg in ("سنڌي ۾ جواب ڏيو", "مون کي سنڌي سمجهه ۾ اچي ٿي"):
        got = _ans(msg)
        assert "ki baat samajh gaya" not in got, (msg, got)
        assert "ke baare mein aur kya socha" not in got, (msg, got)


def test_urdu_karachi_location():
    got = _ans("کراچی کہاں ہے؟")
    assert "کراچی" in got, got
    assert "More about Karachi" not in got, got


def test_roman_sindhi_city_kb():
    got = _ans("sindh jo mashhoor sheher kehrho ahe")
    assert "Karachi" in got, got
