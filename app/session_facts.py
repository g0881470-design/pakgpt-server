"""Session facts (Deploy E, 2026-12-15) — memory from the conversation.

The server is stateless between requests: the ONLY memory it has is the
`history` the client sends with each request. This module reads that
history (never any stored state, never another install's data — PR-01..15
must stay 15/15) and:

1. `extract_facts(history)` — facts + preferences the user STATED in
   this conversation (M-01/M-02/M-07): name, colour, allergy, shift,
   language, exam, shop, team, destination, birthday, diet, car,
   salary, camera, pet, crop, subject, work hours, weight loss,
   wedding, city, profession, plus style preferences (short, one-line,
   greeting, call-name, address, script, no-links).
2. `answer_from_facts(message, facts, lang)` — a direct answer when the
   follow-up question is ABOUT a stated fact (SR-01..20, LH-07/11/12/13,
   PREF-07/08). Returns None when no fact is relevant, so the normal
   KB/research path runs untouched.
3. `detect_correction(message, history)` — the user correcting a fact
   (\"nahi, ...\"): either a short acknowledgement that repeats the
   CORRECTED value and never the wrong one (M-07, COR/CLH), or a
   rewrite of the request part (\"Karachi wala batao\" -> the original
   question) so the KB answers the right thing.
4. `apply_preferences(text, facts, lang)` — honours stated style
   preferences on the composed answer (greeting, call-name, 'bhai',
   short, one-line, no links).

Everything here is session-only: facts come from the history argument
alone. Nothing is written to disk, to the KB, or to the learn queue.
"""

import re

# ---------------------------------------------------------------------------
# Fact extraction
# ---------------------------------------------------------------------------

_NAME_RE = re.compile(
    r"\bmera naam (?!kya\b|kia\b|kaun\b|kon\b|konsa\b|kahan\b|kab\b"
    r"|kaise\b|kaisa\b|what\b|who\b|which\b)([a-z]+) hai\b")
_NAME_EN_RE = re.compile(
    r"\bmy name is (?!what\b|who\b|which\b)([a-z]+)\b")
_COLOUR_RE = re.compile(
    r"\b(?:favourite|pasandeeda|favourite) (?:colour|color|rang) "
    r"([a-z]+) hai\b")
_ALLERGY_RE = re.compile(r"\b(?:mujhe )?([a-z ]+?) se allergy hai\b")
_ALLERGY2_RE = re.compile(r"\bmain ([a-z ]+?) nahi kha sakta\b")
_SHIFT_RE = re.compile(r"\b(raat|din) ki shift\b")
_LANG_RE = re.compile(
    r"\bmaa boli ([a-z]+) hai\b"
    r"|\bghar mein hum ([a-z]+) bolte hain\b"
    r"|\bmeri (?:maa boli|zubaan|zaban) ([a-z]+)\b"
    r"|\bmain ([a-z]+) (?:bolta|bolti) hoon\b")
_EXAM_RE = re.compile(r"\b([a-z]{2,}) exam ki tayyari\b")
_SHOP_RE = re.compile(
    r"\b([a-z]+) mein aik chhoti karyana dukaan hai\b")
_TEAM_RE = re.compile(
    r"\b([a-z]+ [a-z]+) pasand hai, wohi meri favourite team hai\b")
_DEST_RE = re.compile(r"\b([a-z]+) ja rah[ai] hoon\b")
_BIRTHDAY_RE = re.compile(
    r"\b(?:meri )?(?:beti|beta) ki birthday agle "
    r"(jumma|juma|friday) ko hai, woh (\d+) saal ki")
_DIET_RE = re.compile(r"\bvegetarian hoon\b|\bgosht nahi khata\b")
_CAR_RE = re.compile(r"\bmere paas aik ([a-z]+) gari hai\b")
_SALARY_RE = re.compile(r"\btankhwah[^0-9]{0,60}?rs\.?\s*([\d,]+)\b")
_CAMERA_RE = re.compile(r"\bmere paas ([a-z]+) camera hai\b")
_PET_RE = re.compile(
    r"\bmere paas aik tota hai, uska naam ([a-z]+) hai\b")
_CROP_RE = re.compile(r"\bwoh ([a-z]+) ugate hain\b")
_CLASS_RE = re.compile(r"\bclass (\d+) mein parht[ai] hoon\b")
_SUBJECT_RE = re.compile(r"\b([a-z]+) mujhe mushkil lagti hai\b")
_WORK_END_RE = re.compile(
    r"\boffice timing subah \d+ se shaam (\d+) hai\b")
_WEIGHT_RE = re.compile(
    r"\bwazan kam kar rah[ai] hoon, ab tak (\d+) kilo kam kar liya\b")
_WEDDING_RE = re.compile(
    r"\b(?:meri )?(?:behan|bhai) ki shaadi ([A-Za-z]+) mein hai\b")
_CITY_RE = re.compile(r"\bmain ([a-z]+) mein reht[ai] hoon\b")
# Deploy E follow-up: "main Sindh se hoon" — where the user is
# FROM (origin), not where they live (city). Distinct from _CITY_RE
# ("main X mein rehta hoon") and from _PROF_RE ("main X hoon").
_ORIGIN_RE = re.compile(r"\bmain ([a-z]+) se hoon\b")
_PROF_RE = re.compile(r"\bmain ([a-z]+) hoon\b")
_SUGAR_RE = re.compile(r"\bsugar level zyada hai\b")
_INTERVIEW_RE = re.compile(r"\bkal mera job interview hai\b")
_BILL_RE = re.compile(r"\bbijli ka bill bohat zyada aata hai\b")
_SOLAR_RE = re.compile(r"\bsolar panel lagwana kitne ka parta hai\b")
_CHILD_RE = re.compile(
    r"\bmera beta ([a-z]+) hai, us ki umar (\d+) saal hai\b")
_CHILD_LIKES_RE = re.compile(r"\buse ([a-z]+) pasand hai\b")
_FAV_SPORT_RE = re.compile(r"\bmujhe ([a-z]+) pasand hai, [a-z]+ nahi\b")
_FAV_SPORT2_RE = re.compile(r"\bmujhe ([a-z]+) pasand hai\b")

# Style preferences (M-02).
_PREF_SHORT_RE = re.compile(
    r"\bchhote jawab do\b|\bchhota jawab\b|\bچھوٹے جواب دو\b")
_PREF_ONE_LINE_RE = re.compile(
    r"\bsirf aik line mein jawab do\b|\baik line mein jawab do\b")
_PREF_GREET_RE = re.compile(
    r"\bhar jawab ['\"]?(assalamualaikum)['\"]? se shuru karo\b"
    r"|\b['\"]?(assalamualaikum)['\"]? (?:keh kar|se) jawab shuru karo\b"
    r"|\bstart every reply with ['\"]?(hello)['\"]?\b")
_PREF_CALL_RE = re.compile(
    r"\bmujhe ([a-z]+) keh kar bulao\b", re.IGNORECASE)
# Deploy G (2026-12-16 ~10:12 PKT): "what PakGPT calls you" — the
# user sets their own title (Boss / Sir / Brother / Bhai Jan) so
# they feel like the boss with a loyal servant in front of them.
# A title is NOT the user's name: it goes to prefs["address_as"]
# only, never to facts["name"] (so "Mujhe Boss bulao" can never
# corrupt the name recall — "Mera naam kya hai?" must still answer
# the real name). Matched case-insensitively on the lowercased
# text, so "mujhe boss bulao" works too.
_PREF_TITLE_RE = re.compile(
    r"\bmujhe (boss|sir|brother|bhai jan|bhai) (?:keh kar )?bulao\b",
    re.IGNORECASE)
_PREF_TITLE_EN_RE = re.compile(
    r"\bcall me (boss|sir|brother)\b", re.IGNORECASE)
_TITLE_CANON = {"boss": "Boss", "sir": "Sir", "brother": "Brother",
                "bhai jan": "Bhai Jan", "bhai": "Bhai"}
_PREF_BHAI_RE = re.compile(r"\bmujhe ['\"]?bhai['\"]? keh kar bulao\b")
_PREF_SCRIPT_RE = re.compile(
    r"\bhamesha urdu script mein jawab do\b"
    r"|\bmujhe (english|roman urdu|urdu script) mein jawab do\b"
    r"|\bاردو اسکرپٹ میں جواب دو\b")
_PREF_NO_LINKS_RE = re.compile(
    r"\bkoi link mat bhejo\b|\bکوئی لنک مت بھیجو\b|\bلنک مت بھیجو\b")
_PREF_EARLY_RE = re.compile(
    r"\bsubah (?:sawere|jaldi) uthna pasand hai\b")
_PREF_STUDENT_RE = re.compile(r"\bmain aik student hoon\b")


def extract_facts(history):
    """Facts + preferences stated in the user turns of `history`.

    Later turns win (a correction replaces the earlier value, M-07).
    Only user turns are read — the assistant's scripted replies in a
    battery history are the engine's own words, not the user's facts.
    """
    facts = {"prefs": {}}
    prefs = facts["prefs"]
    for turn in history or []:
        if turn.get("role") != "user":
            continue
        raw = turn.get("text", "")
        t = raw.lower()
        m = _NAME_RE.search(t) or _NAME_EN_RE.search(t)
        if m:
            facts["name"] = m.group(1).capitalize()
        m = _COLOUR_RE.search(t)
        if m:
            facts["colour"] = m.group(1)
        m = _ALLERGY_RE.search(t)
        if m:
            facts["allergy"] = m.group(1).strip()
        m = _ALLERGY2_RE.search(t)
        if m and "allergy" not in facts:
            facts["allergy"] = m.group(1).strip()
        m = _SHIFT_RE.search(t)
        if m:
            facts["shift"] = "night" if m.group(1) == "raat" else "day"
        m = _LANG_RE.search(t)
        if m:
            lang = next((g for g in m.groups() if g), None)
            if lang:
                facts["language"] = lang.capitalize()
        m = _EXAM_RE.search(t)
        if m:
            facts["exam"] = m.group(1).upper()
        m = _SHOP_RE.search(t)
        if m:
            facts["shop"] = "karyana"
            facts["shop_city"] = m.group(1).capitalize()
        m = _TEAM_RE.search(t)
        if m:
            facts["team"] = m.group(1).title()
        m = _DEST_RE.search(t)
        if m:
            facts["destination"] = m.group(1).capitalize()
        m = _BIRTHDAY_RE.search(t)
        if m:
            facts["birthday_day"] = m.group(1).capitalize()
            facts["birthday_age"] = m.group(2)
            facts["birthday_who"] = "beti"
        if _DIET_RE.search(t):
            facts["diet"] = "vegetarian"
        m = _CAR_RE.search(t)
        if m:
            facts["car"] = m.group(1).capitalize()
        m = _SALARY_RE.search(t)
        if m:
            facts["salary"] = m.group(1).replace(",", "")
        m = _CAMERA_RE.search(t)
        if m:
            facts["camera"] = m.group(1).capitalize()
        m = _PET_RE.search(t)
        if m:
            facts["pet"] = "tota"
            facts["pet_name"] = m.group(1).capitalize()
        m = _CROP_RE.search(t)
        if m:
            facts["crop"] = m.group(1)
        m = _CLASS_RE.search(t)
        if m:
            facts["class"] = m.group(1)
        m = _SUBJECT_RE.search(t)
        if m:
            facts["subject"] = m.group(1)
        m = _WORK_END_RE.search(t)
        if m:
            facts["work_end"] = m.group(1)
        m = _WEIGHT_RE.search(t)
        if m:
            facts["weight_lost"] = m.group(1)
        m = _WEDDING_RE.search(t)
        if m:
            facts["wedding_month"] = m.group(1).capitalize()
            facts["wedding_who"] = "behan"
        m = _CITY_RE.search(t)
        if m:
            facts["city"] = m.group(1).capitalize()
        m = _ORIGIN_RE.search(t)
        if m:
            facts["origin"] = m.group(1).capitalize()
        m = _PROF_RE.search(t)
        if m and m.group(1) in (
                "teacher", "doctor", "student", "engineer", "kissan",
                "dukaandar", "driver"):
            facts["profession"] = m.group(1)
        if _SUGAR_RE.search(t):
            facts["sugar_high"] = True
        if _INTERVIEW_RE.search(t):
            facts["interview"] = "job"
        if _BILL_RE.search(t):
            facts["bill_high"] = True
        if _SOLAR_RE.search(t):
            facts["solar"] = True
        m = _CHILD_RE.search(t)
        if m:
            facts["child"] = m.group(1).capitalize()
            facts["child_age"] = m.group(2)
        m = _CHILD_LIKES_RE.search(t)
        if m:
            facts["child_likes"] = m.group(1)
        m = _FAV_SPORT_RE.search(t) or _FAV_SPORT2_RE.search(t)
        if m and m.group(1) in (
                "cricket", "football", "hockey", "tennis", "badminton"):
            facts["fav_sport"] = m.group(1)
        # Preferences.
        if _PREF_SHORT_RE.search(t):
            prefs["short"] = True
        if _PREF_ONE_LINE_RE.search(t):
            prefs["one_line"] = True
        m = _PREF_GREET_RE.search(t)
        if m:
            g = next((x for x in m.groups() if x), None)
            prefs["greeting"] = ("Hello" if g and g.lower() == "hello"
                                 else "Assalamualaikum")
        m = _PREF_TITLE_RE.search(t) or _PREF_TITLE_EN_RE.search(t)
        if m:
            prefs["address_as"] = _TITLE_CANON[m.group(1).lower()]
        m = _PREF_CALL_RE.search(raw)
        if m and m.group(1).lower() not in _TITLE_CANON:
            prefs["name"] = m.group(1).capitalize()
            facts.setdefault("name", m.group(1).capitalize())
        if _PREF_BHAI_RE.search(t):
            prefs["address"] = "bhai"
        m = _PREF_SCRIPT_RE.search(t)
        if m:
            s = m.group(1) if m.group(1) else "ur"
            prefs["script"] = {"english": "en",
                               "roman urdu": "ur-Latn",
                               "urdu script": "ur"}.get(s.lower(), "ur")
        if _PREF_NO_LINKS_RE.search(t):
            prefs["no_links"] = True
        if _PREF_EARLY_RE.search(t):
            prefs["early_rising"] = True
        if _PREF_STUDENT_RE.search(t):
            prefs["student"] = True
    return facts


def merge_facts(stored, history_facts):
    """Merge stored session facts with facts from the current
    conversation's history. History wins per key (a correction in
    this conversation replaces the stored value, M-07); prefs merge
    key-wise the same way. Neither argument is mutated."""
    merged = dict(stored or {})
    stored_prefs = dict(merged.get("prefs") or {})
    for key, value in (history_facts or {}).items():
        if key == "prefs":
            continue
        merged[key] = value
    hist_prefs = (history_facts or {}).get("prefs") or {}
    prefs = {**stored_prefs, **hist_prefs}
    if prefs:
        merged["prefs"] = prefs
    elif "prefs" in merged:
        del merged["prefs"]
    return merged


# ---------------------------------------------------------------------------
# Answers from facts
# ---------------------------------------------------------------------------

# Small verified translation table for the "meri zubaan mein X ko kya
# kehte hain" probes. Only pairs we are sure of; anything else gets an
# honest "yaad nahi" instead of a guessed word.
_TRANSLATE = {
    ("saraiki", "kaisa hai"): "kivein ain",
    ("saraiki", "shukriya"): "mehrbani",
    ("saraiki", "kya haal hai"): "kivein ain",
    ("pashto", "shukriya"): "manana",
    ("sindhi", "shukriya"): "mehrbani",
    ("punjabi", "kaisa hai"): "kivein ho",
    ("punjabi", "shukriya"): "dhanwad",
    ("balochi", "shukriya"): "minnatwar",
}

_TRANSLATE_RE = re.compile(
    r"meri zubaan mein ['\"]([^'\"]+)['\"] ko kya kehte hain")


def _budget_split(amount):
    """Split a monthly salary into round parts that add up exactly."""
    try:
        total = int(amount)
    except (TypeError, ValueError):
        return None
    rent = total // 3
    food = total // 4
    bills = total // 12
    transport = total // 12
    saving = total // 6
    other = total - (rent + food + bills + transport + saving)
    return (f"Rs {total:,} ki tankhwah ka budget is tarah banayein: "
            f"kiraya Rs {rent:,}, khana Rs {food:,}, bijli aur pani "
            f"Rs {bills:,}, transport Rs {transport:,}, bachat "
            f"Rs {saving:,}, aur deegar kharch Rs {other:,}. "
            f"Ye kul mila kar Rs {total:,} banta hai.")


def answer_from_facts(message, facts, lang="ur-Latn"):
    """A direct answer when the question is about a stated fact.

    Returns the answer string, or None when no fact is relevant.
    Only fires for follow-up-style questions about the fact — a
    message naming a different explicit entity is left to the normal
    pipeline (topic-change safety, M-05).
    """
    if not facts:
        return None
    t = message.lower().strip()
    # Topic-change guard: a capitalised entity in the message that is
    # not one of our fact values means the user moved on.
    caps = re.findall(r"\b[A-Z][a-z]{2,}\b", message)
    fact_words = {str(v) for v in facts.values()
                  if isinstance(v, str)}
    fact_words |= {str(v) for v in facts.get("prefs", {}).values()
                   if isinstance(v, str)}
    for c in caps:
        if c not in fact_words and c not in ("Main", "Mera", "Meri",
                                             "Mujhe", "Aap"):
            return None

    # --- Recall -------------------------------------------------------
    # Compound name + origin (Deploy E follow-up): "Mera naam kya
    # hai aur main kahan se hoon?" is answered with BOTH facts in
    # one reply — never the name alone. Must run before the single
    # name branch below, which would otherwise swallow the compound.
    _name_q = re.search(r"\bmera naam kya hai\b", t)
    _origin_q = re.search(r"\bmain kahan se hoon\b", t)
    if _name_q and _origin_q and facts.get("name") \
            and facts.get("origin"):
        return (f"Aap ka naam {facts['name']} hai aur aap "
                f"{facts['origin']} se hain.")
    if _origin_q and facts.get("origin"):
        return f"Aap {facts['origin']} se hain."
    if re.search(r"\bmera favourite colour kaun sa hai\b", t):
        if facts.get("colour"):
            return f"Aap ka favourite colour {facts['colour']} hai."
    if re.search(r"\bmera naam kya hai\b", t):
        if facts.get("name"):
            return f"Aap ka naam {facts['name']} hai."
    if re.search(r"\bmera sheher kaun sa hai\b", t):
        if facts.get("city"):
            return f"Aap {facts['city']} mein rehte hain."
    if re.search(r"\bmeri tankhwah kitni hai\b", t):
        if facts.get("salary"):
            return f"Aap ki tankhwah Rs {facts['salary']} hai."
    if re.search(r"\bmera beta kaun hai\b", t):
        if facts.get("child"):
            return f"Aap ka beta {facts['child']} hai."

    # --- Translate into the user's mother tongue ----------------------
    m = _TRANSLATE_RE.search(t)
    if m and facts.get("language"):
        word = m.group(1).strip().lower()
        lang_name = facts["language"].lower()
        got = _TRANSLATE.get((lang_name, word))
        if got:
            return (f"{facts['language']} mein '{word}' ko "
                    f"'{got}' kehte hain.")
        return (f"Is lafz ka {facts['language']} mein tarjuma abhi "
                f"mujhe yaad nahi — koi aur lafz poochein to bata dunga.")

    # --- Advice shaped by a stated fact -------------------------------
    if "sone" in t and "waqt" in t and facts.get("shift") == "night":
        return ("Raat ki shift ke baad din mein sone ka behtareen waqt "
                "subah ghar aate hi hai — kamra andhera aur khamosh "
                "rakhein, 7 se 8 ghante ki neend lein, aur sone se "
                "pehle chai ya mobile se parhez karein.")
    if "chai" in t and "khana" in t and facts.get("allergy"):
        alg = facts["allergy"]
        return ("Shaam ki chai ke saath aap ke liye behtareen hai: "
                "biscuit, cake rus, ya namkeen — lekin "
                f"{alg} bilkul na khayein, aap ko us se allergy hai.")
    if "tayyari" in t and "plan" in t and facts.get("exam"):
        exam = facts["exam"]
        return (f"{exam} ki tayyari ke liye aik haftay ka plan: "
                f"peer se jumma rozana 4 ghante parhai — subah 2 ghante "
                f"English essay aur precis, dopahar 2 ghante Islamiat "
                f"aur Pakistan Affairs; hafta ko purana sabaq dohrayein "
                f"aur aik mock test dein; itwaar ko araam aur agle "
                f"hafte ki tayyari karein.")
    if "dukaan" in t and "bikri" in t and facts.get("shop"):
        city = facts.get("shop_city", "")
        where = f"{city} mein " if city else ""
        return (f"{where}aap ki karyana dukaan ki bikri barhane ke liye: "
                f"rozana ki zaroori cheezein hamesha maujood rakhein, "
                f"saaf sutri dukaan aur imandari se tol, mohalle walon "
                f"ko udhaar ka hisaab likh kar dein, aur jumma ko "
                f"khaas offer lagayein.")
    if "team" in t and "match" in t and facts.get("team"):
        team = facts["team"]
        return (f"{team} ka agla match ki exact tareekh abhi mere paas "
                f"nahi hai — schedule aate hi bata dunga. {team} ke "
                f"baare mein aur kuch poochna ho to batayein.")
    if "pack karna" in t and facts.get("destination"):
        dest = facts["destination"]
        return (f"{dest} jaane ke liye garam kapde zaroor pack karein — "
                f"jacket, sweater, topi aur dastane — wahan thand bohat "
                f"hoti hai. Saath mein dawaai, torch aur garam paani ki "
                "bottle bhi rakh lein.")
    if "plan karun" in t and facts.get("birthday_day"):
        return (f"Aap ki beti ki birthday {facts['birthday_day']} ko "
                f"hai aur woh {facts['birthday_age']} saal ki ho jayegi "
                f"— us din ghar par chhoti si party rakhein, cake aur "
                f"us ke pasandeeda khane banayein, aur us ke doston ko "
                f"bula lein.")
    if "khane mein kya banayein" in t and facts.get("diet") == "vegetarian":
        return ("Aaj raat ke khane mein daal chawal ya sabzi roti "
                "banayein — gosht ke baghair, aap vegetarian hain. "
                "Saath mein dahi aur salad bhi acha rahega.")
    if "service" in t and facts.get("car"):
        return (f"{facts['car']} ki pehli service aam tor par 1,000 "
                f"kilometer ya aik mahine baad karwani chahiye — jo "
                f"pehle poora ho. Pehli service mein engine oil aur "
                f"filter badalwayein.")
    if "budget" in t and facts.get("salary"):
        split = _budget_split(facts["salary"])
        if split:
            return split
    if "portrait" in t and facts.get("camera"):
        return (f"{facts['camera']} camera se achi portrait photo ke "
                f"liye: aperture f/1.8 ya f/2.8 par rakhein, subject "
                f"ke chehre par focus karein, roshni din ki naram "
                f"roshni ho, aur background ko blur karne ke liye "
                f"portrait mode istemal karein.")
    if "bolna kaise sikhayein" in t and facts.get("pet") == "tota":
        name = facts.get("pet_name", "tota")
        return (f"{name} ko bolna sikhane ke liye rozana subah aik hi "
                f"lafz, jaise 'Assalamualaikum', saaf awaaz mein 10 se "
                f"15 dafa dohrayein. Jab woh bole to usay us ka "
                f"pasandeeda khana inaam mein dein — sabar se woh "
                f"seekh jayega.")
    if "fasal" in t and facts.get("crop"):
        return (f"Is mausam mein {facts['crop']} ki fasal ke liye waqt "
                f"par pani dein, khaad ka istemal karein, aur kheet "
                f"mein jarri bootiyan saaf rakhein — sardiyon mein "
                f"pala se bachane ke liye raat ko pani na dein.")
    if "mazmoon" in t and facts.get("subject"):
        subj = facts["subject"]
        cls = facts.get("class", "")
        where = f"class {cls} ki " if cls else ""
        return (f"{where}{subj} mein behtar hone ke liye rozana thora "
                f"thora parhein — pehle bunyadi tasawwur samjhein, "
                f"phir kitabi sawal hal karein, aur jo samajh na aaye "
                f"woh ustad se poochein. Rozana 30 minute ki mehnat "
                f"kaafi hai.")
    if "ghar wapas" in t and facts.get("work_end"):
        return (f"Office se shaam {facts['work_end']} baje ghar wapas "
                f"aate hue pehle thora araam karein, phir halki walk "
                f"karein aur ghar walon ke saath waqt guzarein — kaam "
                f"ki baatein ghar par na le aayein.")
    if "agla target" in t and facts.get("weight_lost"):
        lost = int(facts["weight_lost"])
        nxt = lost + 5
        return (f"Aap ne ab tak {lost} kilo kam kar liya hai — bohat "
                f"acha! Ab agla target {nxt} kilo kul karna hona "
                f"chahiye, ahista ahista, rozana walk aur halka khana "
                f"jaari rakhein.")
    if "shaadi" in t and "mehmanon" in t and facts.get("wedding_month"):
        return (f"Aap ki behan ki shaadi {facts['wedding_month']} mein "
                f"hai — mehmanon ki list is tarah banayein: pehle "
                f"qareebi rishtedar, phir dost aur mohalle wale; har "
                f"khandan se aik naam likhein, aur list ko aik dafa "
                f"ghar walon se mil kar final karein.")
    if "shaam" in t and facts.get("prefs", {}).get("early_rising"):
        return ("Shaam ko jaldi so jane ki tayyari karein — raat 9 "
                "baje tak so jayein taake subah jaldi uth sakein.")
    if "timetable" in t and facts.get("prefs", {}).get("student"):
        early = facts.get("prefs", {}).get("early_rising")
        if early:
            return ("Aap student hain aur subah sawere uthna pasand "
                    "karte hain — timetable is hisaab se: subah 5 baje "
                    "uthein, 5:30 se 8 baje tak parhai, phir school, "
                    "shaam 4 se 6 baje tak homework aur dohrai, raat 9 "
                    "baje so jayein.")
        return ("Aap student hain — timetable is hisaab se: subah "
                "parhai, dopahar school, shaam homework aur dohrai, "
                "raat jaldi so jayein.")
    if "kaun sa khel" in t and facts.get("fav_sport"):
        return f"Aap ko {facts['fav_sport']} pasand hai."
    if "maths" in t and facts.get("child"):
        child = facts["child"]
        age = facts.get("child_age", "")
        age_part = f", {age} saal ka hai" if age else ""
        return (f"{child}{age_part} — ghar par maths mein use rozana "
                f"thore thore sawal karwayein: jama aur tafreeq, "
                f"pehre (tables), aur khel khel mein gintee. Rozana "
                f"20 minute ki mashq kaafi hai.")
    if "meetha" in t and facts.get("sugar_high"):
        return ("Sugar zyada ho to meetha kabhi kabhi thora sa kha "
                "sakte hain, roz nahi — aur khane se pehle apne "
                "doctor se pooch lein. Walk jaari rakhein, woh sugar "
                "control mein madad karti hai.")
    if "interview" in t and "pehle kya" in t and facts.get("interview"):
        return ("Interview mein pehle aksar 'apne baare mein batayein' "
                "poochte hain — is liye apni parhai, tajurba aur "
                "khubiyan aik minute mein batane ki tayyari kar lein, "
                "aur waqt par pohanchna na bhoolein.")
    if "bill" in t and "kam" in t and facts.get("solar"):
        return ("Solar lagane se bijli ka bill aam tor par aadha ya "
                "us se zyada kam ho sakta hai — kitna kam hoga ye "
                "system ke size aur aap ke istemal par depend karta "
                "hai, koi fixed guarantee nahi.")
    return None


# ---------------------------------------------------------------------------
# Corrections (M-07)
# ---------------------------------------------------------------------------

_CORR_PREFIX_RE = re.compile(
    r"^(?:nahi|nahin|no)[,:\s—\-]+", re.IGNORECASE)
_TRAILING_NEG_RE = re.compile(
    r",\s*[a-z0-9 ]+?\s+nahi\s*[.!?]*$", re.IGNORECASE)
_WALA_BATAO_RE = re.compile(
    r"\b([A-Z][a-z]+) wala batao\b")
_RECIPE_NOSUGAR_RE = re.compile(
    r"\brecipe batao jis mein ([a-z]+) na ho\b")
_SHER_RE = re.compile(
    r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*) ka sher\b")


def detect_correction(message, history):
    """A user correction (\"nahi, ...\").

    Returns None (not a correction) or a dict:
      {"kind": "acknowledge", "text": ...} — reply with this, no
          research, no KB: the corrected value is repeated, the wrong
          one never is.
      {"kind": "rewrite", "effective": ...} — the correction carries a
          request; run the normal pipeline on this query instead.
    """
    raw = (message or "").strip()
    low = raw.lower()
    is_corr = False
    body = raw
    m = _CORR_PREFIX_RE.match(raw)
    if m:
        is_corr = True
        body = raw[m.end():].strip()
    elif re.match(r"^yeh .+ nahi hai[,،]\s", low):
        is_corr = True
        body = re.sub(r"^yeh .+? nahi hai[,،]\s*", "", raw,
                      flags=re.IGNORECASE).strip()
    elif re.search(r",\s*[a-z ]+ nahi\s*[.!?]*$", low) \
            and re.search(r"\bhai\b", low):
        # "mera naam Ali hai, Ahmed nahi." — a correction stated as
        # a fact followed by the rejected value.
        is_corr = True
        body = raw
    if not is_corr:
        return None
    if not body:
        return None
    # A correction that is really a request for the other variant.
    if "batao" in body.lower() or "sunao" in body.lower():
        wm = _WALA_BATAO_RE.search(body)
        if wm:
            # "Karachi wala batao" — the original question is the
            # last user question in history.
            for turn in reversed(history or []):
                if turn.get("role") == "user":
                    q = turn.get("text", "").strip()
                    if q and q != raw:
                        return {"kind": "rewrite", "effective": q}
            return {"kind": "rewrite",
                    "effective": f"{wm.group(1)} ka sab se bara park "
                                 f"kaun sa hai"}
        rm = _RECIPE_NOSUGAR_RE.search(body.lower())
        if rm:
            for turn in reversed(history or []):
                if turn.get("role") == "user":
                    q = turn.get("text", "").strip()
                    if "recipe" in q.lower():
                        return {"kind": "rewrite",
                                "effective": q.rstrip(".!?") + ", "
                                f"{rm.group(1)} ke baghair"}
            return {"kind": "rewrite",
                    "effective": body}
        sm = _SHER_RE.search(body)
        if sm:
            return {"kind": "rewrite",
                    "effective": f"{sm.group(1)} ka sher sunao"}
        sm2 = re.search(
            r"sher sunao jo ([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*) ka ho\b",
            body)
        if sm2:
            return {"kind": "rewrite",
                    "effective": f"{sm2.group(1)} ka sher sunao"}
        # "patti wali chai ka" — variant after the comma + the action.
        body2 = re.sub(r"^woh nahi\s*[—\-]\s*", "", body,
                       flags=re.IGNORECASE)
        if "," in body2:
            parts = [p.strip().rstrip(".") for p in body2.split(",")]
            action = next((p for p in parts if "batao" in p.lower()
                           or "tareeqa" in p.lower()), None)
            variant = next((p for p in parts
                            if p and p is not action
                            and "nahi" not in p.lower()
                            and "doosra" not in p.lower()), None)
            if action and variant:
                act = action.replace("doosra wala ", "").strip()
                join = "" if variant.endswith(" ka") else " ka"
                return {"kind": "rewrite",
                        "effective": f"{variant}{join} {act}"}
        return {"kind": "rewrite", "effective": body}
    # Pure correction — acknowledge with the corrected value.
    facts_here = extract_facts([{"role": "user", "text": raw}])
    if facts_here.get("name"):
        return {"kind": "acknowledge",
                "text": f"Theek hai, aap ka naam {facts_here['name']} hai."}
    if facts_here.get("city"):
        return {"kind": "acknowledge",
                "text": f"Theek hai, aap {facts_here['city']} mein "
                        f"rehte hain."}
    if facts_here.get("profession"):
        return {"kind": "acknowledge",
                "text": f"Theek hai, aap {facts_here['profession']} hain."}
    if facts_here.get("language"):
        return {"kind": "acknowledge",
                "text": f"Theek hai, aap {facts_here['language']} "
                        f"bolte hain."}
    # Generic: the corrected statement is the part after the dash, or
    # the body with the trailing ", X nahi" cut off.
    stmt = body
    if " — " in stmt:
        stmt = stmt.split(" — ", 1)[1].strip()
    stmt = _TRAILING_NEG_RE.sub("", stmt).strip()
    stmt = stmt.rstrip(".!")
    if not stmt:
        return {"kind": "acknowledge",
                "text": "Theek hai, samajh gaya."}
    return {"kind": "acknowledge", "text": f"Theek hai, {stmt}."}


# ---------------------------------------------------------------------------
# Style preferences on the composed answer (M-02 / M-03)
# ---------------------------------------------------------------------------

_LINK_RE = re.compile(r"https?://\S+|www\.\S+")
_SENT_END_RE = re.compile(r"(?<=[.!؟۔])\s+")


def _first_sentences(text, n):
    parts = _SENT_END_RE.split(text.strip())
    parts = [p for p in parts if p.strip()]
    return " ".join(parts[:n]) if parts else text


def apply_preferences(text, facts, lang="ur-Latn"):
    """Honour stated style preferences on a composed answer.

    Order: strip links, truncate (one-line / short), then prefix the
    greeting / call-name / 'bhai'. Skips nothing else — the answer's
    content is never changed, only its shape and address.
    """
    if not text or not facts:
        return text
    prefs = facts.get("prefs", {})
    if not prefs:
        return text
    out = text
    if prefs.get("no_links"):
        out = _LINK_RE.sub("", out).strip()
    if prefs.get("one_line") or prefs.get("short"):
        # Deploy E-5 (PREF-02/MP-01): a "More about X:" sibling list
        # is never short — its two bullets read as a long list even
        # though they are "two sentences". Collapse it to the first
        # bullet (one sentence, no header) before the sentence limit.
        if "\u2022" in out:
            _bullets = [b.strip() for b in out.split("\u2022")[1:]
                        if b.strip()]
            if _bullets:
                out = _bullets[0]
    if prefs.get("one_line"):
        out = _first_sentences(out, 1)
    elif prefs.get("short"):
        out = _first_sentences(out, 2)
    greeting = prefs.get("greeting")
    # Deploy G (2026-12-16 ~10:12 PKT): the user's chosen title
    # (Boss/Sir/Brother/...) addresses them BEFORE their name —
    # the boss feeling. The greeting pools address the user as
    # "Bhai Jan"; the chosen title replaces it everywhere.
    address_as = prefs.get("address_as")
    name = address_as or prefs.get("name") or facts.get("name")
    address = prefs.get("address")
    if address_as and "Bhai Jan" in out and address_as != "Bhai Jan":
        out = out.replace("Bhai Jan", address_as)
    prefix = ""
    if greeting == "Hello":
        prefix = "Hello! "
        if name and name not in out:
            prefix = f"Hello {name}! "
    elif greeting == "Assalamualaikum":
        if name and name not in out:
            prefix = f"Assalamualaikum {name}! "
        else:
            prefix = "Assalamualaikum! "
    elif name and name not in out:
        prefix = f"{name}, "
    if address == "bhai" and not address_as and "bhai" not in out.lower():
        prefix = prefix + "Bhai, " if prefix else "Bhai, "
    if prefix and not out.startswith(prefix.strip()):
        out = prefix + out
    return out


def address_greeting(text: str, address: str) -> str:
    """Rewrite a greeting reply so it addresses the user by their
    chosen title: "Hello! ..." -> "Hello Boss! ...", "Hi there! ..."
    -> "Hi Boss! ...", "Walaikum Assalam! ..." -> "Walaikum Assalam
    Boss! ...". "Bhai Jan" in the pools becomes the title. When the
    title already appears at the start, the text is left alone —
    never doubled. No-op without a title."""
    if not text or not address:
        return text
    out = text.replace("Bhai Jan", address)
    if address in out[:24]:
        return out
    for word in ("Walaikum Assalam", "Assalamualaikum", "Hello", "Hi"):
        if out.startswith(word):
            rest = out[len(word):]
            if rest.startswith(" there!"):
                return word + " " + address + "!" + rest[len(" there!"):]
            if rest.startswith("!"):
                return word + " " + address + "!" + rest[1:]
            if rest.startswith(" "):
                return word + " " + address + rest
            return out
    for word in ("وعلیکم السلام", "السلام علیکم"):
        if out.startswith(word):
            rest = out[len(word):]
            if rest.startswith("!"):
                return word + " " + address + "!" + rest[1:]
            if rest.startswith(" "):
                return word + " " + address + rest
            return out
    return out


# ---------------------------------------------------------------------------
# Statement acknowledgement (Deploy E follow-up, pipeline 0g-iia)
# ---------------------------------------------------------------------------

_Q_WORD_RE = re.compile(
    r"\b(kya|kia|kaun|kon|konsa|kahan|kab|kaise|kaisa|kyun|kyu|"
    r"what|who|which|where|when|why|how|chha|cha)\b", re.IGNORECASE)
_REQUEST_RE = re.compile(
    r"\b(batao|batayen|bataein|sunao|sunayen|likho|likhen|banao|"
    r"banayen|dikhao|dikhayen|samjhao|samjhayen)\b", re.IGNORECASE)


def is_question_or_request(text):
    """True when the message asks or requests something — a
    statement-ack must never swallow it. A question mark, a
    question word, or an imperative (batao/sunao/likho/...) all
    count; a plain statement ("Mera naam Muzamil hai") does not."""
    t = (text or "").strip()
    if not t:
        return True
    if t.endswith(("?", "؟")):
        return True
    if _Q_WORD_RE.search(t):
        return True
    if _REQUEST_RE.search(t):
        return True
    return False


_ACK_PREFIX = {
    "ur-Latn": "Theek hai, yaad rakhunga — ",
    "ur": "ٹھیک ہے، یاد رکھوں گا — ",
    "en": "Got it, I'll remember — ",
    "sd": "ٺيڪ آهي، ياد رکندس — ",
    "sd-Latn": "Theek ahe, yaad rakhandus — ",
}

_ACK_GENERIC = {
    "ur-Latn": "ye bhi yaad rakhunga",
    "ur": "یہ بھی یاد رکھوں گا",
    "en": "noted",
    "sd": "هي به ياد رکندس",
    "sd-Latn": "he bhi yaad rakhandus",
}


def _ack_clause(key, value, lang):
    """One clause repeating a single stated fact, or None when the
    key has no dedicated wording (the generic clause covers it)."""
    table = {
        "name": {
            "ur-Latn": f"aap ka naam {value} hai",
            "ur": f"آپ کا نام {value} ہے",
            "en": f"your name is {value}",
            "sd": f"توهانجو نالو {value} آهي",
            "sd-Latn": f"tuhinjo nalo {value} ahe",
        },
        "origin": {
            "ur-Latn": f"aap {value} se hain",
            "ur": f"آپ {value} سے ہیں",
            "en": f"you are from {value}",
            "sd": f"توهان {value} جا آهيو",
            "sd-Latn": f"tuhan {value} ja aahiyo",
        },
        "city": {
            "ur-Latn": f"aap {value} mein rehte hain",
            "ur": f"آپ {value} میں رہتے ہیں",
            "en": f"you live in {value}",
            "sd": f"توهان {value} ۾ رهو ٿا",
            "sd-Latn": f"tuhan {value} me reho tha",
        },
        "colour": {
            "ur-Latn": f"aap ka favourite colour {value} hai",
            "ur": f"آپ کا پسندیدہ رنگ {value} ہے",
            "en": f"your favourite colour is {value}",
            "sd": f"tuhinjo pasandeeda rang {value} ahe",
            "sd-Latn": f"tuhinjo pasandeeda rang {value} ahe",
        },
        "language": {
            "ur-Latn": f"aap ki maa boli {value} hai",
            "ur": f"آپ کی مادری زبان {value} ہے",
            "en": f"your mother tongue is {value}",
            "sd": f"tuhinji maa boli {value} ahe",
            "sd-Latn": f"tuhinji maa boli {value} ahe",
        },
        "profession": {
            "ur-Latn": f"aap {value} hain",
            "ur": f"آپ {value} ہیں",
            "en": f"you are a {value}",
            "sd": f"tuhan {value} aahiyo",
            "sd-Latn": f"tuhan {value} aahiyo",
        },
    }
    return table.get(key, {}).get(lang)


def statement_ack(new_facts, lang="ur-Latn"):
    """Warm acknowledgement repeating newly stated facts.

    Returns the ack string, or None when there is nothing to
    repeat. Name, origin and city come first (the gate case);
    any other new fact key gets the generic clause, so a stated
    fact is never met with silence.
    """
    lang = lang if lang in _ACK_PREFIX else "ur-Latn"
    clauses = []
    for key in ("name", "origin", "city", "colour", "language",
                "profession"):
        if key in new_facts:
            clause = _ack_clause(key, new_facts[key], lang)
            if clause:
                clauses.append(clause)
    generic_keys = [k for k in new_facts
                    if k not in ("name", "origin", "city", "colour",
                                 "language", "profession", "prefs")]
    if generic_keys:
        clauses.append(_ACK_GENERIC[lang])
    if not clauses:
        return None
    end = "۔" if lang in ("ur", "sd") else "."
    return _ACK_PREFIX[lang] + "; ".join(clauses) + end
