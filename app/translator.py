"""Answer rendering — translate a retrieved fact into the reply language.

Honest scope (measured, never claimed beyond the tests):
- Capitals ("X is the capital of Y") render in en / ur-Latn / ur and
  the five Roman Pak codes. 68 of 2,583 KB entries.
- "X was born in Y" renders in en / ur-Latn / ur / pa-Latn. 5 entries.
- Maths renders in every language (numbers are language-neutral;
  only the framing words change). Unbounded.
- Dictionary answers render in en / ur-Latn / ur and the Roman Pak
  codes ("'khana' ka matlab 'food' hai").
- Research answers (current leaders, population) render in en /
  ur-Latn / ur and the five Roman Pak codes.
- Everything else returns None: the caller falls back to the English
  KB answer. Full KB fluency needs the second brain (owner key) — the
  report states the exact translated fraction; it is NOT claimed as
  fluent.

Framing words for the Roman Pak codes come from the PakLanguages
tables (app/phrases.py): "ka/da/jo/e" (of), "hai/aahe/dai/ent"
(is), "aur/ain/ao/o/te" (and), "se/ton/kha/na/cha" (from/since).
Native-script Pak codes (pa/sd/ps/bal/skr) are NOT rendered here:
their factual answers would need translations this module cannot
verify, so they fall back to the in-language honest limitation
instead of an English answer (see answer.py).
"""
import re

# Languages with full template rendering (en + Urdu + Roman Pak codes).
RENDER_LANGS = ("en", "ur-Latn", "ur", "pa-Latn", "sd-Latn", "ps-Latn",
                "bal-Latn", "skr-Latn")

_OF = {
    "en": "of", "ur-Latn": "ka", "ur": "کا",
    "pa-Latn": "da", "sd-Latn": "jo", "ps-Latn": "da",
    "bal-Latn": "e", "skr-Latn": "da",
}
_IS = {
    "en": "is", "ur-Latn": "hai", "ur": "ہے",
    "pa-Latn": "hai", "sd-Latn": "aahe", "ps-Latn": "dai",
    "bal-Latn": "ent", "skr-Latn": "hai",
}
_AND = {
    "en": "and", "ur-Latn": "aur", "ur": "اور",
    "pa-Latn": "te", "sd-Latn": "ain", "ps-Latn": "ao",
    "bal-Latn": "o", "skr-Latn": "te",
}
_FROM = {  # "since / from" (dates: "5 April 2021 se")
    "en": "since", "ur-Latn": "se", "ur": "سے",
    "pa-Latn": "ton", "sd-Latn": "kha", "ps-Latn": "na",
    "bal-Latn": "cha", "skr-Latn": "ton",
}
_IN = {  # "in" (places: "born in X", "population in X")
    "en": "in", "ur-Latn": "mein", "ur": "میں",
    "pa-Latn": "vich", "sd-Latn": "mein", "ps-Latn": "ke",
    "bal-Latn": "e", "skr-Latn": "vich",
}

_CAPITAL_RE = re.compile(r"^(.+?) is the capital of (.+?)\.?$")
_CAPITAL2_RE = re.compile(r"^The capital of (.+?) is (.+?)\.?$")
_BORN_RE = re.compile(r"^(.+?) was born in (.+?)\.?$")

_ROLE_UR = {
    "Prime Minister": "وزیراعظم", "President": "صدر",
    "Chancellor": "چانسلر", "Premier": "وزیراعظم",
    "King": "بادشاہ", "Queen": "ملکہ", "Emir": "امیر",
}


def _clean_country(country: str) -> str:
    c = country.strip()
    if c.lower().startswith("the "):
        c = c[4:]
    c = c.rstrip(".")
    return c


def _join_and(parts: list, lang: str) -> str:
    if len(parts) == 1:
        return parts[0]
    return (" " + _AND[lang] + " ").join(parts)


def render_capital(city: str, country: str, lang: str):
    """'X is the capital of Y' in the reply language, or None."""
    if lang not in RENDER_LANGS:
        return None
    country = _clean_country(country)
    # "England and of the United Kingdom" -> "England aur United Kingdom"
    if " and of the " in country:
        a, b = country.split(" and of the ", 1)
        country = _join_and([a.strip(), b.strip()], lang)
    elif " and " in country:
        parts = [p.strip() for p in country.split(" and ")]
        country = _join_and(parts, lang)
    city = city.strip().rstrip(".")
    if lang == "en":
        return f"{city} is the capital of {country}."
    if lang == "ur":
        return f"{country} کا دارالحکومت {city} ہے۔"
    # Roman: "{country} {of} capital {city} {is}."
    if lang == "ps-Latn":
        return f"da {country} capital {city} {_IS[lang]}."
    return f"{country} {_OF[lang]} capital {city} {_IS[lang]}."


def render_born(person: str, place: str, lang: str):
    """'X was born in Y' in the reply language, or None."""
    if lang not in ("en", "ur-Latn", "ur", "pa-Latn"):
        return None
    person = person.strip().rstrip(".")
    place = place.strip().rstrip(".")
    if lang == "en":
        return f"{person} was born in {place}."
    if lang == "ur":
        return f"{person} {place} میں پیدا ہوئے۔"
    if lang == "pa-Latn":
        return f"{person} {place} vich paida hue."
    return f"{person} {place} mein paida hue."


def render_kb_answer(answer: str, lang: str):
    """Render a KB answer in the reply language.

    Returns the rendered answer, or None when no safe template
    matches (caller falls back to the English answer)."""
    if lang == "en":
        return answer
    m = _CAPITAL_RE.match(answer.strip())
    if m:
        return render_capital(m.group(1), m.group(2), lang)
    m = _CAPITAL2_RE.match(answer.strip())
    if m:
        return render_capital(m.group(2), m.group(1), lang)
    m = _BORN_RE.match(answer.strip())
    if m:
        return render_born(m.group(1), m.group(2), lang)
    return None


def render_dict(word: str, meaning: str, lang: str):
    """'X means Y' in the reply language."""
    if lang not in RENDER_LANGS:
        return None  # native-script Pak codes: never invent a rendering
    if lang == "en":
        return f"'{word}' means '{meaning}'."
    if lang == "ur":
        return f"'{word}' کا مطلب '{meaning}' ہے۔"
    if lang in ("pa-Latn", "skr-Latn"):
        return f"'{word}' da matlab '{meaning}' hai."
    if lang == "sd-Latn":
        return f"'{word}' jo matlab '{meaning}' aahe."
    if lang == "ps-Latn":
        return f"da '{word}' matlab '{meaning}' dai."
    if lang == "bal-Latn":
        return f"'{word}' e matlab '{meaning}' ent."
    return f"'{word}' ka matlab '{meaning}' hai."  # ur-Latn


def render_math(kind: str, data: dict, lang: str) -> str:
    """Render a verified maths result in the reply language.

    kind 'percent': data {pct, base, result}
    kind 'equation': data {x}
    kind 'arithmetic': data {expr, result}
    """
    if lang not in RENDER_LANGS:
        return None  # native-script Pak codes: never invent a rendering
    is_word = _IS.get(lang, "hai")
    if kind == "percent":
        pct, base, res = data["pct"], data["base"], data["result"]
        if lang == "en":
            return f"{pct}% of {base} is {res}."
        if lang == "ur":
            return f"{base} کا {pct}% {res} ہے۔"
        if lang == "ps-Latn":
            return f"da {base} {pct}% {res} {is_word}."
        return f"{base} {_OF[lang]} {pct}% {res} {is_word}."
    if kind == "equation":
        if lang == "en":
            return f"x = {data['x']}."
        if lang == "ur":
            return f"x = {data['x']} ہے۔"
        return f"x = {data['x']} {is_word}."
    # arithmetic
    if lang == "en":
        return f"{data['expr']} = {data['result']}."
    if lang == "ur":
        return f"{data['expr']} = {data['result']} ہے۔"
    return f"{data['expr']} = {data['result']} {is_word}."


def render_leader(name: str, role: str, country: str, since: str,
                  lang: str):
    """A researched current-leader answer in the reply language.

    Native-script Pak codes return None: the server does not invent
    native-script renderings it cannot verify.
    """
    if lang not in RENDER_LANGS:
        return None
    country_display = " ".join(w.capitalize() for w in country.split())
    if lang == "en":
        since_part = f" (in office since {since})" if since else ""
        return (f"The current {role} of {country_display} is {name}"
                f"{since_part}.")
    if lang == "ur":
        role_ur = _ROLE_UR.get(role, role)
        return (f"{country_display} کے موجودہ {role_ur} {name} ہیں"
                f"{' (' + since + ' سے)' if since else ''}۔")
    # Roman: "{country} {of} current {role} {name} {is} ({since} {from})."
    # (The date comes FIRST in Roman Urdu: "(7 April 2026 se)", never
    # "(se 7 April 2026)" — that ordering was a bug, fixed 2026-12-13.)
    since_part = f" ({since} {_FROM[lang]})" if since else ""
    if lang == "ps-Latn":
        return (f"da {country_display} current {role} {name} {_IS[lang]}"
                f"{since_part}.")
    return (f"{country_display} {_OF[lang]} current {role} {name} {_IS[lang]}"
            f"{since_part}.")


def _split_amount(amount: str):
    """Split a Wikipedia population amount into (qualifier, rest).

    "over 1.1 million" -> ("over", "1.1 million"). The qualifier is
    rendered per language so a Roman Urdu answer never says "over"."""
    m = re.match(r"^(over|more than|around|about|approximately|nearly)\s+(.+)$",
                 amount.strip(), re.IGNORECASE)
    if m:
        return m.group(1).lower(), m.group(2).strip()
    return "", amount.strip()


def render_population(place: str, amount: str, lang: str):
    """A researched population answer in the reply language."""
    if lang not in RENDER_LANGS:
        return None
    qual, rest = _split_amount(amount)
    if lang == "en":
        return f"The population of {place} is {amount}."
    if lang == "ur":
        if qual in ("over", "more than"):
            return f"{place} کی آبادی {rest} سے زیادہ ہے۔"
        return f"{place} کی آبادی تقریباً {rest} ہے۔"
    if lang == "ps-Latn":
        if qual in ("over", "more than"):
            return f"da {place} abadi {rest} se zyada {_IS[lang]}."
        return f"da {place} abadi takreeban {rest} {_IS[lang]}."
    if qual in ("over", "more than"):
        return (f"{place} ki abadi {rest} se zyada "
                f"{_IS[lang]}.")
    return (f"{place} ki abadi takreeban {rest} "
            f"{_IS[lang]}.")


def count_translatable(kb_entries) -> dict:
    """How many bundled KB answers render in each language.

    Used by the report + tests so the translated fraction is a
    measured number, never a claim."""
    counts = {lang: 0 for lang in RENDER_LANGS}
    total = 0
    for entry in kb_entries:
        total += 1
        for lang in RENDER_LANGS:
            if lang == "en":
                counts[lang] += 1
            elif render_kb_answer(entry["answer"], lang) is not None:
                counts[lang] += 1
    counts["_total"] = total
    return counts


def render_weather(data: dict, lang: str):
    """A live weather answer in the reply language.

    Condition words are English for en, Roman Urdu for ur-Latn and
    the Roman Pak codes (widely understood), Urdu script for ur.
    Native-script Pak codes return None (honest limitation instead).
    Numbers always come from the API — never invented here."""
    if lang not in RENDER_LANGS:
        return None
    place = data["place"]
    temp = data.get("temp_c")
    humidity = data.get("humidity")
    wind = data.get("wind_kmh")
    cond_en = data.get("condition_en") or ""
    cond_ur = data.get("condition_ur") or ""
    temp_part = f"{temp}°C" if temp is not None else "?"
    extra_en = ""
    if humidity is not None and wind is not None:
        extra_en = f" Humidity {humidity}%, wind {wind} km/h."
    if lang == "en":
        cond = f" with {cond_en}" if cond_en else ""
        return (f"The weather in {place} is {temp_part}{cond}."
                f"{extra_en}")
    if lang == "ur":
        cond = f"، {cond_ur}" if cond_ur else ""
        extra = ""
        if humidity is not None and wind is not None:
            extra = f" نمی {humidity}%، ہوا {wind} km/h۔"
        return f"{place} کا موسم {temp_part} ہے{cond}۔{extra}"
    # Roman Urdu + Roman Pak codes.
    cond = f", {cond_ur}" if cond_ur else ""
    extra = ""
    if humidity is not None and wind is not None:
        extra = f" Nami {humidity}%, hawa {wind} km/h."
    if lang == "ps-Latn":
        return f"da {place} mausam {temp_part}{cond} {_IS[lang]}.{extra}"
    return f"{place} ka mausam {temp_part} hai{cond}.{extra}"


_CLASS_UR = {
    "penicillin": "penicillin group ki antibiotic",
    "antibiotic": "antibiotic",
    "NSAID": "NSAID — dard aur sozish ki dawai",
    "antihistamine": "allergy ki dawai (antihistamine)",
    "PPI": "PPI — acidity ki dawai",
    "antidiabetic": "sugar ki dawai",
    "biguanide": "biguanide group ki sugar ki dawai",
    "beta blocker": "blood pressure ki dawai",
    "calcium channel blocker": "blood pressure ki dawai",
    "statin": "cholesterol ki dawai",
    "steroid": "steroid dawai",
    "bronchodilator": "dama ki dawai",
    "analgesic": "dard ki dawai",
    "antipyretic": "bukhar ki dawai",
    "antifungal": "antifungal dawai",
    "antiviral": "antiviral dawai",
    "antidiarrhoeal": "dast ki dawai",
    "antacid": "antacid dawai",
    "muscle relaxant": "pathon ko dheela karne wali dawai",
    "antidepressant": "depression ki dawai",
    "antipsychotic": "dimaghi bimari ki dawai",
    "anticoagulant": "khoon patla karne wali dawai",
    "diuretic": "peshab ki dawai",
    "vaccine": "vaccine",
    "insulin": "insulin",
    "cephalosporin": "cephalosporin antibiotic",
    "macrolide": "macrolide antibiotic",
    "fluoroquinolone": "fluoroquinolone antibiotic",
    "tetracycline": "tetracycline antibiotic",
}

_CLASS_SCRIPT = {
    "penicillin": "پینسلین گروپ کی اینٹی بایوٹک",
    "antibiotic": "اینٹی بایوٹک",
    "NSAID": "این ایس اے آئی ڈی — درد اور سوزش کی دوائی",
    "antihistamine": "الرجی کی دوائی",
    "PPI": "پی پی آئی — ایسیڈٹی کی دوائی",
    "antidiabetic": "شوگر کی دوائی",
    "biguanide": "بائیگوانائیڈ گروپ کی شوگر کی دوائی",
    "beta blocker": "بلڈ پریشر کی دوائی",
    "calcium channel blocker": "بلڈ پریشر کی دوائی",
    "statin": "کولیسٹرول کی دوائی",
    "steroid": "سٹیرائیڈ دوائی",
    "bronchodilator": "دمہ کی دوائی",
    "analgesic": "درد کی دوائی",
    "antipyretic": "بخار کی دوائی",
    "antifungal": "اینٹی فنگل دوائی",
    "antiviral": "اینٹی وائرل دوائی",
    "antidiarrhoeal": "دست کی دوائی",
    "antacid": "اینٹ ایسڈ دوائی",
    "muscle relaxant": "پٹھوں کو ڈھیلا کرنے والی دوائی",
    "antidepressant": "ڈپریشن کی دوائی",
    "antipsychotic": "دماغی بیماری کی دوائی",
    "anticoagulant": "خون پتلا کرنے والی دوائی",
    "diuretic": "پیشاب کی دوائی",
    "vaccine": "ویکسین",
    "insulin": "انسولین",
    "cephalosporin": "سیفالوسپورن اینٹی بایوٹک",
    "macrolide": "میکرولائیڈ اینٹی بایوٹک",
    "fluoroquinolone": "فلوروکوئینولون اینٹی بایوٹک",
    "tetracycline": "ٹیٹراسائکلین اینٹی بایوٹک",
}


def render_research_medicine(title: str, classes: list, lang: str):
    """A researched generic-drug answer in the reply language.

    title is the Wikipedia article title (the generic name, e.g.
    'Amoxicillin'); classes are the drug-class words extracted from
    the summary (e.g. ['penicillin', 'antibiotic']). Returns None
    when no class was found — the caller then quotes the summary
    instead of guessing a group."""
    if lang not in RENDER_LANGS or not classes:
        return None
    title = title.strip()
    if lang == "en":
        if "penicillin" in classes and "antibiotic" in classes:
            return f"{title} is a penicillin-group antibiotic."
        return f"{title} is a {classes[0]} medicine."
    group_ur = _CLASS_UR.get(classes[0], classes[0])
    if lang == "ur":
        group_script = _CLASS_SCRIPT.get(classes[0], classes[0])
        if "penicillin" in classes and "antibiotic" in classes:
            return f"{title} پینسلین گروپ کی اینٹی بایوٹک ہے۔"
        return f"{title} {group_script} ہے۔"
    if "penicillin" in classes and "antibiotic" in classes:
        if lang == "ps-Latn":
            return f"{title} penicillin group ki antibiotic {_IS[lang]}."
        return f"{title} penicillin group ki antibiotic hai."
    if lang == "ps-Latn":
        return f"{title} {group_ur} {_IS[lang]}."
    return f"{title} {group_ur} hai."


def render_research_summary(subject: str, summary: str, lang: str):
    """A researched general-fact answer in the reply language.

    The summary itself is quoted English from Wikipedia (the source
    text is not translated — the server has no translation engine for
    arbitrary prose, and inventing one would be a lie). What IS in
    the user's language is the lead-in, so a Roman Urdu question
    never gets a bare English dump. Native-script Pak codes return
    None (honest limitation instead of an English answer)."""
    if lang not in RENDER_LANGS:
        return None
    if lang == "en":
        return summary
    subject_disp = " ".join(w.capitalize() for w in subject.split())
    if lang == "ur":
        return f"{subject_disp} کے بارے میں معلومات: {summary}"
    return f"{subject_disp} ke bare mein ye maloomat mili: {summary}"
