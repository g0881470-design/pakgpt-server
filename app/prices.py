"""Live current-price path (owner order 2026-12-14 ~07:48 PKT, F-A).

"Aaj gold ka price kia hy" returned Dec 12-13 HEADLINES instead of
today's price. A "what is the price/value today" question must
return the CURRENT value with today's date — never old headlines,
never a guess.

DESIGN (by class — all current-price/value questions: gold, dollar,
petrol, stocks, crypto, silver):
  1. detect_price_question() — a commodity word + a price word
     (price/rate/qeemat/kitne ka) or commodity + "aaj" + question.
  2. research_price() — live search for "<commodity> price today",
     then EXTRACT the value from the freshest sources (dated today
     or yesterday, PKT). The value is the amount nearest a unit
     phrase ("per ounce", "per tola", "per litre"); the largest $
     amount wins when several appear (a change of "$10" is not the
     price of "$3,753.80").
  3. Freshness is strict: a price is only a price TODAY. No source
     dated today/yesterday -> no price given, and the reply is an
     honest in-language "aaj ka price nahi mil saka" — NEVER the
     news branch (headlines) and NEVER the KB's old "I do not guess
     prices" entry (which is English anyway).
  4. Prices cache 15 minutes ("price:" key) — fresh enough for a
     price, fast on repeats.

Own engine: the detection, extraction and rendering are ours; the
numbers come only from the fetched sources (never invented).
"""
from __future__ import annotations

import re
import time
from datetime import date

from . import cache, research, search
from .research_engine import parse_date

PRICE_TTL_S = 900  # 15 minutes

# commodity -> (english search subject, Roman Urdu name, Urdu-script name)
COMMODITIES = {
    "gold": ("gold price today", "sona", "سونا"),
    "sona": ("gold price today", "sona", "سونا"),
    "dollar": ("US dollar to PKR exchange rate today", "dollar", "ڈالر"),
    "usd": ("US dollar to PKR exchange rate today", "dollar", "ڈالر"),
    "euro": ("euro to PKR exchange rate today", "euro", "یورو"),
    "pound": ("British pound to PKR exchange rate today", "pound", "پاؤنڈ"),
    "petrol": ("petrol price Pakistan today", "petrol", "پٹرول"),
    "diesel": ("diesel price Pakistan today", "diesel", "ڈیزل"),
    "bitcoin": ("bitcoin price today", "bitcoin", "بٹ کوائن"),
    "btc": ("bitcoin price today", "bitcoin", "بٹ کوائن"),
    "ethereum": ("ethereum price today", "ethereum", "ایتھیریم"),
    "eth": ("ethereum price today", "ethereum", "ایتھیریم"),
    "silver": ("silver price today", "chandi", "چاندی"),
    "chandi": ("silver price today", "chandi", "چاندی"),
    "wheat": ("wheat price Pakistan today", "gandum", "گندم"),
    "gandum": ("wheat price Pakistan today", "gandum", "گندم"),
    "sugar": ("sugar price Pakistan today", "cheeni", "چینی"),
    "cheeni": ("sugar price Pakistan today", "cheeni", "چینی"),
    "flour": ("flour price Pakistan today", "aata", "آٹا"),
    "aata": ("flour price Pakistan today", "aata", "آٹا"),
    "rice": ("rice price Pakistan today", "chawal", "چاول"),
    "chawal": ("rice price Pakistan today", "chawal", "چاول"),
    "onion": ("onion price Pakistan today", "piyaz", "پیاز"),
    "piyaz": ("onion price Pakistan today", "piyaz", "پیاز"),
    "tomato": ("tomato price Pakistan today", "tamatar", "ٹماٹر"),
    "tamatar": ("tomato price Pakistan today", "tamatar", "ٹماٹر"),
    "chicken": ("chicken price Pakistan today", "chicken", "چکن"),
    "cement": ("cement price Pakistan today", "cement", "سیمنٹ"),
    "steel": ("steel price Pakistan today", "steel", "سٹیل"),
}
_PRICE_WORDS = {"price", "rate", "qemat", "qeemat", "kimat", "keemat",
                "bhaav", "bhav", "bhao", "value", "kitne", "kitna",
                "kitni", "qimat"}
# NOTE: "kya"/"kia" are NOT price words — "Gold kya hota hai?" is a
# factual question about gold, not a price question. "Aaj gold kya
# hai" is caught by the "aaj" rule below instead.
_UNITS = ["per ounce", "per tola", "per 10 gram", "per gram",
          "per kilogram", "per kg", "per litre", "per liter",
          "per barrel", "per share"]
_AMOUNT_RE = re.compile(
    r"\$\s*[\d,]+(?:\.\d{1,2})?"
    r"|(?:Rs\.?|PKR\.?|PKR)\s*[\d,]+(?:\.\d{1,2})?"
    r"|[\d,]+(?:\.\d{1,2})?\s*(?:rupees|Rs\.?)")
_UNIT_RE = re.compile(r"(per (?:ounce|tola|10 gram|gram|kilogram|kg|litre|liter|barrel|share))",
                      re.I)


def detect_price_question(message: str):
    """-> (commodity_key, search_subject) or None.

    A price question is a commodity word + a price word, or a
    commodity + "aaj" + a question word ("Aaj gold kya hai" means
    today's gold price in the owner's daily use)."""
    low = (message or "").lower()
    words = set(re.findall(r"[a-z]+", low))
    commodity = None
    for key in COMMODITIES:
        if re.search(r"\b" + re.escape(key) + r"\b", low):
            commodity = key
            break
    if commodity is None:
        return None
    if words & _PRICE_WORDS:
        return commodity, COMMODITIES[commodity][0]
    if "aaj" in words and words & {"kya", "kia", "hai", "hy", "kitna",
                                   "kitne", "kaun", "kab"}:
        return commodity, COMMODITIES[commodity][0]
    return None


def _amount_value(amount: str) -> float | None:
    num = re.sub(r"[^\d.]", "", amount.replace(",", ""))
    try:
        return float(num)
    except ValueError:
        return None


def _extract_value(text: str):
    """The price value in a text: amounts near a unit phrase win;
    among them the largest $ amount (a "$10 rise" is not the price),
    else the first Rs amount. Returns (display, unit) or None."""
    if not text:
        return None
    cands = []
    for m in _AMOUNT_RE.finditer(text):
        amt = m.group(0).strip()
        val = _amount_value(amt)
        if val is None or val <= 0:
            continue
        window = text[max(0, m.start() - 40):m.end() + 40].lower()
        unit_m = _UNIT_RE.search(window)
        unit = unit_m.group(1).lower() if unit_m else ""
        near_unit = bool(unit_m)
        cands.append((amt, val, unit, near_unit))
    if not cands:
        return None
    near = [c for c in cands if c[3]]
    pool = near if near else cands
    dollars = [c for c in pool if c[0].startswith("$")]
    if dollars:
        best = max(dollars, key=lambda c: c[1])
    else:
        best = pool[0]
    display = best[0]
    if display.startswith("$"):
        display = "$" + display[1:].replace(" ", "")
    return display, best[2]


def research_price(commodity: str, subject: str, client=None,
                   deadline: float | None = None):
    """Live price for a commodity. Returns a dict or None when no
    fresh (today/yesterday) source carries a value. The 1-day window
    absorbs the UTC/PKT shift (the server clock is UTC, the user is
    PKT +5h)."""
    cache_key = "price:" + subject.lower()
    cached = cache.RESEARCH_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached) if cached else None
    if deadline is None:
        deadline = time.monotonic() + 10
    hits = search.collect_sources(subject, client=client, deadline=deadline)
    today = date.today()
    newest = None
    texts = []  # (text, publisher) from fresh hits only
    for _prio, _origin, hit in hits:
        hit_dates = [parse_date(s.get("published"))
                     for s in hit.get("sources") or []]
        hit_dates = [d for d in hit_dates if d is not None]
        if not hit_dates:
            continue
        if min((today - d).days for d in hit_dates) > 1:
            continue  # no fresh source in this hit
        newest = max(hit_dates) if newest is None else max(newest, max(hit_dates))
        publisher = ((hit.get("sources") or [{}])[0].get("publisher") or ""
                     or hit.get("origin", ""))
        if hit.get("answer"):
            texts.append((hit["answer"], publisher))
        for res in hit.get("results") or []:
            t = res.get("content") or res.get("snippet") or ""
            if t.strip():
                texts.append((t, publisher))
    result = None
    for text, pub in texts:
        got = _extract_value(research.sanitize_fetched_text(text))
        if got:
            display, unit = got
            result = {"commodity": commodity, "value": display,
                      "unit": unit,
                      "date": newest.strftime("%d %b %Y") if newest else "",
                      # The quality gate's no_invention rule requires
                      # a "published" date on >= 1 source for any
                      # research_* origin — without it the gate fails
                      # the price reply (live 2026-12-14 ~08:15 PKT
                      # follow-up: the claim fix alone was not enough).
                      "sources": [{"title": pub or "Tavily",
                                   "publisher": pub or "Tavily",
                                   "published": newest.strftime("%Y-%m-%d")
                                   if newest else ""}],
                      # The snippet the value came from: the pipeline
                      # sets it as the Retrieval's evidence, so the
                      # reasoning stage's research-claim guard
                      # (stage 4) and the quality gate's
                      # claim-in-evidence check can verify it. Without
                      # this, stage 4 replaced the price reply with
                      # the dead-end (live 2026-12-14 ~08:15 PKT:
                      # every price question dead-ended even though
                      # the lookup had succeeded).
                      "evidence": research.sanitize_fetched_text(text)[:400]}
            break
    cache.RESEARCH_CACHE.set(cache_key, dict(result) if result else {},
                             PRICE_TTL_S)
    return result


def render_price(found: dict, lang: str) -> str:
    """The price reply in the user's language, with today's date."""
    _subject, name_ur, name_script = COMMODITIES[found["commodity"]]
    value = found["value"]
    unit = (" " + found["unit"]) if found.get("unit") else ""
    date_str = found.get("date") or ""
    src = (found.get("sources") or [{}])[0].get("publisher") or ""
    suffix = f" ({date_str} — {src})" if date_str else ""
    if lang == "ur":
        return f"آج {name_script} کی قیمت {value}{unit} ہے۔{suffix}"
    if lang == "en":
        return f"Today's {name_ur} price is {value}{unit}.{suffix}"
    return f"Aaj {name_ur} ka price {value}{unit} hai.{suffix}"


def no_price_text(lang: str, commodity: str) -> str:
    """Honest in-language limitation when no fresh price is found —
    never headlines, never a guess."""
    _subject, name_ur, name_script = COMMODITIES[commodity]
    if lang == "ur":
        return (f"آج {name_script} کی قیمت ابھی نہیں مل سکی — تھوڑی دیر "
                f"بعد دوبارہ پوچھیں۔")
    if lang == "en":
        return (f"I could not get today's {name_ur} price right now — "
                f"please ask again in a little while.")
    return (f"Aaj {name_ur} ka price abhi nahi mil saka — thodi der "
            f"baad dobara poochein.")
