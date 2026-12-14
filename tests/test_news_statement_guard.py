"""1e10 match-result guard regression (Round 5 C16, 2026-12-14).

The "kal" + match/win clause in router rule 1e10 must fire ONLY
for a match-RESULT question. A statement about yesterday's match
("bhai kal ka match dekha, ... dil khush ho gaya") is conversation
— the unguarded clause sent it to the news branch and broke
real-conv 80/80 -> 78/80. A result question ends with "?" or asks
who won (kis/kaun + jeeta/hara/won).
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/apk-build/pakgpt-server")

from app import pipeline  # noqa: E402

C16_HIST = [
    {"role": "user", "text": "bhai kal ka match dekha, aakhri over mein kitna maza aaya, dil khush ho gaya"},
    {"role": "assistant", "text": "Wah, aakhri over ka maza hi kuch aur tha! Kis lamhe ne sab se zyada maza diya?"},
]


def _run(msg, hist=None, lang="ur-Latn"):
    return pipeline.run(msg, lang, hist or [])["answer"]


def test_match_statement_stays_conversational():
    ans = _run("bhai kal ka match dekha, aakhri over mein kitna maza aaya, dil khush ho gaya")
    assert "Taazi khabrein" not in ans, ans
    assert "maza" in ans.lower() or "khushi" in ans.lower(), ans


def test_future_plan_statement_stays_conversational():
    ans = _run(
        "theek hai, match wali khushi abhi baqi hai, kal bazaar ja kar ghari dekhonga, phir bataonga",
        C16_HIST,
    )
    assert "Taazi khabrein" not in ans, ans


def test_match_result_question_still_goes_to_news():
    ans = _run("Kal kis team ne jeeta?")
    assert "Taazi khabrein" in ans or "khabar" in ans.lower(), ans
