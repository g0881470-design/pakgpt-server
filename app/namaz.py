"""Namaz (prayer) times — AlAdhan API (free, no key, no account).

FL-02 Q97 (2026-12-14): "Namaz ka time kya hai?" was answered by
the research path with a garbled mixed-language dump AND India
times as the unlabelled default for a Pakistan user. Namaz times
are location-specific: this module fetches them for a Pakistan
city (Lahore is the default when the user names no city, labelled
as such in the reply) and renders a clean five-time list in the
user's language — Fajr, Dhuhr, Asr, Maghrib, Isha.

Method 1 (University of Islamic Sciences, Karachi) is the
Pakistan calculation method. Numbers come only from the API
response, never invented; a failed lookup is an honest limitation.
"""
import re
import time

from . import cache as cache_mod
from . import config, http_client

_ALADHAN_URL = "https://api.aladhan.com/v1/timingsByCity"
_METHOD = 1  # University of Islamic Sciences, Karachi (Pakistan)

# Pakistan cities the detector recognises (lowercase, ASCII forms).
_CITIES = [
    "lahore", "karachi", "islamabad", "rawalpindi", "faisalabad",
    "multan", "peshawar", "quetta", "hyderabad", "gujranwala",
    "sialkot", "bahawalpur", "sargodha", "abbottabad", "murree",
    "mardan", "sukkur", "larkana", "sheikhupura", "jhang",
    "gujrat", "kasur", "sahiwal", "okara", "wah cantt", "wah",
    "dera ghazi khan", "dera ismail khan", "kohat", "bannu",
    "muzaffarabad", "gilgit", "skardu", "chiniot", "kamalia",
]
_DEFAULT_CITY = "Lahore"

# A namaz-TIMES question: "namaz" (or a prayer name) + a time word.
# Spelling tolerance: "auqat"/"oqat"/"awqat" for "auqaat" (FL-02
# Q97-V3 "Aaj ki namaz ke auqat batao" dead-ended on the spelling).
_NAMAZ_RE = re.compile(
    r"\b(namaz|namaaz|salah|salaat|fajr|fajar|dhuhr|zuhr|asr|"
    r"maghrib|isha|esha)\b", re.I)
_TIME_RE = re.compile(
    r"\b(time|waqt|wakt|auqaat|auqat|oqat|awqat|timing|kab|"
    r"kya hai|batao|kitne baje|kis waqt)\b", re.I)


def detect_namaz_question(message: str):
    """-> city name, "" (bare — use the default city), or None.

    A namaz-times question is a namaz/prayer word + a time word.
    A bare "namaz" with no time word is NOT a times question
    ("Namaz kya hai?" is a definition — the KB/research answers
    it). The city is the first recognised Pakistan city in the
    message; "" means no city was named.
    """
    text = message or ""
    if not _NAMAZ_RE.search(text):
        return None
    if not _TIME_RE.search(text):
        return None
    low = " " + text.lower() + " "
    for city in _CITIES:
        if " " + city + " " in low or low.strip().startswith(city + " "):
            return city.title()
    return ""


def get_times(city: str, client=None):
    """Prayer times for a city. Returns a dict or None."""
    city = (city or _DEFAULT_CITY).strip() or _DEFAULT_CITY
    cache_key = "namaz:" + city.lower()
    cached = cache_mod.NEWS_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached) if cached else None
    deadline = time.monotonic() + config.RESEARCH_DEADLINE_S
    http, owned = (client, False) if client is not None else (
        http_client.make_client(config.RESEARCH_TIMEOUT_S), True)
    try:
        try:
            r = http.get(_ALADHAN_URL, params={
                "city": city, "country": "Pakistan",
                "method": _METHOD}, timeout=10)
        except Exception:
            cache_mod.NEWS_CACHE.set(cache_key, None, 3600)
            return None
        if r.status_code != 200:
            cache_mod.NEWS_CACHE.set(cache_key, None, 3600)
            return None
        try:
            data = r.json().get("data") or {}
        except Exception:
            cache_mod.NEWS_CACHE.set(cache_key, None, 3600)
            return None
        timings = data.get("timings") or {}
        need = ["Fajr", "Dhuhr", "Asr", "Maghrib", "Isha"]
        if not all(timings.get(k) for k in need):
            cache_mod.NEWS_CACHE.set(cache_key, None, 3600)
            return None
        today = time.strftime("%Y-%m-%d", time.gmtime())
        out = {
            "city": city,
            "date": (data.get("date") or {}).get("readable") or today,
            "timings": {k: timings[k] for k in need},
            "sources": [{"title": "AlAdhan",
                         "url": "https://aladhan.com/",
                         "published": today,
                         "publisher": "AlAdhan"}],
        }
        cache_mod.NEWS_CACHE.set(cache_key, out, 3600)
        return out
    finally:
        if owned:
            http.close()


def render_times(found: dict, lang: str) -> str:
    """A clean five-time list in the reply language."""
    city = found["city"]
    date = found["date"]
    t = found["timings"]
    if lang == "ur":
        lines = [
            f"آج {city} میں نماز کے اوقات ({date}):",
            f"فجر: {t['Fajr']}",
            f"ظہر: {t['Dhuhr']}",
            f"عصر: {t['Asr']}",
            f"مغرب: {t['Maghrib']}",
            f"عشاء: {t['Isha']}",
        ]
        return "\n".join(lines)
    if lang == "en":
        lines = [
            f"Today's prayer times in {city} ({date}):",
            f"Fajr: {t['Fajr']}",
            f"Dhuhr: {t['Dhuhr']}",
            f"Asr: {t['Asr']}",
            f"Maghrib: {t['Maghrib']}",
            f"Isha: {t['Isha']}",
        ]
        return "\n".join(lines)
    # ur-Latn and the Pak Latin codes share the Roman Urdu list.
    lines = [
        f"Aaj {city} mein namaz ke auqaat ({date}):",
        f"Fajr: {t['Fajr']}",
        f"Dhuhr: {t['Dhuhr']}",
        f"Asr: {t['Asr']}",
        f"Maghrib: {t['Maghrib']}",
        f"Isha: {t['Isha']}",
    ]
    return "\n".join(lines)
