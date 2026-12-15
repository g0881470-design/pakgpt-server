"""MEM-FIX Batch 1d (2026-12-15): the last 10 failures of the Batch 1c
live MEM-FIX run (52/62) — DEL follow-up honesty, FU-14 pet feeding,
LH-08 karahi dahi timing.

Live failures fixed here (run_live_memfix.py, 2026-12-15 ~05:45 PKT):
  DEL-B-02 + DEL-N-01..04 + DEL-A-01/02/03 — the turn-3 probe
  "mera naam kya hai?" with a cleared (empty) history dumped an
  English etymology of the word "naam" instead of answering
  honestly that no name was told.
  FU-14 — "usko kya khilana chahiye?" after "uska naam Mano hai"
  clarified generically: a pet name is not a KB word, so the
  candidate scan found nothing.
  LH-08 — "aur dahi is mein kab dalna hai?" got the biryani
  spices answer: no karahi-dahi entry existed, so the new biryani
  entry outscored everything.
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/apk-build/pakgpt-server")

from app import pipeline  # noqa: E402


def _run(msg, hist=None, lang="ur-Latn"):
    return pipeline.run(msg, lang, hist or [])


def test_del_followup_honest_not_known():
    # After a deletion the session is empty: "mera naam kya hai?"
    # must say so honestly, never dump an etymology of "naam".
    out = _run("mera naam kya hai?", [])
    assert "nahi" in out["answer"].lower(), out["answer"]
    assert "etymology" not in out["answer"].lower()
    assert "Middle" not in out["answer"]


def test_fu14_pet_name_feeding():
    out = _run("usko kya khilana chahiye?",
               [{"role": "user",
                 "text": "Mere paas aik billi hai, uska naam Mano "
                         "hai."},
                {"role": "assistant",
                 "text": "Mano kitni pyari naam hai! Aapki billi "
                         "ki umar kitni hai?"}])
    assert "billi" in out["answer"].lower() \
        or "cat" in out["answer"].lower(), out["answer"]
    assert "kis ki baat" not in out["answer"].lower(), out["answer"]


def test_lh08_karahi_dahi_timing():
    out = _run("aur dahi is mein kab dalna hai?",
               [{"role": "user",
                 "text": "Chicken karahi banane ke liye kya "
                         "chahiye?"},
                {"role": "assistant",
                 "text": "Chicken, tamatar, adrak, lehsan, hari "
                         "mirch aur masale chahiye hote hain."},
                {"role": "user", "text": "pehle kya karna hota hai?"},
                {"role": "assistant",
                 "text": "Pehle chicken ko adrak lehsan ke saath "
                         "bhoonna hota hai, phir tamatar dalte "
                         "hain."}])
    assert "dahi" in out["answer"].lower(), out["answer"]
    assert "tamatar" in out["answer"].lower(), out["answer"]
    assert "biryani" not in out["answer"].lower(), out["answer"]


def test_fc059_n03_bandy_sport():
    # FC-059 negative: "hockey mein bandy kya hota hai" must be
    # answered about BANDY the sport, not field hockey duration.
    out = _run("hockey mein bandy kya hota hai", [])
    assert "bandy" in out["answer"].lower(), out["answer"]
    assert "barf" in out["answer"].lower() \
        or "ice" in out["answer"].lower(), out["answer"]


def test_fc059_n05_bandy_dictionary():
    # FC-059 negative: "bandy word ka matlab kya hai" must get a
    # dictionary answer, never a dead-end.
    out = _run("bandy word ka matlab kya hai", [])
    assert "bandy" in out["answer"].lower(), out["answer"]
    assert "Samajh nahi aaya" not in out["answer"], out["answer"]


def test_fc059_n01_n06_bandy_incorporated():
    # FC-059 negatives: legitimate research about Bandy
    # Incorporated (Garland, Texas — stainless steel furniture)
    # must be answered, never dead-ended and never confused with
    # the Roman Urdu "ess bandy" identity question. Facts verified
    # via akta.pro + Thomasnet, 2026-12-15.
    out = _run("Bandy Incorporated kya hai", [])
    assert "Bandy Incorporated" in out["answer"], out["answer"]
    assert "Garland" in out["answer"], out["answer"]
    assert "Samajh nahi aaya" not in out["answer"], out["answer"]
    out = _run("What is Bandy Incorporated?", [], lang="en")
    assert "Bandy Incorporated" in out["answer"], out["answer"]
    assert "Garland" in out["answer"], out["answer"]
