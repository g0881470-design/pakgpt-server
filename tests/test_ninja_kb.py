"""Ninja KB gap (owner probe, 16 Dec 2026 ~08:13 PKT):
he asked the app "Who is ninja?" / "Ninja kya hota hai?" and got the
fallback "I don't have a verified answer for that yet." — twice.
The samurai KB fix (commit d5b5b144) covered samurai/musashi/bushido/
katana/ronin but NOT ninja, so ninja questions dead-ended.

Gate: the exact probes below must return REAL answers — never the
fallback — in the language asked (English in -> English out, Roman
Urdu in -> Roman Urdu out, Urdu script in -> Urdu script out), and
the quality gate must pass (quality_check == "passed").

Run: .venv/bin/python -m pytest tests/test_ninja_kb.py -q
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
# The exact failing probes
# ---------------------------------------------------------------------------

def test_who_is_ninja_english():
    ans = _run("Who is ninja?", "en")
    assert "ninja" in ans.lower()
    assert "Japan" in ans
    assert "Iga" in ans
    assert "Koga" in ans
    assert "Hattori Hanzo" in ans
    assert "shuriken" in ans.lower()


def test_ninja_kya_hota_hai_roman():
    ans = _run("Ninja kya hota hai?", "ur-Latn")
    assert "Ninja" in ans
    assert "Japan" in ans
    assert "Iga" in ans
    assert "Hattori Hanzo" in ans
    # No English fragments in a Roman Urdu reply.
    assert "was a covert agent" not in ans


def test_ninja_urdu_script():
    ans = _run("ننجا کیا ہوتا ہے؟", "ur")
    assert "ننجا" in ans
    assert "جاپان" in ans
    assert "ہٹوری ہانزو" in ans


# ---------------------------------------------------------------------------
# Related entries
# ---------------------------------------------------------------------------

def test_hattori_hanzo_english():
    ans = _run("Who is Hattori Hanzo?", "en")
    assert "Hattori Hanzo" in ans
    assert "1542" in ans and "1596" in ans
    assert "Tokugawa Ieyasu" in ans
    assert "1582" in ans


def test_shinobi_english():
    ans = _run("What is a shinobi?", "en")
    assert "shinobi" in ans.lower()
    assert "ninja" in ans.lower()
    assert "Japan" in ans


def test_ninja_tools_english():
    ans = _run("What are ninja tools?", "en")
    assert "shuriken" in ans.lower()
    assert "smoke bomb" in ans.lower()


def test_ninja_vs_samurai_english():
    ans = _run("ninja vs samurai", "en")
    assert "ninja" in ans.lower()
    assert "samurai" in ans.lower()
    assert "bushido" in ans.lower()
    assert "shadow" in ans.lower()


def test_iga_english():
    ans = _run("What is Iga?", "en")
    assert "Iga" in ans
    assert "ninja" in ans.lower()
    assert "Hattori Hanzo" in ans
