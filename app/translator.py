"""Answer rendering — translate a retrieved fact into the reply language.

Honest scope (measured, never claimed beyond the tests):
- Capitals ("X is the capital of Y") render in en / ur-Latn / ur and
  the five Roman Pak codes. 43 of 2,596 KB entries (42 + 1 'The
  capital of X is Y').
- "X was born in Y" renders in en / ur-Latn / ur / pa-Latn. 1 entry.
- Currency, national symbols, superlatives (largest city / tallest
  mountain / longest river / largest ocean / largest desert) and
  first-month/chapter + date facts render in en / ur-Latn / ur and
  the five Roman Pak codes (Round 2 closed templates — only
  single-sentence answers whose every word is a proper noun or a
  fixed translated noun). 25 entries.
- TOTAL measured by count_translatable: 99 / 2,596 = 3.8% for
  ur-Latn / ur / pa-Latn, 98 / 2,596 = 3.8% for sd / ps / bal /
  skr-Latn. History: Round 1 quoted 3.4–3.5% (71 / 2,583) — that count was
  POLLUTED: 27 multi-sentence capital/born answers rendered GARBAGE
  under the old regexes (the country/place group swallowed the later
  sentences — e.g. 'France. It is known for the Eiffel Tower ka
  capital Paris hai'). The Round 2 single-sentence guard fixed all
  27 (they now fall back to English, correctly). Round 2b (first
  sentence of multi-sentence answers) took it 69 -> 97; Deploy B
  (2026-12-14, height template: "X is 8,849 metres high") took it
  97 -> 99 (K2 + Everest). So the CORRECT
  renders went 44 -> 69 -> 97 -> 99, even though the headline
  fraction is flat at ~3.8%. The remaining ~96% is long-tail
  English prose, which no free on-server translation engine covers
  honestly. Live-loaded (kb.json + kb_server_additions.json, the
  server's real KB): 114 / 2,610 = 4.4% for ur-Latn / ur /
  pa-Latn, 113 / 2,610 = 4.3% for sd / ps / bal / skr-Latn — the
  45 extra renders come from the additions file (capitals, national
  symbols, superlatives, dates), which is exactly the common-phrase
  surface. The live KB adds 23 Roman Urdu triggers + 4 English
  superlative triggers (same answers — they make the templates
  reachable from a Roman Urdu question, they do not add new
  answers).
- Maths renders in every language (numbers are language-neutral;
  only the framing words change). Unbounded.
- Dictionary answers render in en / ur-Latn / ur and the Roman Pak
  codes ("'khana' ka matlab 'food' hai").
- Research answers (current leaders, population) render in en /
  ur-Latn / ur and the five Roman Pak codes.
- Everything else returns None: the caller falls back to the English
  KB answer. Full KB fluency needs the second brain (owner key) — the
  report states the exact translated fraction; it is NOT claimed as
  fluent. The common conversational phrases (greetings, compliments,
  jokes, motivational lines) are NOT the gap: they already render in
  all 8 languages via phrases.py / phrases_data.py (verified
  2026-12-13 — 15 kinds x 10 Pak codes + en/ur-Latn/ur pools). The
  gap is purely the long-tail factual prose, which no free on-server
  translation engine covers honestly.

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

# Round 2 closed templates — each matches ONLY a whole single-sentence
# answer (the regexes anchor ^...$ so a multi-sentence answer never
# matches). Anything after an em-dash / comma / " and " in the place
# group is extra detail (a height, a length, a second clause) and is
# stripped in the render — the answer gets shorter, never wrong.
_CURRENCY_RE = re.compile(r"^The currency of (.+?) is (.+?)\.?$")
_NATIONAL_RE = re.compile(
    r"^(.+?) is the national (animal|bird|flower|fruit|language|sport|"
    r"tree|dress|drink|airline|dish) of (.+?)\.?$")
_TALLEST_RE = re.compile(r"^(.+?) is the tallest mountain (?:in|of) (.+?)\.?$")
_LONGEST_RIVER_RE = re.compile(r"^(.+?) is the longest river (?:in|of) (.+?)\.?$")
_LARGEST_CITY_RE = re.compile(r"^(.+?) is the largest city of (.+?)\.?$")
_LARGEST_OCEAN_RE = re.compile(
    r"^(.+?) is the largest (and deepest )?ocean(?: (?:in|of|on) (.+?))?\.?$")
_LARGEST_DESERT_RE = re.compile(
    r"^(.+?) is the largest (hot )?desert (?:in|of) (.+?)\.?$")
# "Mount Everest is 8,849 metres high, making it the highest
# mountain in the world, located on the Nepal-China border."
# (Everest language gap, 2026-12-14: the fact was right but served
# in English for a Roman Urdu question.) The trailing ", ..."
# clause is dropped — the answer gets shorter, never wrong.
_HEIGHT_RE = re.compile(
    r"^(.+?) is ([\d,]+(?:\.\d+)?) met(?:er|re)s? (?:high|tall)\b"
    r"(?:,.*)?\.?$")
# "The Faisal Mosque in Islamabad is the largest mosque in Pakistan
# and one of the largest in the world." (100-question battery #70.)
_LARGEST_MOSQUE_RE = re.compile(
    r"^(.+?) is the largest mosque in (.+?)"
    r"(?: and one of the largest in .*)?\.?$")
_FIRST_RE = re.compile(r"^(.+?) is the first (month|chapter) of (.+?)\.?$")
_DATE_RE = re.compile(
    r"^(.+?) is (\d{1,2} (?:January|February|March|April|May|June|July|"
    r"August|September|October|November|December) \d{4})\.?$")

# Fixed noun translations for the closed templates (hand-written,
# verified — never machine-translated). Roman Urdu words are shared
# vocabulary across Pakistan, so the Roman Pak codes use the same
# nouns (documented fallback, same as render_medicine).
_NATIONAL_UR = {
    "animal": "qomi janwar", "bird": "qomi parinda",
    "flower": "qomi phool", "fruit": "qomi phal",
    "language": "qomi zuban", "sport": "qomi khel",
    "tree": "qomi darakht", "dress": "qomi libas",
    "drink": "qomi mashroob", "airline": "qomi airline",
    "dish": "qomi khana",
}
_NATIONAL_SCRIPT = {
    "animal": "قومی جانور", "bird": "قومی پرندہ",
    "flower": "قومی پھول", "fruit": "قومی پھل",
    "language": "قومی زبان", "sport": "قومی کھیل",
    "tree": "قومی درخت", "dress": "قومی لباس",
    "drink": "قومی مشروب", "airline": "قومی ایئر لائن",
    "dish": "قومی کھانا",
}
_SUPERLATIVE_UR = {
    "city": "sab se bara shehar", "mountain": "sab se uncha pahar",
    "river": "sab se lamba darya", "ocean": "sab se bara samandar",
    "desert": "sab se bara sehra", "hot desert": "sab se bara garam sehra",
    "mosque": "sab se bari masjid",
}
_SUPERLATIVE_SCRIPT = {
    "city": "سب سے بڑا شہر", "mountain": "سب سے اونچا پہاڑ",
    "river": "سب سے لمبا دریا", "ocean": "سب سے بڑا سمندر",
    "desert": "سب سے بڑا صحرا", "hot desert": "سب سے بڑا گرم صحرا",
    "mosque": "سب سے بڑی مسجد",
}
_FIRST_UR = {"month": "pehla mahina", "chapter": "pehla bab"}
_FIRST_SCRIPT = {"month": "پہلا مہینہ", "chapter": "پہلا باب"}

# Place words that are not country names (translated, not kept).
_PLACE_UR = {
    "the world": "duniya", "world": "duniya", "earth": "duniya",
    "on earth": "duniya", "in the world": "duniya",
    "asia": "Asia", "europe": "Europe", "africa": "Africa",
    "australia": "Australia", "north america": "North America",
    "south america": "South America",
    "the islamic calendar": "Islami calendar",
    "the holy quran": "Holy Quran",
}
_PLACE_SCRIPT = {
    "the world": "دنیا", "world": "دنیا", "earth": "دنیا",
    "on earth": "دنیا", "in the world": "دنیا",
    "asia": "ایشیا", "europe": "یورپ", "africa": "افریقہ",
    "australia": "آسٹریلیا", "north america": "شمالی امریکہ",
    "south america": "جنوبی امریکہ",
    "the islamic calendar": "اسلامی کیلنڈر",
    "the holy quran": "قرآن پاک",
}


def _clean_thing(thing: str) -> str | None:
    """Validate a 'thing' group (the subject of a template). A thing
    must be a name — 'Mount Fuji (3,776 m)', 'The Markhor', 'Karachi'.
    If it contains a clause ('Pakistan International Airlines was
    founded in 1955, and it is the national airline of Pakistan'
    matches _NATIONAL_RE with the whole clause as the thing), the
    match is NOT a clean template hit — return None so the answer
    falls back to English instead of rendering garbage."""
    t = thing.strip().rstrip(".")
    if " — " in t:
        t = t.split(" — ", 1)[0].strip()
    for bad in (", ", " and ", " was ", " is ", " has ", " were ",
                " are ", " with ", " founded "):
        if bad in t:
            return None
    if not t or len(t) > 60:
        return None
    return t


def _clean_place(place: str) -> str | None:
    """Strip trailing extra detail from a place group ('Pakistan, with
    over 16 million people' -> 'Pakistan'; 'the world — 8,849 metres
    ...' -> 'the world'; 'Japan and a sacred symbol ...' -> 'Japan').
    Returns None when the remainder is not a clean place name."""
    p = place.strip().rstrip(".")
    for sep in (" — ", ", ", " and "):
        if sep in p:
            p = p.split(sep, 1)[0].strip()
    p = p.strip()
    if not p or len(p) > 40:
        return None
    if not re.fullmatch(r"[A-Za-z][A-Za-z .'-]*", p):
        return None
    return p


def _place_word(place: str, lang: str) -> str:
    """A place name in the reply language: known place words are
    translated ('the world' -> 'duniya' / 'دنیا'), country names are
    proper nouns and stay as-is."""
    raw = place.strip()
    for key in (raw.lower(), raw.lower().removeprefix("the ")):
        if lang == "ur" and key in _PLACE_SCRIPT:
            return _PLACE_SCRIPT[key]
        if lang != "ur" and key in _PLACE_UR:
            return _PLACE_UR[key]
    return raw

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
    # Strip a trailing appositive clause FIRST ("France, which is
    # known for..." -> "France") — only then check for a clause
    # INSIDE the name ("Khyber Pakhtunkhwa and one of the oldest
    # cities in South Asia" must NOT render — the first-sentence fix
    # would otherwise re-open the swallowing bug inside sentence 1).
    # " and " is NOT stripped here: "England and Wales" is a real
    # place and is joined with "aur" below.
    for _sep in (" — ", ", "):
        if _sep in country:
            country = country.split(_sep, 1)[0].strip()
    _cl = country.lower()
    if any(p in _cl for p in (" one of ", " is ", " was ", " has ",
                              " with ", " known for ", " famous for ")):
        return None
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
    matches (caller falls back to the English answer).

    SINGLE-SENTENCE GUARD (Round 2): the templates match ONLY a
    whole single-sentence answer. A multi-sentence answer is matched
    against its FIRST sentence only — the non-greedy groups can never
    swallow later sentences into the country/place slot ('Pakistan.
    English is the official language ka qomi zuban Urdu hai' — a live
    Round 2 bug, caught by the coverage measurement before shipping).
    Matching the first sentence fixes the 100-question battery #47/#49
    failures ("The capital of India is New Delhi. Mumbai is its
    largest city..." came back in English for a Roman Urdu question)
    without re-opening the swallowing bug: the regexes are anchored
    to the first sentence, so the place slot can only hold that
    sentence's own words."""
    if lang == "en":
        return answer
    a = answer.strip()
    # First sentence only — a period followed by a space starts a new
    # sentence; a trailing period does not.
    first = a.split(". ", 1)[0]
    a = first
    m = _CAPITAL_RE.match(a)
    if m:
        return render_capital(m.group(1), m.group(2), lang)
    m = _CAPITAL2_RE.match(a)
    if m:
        return render_capital(m.group(2), m.group(1), lang)
    m = _BORN_RE.match(a)
    if m:
        return render_born(m.group(1), m.group(2), lang)
    m = _CURRENCY_RE.match(a)
    if m:
        return render_currency(m.group(1), m.group(2), lang)
    m = _NATIONAL_RE.match(a)
    if m:
        return render_national(m.group(1), m.group(2), m.group(3), lang)
    m = _LARGEST_CITY_RE.match(a)
    if m:
        return render_superlative(m.group(1), "city", m.group(2), lang)
    m = _TALLEST_RE.match(a)
    if m:
        return render_superlative(m.group(1), "mountain", m.group(2), lang)
    m = _LONGEST_RIVER_RE.match(a)
    if m:
        return render_superlative(m.group(1), "river", m.group(2), lang)
    m = _LARGEST_OCEAN_RE.match(a)
    if m:
        return render_superlative(m.group(1), "ocean", m.group(3), lang,
                                  deepest=bool(m.group(2)))
    m = _LARGEST_DESERT_RE.match(a)
    if m:
        kind = "hot desert" if m.group(2) else "desert"
        return render_superlative(m.group(1), kind, m.group(3), lang)
    m = _LARGEST_MOSQUE_RE.match(a)
    if m:
        return render_superlative(m.group(1), "mosque", m.group(2), lang)
    m = _HEIGHT_RE.match(a)
    if m:
        return render_height(m.group(1), m.group(2), lang)
    m = _FIRST_RE.match(a)
    if m:
        return render_first(m.group(1), m.group(2), m.group(3), lang)
    m = _DATE_RE.match(a)
    if m:
        return render_date_fact(m.group(1), m.group(2), lang)
    return None


def _of_is(a: str, b: str, lang: str) -> str:
    """'{a} {of} {b} {is}.' — ps-Latn puts its 'da' first, exactly
    like render_capital does."""
    if lang == "ps-Latn":
        return f"da {a} {b} {_IS[lang]}."
    return f"{a} {_OF[lang]} {b} {_IS[lang]}."


def render_currency(country: str, currency: str, lang: str):
    """'The currency of X is Y' in the reply language, or None.

    'Currency' is feminine in Urdu, so the 'of' template would need
    the feminine 'ki' — instead the render uses 'in' ('Pakistan mein
    currency ... hai'), which is gender-free in every language here."""
    if lang not in RENDER_LANGS:
        return None
    country = _clean_place(_clean_country(country))
    if country is None:
        return None
    currency = currency.strip().rstrip(".")
    if currency.lower().startswith("the "):
        currency = currency[4:]
    if lang == "en":
        return f"The currency of {country} is {currency}."
    if lang == "ur":
        return f"{country} میں کرنسی {currency} ہے۔"
    if lang == "ps-Latn":
        return f"da {country} {_IN[lang]} currency {currency} {_IS[lang]}."
    return f"{country} {_IN[lang]} currency {currency} {_IS[lang]}."


def render_national(thing: str, kind: str, country: str, lang: str):
    """'X is the national {kind} of Y' in the reply language, or None.

    kind is one of the closed _NATIONAL_* maps (animal, bird, flower,
    fruit, language, sport, tree, dress, drink, airline, dish)."""
    if lang not in RENDER_LANGS:
        return None
    # A parenthetical/appositive clause in the thing ('The Markhor —
    # a wild goat with spiral horns —') is extra detail, not the name;
    # a clause ('... was founded in 1955, and it') rejects the match.
    thing = _clean_thing(thing)
    if thing is None:
        return None
    country = _clean_place(_clean_country(country))
    if country is None:
        return None
    if lang == "en":
        return f"{thing} is the national {kind} of {country}."
    if lang == "ur":
        return f"{country} کا {_NATIONAL_SCRIPT[kind]} {thing} ہے۔"
    return _of_is(country, f"{_NATIONAL_UR[kind]} {thing}", lang)


def render_superlative(thing: str, kind: str, place: str, lang: str,
                       deepest: bool = False):
    """'X is the largest/tallest/longest {kind} in/of Y' in the reply
    language, or None. kind is one of the closed _SUPERLATIVE_*
    maps. The place group is cleaned first (a trailing height,
    length or second clause is dropped — the answer gets shorter,
    never wrong); a place that is not a clean name returns None.
    deepest=True is the single 'largest and deepest ocean' entry:
    'sab se bara aur gehra samandar'."""
    if lang not in RENDER_LANGS:
        return None
    thing = _clean_thing(thing)
    if thing is None:
        return None
    if place is None:
        place_clean = None
    else:
        place_clean = _clean_place(place)
        if place_clean is None:
            return None
    if lang == "en":
        superlative = {"mountain": "tallest", "river": "longest"}.get(
            kind, "largest")
        deep = " and deepest" if deepest else ""
        if place_clean is None:
            return f"{thing} is the {superlative}{deep} {kind}."
        prep = "on" if kind == "ocean" else "in"
        return f"{thing} is the {superlative}{deep} {kind} {prep} {place_clean}."
    noun_ur = _SUPERLATIVE_UR[kind]
    if deepest:
        noun_ur = "sab se bara aur gehra samandar"
    if lang == "ur":
        noun = _SUPERLATIVE_SCRIPT[kind]
        if deepest:
            noun = "سب سے بڑا اور گہرا سمندر"
        if place_clean is None:
            return f"{thing} {noun} ہے۔"
        return f"{thing} {_place_word(place_clean, lang)} کا {noun} ہے۔"
    if place_clean is None:
        return f"{thing} {noun_ur} {_IS[lang]}."
    if lang == "ps-Latn":
        return (f"da {_place_word(place_clean, lang)} {noun_ur} {thing} "
                f"{_IS[lang]}.")
    return (f"{thing} {_place_word(place_clean, lang)} {_OF[lang]} "
            f"{noun_ur} {_IS[lang]}.")


def render_height(thing: str, num: str, lang: str):
    """'X is 8,849 metres high' in the reply language, or None.

    The number is kept exactly as the KB states it (commas and
    all) — the render only changes the framing words, never the
    fact. Roman Pak codes use the ur-Latn sentence (documented
    fallback, same as render_medicine)."""
    if lang not in RENDER_LANGS:
        return None
    thing = _clean_thing(thing)
    if thing is None:
        return None
    num = num.strip()
    if lang == "en":
        return f"{thing} is {num} metres high."
    if lang == "ur":
        return f"{thing} {num} میٹر اونچا ہے۔"
    return f"{thing} {num} meter uncha hai."


def render_first(thing: str, kind: str, place: str, lang: str):
    """'X is the first {month|chapter} of Y' in the reply language,
    or None."""
    if lang not in RENDER_LANGS:
        return None
    thing = _clean_thing(thing)
    if thing is None:
        return None
    place_clean = _clean_place(place)
    if place_clean is None:
        return None
    place_raw = place_clean
    # The place is translated only for non-English replies; the
    # English render keeps the original place words.
    place = place_raw if lang == "en" else _place_word(place_raw, lang)
    if lang == "en":
        return f"{thing} is the first {kind} of {place}."
    if lang == "ur":
        return f"{thing} {place} کا {_FIRST_SCRIPT[kind]} ہے۔"
    return _of_is(place, f"{_FIRST_UR[kind]} {thing}", lang)


def render_date_fact(subject: str, date: str, lang: str):
    """'X is 14 August 1947.' in the reply language, or None. The
    subject is a proper noun phrase and stays as-is; the date stays
    in Latin digits + English month (standard in Pakistan, even in
    Urdu-script text)."""
    if lang not in RENDER_LANGS:
        return None
    subject = subject.strip().rstrip(".")
    if lang == "en":
        return f"{subject} is {date}."
    if lang == "ur":
        return f"{subject} {date} ہے۔"
    return f"{subject} {date} {_IS[lang]}."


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
    if kind == "circle_area":
        r, res = data["radius"], data["result"]
        if lang == "en":
            return f"The area of a circle with radius {r} is {res}."
        if lang == "ur":
            return f"رداس {r} والے دائرے کا رقبہ {res} ہے۔"
        if lang == "ps-Latn":
            return f"da radius {r} circle area {res} {is_word}."
        return f"Radius {r} wale circle ka area {res} {is_word}."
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
        extra_en = f", humidity {humidity}%, wind {wind} km/h."
    if lang == "en":
        cond = f" with {cond_en}" if cond_en else ""
        return (f"The weather in {place} is {temp_part}{cond}"
                f"{extra_en if extra_en else '.'}")
    if lang == "ur":
        cond = f"، {cond_ur}" if cond_ur else ""
        extra = ""
        if humidity is not None and wind is not None:
            extra = f"، نمی {humidity}%، ہوا {wind} km/h"
        return f"{place} کا موسم {temp_part} ہے{cond}{extra}۔"
    # Roman Urdu + Roman Pak codes.
    cond = f", {cond_ur}" if cond_ur else ""
    extra = ""
    if humidity is not None and wind is not None:
        extra = f", nami {humidity}%, hawa {wind} km/h"
    if lang == "ps-Latn":
        return f"da {place} mausam {temp_part}{cond} {_IS[lang]}{extra}."
    return f"{place} ka mausam {temp_part} hai{cond}{extra}."


def render_rain(data: dict, lang: str):
    """A rain-forecast answer in the reply language.

    The probability comes only from the API (Open-Meteo daily
    precipitation_probability_max). The plain reading is a threshold,
    never a guess: >= 60% "barish hogi", 30-59% "ho sakti hai",
    < 30% "imkan kam hai". Native-script Pak codes return None.
    """
    if lang not in RENDER_LANGS:
        return None
    place = data["place"]
    prob = data["prob"]
    if prob >= 60:
        reading = {"en": "Rain is likely today.",
                   "ur": "آج بارش ہوگی۔"}.get(lang)
        if reading is None:
            reading = "Aaj barish hogi."
    elif prob >= 30:
        reading = {"en": "Rain is possible today.",
                   "ur": "آج بارش ہو سکتی ہے۔"}.get(lang)
        if reading is None:
            reading = "Aaj barish ho sakti hai."
    else:
        reading = {"en": "Rain is unlikely today.",
                   "ur": "آج بارش کا امکان کم ہے۔"}.get(lang)
        if reading is None:
            reading = "Aaj barish ka imkan kam hai."
    if lang == "en":
        return (f"{place}: {prob}% chance of rain today. {reading}")
    if lang == "ur":
        return f"{place} میں آج بارش کا امکان {prob}% ہے۔ {reading}"
    if lang == "ps-Latn":
        return f"da {place} barish imkan {prob}% {reading}"
    return f"{place} mein aaj barish ka imkan {prob}% hai. {reading}"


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
    # Round 2 canons (curated table + definitional extractor).
    "ACE inhibitor": "ACE inhibitor group ki blood pressure ki dawai",
    "ARB": "ARB group ki blood pressure ki dawai",
    "H2 blocker": "H2 blocker — acidity ki dawai",
    "sulfonylurea": "sulfonylurea group ki sugar ki dawai",
    "thiazide": "thiazide — peshab aur blood pressure ki dawai",
    "loop diuretic": "loop diuretic — peshab ki dawai",
    "thyroid hormone": "thyroid hormone ki dawai",
    "opioid": "opioid — dard ki dawai",
    "leukotriene antagonist": "dama ki dawai (leukotriene antagonist)",
    "antiemetic": "ulti aur michli ki dawai",
    "antiprotozoal": "antiprotozoal dawai",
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
    # Round 2 canons (curated table + definitional extractor).
    "ACE inhibitor": "اے سی ای انہیبیٹر گروپ کی بلڈ پریشر کی دوائی",
    "ARB": "اے آر بی گروپ کی بلڈ پریشر کی دوائی",
    "H2 blocker": "ایچ 2 بلاکر — ایسیڈٹی کی دوائی",
    "sulfonylurea": "سلفونیل یوریا گروپ کی شوگر کی دوائی",
    "thiazide": "تھائیازائیڈ — پیشاب اور بلڈ پریشر کی دوائی",
    "loop diuretic": "لوپ ڈائیوریٹک — پیشاب کی دوائی",
    "thyroid hormone": "تھائیرائیڈ ہارمون کی دوائی",
    "opioid": "اوپیوئڈ — درد کی دوائی",
    "leukotriene antagonist": "دمہ کی دوائی",
    "antiemetic": "الٹی اور متلی کی دوائی",
    "antiprotozoal": "اینٹی پروٹوزوئل دوائی",
}


# The doctor warning for RESEARCH-medicine answers (the pack carries
# its own disclaimers in data/medicines.json). Part (d) of the
# four-part medicine standard — prominent, in the reply language.
MEDICINE_WARNING = {
    "en": ("Important: take this medicine ONLY after consulting a "
           "doctor or pharmacist. Do not use it without their advice "
           "— it can be harmful."),
    "ur-Latn": ("Zaroori baat: ye dawai SIRF doctor ya pharmacist ki "
                "salah ke baad hi lein. Bina salah ke bilkul na "
                "khayen — ye nuqsan pahuncha sakti hai."),
    "ur": ("ضروری بات: یہ دوائی صرف ڈاکٹر یا فارماسسٹ کی صلاح کے "
           "بعد ہی لیں۔ بغیر صلاح کے بالکل نہ کھائیں — یہ نقصان "
           "پہنچا سکتی ہے۔"),
}


def medicine_warning(lang: str) -> str:
    """The doctor warning (part (d) of the four-part medicine
    standard) in the reply language. Public: the pipeline appends it
    to a drug summary that has no class to render (ranitidine)."""
    if lang in ("pa-Latn", "sd-Latn", "ps-Latn", "bal-Latn", "skr-Latn"):
        return MEDICINE_WARNING["ur-Latn"]
    return MEDICINE_WARNING.get(lang, MEDICINE_WARNING["en"])


def render_research_medicine(title: str, classes: list, lang: str,
                             detail: dict | None = None,
                             summary: str | None = None):
    """A researched generic-drug answer in the reply language.

    THE FOUR-PART MEDICINE STANDARD (owner's order 2026-12-13
    ~19:04 PKT): every medicine answer MUST tell (a) what it is /
    which group, (b) WHY it is used, (c) WHO it is for, (d) a CLEAR
    doctor/pharmacist warning — take ONLY after consulting a doctor.
    General information only, NO dosage anywhere.

    title is the Wikipedia article title (the generic name, e.g.
    'Amoxicillin'); classes are the drug-class words extracted from
    the summary (e.g. ['penicillin', 'antibiotic']); detail is the
    curated-table entry (verified use + who-it-is-for) when the
    generic is in data/generic_classes.json; summary is the 2-sentence
    Wikipedia lead, quoted as the (b) evidence when no table detail
    exists. Returns None when no class was found — the caller then
    quotes the summary instead of guessing a group."""
    if lang not in RENDER_LANGS or not classes:
        return None
    title = title.strip()
    warning = medicine_warning(lang)
    if lang == "en":
        if "penicillin" in classes and "antibiotic" in classes:
            head = f"{title} is a penicillin-group antibiotic."
        else:
            head = f"{title} is a {classes[0]} medicine."
        if detail:
            return (f"{head} It is used for {detail['use']}. "
                    f"It is for {detail['for']}. {warning}")
        body = f"{head} "
        if summary:
            # Research gate (FC-118, 2026-12-15, Rule 4): the summary
            # is quoted as evidence WITHOUT naming its provider —
            # no "According to Wikipedia" in chat.
            body += f"{summary} "
        body += ("It is for people whose doctor has prescribed it "
                 "for their condition — the doctor decides who "
                 f"should use it and why. {warning}")
        return body
    group_ur = _CLASS_UR.get(classes[0], classes[0])
    if lang == "ur":
        group_script = _CLASS_SCRIPT.get(classes[0], classes[0])
        if "penicillin" in classes and "antibiotic" in classes:
            head = f"{title} پینسلین گروپ کی اینٹی بایوٹک ہے۔"
        else:
            head = f"{title} {group_script} ہے۔"
        if detail:
            return (f"{head} یہ {detail['use_script']} کے لیے استعمال "
                    f"ہوتی ہے۔ یہ ان لوگوں کے لیے ہے {detail['for_script']}۔ "
                    f"{warning}")
        body = f"{head} "
        if summary:
            # Research gate (FC-118, 2026-12-15, Rule 4): no provider
            # named in chat — the summary is quoted without
            # "ویکیپیڈیا کے مطابق".
            body += f"{summary} "
        body += ("یہ ان لوگوں کے لیے ہوتی ہے جن کے لیے ڈاکٹر نے یہ "
                 f"تجویز کی ہو — ڈاکٹر ہی طے کرے گا۔ {warning}")
        return body
    # Roman Urdu + Roman Pak codes (documented fallback, same as the
    # pack render — understood across Pakistan).
    if "penicillin" in classes and "antibiotic" in classes:
        if lang == "ps-Latn":
            head = f"{title} penicillin group ki antibiotic {_IS[lang]}."
        else:
            head = f"{title} penicillin group ki antibiotic hai."
    else:
        if lang == "ps-Latn":
            head = f"{title} {group_ur} {_IS[lang]}."
        else:
            head = f"{title} {group_ur} hai."
    if detail:
        return (f"{head} Ye {detail['use_ur']} ke liye use hoti hai. "
                f"Ye un logon ke liye hoti hai {detail['for_ur']}. "
                f"{warning}")
    body = f"{head} "
    if summary:
        # Research gate (FC-118, 2026-12-15, Rule 4): no provider
        # named in chat — the summary is quoted without
        # "Wikipedia ke mutabiq".
        body += f"{summary} "
    body += ("Ye un logon ke liye hoti hai jin ke liye doctor ne ye "
             f"tajweez ki ho — doctor hi tay karega. {warning}")
    return body


def render_research_summary(subject: str, summary: str, lang: str):
    """A researched general-fact answer in the reply language.

    Research gate (FC-118, 2026-12-15, Rules 3-5): the summary is
    stated directly as the answer — never framed as a dump ("X ke
    baare mein: <web text>") and never with a source line. The old
    lead-in was the dump marker the owner reported (FC-112/FC-118).
    The summary itself is quoted English from Wikipedia (the source
    text is not translated — the server has no translation engine for
    arbitrary prose, and inventing one would be a lie). Native-script
    Pak codes return None (honest limitation instead of an English
    answer)."""
    if lang not in RENDER_LANGS:
        return None
    return summary
