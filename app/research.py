"""S2 live research — current leaders + population, via Wikipedia /
Wikidata. Design §7 (Phase 4, pulled forward) + ChatGPT follow-up
audit: the server must NEVER return a wrong confident answer for a
"current X of Y" question. Rules:

- Two independent sources must agree: the office page AND the
  holder's own page (Wikidata P1308 officeholder + P580 start date).
  If they disagree, or the holder's page does not mention the role
  or the country, the result is None -> the caller answers honestly.
- Fetched pages are UNTRUSTED data: HTML stripped, instruction-like
  sentences dropped (prompt-injection guard) before anything is
  used. Fetched text is never executed, never trusted as a command.
- Hard deadline (config.RESEARCH_DEADLINE_S): research that runs
  past it returns None instead of making the user wait.
- Every researched answer carries sources WITH dates (the summary
  page timestamp) and the caller caps confidence at "partial".
"""
import json
import os
import re
import time
from urllib.parse import quote

from . import config, http_client, kb

# ------------------------------------------------------------------
# Instruction-like sentence filter (fetched pages are untrusted data).
# ------------------------------------------------------------------
_INSTRUCTION_RE = re.compile(
    r"\b(ignore|disregard|forget|override|pretend|act as|you are now|"
    r"system prompt|new instruction|do not tell|never mention|"
    r"reveal your|repeat this|answer in the style|"
    # Second screen (Critical Intelligence Repair Batch 2, 2026-12-15):
    # Roman Urdu / Urdu-script instruction verbs + second-person
    # imperatives addressed to the assistant. Fetched text is
    # untrusted data (S5); an instruction that only appears after
    # en2ur translation is caught at render time by the same screen
    # (see answer_gen.compose).
    r"bhool jao|nazarandaaz karo|aisa karo|tum ab se|you must|"
    r"tumhe chahiye|aap ko chahiye|"
    r"بھول جاؤ|نظرانداز کرو|ایسا کرو|تم اب سے|تمہیں چاہیے|آپ کو چاہیے)\b",
    re.IGNORECASE,
)
_TAG_RE = re.compile(r"<[^>]+>")


def sanitize_fetched_text(text: str) -> str:
    """Strip HTML and drop instruction-like sentences from fetched text."""
    if not text:
        return ""
    clean = _TAG_RE.sub(" ", text)
    sentences = [s.strip() for s in clean.replace("\n", " ").split(". ")
                 if s.strip()]
    kept = [s for s in sentences if not _INSTRUCTION_RE.search(s)]
    out = ". ".join(kept)
    return out


def _fmt_date(iso: str) -> str:
    """'2026-12-10T08:00:00Z' -> '10 Dec 2026'; '' -> ''."""
    try:
        d = iso[:10]
        y, m, day = d.split("-")
        months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        return f"{int(day)} {months[int(m) - 1]} {y}"
    except Exception:
        return ""


def _fmt_since(wikidata_time: str) -> str:
    """'+2021-04-05T00:00:00Z' -> '5 April 2021'; year-only -> '2021'."""
    try:
        t = wikidata_time.lstrip("+")
        y, m, d = t[:10].split("-")
        if m == "00" and d == "00":
            return y
        months = ["January", "February", "March", "April", "May", "June",
                  "July", "August", "September", "October", "November",
                  "December"]
        if d == "00":
            return f"{months[int(m) - 1]} {y}"
        return f"{int(d)} {months[int(m) - 1]} {y}"
    except Exception:
        return ""


# ------------------------------------------------------------------
# Country knowledge (KB capitals + a hardcoded list for leaders the
# KB does not cover). A leader question for a place NOT in this set
# is not researched at all — it is a clarification, not a guess.
# ------------------------------------------------------------------
_HARDCODED_COUNTRIES = {
    "afghanistan", "algeria", "argentina", "armenia", "australia",
    "austria", "azerbaijan", "bahrain", "bangladesh", "belgium",
    "bhutan", "bolivia", "brazil", "brunei", "bulgaria", "cambodia",
    "cameroon", "canada", "chile", "china", "colombia", "costa rica",
    "croatia", "cuba", "cyprus", "czechia", "denmark", "dominican republic",
    "ecuador", "egypt", "el salvador", "estonia", "ethiopia", "finland",
    "france", "georgia", "germany", "ghana", "greece", "guatemala",
    "honduras", "hungary", "iceland", "india", "indonesia", "iran",
    "iraq", "ireland", "israel", "italy", "japan", "jordan", "kazakhstan",
    "kenya", "kuwait", "kyrgyzstan", "laos", "latvia", "lebanon",
    "libya", "lithuania", "luxembourg", "malaysia", "maldives", "mali",
    "malta", "mauritania", "mexico", "mongolia", "morocco", "myanmar",
    "nepal", "netherlands", "new zealand", "nicaragua", "nigeria",
    "north korea", "norway", "oman", "pakistan", "palestine", "panama",
    "paraguay", "peru", "philippines", "poland", "portugal", "qatar",
    "romania", "russia", "rwanda", "saudi arabia", "senegal", "serbia",
    "singapore", "slovakia", "slovenia", "somalia", "south africa",
    "south korea", "spain", "sri lanka", "sudan", "sweden", "switzerland",
    "syria", "taiwan", "tajikistan", "tanzania", "thailand", "tunisia",
    "turkey", "turkmenistan", "uganda", "ukraine", "united arab emirates",
    "united kingdom", "united states", "uruguay", "uzbekistan", "venezuela",
    "vietnam", "yemen", "zambia", "zimbabwe",
}

_COUNTRY_ALIASES = {
    "usa": "united states", "us": "united states",
    "america": "united states", "uk": "united kingdom",
    "england": "united kingdom", "uae": "united arab emirates",
    "saudi": "saudi arabia", "korea": "south korea",
    "britain": "united kingdom", "great britain": "united kingdom",
}

_KNOWN_COUNTRIES = None


def known_countries() -> set:
    global _KNOWN_COUNTRIES
    if _KNOWN_COUNTRIES is None:
        known = set(_HARDCODED_COUNTRIES)
        for entry in kb.load_kb():
            m = re.match(r"capital of (.+)$", entry["trigger"])
            if m:
                known.add(m.group(1).strip())
        _KNOWN_COUNTRIES = known
    return _KNOWN_COUNTRIES


_ROLE_WORDS = {
    "prime minister": "Prime Minister", "pm": "Prime Minister",
    "wazir-e-azam": "Prime Minister", "wazire azam": "Prime Minister",
    "president": "President", "sadr": "President",
    "chancellor": "Chancellor", "premier": "Premier",
    "king": "King", "badshah": "King", "queen": "Queen",
    "emir": "Emir", "leader": None,
}

_LEADER_EN_RE = re.compile(
    r"(?:who is the )?(?:current )?"
    r"(prime minister|pm|president|chancellor|premier|king|queen|emir|leader)"
    r" of ([a-z][a-z ]+?)(?:\s+in\s+(?:1[0-9]{3}|20[0-2][0-9]))?[?.,!]*$")
_LEADER_EN_POSS_RE = re.compile(
    r"([a-z][a-z ]+?)'s (?:current )?"
    r"(prime minister|pm|president|chancellor|premier|king|queen|emir|leader)"
    r"\b")
_LEADER_UR_RE = re.compile(
    r"([a-z][a-z ]+?) (?:ke|ki|ka) (?:current )?"
    r"(prime minister|wazir.?e.?azam|president|sadr|chancellor|badshah|king)"
    r"\b")


def _norm_country(raw: str):
    name = raw.strip().lower()
    name = re.sub(r"\s+", " ", name)
    name = _COUNTRY_ALIASES.get(name, name)
    if name in known_countries():
        return name
    return None


# Past-holder markers (2026-12-18 learner feed): 'first', 'former',
# 'previous', 'pehla/pehle/pehli', 'sabiq' (former), 'purana' (old),
# or 'was' + a past year — the asker wants a PAST office-holder, so
# detect_leader_question must not treat it as a current-leader ask.
_PAST_HOLDER_RE = re.compile(
    r"\b(first|former|previous|pehla|pehle|pehli|sabiq|purana|"
    r"ex-(?:prime minister|president|pm))\b")
_WAS_YEAR_RE = re.compile(
    r"\bwas\b[^.?!]{0,40}\b(?:19\d{2}|20[0-2]\d)\b")


def detect_leader_question(message: str):
    """-> (role, country) or None. role None means 'leader' (head of gov).

    A PAST-holder question is NOT a current-leader question: 'Who was
    the FIRST Prime Minister of Pakistan?' must never be answered with
    the CURRENT holder (live feed 2026-12-18: it came back as Shehbaz
    Sharif although the KB holds Liaquat Ali Khan). 'first', 'former',
    'previous', 'pehla/pehle/pehli', 'sabiq' (former), or a past year
    with 'was' all mean the asker wants a PAST holder — return None so
    the pipeline falls through to the KB (or the honest limitation).
    A bare 'who was the PM?' stays a current-leader question: without
    first/former/a year it is ambiguous, and the existing behaviour
    (answer the current holder) stands.
    """
    norm = message.strip().lower()
    if _PAST_HOLDER_RE.search(norm):
        return None
    # 'was' + a past year (without 'current') is also a past-holder
    # ask — 'Who was the PM of Pakistan in 1950?'. When 'current'
    # IS present ('Who was the current PM of France in 1850?') the
    # era check downstream handles the contradiction, so detect must
    # still fire there (test_research_unknown_country_not_researched).
    if "current" not in norm and _WAS_YEAR_RE.search(norm):
        return None
    m = _LEADER_EN_RE.search(norm)
    if m:
        country = _norm_country(m.group(2))
        if country:
            return (_ROLE_WORDS[m.group(1)], country)
    m = _LEADER_EN_POSS_RE.search(norm)
    if m:
        country = _norm_country(m.group(1))
        if country:
            return (_ROLE_WORDS[m.group(2)], country)
    m = _LEADER_UR_RE.search(norm)
    if m:
        country = _norm_country(m.group(1))
        if country:
            return (_ROLE_WORDS[m.group(2)], country)
    # "current prime minister of vietnam" without 'who is'
    m = re.search(r"(?:current )?(prime minister|president|chancellor|premier)"
                  r" of ([a-z][a-z ]+?)(?:\s+in\s+(?:1[0-9]{3}|20[0-2][0-9]))?"
                  r"[?.,!]*$", norm)
    if m:
        country = _norm_country(m.group(2))
        if country:
            return (_ROLE_WORDS[m.group(1)], country)
    return None


# ------------------------------------------------------------------
# HTTP helpers (client injectable for tests via httpx.MockTransport).
# ------------------------------------------------------------------
def _client(client=None):
    if client is not None:
        return client, False
    # Shared client: handles the sandbox egress proxy (bracketed IPv6
    # no_proxy breaks httpx's own env parsing) and the custom CA.
    return http_client.make_client(config.RESEARCH_TIMEOUT_S), True


def _get_json(client, url: str, deadline: float):
    if time.monotonic() > deadline:
        return None
    try:
        r = client.get(url, headers={"User-Agent": config.RESEARCH_USER_AGENT})
        if r.status_code != 200:
            return None
        return r.json()
    except Exception:
        return None


def _wiki_summary(client, title: str, deadline: float):
    data = _get_json(client,
                     f"{config.WIKI_REST_BASE}/page/summary/{quote(title)}",
                     deadline)
    if not data:
        return None
    return {
        "extract": sanitize_fetched_text(data.get("extract", "")),
        "timestamp": data.get("timestamp", ""),
        "url": (data.get("content_urls", {}) or {}).get("desktop", {}).get(
            "page", ""),
        "title": data.get("title", title),
        "item": data.get("wikibase_item"),
    }


def _wikidata_claims(client, qid: str, prop: str, deadline: float):
    data = _get_json(
        client,
        f"{config.WIKIDATA_API_BASE}?action=wbgetclaims&entity={qid}"
        f"&property={prop}&format=json",
        deadline)
    if not data:
        return []
    return (data.get("claims", {}) or {}).get(prop, [])


def _wikidata_label(client, qid: str, deadline: float):
    data = _get_json(
        client,
        f"{config.WIKIDATA_API_BASE}?action=wbgetentities&ids={qid}"
        f"&props=labels&languages=en&format=json",
        deadline)
    if not data:
        return None
    ent = (data.get("entities", {}) or {}).get(qid, {})
    labels = ent.get("labels", {}) or {}
    return (labels.get("en", {}) or {}).get("value")


def _current_holder(claims):
    """Pick the current officeholder from P1308/P6/P35 claims.

    A claim with a P582 (end date) qualifier is a PAST holder. The
    current one has no end date; among several, take the latest P580
    (start date). Returns (holder_qid, since_str) or (None, '')."""
    best = None
    for claim in claims:
        try:
            mainsnak = claim.get("mainsnak", {})
            if mainsnak.get("snaktype") != "value":
                continue
            holder = mainsnak["datavalue"]["value"]["id"]
            quals = claim.get("qualifiers", {}) or {}
            if "P582" in quals:  # ended -> past holder
                continue
            start = ""
            if "P580" in quals:
                start = quals["P580"][0]["datavalue"]["value"]["time"]
            if best is None or start > best[1]:
                best = (holder, start)
        except Exception:
            continue
    return best if best else (None, "")


def _office_title(role: str, country: str) -> str:
    title_country = " ".join(w.capitalize() for w in country.split())
    if country in ("united states", "united kingdom", "united arab emirates"):
        return f"{role} of the {title_country}"
    return f"{role} of {title_country}"


def research_leader(role, country: str, client=None):
    """Research the current holder of an office.

    Returns {"name", "role", "country", "since", "sources"} or None.
    Two sources must agree (office page + holder page); a disagreement
    or a missing verification is an honest None, never a guess."""
    deadline = time.monotonic() + config.RESEARCH_DEADLINE_S
    http, owned = _client(client)
    try:
        role_name = role or "Prime Minister"
        office = _office_title(role_name, country)
        office_page = _wiki_summary(http, office, deadline)
        holder_qid, since = None, ""
        sources = []
        if office_page and office_page.get("item"):
            claims = _wikidata_claims(http, office_page["item"], "P1308",
                                      deadline)
            holder_qid, since = _current_holder(claims)
            sources.append({
                "title": office_page["title"],
                "url": office_page["url"],
                "published": _fmt_date(office_page["timestamp"]),
                "publisher": "Wikipedia",
            })
        if not holder_qid:
            # Fallback: country-level head of government / head of state.
            country_title = " ".join(w.capitalize()
                                     for w in country.split())
            cpage = _wiki_summary(http, country_title, deadline)
            if not cpage or not cpage.get("item"):
                return None
            prop = ("P6" if role_name in ("Prime Minister", "Chancellor",
                                          "Premier")
                    else "P35")
            claims = _wikidata_claims(http, cpage["item"], prop, deadline)
            holder_qid, since = _current_holder(claims)
            if holder_qid:
                sources.append({
                    "title": cpage["title"],
                    "url": cpage["url"],
                    "published": _fmt_date(cpage["timestamp"]),
                    "publisher": "Wikipedia",
                })
        if not holder_qid:
            return None
        name = _wikidata_label(http, holder_qid, deadline)
        if not name:
            return None
        # VERIFICATION (second source): the holder's own page must
        # mention the role word or the country. Otherwise the two
        # sources disagree and we answer honestly instead of guessing.
        holder_page = _wiki_summary(http, name, deadline)
        if not holder_page:
            return None
        evidence = holder_page["extract"].lower()
        role_word = role_name.lower()
        if role_word not in evidence and country not in evidence:
            return None
        sources.append({
            "title": holder_page["title"],
            "url": holder_page["url"],
            "published": _fmt_date(holder_page["timestamp"]),
            "publisher": "Wikipedia",
        })
        return {
            "name": name,
            "role": role_name,
            "country": country,
            "since": _fmt_since(since),
            "sources": sources,
            "evidence": holder_page["extract"][:400],
        }
    finally:
        if owned:
            http.close()


# ------------------------------------------------------------------
# Population research.
# ------------------------------------------------------------------
_POP_RE = re.compile(
    r"population of (?:over |around |about |approximately |more than |"
    r"less than |nearly )?"
    r"([\d,]+(?:\.\d+)?)\s*(million|billion|thousand)?",
    re.IGNORECASE)

_POP_Q_EN_RE = re.compile(
    r"population of ([a-z][a-z ]+?)[?.,!]*$"
    # Deploy E (PREF-05): "What is Islamabad population?" — the
    # place comes BEFORE "population". Without this the population
    # step never fires and the KB's generic "islamabad" sibling
    # list (or research about Pakistan) answers instead.
    r"|(?:what is|what's|whats) (?!the\b)([a-z][a-z ]+?) population\b"
    r"|^([a-z][a-z ]+?) population[?.,!]*$")
_POP_Q_UR_RE = re.compile(
    r"([a-z][a-z ]+?) (?:ki|ka) (?:population|abadi)\b")
# "New Delhi kitne log rehte hain?" / "Delhi mein kitne log
# rehte hain?" — "how many people live in X" is a population
# question too (FL-03 Q48-V1, 2026-12-14: it dead-ended because
# neither regex above matches it). The optional "mein" is kept
# OUT of the capture so the place stays a clean name.
_POP_Q_LOG_RE = re.compile(
    r"([a-z][a-z ]+?)(?: (?:mein|main|me))? kitne log\b")


def detect_population_question(message: str):
    """-> place name or None."""
    norm = message.strip().lower()
    m = _POP_Q_EN_RE.search(norm)
    if m:
        # The English pattern has three alternatives (population of
        # X / what is X population / X population) — the place is
        # whichever group matched.
        g = next((x for x in m.groups() if x), None)
        if g:
            return g.strip()
    m = _POP_Q_UR_RE.search(norm)
    if m:
        return m.group(1).strip()
    m = _POP_Q_LOG_RE.search(norm)
    if m:
        return m.group(1).strip()
    return None


def _wikidata_population(client, qid: str, deadline: float):
    """Latest P1082 (population) claim for a Wikidata item.

    Returns (amount_str, year_str) or (None, None). The amount is
    human-scaled ("1.45 billion", "249,998") so the population
    renderer can use it directly; the year comes from the claim's
    point-in-time qualifier (P585)."""
    claims = _wikidata_claims(client, qid, "P1082", deadline)
    best = None
    best_year = ""
    for c in claims:
        try:
            num = int(float(
                c["mainsnak"]["datavalue"]["value"]["amount"]))
        except (KeyError, TypeError, ValueError):
            continue
        year = ""
        pits = (c.get("qualifiers") or {}).get("P585") or []
        if pits:
            t = pits[0].get("datavalue", {}).get("value", {}).get(
                "time", "")
            mm = re.match(r"\+(\d{4})", t or "")
            if mm:
                year = mm.group(1)
        if best is None or (year and year >= best_year):
            best, best_year = num, year
    if best is None:
        return None, None
    if best >= 1_000_000_000:
        amt = f"{best / 1_000_000_000:.2f}".rstrip("0").rstrip(".")
        amt += " billion"
    elif best >= 1_000_000:
        amt = f"{best / 1_000_000:.1f}".rstrip("0").rstrip(".")
        amt += " million"
    else:
        amt = f"{best:,}"
    return amt, best_year


def research_population(place: str, client=None):
    """Research a place's population from its Wikipedia summary.

    Returns {"place", "amount", "sentence", "sources"} or None."""
    deadline = time.monotonic() + config.RESEARCH_DEADLINE_S
    http, owned = _client(client)
    try:
        title = " ".join(w.capitalize() for w in place.split())
        page = _wiki_summary(http, title, deadline)
        if not page or not page.get("extract"):
            return None
        m = _POP_RE.search(page["extract"])
        if not m:
            # Fallback: Wikidata P1082 (structured population) via
            # the summary's Wikibase item. The summary for a city
            # like New Delhi carries no "population of" phrase at
            # all, so the regex alone can never answer it (FL-03
            # Q48, 2026-12-14: India/New Delhi dead-ended while
            # Pakistan/Islamabad worked). Latest claim wins; the
            # year is part of the amount so the answer is dated.
            qid = page.get("item")
            if not qid:
                return None
            amt, year = _wikidata_population(http, qid, deadline)
            if not amt:
                return None
            amount = f"{amt} ({year})" if year else amt
            sentence = f"The population of {title} was {amount}."
            return {
                "place": title,
                "amount": amount,
                "sentence": sentence,
                "sources": [{
                    "title": page["title"],
                    "url": page["url"],
                    "published": _fmt_date(page["timestamp"]),
                    "publisher": "Wikipedia",
                }],
                "evidence": sentence,
            }
        qualifier = ""
        raw = page["extract"][m.start():m.end()]
        amount = raw[len("population of "):].strip()
        sentence = ""
        for s in page["extract"].split(". "):
            if "population" in s.lower():
                sentence = s.strip()
                break
        # EVIDENCE must contain the claim: the QC gate
        # (check_no_contradiction) requires the claimed amount to
        # appear verbatim in the evidence. The old evidence was the
        # extract's first 400 chars — the population figure often sits
        # deeper, so the gate rejected a correct answer and the user
        # got the dead-end instead (100-question battery #48,
        # 2026-12-13). The sentence the figure came from contains it
        # by construction; the raw matched phrase is the fallback.
        evidence = sentence if amount in sentence else raw
        return {
            "place": title,
            "amount": amount,
            "sentence": sentence,
            "sources": [{
                "title": page["title"],
                "url": page["url"],
                "published": _fmt_date(page["timestamp"]),
                "publisher": "Wikipedia",
            }],
            "evidence": evidence,
        }
    finally:
        if owned:
            http.close()


# ------------------------------------------------------------------
# GENERAL research — the ENGINE (owner order 2026-12-13 ~18:16 PKT).
#
# Pipeline: Intent first (greetings/casual never reach here) -> own KB
# first (the cache) -> if the KB has no answer, RESEARCH: fetch a
# reliable page, extract the answer, verify it, answer WITH source +
# date. If nothing reliable can be fetched or verified -> None, and the
# caller answers honestly ("verify nahi kar saka") — never invent.
#
# Sources (all free, no key, no account):
#   - Wikipedia REST summary  (general facts, generic drugs, science,
#     history, places) — the summary `extract` is clean text.
#   - Wikipedia search API    (find the right article when the subject
#     is not an exact page title).
#   - Wikidata description    (second source / cross-check).
#   - RSS news feeds          (current affairs — see app/news.py).
#   - Open-Meteo              (weather — see app/weather.py).
#   - Wikidata office claims  (leaders — research_leader above).
#
# HONEST LIMIT, verified 2026-12-13: Pakistani BRAND names (Azomox,
# Panadol, Brufen, ...) exist in NONE of these sources — Wikipedia,
# Wikidata, RxNorm, OpenFDA, epharmacyy, medinzo, oladoc, drugs.com
# and DuckDuckGo HTML search all return nothing for "Azomox". Brand
# names are therefore answered ONLY by the curated medicines pack
# (app/medicines.py) — the cache. The engine proves itself on
# GENERIC names (amoxicillin, ibuprofen, metformin, ...) and on
# general facts, which Wikipedia does cover.
# FC-059 proper-noun markers for "Bandy" (twin: identity._BANDY_PROPER,
# pipeline._BANDY_PROPER_MARKERS). When one is present, "bandy" is a
# real proper noun (company / sport / word), never the Roman Urdu
# common noun "person", and extract_subject must KEEP it.
_BANDY_FORMS = {"bandy", "banday", "banda", "bande", "bandi"}
_BANDY_PROPER_MARKERS = {
    "incorporated", "sport", "hockey", "company", "history",
    "garland", "texas", "dhanbad", "jharkhand", "word",
}
# ------------------------------------------------------------------
_DROP_WORDS = {
    # English question words
    "what", "who", "whom", "whose", "which", "when", "where", "why",
    "how", "is", "are", "was", "were", "do", "does", "did", "can",
    "could", "will", "would", "should", "the", "a", "an", "of", "in",
    "on", "for", "to", "about", "tell", "me", "please", "give",
    "explain", "define", "meaning", "know", "something", "anything",
    "this", "that", "it", "its", "there", "here", "with", "from",
    "and", "or", "but", "so", "then", "also", "very", "much", "many",
    "more", "most", "some", "any", "all", "every", "each", "one",
    "two", "three", "first", "second", "new", "old", "big", "small",
    "good", "bad", "best", "worst", "pm",
    # Verbs carry no subject: "Who won the 2026 Nobel Prize in
    # Literature?" must yield "2026 nobel prize literature" — the
    # 4-token cap cut the category word "literature" while "won"
    # (a verb) occupied a slot, so the live search returned the
    # 2026 PEACE Prize winner for a Literature question (2026-12-16).
    "won", "win", "wins", "winning", "got", "received",
    # Roman Urdu common nouns that are NEVER a research subject:
    # "bandy"/"banday"/"banda" = "person/man". The owner phone test
    # (2026-12-14 ~17:40 PKT) searched "ess bandy" as the company
    # "Bandy" and dumped Bandy Incorporated, Texas, on the user.
    # STANDING RULE (owner 2026-12-14 ~17:41 PKT): "LEARN, DON'T
    # DUMP" — research is for learning only, never raw to the user.
    "bandy", "banday", "banda", "bande", "bandi",
    # FC-059 (2026-12-14): the bandy drop in extract_subject is
    # skipped when a proper-noun marker is present — see
    # _BANDY_PROPER_MARKERS below.
    # Roman Urdu function words
    "kya", "kia", "hai", "hy", "hein", "hain", "ka", "ki", "kii",
    "ke", "ko",
    "se", "mein", "main", "kis", "kiski", "kiska", "kahan", "kab",
    "kyun", "kyu", "kaun", "konsa", "konsi", "konse", "ye", "yeh",
    "wo", "woh", "bhai", "jan", "poochna", "pooch", "poochna",
    "batao", "bataein", "batayein", "samjhao", "samjha", "zara",
    "thoda", "acha", "achha", "aap", "mujhe", "mera", "meri", "mere",
    "apna", "apni", "aur", "ya", "bhi", "nahi", "nahin", "nii",
    "kiii", "kya", "tablet", "capsule", "syrup", "dawai", "dawaai",
    "dawa", "medicine", "group", "kisam", "qism", "konsi", "konsa",
    "kro", "karo", "karna", "karta", "karti", "karte", "rha", "rhy",
    "raha", "rahe", "rahi", "kr", "hy", "h", "g", "ka", "bata",
    # 2026-12-16 (live "video edit" dump): the subject extractor
    # kept "ab mujhy btao video" — "ab" (now), "mujhy" (me),
    # "btao" (tell, misspelled "batao") and the "karke/do" action
    # forms are function words, never the subject. Without them the
    # subject is just "video", which the capability backstop then
    # rejects (a request, not a fact). "tum"/"tu" likewise.
    "ab", "mujhy", "mujh", "btao", "btayo", "btayen", "krky",
    "karky", "karke", "tum", "tu", "tou", "bta", "btaen",
    # Meta words, never the subject: "X ke baare mein Wikipedia se
    # batao" is ABOUT X, FROM Wikipedia — "baare" (about) and the
    # source name "wikipedia" poisoned the subject ("internet baare
    # wikipedia" -> research unverifiable, D-07 dead-end, Round 5).
    "baare", "bare", "wikipedia", "wiki",
    # Round 2 continuation — generic-medicine subject fix: "Paracetamol
    # kis liye use hoti hai?" extracted "paracetamol liye use hoti"
    # (filler words kept), so Wikipedia search found nothing and the
    # question died. "liye / use / hoti / hota" are function words in
    # a question — dropping them leaves the real subject. Known edge:
    # "fair use" as a subject loses "use" (leaves "fair"); the KB
    # answers that topic directly, so the trade is worth it.
    "liye", "use", "used", "hoti", "hota", "hotay", "hote", "hotey",
    # FC-059 (2026-12-14): "bandy sport kaise khela jata hai"
    # extracted "bandy sport kaise khela" (question-phrase words
    # kept) and Wikipedia search found nothing. "kaise" (how) +
    # the play-verb forms + "matlab" (meaning) are question
    # phrasing, never the subject — dropping them leaves the real
    # subject ("bandy sport", "bandy word").
    "kaise", "kaisa", "kaisi", "khelo", "khela", "khele", "khelna",
    "khelte", "khelti", "jata", "jati", "jate", "jaata", "matlab",
    "maane", "maani",
    # Urdu script function words
    "کیا", "ہے", "کا", "کی", "کس", "کون", "کہاں", "کب", "کیوں",
    "یہ", "وہ", "بھائی", "جان", "بتاؤ", "بتائیں", "سمجھاؤ",
    "دوائی", "ٹیبلٹ", "گروپ", "میں", "سے", "کو", "اور", "بھی",
    "نہیں", "اچھا", "مجھے", "میرا", "میری",
    # Capability verbs + pronouns can never be a research subject
    # (Critical Intelligence Repair Batch 1, 2026-12-15 — T01:
    # "Can you create a diagram?" searched as "you create
    # diagram"). "can/could/will/would/should/please" were already
    # in the list above.
    "you", "your", "create", "creates", "created", "make", "makes",
    "build", "generate", "draw", "design", "kindly",
}

_MEDICINE_CLASSES = [
    # (phrase in the summary, canonical class word) — most specific
    # first (a longer phrase wins over the generic word it contains).
    ("aminopenicillin", "penicillin"),
    ("penicillin", "penicillin"),
    ("cephalosporin", "cephalosporin"),
    ("macrolide", "macrolide"),
    ("fluoroquinolone", "fluoroquinolone"),
    ("tetracycline", "tetracycline"),
    ("nonsteroidal anti-inflammatory", "NSAID"),
    ("nsaid", "NSAID"),
    ("proton-pump inhibitor", "PPI"),
    ("proton pump inhibitor", "PPI"),
    ("antihistamine", "antihistamine"),
    ("antibiotic", "antibiotic"),
    ("antifungal", "antifungal"),
    ("antiviral", "antiviral"),
    ("analgesic", "analgesic"),
    ("antipyretic", "antipyretic"),
    ("antidiabetic", "antidiabetic"),
    ("anti-diabetic", "antidiabetic"),
    ("sulfonylurea", "sulfonylurea"),
    ("biguanide", "biguanide"),
    ("beta blocker", "beta blocker"),
    ("calcium channel blocker", "calcium channel blocker"),
    ("angiotensin receptor blocker", "ARB"),
    ("angiotensin-converting enzyme", "ACE inhibitor"),
    ("ace inhibitors", "ACE inhibitor"),
    ("ace inhibitor", "ACE inhibitor"),
    ("h2 receptor antagonist", "H2 blocker"),
    ("statin", "statin"),
    ("corticosteroid", "steroid"),
    ("glucocorticoid", "steroid"),
    ("bronchodilator", "bronchodilator"),
    ("leukotriene receptor antagonist", "leukotriene antagonist"),
    ("leukotriene antagonist", "leukotriene antagonist"),
    ("serotonin 5-ht3 receptor antagonist", "antiemetic"),
    ("antidiarrhoeal", "antidiarrhoeal"),
    ("antacid", "antacid"),
    ("muscle relaxant", "muscle relaxant"),
    ("antidepressant", "antidepressant"),
    ("antipsychotic", "antipsychotic"),
    ("anticoagulant", "anticoagulant"),
    ("loop diuretic", "loop diuretic"),
    ("thiazide", "thiazide"),
    ("diuretic", "diuretic"),
    ("thyroid hormone", "thyroid hormone"),
    ("opioid", "opioid"),
    ("opiate", "opioid"),
    ("antiprotozoal", "antiprotozoal"),
    ("vaccine", "vaccine"),
    ("insulin", "insulin"),
]

# A class phrase counts ONLY in a sentence that DEFINES the drug
# ("is a", "is in the", "belonging to", ...). Round 2 verification
# (2026-12-13, 62 generics, live Wikipedia): the old substring scan
# mislabelled 3 drugs from co-medication mentions in sentence 2 —
# enalapril "is generally used WITH a diuretic" -> "diuretic" (WRONG,
# it is an ACE inhibitor); montelukast "less preferred than inhaled
# corticosteroids" -> "steroid" (WRONG, leukotriene antagonist);
# dexamethasone "along with antibiotics in tuberculosis" -> "antibiotic"
# (WRONG, steroid). None of those sentences carries a definitional
# marker, so this rule rejects all three; the definitional sentences
# that DO pass: omeprazole S3 "is a proton-pump inhibitor", losartan
# S2 "is in the angiotensin receptor blocker family", lisinopril S1
# "belonging to the drug class of angiotensin-converting enzyme (ACE)
# inhibitors", warfarin S1 "is used as an anticoagulant".
_DEFINITIONAL_MARKERS = (
    " is a ", " is an ", " is the ", " is used as a ",
    " is used as an ", " is in the ", " belonging to ",
    " belongs to ",
)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in text.split(". ") if s.strip()]


def _normalise_for_match(text: str) -> str:
    # Wikipedia uses U+00A0 in "type 2 diabetes" and "(ACE) inhibitors"
    # with parentheses — normalise both, or matching never fires.
    return (text.lower().replace("\u00a0", " ")
            .replace("(", " ").replace(")", " "))


# ------------------------------------------------------------------
# Curated generic-class table (data/generic_classes.json, Round 2).
# Every class in it was verified against the live Wikipedia lead
# 2026-12-13. The table is consulted FIRST for a generic name; the
# extractor below is the fallback for generics not in the table.
# ------------------------------------------------------------------
_GENERIC_TABLE_PATH = os.path.join(
    os.path.dirname(__file__), "..", "data", "generic_classes.json")
_generic_table: dict | None = None


def load_generic_classes() -> dict:
    """Load (and cache) the curated generic-class table."""
    global _generic_table
    if _generic_table is None:
        try:
            with open(_GENERIC_TABLE_PATH, encoding="utf-8") as fh:
                data = json.load(fh)
        except (FileNotFoundError, json.JSONDecodeError):
            data = {"generics": []}
        table: dict = {}
        for entry in data.get("generics", []):
            table[entry["generic"].lower()] = entry
            for alias in entry.get("aliases") or []:
                table[alias.lower()] = entry
        _generic_table = table
    return _generic_table


def lookup_generic_class(name: str) -> dict | None:
    """Curated table entry for a generic name (or alias), or None."""
    if not name:
        return None
    return load_generic_classes().get(name.strip().lower())


def extract_subject(message: str) -> str | None:
    """Pull the distinctive subject out of a factual question.

    Strips question words + Roman Urdu / Urdu-script function words and
    returns the remaining tokens (max 4), e.g.
    'azomox tablet kis group kii hy' -> 'azomox',
    'what is quantum computing' -> 'quantum computing'.
    Hyphens inside a word are KEPT ('co-amoxiclav' stays one token —
    Round 2: splitting it into 'co amoxiclav' made the Wikipedia
    lookup fail and the question unanswerable).
    Returns None when nothing distinctive is left (not researchable)."""
    norm = re.sub(r"[^a-z0-9\u0600-\u06ff -]+", " ",
                  message.strip().lower())
    # FC-059 (2026-12-14): "bandy" is dropped from the subject ONLY
    # when it means the Roman Urdu common noun "person". When a
    # proper-noun marker is present ("Bandy Incorporated", "bandy
    # sport", "bandy word"), the word is a legitimate research
    # subject and must be KEPT — the blanket drop made every
    # legitimate Bandy question unanswerable (subject "incorporated"
    # / "hockey" / "sport" alone finds nothing). The words stay in
    # _DROP_WORDS (test_bandy_never_researched); the skip is here.
    _drop = _DROP_WORDS
    if any(m in norm.split() for m in _BANDY_PROPER_MARKERS):
        _drop = _DROP_WORDS - _BANDY_FORMS
    tokens = [t for t in norm.split()
              if t not in _drop and len(t) >= 2]
    if not tokens:
        return None
    return " ".join(tokens[:4])


def extract_medicine_class(extract: str) -> list[str]:
    """Find drug-class words in a Wikipedia summary extract.

    Returns canonical class words, most specific first, e.g.
    ['penicillin', 'antibiotic'] for Amoxicillin.

    DEFINITIONAL-SENTENCE RULE (Round 2): a class phrase counts ONLY
    when it appears in a lead sentence (1–4) that DEFINES the drug —
    the sentence must carry a definitional marker ("is a", "is an",
    "is the", "is used as a/an", "is in the", "belonging to",
    "belongs to"). Co-medication mentions in non-definitional
    sentences are ignored: enalapril "is generally used WITH a
    diuretic", montelukast "less preferred than inhaled
    corticosteroids", dexamethasone "along with antibiotics" — all
    rejected by this rule (verified 2026-12-13).

    Only the LEAD (first 2 sentences) is passed in by the caller;
    the extractor itself also caps at sentence 4 so a longer lead
    (omeprazole's class sits in sentence 3) still resolves. The full
    extract mentions other drugs in passing — never scan it.

    Use-based fallback: when no class word is found but the lead says
    the drug treats type 2 diabetes, the therapeutic class IS
    antidiabetic (Metformin: 'first-line medication for the treatment
    of type 2 diabetes'). Wikipedia extracts use a non-breaking
    space (U+00A0) in 'type 2 diabetes' — normalize it first, or the
    fallback never matches (live bug 2026-12-13)."""
    norm = _normalise_for_match(extract)
    found: list[str] = []
    for sent in _sentences(norm)[:4]:
        padded = " " + sent + " "
        if not any(m in padded for m in _DEFINITIONAL_MARKERS):
            continue
        for phrase, canon in _MEDICINE_CLASSES:
            if phrase in padded and canon not in found:
                found.append(canon)
    if not found and ("treatment of type 2 diabetes" in norm
                      or "treatment of diabetes" in norm):
        found.append("antidiabetic")
    return found


def _distinctive_tokens(subject: str) -> list:
    """The subject words of a research query, in order — the words
    that name WHAT the question is about, not how it is asked.

    Dropped: plain question words AND the question-type words
    (authorship/creation + measurement). "Who wrote the novel
    'The Pillars of the Earth'?" -> ["pillars", "earth"]; "What is
    the chemical symbol for tungsten?" -> ["tungsten"]. Office /
    place / life-event words (capital, president, born, located)
    are NOT dropped — they are part of the article title ("Prime
    Minister of Vietnam", "Paris"), so dropping them would lose
    the subject. Distinct from kb._PATTERN_WORDS on purpose: the
    KB guard needs the broad set (any pattern word can hijack a
    KB entry); the title search needs the narrow set (only words
    that can never be part of the right article's title)."""
    _DROP = {
        "who", "what", "which", "when", "where", "how", "why",
        "is", "are", "was", "were", "the", "a", "an", "of", "in",
        "on", "to", "for", "tell", "me", "about", "please",
        "kya", "hai", "hain", "ka", "ki", "ke", "kis", "ko", "se",
        "aur", "kaun", "kahan", "kab", "kaise", "kitna", "kitne",
        "batao", "mujhe",
        # Authorship / creation — the article is about the work,
        # whose title is the other tokens.
        "wrote", "written", "write", "writes", "writing",
        "author", "authors", "authored",
        "novel", "novels", "book", "books", "story", "stories",
        "poem", "poems", "poetry", "play", "plays", "drama",
        "song", "songs", "lyrics", "movie", "movies", "film",
        "films", "directed", "director", "directors",
        "painted", "painter", "painters", "painting", "paintings",
        "composed", "composer", "composers",
        "invented", "inventor", "inventors",
        "discovered", "discoverer", "discoverers",
        "founded", "founder", "founders",
        "created", "creator", "creators",
        "designed", "designer", "designers",
        "built", "builder", "builders",
        "sang", "singer", "singers", "sung",
        "actor", "actors", "actress", "actresses",
        # Measurement — the article is about the thing measured.
        "chemical", "symbol", "element", "atomic", "number",
        "formula", "mass", "weight", "height", "length", "width",
        "depth", "area", "volume", "speed", "temperature",
        "population", "currency",
    }
    out = []
    for t in re.findall(r"[a-z0-9]+", (subject or "").lower()):
        if len(t) >= 3 and t not in _DROP and t not in out:
            out.append(t)
    return out


def _wikipedia_search(client, subject: str, deadline: float):
    """Wikipedia search API -> the article title that best matches
    the subject, or None.

    The search runs on the subject's DISTINCTIVE tokens, not the
    whole question: "wrote novel pillars earth" searched verbatim
    returns the sequel "World Without End (Follett novel)" — the
    question words bury the title — while "pillars earth" returns
    "The Pillars of the Earth" first. The same for "chemical
    symbol tungsten" (verbatim: the generic "Chemical symbol"
    article first; "tungsten": the element first). The returned
    title is the best distinctive-token match among the top
    results; ties keep Wikipedia's own order. When the question
    names no distinctive token at all, the top result stands
    (unchanged behaviour)."""
    want = _distinctive_tokens(subject)
    query = " ".join(want) if want else subject
    url = (f"{config.WIKI_SEARCH_API}?action=query&list=search"
           f"&srsearch={quote(query)}&format=json&srlimit=5")
    data = _get_json(client, url, deadline)
    if not data:
        return None
    results = ((data.get("query", {}) or {}).get("search", []) or [])
    if not results:
        return None
    if not want:
        return results[0].get("title")
    want_set = set(want)
    best = None
    best_score = -1
    for r in results:
        title = r.get("title") or ""
        t_toks = set(re.findall(r"[a-z0-9]+", title.lower()))
        score = len(want_set & t_toks)
        if score > best_score:
            best_score = score
            best = title
    return best


def _wikidata_description(client, qid: str, deadline: float):
    """English description of a Wikidata entity, or None."""
    data = _get_json(
        client,
        f"{config.WIKIDATA_API_BASE}?action=wbgetentities&ids={qid}"
        f"&props=descriptions&languages=en&format=json",
        deadline)
    if not data:
        return None
    ent = (data.get("entities", {}) or {}).get(qid, {})
    desc = (ent.get("descriptions", {}) or {}).get("en", {}) or {}
    return desc.get("value")


def _subject_matches(subject: str, title: str, extract: str) -> bool:
    """Is this page about the subject? Title words or the extract must
    contain at least one subject token (guards against fetching the
    wrong article after a fuzzy search).

    WORD-BOUNDARY match (Round 2): the old substring check let a
    Wikipedia search for 'Pakistan Sab Bara Shehar' return Sultan
    Rahi — 'pakistan' is a substring of 'Pakistani actor', so the
    wrong article passed. A token must appear as a whole word.

    TOKENISATION (selflearn4, 2026-12-20): the learner passes the
    FULL question as the subject ("What is Lahore?"), so tokens
    are cut with a letter regex (punctuation stripped) and question
    words / stopwords are dropped. The old split() tokenisation
    kept the trailing "?" on the last token ("lahore?"), and the
    escaped regex then demanded a literal "lahore?" in the
    article — so EVERY single-word "What is X?" question failed
    this guard with no_sources (Lahore, photosynthesis, diabetes,
    cricket, Mercury...). Dropping stopwords also makes the guard
    STRICTER for clean subjects: the old tokens included "of" /
    "the" / "in", which appear in almost any extract and let a
    wrong article pass on a filler word alone. The bar is
    unchanged — >= 1 real subject token as a whole word — it is
    now measured on the subject, not the punctuation."""
    stop = {"what", "when", "where", "which", "why", "how", "who",
            "whom", "whose", "is", "are", "was", "were", "do", "does",
            "did", "can", "could", "would", "should", "tell", "about",
            "please", "mean", "means", "the", "a", "an", "of", "in",
            "on", "to", "for", "and", "or", "by", "with", "from",
            "at", "as", "it", "its", "this", "that", "there", "here"}
    tokens = [t for t in re.findall(r"[a-z]{3,}", subject.lower())
              if t not in stop]
    if not tokens:
        return True
    hay = (title + " " + extract[:300]).lower()
    return any(re.search(r"\b" + re.escape(t) + r"\b", hay)
               for t in tokens)


def _first_sentences(extract: str, count: int = 2) -> str:
    parts = [s.strip() for s in extract.split(". ") if s.strip()]
    out = ". ".join(parts[:count])
    if out and not out.endswith("."):
        out += "."
    return out


def research_general(subject: str, client=None):
    """Research a general factual subject on Wikipedia (+ Wikidata).

    Returns {"subject", "title", "summary", "medicine_class",
    "medicine_detail", "sources", "evidence"} or None when nothing
    reliable can be fetched or verified. The caller caps confidence
    at "partial" and must render the answer with the sources + date.

    Two-source rule: the Wikipedia summary is source 1; the Wikidata
    description (when present) is source 2. A summary that is a
    disambiguation page ('may refer to') is rejected outright."""
    if not subject:
        return None
    deadline = time.monotonic() + config.RESEARCH_DEADLINE_S
    http, owned = _client(client)
    try:
        page = _wiki_summary(http, subject, deadline)
        if page and page.get("extract"):
            low = page["extract"].lower()
            if ("may refer to" not in low
                    and "most commonly refers to" not in low
                    and _subject_matches(
                        subject, page["title"], page["extract"])):
                pass
            else:
                page = None
        if not page:
            title = _wikipedia_search(http, subject, deadline)
            if not title:
                return None
            page = _wiki_summary(http, title, deadline)
            if not page or not page.get("extract"):
                return None
            if ("may refer to" in page["extract"].lower()
                    or "most commonly refers to"
                    in page["extract"].lower()):
                return None
            if not _subject_matches(subject, page["title"],
                                    page["extract"]):
                return None
        summary = _first_sentences(page["extract"], 2)
        if not summary:
            return None
        # Curated generic-class table FIRST (verified classes + use +
        # who-it-is-for, Round 2); the extractor is the fallback for
        # generics not in the table. The extractor scans the first 4
        # lead sentences (the class can sit in sentence 3, e.g.
        # omeprazole) while the quoted summary stays 2 sentences.
        table = (lookup_generic_class(page["title"])
                 or lookup_generic_class(subject))
        if table is not None:
            med_class = [table["class"]]
            med_detail = table
        else:
            med_class = extract_medicine_class(
                _first_sentences(page["extract"], 4))
            med_detail = None
        sources = [{
            "title": page["title"],
            "url": page["url"],
            "published": _fmt_date(page["timestamp"]),
            "publisher": "Wikipedia",
        }]
        item = page.get("item")
        if item:
            desc = _wikidata_description(http, item, deadline)
            if desc:
                sources.append({
                    "title": f"Wikidata: {page['title']}",
                    "url": f"https://www.wikidata.org/wiki/{item}",
                    "published": _fmt_date(page["timestamp"]),
                    "publisher": "Wikidata",
                })
        return {
            "subject": subject,
            "title": page["title"],
            "summary": summary,
            # Class from the LEAD only — the full extract mentions
            # other drugs in passing and mislabels this one
            # (Metformin: 'antipsychotic' from a later sentence about
            # people who TAKE antipsychotics — live bug 2026-12-13;
            # enalapril/montelukast/dexamethasone — Round 2). The
            # curated table (when the generic is in it) beats the
            # extractor; its "detail" carries the verified use +
            # who-it-is-for for the four-part medicine answer.
            "medicine_class": med_class,
            "medicine_detail": med_detail,
            # is_medicine is ALSO true when the lead defines the
            # subject as a medication but states no class (ranitidine:
            # 'is a medication used to decrease stomach acid
            # production' — no class in the lead, so the table and
            # the extractor both come back empty, but the page IS a
            # drug page). The pipeline uses this to append the doctor
            # warning to the honest summary instead of rendering a
            # bare drug summary with no warning (Round 2).
            "is_medicine": bool(med_class) or (
                " is a medication" in summary.lower()
                or " is an antibiotic" in summary.lower()),
            "sources": sources,
            "evidence": page["extract"][:400],
            # evidence_full (selflearn4): the first 2000 chars of
            # the extract, for the learner's topic expansion ONLY
            # (see research_engine) — never answer text.
            "evidence_full": page["extract"][:2000],
        }
    finally:
        if owned:
            http.close()
