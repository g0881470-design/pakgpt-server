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

import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone

from . import cache, config, research, search
from .research_engine import parse_date

PRICE_TTL_S = 900  # 15 minutes

# Deploy C (2026-12-15): PINNED PRICE-TRUTH TABLE. The price path
# consults this table FIRST for fuels and metals; live research
# CONFIRMS it, never overrides it with a stray number. The table
# is dated data with an expiry (fuels ~15 days, metals 24 hours),
# never a KB fact and never a frozen number — the stale rule in
# resolve_price governs when it expires. The writer implements the
# code that READS it; the numbers are the parent's, verified
# against Dawn/Geo/Samaa/Tribune (fuels) and live market pages
# (metals). data/price_truth.json is built deterministically from
# staging/new-features/prices/ogra-prices-2026-12-15.json.
_PRICE_TABLE = None
_PRICE_TABLE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "price_truth.json")


def load_price_table():
    """The pinned table (dict, {} when the file is missing — the
    live engine then runs exactly as before Deploy C)."""
    global _PRICE_TABLE
    if _PRICE_TABLE is None:
        try:
            with open(_PRICE_TABLE_PATH, encoding="utf-8") as f:
                _PRICE_TABLE = json.load(f)
        except Exception:
            _PRICE_TABLE = {}
    return _PRICE_TABLE


def table_version():
    """The table version string ("" when no table) — it also
    versions the price cache key, so a table bump invalidates
    every cached fuel/metal price immediately."""
    return str(load_price_table().get("version", ""))


# Alias -> table key (the table keys are canonical: petrol, diesel,
# gold, silver, dollar; COMMODITIES has the same names as aliases).
_CANON_TABLE_KEY = {
    "gold": "gold", "sona": "gold", "sone": "gold",
    "silver": "silver", "chandi": "silver",
    "petrol": "petrol", "diesel": "diesel",
    "dollar": "dollar", "usd": "dollar",
}


def fuel_row(commodity):
    """The table's fuel row for a commodity, or None."""
    table = load_price_table()
    key = _CANON_TABLE_KEY.get(commodity or "")
    row = (table.get("fuels") or {}).get(key or "") if key else None
    return row if isinstance(row, dict) else None


def metal_row(commodity):
    """The table's metal row for a commodity, or None."""
    table = load_price_table()
    key = _CANON_TABLE_KEY.get(commodity or "")
    row = (table.get("metals") or {}).get(key or "") if key else None
    return row if isinstance(row, dict) else None


def currency_row(commodity):
    """The table's currency row for a commodity, or None.
    Deploy G (2026-12-16): a dollar answer ALWAYS carries BOTH the
    interbank rate and the open-market buying/selling rates with
    the effective date + authority — one bare number is a bug (a
    single research source served Rs 275.82 with no market named,
    ~40 paisa below the SBP interbank close)."""
    table = load_price_table()
    key = _CANON_TABLE_KEY.get(commodity or "")
    row = (table.get("currencies") or {}).get(key or "") if key else None
    return row if isinstance(row, dict) else None


def known_wrong_values(commodity):
    """Values the table says must NEVER be served as today's price
    for this commodity (stale rates, hallucinations)."""
    row = (fuel_row(commodity) or metal_row(commodity)
           or currency_row(commodity))
    if not row:
        return []
    return list(row.get("known_wrong_values_never_serve") or [])

# How old a search RESULT may be and still carry a price
# (research_price, per-result filter). 3 days, not 1: fuel prices
# are revised on working days and HOLD over the weekend — the
# Dec 12 OGRA revision (diesel Rs 328) is still the current price
# on Mon Dec 14, but its articles are 2 days old, and the 1-day
# window dropped every snippet carrying Rs 328, leaving only the
# generated Tavily answer (unverified by design) — live
# 2026-12-14 ~13:21 PKT, §15: wrong Rs 353 gone, correct Rs 328
# not returned. The vote's fresh/stale machinery (not the date
# filter) is what stops a genuinely old price winning: history
# rows are marked stale (-5, excluded from the disagreement
# comparison, refused by the stale-only rule), and a value stated
# as today's price gets +2. Gold/crypto move daily, so their
# fresh articles still outvote 2-3-day-old rows the same way.
PRICE_RESULT_MAX_AGE_DAYS = 3

# Vote weight by text age (index = days old): today's texts count
# full, 1-day-old 0.8, 2-day-old 0.6, 3-day-old 0.4. See the
# recency-decay comment in research_price.
_RECENCY_DECAY = (1.0, 0.8, 0.6, 0.4)

# commodity -> (english search subject, Roman Urdu name, Urdu-script name)
COMMODITIES = {
    "gold": ("gold price today", "sona", "سونا"),
    "sona": ("gold price today", "sona", "سونا"),
    # FL-05 (2026-12-14): "sone" is the oblique form ("Aaj 1 tola
    # sone ka rate kya hai?", "Sone ka aaj ka bhav kya hai?") — the
    # \bsona\b regex never matched it, so both dead-ended as GK.
    "sone": ("gold price today", "sona", "سونا"),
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
_PRICE_WORDS = {"price", "prices", "rate", "rates", "qemat", "qeemat",
                "kimat", "keemat", "bhaav", "bhav", "bhao", "value",
                "cost", "costs", "kitne", "kitna", "kitni", "qimat"}
_NEGATION_RE = re.compile(
    r"\b(nahi|nahin|nahiN|not|na|mat|beghair|without|except|siwa)\b")

# NOTE: "kya"/"kia" are NOT price words — "Gold kya hota hai?" is a
# factual question about gold, not a price question. "Aaj gold kya
# hai" is caught by the "aaj" rule below instead.
_UNITS = ["per ounce", "per tola", "per 10 gram", "per gram",
          "per kilogram", "per kg", "per litre", "per liter",
          "per barrel", "per share"]
_AMOUNT_RE = re.compile(
    r"\$\s*[\d,]*\d(?:\.\d{1,2})?"
    r"|(?:Rs\.?|PKR\.?|PKR)\s*[\d,]*\d(?:\.\d{1,2})?"
    r"|[\d,]*\d(?:\.\d{1,2})?\s*(?:rupees|Rs\.?)")
_UNIT_RE = re.compile(r"(per (?:ounce|tola|10 gram|gram|kilogram|kg|litre|liter|barrel|share))",
                      re.I)


def detect_price_questions(message: str):
    """All commodities in a price question, in MESSAGE order:
    "Aaj petrol aur diesel dono ka rate batao" -> [petrol, diesel].
    A price question is a commodity word + a price word, or a
    commodity + "aaj" + a question word ("Aaj gold kya hai" means
    today's gold price in the owner's daily use), or a commodity +
    a STATED price with a confirmation cue ("Chandi $46.02 ki hai,
    sahi hai na?" — the user states a value to be checked).
    Deduplicated by search subject (gold/sona/sone are one lookup).

    NOT a price question (2026-12-15, discipline CD-IRR-05):
    a USAGE question — "Chai mein cheeni kitni dalni chahiye?"
    asks how much sugar to ADD, not sugar's price. When the
    "kitni/kitna/kitne" is followed by a usage verb (dalni, milana,
    pakana, ubalna...) and no explicit price word (price/rate/
    qeemat/bhaav/value) is present, the commodity is an ingredient,
    not a price ask.
    """
    low = (message or "").lower()
    words = set(re.findall(r"[a-z]+", low))
    # A stated-price ask (commodity + amount + confirmation cue)
    # is a price question even with no price word in it. The amount
    # match is case-insensitive: stage_retrieval canonicalizes the
    # message to lowercase ("Rs.332" -> "rs.332") before step 9d,
    # and _AMOUNT_RE itself is case-sensitive.
    _has_stated = (
        re.search(r"\b(sahi hai na|sahi hai|right\?|correct|likha hai|"
                  r"kitne paisay|kitne paise)", low)
        and re.search(_AMOUNT_RE.pattern, message or "", re.IGNORECASE)
        and any(re.search(r"\b" + re.escape(k) + r"\b", low)
                for k in COMMODITIES))
    if not (words & _PRICE_WORDS
            or ("aaj" in words and words & {"kya", "kia", "hai", "hy",
                                            "kitna", "kitne", "kaun",
                                            "kab"})
            or _has_stated):
        return []
    _EXPLICIT_PRICE = {"price", "rate", "qemat", "qeemat", "kimat",
                       "keemat", "bhaav", "bhav", "bhao", "value",
                       "qimat"}
    _USAGE_VERB_RE = re.compile(
        r"\b(kitni|kitna|kitne)\b[^.?!]{0,12}\b(dalni|dalna|dalo|"
        r"daalna|milana|milao|pakana|ubalna|ubalo|banana|lagana)\b")
    if _USAGE_VERB_RE.search(low) and not (words & _EXPLICIT_PRICE):
        return []
    # Deploy E (XR-14): a FUEL-AVERAGE question ("Honda 125 ki
    # petrol average kitni hoti hai?") asks mileage, not the price —
    # unless an explicit price word is present ("average price").
    # Without this the price step answers Rs 311 and the KB's
    # average entry is never reached.
    if "average" in words and not (words & _EXPLICIT_PRICE):
        return []
    hits = []
    for key in COMMODITIES:
        m = re.search(r"\b" + re.escape(key) + r"\b", low)
        if m:
            # Negated mention ("petrol wala nahi", "not petrol") is
            # not a commodity being asked for — skip it (Deploy C,
            # F-A-04: "Diesel ka rate batao, petrol wala nahi"). The
            # negation must sit right NEXT to the commodity: "not
            # petrol, diesel" negates petrol, not diesel.
            _after = low[m.end():m.end() + 20]
            _before = low[max(0, m.start() - 10):m.start()]
            if (_NEGATION_RE.search(_after)
                    or re.search(r"\b(not|nahi|nahin|na|mat)\s*$",
                                 _before)):
                continue
            hits.append((m.start(), key))
    hits.sort()
    out = []
    seen_subjects = set()
    for _pos, key in hits:
        subject = COMMODITIES[key][0]
        if subject in seen_subjects:
            continue
        seen_subjects.add(subject)
        out.append((key, subject))
    return out


def detect_price_question(message: str):
    """-> (commodity_key, search_subject) or None (first commodity)."""
    qs = detect_price_questions(message)
    return qs[0] if qs else None


def _amount_value(amount: str) -> float | None:
    """The numeric value of an amount string. The currency prefix
    is stripped FIRST, with its optional dot: Pakistani sources
    write "Rs.332" (Rs + full stop), and stripping only the letters
    left ".332" — float(".332") is 0.332, so diesel came back as
    "Rs .332" (33 paisa) instead of Rs 332. (Deploy C, live
    2026-12-14.) The dot after Rs/PKR is punctuation, never a
    decimal point — it is removed with the prefix."""
    s = (amount or "").strip()
    s = re.sub(r"^(?:rs|pkr)\.?\s*", "", s, flags=re.I)
    s = re.sub(r"^\$\s*", "", s)
    num = re.sub(r"[^\d.]", "", s.replace(",", ""))
    try:
        return float(num)
    except ValueError:
        return None


# Currency-rate patterns: "1 USD = 277.50 PKR" and "277.50 PKR"
# (the number BEFORE the currency). The generic amount regexes miss
# both — "1 USD = 277.50 PKR" has no Rs/$ before the number, and
# "277.50 PKR" has the currency after it. Without these, the
# extractor fell back to an inverse rate ("PKR 0.76", "1 PKR =
# 0.0036 USD") — live 2026-12-14 ~08:20 PKT, F-A.
_RATE_RE = re.compile(
    r"1\s*(?:USD|EUR|GBP|US Dollar|Euro|British Pound|dollar|euro|pound)"
    r"\s*(?:=|equals?)\s*([\d,]*\d(?:\.\d+)?)\s*"
    r"(?:PKR|Rs\.?|Pakistani Rupees?|Pakistan Rupees?|rupees)", re.I)
_NUM_BEFORE_PKR_RE = re.compile(
    r"([\d,]*\d(?:\.\d+)?)\s*(?:PKR|Pakistani Rupees?|Pakistan Rupees?)", re.I)
# Inverse rate: "1 PKR = 0.0036 USD" (converter pages state the rate
# PKR->USD, not USD->PKR). The USD price is 1 / 0.0036 = Rs 277.78.
# Without this, a dollar question whose sources only state the
# inverse rate returned NOTHING (live 2026-12-14 ~08:50 PKT, F-A:
# dollar + euro fell to "Samajh nahi aaya").
_INVERSE_RATE_RE = re.compile(
    r"1\s*PKR\s*(?:=|equals?)\s*([\d.]+)\s*(USD|EUR|GBP)", re.I)
_INVERSE_CURRENCY = {"USD": ("dollar", "usd"), "EUR": ("euro",),
                     "GBP": ("pound",)}


def _candidates(text: str, min_pkr: float | None = None,
                commodity: str | None = None):
    """All price candidates in a text: (display, value, unit,
    near_unit, fresh, stale, near_com, day_label). day_label is
    the day-of-month label in the amount's own clause (or None) —
    _pick turns it into the supersession rule. Candidates whose
    nearest product is a DIFFERENT fuel (LDO/kerosene/HOBC for a
    diesel/petrol question) are not returned at all: another
    product's price is never the asked price. Rate patterns
    first, then the generic amounts. A PKR value below min_pkr
    is an inverse rate (1 PKR = 0.0036 USD) — skipped for
    currency commodities (dollar/euro/pound); the inverse-rate
    pattern below converts it instead.
    The unit is read ONLY after the amount (<= 20 chars): a unit
    40 chars away belongs to another number (live 2026-12-14
    ~08:50 PKT: "$3,782.90 per gram" — the ounce price with a
    "per gram" stolen from a nearby line).
    fresh_context is True when a current-price marker ("today",
    "now", "latest", today's date) sits within 60 chars of the
    amount — the value stated as today's price, not a history row."""
    out = []
    if not text:
        return out

    # Clause boundaries: a marker belongs to the amount only inside
    # the SAME clause. Without this, "was Rs 378 in November, now
    # Rs 328" stains both ways — "now" leaks forward onto 378 and
    # "November" leaks backward onto 328 (live 2026-12-14 ~12:30
    # PKT: both values came out stale+fresh and the disagreement
    # guard killed a correct price). ":" is NOT a separator — a
    # label ends in a colon ("Nov 2026: Rs 390.79"). A "." counts
    # only when it is NOT a decimal point (a digit on both sides,
    # e.g. "$15.20" — live 2026-12-14 ~12:45 PKT: the decimal in
    # an earlier amount cut the clause window and hid "Gold" from
    # the proximity check).
    _SEPS = (",", ";", "|", "—", "–", "\n", "(", ")")

    def _sep_positions(seg: str) -> list:
        pos = []
        for i, ch in enumerate(seg):
            if ch in _SEPS:
                pos.append(i)
            elif ch == "." and (i + 1 >= len(seg)
                                or not seg[i + 1].isdigit()):
                pos.append(i)
        return pos

    def _back(start: int, n: int) -> str:
        seg = text[max(0, start - n):start]
        cuts = _sep_positions(seg)
        cut = max(cuts) if cuts else -1
        return seg[cut + 1:].lower() if cut >= 0 else seg.lower()

    def _fwd(end: int, n: int) -> str:
        seg = text[end:end + n]
        cuts = _sep_positions(seg)
        cut = min(cuts) if cuts else -1
        return seg[:cut].lower() if cut >= 0 else seg.lower()

    # A CHANGE amount, not a price: "fell $15.20", "rose $15",
    # "down Rs 5", "up Rs 5" — the amount after a change verb is how
    # much the price MOVED, never the price itself. Live 2026-12-14
    # ~12:45 PKT: "Gold fell $15.20 per ounce to $3,753.80" — the
    # $15.20 was extracted as a "per ounce" candidate and the
    # disagreement guard saw a 99.6% spread and returned NO price
    # at all. "up to $3,800" is NOT a change (the "to" breaks it).
    _CHANGE_RE = re.compile(
        r"\b(fell|fall|falls|rose|rise|rises|down|up|gained|lost"
        r"|dropped|climbed|surged|plunged|slipped|jumped|declined"
        r"|increased|decreased|higher|lower)\s+(by\s+)?$")

    def _is_change(start: int, end: int | None = None) -> bool:
        if _CHANGE_RE.search(_back(start, 15)):
            return True
        # "by Rs N" after a change verb in the same clause is the
        # MOVE, not the price: "reduced the price ... by Rs 4, from
        # Rs 332 to Rs 328" — the Rs 4 must never vote (Deploy C:
        # it voted under the canonical unit and tripped the
        # disagreement guard, killing a correct price). A bare
        # "by Rs N" with no change verb in the clause is still kept.
        # The verb may sit a full clause away ("has cut ... by
        # Rs. 5 ... and petrol by Rs. 2" — "cut" is ~78 chars before
        # the Rs. 2), so the verb window is a flat 150 chars, not
        # the clause-cut 60 (the "Rs." dot cut it out). The "by"
        # right before the amount keeps this precise: only an amount
        # directly after "by" is checked.
        if (bool(re.search(r"\bby\s*$", _back(start, 10)))
                and bool(_CHANGE_WORD_RE.search(
                    text[max(0, start - 150):start].lower()))):
            return True
        # The change word AFTER the amount: "diesel sees Rs5
        # decline", "Rs4 cut", "Rs2 drop" — headlines write the move
        # this way, and the Rs5 voted as a Rs 5/litre price (Deploy C
        # live 0/11: "Petrol down Rs2, diesel sees Rs5 decline per
        # litre"). The clause cut protects a real price followed by
        # ", a rise of ..." (the comma ends the window).
        if end is not None:
            return bool(_CHANGE_FOLLOW_RE.search(_fwd(end, 15)))
        return False

    # The OLD value of a "from X to Y" price change: "diesel falls
    # from Rs332 to Rs328" — 332 is the PREVIOUS price, 328 is the
    # current one. Live 2026-12-14 ~13:46 PKT: the vote returned
    # the old Rs 332 because X and Y sit in the same snippet with
    # the same bonuses (same unit window, same fresh markers) and
    # X appears in more texts (every revision article states the
    # old price). Only the PAIR counts: a bare "from Rs313"
    # ("petrol starts from Rs313") is a price, not a change.
    # Round 10 (2026-12-14 ~14:10 PKT): live STILL returned 332 —
    # the "from" value also appears as "down Rs4 to Rs328 from
    # Rs332" / "reduced from Rs332", where no "to" follows it.
    # So a "from" value is old whenever its clause is about a
    # CHANGE (down/reduced/cut/falls/fell/drop/lower...), even
    # with no "to" after it. A bare "starts from Rs313" has no
    # change verb and is still kept.
    _OLD_PRICE_RE = re.compile(r"\bfrom\s+(rs|pkr)?\s*$")
    _TO_AMOUNT_RE = re.compile(r"^\s*to\s+(rs|pkr|\$)?\s*[\d,]")
    _CHANGE_WORD_RE = re.compile(
        r"\b(down|reduced|cut|falls|fell|fall|drop|dropped|lower|"
        r"decreased|declined|slashed)\b")
    # Change words that FOLLOW the amount ("Rs5 decline").
    _CHANGE_FOLLOW_RE = re.compile(
        r"\b(decline|declines|declined|drop|drops|dropped|cut|cuts"
        r"|fall|falls|fell|rise|rises|rose|increase|increases"
        r"|increased|decrease|decreases|decreased|reduction|hike"
        r"|hikes|jump|jumps|surge|surged|plunge|plunged|slip|slipped"
        r"|gained|lost)\b")

    def _is_old_price(start: int, end: int) -> bool:
        if not _OLD_PRICE_RE.search(_back(start, 15)):
            return False
        if _TO_AMOUNT_RE.search(text[end:end + 20].lower()):
            return True
        return bool(_CHANGE_WORD_RE.search(_back(start, 60)))

    # A DIFFERENCE, not a price: "High Speed Diesel is Rs. 160.35
    # below that today" (Shareide FAQ: Rs 160.35 is the gap to the
    # record high, not a price — live 2026-12-15 ~01:20 PKT it
    # tied the true Rs 323 on weight and tripped the disagreement
    # guard, killing every diesel probe). The amount is followed by
    # below/above + a demonstrative or 'the previous/last/...'.
    # A comparison of two prices ("Rs 323, below Rs 328") is NOT
    # matched: 'below' there is followed by a currency/number, and
    # the clause cut empties the window at the comma anyway.
    _DIFF_FOLLOW_RE = re.compile(
        r"^\s*(below|above)\s+(that|this|it|its|"
        r"the\s+(previous|last|earlier|old|record)\b)")

    def _is_difference(start: int, end: int) -> bool:
        return bool(_DIFF_FOLLOW_RE.search(_fwd(end, 20)))

    def _fresh(start: int, end: int) -> bool:
        window = _back(start, 60) + " " + _fwd(end, 60)
        if any(m in window for m in _WORD_MARKERS):
            return True
        # Date markers use the RAW 60-char window, not the clause
        # window: a date after a comma still belongs to the amount
        # ("Gold is $3,753.80 per ounce, 14 Dec" — the comma must
        # not hide the amount's own date). Word markers keep the
        # clause cut ("was Rs 378 in November, now Rs 328" — "now"
        # belongs to 328, never to 378).
        raw = text[max(0, start - 60):start].lower() + " " + \
            text[end:end + 60].lower()
        return any(m in raw for m in _current_date_markers())

    def _stale(start: int, end: int) -> bool:
        """True when a history marker sits in the amount's own
        clause: a past-month name ("Nov 2026: Rs 390.79"), "last
        month" / "previous", a year other than this one ("USD to
        PKR rate history 2023: Rs 285.05" — live 2026-12-14 ~12:15
        PKT), or a date label naming an EARLIER day of this month
        (value-date supersession, Deploy C 2026-12-15 — see
        _pick: a date label marks a value stale ONLY when a
        NEWER-labelled value exists in the same band. A bare
        day<today check is wrong both ways: it kills a current
        Dec-14 spot quote (silver $42.05, live 2026-12-15
        ~00:29 PKT no-price) and it cannot tell a superseded
        fuel rate from a current one. The day label itself is
        returned per candidate (8th tuple element) and _pick
        applies the supersession there). A value
        stated for another date is a history row, never today's
        price — no matter how fresh the article carrying it is.
        The clause cut keeps this to the value's own row: "from 12
        December" after a comma does not stain the amount."""
        window = _back(start, 60) + " " + _fwd(end, 60)
        if _PAST_MONTH_RE.search(window):
            return True
        # History WORDS (Deploy C): "Rs 378 ... in the old
        # notification, now Rs 328" — the 378 is history even though
        # no past month or year sits next to it. Only words that
        # unambiguously mark the past ("was"/"were" deliberately
        # excluded: present-tense reporting uses them for today's
        # price too).
        if _HISTORY_WORD_RE.search(window):
            return True
        for m in re.finditer(r"\b(19\d{2}|20\d{2})\b", window):
            if int(m.group(0)) != _today_pkt().year:
                return True
        # The value-date rule used to live here (a day label
        # earlier than today => stale). It is now the supersession
        # rule in _pick: _stale cannot know whether a newer-labelled
        # value exists in the mix, and a bare day<today check kills
        # current spot quotes (silver) while missing superseded fuel
        # rates. This function keeps only the generic markers.
        return False

    def _day_label(start: int, end: int) -> int | None:
        """Day-of-month label in the amount's own clause (same
        60-char clause-cut window _stale uses), or None. _pick
        turns it into the supersession rule: a value is stale
        only when a NEWER-labelled value exists in the band."""
        return _attached_day(_back(start, 60) + " " + _fwd(end, 60))

    def _nearest_word(start: int, end: int):
        """Nearest commodity word to the amount, inside its own
        clause: (word, is_asked) or (None, False). Ordering is
        (distance, -len(word), not_asked): the LONGEST phrase at
        the closest distance wins, so "light speed diesel" (LDO)
        beats the bare word "diesel" inside it at the same
        position — the bare word used to win the tie and hand the
        light-diesel price the HSD proximity bonus (live
        2026-12-15 ~00:43 PKT: LDO Rs 159.76 won every diesel
        probe). Asked-ness breaks remaining ties. Words match
        WHOLE-WORD only: substring matching made "rice" match
        inside "price", so "Diesel price is Rs 332" scored False
        — the nearest 'commodity word' was rice-in-price (live
        2026-12-14 ~14:00 PKT: that false negative let the petrol
        price Rs 313 win a diesel question)."""
        words = _COMMODITY_WORDS.get(commodity or "", ())
        if not words:
            return None, False
        back, fwd = _back(start, 40), _fwd(end, 40)
        # "and"/"aur" joins two clauses ("Petrol falls ... and diesel
        # from ...") — commodity attribution must not cross it
        # (Deploy C: petrol's Rs 313 got the diesel bonus because
        # "diesel" sat 17 chars past "and", tying Rs 313 with the
        # true Rs 328 in the freshest band and winning on insertion
        # order). Split the windows at the conjunction first.
        back = re.split(r"\band\b|\baur\b", back)[-1]
        fwd = re.split(r"\band\b|\baur\b", fwd)[0]
        all_words = set()
        for ws in _COMMODITY_WORDS.values():
            all_words.update(ws)
        best = None  # (distance, -len(word), not_asked, word)
        for w in all_words:
            pat = re.compile(r"\b" + re.escape(w) + r"\b")
            ms = list(pat.finditer(back))
            if ms:
                m = ms[-1]
                cand = (len(back) - m.end(), -len(w),
                        w not in words, w)
                if best is None or cand < best:
                    best = cand
            m = pat.search(fwd)
            if m is not None:
                cand = (m.start(), -len(w), w not in words, w)
                if best is None or cand < best:
                    best = cand
        if best is None:
            return None, False
        return best[3], not best[2]

    def _near_commodity(start: int, end: int) -> bool:
        """True when the ASKED commodity's name is the NEAREST
        commodity word to the amount, inside its own clause — the
        price next to its own name, not a neighbour's price in the
        same snippet ("Petrol Rs 313, Diesel Rs 328": 328's nearest
        word is diesel, so it gets no petrol bonus)."""
        word, is_asked = _nearest_word(start, end)
        return bool(word is not None and is_asked)

    _FUEL_COMPETING = ("petrol", "diesel", "ldo", "kerosene", "hobc")

    def _is_other_fuel_product(start: int, end: int) -> bool:
        """True when the value's nearest product is a DIFFERENT
        fuel (light diesel oil / LDO, kerosene, hi-octane, or the
        other of petrol/diesel) — the price belongs to that
        product, never to the asked one, so it is not a candidate
        at all (denying it the proximity bonus was not enough:
        live 2026-12-15 ~00:43 PKT, LDO Rs 159.76 outvoted HSD
        Rs 323 on volume alone). Fuel questions only; other
        commodities keep the existing near_com weighting."""
        if commodity not in ("petrol", "diesel"):
            return False
        word, is_asked = _nearest_word(start, end)
        if word is None or is_asked:
            return False
        for key, ws in _COMMODITY_WORDS.items():
            if word in ws and key in _FUEL_COMPETING:
                return True
        return False
    for m in _RATE_RE.finditer(text):
        if _is_old_price(*m.span(1)):
            continue  # the "from" value of "from X to Y", never the price
        if _is_difference(*m.span(1)):
            continue  # a gap ("Rs 160.35 below that"), never the price
        val = _amount_value(m.group(1))
        if val is None or val <= 0:
            continue
        if min_pkr is not None and val < min_pkr:
            continue
        if _is_other_fuel_product(*m.span(1)):
            continue  # another fuel's price (LDO/kerosene/HOBC)
        out.append((f"Rs {m.group(1)}", val, "", True,
                    _fresh(*m.span(1)), _stale(*m.span(1)),
                    _near_commodity(*m.span(1)),
                    _day_label(*m.span(1))))
    for m in _NUM_BEFORE_PKR_RE.finditer(text):
        if _is_old_price(*m.span(1)):
            continue  # the "from" value of "from X to Y", never the price
        if _is_difference(*m.span(1)):
            continue  # a gap ("Rs 160.35 below that"), never the price
        val = _amount_value(m.group(1))
        if val is None or val <= 0:
            continue
        if min_pkr is not None and val < min_pkr:
            continue
        if _is_other_fuel_product(*m.span(1)):
            continue  # another fuel's price (LDO/kerosene/HOBC)
        out.append((f"Rs {m.group(1)}", val, "", True,
                    _fresh(*m.span(1)), _stale(*m.span(1)),
                    _near_commodity(*m.span(1)),
                    _day_label(*m.span(1))))
    if commodity in ("dollar", "usd", "euro", "pound"):
        for m in _INVERSE_RATE_RE.finditer(text):
            cur = m.group(2).upper()
            if commodity not in _INVERSE_CURRENCY.get(cur, ()):
                continue
            try:
                rate = float(m.group(1))
            except ValueError:
                continue
            if rate <= 0:
                continue
            val = round(1.0 / rate, 2)
            out.append((f"Rs {val}", val, "", True,
                        _fresh(*m.span(1)), _stale(*m.span(1)),
                        _near_commodity(*m.span(1)),
                        _day_label(*m.span(1))))
    for m in _AMOUNT_RE.finditer(text):
        if _is_change(m.start(), m.end()):
            continue  # a move ("fell $15.20", "Rs5 decline"), never the price
        if _is_old_price(m.start(), m.end()):
            continue  # the "from" value of "from X to Y", never the price
        if _is_difference(m.start(), m.end()):
            continue  # a gap ("Rs 160.35 below that"), never the price
        if _is_other_fuel_product(m.start(), m.end()):
            continue  # another fuel's price (LDO/kerosene/HOBC)
        amt = m.group(0).strip()
        val = _amount_value(amt)
        if val is None or val <= 0:
            continue
        # A number cut off by the snippet itself ("$3, ..." — Serper
        # truncated "$3,665.10" to "$3, ..."): a bare integer (no
        # decimal, no comma-grouping) immediately followed by "..."
        # is an incomplete value, never a price. A complete amount
        # ("$42.05...") has a decimal and is kept.
        if ("." not in amt and "," not in amt
                and "..." in text[m.end():m.end() + 6]):
            continue
        is_pkr = amt.startswith("Rs") or amt.startswith("PKR")
        if is_pkr and min_pkr is not None and val < min_pkr:
            continue
        # Unit only AFTER the amount, close by — never a unit that
        # belongs to a different number further away.
        window = text[m.end():m.end() + 20].lower()
        unit_m = _UNIT_RE.search(window)
        unit = unit_m.group(1).lower() if unit_m else ""
        # Gold sanity: "$3,700 per gram" is impossible (per gram is
        # ~$120) — the unit is mis-attached to an ounce price; keep
        # the value, drop the unit.
        if commodity in ("gold", "sona") and unit == "per gram" and val > 500:
            unit = ""
        # Silver sanity (same class as gold): "$43 per gram" is
        # impossible (per gram is ~$1.40) — the unit is mis-attached
        # to an ounce price; keep the value, drop the unit.
        if commodity in ("silver", "chandi") and unit == "per gram" and val > 10:
            unit = ""
        if amt.startswith("$"):
            display = "$" + amt[1:].replace(" ", "")
        elif is_pkr:
            # The display is formatted FROM the parsed value, never
            # re-stripped from the raw string: "Rs.332" re-stripped
            # gave "Rs .332" (the dot after Rs survived). The value
            # is the single source of truth for the display.
            display = "Rs " + (f"{val:g}" if val == int(val)
                               else f"{val:.2f}")
        else:
            display = amt
        out.append((display, val, unit, bool(unit_m),
                    _fresh(*m.span(0)), _stale(*m.span(0)),
                    _near_commodity(*m.span(0)),
                    _day_label(*m.span(0))))
    return out


def _extract_value(text: str, min_pkr: float | None = None,
                   commodity: str | None = None):
    """The price value in ONE text: the candidate nearest a unit
    phrase wins; among $ amounts the largest (a "$10 rise" is not
    the price); else the first Rs amount. Kept for single-text use
    and the unit tests — research_price aggregates across texts."""
    cands = _candidates(text, min_pkr, commodity)
    if not cands:
        return None
    near = [c for c in cands if c[3]]
    pool = near if near else cands
    dollars = [c for c in pool if c[0].startswith("$")]
    if dollars:
        best = max(dollars, key=lambda c: c[1])
    else:
        best = pool[0]
    return best[0], best[2]


# Canonical quote units per commodity: gold is quoted per ounce
# (internationally) or per tola (Pakistan) — never per gram as the
# headline quote. Live 2026-12-14 ~08:55 PKT: the vote picked
# "$121.62 per gram" (correct as a gram price, wrong as the quote
# the user expects). A candidate in the canonical unit gets +2.
# Silver is the same class (live 2026-12-14 ~09:12 PKT: "$1.38"
# — the per-gram price, true ~$43.73/oz).
_UNIT_PREFERENCE = {
    "gold": {"per ounce": 2, "per tola": 2, "per 10 gram": 1},
    "sona": {"per ounce": 2, "per tola": 2, "per 10 gram": 1},
    "silver": {"per ounce": 2, "per tola": 2},
    "chandi": {"per ounce": 2, "per tola": 2},
}

# A value with NO unit after it ("to Rs328.") is the same quote as
# the same value WITH its unit ("Rs 328 per litre") — without this
# the vote splits one price across two keys and a neighbour's price
# can win between them (live 2026-12-14 ~14:00 PKT: diesel 328
# split across "" and "per litre", petrol 313 won). The empty unit
# normalises to the commodity's canonical unit for the VOTE KEY
# only (the display stays as extracted; the returned unit becomes
# the canonical one, which is what render_price prints). Only
# commodities with one canonical quote: fuel is always per litre,
# gold/silver always per ounce in news text (a per-gram value
# always says "per gram" explicitly). FX/crypto and the rest keep
# "" — they have no unit.
_CANONICAL_UNIT = {
    "petrol": "per litre", "diesel": "per litre",
    "gold": "per ounce", "sona": "per ounce",
    "silver": "per ounce", "chandi": "per ounce",
}

# A bare value ("328 per litre", no Rs/$ in the snippet) votes under
# the commodity's canonical CURRENCY — it is the local quote (Rs
# for fuel, $ for gold/silver/crypto, Rs for FX rates). Without this
# the vote key would split "Rs 328" from bare "328" into two
# different prices (same class of bug as _CANONICAL_UNIT).
_CANONICAL_CURRENCY = {
    "petrol": "Rs", "diesel": "Rs",
    "gold": "$", "sona": "$", "sone": "$",
    "silver": "$", "chandi": "$",
    "dollar": "Rs", "usd": "Rs", "euro": "Rs", "pound": "Rs",
    "bitcoin": "$", "btc": "$", "ethereum": "$", "eth": "$",
    "wheat": "Rs", "gandum": "Rs", "sugar": "Rs", "cheeni": "Rs",
    "flour": "Rs", "aata": "Rs", "rice": "Rs", "chawal": "Rs",
    "onion": "Rs", "piyaz": "Rs", "tomato": "Rs", "tamatar": "Rs",
    "chicken": "Rs", "cement": "Rs", "steel": "Rs",
}

# Words that name each commodity near its price, for the
# proximity bonus: a snippet can list several prices ("Petrol
# Rs 313, Diesel Rs 328") — the amount next to the ASKED
# commodity's name is the asked price. Live 2026-12-14 ~12:15 PKT:
# a petrol question came back "Rs 328" — diesel's price, from a
# snippet listing both.
_COMMODITY_WORDS = {
    "gold": ("gold", "sona"), "sona": ("gold", "sona"),
    "dollar": ("dollar", "usd"), "usd": ("dollar", "usd"),
    "euro": ("euro", "eur"), "pound": ("pound", "gbp"),
    "petrol": ("petrol",), "diesel": ("diesel", "hsd",
                                     "high speed diesel",
                                     "high-speed diesel"),
    "bitcoin": ("bitcoin", "btc"), "btc": ("bitcoin", "btc"),
    "ethereum": ("ethereum", "eth"), "eth": ("ethereum", "eth"),
    "silver": ("silver", "chandi"), "chandi": ("silver", "chandi"),
    "wheat": ("wheat", "gandum"), "gandum": ("wheat", "gandum"),
    "sugar": ("sugar", "cheeni"), "cheeni": ("sugar", "cheeni"),
    "flour": ("flour", "aata"), "aata": ("flour", "aata"),
    "rice": ("rice", "chawal"), "chawal": ("rice", "chawal"),
    "onion": ("onion", "piyaz"), "piyaz": ("onion", "piyaz"),
    "tomato": ("tomato", "tamatar"), "tamatar": ("tomato", "tamatar"),
    "chicken": ("chicken",), "cement": ("cement",), "steel": ("steel",),
    # Competing products (never asked for — no COMMODITIES entry — but
    # they must count as NEARER commodity words so their prices do not
    # steal the asked commodity's proximity bonus: "light diesel oil
    # Rs193.61" contains the word "diesel", and "kerosene Rs241.41" /
    # "hi-octane Rs385" share the "per litre" unit (Deploy C live
    # 0/11: the guard compared them all against diesel Rs 328).
    # "light speed diesel" / "light diesel" are LDO spellings too —
    # without them the word "diesel" inside them scored as the ASKED
    # product (live 2026-12-15 ~00:43 PKT: light diesel oil Rs 159.76
    # won every diesel probe).
    "ldo": ("light diesel oil", "light speed diesel", "light diesel",
            "ldo"),
    "kerosene": ("kerosene", "sko"),
    "hobc": ("hi-octane", "hobc", "high octane"),
}

def _today_pkt() -> date:
    """The USER's calendar date (Asia/Karachi, UTC+5 — Pakistan has
    no DST, so a fixed +5h offset is exact). The server clock is
    UTC: at 00:05 PKT it is still the previous day in UTC, so
    date.today() made the engine answer Dec 14's rates on Dec 15
    (live 2026-12-15 ~00:05 PKT: diesel Rs 332, petrol Rs 313 —
    both Dec 14's stale values — and the Dec 15 OGRA rates
    Rs 323/Rs 311 got no fresh bonus). ALL price-date logic
    (fresh markers, stale checks, display date, source-age
    windows) uses PKT, never the server's UTC date."""
    return (datetime.now(timezone.utc) + timedelta(hours=5)).date()


_MONTH_NUM = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5,
              "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
              "nov": 11, "dec": 12}


def _attached_day(window: str) -> int | None:
    """Day-of-month of a date label in the window, if it names a day
    of the CURRENT month (PKT). Returns the LATEST such day found,
    or None when no current-month label is present. Forms covered:
    "10 December", "Dec 10", ISO "2026-12-10", slash "10/12/2026".
    A label in another month/year is not returned (past months are
    caught by _PAST_MONTH_RE, other years by the year check)."""
    t = _today_pkt()
    w = (window or "").lower()
    days: list[int] = []
    for m in re.finditer(r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b", w):
        if int(m.group(1)) == t.year and int(m.group(2)) == t.month:
            days.append(int(m.group(3)))
    for m in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})[/-](20\d{2})\b", w):
        if int(m.group(3)) == t.year and int(m.group(2)) == t.month:
            days.append(int(m.group(1)))
    for m in re.finditer(
            r"\b(\d{1,2})\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\b", w):
        if _MONTH_NUM[m.group(2)[:3]] == t.month:
            days.append(int(m.group(1)))
    for m in re.finditer(
            r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s*(\d{1,2})\b", w):
        if _MONTH_NUM[m.group(1)[:3]] == t.month:
            days.append(int(m.group(2)))
    return max(days) if days else None


def _content_date(text: str):
    """The latest FULL date stated in the first 600 chars of a
    result's content, or None. Used when a result carries no
    published_date: a result's own words date it. Live 2026-12-15
    ~01:20 PKT the Tavily top-3 for fuel carried NO published_date
    (so every text defaulted to 'today' and looked fresh) while
    their content said '13 November 2026', '8 November 2026' and
    'December 17, 2025' — a Dec-2025 article voted as today's news.
    Only the lede is scanned (the article date lives there); a
    history table deeper in the text must not re-date the page.
    A bare month+year ('October 2025') is NOT a date — it has no
    day and cannot age the text. Future dates are returned as-is;
    the caller clamps the age to >= 0."""
    from datetime import date as _date
    head = (text or "")[:600]
    found = []
    for m in re.finditer(
            r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
            r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
            r"\s*,?\s*(20\d{2})\b", head, re.IGNORECASE):
        try:
            found.append(_date(int(m.group(3)),
                               _MONTH_NUM[m.group(2).lower()[:3]],
                               int(m.group(1))))
        except ValueError:
            pass
    for m in re.finditer(
            r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
            r"\s+(\d{1,2})(?:st|nd|rd|th)?\s*,?\s*(20\d{2})\b",
            head, re.IGNORECASE):
        try:
            found.append(_date(int(m.group(3)),
                               _MONTH_NUM[m.group(1).lower()[:3]],
                               int(m.group(2))))
        except ValueError:
            pass
    for m in re.finditer(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", head):
        try:
            found.append(_date(int(m.group(1)), int(m.group(2)),
                               int(m.group(3))))
        except ValueError:
            pass
    return max(found) if found else None


def _intraday_stamp(text: str):
    """The latest explicit intraday timestamp in a text, as
    (date, minutes-since-midnight), or None. Spot-metal pages state
    their quote with an 'as of' time ('as of December 14, 2026,
    12:29 p.m. ET', 'as of 12:07 PM ET on December 11', 'Last
    updated: December 14, 2026 at 3:01 PM EST'); a cached crawl from
    hours ago states the same 'today' price with NO timestamp. For a
    fast-moving spot, the explicitly timestamped quote is verifiably
    current and the undated one may be a stale crawl — live
    2026-12-15: gold's Tavily cluster ($3,730.84, no timestamp)
    outvoted Serper's $3,656.90 ('as of December 14, 12:29 p.m. ET'),
    the true current spot. Only full dates are accepted (a bare time
    with no date cannot be placed); the time must carry AM/PM.
    Returns the LATEST stamp in the text."""
    from datetime import date as _date
    best = None

    def _mk(y, mon, d, h, mi, ap):
        if mon is None:
            return None
        h = int(h)
        if ap.upper() == "P" and h != 12:
            h += 12
        if ap.upper() == "A" and h == 12:
            h = 0
        try:
            return (_date(int(y), mon, int(d)), h * 60 + int(mi))
        except ValueError:
            return None

    head = text or ""
    # 'as of December 14, 2026, 12:29 p.m. ET' / 'as of Dec 14, 2026,
    # 1:23:56 PM ET'
    for m in re.finditer(
            r"as of\s+([A-Za-z]+)\s+(\d{1,2}),\s*(20\d{2}),?\s*"
            r"(\d{1,2}):(\d{2})(?::\d{2})?\s*([AP])\.?M\.?",
            head, re.IGNORECASE):
        cand = _mk(m.group(3), _MONTH_NUM.get(m.group(1).lower()[:3]),
                   m.group(2), m.group(4), m.group(5), m.group(6))
        if cand and (best is None or cand > best):
            best = cand
    # 'as of 12:07 PM ET on December 11, 2026' — date within 40 chars
    # after the time.
    for m in re.finditer(
            r"as of\s+(\d{1,2}):(\d{2})(?::\d{2})?\s*([AP])\.?M\.?",
            head, re.IGNORECASE):
        dm = re.search(
            r"([A-Za-z]+)\s+(\d{1,2})(?:,?\s*(20\d{2}))?",
            head[m.end():m.end() + 40])
        if not dm:
            continue
        cand = _mk(dm.group(3) or "2026",
                   _MONTH_NUM.get(dm.group(1).lower()[:3]),
                   dm.group(2), m.group(1), m.group(2), m.group(3))
        if cand and (best is None or cand > best):
            best = cand
    # 'Last updated: December 14, 2026 at 3:01 PM EST' /
    # 'Updated ... Dec 14, 2026, 11:56:14 AM ET'
    for m in re.finditer(
            r"(?:last updated|updated)[^0-9]{0,30}?"
            r"([A-Za-z]+)\s+(\d{1,2}),\s*(20\d{2})\s*(?:at\s*)?"
            r"(\d{1,2}):(\d{2})(?::\d{2})?\s*([AP])\.?M\.?",
            head, re.IGNORECASE):
        cand = _mk(m.group(3), _MONTH_NUM.get(m.group(1).lower()[:3]),
                   m.group(2), m.group(4), m.group(5), m.group(6))
        if cand and (best is None or cand > best):
            best = cand
    return best


def _evidence_window(clean: str, val: float, display: str) -> str:
    """Evidence for the quality gate: the text AROUND the winning
    value, not the first 400 chars. The gate's claim-in-evidence
    check (quality.check_no_contradiction) requires the claimed
    number to appear in the evidence — clean[:400] fails it whenever
    the winning value's first occurrence sits past 400 chars in a
    long answer/table text (live 2026-12-15 ~00:29 PKT: every diesel
    probe dead-ended 'failed:no_contradiction' although the lookup
    had found a value). A window around the value always contains
    it. Falls back to clean[:400] when the number cannot be located
    (display built from a parsed value whose raw form differs)."""
    num = display
    for prefix in ("Rs ", "Rs.", "$", "PKR "):
        if num.startswith(prefix):
            num = num[len(prefix):]
            break
    forms = []
    for form in (num, num.replace(",", ""), f"{val:g}",
                 f"{val:,.2f}", f"{val:.2f}"):
        if form and form not in forms:
            forms.append(form)
    for form in forms:
        m = re.search(r"(?<![\d.,])" + re.escape(form) + r"(?![\d.])",
                      clean)
        if m:
            return clean[max(0, m.start() - 150):m.end() + 250]
    return clean[:400]


def _current_markers():
    """Words that mark a value as the CURRENT price (not a
    history-table row): the current price is stated as "now",
    "today", "latest", or with TODAY's date. The date forms are
    computed at runtime — the old hardcoded ("14 dec",
    "december 14", "dec 14") stopped matching the day after it
    was written (live 2026-12-14: a Dec 15 article saying "15 Dec"
    would never count as fresh)."""
    return _WORD_MARKERS + _current_date_markers()


_WORD_MARKERS = ("today", "now", "current", "latest", "aaj", "effective")


def _current_date_markers():
    """Today's date (PKT — see _today_pkt) in the forms sources use
    ('15 dec', 'december 15', 'dec 15') — computed at runtime."""
    t = _today_pkt()
    mon_short = t.strftime("%b").lower()  # "dec"
    mon_long = t.strftime("%B").lower()   # "december"
    return (f"{t.day} {mon_short}", f"{mon_long} {t.day}",
            f"{mon_short} {t.day}")

# Words that mark a value as a HISTORY-TABLE row, not today's price:
# a fresh article can carry last month's prices in a table (live
# 2026-12-14 ~12:05 PKT: petrol came back "Rs 390.79" and diesel
# "Rs 353" — November rows inside a fresh article). A past-month
# name, or December with a day that is not today ("Dec 9 high"),
# next to the amount means the number belongs to another date.
# "May" is left out (it is a modal verb in English prose) and
# December is never stale by name (it is the current month — a
# December-old value loses on the fresh-context bonus, and
# "from 12 December" is the CURRENT price's start date, not a
# history label).
_HISTORY_WORD_RE = re.compile(
    r"\b(old|previous|previously|earlier|former|before|outdated"
    r"|superseded|was|were)\b")

_PAST_MONTH_RE = re.compile(
    r"\b(jan|january|feb|february|mar|march|apr|april|jun|june|jul|july"
    r"|aug|august|sep|september|oct|october|nov|november)\b"
    r"|last month|last week|last year|previous")


def _fuel_news_texts(commodity: str, deadline: float | None = None,
                     client=None):
    """The news-first fuel texts (Deploy C round 6, factored out
    2026-12-15 so the table-confirmation path can reuse them):
    one combined Tavily News query ("petrol diesel price Pakistan
    today" — the OGRA revision article mentions both fuels), the
    generated summary stripped (never a verbatim snippet), only
    results within PRICE_RESULT_MAX_AGE_DAYS. Fuel-only: for
    gold/silver the news vertical adds stale values that compete
    with live market pages. Returns [(text, publisher, age_days)].
    """
    if commodity not in ("petrol", "diesel"):
        return []
    if deadline is None:
        deadline = time.monotonic() + 10
    if time.monotonic() >= deadline - 2:
        return []
    today = _today_pkt()
    try:
        news_hit = search.tavily_search_news(
            "petrol diesel price Pakistan today", client=client)
    except Exception:
        return []
    if not news_hit:
        return []
    news_hit = dict(news_hit)
    news_hit["answer"] = None  # generated summary: never a verbatim
    # snippet (a value stated only by it stays unverified — round 5).
    _ndates = [parse_date(s.get("published"))
               for s in news_hit.get("sources") or []]
    _ndates = [d for d in _ndates if d is not None]
    if not _ndates or min((today - d).days for d in _ndates) > 1:
        return []
    texts = []
    for _res in news_hit.get("results") or []:
        _t = _res.get("content") or _res.get("snippet") or ""
        _rd = parse_date(_res.get("published_date")
                         or _res.get("published"))
        if _rd is None:
            _rd = _content_date(_t)
        if (_rd is not None
                and (today - _rd).days > PRICE_RESULT_MAX_AGE_DAYS):
            continue
        if _t.strip():
            texts.append((
                _t, "Tavily News",
                max(0, (today - _rd).days) if _rd is not None else 1))
    return texts


def research_price(commodity: str, subject: str, client=None,
                   deadline: float | None = None):
    """Live price for a commodity. Returns a dict or None when no
    fresh (today/yesterday) source carries a value. The 1-day window
    absorbs the UTC/PKT shift (the server clock is UTC, the user is
    PKT +5h)."""
    # Deploy C: the cache key carries the table version, so a
    # table bump invalidates every cached fuel/metal price
    # immediately — a new OGRA rate must never wait out a
    # 15-minute cache, and a cached entry must never survive an
    # effective-date boundary. A cached miss is still never cached.
    cache_key = "price:" + subject.lower() + ":" + table_version()
    cached = cache.RESEARCH_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached) if cached else None
    if deadline is None:
        deadline = time.monotonic() + 10
    hits = search.collect_sources(subject, client=client, deadline=deadline)
    today = _today_pkt()
    # NEWS-FIRST FOR FUEL (Deploy C round 6, 2026-12-15): the
    # general mix cannot source a same-day OGRA revision — stale
    # tracker pages outrank the hours-old news articles. Fuel
    # prices are set by official OGRA notifications announced as
    # news, so for petrol/diesel the news vertical is PRIMARY
    # (factored into _fuel_news_texts so the table-confirmation
    # path reuses the same texts). The news hit is FUEL-ONLY:
    # for gold/silver it added stale Dec-11/12 values that compete
    # with live market pages — spot metals are sourced from market
    # pages, not news.
    news_texts = _fuel_news_texts(commodity, deadline, client)
    newest = None
    texts = []  # (text, publisher, age_days) from fresh hits only
    for _prio, _origin, hit in hits:
        hit_dates = [parse_date(s.get("published"))
                     for s in hit.get("sources") or []]
        hit_dates = [d for d in hit_dates if d is not None]
        if not hit_dates:
            continue
        if min((today - d).days for d in hit_dates) > 1:
            continue  # no fresh source in this hit
        hit_newest = max(hit_dates)
        newest = hit_newest if newest is None else max(newest, hit_newest)
        publisher = ((hit.get("sources") or [{}])[0].get("publisher") or ""
                     or hit.get("origin", ""))
        if hit.get("answer"):
            texts.append((hit["answer"], publisher,
                          max(0, (today - hit_newest).days)))
        for res in hit.get("results") or []:
            # A stale RESULT inside a fresh hit must not contribute:
            # the hit-level check above only needs ONE fresh source,
            # so an old article's snippet rides along (live
            # 2026-12-14: Bitcoin "$81,516" from an old result in a
            # fresh hit). A result older than PRICE_RESULT_MAX_AGE_DAYS
            # is dropped; an undated result stays (unverifiable).
            t = res.get("content") or res.get("snippet") or ""
            rd = parse_date(res.get("published_date")
                            or res.get("published"))
            if rd is None:
                # No published date: the result's own lede dates it
                # (round 4: Tavily top-3 carried no published_date
                # while their content said '13 November 2026' and
                # 'December 17, 2025' — undated does NOT mean fresh).
                rd = _content_date(t)
            if rd is not None and (today - rd).days > PRICE_RESULT_MAX_AGE_DAYS:
                continue
            if t.strip():
                texts.append((t, publisher,
                              max(0, (today - rd).days) if rd is not None
                              else max(0, (today - hit_newest).days)))
    # Aggregate candidates across ALL fresh texts and let the value
    # most sources agree on win. Verbatim result snippets count
    # DOUBLE the Tavily answer: the answer is a generated summary
    # that can misstate a number (live 2026-12-14 ~08:50 PKT: the
    # answer said diesel "Rs 353" while every source said Rs 328),
    # while snippets are the sources' own words. A value near a
    # unit phrase counts +1. This beats "largest $" (a Dec 9 high
    # of $3,881 is not today's price) and "first Rs" (an old Rs 378
    # in a table is not today's Rs 328) — live 2026-12-14 ~08:20
    # PKT, F-A: dollar came back "PKR 1", euro "PKR 0.76", diesel
    # "Rs 378" (true: ~Rs 277, ~Rs 302, Rs 328).
    # RECENCY-FIRST VOTING (Deploy C, 2026-12-14): the current
    # price is the one the NEWEST sources state — not the value
    # mentioned most across a 3-day window (live: diesel Rs 332
    # from Dec 11 articles outvoted the Dec 12 revision Rs 328;
    # silver $57.69 outvoted $43.69 the same way). Vote first on
    # the freshest band (freshest day + 1), widen only if it
    # yields no verified value. The disagreement guard then
    # compares only values from the same band, so an old price
    # next to a new one is history, not a contradiction.
    def _pick(pick_texts, require_canonical=True, answer_first=True):
        # answer_first: True for the general mix, whose texts[0] is
        # the generated Tavily answer (weight 1, never a snippet, its
        # date labels never supersede). False for the news-first
        # call, whose texts are ALL verbatim snippets — the news
        # answer was stripped before building them, so idx 0 there
        # IS a snippet (round 6: with answer_first=True the single
        # revision snippet sat at idx 0, looked like the generated
        # answer, failed verification as answer-only, and news-first
        # silently fell through to the stale general mix).
        min_pkr = 10.0 if commodity in ("dollar", "usd", "euro", "pound") else None
        # votes: (value, unit) -> [display, score, first_idx, evidence,
        # pub, n_texts, from_snippet, n_fresh, n_stale]. A value is
        # VERIFIED only if it appears in a verbatim result snippet
        # (idx > 0) or in >= 2 texts: a value stated ONLY by the
        # generated Tavily answer is unverified (the answer can invent a
        # number — live 2026-12-14 ~11:47 PKT, FC-016: petrol "Rs 390.79",
        # Bitcoin "$68,974" vs "$81,516" across runs, both wrong — true
        # BTC ~$47,600).
        votes = {}
        # SUPERSESSION (Deploy C, 2026-12-15): a value labelled
        # with an earlier day is stale ONLY when a NEWER-labelled
        # value exists in this band — the newest day label seen
        # across all candidates. A bare day<today check is wrong
        # both ways: it kills a current Dec-14 spot quote (silver
        # $42.05 is the latest available quote — the market has
        # not traded today yet; live 2026-12-15 ~00:29 PKT the
        # old rule returned no-price for silver) and it lets a
        # superseded fuel rate survive when no label sits next to
        # it. With supersession: silver $57.69 (Dec 12) is stale
        # because Dec-14 quotes exist, while $42.05 (Dec 14, the
        # newest label) is current; fuel Rs 313/328 (Dec 14) are
        # stale because Dec-15 labels exist, while Rs 311/323
        # (Dec 15) are current. A value with no day label is
        # never stale by this rule.
        # The newest label comes from SNIPPETS ONLY (idx > 0) —
        # never from the generated Tavily answer (idx 0). The
        # answer can attach today's date to a STALE number
        # ("Diesel Rs 328 as of December 15"), and that label
        # poisoned the whole band: every snippet value went
        # stale-only and the answer's own value was then dropped
        # as unverified, so diesel/silver returned no-price live
        # (round 3, 2026-12-15 ~01:00 PKT). The answer is the
        # least trusted text by design — weight 1, and the
        # verification filter below drops answer-only values —
        # so its date labels must not supersede snippet values
        # either.
        cand_lists = []
        newest_day = None
        for idx, (text, pub, age_days) in enumerate(pick_texts):
            clean = research.sanitize_fetched_text(text)
            cands = _candidates(clean, min_pkr, commodity)
            cand_lists.append((idx, text, pub, age_days, clean, cands))
            if idx == 0 and answer_first:
                continue  # generated answer: labels do not count
            for c in cands:
                if len(c) > 7 and c[7] is not None:
                    newest_day = c[7] if newest_day is None else max(
                        newest_day, c[7])
        for idx, text, pub, age_days, clean, cands in cand_lists:
            # Recency decay (live 2026-12-14 ~13:46 PKT): the 3-day
            # window admits the Dec 11 revision articles, where the OLD
            # diesel price Rs 332 was still current — and "today" in a
            # Dec 11 article is Dec 11's today, not ours. A value's
            # vote is weighted by how fresh its TEXT is: today's texts
            # count full, 1-day-old 0.8, 2-day-old 0.6, 3-day-old 0.4 —
            # so the Dec 12 revision (Rs 328) outvotes the Dec 11 one
            # (Rs 332) without dropping either. The fresh/stale
            # machinery still decides ties inside one text.
            decay = _RECENCY_DECAY[min(age_days, len(_RECENCY_DECAY) - 1)]
            # One vote per text per value — but keep the BEST
            # occurrence in the text, not the first. The first mention
            # is often a bare list fragment ("- Per ounce$43.83", no
            # commodity word nearby) while the real quote ("Silver is
            # $43.83 per troy ounce") comes later (live silver
            # 2026-12-15: the first occurrence's near=False hid
            # $43.83 from the guard's contenders, so the $42-44
            # cluster never formed and $57.69 returned no-price).
            best_in_text = {}
            for display, val, unit, near_unit, fresh, stale, near_com, day in (
                    cands):
                # Supersession: an earlier-day label is stale only
                # against a newer label in this band (see above).
                if (day is not None and newest_day is not None
                        and day < newest_day):
                    stale = True
                # A bare value votes under its canonical unit (see
                # _CANONICAL_UNIT): "Rs328." and "Rs 328 per litre"
                # are the same quote and must not split the vote. The
                # key is currency-aware too (Deploy C): "$0.89 per
                # litre" (an international listing) and "Rs 328 per
                # litre" are the SAME price in different currencies,
                # not a disagreement — without the currency in the key
                # the guard compared them and killed every price live.
                # Currency is read off the display (the _candidates
                # 8-tuple is untouched): "$..." -> $, "Rs ..." -> Rs,
                # bare -> the canonical currency.
                currency = ("$" if display.startswith("$")
                            else "Rs" if display.startswith("Rs")
                            else _CANONICAL_CURRENCY.get(commodity or "", ""))
                key = (round(val, 2),
                       unit or _CANONICAL_UNIT.get(commodity or "", ""),
                       currency)
                weight = ((1 if idx == 0 and answer_first else 2)
                          + (1 if near_unit else 0))
                # Canonical-unit bonus (gold: per ounce / per tola, not
                # per gram — live 2026-12-14 ~08:55 PKT).
                weight += _UNIT_PREFERENCE.get(commodity, {}).get(unit, 0)
                # Current-price bonus (+2) vs history-row penalty (-5):
                # a number stated as today's price beats a November row
                # in a history table, and a history row must never win
                # on snippet weight alone (live 2026-12-14 ~12:05 PKT:
                # petrol "Rs 390.79", diesel "Rs 353").
                weight += 2 if fresh else 0
                weight -= 5 if stale else 0
                # NEWS-VERTICAL bonus (+2, round 5): a snippet from
                # Tavily's news topic is the recency-ranked
                # authoritative source for an official same-day
                # revision (OGRA rates are announced as news). The
                # general mix's SEO tracker pages claim "today" but
                # are stale for weeks; without this the news value
                # (2 texts) loses to the stale value's answer +
                # snippets (live 2026-12-15: petrol Rs 311 in 2 news
                # snippets vs Rs 313 in answer + 2 tracker snippets).
                # Same size as the fresh bonus, not decisive alone:
                # a stale news value still carries -5.
                weight += 2 if pub == "Tavily News" else 0
                # Commodity-proximity bonus (+2): the amount next to the
                # ASKED commodity's name is the asked price — a snippet
                # listing several prices ("Petrol Rs 313, Diesel Rs 328")
                # must not hand diesel's price to a petrol question
                # (live 2026-12-14 ~12:15 PKT).
                weight += 2 if near_com else 0
                # Recency decay applies to the whole vote (a stale value
                # keeps its -5, just scaled — the penalty still bites).
                weight *= decay
                prev = best_in_text.get(key)
                if prev is None or weight > prev[0]:
                    best_in_text[key] = (weight, display, val, fresh,
                                         stale, near_com)
            for key, (weight, display, val, fresh, stale, near_com) in (
                    best_in_text.items()):
                if key in votes:
                    votes[key][1] += weight
                    votes[key][5] += 1
                    votes[key][6] = (votes[key][6]
                                     or idx > 0 or not answer_first)
                    votes[key][7] += 1 if fresh else 0
                    votes[key][8] += 1 if stale else 0
                    votes[key][9] += 1 if near_com else 0
                else:
                    votes[key] = [display, weight, idx,
                                  _evidence_window(clean, val, display),
                                  pub, 1, idx > 0 or not answer_first,
                                  1 if fresh else 0,
                                  1 if stale else 0, 1 if near_com else 0]
        # Verification filter: drop answer-only values. If nothing
        # verified remains, return None (honest no-price) — never an
        # unverified generated number.
        verified = {k: v for k, v in votes.items()
                    if v[6] or v[5] >= 2}
        # DEPLOY C — KNOWN-WRONG GUARD: a value the table lists as
        # never-serve (diesel Rs 337/332/328/353/14, silver $57.69/
        # $46.02/$43.69, gold $3,730.84) is dropped even when
        # snippets back it — the snippets are stale pages, the
        # table is the authority. Live 2026-12-15: diesel came back
        # Rs 337 from the live mix after the research gate.
        _wrong = set()
        for _w in known_wrong_values(commodity):
            try:
                _wrong.add(round(float(_w), 2))
            except (TypeError, ValueError):
                pass
        if _wrong:
            verified = {k: v for k, v in verified.items()
                        if round(k[0], 2) not in _wrong}
        # Canonical-currency preference (Deploy C): for a Pakistani
        # fuel question the Rs quote is the answer — a $/litre
        # international listing in the freshest band must not win
        # just because the Rs quote sits in a 2-day-old text ("Petrol
        # down Rs2, diesel sees Rs5 decline" states no absolute
        # price at all). A band only counts if it yields a verified
        # canonical-currency value; otherwise the band loop widens.
        # The LAST band falls back to any currency (best effort).
        _canon_cur = _CANONICAL_CURRENCY.get(commodity or "", "")
        _canon = {k: v for k, v in verified.items()
                  if not _canon_cur or k[2] == _canon_cur}
        if require_canonical and _canon_cur and not _canon:
            return None
        if _canon:
            verified = _canon
        result = None
        if verified:
            best_key = max(verified,
                           key=lambda k: (verified[k][1], -verified[k][2]))
            # Headline-unit rule (gold/silver): a per-gram value is never
            # the headline quote when a per-ounce/per-tola value exists.
            # The fresh bonus can otherwise let a gram value that appears
            # in every text outvote the ounce value (live 2026-12-14
            # ~09:12 PKT battery: $120.11/gram beat $3,725.79/ounce).
            if commodity in ("gold", "sona", "silver", "chandi"):
                _bval, bunit, _bcur = best_key
                if bunit == "per gram":
                    ounces = {k: v for k, v in verified.items()
                              if k[1] in ("per ounce", "per tola")}
                    if ounces:
                        best_key = max(ounces,
                                       key=lambda k: (ounces[k][1], -ounces[k][2]))
            # WINNER's (unit, currency) for the disagreement guard
            # below — NOT the loop-leaked `unit` (unit of the last
            # candidate processed, Deploy C: the guard compared the
            # wrong unit's values).
            _val, unit, currency = best_key
            display, _score, _idx, evidence, pub, _n, _s, n_fresh, n_stale, _n_near = (
                verified[best_key])
            # Stale-only winner: every verified occurrence of the winning
            # value is a history row — no text states it as today's
            # price. Serving it would be a WRONG price; the honest
            # no-price reply beats a stale number (live 2026-12-14:
            # petrol "Rs 390.79" / diesel "Rs 353" were the only
            # snippet-backed values, both November rows). A value with
            # no fresh AND no stale marker (e.g. an FX rate snippet
            # "1 USD = 276.50 PKR") is served — a rate page states the
            # current rate by nature.
            if n_fresh == 0 and n_stale > 0:
                return None
            # Disagreement guard (REDESIGNED Deploy C, round 4): trip
            # ONLY on a genuine coin-flip — the TOP TWO values by vote
            # weight disagree wildly AND either the leader is thinly
            # supported (<= 2 texts) or the weights are close
            # (runner-up >= half the leader). The old min-vs-max rule
            # let ANY wild value veto the price (a change amount,
            # another product, a history row, a $/litre listing, a
            # 5-litre total) and killed every price live (F-A 0/11
            # across four fixes). A wild value with little support
            # against a well-supported leader is an outlier, not a
            # contradiction. R5 is preserved: BTC $47,600 (2 texts)
            # vs $81,516 (71% apart) still trips — no cluster there.
            # Stale-only values stay excluded, as do values never
            # next to the asked commodity (n_near == 0).
            # CLUSTER RULE (round 4): a leader that disagrees wildly
            # with a CLUSTER of >= 2 other values that agree with
            # each other (within 15% of the runner-up) and whose
            # COMBINED weight is >= HALF the leader's is the outlier,
            # not a contradiction — serve the cluster's best value
            # instead of None. Half, not all: the leader's weight is
            # often inflated by the generated answer parroting its
            # one snippet (answer + snippet count as 2 texts, but
            # they are the SAME source), while cluster members are
            # independent pages. Live 2026-12-15 ~01:20 PKT: silver
            # $57.69 (one stale page + the answer parroting it)
            # outweighed $42.79/$43.83/$41.83, three independent
            # pages agreeing ~$42-44; the guard called it a conflict
            # and returned no-price. A cluster that agrees IS
            # cross-verification; a lone value far from it is the
            # outlier. A stale cluster cannot outvote a fresh leader
            # (stale occurrences carry -5 each), and a cluster within
            # 15% of the leader never triggers this (the guard does
            # not trip on close values at all).
            _contenders = sorted(
                ((k[0], verified[k][1], verified[k][5], k)
                 for k in verified
                 if (k[1], k[2]) == (unit, currency)
                 and verified[k][9] > 0
                 and not (verified[k][7] == 0 and verified[k][8] > 0)),
                key=lambda t: -t[1])
            # ARTIFACT FILTER (round 9): a contender orders of
            # magnitude away from the leader is not a competing
            # price — it is a parsing artifact (a snippet truncated
            # mid-number, "$3, ...", a time fragment, a change
            # amount that slipped the filters). Live 2026-12-15:
            # the timestamp-first gold text carried "$3,665.10" AND
            # a truncated "$3" tail; the guard compared $3,665.10
            # with $3.00 (122,000% apart), tripped, found no
            # cluster, and returned no-price — killing the correct
            # timestamped quote. Contenders within 20x of the
            # leader still trip the guard (R5 BTC $47,600 vs
            # $81,516 is 1.7x; silver $42.05 vs $57.69 is 1.4x).
            if _contenders:
                _lead_v = _contenders[0][0]
                _contenders = [c for c in _contenders
                               if _lead_v / 20 <= c[0] <= _lead_v * 20]
            if len(_contenders) >= 2:
                (_v1, _w1, _n1, _k1), (_v2, _w2, _n2, _k2) = (
                    _contenders[0], _contenders[1])
                _lo, _hi = min(_v1, _v2), max(_v1, _v2)
                if (_lo > 0 and (_hi - _lo) / _lo > 0.15
                        and (_n1 <= 2 or _w2 >= 0.5 * _w1)):
                    _cluster = [c for c in _contenders[1:]
                                if abs(c[0] - _v2) / _v2 <= 0.15
                                and abs(c[0] - _v1) / _v1 > 0.15]
                    if (len(_cluster) >= 2
                            and sum(c[1] for c in _cluster) >= 0.5 * _w1):
                        # Leader is the outlier: serve the cluster's
                        # best value (the runner-up — contenders are
                        # weight-sorted). Same unit/currency, and
                        # cluster members are contenders, so none is
                        # stale-only.
                        best_key = _k2
                        display, _score, _idx, evidence, pub, _n, _s, \
                            n_fresh, n_stale, _n_near = (
                                verified[best_key])
                    else:
                        return None
            result = {"commodity": commodity, "value": display,
                      "unit": unit,
                      # The DISPLAY date is the date the price is
                      # FOR — today (PKT). The sources announcing
                      # it are usually dated yesterday evening
                      # (the Dec 15 OGRA rates were announced
                      # Dec 14), so newest.strftime would print
                      # "14 Dec 2026" under a Dec 15 price — the
                      # user asks "aaj ka price" and must see
                      # today's date. The sources list below keeps
                      # the ACTUAL source date (the quality gate's
                      # no_invention check reads it from there).
                      "date": _today_pkt().strftime("%d %b %Y"),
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
                      "evidence": evidence}
        return result

    min_age = min((age for _t, _p, age in texts), default=None)
    result = None
    # TIMESTAMP-FIRST FOR SPOT METALS (round 8): gold/silver move
    # intraday, and the vote counts TEXTS — a stale Tavily crawl
    # (many pages, no timestamp, all ~$3,730) outvotes the one live
    # quote (Serper $3,656.90, 'as of December 14, 12:29 p.m. ET').
    # The explicitly timestamped quote is verifiably current, so
    # the value from the text with the LATEST intraday stamp (today
    # or yesterday) is served first; the general vote is only the
    # fallback when no text carries a current stamp. The generated
    # answer (texts[0]) never participates — it can quote a
    # timestamp from a stale result. Scoped to gold/silver only:
    # fuel is news-first, FX/rates pages carry no intraday stamp.
    if commodity in ("gold", "sona", "silver", "chandi"):
        _stamped = []
        for _i, (_t, _p, _age) in enumerate(texts):
            if _i == 0:
                continue  # generated answer: never a timestamp source
            _s = _intraday_stamp(_t)
            if _s is not None and (today - _s[0]).days in (0, 1):
                _stamped.append((_s, _i))
        if _stamped:
            _latest = max(_s for _s, _i in _stamped)
            _ts_texts = [texts[_i] for _s, _i in _stamped if _s == _latest]
            result = _pick(_ts_texts, answer_first=False)
    # NEWS-FIRST (round 6): for fuel, the news vertical's verified
    # value is served before the general mix is even voted on — the
    # general mix is only the fallback when the news hit yields
    # nothing (no revision article, or its _pick returns None).
    if news_texts:
        result = _pick(news_texts, answer_first=False)
    if result is None and min_age is not None:
        _bands = sorted({min_age + 1, min_age + 2,
                         PRICE_RESULT_MAX_AGE_DAYS})
        for _i, band_max in enumerate(_bands):
            result = _pick([t for t in texts if t[2] <= band_max],
                           require_canonical=(_i < len(_bands) - 1))
            if result is not None:
                break
    # Only HITS are cached. A miss must never be cached: one cold
    # start / Tavily timeout poisons the next 15 minutes with a
    # dead-end for that commodity (live 2026-12-14 ~11:47 PKT,
    # FC-016: the owner's gold question dead-ended again hours after
    # a working deploy — a cached miss from a cold call). The next
    # ask retries fresh on a warm server.
    if result:
        cache.RESEARCH_CACHE.set(cache_key, dict(result), PRICE_TTL_S)
    return result


# ------------------------------------------------------------------
# Deploy C (2026-12-15): table-first price resolution.
# "Table first, live verify second, vote third, dated fallback
# last." A price answer is only ever one of: (1) the table value,
# confirmed live; (2) a live value the table could not confirm,
# inside tolerance; (3) a dated answer that says what is known
# and when. There is no fourth option.
# ------------------------------------------------------------------

def _fmt_date_long(iso_date: str) -> str:
    """'2026-12-15' -> '15 December 2026' (the price template's
    date form). Falls back to today's date when unparseable."""
    try:
        d = date.fromisoformat((iso_date or "")[:10])
        return d.strftime("%d %B %Y").lstrip("0")
    except ValueError:
        return _today_pkt().strftime("%d %B %Y")


def _table_found(commodity, row):
    """A found-dict for a table fuel row: the table value is the
    answer, the date is the table's effective date, the authority
    is OGRA. The evidence carries the table version and the number,
    so the quality gate's claim-in-evidence check passes (the
    claim's number appears in the evidence text) and the trace
    records which table version answered."""
    val = int(row["value_pkr_per_litre"])
    eff = row.get("effective_date", "")
    auth = row.get("authority", "OGRA")
    return {
        "commodity": commodity,
        "value": f"Rs {val}",
        "unit": "per litre",
        "date": _fmt_date_long(eff),
        "authority": auth,
        "sources": [{"title": auth, "publisher": auth,
                     "published": eff}],
        "evidence": (f"OGRA price table {table_version()}: "
                     f"{commodity} Rs {val} per litre, effective "
                     f"{_fmt_date_long(eff)}"),
        "table_version": table_version(),
        "table_confirmed": True,
    }


def _metal_table_found(commodity, row):
    """A found-dict for a table metal row (research-off path): the
    table centre is the answer, labelled with its as-of date + time
    — never presented as a live quote. The evidence carries the table
    version and the number, so the quality gate's claim-in-evidence
    check passes."""
    disp = row.get("display") or f"${row['centre_usd']}"
    as_of = row.get("as_of", "")
    _d = as_of[:10]
    date_str = _fmt_date_long(_d)
    return {
        "commodity": commodity,
        "value": disp,
        "unit": "per ounce",
        "date": date_str,
        "authority": "",
        "sources": [{"title": "Price table", "publisher": "Price table",
                     "published": _d}],
        "evidence": (f"Price table {table_version()}: {commodity} "
                     f"{disp} per ounce, as of {date_str}"),
        "table_version": table_version(),
        "table_confirmed": True,
    }


def _metal_row_current(row):
    """A metal row is current only on its as-of day (the band is
    valid ONLY on that day — the table's own note). On a later day
    the dated fallback answers instead, never the old centre as
    today's price."""
    try:
        as_of = date.fromisoformat((row.get("as_of", "") or "")[:10])
    except ValueError:
        return False
    return as_of == _today_pkt()


def _fuel_news_confirm(commodity, deadline=None):
    """News-first confirmation for a fuel row. Returns
    (confirmed, live_value, support): confirmed=True when at least
    one fresh news text states the table value as today's price;
    live_value is the best-supported DIFFERENT fresh value (or
    None); support is how many news texts carry that value.
    Uses _candidates directly (not the _pick vote) — the
    confirmation question is narrower than the vote: does a fresh
    source state this exact number?"""
    row = fuel_row(commodity)
    if row is None:
        return False, None, 0
    table_val = float(row["value_pkr_per_litre"])
    texts = _fuel_news_texts(commodity, deadline)
    if not texts:
        return False, None, 0
    support = {}
    for text, _pub, _age in texts:
        clean = research.sanitize_fetched_text(text)
        seen_here = set()
        for display, val, unit, near_unit, fresh, stale, near_com, day in (
                _candidates(clean, None, commodity)):
            if not fresh or stale:
                continue
            key = round(val, 2)
            if key not in seen_here:
                seen_here.add(key)
                support[key] = support.get(key, 0) + 1
    if not support:
        return False, None, 0
    if support.get(round(table_val, 2), 0) >= 1:
        return True, None, support[round(table_val, 2)]
    best_val, best_n = max(support.items(), key=lambda kv: kv[1])
    return False, best_val, best_n


def _fuel_row_current(row):
    """A fuel row is current while its effective date is no more
    than 15 days old (OGRA revises roughly every 15 days; the
    next announcement is expected ~29 Dec 2026 — never hard-coded,
    the window is the rule)."""
    try:
        eff = date.fromisoformat((row.get("effective_date") or "")[:10])
    except ValueError:
        return False
    return 0 <= (_today_pkt() - eff).days <= 15


def _resolve_fuel(commodity, subject, lang, deadline=None):
    """Table-first fuel resolution. The table is the candidate; the
    news-first path confirms it. A live value from >= 2 fresh
    OGRA-news texts overrides a stale table (and flags it); no
    confirmation serves the table while it is in its window; an
    expired table serves the dated fallback, never the old number
    as current."""
    row = fuel_row(commodity)
    if row is None:
        found = (research_price(commodity, subject, deadline=deadline)
                 if config.RESEARCH_ENABLED else None)
        return {"found": found, "text": None, "table_stale": False,
                "table_version": table_version(), "source": "live"}
    # Owner order 2026-12-15 ~22:14: research OFF in the answer
    # path — no live news confirmation; the table serves while it is
    # in its window, else the dated fallback below.
    if not config.RESEARCH_ENABLED:
        if _fuel_row_current(row):
            return {"found": _table_found(commodity, row), "text": None,
                    "table_stale": False,
                    "table_version": table_version(), "source": "table"}
        return {"found": None,
                "text": dated_fallback_text(commodity, lang),
                "table_stale": True, "table_version": table_version(),
                "source": "dated"}
    confirmed, live_val, support = _fuel_news_confirm(commodity, deadline)
    if confirmed:
        return {"found": _table_found(commodity, row), "text": None,
                "table_stale": False, "table_version": table_version(),
                "source": "table"}
    if live_val is not None and support >= 2:
        _wrong = set()
        for _w in known_wrong_values(commodity):
            try:
                _wrong.add(round(float(_w), 2))
            except (TypeError, ValueError):
                pass
        if round(live_val, 2) not in _wrong:
            found = {
                "commodity": commodity,
                "value": f"Rs {live_val:g}",
                "unit": "per litre",
                "date": _today_pkt().strftime("%d %B %Y"),
                "authority": "OGRA",
                "sources": [{"title": "OGRA", "publisher": "OGRA",
                             "published": _today_pkt().isoformat()}],
                "evidence": (f"OGRA news: {commodity} "
                             f"Rs {live_val:g} per litre"),
                "table_version": table_version(),
                "table_stale": True,
            }
            return {"found": found, "text": None, "table_stale": True,
                    "table_version": table_version(), "source": "live"}
    # Deploy G LIVE-DATA FRESHNESS (owner order 2026-12-16 ~09:50):
    # no fresh news confirmed the table and no live value was
    # found — the table serves as TODAY's price ONLY when its
    # effective date IS today. OGRA revises daily, so a row dated
    # before today is NOT today's price: the answer is the DATED
    # fallback (last verified rate + its date), never yesterday's
    # number presented as today's. The 15-day window
    # (_fuel_row_current) is only the outer bound for the dated
    # fallback in the research-off branch, not a licence to serve
    # a stale row as current.
    eff = (row.get("effective_date") or "")[:10]
    if eff == _today_pkt().isoformat():
        return {"found": _table_found(commodity, row), "text": None,
                "table_stale": False, "table_version": table_version(),
                "source": "table"}
    return {"found": None, "text": dated_fallback_text(commodity, lang),
            "table_stale": True, "table_version": table_version(),
            "source": "dated"}


def _resolve_metal(commodity, subject, lang, deadline=None):
    """Metals: live fetch is primary; the table is the verification
    anchor. A quote inside the band is served; a small intraday
    drift (within 2% of centre) is the spot moving, not a wrong
    value — served live. Anything further out is suspect: the dated
    fallback with the last verified quote, never the suspect number
    as today's."""
    row = metal_row(commodity)
    # Owner order 2026-12-15 ~22:14: research OFF in the answer
    # path — no live metal fetch. The table centre serves on its
    # as-of day, labelled with its date; on a later day the dated
    # fallback (last verified quote + date) answers instead.
    if not config.RESEARCH_ENABLED:
        if row is not None and _metal_row_current(row):
            return {"found": _metal_table_found(commodity, row),
                    "text": None, "table_stale": False,
                    "table_version": table_version(), "source": "table"}
        return {"found": None,
                "text": (metal_dated_fallback(commodity, lang)
                         if row else None),
                "table_stale": bool(row),
                "table_version": table_version(),
                "source": "dated" if row else "live"}
    found = research_price(commodity, subject, deadline=deadline)
    if found is None:
        return {"found": None,
                "text": (metal_dated_fallback(commodity, lang)
                         if row else None),
                "table_stale": bool(row),
                "table_version": table_version(),
                "source": "dated" if row else "live"}
    if row is None:
        return {"found": found, "text": None, "table_stale": False,
                "table_version": table_version(), "source": "live"}
    val = _amount_value(found["value"])
    low, high = row["band_usd"]
    centre = row["centre_usd"]
    if val is not None and low <= val <= high:
        found = dict(found)
        found["table_version"] = table_version()
        return {"found": found, "text": None, "table_stale": False,
                "table_version": table_version(), "source": "live"}
    if (val is not None and centre
            and abs(val - centre) / centre <= 0.02):
        found = dict(found)
        found["table_version"] = table_version()
        return {"found": found, "text": None, "table_stale": False,
                "table_version": table_version(), "source": "live"}
    return {"found": None, "text": metal_dated_fallback(commodity, lang),
            "table_stale": True, "table_version": table_version(),
            "source": "dated"}


def _currency_table_found(commodity, row):
    """A found-dict for a table currency row: the interbank rate is
    the headline value; the open-market buying/selling rates ride
    alongside so the render carries BOTH markets. The evidence
    carries all three numbers + the table version, so the quality
    gate's claim-in-evidence check passes and the trace records
    which table version answered."""
    inter = row["interbank_pkr"]
    buy = row["open_market_buying_pkr"]
    sell = row["open_market_selling_pkr"]
    eff = row.get("effective_date", "")
    auth = row.get("authority", "SBP + open market")
    return {
        "commodity": commodity,
        "value": f"Rs {inter:g}",
        "unit": "per US dollar",
        "date": _fmt_date_long(eff),
        "authority": auth,
        "interbank": f"Rs {inter:g}",
        "open_buying": f"Rs {buy:g}",
        "open_selling": f"Rs {sell:g}",
        "sources": [{"title": auth, "publisher": auth,
                     "published": eff}],
        "evidence": (f"Price table {table_version()}: dollar "
                     f"interbank Rs {inter:g}, open market buying "
                     f"Rs {buy:g} / selling Rs {sell:g}, effective "
                     f"{_fmt_date_long(eff)}"),
        "table_version": table_version(),
        "table_confirmed": True,
    }


def _currency_row_current(row):
    """A currency row is current only on its as-of day (FX moves
    intraday; the interbank figure is the latest SBP close). On a
    later day the dated fallback answers instead, never the old
    numbers as today's price."""
    try:
        as_of = date.fromisoformat((row.get("as_of", "") or "")[:10])
    except ValueError:
        return False
    return as_of == _today_pkt()


def currency_dated_fallback(commodity, lang):
    """The dated fallback for an expired currency row: the last
    verified interbank + open-market rates WITH their date, never
    the old numbers as current."""
    row = currency_row(commodity)
    if row is None:
        return no_price_text(lang, commodity)
    inter = row["interbank_pkr"]
    buy = row["open_market_buying_pkr"]
    sell = row["open_market_selling_pkr"]
    eff = _fmt_date_long(row.get("effective_date", ""))
    _subject, name_ur, name_script = COMMODITIES[commodity]
    if lang == "ur":
        return (f"آج {name_script} کا لائیو ریٹ ابھی نہیں مل سکا — آخری "
                f"تصدیق شدہ انٹربینک ریٹ Rs {inter:g} تھا اور اوپن مارکیٹ "
                f"میں خرید Rs {buy:g} / فروخت Rs {sell:g} تھی "
                f"({eff}, SBP + open market)۔")
    if lang == "en":
        return (f"I could not get a live {_en_name(commodity)} quote right now — the "
                f"last verified interbank rate was Rs {inter:g} and the "
                f"open market was buying Rs {buy:g} / selling "
                f"Rs {sell:g} ({eff}, SBP + open market).")
    return (f"Aaj {name_ur} ka live rate abhi nahi mil saka — aakhri "
            f"tasdeeq-shuda interbank rate Rs {inter:g} tha aur open "
            f"market mein buying Rs {buy:g} / selling Rs {sell:g} thi "
            f"({eff}, SBP + open market).")


def _resolve_currency(commodity, subject, lang, deadline=None):
    """Currencies: table-first, like fuels/metals. The table is
    parent-verified (SBP close + open-market quotes); live research
    NEVER overrides it with a stray number — that is exactly how a
    single source served Rs 275.82 with no market named
    (2026-12-16). A newer close arrives via the next table version.
    While the row is current it serves; on a later day the dated
    fallback answers instead."""
    row = currency_row(commodity)
    if row is None:
        found = (research_price(commodity, subject, deadline=deadline)
                 if config.RESEARCH_ENABLED else None)
        return {"found": found, "text": None, "table_stale": False,
                "table_version": table_version(), "source": "live"}
    if _currency_row_current(row):
        return {"found": _currency_table_found(commodity, row),
                "text": None, "table_stale": False,
                "table_version": table_version(), "source": "table"}
    return {"found": None,
            "text": currency_dated_fallback(commodity, lang),
            "table_stale": True, "table_version": table_version(),
            "source": "dated"}


_YESTERDAY_WORDS = {"kal", "yesterday", "guzra", "guzrey", "pichla",
                    "pichle"}


def price_timeframe(message: str) -> str:
    """'today' (default) or 'yesterday': the user asks about
    yesterday's price ("Kal diesel kitne ka tha?"). A future marker
    ("hoga", "will") means tomorrow's price — unknowable, so today
    is the closest honest answer. Otherwise "kal" alone means
    yesterday in a price question: the slot-change path resolves
    "Aur kal?" to "Kal diesel ka rate kya hai?" (no past word by
    construction), and tomorrow's rate is never announced yet."""
    low = (message or "").lower()
    words = set(re.findall(r"[a-z]+", low))
    if words & {"aaj", "today", "abhi", "now"}:
        return "today"
    if words & {"hoga", "hogi", "hoge", "will", "shall"}:
        return "today"
    if words & _YESTERDAY_WORDS:
        return "yesterday"
    return "today"


def yesterday_text(commodity, lang):
    """Yesterday's fuel price from the table's previous row,
    labelled with its date — never presented as today's."""
    row = fuel_row(commodity)
    if row is None:
        return None
    prev_val = row.get("previous_value_pkr_per_litre")
    if prev_val is None:
        return None
    prev_eff = row.get("previous_effective", "")
    _end = (prev_eff or "").split(" to ")[-1].strip()
    date_str = _fmt_date_long(_end)
    val = int(prev_val)
    _subject, name_ur, name_script = COMMODITIES[commodity]
    if lang == "ur":
        return (f"کل {name_script} کی قیمت Rs {val} per litre تھی "
                f"({date_str}, OGRA)۔")
    if lang == "en":
        return (f"Yesterday {_en_name(commodity)} was Rs {val} per litre "
                f"({date_str}, OGRA).")
    return (f"Kal {name_ur} Rs {val} per litre tha "
            f"({date_str}, OGRA).")


def dated_fallback_text(commodity, lang):
    """The dated fallback for an expired fuel row: the last
    verified rate WITH its date, never the old number as current,
    never a bare 'try later'."""
    row = fuel_row(commodity)
    if row is None:
        return no_price_text(lang, commodity)
    val = int(row["value_pkr_per_litre"])
    eff = _fmt_date_long(row.get("effective_date", ""))
    _subject, name_ur, name_script = COMMODITIES[commodity]
    if lang == "ur":
        return (f"{name_script} کا آخری تصدیق شدہ ریٹ Rs {val} per litre تھا "
                f"({eff}, OGRA)۔ نیا ریٹ ابھی کنفرم نہیں ہوا — تھوڑی دیر "
                f"بعد دوبارہ پوچھیں۔")
    if lang == "en":
        return (f"The last verified {_en_name(commodity)} rate was Rs {val} per litre "
                f"({eff}, OGRA). The new rate is not confirmed yet — "
                f"please check again shortly.")
    return (f"{name_ur} ka aakhri tasdeeq-shuda rate Rs {val} per litre tha "
            f"({eff}, OGRA). Naya rate abhi confirm nahi hua — thodi der "
            f"baad dobara poochein.")


def metal_dated_fallback(commodity, lang):
    """The dated fallback for a metal whose live fetch failed or
    went suspect: the last verified quote LABELLED with its as-of
    date + time, never the stale quote as today's."""
    row = metal_row(commodity)
    if row is None:
        return no_price_text(lang, commodity)
    disp = row.get("display") or f"${row['centre_usd']}"
    as_of = row.get("as_of", "")
    _d = as_of[:10]
    _t = as_of.split("~", 1)[1].strip() if "~" in as_of else ""
    stamp = _fmt_date_long(_d) + (f", {_t}" if _t else "")
    _subject, name_ur, name_script = COMMODITIES[commodity]
    if lang == "ur":
        return (f"آج {name_script} کا لائیو ریٹ ابھی نہیں مل سکا — آخری "
                f"تصدیق شدہ ریٹ {disp} per ounce تھا ({stamp})۔")
    if lang == "en":
        return (f"I could not get a live {_en_name(commodity)} quote right now — the "
                f"last verified rate was {disp} per ounce ({stamp}).")
    return (f"Aaj {name_ur} ka live rate abhi nahi mil saka — aakhri "
            f"tasdeeq-shuda rate {disp} per ounce tha ({stamp}).")


def detect_stated_price(message: str, commodity: str):
    """The price the USER states in their question ("Chandi $46.02
    ki hai, sahi hai na?", "Gold is $3,730.84 today, right?",
    "Diesel Rs.332 likha hai, ye kitne paisay hain?"). Returns
    (value, currency) or None. Only fires when the message carries
    a confirmation/correction cue — a bare price mention in a
    normal question is not a stated-price ask."""
    low = (message or "").lower()
    # The trailing \b after "right?" would never match ("?" is a
    # non-word char, so there is no boundary after it at end of
    # string) — the leading \b alone anchors the cue.
    if not re.search(r"\b(sahi hai na|sahi hai|right\?|correct|"
                     r"likha hai|kitne paisay|kitne paise)", low):
        return None
    # Case-insensitive amount match: stage_retrieval canonicalizes
    # the message to lowercase ("Rs.332" -> "rs.332") before step
    # 9d, and _AMOUNT_RE itself is case-sensitive.
    for m in re.finditer(_AMOUNT_RE.pattern, message, re.IGNORECASE):
        val = _amount_value(m.group(0))
        if val is None or val <= 0:
            continue
        cur = "$" if m.group(0).strip().startswith("$") else "Rs"
        return val, cur
    return None


def correction_text(commodity, stated, lang, message: str):
    """Correct (or confirm) a price the user states. Returns the
    reply text, or None when the stated value is not something
    this path judges (then the normal price path runs). The wrong
    value appears ONLY inside an explicit correction — never as
    the current price."""
    val, cur = stated
    canon = _CANON_TABLE_KEY.get(commodity or "")
    _subject, name_ur, name_script = COMMODITIES[commodity]
    # (a) Broken "Rs." display in the question itself ("Diesel
    # Rs.332 likha hai, ye kitne paisay hain?"): the dot after Rs
    # is punctuation, never a decimal point — the amount is whole
    # rupees, not paisa. The reply explains this WITHOUT writing
    # the broken string (any "Rs." + digits is an automatic
    # battery fail) and gives today's correct price.
    if re.search(r"Rs\.\s*\d", message or "", re.IGNORECASE) and canon in (
            "petrol", "diesel"):
        row = fuel_row(commodity)
        if row is None:
            return None
        current = int(row["value_pkr_per_litre"])
        eff = _fmt_date_long(row.get("effective_date", ""))
        if lang == "ur":
            return (f"Rs کے بعد والا dot decimal point نہیں ہے — وہ صرف "
                    f"punctuation ہے، اس لیے وہ پوری رقم ہے، چند پیسے نہیں۔ "
                    f"آج {name_script} Rs {current} per litre ہے "
                    f"({eff}, OGRA)۔")
        if lang == "en":
            return (f"The dot after Rs is punctuation, not a decimal "
                    f"point — so it is the whole amount, not a few "
                    f"paisa. Today {_en_name(commodity)} is Rs {current} per litre "
                    f"({eff}, OGRA).")
        return (f"Rs ke baad wala dot decimal point nahi hai — woh sirf "
                f"punctuation hai, is liye woh poori raqam hai, chand "
                f"paisay nahi. Aaj {name_ur} Rs {current} per litre hai "
                f"({eff}, OGRA).")
    if canon in ("petrol", "diesel"):
        row = fuel_row(commodity)
        if row is None:
            return None
        current = float(row["value_pkr_per_litre"])
        prev = row.get("previous_value_pkr_per_litre")
        eff = _fmt_date_long(row.get("effective_date", ""))
        if abs(val - current) < 0.01:
            if lang == "ur":
                return (f"جی ہاں — آج {name_script} Rs {int(current)} "
                        f"per litre ہے ({eff}, OGRA)۔")
            if lang == "en":
                return (f"Yes — today {_en_name(commodity)} is Rs {int(current)} "
                        f"per litre ({eff}, OGRA).")
            return (f"Haan, sahi hai — aaj {name_ur} Rs {int(current)} "
                    f"per litre hai ({eff}, OGRA).")
        if prev is not None and abs(val - float(prev)) < 0.01:
            if lang == "ur":
                return (f"نہیں — Rs {int(prev)} کل کا ریٹ تھا؛ آج "
                        f"{name_script} Rs {int(current)} per litre ہے "
                        f"({eff}, OGRA)۔")
            if lang == "en":
                return (f"No — Rs {int(prev)} was yesterday's rate; "
                        f"today {_en_name(commodity)} is Rs {int(current)} per litre "
                        f"({eff}, OGRA).")
            return (f"Nahi — Rs {int(prev)} kal ka rate tha; aaj "
                    f"{name_ur} Rs {int(current)} per litre hai "
                    f"({eff}, OGRA).")
        if lang == "ur":
            return (f"نہیں — آج {name_script} Rs {int(current)} per litre ہے "
                    f"({eff}, OGRA)۔")
        if lang == "en":
            return (f"No — today {_en_name(commodity)} is Rs {int(current)} per litre "
                    f"({eff}, OGRA).")
        return (f"Nahi — aaj {name_ur} Rs {int(current)} per litre hai "
                f"({eff}, OGRA).")
    if canon in ("gold", "silver"):
        row = metal_row(commodity)
        if row is None:
            return None
        low, high = row["band_usd"]
        centre = row["centre_usd"]
        disp = row.get("display") or f"${centre}"
        stamp = _fmt_date_long(row.get("as_of", "")[:10])
        if low <= val <= high:
            if lang == "ur":
                return (f"جی ہاں — آج {name_script} {disp} per ounce ہے "
                        f"({stamp})۔")
            if lang == "en":
                return f"Yes — today {_en_name(commodity)} is {disp} per ounce ({stamp})."
            return f"Haan, sahi hai — aaj {name_ur} {disp} per ounce hai ({stamp})."
        if lang == "ur":
            return (f"نہیں — آج {name_script} {disp} per ounce ہے "
                    f"({stamp})۔")
        if lang == "en":
            return f"No — today {_en_name(commodity)} is {disp} per ounce ({stamp})."
        return f"Nahi — aaj {name_ur} {disp} per ounce hai ({stamp})."
    return None


def resolve_price(commodity, subject, message, lang, deadline=None):
    """Deploy C table-first price resolution. Returns
    {"found": found|None, "text": str|None, "table_stale": bool,
     "table_version": str, "source": str}.
    found -> render with render_price (claim/evidence ride on it);
    text -> use as the answer directly (correction / yesterday /
    dated fallback, origin honest)."""
    canon = _CANON_TABLE_KEY.get(commodity or "")
    # 1. Stated-price correction (the user states a value).
    stated = detect_stated_price(message or "", commodity)
    if stated is not None:
        text = correction_text(commodity, stated, lang, message or "")
        if text is not None:
            return {"found": None, "text": text, "table_stale": False,
                    "table_version": table_version(), "source": "correction"}
    # 2. Yesterday's price.
    if price_timeframe(message or "") == "yesterday":
        text = yesterday_text(commodity, lang)
        if text is not None:
            return {"found": None, "text": text, "table_stale": False,
                    "table_version": table_version(), "source": "yesterday"}
    # 3. Table-first for fuels, live+band for metals, table-first
    # for currencies (interbank + open market, both markets named).
    if canon in ("petrol", "diesel"):
        return _resolve_fuel(commodity, subject, lang, deadline)
    if canon in ("gold", "silver"):
        return _resolve_metal(commodity, subject, lang, deadline)
    if canon in ("dollar",):
        return _resolve_currency(commodity, subject, lang, deadline)
    # 4. Everything else: the existing live engine — OFF while
    # research is off (owner order 2026-12-15 ~22:14); the caller
    # then serves the honest no-price text, never a guess.
    found = (research_price(commodity, subject, deadline=deadline)
             if config.RESEARCH_ENABLED else None)
    return {"found": found, "text": None, "table_stale": False,
            "table_version": table_version(), "source": "live"}


# ------------------------------------------------------------------
# Deploy G ANY-PRICE-LIVE (owner order 2026-12-16 ~09:52):
# "Jis cheez ka main is se price poochhoon, mujhe LIVE internet
# se bataye." A price question for something with NO table row —
# a PSX stock (PRL), a US stock (Netflix/NFLX), an Amazon/Daraz
# product — is answered LIVE from the internet at answer time,
# with the as-of date. Never a frozen table (none exists for
# these), never a guess: no live value -> the honest limitation.
# Private companies have NO public stock price, so the honest
# answer is the latest reported valuation + its date, never an
# invented quote (SpaceX, Twitter/X are private — X since Oct
# 2022).
# ------------------------------------------------------------------

# Companies with no public stock: a price question names the
# company, the answer is its latest reported valuation.
PRIVATE_COMPANIES = {
    "spacex": "SpaceX",
    "starlink": "Starlink (SpaceX)",
    "twitter": "X (Twitter)",
    "openai": "OpenAI",
    "bytedance": "ByteDance",
    "stripe": "Stripe",
}

# Well-known US names -> ticker, used ONLY to build the search
# query ("Netflix NFLX stock price today"), never in the answer.
US_TICKERS = {
    "netflix": "NFLX", "apple": "AAPL", "tesla": "TSLA",
    "amazon": "AMZN", "google": "GOOGL", "alphabet": "GOOGL",
    "microsoft": "MSFT", "meta": "META", "facebook": "META",
    "nvidia": "NVDA", "amd": "AMD", "intel": "INTC",
    "disney": "DIS", "toyota": "TM", "samsung": "005930",
}

# PSX (Pakistan Stock Exchange) symbols -> full company name.
# A bare PSX ticker ("PRL ka live price kya hai?") must search
# the PSX quote in PKR — never a same-letter US ticker in dollars.
# Live 2026-12-16: "PRL stock price today" returned "$17.24"
# (a US instrument) while PRL on the PSX was Rs ~80. The map
# scopes the query ("Pakistan Refinery PRL PSX share price PKR
# today") so PSX sources win the vote. Well-known PSX symbols
# only; an unknown symbol still works through the generic path.
PSX_SYMBOLS = {
    "prl": "Pakistan Refinery", "ogdc": "Oil & Gas Development Company",
    "ppl": "Pakistan Petroleum", "pso": "Pakistan State Oil",
    "hbl": "Habib Bank", "ubl": "United Bank", "mcb": "MCB Bank",
    "engro": "Engro Corporation", "luck": "Lucky Cement",
    "hubc": "Hub Power Company", "ffc": "Fauji Fertilizer",
    "efert": "Engro Fertilizers", "mari": "Mari Energies",
    "pol": "Pakistan Oilfields", "atrl": "Attock Refinery",
    "nrl": "National Refinery", "bafl": "Bank Alfalah",
    "mebl": "Meezan Bank", "sys": "Systems Limited",
    "trg": "TRG Pakistan", "kel": "K-Electric",
    "kapco": "Kot Addu Power", "nestle": "Nestle Pakistan",
    "colg": "Colgate-Palmolive Pakistan", "searl": "Searle Pakistan",
    "mlcf": "Maple Leaf Cement", "dgkc": "D.G. Khan Cement",
    "fccl": "Fauji Cement", "mtl": "Millat Tractors",
    "indu": "Indus Motor", "psmc": "Pak Suzuki Motor",
}

_ANY_PRICE_WORDS = {"price", "prices", "rate", "rates", "qemat",
                    "qeemat", "kimat", "keemat", "bhaav", "bhav",
                    "bhao", "value", "cost", "costs", "kitne",
                    "kitna", "kitni", "qimat"}

# STRONG price words: these alone mark a price ask. "kitne /
# kitna / kitni" alone do NOT — they also mean "how many" ("Ek
# saal mein kitne mahine hote hain?", "Mount Everest ki unchai
# kitni hai?", "Islamabad ki abadi kitni hai?"). A bare kitne
# only marks a price ask in the "kitne ka" construction ("kapda
# kitne ka hai" — how much does it cost) or with a stock marker
# ("Tesla stock kitna hai?"). A bare kitne + any noun used to
# route every "how many" question to the no-price text (live
# 2026-12-16: months, height, population and match duration all
# answered as prices). _ANY_PRICE_WORDS keeps kitne for the
# strip set; the trigger below is the strict rule.
_ANY_STRONG_PRICE_WORDS = {"price", "prices", "rate", "rates",
                           "qemat", "qeemat", "kimat", "keemat",
                           "bhaav", "bhav", "bhao", "value", "cost",
                           "costs", "qimat"}
_ANY_KITNA_KA_RE = re.compile(r"\b(kitne|kitna|kitni)\s+(ka|ki|ke)\b")

# Words stripped when extracting the subject: price words,
# question words, politeness, marketplaces, stock words.
_ANY_STRIP = _ANY_PRICE_WORDS | {
    "kya", "kia", "hai", "hy", "ka", "ki", "ke", "aaj", "today",
    "live", "batao", "bataein", "bata", "do", "mujhe", "zara",
    "please", "par", "mein", "main", "se", "kaunsa", "konsa",
    "kahan", "tak", "gaya", "gayi", "gaye", "hoga", "hogi",
    "abhi", "current", "latest", "stock", "stocks", "share",
    "shares", "psx", "nasdaq", "nyse", "amazon", "daraz",
    "aur", "or", "the", "is", "what", "s", "ki", "company",
    "bataen", "batayen", "chahiye", "wala", "wali",
}

# Short tokens that are ordinary words, never a ticker/product.
_COMMON_SHORT = {"aaj", "kal", "kya", "kia", "hai", "ka", "ki",
                 "ke", "aur", "par", "mein", "the", "is", "to",
                 "of", "in", "on", "at", "by", "for", "bhi",
                 "yeh", "ye", "wo", "woh", "kab", "kahan", "tak",
                 "gaya", "live", "rate", "batao", "sona", "sone",
                 "chandi", "cheeni", "aata", "gandum", "piyaz",
                 "chawal", "tamatar", "kapda", "kapde"}


_ANY_USAGE_VERB_RE = re.compile(
    r"\b(kitni|kitna|kitne)\b[^.?!]{0,12}\b(dalni|dalna|dalo|"
    r"daalna|milana|milao|pakana|ubalna|ubalo|banana|lagana)\b")
_ANY_EXPLICIT_PRICE = {"price", "rate", "qemat", "qeemat", "kimat",
                       "keemat", "bhaav", "bhav", "bhao", "value",
                       "qimat"}


def detect_any_price_question(message: str):
    """A price question for something with NO table row. Returns
    {"subject", "display", "query", "kind"} or None. kind is
    "private" (SpaceX/Twitter — valuation, not a quote), "stock"
    (PSX/US ticker or a stock marker), or "product" (anything
    else priced). A table-commodity question returns None — the
    table path owns it. A usage question ("chai mein cheeni
    kitni dalni") or a definitional question ("Netflix kya hai")
    is never a price question."""
    if detect_price_questions(message):
        return None
    low = (message or "").lower()
    words = set(re.findall(r"[a-z]+", low))
    stock_markers = {"stock", "stocks", "share", "shares", "psx",
                     "nasdaq", "nyse", "ticker"}
    has_stock = bool(words & stock_markers)
    has_strong = bool(words & _ANY_STRONG_PRICE_WORDS)
    has_kitna_ka = bool(_ANY_KITNA_KA_RE.search(low))
    has_kitna = bool(words & {"kitne", "kitna", "kitni"})
    kahan_tak = "kahan tak" in low
    if _ANY_USAGE_VERB_RE.search(low) and not (words & _ANY_EXPLICIT_PRICE):
        return None
    if "average" in words and not (words & _ANY_EXPLICIT_PRICE):
        return None
    tokens = [t for t in re.findall(r"[a-z]+", low)
              if t not in _ANY_STRIP]
    # "Amazon ka stock price" names the STOCK (AMZN), not the
    # marketplace: a stock marker + a known ticker name in the
    # message supplies the subject even though "amazon" is a
    # strip word. Without a stock marker, "amazon" stays the
    # marketplace ("Amazon par kapda kitne ka hai" -> product).
    ticker_keys = [k for k in US_TICKERS
                   if re.search(r"\b" + re.escape(k) + r"\b", low)]
    if not tokens and has_stock and ticker_keys:
        tokens = [ticker_keys[0]]
    if not tokens:
        return None
    looks_like_ticker = (len(tokens) == 1 and len(tokens[0]) <= 5
                         and tokens[0] not in _COMMON_SHORT)
    # STRICT trigger (see _ANY_STRONG_PRICE_WORDS): a strong price
    # word, the "kitne ka" cost construction, a stock marker with
    # a kitne, or "kahan tak" with a stock/ticker. A bare "kitne
    # mahine / kitni unchai / kitni abadi" is a "how many" question,
    # never a price ask.
    if not (has_strong or has_kitna_ka or (has_stock and has_kitna)
            or (kahan_tak and (has_stock or looks_like_ticker))):
        return None
    # PSX scope (live 2026-12-16: bare "PRL" returned a US
    # "$17.24" quote while PRL on the PSX was Rs ~80). A known
    # PSX symbol scopes the query to the PSX quote in PKR.
    for tok in tokens:
        if tok in PSX_SYMBOLS:
            name = PSX_SYMBOLS[tok]
            sym = tok.upper()
            return {"subject": tok, "display": f"{name} ({sym})",
                    "query": (f"{name} {sym} PSX share price "
                              "PKR today"),
                    "kind": "stock"}
    # Private-company check on the token set: "Elon Musk ki
    # company SpaceX ka stock price" still names SpaceX.
    for tok in tokens:
        if tok in PRIVATE_COMPANIES:
            disp = PRIVATE_COMPANIES[tok]
            return {"subject": tok, "display": disp,
                    "query": f"{disp} valuation latest",
                    "kind": "private"}
    if looks_like_ticker or has_stock or any(t in US_TICKERS
                                             for t in tokens):
        kind = "stock"
    else:
        kind = "product"
    if kind == "stock" and len(tokens) == 1 and len(tokens[0]) <= 5:
        display = tokens[0].upper()
    else:
        display = " ".join(tokens).title()
    if kind == "stock":
        ticker = US_TICKERS.get(tokens[0], "")
        q = (f"{display} {ticker} stock price today" if ticker
             else f"{display} stock price today")
    else:
        market = ""
        if "amazon" in low:
            market = "Amazon"
        elif "daraz" in low:
            market = "Daraz"
        q = f"{display} price {market} today".strip()
    return {"subject": " ".join(tokens), "display": display,
            "query": q, "kind": kind}


_VALUATION_RE = re.compile(
    r"\$\s*([\d,]+(?:\.\d+)?)\s*(billion|million|trillion)\b",
    re.IGNORECASE)


def research_valuation(display: str, deadline: float | None = None):
    """Latest reported valuation for a private company, from the
    live internet. A valuation is a $N billion/million figure —
    the generic price vote would strip the scale ("$400
    billion" -> "$400"), so this extracts the scale explicitly
    and requires the same (value, scale) in >= 2 texts. Returns
    {"value", "date", "sources", "evidence"} or None. The date
    is the REPORT date (when the valuation was published), not
    today — a months-old valuation must not wear today's date."""
    if deadline is None:
        deadline = time.monotonic() + 10
    today = _today_pkt()
    try:
        hits = search.collect_sources(f"{display} valuation latest",
                                      deadline=deadline)
    except Exception:
        return None
    votes = {}
    for _prio, _origin, hit in hits:
        hit_dates = [parse_date(s.get("published"))
                     for s in hit.get("sources") or []]
        hit_dates = [d for d in hit_dates if d is not None]
        if not hit_dates:
            continue
        if min((today - d).days for d in hit_dates) > 1:
            continue
        hit_newest = max(hit_dates)
        publisher = ((hit.get("sources") or [{}])[0].get("publisher")
                     or "" or hit.get("origin", ""))
        texts = []
        if hit.get("answer"):
            texts.append((hit["answer"], publisher, hit_newest))
        for res in hit.get("results") or []:
            t = res.get("content") or res.get("snippet") or ""
            rd = parse_date(res.get("published_date")
                            or res.get("published"))
            if rd is None:
                rd = _content_date(t)
            if rd is not None and (today - rd).days > 30:
                continue
            if t.strip():
                texts.append((t, publisher,
                              rd if rd is not None else hit_newest))
        for text, pub, d in texts:
            seen = set()
            for m in _VALUATION_RE.finditer(text):
                num = m.group(1).replace(",", "")
                try:
                    val = float(num)
                except ValueError:
                    continue
                if val <= 0:
                    continue
                scale = m.group(2).lower()
                key = (val, scale)
                if key in seen:
                    continue
                seen.add(key)
                cur = votes.get(key)
                if cur is None:
                    votes[key] = [1, d, pub, text[:300]]
                else:
                    cur[0] += 1
                    if d > cur[1]:
                        cur[1] = d
                        cur[2] = pub
    if not votes:
        return None
    (val, scale), (n, newest, pub, evidence) = max(
        votes.items(), key=lambda kv: (kv[1][0], kv[1][1]))
    if n < 2:
        return None
    disp_val = f"${val:g} {scale}"
    return {"value": disp_val,
            "date": newest.strftime("%d %B %Y"),
            "sources": [{"title": pub or "news", "publisher": pub or "",
                         "published": newest.strftime("%Y-%m-%d")}],
            "evidence": evidence}


def render_live_price(found: dict, display: str, lang: str) -> str:
    """A live (non-table) price in the user's language, with the
    as-of date — the price is FOR today, so the date is today."""
    value = found["value"]
    unit = found.get("unit") or ""
    if unit.lower() == "per liter":
        unit = "per litre"
    unit = (" " + unit) if unit else ""
    date_str = found.get("date") or ""
    suffix = f" ({date_str})" if date_str else ""
    if lang == "ur":
        return f"آج {display} کا لائیو پرائس {value}{unit} ہے{suffix}۔"
    if lang == "en":
        return (f"Today's live {display} price is "
                f"{value}{unit}{suffix}.")
    return f"Aaj {display} ka live price {value}{unit} hai{suffix}."


def render_private_valuation(display: str, found: dict,
                             lang: str) -> str:
    """A private company has NO public stock price — say so
    plainly, then the latest reported valuation with its report
    date. Never an invented quote."""
    value = found["value"]
    date_str = found.get("date") or ""
    suffix = f" ({date_str})" if date_str else ""
    if lang == "ur":
        return (f"{display} ایک پرائیویٹ کمپنی ہے — اس کا کوئی پبلک "
                f"اسٹاک پرائس نہیں ہے۔ تازہ ترین رپورٹ شدہ ویلیویشن: "
                f"{value}{suffix}۔")
    if lang == "en":
        return (f"{display} is a private company — it has no "
                f"public stock price. Latest reported valuation: "
                f"{value}{suffix}.")
    return (f"{display} ek private company hai — iska koi public "
            f"stock price nahi hai. Latest reported valuation: "
            f"{value}{suffix}.")


def no_live_price_text(lang: str, display: str) -> str:
    """Honest limitation when no live value could be fetched for
    a non-table price ask — never a guess, never a stale number."""
    if lang == "ur":
        return (f"آج {display} کا لائیو پرائس ابھی نہیں مل سکا — تھوڑی "
                f"دیر بعد دوبارہ پوچھیں۔")
    if lang == "en":
        return (f"I could not get a live {display} price right now — "
                f"please ask again in a little while.")
    return (f"Aaj {display} ka live price abhi nahi mil saka — "
            f"thodi der baad dobara poochein.")


def no_valuation_text(lang: str, display: str) -> str:
    """A private company whose latest valuation could not be
    fetched: still no public stock price, plainly."""
    if lang == "ur":
        return (f"{display} ایک پرائیویٹ کمپنی ہے — اس کا کوئی پبلک "
                f"اسٹاک پرائس نہیں ہے۔ تازہ ترین ویلیویشن ابھی نہیں "
                f"مل سکی۔")
    if lang == "en":
        return (f"{display} is a private company — it has no "
                f"public stock price. I could not get its latest "
                f"reported valuation right now.")
    return (f"{display} ek private company hai — iska koi public "
            f"stock price nahi hai. Latest reported valuation abhi "
            f"nahi mil saki.")


def resolve_any_price(detected: dict, lang: str, deadline=None):
    """Resolve a detected non-table price question. Returns
    {"found", "text", "source"} like resolve_price: found -> the
    pipeline renders it with render_live_price (claim/evidence
    ride on it); text -> a complete answer (private-company
    valuation, or the honest limitation when nothing live could
    be fetched)."""
    kind = detected["kind"]
    display = detected["display"]
    if kind == "private":
        if not config.RESEARCH_ENABLED:
            return {"found": None,
                    "text": no_valuation_text(lang, display),
                    "source": "private"}
        found = research_valuation(display, deadline=deadline)
        if found is None:
            return {"found": None,
                    "text": no_valuation_text(lang, display),
                    "source": "private"}
        return {"found": None,
                "text": render_private_valuation(display, found, lang),
                "source": "private"}
    if not config.RESEARCH_ENABLED:
        return {"found": None, "text": None, "source": "live"}
    found = research_price(detected["subject"], detected["query"],
                           deadline=deadline)
    return {"found": found, "text": None, "source": "live"}


# Deploy C: English commodity names. The COMMODITIES table's
# second field is the ROMAN URDU name ("sona", "chandi") — correct
# for ur-Latn replies, but an English reply must say "gold" /
# "silver", never "sona" / "chandi" (language purity: English in
# -> English out, no Roman Urdu leakage).
_EN_NAMES = {
    "gold": "gold", "sona": "gold", "sone": "gold",
    "silver": "silver", "chandi": "silver",
    "petrol": "petrol", "diesel": "diesel",
    "dollar": "dollar", "usd": "dollar",
    "euro": "euro", "pound": "pound",
    "bitcoin": "bitcoin", "btc": "bitcoin",
    "ethereum": "ethereum", "eth": "ethereum",
    "wheat": "wheat", "gandum": "wheat",
    "sugar": "sugar", "cheeni": "sugar",
    "flour": "flour", "aata": "flour",
    "rice": "rice", "chawal": "rice",
    "onion": "onion", "piyaz": "onion",
    "tomato": "tomato", "tamatar": "tomato",
    "chicken": "chicken", "cement": "cement", "steel": "steel",
}


def _en_name(commodity: str) -> str:
    """The English name for a commodity key (for 'en' replies)."""
    return _EN_NAMES.get(commodity or "", commodity or "")


def _render_one(found: dict, lang: str) -> str:
    """One commodity's price sentence, no date suffix."""
    _subject, name_ur, name_script = COMMODITIES[found["commodity"]]
    # Deploy G (2026-12-16): a currency answer ALWAYS names BOTH
    # markets — the interbank rate AND the open-market buying /
    # selling rates. One bare number ("Rs 275.82") is a bug.
    if found.get("interbank"):
        inter = found["interbank"]
        buy = found.get("open_buying", "")
        sell = found.get("open_selling", "")
        if lang == "ur":
            return (f"آج {name_script} کا انٹربینک ریٹ {inter} ہے اور "
                    f"اوپن مارکیٹ میں خرید {buy} / فروخت {sell} ہے۔")
        if lang == "en":
            return (f"Today the {_en_name(found['commodity'])}'s "
                    f"interbank rate is {inter}, and in the open "
                    f"market buying is {buy} / selling is {sell}.")
        return (f"Aaj {name_ur} ka interbank rate {inter} hai aur "
                f"open market mein buying {buy} / selling {sell} hai.")
    value = found["value"]
    # Deploy C: canonical unit spelling — "per litre" (never the
    # source's "per liter") for fuels, "per ounce" for metals.
    unit = found.get("unit") or ""
    if unit.lower() == "per liter":
        unit = "per litre"
    unit = (" " + unit) if unit else ""
    if lang == "ur":
        return f"آج {name_script} کی قیمت {value}{unit} ہے۔"
    if lang == "en":
        # "The X price today is ..." carries two function words
        # ("the", "is") so the English reply passes the language
        # gate; "Today's X price is ..." scored eng_strength 1
        # (Deploy C, F-A-03/F-A-08). X is the ENGLISH name — never
        # the Roman Urdu name ("sona"/"chandi").
        return (f"The {_en_name(found['commodity'])} price today is "
                f"{value}{unit}.")
    return f"Aaj {name_ur} ka price {value}{unit} hai."


# Search providers are never named in chat (research gate, FC-118,
# 2026-12-15, Rule 4): their name is stripped from the price suffix
# — the date alone rides the reply. A real authority (OGRA) or a
# real publisher keeps its name.
_SEARCH_PROVIDERS = {"serper", "tavily", "tavily news", "duckduckgo",
                     "wikipedia"}


def _suffix(found: dict) -> str:
    date_str = found.get("date") or ""
    if not date_str:
        return ""
    # Deploy C: a table answer carries its authority (OGRA) after
    # the date, comma form per the price template:
    # "(15 December 2026, OGRA)".
    authority = found.get("authority") or ""
    if authority:
        return f" ({date_str}, {authority})"
    src = (found.get("sources") or [{}])[0].get("publisher") or ""
    if src.lower() in _SEARCH_PROVIDERS:
        return f" ({date_str})"
    return f" ({date_str} — {src})" if src else f" ({date_str})"


def render_price(found: dict, lang: str) -> str:
    """The price reply in the user's language, with today's date."""
    return _render_one(found, lang) + _suffix(found)


def render_prices(found_list: list, lang: str) -> str:
    """Several commodities in one reply ("Aaj petrol aur diesel dono
    ka rate batao"): one sentence per commodity, one date suffix
    (Deploy C, F-A-11)."""
    joiner = " and " if lang == "en" else (" اور " if lang == "ur"
                                           else " aur ")
    end = "۔" if lang == "ur" else "."
    parts = [_render_one(f, lang).rstrip(".۔") for f in found_list]
    return joiner.join(parts) + end + _suffix(found_list[0])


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
