"""Samurai KB gap (owner screenshot, 16 Dec 2026 ~08:01 PKT):
he asked the app "Who is samurai" and got the fallback "I don't have
a verified answer for that yet." — twice. The KB had no samurai
content, and research is OFF (owner's order), so the server could not
answer basic general knowledge it had never been taught.

Gate: the exact probes below must return REAL answers — never the
fallback — in the language asked (English in -> English out, Roman
Urdu in -> Roman Urdu out, Urdu script in -> Urdu script out), and
the quality gate must pass (quality_check == "passed").

Run: .venv/bin/python -m pytest tests/test_samurai_kb.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import pipeline  # noqa: E402

_FALLBACK = ("I couldn't verify this", "tasdeeq nahi kar saka",
             "tasdeeq abhi nahi", "تصدیق نہیں کر سکا")


def _run(msg, lang="en", history=None):
    out = pipeline.run(msg, lang, history or [])
    assert out.get("quality_check") == "passed", \
        f"quality gate failed for {msg!r}: {out}"
    ans = out["answer"]
    for frag in _FALLBACK:
        assert frag not in ans, f"fallback for {msg!r}: {ans}"
    return ans


# ---------------------------------------------------------------------------
# The three exact failing probes
# ---------------------------------------------------------------------------

def test_who_is_samurai_english():
    ans = _run("Who is samurai", "en")
    assert "samurai" in ans.lower()
    assert "Japan" in ans
    assert "bushido" in ans.lower()
    assert "katana" in ans.lower()
    assert "Miyamoto Musashi" in ans
    assert "1876" in ans


def test_who_is_miyamoto_musashi_english():
    ans = _run("Who is Miyamoto Musashi?", "en")
    assert "Miyamoto Musashi" in ans
    assert "1584" in ans and "1645" in ans
    assert "60" in ans
    assert "Book of Five Rings" in ans
    assert "Do nothing that is of no use" in ans


def test_samurai_kya_hota_hai_roman():
    ans = _run("Samurai kya hota hai?", "ur-Latn")
    assert "Samurai" in ans
    assert "Japan" in ans
    assert "bushido" in ans.lower()
    assert "Miyamoto Musashi" in ans
    # No English fragments in a Roman Urdu reply.
    assert "was a member of the warrior class" not in ans


def test_samurai_urdu_script():
    ans = _run("سمورائی کیا ہوتا ہے؟", "ur")
    assert "سامورائی" in ans
    assert "جاپان" in ans
    assert "میاموتو موساشی" in ans


def test_musashi_urdu_script():
    ans = _run("میاموتو موساشی کون تھا؟", "ur")
    assert "میاموتو موساشی" in ans
    assert "1584" in ans


# ---------------------------------------------------------------------------
# Related entries
# ---------------------------------------------------------------------------

def test_bushido():
    ans = _run("What is bushido?", "en")
    assert "bushido" in ans.lower()
    assert "seven virtues" in ans.lower()


def test_katana():
    ans = _run("What is a katana?", "en")
    assert "katana" in ans.lower()
    assert "samurai" in ans.lower()


def test_ronin():
    ans = _run("What is a ronin?", "en")
    assert "ronin" in ans.lower()
    assert "lord" in ans.lower()


def test_book_of_five_rings():
    ans = _run("What is the Book of Five Rings?", "en")
    assert "Book of Five Rings" in ans
    assert "1643" in ans
    assert "Earth" in ans and "Void" in ans


def test_musashi_quotes_roman():
    ans = _run("Miyamoto Musashi ke quotes batao", "ur-Latn")
    assert "Do nothing that is of no use" in ans
    assert "From one thing, know ten thousand things" in ans


def test_greatest_samurai():
    ans = _run("Who is the greatest samurai?", "en")
    assert "Miyamoto Musashi" in ans


def test_samurai_sword_is_katana():
    ans = _run("What is a samurai sword?", "en")
    assert "katana" in ans.lower()
