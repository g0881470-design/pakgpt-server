"""Live weather — Open-Meteo (free, no key, no account).

The v1.16.14 live test found "weather misrouted as greeting":
"Mausam kaisa hai?" matched the router's "kaisa hai" greeting phrase.
The router guard lives in router.py; this module answers the question
itself: geocoding + current weather from Open-Meteo, rendered in the
user's language by translator.render_weather.

Rules (same as research): fetched data is untrusted, numbers come only
from the API response (never invented), a failed lookup is an honest
limitation, and the answer carries a dated source (Open-Meteo).
"""
import re
import time

from . import config, http_client

_GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Urdu-script Pakistani city names -> Latin, for the geocoder.
# The geocoder takes a Latin name; the display name stays in the
# user's script (see _display_place). Only the cities the batteries
# and the common questions use; anything else falls through to a
# character-level transliteration.
_UR_CITY_LATIN = {
    "لاہور": "Lahore", "کراچی": "Karachi", "اسلام آباد": "Islamabad",
    "ملتان": "Multan", "پشاور": "Peshawar", "کوئٹہ": "Quetta",
    "حیدرآباد": "Hyderabad", "فیصل آباد": "Faisalabad",
    "راولپنڈی": "Rawalpindi", "مری": "Murree", "سکردو": "Skardu",
    "چترال": "Chitral", "ناران": "Naran", "کاغان": "Kaghan",
    "ہنزہ": "Hunza", "سیالکوٹ": "Sialkot", "گوجرانوالہ": "Gujranwala",
    "بہاولپور": "Bahawalpur", "ایبٹ آباد": "Abbottabad",
    "کوئٹہ": "Quetta", "گلگت": "Gilgit",
}

_TIME_WORDS = {"kal", "aaj", "parson", "abhi", "today", "tomorrow"}


# Pakistani places the Open-Meteo geocoder misses or mis-resolves
# (live 2026-12-15: "Naran" -> Hongor, Mongolia; "Hunza" -> Hunza,
# Iran — the Pakistani towns are absent from its results). The
# coordinates are the towns themselves (Naran town, Karimabad in
# Hunza), so the forecast is the right valley's weather — a real
# API value at the right coordinates, never an invented one.
_PAK_COORDS = {
    "naran": (34.9055, 73.6506, "Naran"),
    "hunza": (36.3144, 74.6577, "Hunza"),
}


def _resolve_loc(place, http, deadline):
    """(latitude, longitude, name, country) for a place: hardcoded
    Pakistani coordinates first, else the geocoder's first result."""
    name = _geo_name(place)
    key = name.strip().lower()
    if key in _PAK_COORDS:
        lat, lon, disp = _PAK_COORDS[key]
        return {"latitude": lat, "longitude": lon, "name": disp,
                "country": "Pakistan"}
    geo = _get_json(http, _GEO_URL,
                    {"name": name, "count": 1,
                     "language": "en", "format": "json"}, deadline)
    if not geo or not geo.get("results"):
        return None
    return geo["results"][0]


def _geo_name(place):
    """The name to send to the geocoder: Latin, never a time word."""
    place = (place or "").strip()
    if place in _UR_CITY_LATIN:
        return _UR_CITY_LATIN[place]
    if any("\u0600" <= ch <= "\u06ff" for ch in place):
        # Unknown Urdu-script place: strip the script to its Latin
        # shape via the router's word table is overkill here — the
        # geocoder accepts the name as-is in most cases; fall back
        # to the raw name and let the API decide.
        return place
    return place


# WMO weather codes -> plain condition words (English / Roman Urdu).
_CONDITIONS = {
    0: ("clear sky", "saaf aasman"),
    1: ("mostly clear", "takreeban saaf"),
    2: ("partly cloudy", "halke badal"),
    3: ("cloudy", "badal"),
    45: ("foggy", "dhund"),
    48: ("foggy", "dhund"),
    51: ("light drizzle", "halki boondabandi"),
    53: ("drizzle", "boondabandi"),
    55: ("heavy drizzle", "tez boondabandi"),
    61: ("light rain", "halki barish"),
    63: ("rain", "barish"),
    65: ("heavy rain", "tez barish"),
    71: ("light snow", "halki barf"),
    73: ("snow", "barf"),
    75: ("heavy snow", "tez barf"),
    80: ("light rain showers", "halki barish"),
    81: ("rain showers", "barish"),
    82: ("heavy rain showers", "tez barish"),
    95: ("thunderstorm", "toofan"),
    96: ("thunderstorm with hail", "toofan aur ole"),
    99: ("thunderstorm with hail", "toofan aur ole"),
}

_WEATHER_EN_RE = re.compile(
    r"weather (?:in|of|at|for) ([a-z][a-z ]+?)[?.,!]*$"
    r"|how (?:is|is the) weather (?:in |like in )?([a-z][a-z ]+?)[?.,!]*$"
    r"|what(?:'s| is) the weather (?:in |like in )?([a-z][a-z ]+?)[?.,!]*$"
    r"|temperature (?:in|of) ([a-z][a-z ]+?)[?.,!]*$")
_WEATHER_UR_RE = re.compile(
    r"([a-z][a-z ]+?) (?:ka|ki|ke) (?:mausam|mosam)\b"
    r"|([a-z][a-z ]+?) (?:ka|ki|ke) weather\b"
    r"|([a-z][a-z ]+?) (?:mein|main|me) (?:aaj |kal |abhi )?(?:mausam|mosam)\b"
    # Trailing city (discipline CD-SHORT-20, 2026-12-15): "Aaj mosam
    # kaisa hai Lahore mein?" — the city comes AFTER the question.
    # This alternative MUST precede the group-less "mausam kaisa
    # hai" one below, or the engine takes that match first and the
    # city is never captured.
    r"|(?:mausam|mosam) (?:kaisa|kesa) hai (?:[a-z]+ )*?([a-z]+) (?:mein|main|me)\b"
    r"|(?:mausam|mosam) (?:kaisa|kesa|kaisa hai)\b")
_WEATHER_BARE_RE = re.compile(
    r"^\s*((?:mausam|mosam) kaisa hai|(?:mausam|mosam) kesa hai|how is the weather|"
    r"what is the weather|what's the weather)\s*[?.!]*\s*$")
# Rain forecast — "Karachi mein aaj barish hogi?" (100-question
# battery #52: the honest limitation — "barish" was not even a
# weather trigger). Place + "will it rain" phrasing.
_RAIN_RE = re.compile(
    r"([a-z][a-z ]+?) (?:mein|main|me) (?:aaj |kal )?barish\b"
    r"|barish (?:hogi|hoga|hogaa|ka imkan)\b"
    r"|will it rain (?:in |at )?([a-z]+)(?: today| tomorrow)?[?.,!]*$"
    r"|rain (?:in |at )?([a-z][a-z ]+?) (?:today|tomorrow)\b")


def detect_weather_question(message: str):
    """-> (place_or_None) or None when this is not a weather question.

    place None means "weather, but no city given" — the caller asks
    which city instead of guessing one."""
    norm = message.strip().lower()
    # "kis mausam mein" is a SEASON question ("kis mausam mein gandum
    # boi jati hai?"), not a weather question — the KB answers it.
    # Round-8 merge live check 2026-12-14: the bare-"mausam" fallback
    # below ate that question and the pipeline asked "Kis sheher ka
    # mausam poochna hai?" instead. A real weather question never
    # contains "kis mausam" or "mausam mein".
    if re.search(r"\bkis (?:mausam|mosam)\b", norm) or \
            re.search(r"\b(?:mausam|mosam) (?:mein|main|me)\b", norm):
        return None
    # Urdu script: "لاہور کا موسم کیسا ہے؟" / "وہاں کا موسم کیسا ہے؟".
    # Deploy E — the weather path was Latin-only, so an Urdu-script
    # weather question never fired (PREF-03/MP-02/MP-08).
    if "موسم" in message:
        m = re.search(r"([\u0600-\u06FF]+) (?:کا|کی|میں) موسم\b",
                      message)
        if m:
            place = m.group(1)
            if place == "وہاں":
                return ""
            return place
        if re.search(r"موسم (?:کیسا|کیسی|کب|کیا)\b", message):
            return ""
    if "mausam" in norm or "weather" in norm or "temperature" in norm \
            or "mosam" in norm:
        m = _WEATHER_EN_RE.search(norm)
        if m:
            place = next((g for g in m.groups() if g), None)
            if place:
                return place.strip()
        m = _WEATHER_UR_RE.search(norm)
        if m:
            place = next((g for g in m.groups() if g), None)
            if place and place.strip() not in ("mausam", "mosam", "weather"):
                # Deploy E (PREF-04): a TIME word is not a city —
                # "kal ka mausam" captured "kal" and the geocoder
                # fuzzy-matched it to Kaluga, Russia. A bare time
                # word means "no city given" (the caller falls back
                # to history, then to the home default).
                if place.strip() in _TIME_WORDS:
                    return ""
                return place.strip()
        # Deploy E (MP-05): "Quetta sardiyon mein kaisa mausam
        # hota hai?" — the city LEADS the question, before a season
        # word. The patterns above need "X mein mausam" adjacent,
        # so this shape fell through to the bare-weather ask. A
        # leading capitalised word (not a weather/time/question
        # word) with "mausam" in the message IS the city.
        # NOTE: `message` here is the canonicalized (lowercased)
        # text, so the leading word is matched on `norm`, not on
        # a capital letter.
        _lead = re.match(r"\s*([a-z]+)\b", norm)
        if _lead and _lead.group(1) not in (
                "mausam", "mosam", "mausami", "mausmi", "weather",
                "temperature", "temp", "season", "garmi", "sardi",
                "thand", "barish", "hawa", "dhoop", "badal", "nami",
                "humidity", "aaj", "kal", "aur",
                "what", "how", "is", "the", "kaisa", "kesa"):
            return _lead.group(1)
        if _WEATHER_BARE_RE.search(norm):
            return ""
        # "Mausam kaisa hai?" with no city -> bare weather question.
        # Class fix (merge 2026-12-14 — owner order 2026-12-14 ~07:33 PKT:
        # fix by DESIGN, whole classes). A bare "mausam" is NOT a weather
        # question: "kis mausam mein boi jati hai" (season), "mausam ki
        # tabdeeli" (climate change), "mausami phal" (seasonal fruit),
        # "temperature kya hoti hai" (a concept, not a forecast) must all
        # reach the KB. Only a weather-QUESTION shape counts: mausam/mosam
        # or temperature next to kaisa/kesa/kitna/hoga/hogi.
        if (re.search(r"\b(mausam|mosam)\b[^.?!]{0,40}\b(kaisa|kesa|hoga|hogi)\b", norm)
                or re.search(r"\b(kaisa|kesa)\b[^.?!]{0,40}\b(mausam|mosam)\b", norm)
                or re.search(r"\btemperature\b[^.?!]{0,40}\b(kitna|kitni|kaisa|kesa|hoga|hogi)\b", norm)):
            return ""
        return None
    return None


def detect_rain_question(message: str):
    """-> (place_or_None) or None when this is not a rain question.

    place None means "rain, but no city given" — the caller asks
    which city instead of guessing one.
    """
    norm = message.strip().lower()
    if "barish" not in norm and "rain" not in norm:
        return None
    if not re.search(r"\b(hogi|hoga|hogaa|ka imkan|will it rain|"
                     r"rain today|rain tomorrow)\b", norm):
        return None
    m = _RAIN_RE.search(norm)
    if m:
        place = next((g for g in m.groups() if g), None)
        if place:
            return place.strip()
    return ""


def _get_json(client, url: str, params: dict, deadline: float):
    if time.monotonic() > deadline:
        return None
    try:
        r = client.get(url, params=params)
        if r.status_code == 429:
            # Shared-IP rate limit on the free tier: one retry after the
            # advertised wait (max 5s, inside the deadline).
            wait = r.headers.get("Retry-After")
            try:
                delay = min(5.0, float(wait)) if wait else 1.0
            except ValueError:
                delay = 1.0
            if time.monotonic() + delay < deadline:
                time.sleep(delay)
                r = client.get(url, params=params)
        if r.status_code != 200:
            return None
        return r.json()
    except Exception:
        return None


def get_rain(place: str, client=None):
    """Today's rain probability for a place (Open-Meteo daily
    precipitation_probability_max). Returns a dict or None.

    The probability comes only from the API response — never
    invented. A failed lookup is an honest limitation."""
    deadline = time.monotonic() + config.RESEARCH_DEADLINE_S
    http, owned = (client, False) if client is not None else (
        http_client.make_client(config.RESEARCH_TIMEOUT_S), True)
    try:
        loc = _resolve_loc(place, http, deadline)
        if loc is None:
            return None
        fc = _get_json(http, _FORECAST_URL,
                       {"latitude": loc["latitude"],
                        "longitude": loc["longitude"],
                        "daily": "precipitation_probability_max",
                        "forecast_days": 1,
                        "timezone": "auto"}, deadline)
        if not fc or not fc.get("daily"):
            return None
        probs = fc["daily"].get("precipitation_probability_max") or []
        if not probs or probs[0] is None:
            return None
        today = time.strftime("%Y-%m-%d", time.gmtime())
        return {
            "place": loc.get("name", place),
            "country": loc.get("country", ""),
            "prob": int(probs[0]),
            "sources": [{"title": "Open-Meteo",
                         "url": "https://open-meteo.com/",
                         "published": today,
                         "publisher": "Open-Meteo"}],
        }
    finally:
        if owned:
            http.close()


def detect_tomorrow_question(message: str) -> bool:
    """Tomorrow's weather — "Kal Lahore mein mosam kaisa hoga?" /
    "Aur kal kaisa hoga?" (follow-up, city from history) / "What
    will the weather be like tomorrow?". "Kal" + a weather word, or
    "kal kaisa/kesa hoga" on its own (the weekday handler owns
    "Kal kya hai?" — that is a DAY question, not weather, and does
    not contain a weather word)."""
    norm = (message or "").strip().lower()
    if "tomorrow" in norm and re.search(
            r"\b(weather|mosam|mausam|rain|barish|temperature)\b", norm):
        return True
    if "کل" in (message or "") and "موسم" in (message or ""):
        return True
    if "kal" not in norm:
        return False
    return bool(re.search(
        r"\b(mosam|mausam|weather|barish|rain|temperature)\b", norm)
        or re.search(r"\bkal\b[^.?!]{0,20}\b(kaisa|kesa)\s+(hoga|rahega)\b",
                     norm))


def get_tomorrow(place: str, client=None):
    """Tomorrow's forecast for a place (Open-Meteo daily max/min
    temperature + condition + rain probability). Returns a dict or
    None. forecast_days=2, index 1 is tomorrow. The values come
    only from the API response — never invented."""
    deadline = time.monotonic() + config.RESEARCH_DEADLINE_S
    http, owned = (client, False) if client is not None else (
        http_client.make_client(config.RESEARCH_TIMEOUT_S), True)
    try:
        loc = _resolve_loc(place, http, deadline)
        if loc is None:
            return None
        fc = _get_json(http, _FORECAST_URL,
                       {"latitude": loc["latitude"],
                        "longitude": loc["longitude"],
                        "daily": "temperature_2m_max,temperature_2m_min,"
                                 "weather_code,"
                                 "precipitation_probability_max",
                        "forecast_days": 2,
                        "timezone": "auto"}, deadline)
        if not fc or not fc.get("daily"):
            return None
        daily = fc["daily"]
        tmax = (daily.get("temperature_2m_max") or [None, None])[1]
        tmin = (daily.get("temperature_2m_min") or [None, None])[1]
        codes = daily.get("weather_code") or [None, None]
        probs = daily.get("precipitation_probability_max") or [None, None]
        if tmax is None and tmin is None and codes[1] is None:
            return None
        code = codes[1]
        cond_en, cond_ur = _CONDITIONS.get(code, ("", "")) \
            if code is not None else ("", "")
        today = time.strftime("%Y-%m-%d", time.gmtime())
        return {
            # Display name: the user's own spelling when the place
            # was Urdu script, else the geocoder's canonical name.
            "place": place if any("\u0600" <= ch <= "\u06ff"
                                  for ch in place)
                    else loc.get("name", place),
            "country": loc.get("country", ""),
            "temp_max_c": tmax,
            "temp_min_c": tmin,
            "condition_en": cond_en,
            "condition_ur": cond_ur,
            "rain_prob": probs[1],
            "sources": [{"title": "Open-Meteo",
                         "url": "https://open-meteo.com/",
                         "published": today,
                         "publisher": "Open-Meteo"}],
        }
    finally:
        if owned:
            http.close()


def render_tomorrow(found: dict, lang: str) -> str:
    """One short sentence: tomorrow's weather for the place."""
    place = found.get("place", "")
    cond = found.get("condition_ur") or found.get("condition_en") or ""
    tmax = found.get("temp_max_c")
    tmin = found.get("temp_min_c")
    temp = ""
    if tmax is not None and tmin is not None:
        temp = f", {tmax}°C se {tmin}°C tak"
    elif tmax is not None:
        temp = f", zyada se zyada {tmax}°C"
    if lang == "en":
        return (f"Tomorrow in {place} the weather will be "
                f"{found.get('condition_en') or 'similar'}"
                f"{', high ' + str(tmax) + '°C' if tmax is not None else ''}"
                f"{', low ' + str(tmin) + '°C' if tmin is not None else ''}.")
    if lang == "ur":
        return (f"کل {place} میں موسم {cond or 'ویسا ہی'} رہے گا"
                f"{temp}۔")
    return (f"Kal {place} mein mausam {cond or 'waisa hi'} rahega"
            f"{temp}.")


def get_weather(place: str, client=None):
    """Current weather for a place. Returns a dict or None."""
    deadline = time.monotonic() + config.RESEARCH_DEADLINE_S
    http, owned = (client, False) if client is not None else (
        http_client.make_client(config.RESEARCH_TIMEOUT_S), True)
    try:
        loc = _resolve_loc(place, http, deadline)
        if loc is None:
            return None
        fc = _get_json(http, _FORECAST_URL,
                       {"latitude": loc["latitude"],
                        "longitude": loc["longitude"],
                        "current": "temperature_2m,relative_humidity_2m,"
                                   "weather_code,wind_speed_10m",
                        "timezone": "auto"}, deadline)
        if not fc or not fc.get("current"):
            return None
        cur = fc["current"]
        code = cur.get("weather_code")
        cond_en, cond_ur = _CONDITIONS.get(code, ("", ""))
        today = time.strftime("%Y-%m-%d", time.gmtime())
        return {
            "place": place if any("\u0600" <= ch <= "\u06ff"
                                  for ch in place)
                    else loc.get("name", place),
            "country": loc.get("country", ""),
            "temp_c": cur.get("temperature_2m"),
            "condition_en": cond_en,
            "condition_ur": cond_ur,
            "humidity": cur.get("relative_humidity_2m"),
            "wind_kmh": cur.get("wind_speed_10m"),
            "sources": [{"title": "Open-Meteo",
                         "url": "https://open-meteo.com/",
                         "published": today,
                         "publisher": "Open-Meteo"}],
        }
    finally:
        if owned:
            http.close()
