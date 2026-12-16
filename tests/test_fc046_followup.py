"""FC-046 (Q103 "bhi" dead-end variant) regression tests.

A pronoun follow-up after a limitation reply must resolve to the
FULL person name from history and answer from the KB — never chain
the dead-end with the "bhi" variant ("Is ka jawab bhi mere paas
abhi nahi hai..."). Negative controls: a correct reply may
legitimately contain "bhi" / learning phrasing ALONGSIDE a real
answer.
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/apk-build/pakgpt-server")

from app import pipeline  # noqa: E402
from app.language import english_strength  # noqa: E402

TOKEN = "11111111-2222-3333-4444-555555555555"

DEAD_ENDS = (
    "Is ka jawab mere paas abhi nahi hai",
    "Is ka jawab bhi mere paas abhi nahi hai",
    "Samajh nahi aaya",
    "I didn't quite catch that",
)

LIMIT = ("Is ka jawab mere paas abhi nahi hai. Main ne aap ka sawal "
         "seekhne ke liye note kar liya hai — aap dobara pooch sakte "
         "hain, ya koi aur sawal poochein.")


def _run(msg, hist, lang="ur-Latn"):
    return pipeline.run(msg, lang, hist)["answer"]


def _no_dead_end(ans):
    lowered = ans.lower()
    return not any(d.lower() in lowered for d in DEAD_ENDS)


IK = [
    {"role": "user", "text": "Imran Khan kaun hai?"},
    {"role": "assistant", "text": "Imran Khan — the former cricketer who led Pakistan to win the 1992 Cricket World Cup, and later became the Prime Minister of Pakistan (2018–2022)."},
    {"role": "user", "text": "Us ka beta kaun hai?"},
    {"role": "assistant", "text": LIMIT},
]
BABAR = [
    {"role": "user", "text": "Babar Azam kaun hai?"},
    {"role": "assistant", "text": "Babar Azam Pakistan cricket team ke mashhoor batsman aur former captain hain."},
    {"role": "user", "text": "Us ki centuries kitni hain?"},
    {"role": "assistant", "text": LIMIT},
]
QUAID = [
    {"role": "user", "text": "Quaid-e-Azam ka taaruf karwao"},
    {"role": "assistant", "text": "Quaid-e-Azam Muhammad Ali Jinnah Pakistan ke bani thay."},
    {"role": "user", "text": "Us ka beta kaun hai?"},
    {"role": "assistant", "text": LIMIT},
]
AFRIDI = [
    {"role": "user", "text": "Shahid Afridi kaun hai?"},
    {"role": "assistant", "text": "Shahid Afridi Pakistan ke mashhoor all-rounder cricketer hain, Boom Boom ke naam se jane jate hain."},
    {"role": "user", "text": "Us ki beti kaun hai?"},
    {"role": "assistant", "text": LIMIT},
]
IQBAL = [
    {"role": "user", "text": "Allama Iqbal ke baare mein batao"},
    {"role": "assistant", "text": "Allama Iqbal Pakistan ke qomi shair aur falsafi thay."},
    {"role": "user", "text": "Us ki mashhoor kitab kaun si hai?"},
    {"role": "assistant", "text": LIMIT},
]
IK1 = IK[:2]


def test_q103_where_is_he_now():
    ans = _run("Wo ab kahan hai?", IK)
    assert _no_dead_end(ans), ans
    assert "Adiala Jail" in ans, ans
    assert english_strength(ans) < 2, ans


def test_q103_v1_nowadays():
    ans = _run("Wo aaj kal kahan hai?", IK)
    assert _no_dead_end(ans), ans
    assert "Adiala Jail" in ans, ans
    assert english_strength(ans) < 2, ans


def test_q103_v2_where_did_he_go():
    ans = _run("Us ke baad wo kahan gaya?", IK)
    assert _no_dead_end(ans), ans
    assert "Adiala Jail" in ans, ans


def test_q103_v3_where_did_he_go():
    ans = _run("Phir wo kahan gaya?", IK)
    assert _no_dead_end(ans), ans
    assert "Adiala Jail" in ans, ans


def test_babar_where_playing():
    ans = _run("Wo ab kahan khel raha hai?", BABAR)
    assert _no_dead_end(ans), ans
    assert "Babar Azam" in ans, ans
    assert "Pakistan" in ans, ans
    assert english_strength(ans) < 2, ans


def test_babar_next_match_is_news():
    ans = _run("Us ka agla match kab hai?", BABAR)
    assert _no_dead_end(ans), ans
    assert english_strength(ans) < 2, ans
    # A next-fixture follow-up goes to the news branch: at least
    # two news-like items, no deflection.
    assert ans.count("- ") >= 2 or ans.count(". ") >= 2, ans


def test_quaid_where_buried():
    ans = _run("Wo kahan dafan hain?", QUAID)
    assert _no_dead_end(ans), ans
    assert "Mazar-e-Quaid" in ans and "Karachi" in ans, ans
    assert english_strength(ans) < 2, ans


def test_afridi_what_doing_now():
    ans = _run("Wo ab kya kar raha hai?", AFRIDI)
    assert _no_dead_end(ans), ans
    assert "Shahid Afridi" in ans, ans
    assert english_strength(ans) < 2, ans


def test_iqbal_where_born():
    ans = _run("Wo kahan paida hue thay?", IQBAL)
    assert _no_dead_end(ans), ans
    assert "Sialkot" in ans, ans
    assert english_strength(ans) < 2, ans


def test_neg_01_imran_1992_world_cup():
    ans = _run("Imran Khan ne 1992 ka World Cup bhi jeeta tha?", [])
    assert _no_dead_end(ans), ans
    assert "1992" in ans and "World Cup" in ans, ans
    assert "Lusail" not in ans, ans
    assert english_strength(ans) < 2, ans


def test_neg_06_besides_cricket():
    ans = _run("Wo cricket ke alawa bhi kuch karta tha?", IK1)
    assert _no_dead_end(ans), ans
    assert "Wazeer-e-Azam" in ans or "Prime Minister" in ans, ans
    assert english_strength(ans) < 2, ans


def test_neg_07_learning_phrase_in_question():
    ans = _run("Aap seekh rahe hain — kya aap bata sakte hain ke Quaid-e-Azam kaun thay?", [])
    assert _no_dead_end(ans), ans
    assert "Jinnah" in ans, ans
    assert english_strength(ans) < 2, ans


def test_neg_08_learning_phrase_in_question():
    ans = _run("Main bhi seekh raha hoon — aap mujhe batayen, Islamabad kahan hai?", [])
    assert _no_dead_end(ans), ans
    assert "Islamabad" in ans, ans
    assert english_strength(ans) < 2, ans


def test_limitation_template_has_concrete_offer():
    # FL-03 fix case item 4, SUPERSEDED by the owner order 2026-12-16
    # ~08:33: NO "dobara poochho" — EVER. The limitation is now a
    # SHORT honest "couldn't verify" — no re-ask, no "noted your
    # question", and no concrete offer (the offer was the old dead-end
    # fix; the new design answers in the same request by researching,
    # so the limitation only fires when even research cannot verify).
    # It must stay language-pure (no counted English word "is"), and
    # the two variants must still differ from each other.
    from app import phrases
    text = phrases.dont_know("ur-Latn")
    assert "dobara" not in text and "note kar" not in text, text
    assert "cricket" not in text and "Pakistan" not in text, text
    assert english_strength(text) < 2, text
    text2 = phrases.dont_know_again("ur-Latn")
    assert "dobara" not in text2 and "note kar" not in text2, text2
    assert "cricket" not in text2 and "Pakistan" not in text2, text2
    assert english_strength(text2) < 2, text2
    assert text != text2
