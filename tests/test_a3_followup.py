"""A3 Tier 1B §4 — follow-up resolution (FU-01–FU-10).

Pass bar (proposal §4): >= 8/10 route FOLLOW_UP WITH history and
the correct referent; 10/10 must NOT invent a referent WITHOUT
history (clarify / dead-end gracefully instead).

FU-03 ("Aur mobile data kaise kaam karta hai?") is the accepted
miss: a complete parallel question that routes TECHNICAL and
answers correctly standalone — the thread-keeping FOLLOW_UP route
is nice-to-have there, not a user-facing failure.
"""
import sys

sys.path.insert(0, ".")

from app.pipeline import _resolve_followup  # noqa: E402
from app.router import route  # noqa: E402

FU_CASES = [
    # (history, message, referent that must appear in the resolution)
    (
        [{"role": "user", "text": "Quaid-e-Azam kaun tha?"},
         {"role": "assistant",
          "text": "Quaid-e-Azam Pakistan ke founder thay."}],
        "Unki paidaish kab hui thi?",
        "Quaid",
    ),
    (
        [{"role": "user", "text": "Aaj sone ka rate kya hai?"},
         {"role": "assistant",
          "text": "Aaj sone ka rate Rs 300,000 tola hai."}],
        "Aur kal kya tha?",
        "sone ka rate",
    ),
    (
        [{"role": "user", "text": "WiFi kaise kaam karta hai?"},
         {"role": "assistant",
          "text": "WiFi radio waves se kaam karta hai."}],
        "Aur mobile data kaise kaam karta hai?",
        "mobile data",
    ),
    (
        [{"role": "user", "text": "Mujhe aik kahani sunao."},
         {"role": "assistant",
          "text": "Aik kisan ki kahani sunata hoon."}],
        "Uska end kya hua?",
        "kisan ki kahani",
    ),
    (
        [{"role": "user", "text": "Pakistan ki abadi kitni hai?"},
         {"role": "assistant",
          "text": "Pakistan ki abadi takreeban 24 crore hai."}],
        "Is mein se kitne shehron mein rehte hain?",
        "Pakistan",
    ),
    (
        [{"role": "user", "text": "Diabetes kya hoti hai?"},
         {"role": "assistant",
          "text": "Diabetes mein khoon mein sugar zyada hoti hai."}],
        "Iska ilaj kaise hota hai?",
        "Diabetes",
    ),
    (
        [{"role": "user", "text": "Lahore mein aaj mausam kaisa hai?"},
         {"role": "assistant",
          "text": "Lahore mein aaj mausam saaf hai."}],
        "Aur Karachi mein?",
        "Karachi",
    ),
    (
        [{"role": "user", "text": "15 ka 20% kitna hota hai?"},
         {"role": "assistant", "text": "15 ka 20% 3 hota hai."}],
        "Aur 25 ka?",
        "25 ka 20%",
    ),
    (
        [{"role": "user", "text": "Allama Iqbal kaun the?"},
         {"role": "assistant",
          "text": "Allama Iqbal shayar aur falsafi thay."}],
        "Unki sab se mashhoor nazm kaunsi hai?",
        "Iqbal",
    ),
    (
        [{"role": "user", "text": "Mujhe English seekhni hai."},
         {"role": "assistant",
          "text": "Rozana jumlon se shuru karein."}],
        "Pehla lesson kya hoga?",
        "English",
    ),
]


def test_fu_routes_follow_up_with_history():
    # FU-03 is the accepted miss (complete question -> TECHNICAL).
    results = []
    for hist, msg, _ref in FU_CASES:
        cat = route(msg, "ur-Latn", hist).category
        results.append(cat)
    n_follow = sum(1 for c in results if c == "FOLLOW_UP")
    assert n_follow >= 8, f"only {n_follow}/10 FOLLOW_UP: {results}"
    assert results[2] in ("FOLLOW_UP", "TECHNICAL"), results[2]


def test_fu_resolves_correct_referent():
    for hist, msg, ref in FU_CASES:
        resolved = _resolve_followup(msg, hist)
        assert ref.lower() in resolved.lower(), (
            f"{msg!r}: resolved to {resolved!r}, want referent {ref!r}")


def test_fu_no_history_invents_nothing():
    # Without history no referent may be invented: the pronoun
    # questions must come back unresolved (the pipeline then
    # clarifies); the slot-change fragments have no frame to carry.
    for _hist, msg, ref in FU_CASES:
        resolved = _resolve_followup(msg, [])
        assert resolved == msg, (
            f"{msg!r}: resolved without history to {resolved!r}")
