"""MEM-FIX Batch 1b (2026-12-15): follow-up resolution by design.

Live failures from run_live_memfix.py (2026-12-15 ~05:00 PKT) that
Batch 1 did not cover:
  * FU-15/LH-01/LH-02/LH-04/LH-05/LH-06/LH-07/LH-15 — GK-routed
    pronoun questions never resolved (stale KB matches, dumps,
    dead-ends); the pronoun regex never matched "us mein", "us
    ne", "us safar", "us final", "us ko", "woh".
  * TS-05 — same-message topic ("ab Islamabad ke baare mein...")
    lost to history (Karachi).
  * TSB-02/TSB-04 — switch-back tail kept the bare pronoun
    ("us ko", "woh") because _REFERENCE_RE never matched it.
  * LH-06 — "Hunza Gilgit" fused pair.
  * TSB-05 — "kal wala lafz" had no history recall.
  * LH-09 — translation picked "aur" ("and") over quoted 'school'.
  * TS-01/LH-07 — echo suffix stapled fragments on switch turns.
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/apk-build/pakgpt-server")

from app import chat as chat_mod  # noqa: E402
from app import memory as memory_mod  # noqa: E402
from app import pipeline  # noqa: E402


def _eff(msg, hist=None, lang="ur-Latn"):
    dec = pipeline.stage_intent(msg, lang, hist or [])
    eff, _ = pipeline.stage_context(msg, dec, hist or [], lang=lang)
    return eff


def _run(msg, hist=None, lang="ur-Latn"):
    return pipeline.run(msg, lang, hist or [])


# ---------------------------------------------------------------------------
# Pronoun regex: "us mein / us ne / us safar / us final / us ko / woh".
# ---------------------------------------------------------------------------

def test_fu15_us_mein_resolves_pacific():
    hist = [{"role": "user",
             "text": "Duniya ka sab se bara samandar kaun sa hai?"},
            {"role": "assistant",
             "text": "Duniya ka sab se bara samandar Pacific Ocean hai."},
            {"role": "user", "text": "woh kitna bara hai?"},
            {"role": "assistant",
             "text": "Pacific Ocean taqreeban 16 crore square "
                     "kilometre par phaila hua hai."}]
    eff = _eff("us mein kaun si machhliyan hoti hain?", hist)
    assert "Pacific Ocean" in eff, eff


def test_lh02_us_ne_resolves_afridi():
    hist = [{"role": "user",
             "text": "Pakistan ke sab se tez century banane wale "
                     "khiladi kaun hain?"},
            {"role": "assistant",
             "text": "Shahid Afridi ne Pakistan ke liye sab se tez "
                     "century banai thi."}]
    eff = _eff("us ne woh century kitni balls par banayi thi?", hist)
    assert "Shahid Afridi" in eff, eff


def test_lh04_us_safar_resolves_journey():
    hist = [{"role": "user",
             "text": "Karachi se Rawalpindi train se jana kaisa "
                     "rehta hai?"},
            {"role": "assistant",
             "text": "Train ka safar araamdeh hota hai, lekin lamba "
                     "hota hai."}]
    eff = _eff("aur us safar mein taqreeban kitna waqt lagta hai?",
               hist)
    assert "Karachi" in eff and "Rawalpindi" in eff, eff


def test_lh05_us_final_resolves_event():
    hist = [{"role": "user",
             "text": "Pakistan ne Cricket World Cup kab jeeta tha?"},
            {"role": "assistant",
             "text": "Pakistan ne 1992 mein World Cup jeeta tha."}]
    eff = _eff("aur us final mein man of the match kaun tha?", hist)
    assert "1992 World Cup" in eff, eff


def test_lh07_us_ko_resolves_bilal_not_mera():
    hist = [{"role": "user",
             "text": "Mera beta Bilal hai, us ki umar 8 saal hai."},
            {"role": "assistant",
             "text": "MashaAllah, Bilal abhi chhota hai, us ki "
                     "parhai kaisi chal rahi hai?"}]
    eff = _eff("us ko ghar par maths mein kya parhana chahiye?", hist)
    assert eff.startswith("Bilal"), eff
    assert "Mera" not in eff


def test_lh06_hunza_gilgit_split():
    hist = [{"role": "user", "text": "Hunza kahan hai?"},
            {"role": "assistant",
             "text": "Hunza Gilgit-Baltistan mein hai, aik bohat "
                     "khoobsurat wadi hai."}]
    eff = _eff("wahan kab jana behtar hai, garmiyon mein ya "
               "sardiyon mein?", hist)
    assert eff.startswith("Hunza"), eff
    assert "Gilgit" not in eff


def test_lh01_wahan_resolves_murree_not_islamabad():
    hist = [{"role": "user", "text": "Murree kahan hai?"},
            {"role": "assistant",
             "text": "Murree Punjab mein hai, Islamabad ke qareeb "
                     "aik mashhoor pahari ilaqa hai."},
            {"role": "user",
             "text": "wahan jaane ka rasta kaisa hai?"},
            {"role": "assistant",
             "text": "Islamabad se Murree tak aik achi si sadak hai, "
                     "safar taqreeban aik se do ghante ka hota hai."}]
    eff = _eff("aur wahan sardiyon mein kya hota hai?", hist)
    assert "Murree" in eff, eff
    assert "Islamabad" not in eff


# ---------------------------------------------------------------------------
# Same-message topic + switch-back pronoun forms.
# ---------------------------------------------------------------------------

def test_ts05_same_message_topic_wins():
    hist = [{"role": "user", "text": "Karachi ke baare mein batao."},
            {"role": "assistant",
             "text": "Karachi Pakistan ka sab se bara sheher aur "
                     "bandargah hai."}]
    eff = _eff("ab Islamabad ke baare mein batao — wahan ka mausam "
               "kaisa hai?", hist)
    assert eff == "Islamabad ka mausam kaisa hai?", eff


def test_switchback_us_ko():
    hist = [{"role": "user",
             "text": "Mere paas aik kutta hai, uska naam Sheru hai."}]
    out = memory_mod.detect_switchback(
        "wapas Sheru ki baat karte hain — us ko subah nashtay mein "
        "kya dena chahiye?", hist)
    assert out == "Sheru ko subah nashtay mein kya dena chahiye?", out


def test_switchback_woh():
    hist = [{"role": "user",
             "text": "Minar-e-Pakistan kahan hai?"}]
    out = memory_mod.detect_switchback(
        "wapas Minar-e-Pakistan ki baat karte hain — woh kab bana "
        "tha?", hist)
    assert out == "Minar-e-Pakistan kab bana tha?", out


# ---------------------------------------------------------------------------
# Taught-word recall + quoted translation word.
# ---------------------------------------------------------------------------

def test_tsb05_recall_taught_word():
    hist = [{"role": "user",
             "text": "Main English seekh raha hoon, mujhe roz aik "
                     "naya lafz batao."},
            {"role": "assistant",
             "text": "Bohat acha! Aaj ka lafz hai 'honest', is ka "
                     "matlab hai 'imaandar'."}]
    out = _run("wapas English ki baat karte hain — kal wala lafz "
               "kya tha?", hist)
    assert "honest" in out["answer"] and "imaandar" in out["answer"], \
        out["answer"]


def test_lh09_quoted_word_wins_over_aur():
    out = _run("aur 'school' ko Urdu mein kya kehte hain?")
    assert "Madrasa" in out["answer"], out["answer"]
    assert "'and'" not in out["answer"]


# ---------------------------------------------------------------------------
# Echo: no echo on a switch turn; at most one echo sentence.
# ---------------------------------------------------------------------------

def test_echo_suppressed_on_switch_turn():
    hist = [{"role": "user", "text": "Biryani ki recipe batao."},
            {"role": "assistant",
             "text": "Biryani ke liye chawal, gosht, dahi aur masale "
                     "chahiye."}]
    out = _run("ab cricket ki baat karte hain — Pakistan ka agla "
               "match kab hai?", hist)
    assert "yaad hai" not in out["answer"], out["answer"]
    assert "biryani" not in out["answer"].lower(), out["answer"]


def test_echo_at_most_one_sentence():
    hist = [{"role": "user",
             "text": "Mera beta Bilal hai, us ki umar 8 saal hai."},
            {"role": "assistant",
             "text": "MashaAllah, Bilal abhi chhota hai, us ki "
                     "parhai kaisi chal rahi hai?"},
            {"role": "user",
             "text": "woh school jata hai aur use maths pasand hai."},
            {"role": "assistant",
             "text": "Bohat acha, maths pasand hona aik achi baat "
                     "hai."}]
    out = _run("us ko ghar par maths mein kya parhana chahiye?", hist)
    assert out["answer"].count("yaad hai") <= 1, out["answer"]
    assert "Bilal" in out["answer"] or "bilal" in out["answer"]
