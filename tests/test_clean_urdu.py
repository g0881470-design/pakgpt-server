"""Clean Urdu (owner order 16 Dec ~10:48 PKT, clarified): Bengali
was only an EXAMPLE — the real complaint is the model does not
speak clean/pure Urdu yet. Roman Urdu in -> the ENTIRE reply must
be Roman Urdu: no Urdu/Arabic script, no Bengali, no Devanagari,
no other script leaking in, and friend-and-teacher length, not
dumps. Run: .venv/bin/python -m pytest tests/test_clean_urdu.py -q
"""
import re

import pytest

from app import pipeline as pipeline_mod

_NON_LATIN = (
    ("urdu-arabic", re.compile(r"[\u0600-\u06ff]")),
    ("bengali", re.compile(r"[\u0980-\u09ff]")),
    ("devanagari", re.compile(r"[\u0900-\u097f]")),
    ("cjk", re.compile(r"[\u4e00-\u9fff]")),
)

_CASES = [
    "Salam",
    "kya haal hai",
    "Aur Bhai Jan ab aap mujhy ye btao kii kia aap mere Liye video edit krky do",
    "Kia bak rhy Hain aap",
    "Pakistan ka capital kya hai?",
    "tum kaun ho",
    "shukriya",
    "mujhe aik kahani sunao",
]


@pytest.mark.parametrize("message", _CASES)
def test_roman_urdu_reply_is_entirely_roman_urdu(message):
    out = pipeline_mod.run(message, "ur-Latn", [])
    ans = out.get("answer", "")
    assert ans and ans.strip(), message
    for name, rx in _NON_LATIN:
        assert not rx.search(ans), (message, name, ans)
    assert out.get("quality_check") == "passed", (message, out)
    # Friend-and-teacher length — a story may run longer, a chat
    # reply never runs to a dump.
    assert len(ans) < 600, (message, len(ans), ans)
