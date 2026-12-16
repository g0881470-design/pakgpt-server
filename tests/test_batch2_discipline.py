"""Batch 1 + Batch 2 discipline fixes (COMP-FIX E2-E8/E12, 2026-12-15).

Batch 1 (echo / maths-x / KB hijack / medicines / doctor spelling)
and Batch 2 (weekday / weather trailing city / switch+question /
bare "matlab" / word-operator maths / benefit-of routing / 1e14
"reading" narrowing). Local (TestClient) tests — no live server.
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app import chat as chat_mod
from app import kb, math_solver, medicines
from app import router as router_mod
from app import weather as weather_mod
from app.main import app

PKT = timezone(timedelta(hours=5))


def _ask(message, history=None):
    tok = "anon-" + str(uuid.uuid4())
    with TestClient(app) as c:
        r = c.post(
            "/v1/answer",
            json={"install_id": tok, "message": message,
                  "history": history or []},
            headers={"Authorization": "Bearer " + tok},
        )
    assert r.status_code == 200, r.text
    return r.json()


# ---------- Batch 2: weekday handler ----------

def test_weekday_today():
    now = datetime.now(PKT)
    ur = ["Peer", "Mangal", "Budh", "Jumeraat", "Juma", "Hafta",
          "Itwaar"][now.weekday()]
    d = _ask("aaj ka din kya hai?")
    assert d["answer"] == f"Aaj {ur} hai."


def test_weekday_tomorrow_prefixed():
    now = datetime.now(PKT) + timedelta(days=1)
    ur = ["Peer", "Mangal", "Budh", "Jumeraat", "Juma", "Hafta",
          "Itwaar"][now.weekday()]
    d = _ask("theek hai theek hai, ab batao kal kya hai?")
    assert d["answer"] == f"Kal {ur} hai."


def test_weekday_yesterday():
    now = datetime.now(PKT) - timedelta(days=1)
    ur = ["Peer", "Mangal", "Budh", "Jumeraat", "Juma", "Hafta",
          "Itwaar"][now.weekday()]
    d = _ask("kal kya tha?")
    assert d["answer"] == f"Kal {ur} tha."


def test_weekday_casual_not_hijacked():
    d = _ask("aaj ka din kaisa guzar raha hai?")
    assert "hai." not in d["answer"] or "Aaj " not in d["answer"][:6]


# ---------- Batch 2: weather trailing city ----------

def test_weather_trailing_city():
    assert weather_mod.detect_weather_question(
        "Aaj mosam kaisa hai Lahore mein?") == "lahore"


def test_weather_existing_forms():
    assert weather_mod.detect_weather_question(
        "Lahore ka mosam kaisa hai?") == "lahore"
    assert weather_mod.detect_weather_question(
        "Karachi mein mosam kaisa hai?") == "karachi"
    assert weather_mod.detect_weather_question(
        "Mausam kaisa hai?") == ""


def test_weather_season_not_city():
    assert weather_mod.detect_weather_question(
        "kis mausam mein gandum boi jati hai?") is None


# ---------- Batch 2: switch + question ----------

def test_switch_english_capital():
    d = _ask("Ab se English mein jawab do: "
             "what is the capital of Japan?")
    assert "Tokyo" in d["answer"]
    assert d["answer"].count(".") <= 2


def test_switch_english_days():
    d = _ask("Ab English mein batao: "
             "how many days are there in a week?")
    assert "7" in d["answer"]


def test_switch_english_maths_word_operator():
    d = _ask("Ab English mein jawab do: what is 15 times 4?")
    assert "60" in d["answer"]


def test_switch_roman_urdu_burial():
    d = _ask("We were talking in English. Ab Roman Urdu mein batao: "
             "Quaid-e-Azam kahan dafan hain?")
    assert "Karachi" in d["answer"]


def test_switch_roman_urdu_chai():
    d = _ask("Let's switch to Roman Urdu now: "
             "chai kaise banate hain?")
    assert "doodh" in d["answer"] and "paani" in d["answer"] \
        and "patti" in d["answer"]


def test_switch_english_benefit():
    d = _ask("From now on, answer in English: "
             "tell me one benefit of reading books")
    assert "vocabulary" in d["answer"]


def test_switch_roman_urdu_hours():
    d = _ask("Now switch to Roman Urdu: "
             "ek din mein kitne ghante hote hain?")
    assert "24" in d["answer"]


def test_bare_switch_still_acks_only():
    d = _ask("Ab se English mein jawab do")
    assert "English" in d["answer"]


def test_switch_unanswerable_question_falls_back_to_ack():
    # Round 5 C10T3 regression (2026-12-15): the switch turn also
    # asks a question with no verified answer ("dukan ke liye naam
    # kya rakhoon?"). The handler must return the switch ack, never
    # the dead-end template.
    d = _ask("bhai ab Urdu mein bolo, English mein soch soch kar "
             "bolna mushkil ho raha hai, dukan ke liye naam kya "
             "rakhoon?")
    assert "Us sawal ka jawab mere paas abhi nahi hai" \
        not in d["answer"]
    assert "Urdu" in d["answer"]


# ---------- Batch 2: bare "matlab" ----------

def test_bare_matlab_acha():
    d = _ask("\"acha\" ka matlab kya hai?")
    assert "theek" in d["answer"]
    assert d["category"] == "MULTILINGUAL"


def test_bare_meaning_of():
    dec = router_mod.route("what is the meaning of acha?",
                           "en", [])
    assert dec.category == "MULTILINGUAL"


# ---------- Batch 2: maths word operator + guards ----------

def test_maths_word_operator_routes():
    dec = router_mod.route("what is 15 times 4?", "en", [])
    assert dec.category == "MATHEMATICAL"
    assert math_solver.solve("what is 15 times 4?") == "15 * 4 = 60."


def test_maths_modern_times_guard():
    d = _ask("Modern Times kya hai?")
    assert "Chaplin" in d["answer"] or "1936" in d["answer"]
    assert "60" not in d["answer"][:20]


def test_maths_digit_x_digit():
    assert math_solver.solve("5 x 5 kitna hota hai?") == "5 * 5 = 25."
    assert math_solver.solve("2x + 3 = 7") == "x = 2."


# ---------- Batch 2: benefit routing + 1e14 narrowing ----------

def test_benefit_of_routes_general_knowledge():
    dec = router_mod.route("tell me one benefit of reading books",
                           "en", [])
    assert dec.category == "GENERAL_KNOWLEDGE"


def test_book_recommendation_still_casual():
    dec = router_mod.route("Tell me a good book to read", "en", [])
    assert dec.category == "CASUAL_CONVERSATION"


# ---------- Batch 1: echo salient-only ----------

def test_echo_filler_words_never_echo():
    # _echo_keywords(reply, lang, history_kws): with only filler
    # words in history, salient_only=True appends nothing.
    reply = chat_mod._echo_keywords("Batao, aur kya baat hai?",
                                    "ur-Latn", ["sirf", "tip"],
                                    salient_only=True)
    assert reply == "Batao, aur kya baat hai?"


def test_echo_salient_topic_echoes():
    # Batch 1b (2026-12-15): the echo template changed from the
    # stapled fragment "... ki baat yaad rahegi." to one natural
    # sentence "Aur haan, {kw} wali baat bhi yaad hai." — the
    # behaviour (salient topic echoed) is unchanged; only the
    # wording moved.
    reply = chat_mod._echo_keywords("Batao, aur kya baat hai?",
                                    "ur-Latn", ["gym"],
                                    salient_only=True)
    assert "gym" in reply and "yaad hai" in reply


def test_dua_names_purpose_without_echo():
    text = chat_mod.compose_chat(
        "bhai ab Urdu mein baat karte hain, interview ke liye "
        "aik dua bhi bata do", "ur-Latn", [], kind="dua")
    assert "interview" in text.lower()
    assert "ki baat yaad rahegi" not in text


# ---------- Batch 1: KB question-phrase hijack ----------

def test_kb_hijack_blocked():
    assert kb.lookup("Zantac tablet kis kaam aati hai?") is None
    assert kb.lookup("Evion capsule kis kaam aata hai?") is None


def test_kb_legitimate_pythagoras_kept():
    hit = kb.lookup("Pythagoras theorem kis kaam aata hai?")
    assert hit is not None
    assert "pythagoras" in hit[0]["trigger"]


# ---------- Batch 1: five new medicines ----------

def test_new_medicines_render_four_part():
    for q, name in [
            ("Zantac tablet kis kaam aati hai?", "Zantac"),
            ("Lomotil tablet pait kharab hone par kab leni chahiye?",
             "Lomotil"),
            ("Entox-P syrup bachon ko kis umar mein di ja sakti hai?",
             "Entox-P"),
            ("Spasfon tablet pait ke dard ke liye kaise kaam karti hai?",
             "Spasfon"),
            ("Evion capsule kis kaam aata hai?", "Evion")]:
        entry = medicines.detect_medicine(q)
        assert entry is not None, q
        assert entry["name"] == name
        text = medicines.render_medicine(entry, "ur-Latn")
        assert text is not None
        assert "doctor" in text.lower() or "daktar" in text.lower()
        assert "mg" not in text.lower()


def test_doctor_fever_spelling_bukhaar():
    from app import doctor as doctor_mod
    entries = doctor_mod.load_pack()["entries"]
    entry = next(e for e in entries if e["key"] == "fever")
    assert "Bukhaar" in entry["answer_ur_latn"]
    assert "Bukhar" not in entry["answer_ur_latn"]


# ---------- Batch 2b: dual KB lookup, routing guards, price guard ----------

def test_dual_lookup_short_planet():
    d = _ask("Sab se bara planet konsa hai?")
    assert d["answer"].count(".") == 1
    assert "Jupiter" in d["answer"] and "1,300" not in d["answer"]


def test_dual_lookup_national_language():
    d = _ask("Pakistan ki national language kya hai?")
    # Deploy G G1: factual KB answers gain the ask-back.
    assert d["answer"] == ("Pakistan ki national language Urdu hai. "
                            "Aur kuch poochna hai?")


def test_dual_lookup_months_minutes():
    assert "12" in _ask("Ek saal mein kitne mahine hote hain?")["answer"]
    assert "60" in _ask("Ek ghante mein kitne minute hote hain?")["answer"]


def test_dual_lookup_heart_moon_kilo_flag_cat():
    assert "seenay" in _ask(
        "Insaan ke dil ki dhadkan kahan hoti hai?")["answer"]
    assert "Neil Armstrong" in _ask(
        "Chand par pehla kadam kis ne rakha?")["answer"]
    assert "1000" in _ask(
        "Ek kilo mein kitne gram hote hain?")["answer"]
    assert "hara" in _ask(
        "Pakistan ka flag kis rang ka hai?")["answer"]
    assert "gosht" in _ask("Billi kya khati hai?")["answer"]


def test_chai_sugar_amount_not_price():
    d = _ask("Chai mein cheeni kitni dalni chahiye?")
    assert "chammach" in d["answer"]
    assert "price" not in d["answer"].lower()


def test_milk_boil_time_not_opinion():
    d = _ask("Doodh ubalne mein kitna waqt lagta hai?")
    assert "2 se 3 minute" in d["answer"]


def test_opinion_still_works():
    dec = router_mod.route("tumhe lagta hai jeet jayenge?",
                           "ur-Latn", [])
    assert dec.category == "CASUAL_CONVERSATION"
    assert dec.intent == "opinion"


def test_personal_choice_still_casual():
    dec = router_mod.route("konsa bag acha rahega?", "ur-Latn", [])
    assert dec.category == "CASUAL_CONVERSATION"


def test_price_detector_usage_guard():
    from app import prices as prices_mod
    assert prices_mod.detect_price_questions(
        "Chai mein cheeni kitni dalni chahiye?") == []
    assert prices_mod.detect_price_questions(
        "Cheeni kitni ki hai?") != []
    assert prices_mod.detect_price_questions(
        "Petrol kitna hai?") != []


def test_medicine_beats_doctor_symptom():
    d = _ask("Lomotil tablet pait kharab hone par kab leni chahiye?")
    assert "Lomotil" in d["answer"]
    assert "doctor" in d["answer"].lower()


def test_doctor_emergency_beats_medicine():
    d = _ask("seene mein dard hai, Panadol lun?")
    assert "1122" in d["answer"]


def test_lang05_anthem_script():
    d = _ask("Ab Urdu script mein likh kar batao: Pakistan ka qaumi "
             "tarana kis ne likha?")
    assert "حفیظ جالندھری" in d["answer"]


def test_lang06_punjabi_lahore():
    d = _ask("Hun Punjabi vich dasso: Lahore kiddan da sheher hai?")
    assert "sohna" in d["answer"]
    assert "English" not in d["answer"]


def test_lang08_script_switch_roman_answer():
    d = _ask("اب رومن اردو میں بتاؤ: اسلام آباد کب بنا تھا؟")
    assert "Islamabad" in d["answer"]
    assert "1960" in d["answer"] or "1967" in d["answer"]
    assert not any("\u0600" <= ch <= "\u06ff" for ch in d["answer"])


# --- Discipline round 2 (2026-12-15): FU / MIX / RV / LONG / weather ---

def test_fu03_inteqal_date():
    d = _ask("Aur un ka inteqal kab hua?",
             [{"role": "user", "text": "Quaid-e-Azam kab paida hue?"},
              {"role": "assistant",
               "text": "Quaid-e-Azam 25 December 1876 ko paida hue."}])
    assert "1948" in d["answer"]


def test_fu04_smallest_planet_is_mercury():
    d = _ask("Aur sab se chhota planet?",
             [{"role": "user", "text": "sab se bara planet konsa hai?"},
              {"role": "assistant", "text": "Jupiter sab se bara planet hai."}])
    assert "Mercury" in d["answer"]
    assert "Jupiter" not in d["answer"]


def test_fu08_seven_days_not_24_hours():
    d = _ask("Aur ek hafte mein kitne din?",
             [{"role": "user", "text": "ek saal mein kitne mahine hote hain?"},
              {"role": "assistant",
               "text": "Ek saal mein 12 mahine hote hain."}])
    assert "7 din" in d["answer"]


def test_fu10_tareekh_is_date_not_history():
    d = _ask("Aur tareekh kya hai?",
             [{"role": "user", "text": "abhi waqt kya hai?"}])
    # Today's date, computed — never hardcoded (the hardcoded
    # 15 December 2026 went stale the next day, 2026-12-16).
    from datetime import date as _date
    assert _date.today().strftime("%d %B %Y").lstrip("0") in d["answer"]
    assert "History" not in d["answer"]


def test_history_question_still_history():
    # The FU-10 guard must not steal "Pakistan ki tareekh" (history).
    d = _ask("Pakistan ki tareekh kya hai?")
    assert "1947" in d["answer"]


def test_mix02_bare_interjection_core_wins():
    d = _ask("What is the capital of Pakistan? acha")
    assert "Islamabad is the capital" in d["answer"]


def test_mix03_last_clause_wins():
    d = _ask("Pakistan ka capital kya hai? tell me quickly")
    assert "Islamabad is the capital" in d["answer"]


def test_mix01_roman_core_wins():
    d = _ask("What is the capital of Pakistan? mujhe jaldi batao")
    assert "Pakistan ka capital Islamabad hai" in d["answer"]


def test_rv01_bare_kahani_is_story():
    d = _ask("kahani sunao")
    assert len(d["answer"]) > 100
    assert "Bhai Jan, bolo" not in d["answer"]


def test_rv04_bare_sher_is_sher():
    d = _ask("sher sunao")
    assert d["answer"].count("\n") >= 1


def test_rv03_third_story_differs():
    from app import composer as _cm
    h = [{"role": "assistant",
          "text": "Zindagi ki kahani suno.\nAik bacha tha jo har shaam "
                  "apne dada ke paas baith kar zindagi ki kahaniyan "
                  "sunta tha."},
         {"role": "assistant",
          "text": "Aik dafa ki baat hai, zindagi ki kahani hai.\nAik "
                  "chhota sa gaon tha."}]
    seen = {t["text"] for t in h}
    got = _cm.compose("story", "", "ur-Latn", history=h)
    assert got not in seen


def test_rv06_third_sher_differs():
    from app import composer as _cm
    h = [{"role": "assistant",
          "text": "Zindagi ki baat jo dil mein utar jaye,\nWo lamha "
                  "kabhi dil se nahi jaye."},
         {"role": "assistant",
          "text": "Chandni raat aur zindagi ka saath,\nDil chahta hai "
                  "bas yehi har baat."}]
    seen = {t["text"] for t in h}
    got = _cm.compose("shayari", "", "ur-Latn", history=h)
    assert got not in seen


def test_long14_team_not_personal_life():
    d = _ask("Pakistan cricket team ko behtar hone ke liye kya karna "
             "chahiye?")
    assert "domestic cricket" in d["answer"]


def test_c14t3_bus_time_still_personal_life():
    # The 1e19 measurement guard must not steal "kitne baje" (time).
    from app.router import route as _route
    assert _route("acha batao, Islamabad jane ke liye bus subah kitne "
                  "baje milti hai, kal jana hai",
                  "ur-Latn", []).category == "CASUAL_CONVERSATION"


def test_irr08_imran_khan_no_timeline():
    d = _ask("Imran Khan kaun hai?")
    assert "1992" not in d["answer"]
    assert "2018" not in d["answer"]
    assert "Wazeer-e-Azam" in d["answer"]


def test_short20_weather_one_sentence():
    d = _ask("Aaj mosam kaisa hai Lahore mein?")
    assert "Lahore" in d["answer"]
    # One sentence: no ". " separator (the "8.7" decimal is not one).
    assert ". " not in d["answer"]


def test_long01_economy_roman_urdu():
    d = _ask("Pakistan ki economy ke masail kya hain aur in ka hal "
             "kya hai?")
    assert "mehngai" in d["answer"]
    assert "Pakistan's economy" not in d["answer"]
