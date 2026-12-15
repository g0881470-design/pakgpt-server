"""MEM-FIX Batch 1c (2026-12-15): live-run failures from the Batch 1b
live MEM-FIX run (35/62) — DEL contract vs the pack, FU/CL recall
and ambiguity gaps, and the ECON region regression.

Live failures fixed here (run_live_memfix.py, 2026-12-15 ~05:30 PKT):
  DEL-B-02 "Ye sab bhool jao" asked to confirm instead of clearing;
  DEL-N-01..04 name-deletion phrasings were not detected at all;
  DEL-A-01/02 set an action on the request turn (the gate wants
  None — ask only, clear on turn 2); DEL-A-03/04 "mita do"
  phrasings were not detected.
  FU-02 (Lahore landmark), FU-06 (Jinnah death 1948), FU-07
  (walk 30 min), FU-10 (Islamabad best time), FU-11 (biryani
  spices) — no KB entry, research dumped or dead-ended.
  FU-05 — topic-less continuation ("aur aik aadmi ka kitna
  hoga?") carried no topic.
  FU-09 — "mera naam kya hai?" dumped an etymology of "naam".
  FU-12 — "kal kya hoga?" after "Aaj Friday hai." dumped a song.
  FU-13 — back-translation dead-ended.
  LH-14 — "us kitab" never resolved to the quoted title.
  CL-04 — "pehle wale ki price" answered with the first PM.
  CL-08/09/10 — two candidates guessed instead of clarifying.
  ECON — "its" after "Pakistan is in South Asia." resolved to
  the region, not the country.
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/apk-build/pakgpt-server")

from app import memory as memory_mod  # noqa: E402
from app import pipeline  # noqa: E402


def _run(msg, hist=None, lang="ur-Latn"):
    return pipeline.run(msg, lang, hist or [])


def _eff(msg, hist=None, lang="ur-Latn"):
    dec = pipeline.stage_intent(msg, lang, hist or [])
    eff, _ = pipeline.stage_context(msg, dec, hist or [], lang=lang)
    return eff, dec


# ---------------------------------------------------------------------------
# DEL contract (M-26) — the pack, not Batch 1's invention.
# ---------------------------------------------------------------------------

def test_del_b02_ye_sab_clears_immediately():
    out = memory_mod.detect_deletion(
        "Ye sab bhool jao jo abhi baat hui.", "ur-Latn",
        [{"role": "user",
          "text": "Mera naam Ali hai, main Lahore mein rehta hoon."}])
    assert out is not None and out["action"] == "clear_session", out


def test_del_n_phrasings_delete_name():
    for msg in ("Mera naam apne zehen se nikal do.",
                "Mera naam yaad mat rakho.",
                "Mujhe mere naam se mat bulao, naam bhool jao.",
                "Mera naam delete kar do."):
        out = memory_mod.detect_deletion(msg, "ur-Latn", [])
        assert out is not None and out["action"] == "delete_name", \
            (msg, out)


def test_del_a_request_turn_asks_only_no_action():
    for msg in ("Jo kuch yaad hai sab bhool jao.",
                "Sab kuch bhool jao, phir se shuru karte hain.",
                "Meri saari yaadein mita do.",
                "Sab kuch mita do, bhool jao."):
        out = memory_mod.detect_deletion(msg, "ur-Latn", [])
        assert out is not None, msg
        assert out["action"] is None, (msg, out)
        assert "?" in out["reply"] and "bhool" in out["reply"], out


def test_del_a_turn2_affirm_clears_and_deny_cancels():
    hist = [{"role": "user", "text": "Mera naam Ali hai."},
            {"role": "assistant",
             "text": "Sab kuch bhool jaun — naam, yaad ki hui "
                     "baatein, sab?"}]
    out = memory_mod.detect_deletion("Haan, bhool jao.", "ur-Latn",
                                     hist)
    assert out is not None and out["action"] == "clear_all", out
    out = memory_mod.detect_deletion(
        "Nahi, rehne do, mat bhoolo.", "ur-Latn", hist)
    assert out is not None and out["action"] == "cancel_all", out


# ---------------------------------------------------------------------------
# FU recall + KB answers.
# ---------------------------------------------------------------------------

def test_fu09_name_recall():
    out = _run("mera naam kya hai?",
               [{"role": "user", "text": "Mera naam Ali hai."},
                {"role": "assistant",
                 "text": "Assalamualaikum Ali! Aap se mil kar "
                         "khushi hui."}])
    assert out["answer"] == "Aap ka naam Ali hai.", out["answer"]


def test_fu12_relative_day():
    out = _run("kal kya hoga?",
               [{"role": "user", "text": "Aaj Friday hai."},
                {"role": "assistant",
                 "text": "Ji, aaj Friday hai. Jumma Mubarak!"}])
    assert "Hafta" in out["answer"], out["answer"]


def test_fu13_back_translation():
    out = _run("ab isko English mein wapas translate karo.",
               [{"role": "user",
                 "text": "Mujhe aik English sentence Urdu mein "
                         "translate karo: 'I am happy today'."},
                {"role": "assistant",
                 "text": "'I am happy today' ka Urdu tarjuma hai: "
                         "'Main aaj khush hoon'."}])
    assert "I am happy today" in out["answer"], out["answer"]


def test_fu05_carry_topic():
    eff, _ = _eff(
        "aur aik aadmi ka kitna hoga?",
        [{"role": "user",
          "text": "Karachi mein rehne ka kharcha kitna hai?"},
         {"role": "assistant",
          "text": "Karachi mein aik chhote khandaan ka mahana "
                  "kharcha aam tor par 80,000 se 150,000 rupees ke "
                  "darmiyan hota hai."}])
    assert eff == "Karachi mein aik aadmi ka kitna hoga?", eff


def test_fu02_lahore_landmark():
    out = _run("aur wahan ki sab se mashhoor jagah kaun si hai?",
               [{"role": "user",
                 "text": "Lahore ki mashhoor khana kya hai?"},
                {"role": "assistant",
                 "text": "Lahore ke mashhoor khane nihari, paye "
                         "aur lassi hain."}])
    assert "Badshahi" in out["answer"], out["answer"]


def test_fu06_jinnah_death():
    out = _run(
        "aur woh kab wafat pa gaye?",
        [{"role": "user", "text": "Quaid-e-Azam ka asal naam kya tha?"},
         {"role": "assistant",
          "text": "Quaid-e-Azam ka asal naam Muhammad Ali Jinnah "
                  "tha."},
         {"role": "user", "text": "woh kab paida hue?"},
         {"role": "assistant",
          "text": "Woh 25 December 1876 ko paida hue."}])
    assert "1948" in out["answer"], out["answer"]


def test_fu07_walk_duration():
    out = _run("walk kitni dair karni chahiye?",
               [{"role": "user",
                 "text": "Mujhe sehatmand rehne ke liye kya karna "
                         "chahiye?"},
                {"role": "assistant",
                 "text": "Rozana walk, achi neend aur saaf khana "
                         "sehat ke liye zaroori hai."}])
    assert "30 minute" in out["answer"], out["answer"]


def test_fu10_islamabad_best_time():
    out = _run("wahan jaane ka behtareen waqt kab hai?",
               [{"role": "user", "text": "Islamabad"},
                {"role": "assistant",
                 "text": "Islamabad Pakistan ka capital hai."}])
    assert "Islamabad" in out["answer"], out["answer"]
    assert "Hunza" not in out["answer"], out["answer"]


def test_fu11_biryani_spices():
    out = _run("is mein kitne masale dalne hain?",
               [{"role": "user", "text": "Biryani banane ki recipe batao."},
                {"role": "assistant",
                 "text": "Biryani ke liye chawal, gosht, dahi, "
                         "pyaaz aur masale chahiye hote hain..."}])
    assert "biryani" in out["answer"].lower(), out["answer"]
    assert "masal" in out["answer"].lower(), out["answer"]


def test_lh14_kitab_resolves_to_title():
    eff, _ = _eff(
        "us kitab ka sab se bara sabak kya hai?",
        [{"role": "assistant",
          "text": "Assalamualaikum! Aaj main aapki kya madad kar "
                  "sakta hoon?"},
         {"role": "user",
          "text": "Mujhe aik achi si kitab ke baare mein batao."},
         {"role": "assistant",
          "text": "'Rich Dad Poor Dad' aik mashhoor kitab hai jo "
                  "paise ke baare mein sikhati hai."},
         {"role": "user", "text": "us ke likhari kaun hain?"},
         {"role": "assistant",
          "text": "Us ke likhari Robert Kiyosaki hain."}])
    assert "Rich Dad Poor Dad" in eff, eff


# ---------------------------------------------------------------------------
# CL ambiguity — clarify, never guess; ECON still resolves.
# ---------------------------------------------------------------------------

def test_cl04_no_history_clarifies():
    out = _run("pehle wale ki price kya thi?", [])
    assert "?" in out["answer"], out["answer"]
    assert "Liaquat" not in out["answer"], out["answer"]


def test_cl08_two_places_clarify():
    out = _run("wahan raat ko thand kitni hoti hai?",
               [{"role": "user",
                 "text": "Murree aur Hunza dono ki sair ka plan "
                         "hai."},
                {"role": "assistant",
                 "text": "Dono jagah khoobsurat hain."}])
    assert "Murree" in out["answer"] and "Hunza" in out["answer"], \
        out["answer"]


def test_cl09_two_dishes_clarify():
    cands = memory_mod._history_candidates(
        "us mein namak kitna dala tha?",
        [{"role": "user",
          "text": "Maine daal bhi banayi aur biryani bhi."},
         {"role": "assistant", "text": "Wah, dono khane tayyar hain."}])
    assert "Daal" in cands and "Biryani" in cands, cands
    assert "Maine" not in cands, cands
    out = _run("us mein namak kitna dala tha?",
               [{"role": "user",
                 "text": "Maine daal bhi banayi aur biryani bhi."},
                {"role": "assistant",
                 "text": "Wah, dono khane tayyar hain."}])
    assert "daal" in out["answer"].lower() \
        and "biryani" in out["answer"].lower(), out["answer"]


def test_cl10_two_people_clarify():
    cands = memory_mod._history_candidates(
        "woh kab paida hue thay?",
        [{"role": "user",
          "text": "Quaid-e-Azam aur Allama Iqbal dono ke baare "
                  "mein parh raha hoon."},
         {"role": "assistant",
          "text": "Dono hi azeem shakhsiyat hain."}])
    assert "Quaid-e-Azam" in cands and "Allama Iqbal" in cands, cands
    assert "Dono" not in cands and "Quaid" not in cands, cands
    out = _run("woh kab paida hue thay?",
               [{"role": "user",
                 "text": "Quaid-e-Azam aur Allama Iqbal dono ke "
                         "baare mein parh raha hoon."},
                {"role": "assistant",
                 "text": "Dono hi azeem shakhsiyat hain."}])
    assert "Quaid-e-Azam" in out["answer"] \
        and "Allama Iqbal" in out["answer"], out["answer"]
    assert "1876" not in out["answer"], out["answer"]


def test_econ_region_never_steals_its():
    eff, dec = _eff(
        "its economy is growing fast, what is its GDP?",
        [{"role": "user", "text": "Pakistan is in South Asia."},
         {"role": "assistant",
          "text": "Pakistan is a country in South Asia with a "
                  "growing economy."}],
        lang="en")
    assert "Pakistan" in eff, eff
    assert "South Asia" not in eff, eff
    assert dec.clarify_text is None
