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
    r"|([a-z][a-z ]+?) (?:mein|main|me) (?:mausam|mosam)\b"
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
                return place.strip()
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
        geo = _get_json(http, _GEO_URL,
                        {"name": place, "count": 1, "language": "en",
                         "format": "json"}, deadline)
        if not geo or not geo.get("results"):
            return None
        loc = geo["results"][0]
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


def get_weather(place: str, client=None):
    """Current weather for a place. Returns a dict or None."""
    deadline = time.monotonic() + config.RESEARCH_DEADLINE_S
    http, owned = (client, False) if client is not None else (
        http_client.make_client(config.RESEARCH_TIMEOUT_S), True)
    try:
        geo = _get_json(http, _GEO_URL,
                        {"name": place, "count": 1, "language": "en",
                         "format": "json"}, deadline)
        if not geo or not geo.get("results"):
            return None
        loc = geo["results"][0]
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
            "place": loc.get("name", place),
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
