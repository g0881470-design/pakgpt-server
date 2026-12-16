"""Memory commands + clarification + topic switch-back — MEM-FIX stateless.

Stateless per-request rules (M-14 / M-16 / M-18 / M-26, memory design
v2). They operate ONLY on the 6-turn history the server already
receives per request. NOTHING here persists anything: the server
holds no session state, so a deletion is SIGNALLED to the app via
Retrieval.memory_action and the app clears its own local session /
profile. Persistence-heavy rules (M-20 expiry, M-24 isolation,
M-09/M-13 capture redaction, M-15 session-beats-saved) are Deploy E.

- M-16 clarify, don't guess: a follow-up pronoun with no candidate,
  or two candidates the type rule cannot pick, gets ONE short
  clarification question in the user's language — never a guessed
  answer, never a research dump about the pronoun itself.
- M-18 topic switch-back: "wapas X ki baat karo" restores the
  original topic with ITS OWN facts only. A bare "wapas us ki baat
  karo" restores the previous entity in the history stack.
- M-26 deletion is one turn: "bhool jao" clears the session at once;
  "mera naam bhool jao" deletes the saved name; "sab bhool jao"
  asks ONE confirmation, then clears everything on "haan" — and
  clears nothing on "nahi".

NOTE on the entity-token twin: the token sets built here
(_entity_token_sets) mirror pipeline._resolve_followup's sets. They
are kept separate on purpose — _resolve_followup is battle-tested
and is not refactored. If the KB changes, both rebuild from the
same kb.load_kb() source.
"""
from __future__ import annotations

import re

from . import kb

# ---------------------------------------------------------------------------
# Entity token sets (mirror of pipeline._resolve_followup).
# ---------------------------------------------------------------------------

_TOKEN_CACHE: dict = {}


_TRIGGER_PHRASES = None


def _trigger_phrases() -> set:
    """2-3 word phrases that occur as a unit in a KB trigger or
    answer ("new delhi", "sri lanka", "babar azam"). A capitalised
    2-word match whose phrase is NOT in this set is two entities
    fused by adjacency ("Hunza Gilgit"), not one name. Cached per
    process (same list object as kb.load_kb)."""
    global _TRIGGER_PHRASES
    if _TRIGGER_PHRASES is not None:
        return _TRIGGER_PHRASES
    from . import kb as _kb
    phrases: set = set()
    for entry in _kb.load_kb():
        for text in (entry.get("trigger", ""),
                     entry.get("answer", "")):
            words = re.findall(r"[a-z]+", text.lower())
            for n in (2, 3):
                for i in range(len(words) - n + 1):
                    phrases.add(" ".join(words[i:i + n]))
    _TRIGGER_PHRASES = phrases
    return phrases


def _entity_token_sets():
    """(kb_tokens, person_tokens, place_tokens, city_tokens).

    Cached per KB list identity — kb.load_kb() caches the list, so
    the id is stable within a process and changes only when the KB
    is reloaded (a deploy restarts the process anyway)."""
    entries = kb.load_kb()
    key = id(entries)
    cached = _TOKEN_CACHE.get(key)
    if cached is not None:
        return cached
    kb_tokens: set = set()
    person_tokens: set = set()
    place_tokens: set = set()
    city_tokens: set = set()
    for entry in entries:
        trig = entry["trigger"].lower()
        toks = {w for w in re.findall(r"[a-z]+", trig) if len(w) >= 4}
        kb_tokens.update(toks)
        kb_tokens.update(
            w for w in re.findall(r"[a-z]+", entry["answer"].lower())
            if len(w) >= 4)
        if trig.startswith(("who is", "who was")):
            person_tokens.update(toks)
        m = re.match(r"^(.+?) is the capital of (.+?)\.?$",
                     entry["answer"].strip())
        if m:
            city = m.group(1).strip().lower()
            country = re.sub(r"\s*\(.*?\)\s*", "",
                             re.sub(r"^the ", "", m.group(2).strip()
                                    .lower())).strip()
        else:
            m = re.match(r"^the capital of (.+?) is (.+?)\.?$",
                         entry["answer"].strip())
            if m:
                city = m.group(2).strip().lower()
                country = re.sub(r"\s*\(.*?\)\s*", "",
                                 re.sub(r"^the ", "", m.group(1).strip()
                                        .lower())).strip()
            else:
                continue
        city_tokens.add(city)
        for w in city.split():
            if len(w) >= 4:
                city_tokens.add(w)
        place_tokens.add(city)
        place_tokens.add(country)
    thing_tokens: set = set()
    for entry in entries:
        if entry["trigger"].lower().startswith(
                ("what is", "what are", "what was", "where is", "where are",
                 "how many", "how much", "when did", "when was", "which is")):
            thing_tokens.update(
                w for w in re.findall(r"[a-z]+", entry["trigger"].lower())
                if len(w) >= 4)
    person_tokens -= thing_tokens
    out = (kb_tokens, person_tokens, place_tokens, city_tokens)
    _TOKEN_CACHE.clear()
    _TOKEN_CACHE[key] = out
    return out


_REFERENCE_RE = re.compile(
    r"\b(its|his|her|their|him|them|uska|uski|iska|iski|us ka|us ke|"
    r"us ki|is ki|is ka|is ke|usko|isko|"
    # "woh" (he/that) — the plain "wo" alternative never matched
    # it, so "woh kab bana tha?" never resolved (TSB-04, live
    # 2026-12-15). "uss"/"iss" are the emphatic forms.
    r"yeh|wo|woh|uss|iss|that|this|it|wahan|wahaan|"
    # Bare "us" before a postposition or a noun ("us safar",
    # "us final", "us train", "us ne", "us mein") — the old
    # lookahead only covered a short noun list, so "us mein kaun
    # si machhliyan" (FU-15), "us ne woh century" (LH-02),
    # "us safar mein" (LH-04), "us final mein" (LH-05) and
    # "us ko" (LH-07) never matched the pronoun at all. The
    # lookahead keeps it from matching English "tell us" — "us"
    # followed by a Roman Urdu postposition/noun never occurs in
    # English.
    r"us(?= (?:ko|ka|ki|ke|se|ne|mein|par|tak|sheher|shehar|shahar|"
    r"aadmi|aurat|kitab|film|gaana|jagah|cheez|kaam|baat|banda|"
    r"larka|larki|dost|safar|final|train|waqt|din|saal|match|"
    r"school|ghar|mulk)))\b|"
    # "pehle wala / wale / wali" (the earlier one) — a referent
    # with no history at all (CL-04: "pehle wale ki price kya
    # thi?" with an empty session) must clarify, never guess a
    # price from an unrelated "pehle" KB entry (the first PM).
    r"\bpehle\s+wal[aei]\b",
    re.IGNORECASE)

_QUESTION_WORDS = re.compile(
    r"\b(kitni|kitna|kitne|kitnay|kya|kia|kaun|konsa|konsi|kaunsa|"
    r"kaunsi|kahan|kab|kaise|kaisay|kaisa|kesi|kaisa|what|who|which|"
    r"when|where|how|why|whose)\b|\?",
    re.IGNORECASE)

# ---------------------------------------------------------------------------
# M-16 — Clarify, don't guess.
# ---------------------------------------------------------------------------

_CLARIFY = {
    # kind -> lang -> question
    "place": {
        "ur-Latn": "Kis jagah ki baat kar rahe hain?",
        "ur": "کس جگہ کی بات کر رہے ہیں؟",
        "en": "Which place do you mean?",
        "pa": "کس جگہ دی گل کر رہے ہو؟",
        "pa-Latn": "Kis jagah di gal kar rahe ho?",
    },
    "person": {
        "ur-Latn": "Kis ki baat kar rahe hain?",
        "ur": "کس کی بات کر رہے ہیں؟",
        "en": "Who do you mean?",
        "pa": "کس دی گل کر رہے ہو؟",
        "pa-Latn": "Kis di gal kar rahe ho?",
    },
    "match": {
        "ur-Latn": "Kis khiladi ya match ki baat kar rahe hain?",
        "ur": "کس کھلاڑی یا میچ کی بات کر رہے ہیں؟",
        "en": "Which player or match do you mean?",
        "pa": "کس کھلاڑی یا میچ دی گل کر رہے ہو؟",
        "pa-Latn": "Kis khiladi ya match di gal kar rahe ho?",
    },
    "generic": {
        "ur-Latn": "Kis ki baat kar rahe hain? Thoda wazeh karein.",
        "ur": "کس کی بات کر رہے ہیں؟ تھوڑا واضح کریں۔",
        "en": "Who or what do you mean? Could you say a little more?",
        "pa": "کس دی گل کر رہے ہو؟ تھوڑا واضح کرو۔",
        "pa-Latn": "Kis di gal kar rahe ho? Thora wazeh karo.",
    },
}

_TWO_CANDIDATES = {
    "place": {
        "ur-Latn": "Kis jagah ki baat kar rahe hain — {a} ya {b}?",
        "ur": "کس جگہ کی بات کر رہے ہیں — {a} یا {b}؟",
        "en": "Which place do you mean — {a} or {b}?",
        "pa": "کس جگہ دی گل کر رہے ہو — {a} یا {b}؟",
        "pa-Latn": "Kis jagah di gal kar rahe ho — {a} ya {b}?",
    },
    "person": {
        "ur-Latn": "Kis ki baat kar rahe hain — {a} ya {b}?",
        "ur": "کس کی بات کر رہے ہیں — {a} یا {b}؟",
        "en": "Who do you mean — {a} or {b}?",
        "pa": "کس دی گل کر رہے ہو — {a} یا {b}؟",
        "pa-Latn": "Kis di gal kar rahe ho — {a} ya {b}?",
    },
    "generic": {
        "ur-Latn": "Kis ki baat kar rahe hain — {a} ya {b}?",
        "ur": "کس کی بات کر رہے ہیں — {a} یا {b}؟",
        "en": "Who or what do you mean — {a} or {b}?",
        "pa": "کس دی گل کر رہے ہو — {a} یا {b}؟",
        "pa-Latn": "Kis di gal kar rahe ho — {a} ya {b}?",
    },
}


def _pronoun_kind(message: str) -> str:
    """place / person / neutral for the first reference pronoun."""
    m = _REFERENCE_RE.search(message)
    if not m:
        return "neutral"
    # The "pehle wala/wale/wali" alternative sits OUTSIDE the
    # capturing group (Batch 1c) — group(1) is None for it, and it
    # is a generic referent, never a person/place pronoun.
    ref = (m.group(1) or "").lower()
    if not ref:
        return "neutral"
    if ref in ("wahan", "wahaan"):
        return "place"
    if ref in ("his", "her", "him", "their", "them", "uska",
               "uski", "us ka", "us ke"):
        return "person"
    return "neutral"


def _predicate_kind(message: str) -> str:
    """What the question is ABOUT — decides the type rule (P-CONF)."""
    low = message.lower()
    if re.search(r"\b(population|abadi|kitne log|log rehte|log rehtay)\b",
                 low):
        return "place"
    if re.search(r"\b(president|prime minister|sadr|wazeer|wazir|"
                 r"leader|king|queen|badshah)\b", low):
        return "person"
    if re.search(r"\b(score|match|fixture|muqabla|khel|khiladi)\b", low):
        return "match"
    if re.search(r"\b(namak|masala|masale|khana|pakana|pakao|dala|"
                 r"dalna|banaya|banayi|recipe|daal|biryani|salan|"
                 r"sabzi|roti|chawal|gosht|pulao|karahi)\b", low):
        return "food"
    return "neutral"


_NOT_ENTITIES = {"tell", "what", "when", "where", "which", "how", "why",
                 "this", "that", "there", "here", "give", "show", "about",
                 "with", "because", "hello", "hi", "hey", "salam",
                 "assalam", "walaikum", "good", "morning", "evening",
                 "afternoon",
                 # Possessives / generic nouns (Batch 1b): a pronoun
                 # resolves to a NAMED entity, never to the user's
                 # possessive ("Mera") or a generic noun ("Duniya").
                 "mera", "meri", "mere", "tera", "teri", "tere",
                 "hamara", "hamari", "tumhara", "tumhari",
                 "beta", "beti", "bhai", "behen", "ami", "abu",
                 "dost", "banda", "larka", "larki", "aadmi",
                 "aurat", "bacha", "bache",
                 "duniya", "world", "samandar", "ocean", "jahan",
                 "mulk", "zameen", "cheez", "baat", "kaam",
                 "jagah", "log", "waqt", "din", "saal",
                 "kal", "aaj", "ab", "phir", "pehle", "baad",
                 # Question words + adjectives (Batch 1b): a
                 # lowercase scan over a user turn returned "Kitna"
                 # for "us" (FU-15) and "School" for "us" (LH-07).
                 # A question word or an adjective is never a
                 # referent.
                 "kitna", "kitni", "kitne", "kaun", "kya", "kia",
                 "kab", "kahan", "kaisa", "kaisi", "kaise",
                 "kyun", "kyon", "kis", "kisko", "kisne",
                 "bara", "bari", "bade", "chhota", "chhoti",
                 "chhote", "acha", "achi", "ache", "bura", "buri",
                 "zyada", "kam", "naya", "nayi", "purana",
                 "purani", "jaane", "jaana", "aana", "jana",
                 # Ergative pronouns + quantifiers (Batch 1c):
                 # "Maine" (I, sentence-initial) and "Dono" (both)
                 # were counted as candidates (CL-09/CL-10, live
                 # 2026-12-15) — neither is ever a referent.
                 "maine", "tune", "humne", "aapne", "tumne",
                 "dono", "donon"}

# Food words (Batch 1c): "us mein namak kitna dala tha?" after
# "Maine daal bhi banayi aur biryani bhi." (CL-09) has TWO dish
# candidates, but the candidate scan only knows persons/places/
# cities — "daal"/"biryani" never counted, so the two-candidate
# clarification never fired and research dumped about pasta salt.
_FOOD_WORDS = {
    "daal", "dal", "biryani", "salan", "sabzi", "roti", "chawal",
    "gosht", "chicken", "pulao", "karahi", "nihari", "paye",
    "lassi", "chai", "paratha", "aalu", "gobhi", "palak",
    "bhindi", "karela", "haleem", "qorma", "kebab", "tikka",
    "seekh", "malai", "dahi", "raita", "achar", "papad",
    "samosa", "pakora", "jalebi", "gulab", "kheer", "halwa",
    "custard", "cake", "biscuit", "bread", "anda", "machhli",
    "jhinga", "namak", "masala", "masale", "mirch", "haldi",
    "zeera", "dhania", "adrak", "lehsun", "pyaaz", "tamatar",
}


def _co_topics(message: str, history: list) -> bool:
    """Do two or more history candidates share one user turn as
    CO-TOPICS — joined by "aur" or marked "dono/donon" (both)?
    That is the marker of genuine equal salience: "Murree aur
    Hunza dono ki sair ka plan hai." (CL-08) and "Quaid-e-Azam
    aur Allama Iqbal dono..." (CL-10) must clarify, while
    "Pakistan is in South Asia." (ECON) must NOT — South Asia
    is a location adjunct there, not a co-topic, so Pakistan
    resolves. A turn with no "aur"/"dono" never co-topics."""
    cands = _history_candidates(message, history)
    if len(cands) < 2:
        return False
    for turn in history or []:
        if turn.get("role") != "user":
            continue
        text = (turn.get("text", "") or "").lower()
        present = [c for c in cands if c.lower() in text]
        if len(present) >= 2 and (" aur " in text
                                  or "dono" in text
                                  or "donon" in text):
            return True
    return False

_MULTI_RE = re.compile(
    r"\b([A-Z][a-z]+-e-[A-Z][a-z]+)\b"
    r"|\b([A-Z][a-z]{2,}(?: [A-Z][a-z]{2,}){1,2})\b")


def _history_candidates(message: str, history: list) -> list:
    """Distinct KB-known entities in history that fit the pronoun.

    Ordered most-recent-first (the stack order the type rule reads).
    A candidate counts only when it fits the pronoun kind: a person
    pronoun takes persons, a place pronoun takes places, a neutral
    pronoun takes any KB-known entity. Multi-word names stay whole
    ("New Delhi", "Imran Khan") — a bare first word is not a
    candidate on its own."""
    kind = _pronoun_kind(message)
    pred = _predicate_kind(message)
    kb_tokens, person_tokens, place_tokens, city_tokens = \
        _entity_token_sets()
    # The type rule reads the PREDICATE first (P-CONF): a population
    # question wants a place, a leader question wants a person, a
    # score question wants a player/match — whatever the pronoun.
    want = pred if pred != "neutral" else kind
    ordered = list(reversed(history or []))
    found: list = []
    seen: set = set()

    for turn in ordered:
        text = turn.get("text", "")
        _is_user_turn = turn.get("role") == "user"
        # Words consumed by a split phrase in THIS turn ("Gilgit"
        # in "Hunza Gilgit") are not separate candidates here.
        _consumed: set = set()

        def _fits_user(words: list) -> bool:
            # The USER defines the topic: a candidate in the user's
            # own turn counts on any KB word (mirror of
            # _resolve_followup's _user_topic rule) — "Virat Kohli"
            # is a person the KB knows from its records entry even
            # though no "who is virat kohli" trigger feeds
            # person_tokens.
            return any(w in kb_tokens for w in words)

        def _fits_asst(words: list) -> bool:
            if want == "person":
                return any(w in person_tokens for w in words)
            if want == "place":
                return any(w in place_tokens or w in city_tokens
                           for w in words)
            if want == "match":
                return any(w in person_tokens for w in words)
            if want == "food":
                return any(w in _FOOD_WORDS for w in words)
            return any(w in kb_tokens for w in words)

        _fits = _fits_user if _is_user_turn else _fits_asst
        for m in _MULTI_RE.finditer(text):
            cand = m.group(1) or m.group(2)
            low = cand.lower()
            if low in ("world cup", "cricket world cup",
                       "prime minister"):
                continue
            words = [w for w in re.findall(r"[a-z]+", low)
                     if len(w) >= 4]
            if not words or words[0] in _NOT_ENTITIES:
                continue
            # A hyphenated izafat name ("Quaid-e-Azam",
            # "Minar-e-Pakistan") is ONE name — the old code ran
            # the 2-word fused-pair split on it ("quaid"+"azam"
            # are both KB words) and recorded only "Quaid", a
            # fragment (CL-10, live 2026-12-15). Group 1 matches
            # only that pattern, so it stays whole.
            if m.group(1):
                if _fits(words) and low not in seen:
                    seen.add(low)
                    found.append(cand)
                continue
            # A 3-word match that is really a PERSON + a PLACE
            # ("Babar Azam Pakistan" in "Babar Azam Pakistan ke
            # batsman hain") is TWO entities, not one — record the
            # person name and let the single-word scan pick up the
            # place separately. A true 3-word name ("United Arab
            # Emirates") is not person + place, so it stays whole.
            if len(words) == 3:
                _first2 = " ".join(words[:2])
                _first2_person = any(
                    w in person_tokens for w in words[:2])
                if _first2_person and words[2] in place_tokens:
                    if _first2 not in seen and _fits(words[:2]):
                        seen.add(_first2)
                        found.append(" ".join(
                            w.capitalize() for w in words[:2]))
                    continue
            # A 2-word match that is really TWO entities ("Hunza
            # Gilgit" in "Hunza Gilgit-Baltistan mein hai") is not
            # one name: both words are known entities on their own
            # and the phrase never occurs as a unit in the KB
            # (LH-06, live 2026-12-15 — "Hunza Gilgit" matched no
            # entry and the follow-up dead-ended). A true 2-word
            # name ("New Delhi", "Sri Lanka", "Babar Azam") DOES
            # occur as a unit in a KB trigger or answer, so it
            # stays whole. Only the FIRST word is the referent
            # ("Hunza" is the place, "Gilgit-Baltistan" the
            # region) — the second word is consumed for this turn,
            # so the single-word scans do not count it as a second
            # candidate ("Hunza ya Gilgit?" would be a false
            # ambiguity).
            if len(words) == 2 and low not in _trigger_phrases():
                _both_known = all(
                    w in person_tokens or w in place_tokens
                    or w in city_tokens or w in kb_tokens
                    for w in words)
                if _both_known and _fits(words[:1]):
                    if words[0] not in seen:
                        seen.add(words[0])
                        found.append(words[0].capitalize())
                    _consumed.update(words)
                    continue
            if not _fits(words):
                continue
            if low not in seen:
                seen.add(low)
                found.append(cand)
        for word in re.findall(r"\b([A-Z][a-z]{3,})\b", text):
            low = word.lower()
            if low in _NOT_ENTITIES or low in seen \
                    or low in _consumed:
                continue
            # A bare first word of an already-found multi-word
            # name ("Babar" inside "Babar Azam") is not a second
            # candidate.
            if any(low in re.findall(r"[a-z]+", c.lower())
                   for c in found):
                continue
            if not _fits([low]):
                continue
            seen.add(low)
            found.append(word)
        for word in re.findall(r"\b([a-z]{4,})\b", text.lower()):
            # Lowercase words count ONLY when they are a known
            # ENTITY type (person/place/city) — a generic KB word
            # ("sports", "saman") is not a referent and would
            # inflate the candidate count into false clarifications.
            if word in _NOT_ENTITIES or word in seen \
                    or word in _consumed:
                continue
            # A bare word inside an already-found multi-word name
            # ("babar" inside "Babar Azam") is not a second
            # candidate.
            if any(word in re.findall(r"[a-z]+", c.lower())
                   for c in found):
                continue
            if word not in person_tokens \
                    and word not in place_tokens \
                    and word not in city_tokens \
                    and not (want == "food"
                             and word in _FOOD_WORDS):
                continue
            if not _fits([word]):
                continue
            seen.add(word)
            found.append(word.capitalize())
    return found


# Same-message person referent (Batch 2, 2026-12-15): a
# person-directed pronoun ("us ke liye", "us ko", "us se") whose
# person is named BEFORE it in the same message is not dangling —
# "mere dost ki shaadi ... us ke liye tohfa" (C16T2): "us" is the
# friend, named in the same sentence. Clarifying "kis ki baat kar
# rahe hain?" there is a mis-clarification. A bare possessive
# ("us ki price") is NOT covered — the person is not the
# referent there, so it still clarifies.
_SAME_MSG_PERSON_RE = re.compile(
    r"\b(mer[aei]|meray|apn[aei]|hamar[aei]|tumhar[aei]|us\s?k[aei]|"
    r"is\s?k[aei])\s+"
    r"(dost|saheli|ami|abu|abbu|bhai|behen|behna|beta|beti|chacha|"
    r"chachi|mama|mami|dada|dadi|nana|nani|ustad|teacher|boss|"
    r"shohar|biwi|saas|sasur|bhabhi|devar|nand|yaar|banda|larka|"
    r"larki|aadmi|aurat|bacha|bachi)\b",
    re.IGNORECASE)
_PERSON_DIRECTED_RE = re.compile(
    r"\b(us ke liye|uske liye|us ko|usko|us se|usse|"
    r"us ka naam|uska naam|us ki shaadi|uski shaadi)\b",
    re.IGNORECASE)


def _same_message_person(message: str) -> bool:
    """True when a person-directed pronoun in the message points
    at a person named before it IN the same message."""
    dm = _PERSON_DIRECTED_RE.search(message or "")
    if not dm:
        return False
    pm = _SAME_MSG_PERSON_RE.search(message or "")
    return pm is not None and pm.start() < dm.start()


def dangling_pronoun_question(message: str, lang: str,
                              history: list) -> str | None:
    """M-16: the clarification question for a dangling pronoun, or
    None when the pronoun resolves (or the message is not a
    follow-up question at all).

    Fires ONLY when the message is question-shaped (a "?" or a
    question word) and carries a reference pronoun. A statement
    ("wahan bohat acha hai") never clarifies — it is answered as
    chat. Time-gap cases (confidence capped at 0.6 after >10 min)
    and expired-session cases CANNOT be seen server-side — the
    history carries no timestamps — so they are out of scope here
    (Deploy E / app-side) and return None."""
    if not _REFERENCE_RE.search(message):
        return None
    if not _QUESTION_WORDS.search(message):
        return None
    # Same-message referent (Batch 2, 2026-12-15): the pronoun
    # points at a person named in this very message (C16T2) —
    # nothing is dangling, so there is nothing to clarify.
    if _same_message_person(message):
        return None
    cands = _history_candidates(message, history)
    kind = _pronoun_kind(message)
    pred = _predicate_kind(message)
    _, person_tokens, place_tokens, city_tokens = _entity_token_sets()
    # A place pronoun ("wahan") and a population question both
    # prefer the CITY just named (R-CITY-COUNTRY /
    # _resolve_followup phase 1): any city in the stack resolves,
    # however many places are also there. Only when NO city exists
    # and two places compete is it ambiguous.
    if kind == "place" or pred == "place":
        cities = [c for c in cands if c.lower() in city_tokens]
        if cities:
            return None
        if len(cands) == 1:
            return None
        if len(cands) == 0:
            table = _CLARIFY["place"]
            return table.get(lang) or table["ur-Latn"]
        table = _TWO_CANDIDATES["place"]
        text = table.get(lang) or table["ur-Latn"]
        return text.format(a=cands[0], b=cands[1])
    if pred == "person":
        # Two candidates but only one is a person: the type rule
        # picks it.
        persons = [c for c in cands
                   if any(w in person_tokens
                          for w in re.findall(r"[a-z]+", c.lower()))]
        if len(persons) == 1:
            return None
        if len(persons) >= 2:
            table = _TWO_CANDIDATES["person"]
            text = table.get(lang) or table["ur-Latn"]
            return text.format(a=persons[0], b=persons[1])
    if len(cands) == 0:
        table = _CLARIFY["match" if pred == "match"
                         else "person" if kind == "person"
                         else "generic"]
        return table.get(lang) or table["ur-Latn"]
    if len(cands) == 1:
        return None
    # Two or more candidates, no type rule picks one (P-CONF < 0.7):
    # name both, so the user picks — the engine never guesses.
    table = _TWO_CANDIDATES["person" if kind == "person"
                            else "generic"]
    text = table.get(lang) or table["ur-Latn"]
    return text.format(a=cands[0], b=cands[1])


# ---------------------------------------------------------------------------
# M-18 — Topic switch-back.
# ---------------------------------------------------------------------------

_SWITCHBACK_NAMED = re.compile(
    r"\bwapas\s+([A-Za-z][\w\- ]{1,40}?)\s+ki\s+baat\b",
    re.IGNORECASE)
_SWITCHBACK_PRONOUN = re.compile(
    r"\bwapas\s+(us|is|iss|wahan|wahaan)\s+(ki|ka|ke)\s+baat\b",
    re.IGNORECASE)
_SWITCHBACK_TAIL_SEP = re.compile(r"\s*[—\-:,]\s*")


def _entity_stack(history: list) -> list:
    """Entities in history, in order of first appearance (oldest
    first). The last is the current topic; the one before it is the
    previous topic (M-18 previousStack)."""
    kb_tokens, _, _, _ = _entity_token_sets()
    stack: list = []
    seen: set = set()
    for turn in history or []:
        text = turn.get("text", "")
        for m in _MULTI_RE.finditer(text):
            cand = m.group(1) or m.group(2)
            low = cand.lower()
            if low in ("world cup", "cricket world cup",
                       "prime minister"):
                continue
            words = [w for w in re.findall(r"[a-z]+", low)
                     if len(w) >= 4]
            if not words or words[0] in _NOT_ENTITIES:
                continue
            if not any(w in kb_tokens for w in words):
                continue
            if low not in seen:
                seen.add(low)
                stack.append(cand)
        for word in re.findall(r"\b([A-Z][a-z]{3,})\b", text):
            low = word.lower()
            if low in _NOT_ENTITIES or low in seen:
                continue
            if low not in kb_tokens:
                continue
            seen.add(low)
            stack.append(word)
    return stack


def _sub_switch_pronoun(tail: str, entity: str) -> str:
    """Replace the FIRST pronoun in a switch-back tail with the
    restored entity, keeping the postposition: "us ko ..." ->
    "Sheru ko ...", "woh kab ..." -> "Minar-e-Pakistan kab ...".
    _REFERENCE_RE cannot do this: it never matched "us ko" or
    "woh" at all (TSB-02/TSB-04, live 2026-12-15), so the tail
    came back with the bare pronoun and the KB answered about
    the wrong thing."""
    def _repl(m):
        parts = m.group(0).split()
        return entity + (" " + parts[1] if len(parts) > 1 else "")
    return _SWITCH_PRONOUN_RE.sub(_repl, tail, count=1)


_SWITCH_PRONOUN_RE = re.compile(
    r"\b(us ko|us ka|us ki|us ke|us se|us ne|us mein|us par|"
    r"is ko|is ka|is ki|is ke|is se|is ne|is mein|is par|"
    r"uska|uski|iska|iski|usko|isko|wahan|wahaan|woh|yeh|"
    r"uss|iss|us|is)\b",
    re.IGNORECASE)


def resolve_same_message_topic(message: str) -> str | None:
    """The topic named IN the message itself wins over history:
    "ab Islamabad ke baare mein batao — wahan ka mausam kaisa
    hai?" -> "Islamabad ka mausam kaisa hai?" (TS-05: the old
    code resolved "wahan" to Karachi from history — the middle
    topic — because the same-message entity was never read).
    Returns the tail with the pronoun replaced, or None when the
    message carries no same-message topic + pronoun pair."""
    m = _SAME_MSG_TOPIC_RE.search(message)
    if not m:
        return None
    entity = " ".join(m.group(1).split()).strip(" ,—-")
    # The lazy match takes everything before the marker, so a
    # leading particle rides along ("ab Islamabad", "mujhe
    # Lahore") — drop leading particles, keep the name (which
    # may be 2-3 words: "United Arab Emirates" stays whole).
    _lead = {"ab", "mujhe", "to", "phir", "chalo", "aap", "please",
             "aur", "abhi", "theek"}
    _parts = entity.split()
    while len(_parts) > 1 and _parts[0].lower() in _lead:
        _parts = _parts[1:]
    entity = " ".join(_parts)
    if not entity or entity.lower() in (
            "us", "is", "iss", "yeh", "wo", "woh", "wahan", "wahaan"):
        return None
    tail = message[m.end():]
    tail = _SWITCHBACK_TAIL_SEP.sub(" ", tail, count=1).strip()
    tail = re.sub(r"^(karte hain|karo|karein|kare|batao|batayen|"
                  r"bataein)\b[\s,—-]*",
                  "", tail, flags=re.IGNORECASE).strip()
    if not tail.strip(" .!?,—-"):
        return None
    if not _SWITCH_PRONOUN_RE.search(tail):
        return None
    return _sub_switch_pronoun(tail, entity)


_SAME_MSG_TOPIC_RE = re.compile(
    r"\b([A-Za-z][\w\- ]{1,40}?)\s+"
    r"(ke baare mein|ke bare mein|ki baat)\b",
    re.IGNORECASE)


def recall_taught_word(message: str, history: list,
                       lang: str = "ur-Latn") -> str | None:
    """"kal wala lafz kya tha?" — the word taught earlier in this
    conversation (TSB-05). The history IS the previous day's
    lesson in the battery's terms: the last assistant turn that
    taught a word ("Aaj ka lafz hai 'honest', is ka matlab hai
    'imaandar'."). Returns the recall reply, or None when the
    message is not a taught-word question or no word was taught.
    The server holds no timestamps, so "kal" here means "the
    word from the earlier turns", not a calendar day."""
    if not re.search(r"\b(kal\s+wala|kal\s+ka|aaj\s+ka|kal\s+wali)\s+"
                     r"(lafz|word)\b", message, re.IGNORECASE):
        return None
    for turn in reversed(history or []):
        if turn.get("role") != "assistant":
            continue
        text = turn.get("text", "")
        m = re.search(
            r"lafz hai '([^']+)'|word is '([^']+)'|"
            r"lafz '([^']+)'|word '([^']+)'",
            text, re.IGNORECASE)
        if not m:
            continue
        word = next((g for g in m.groups() if g), None)
        if not word:
            continue
        mm = re.search(r"matlab hai '([^']+)'|means '([^']+)'|"
                       r"matlab '([^']+)'", text, re.IGNORECASE)
        meaning = next((g for g in mm.groups() if g), None) \
            if mm else None
        if lang == "ur":
            base = f"کل والا لفظ '{word}' تھا"
            return base + (f" — اس کا مطلب ہے '{meaning}'۔"
                           if meaning else "۔")
        if lang == "en":
            base = f"Yesterday's word was '{word}'"
            return base + (f" — it means '{meaning}'."
                           if meaning else ".")
        base = f"Kal wala lafz '{word}' tha"
        return base + (f" — is ka matlab hai '{meaning}'."
                       if meaning else ".")
    return None


def recall_name(message: str, history: list,
                lang: str = "ur-Latn",
                facts: dict | None = None) -> str | None:
    """\"mera naam kya hai?\" — the name the user stated earlier in
    THIS conversation (FU-09). The history is the session: "Mera
    naam Ali hai." in a user turn is the saved name, and the
    answer comes from history, never the KB (which dumped an
    English etymology of the word "naam"). Returns the recall
    reply, or None when the message is not a name question or no
    name was stated. Stateless within the session: if the name
    was deleted (M-26 delete_name), the app no longer sends the
    name-bearing history, so this finds nothing — exactly right.

    Deploy E follow-up: `facts` is the merged session facts
    (stored per-install facts under this conversation's history
    facts). When history has no name, the stored name answers.
    A compound name+origin question returns None here — it is
    composed with BOTH facts by answer_from_facts, never the name
    alone. A question word is never a name: "Mera naam kya hai?"
    in history must not store "Kya" as the name."""
    if not re.search(r"\b(mera|apna|my)\s+naam\s+kya\s+hai\b|"
                     r"\bwhat('| i)s my name\b",
                     message, re.IGNORECASE):
        return None
    # Compound name+origin: answer_from_facts composes both.
    if re.search(r"\bmain kahan se hoon\b", message, re.IGNORECASE):
        return None
    for turn in reversed(history or []):
        if turn.get("role") != "user":
            continue
        text = turn.get("text", "")
        m = re.search(r"\bmera\s+naam\s+([A-Z][a-z]{2,})\s+hai\b",
                      text, re.IGNORECASE)
        if not m:
            m = re.search(r"\bmy\s+name\s+is\s+([A-Z][a-z]{2,})\b",
                          text, re.IGNORECASE)
        if not m:
            continue
        name = m.group(1)
        if name.lower() in ("kya", "kia", "kaun", "kon", "kahan",
                            "kab", "kaise", "what", "who", "which"):
            continue
        if lang == "ur":
            return f"آپ کا نام {name} ہے۔"
        if lang == "en":
            return f"Your name is {name}."
        return f"Aap ka naam {name} hai."
    # Stored session fact: the name from an earlier turn of this
    # install, when the app sent no history.
    if facts and facts.get("name"):
        name = facts["name"]
        if lang == "ur":
            return f"آپ کا نام {name} ہے۔"
        if lang == "en":
            return f"Your name is {name}."
        return f"Aap ka naam {name} hai."
    # The question matches but NO name was stated in this session
    # (fresh session, or the name was deleted — DEL follow-up
    # probes): answer honestly instead of letting the KB dump an
    # etymology of the word "naam" (live, 2026-12-15).
    if lang == "ur":
        return "آپ نے اپنا نام ابھی بتایا نہیں ہے۔"
    if lang == "en":
        return "You haven't told me your name yet."
    return "Aap ne apna naam abhi bataya nahi hai."


# Past-chat recall (Deploy G, 2026-12-16): the account's durable
# per-chat summaries (app/accounts.py) answer what PAST chats
# were about — topics + key points, not just the name. Detection
# is deliberately narrow: the message must name a past chat
# ("purani chat", "pehli chat", "kal kya poochha tha", "what did
# I ask") — a bare "kal kya hoga?" is the relative-day recall
# (0f), and "mere baare mein kya yaad hai?" is the personal-
# memory facts summary, not a chat list. Never raises.
_PAST_CHAT_RE = re.compile(
    r"purani\s+chats?\b|purana\s+chat\b|pehli\s+chat\b|"
    r"pichli\s+chat\b|pichhli\s+chat\b|purani\s+guftagu\b|"
    r"wali\s+chat\b|wala\s+chat\b|"
    r"kal\s+(kya\s+)?poochha\b|kal\s+(kya\s+)?pucha\b|"
    r"pehle\s+(kya\s+)?poochha\b|pehle\s+(kya\s+)?pucha\b|"
    r"maine.*poochha\s+tha\b|maine.*pucha\s+tha\b|"
    r"what\s+did\s+i\s+ask\b|what\s+did\s+we\s+talk\s+about\b|"
    r"\bold\s+chats?\b|\bprevious\s+chats?\b|\bpast\s+chats?\b|"
    r"\blast\s+chat\b|\bearlier\s+chats?\b|"
    r"پرانی\s+چیٹ|پرانی\s+بات|پہلی\s+چیٹ|پچھلی\s+چیٹ|"
    r"کل\s+کیا\s+پوچھا|پہلے\s+کیا\s+پوچھا",
    re.IGNORECASE)
# "purani baat" alone is a statement ("ye purani baat hai"), not
# a recall question — it only counts with a question word.
_PAST_CHAT_BAAT_RE = re.compile(
    r"purani\s+baat.*\b(kya|batao|yaad|what|tell)\b|"
    r"\b(kya|batao|yaad)\b.*purani\s+baat|"
    r"پرانی\s+بات.*\b(کیا|بتاؤ|یاد)\b",
    re.IGNORECASE)
_PAST_CHAT_STOP = {
    "purani", "purana", "pehli", "pichli", "pichhli", "chat",
    "chats", "baat", "baatein", "guftagu", "kal", "pehle",
    "kya", "kia", "batao", "bata", "yaad", "hai", "hain", "tha",
    "thi", "the", "mein", "main", "maine", "mujhe", "kis",
    "ka", "ki", "ke", "ko", "se", "aur", "yeh", "ye", "wo",
    "wali", "wala", "me", "my", "what", "did", "we", "talk",
    "about", "ask", "asked", "old", "previous", "past", "last",
    "earlier", "i", "a", "an", "the", "is", "in", "tell",
}
_PAST_CHAT_MAX_LIST = 6


def _past_chat_line(summary: dict, lang: str) -> str:
    """One chat as one line: title + about snippet + turn count."""
    title = (summary.get("title") or "Chat").strip()
    about = (summary.get("about") or "").strip()
    turns = summary.get("turns") or 0
    if lang == "ur":
        line = f"“{title}”"
        if about:
            line += f" — {about}"
        if turns:
            line += f" ({turns} turns)"
        return line
    line = f"'{title}'"
    if about:
        line += f" — {about}"
    if turns:
        line += f" ({turns} turns)"
    return line


def recall_past_chats(message: str, lang: str = "ur-Latn",
                      summaries: list | None = None) -> str | None:
    """\"Meri purani chats mein kya tha?\" — answer from the
    account's durable per-chat summaries (title + first-question
    snippet + topics + turn count). `summaries` comes from
    accounts.past_chat_summaries_for_install: this install's
    account only, never another user's. Returns the recall reply,
    or None when the message is not a past-chat question.

    Three shapes: (a) a topic word names one chat ("cricket wali
    chat mein kya tha?") — that chat's detail; (b) "pehli chat"
    — the OLDEST chats, oldest first; (c) anything else — the
    NEWEST chats, newest first, at most 6. No summaries at all
    answers honestly instead of inventing a chat."""
    if not _PAST_CHAT_RE.search(message or "") \
            and not _PAST_CHAT_BAAT_RE.search(message or ""):
        return None
    summaries = [s for s in (summaries or []) if isinstance(s, dict)]
    if lang == "ur":
        _none = ("بھائی جان، ابھی آپ کی کوئی پرانی چیٹ محفوظ نہیں ہے — "
                 "لاگ ان کر کے چیٹ کریں گے تو پرانی چیٹس یاد رہیں گی۔")
        _head = "آپ کی پرانی چیٹس یہ ہیں:"
        _one_head = "آپ کی اس چیٹ کی تفصیل یہ ہے:"
    elif lang == "en":
        _none = ("I don't have any past chats saved for you yet — "
                 "once you chat while logged in, I'll remember them.")
        _head = "Here are your past chats:"
        _one_head = "Here's that chat:"
    else:
        _none = ("Bhai Jan, abhi aap ki koi purani chat save nahi "
                 "hai — login kar ke chat karein ge to purani chats "
                 "yaad rahein gi.")
        _head = "Aap ki purani chats ye hain:"
        _one_head = "Us chat ki tafseel ye hai:"
    if not summaries:
        return _none
    # (a) Topic-specific: a content word of the question names
    # one chat's title/topics/about — answer that chat alone.
    _words = set(re.findall(r"[a-z0-9\u0600-\u06ff]+",
                            (message or "").lower()))
    _words = {w for w in _words if w not in _PAST_CHAT_STOP
              and len(w) > 2}
    _best = None
    _best_score = 0
    for s in summaries:
        _hay = " ".join([
            str(s.get("title") or ""),
            str(s.get("about") or ""),
            " ".join(str(t) for t in (s.get("topics") or [])),
        ]).lower()
        _hay_words = set(re.findall(r"[a-z0-9\u0600-\u06ff]+",
                                     _hay))
        _score = len(_words & _hay_words)
        if _score > _best_score:
            _best_score = _score
            _best = s
    if _best is not None and _best_score >= 1:
        return _one_head + " " + _past_chat_line(_best, lang)
    # (b) "pehli / first" — oldest first; (c) otherwise newest.
    if re.search(r"\bpehli\b|\bfirst\b|پہلی", message or "",
                 re.IGNORECASE):
        _ordered = summaries[:_PAST_CHAT_MAX_LIST]
    else:
        _ordered = list(reversed(summaries))[:_PAST_CHAT_MAX_LIST]
    _lines = [_past_chat_line(s, lang) for s in _ordered]
    if lang == "ur":
        return _head + "\n" + "\n".join(
            f"{i + 1}. {line}" for i, line in enumerate(_lines))
    if lang == "en":
        return _head + "\n" + "\n".join(
            f"{i + 1}. {line}" for i, line in enumerate(_lines))
    return _head + "\n" + "\n".join(
        f"{i + 1}. {line}" for i, line in enumerate(_lines))


_WEEKDAYS_EN = ["monday", "tuesday", "wednesday", "thursday",
                "friday", "saturday", "sunday"]
_WEEKDAYS_UR = {"monday": "Peer", "tuesday": "Mangal",
                "wednesday": "Budh", "thursday": "Jumeraat",
                "friday": "Jumma", "saturday": "Hafta",
                "sunday": "Itwar"}


def recall_relative_day(message: str, history: list,
                        lang: str = "ur-Latn") -> str | None:
    """\"kal kya hoga?\" after "Aaj Friday hai." (FU-12) — the next
    weekday, computed from the day STATED in history, not from
    today's date. The server cannot know the real date the user
    means (the battery's "today" is Friday in the story), so the
    stated day is the anchor. Handles "kal" (tomorrow) and
    "parson" (day after tomorrow); English and Roman Urdu day
    names both."""
    if not re.search(r"\bkal\s+(kya|kaun\s+sa|konsa)\b|"
                     r"\bparson\s+(kya|kaun\s+sa|konsa)\b|"
                     r"\bwhat\s+(day\s+)?is\s+tomorrow\b",
                     message, re.IGNORECASE):
        return None
    _step = 2 if re.search(r"\bparson\b", message, re.IGNORECASE) \
        else 1
    for turn in reversed(history or []):
        text = (turn.get("text", "") or "").lower()
        m = re.search(r"\baaj\s+(monday|tuesday|wednesday|thursday|"
                      r"friday|saturday|sunday|peer|mangal|budh|"
                      r"jumeraat|jumma|hafta|itwar)\s+hai\b", text)
        if not m:
            m = re.search(r"\btoday\s+is\s+(monday|tuesday|"
                          r"wednesday|thursday|friday|saturday|"
                          r"sunday)\b", text)
        if not m:
            continue
        day = m.group(1)
        _ur_to_en = {"peer": "monday", "mangal": "tuesday",
                     "budh": "wednesday", "jumeraat": "thursday",
                     "jumma": "friday", "hafta": "saturday",
                     "itwar": "sunday"}
        day_en = _ur_to_en.get(day, day)
        nxt = _WEEKDAYS_EN[
            (_WEEKDAYS_EN.index(day_en) + _step) % 7]
        if lang == "ur":
            return f"کل {_WEEKDAYS_UR[nxt]} ہوگا۔"
        if lang == "en":
            return f"Tomorrow will be {nxt.capitalize()}."
        return f"Kal {_WEEKDAYS_UR[nxt]} hoga."


def recall_back_translation(message: str, history: list,
                            lang: str = "ur-Latn") -> str | None:
    """\"ab isko English mein wapas translate karo.\" (FU-13) —
    the English sentence just translated into Urdu, quoted in
    history: "'I am happy today' ka Urdu tarjuma hai: 'Main aaj
    khush hoon'." The back-translation is the quoted English
    sentence itself — returned verbatim, never re-translated
    (re-translation is what dead-ended the live run)."""
    # "wapas" + "english" + "translate" in any order — the
    # battery's wording is "ab isko English mein wapas translate
    # karo." (English before wapas before translate).
    _low = message.lower()
    if not ("wapas" in _low or "dobara" in _low
            or "phir se" in _low or "back" in _low):
        return None
    if "english" not in _low and "angrezi" not in _low:
        return None
    if "translate" not in _low and "tarjuma" not in _low:
        return None
    for turn in reversed(history or []):
        if turn.get("role") != "assistant":
            continue
        text = turn.get("text", "")
        m = re.search(r"'([^']+)'\s+ka\s+urdu\s+tarjuma\s+hai",
                      text, re.IGNORECASE)
        if not m:
            m = re.search(r"urdu\s+translation\s+of\s+'([^']+)'",
                          text, re.IGNORECASE)
        if not m:
            continue
        eng = m.group(1)
        if lang == "ur":
            return f"اس کا انگریزی ترجمہ ہے: '{eng}'"
        if lang == "en":
            return f"The English translation is: '{eng}'"
        return f"Is ka English tarjuma hai: '{eng}'"


def detect_switchback(message: str, history: list) -> str | None:
    """M-18: rewrite a switch-back turn into a question about the
    restored topic, or None when this is not a switch-back.

    "wapas Sialkot ki baat karte hain — wahan ki sab se mashhoor
    cheez kya banti hai?" -> "Sialkot ki sab se mashhoor cheez kya
    banti hai?" (the named entity replaces the pronoun, so the KB
    answers about Sialkot with Sialkot's facts only — no mixing
    from the middle topic). A bare "wapas Sialkot ki baat karte
    hain" (no question after it) -> "Sialkot ke baare mein batao".
    A bare pronoun ("wapas us ki baat karo") restores the previous
    entity in the stack."""
    if "wapas" not in message.lower():
        return None
    m = _SWITCHBACK_NAMED.search(message)
    if m:
        entity = " ".join(m.group(1).split()).strip(" ,—-")
        # The entity must be a name, not a pronoun/particle.
        if entity.lower() in ("us", "is", "iss", "yeh", "wo", "wahan",
                              "wahaan", "is ki", "us ki"):
            m = None
        else:
            tail = message[m.end():]
            tail = _SWITCHBACK_TAIL_SEP.sub(" ", tail, count=1).strip()
            tail = re.sub(r"^(karte hain|karo|karein|kare)\b[\s,—-]*",
                          "", tail, flags=re.IGNORECASE).strip()
            if tail.strip(" .!?,—-"):
                # Replace the pronoun in the tail with the entity.
                tail = _sub_switch_pronoun(tail, entity)
                return tail
            return f"{entity} ke baare mein batao"
    if _SWITCHBACK_PRONOUN.search(message):
        stack = _entity_stack(history)
        if len(stack) >= 2:
            prev = stack[-2]
            tail = _SWITCHBACK_PRONOUN.sub("", message, count=1)
            tail = _SWITCHBACK_TAIL_SEP.sub(" ", tail, count=1).strip()
            tail = re.sub(r"^(karte hain|karo|karein|kare)\b[\s,—-]*",
                          "", tail, flags=re.IGNORECASE).strip()
            if tail.strip(" .!?,—-"):
                tail = _sub_switch_pronoun(tail, prev)
                return tail
            return f"{prev} ke baare mein batao"
    return None


# ---------------------------------------------------------------------------
# M-26 — Deletion is one turn.
# ---------------------------------------------------------------------------

_NORM = re.compile(r"[^a-z0-9\u0600-\u06ff ]")


def _norm_text(message: str) -> str:
    return " " + _NORM.sub(" ", (message or "").lower()) + " "


_ALL_RE = re.compile(
    r"\b(sab\s+kuch\s+bhool\s+jao|sab\s+bhool\s+jao|"
    r"sab\s+kuch\s+mita\s+do|saari\s+yaadein\s+mita\s+do|"
    r"yaadein\s+mita\s+do|"
    r"forget\s+everything|forget\s+it\s+all)\b|"
    r"\bسب\s+کچھ\s+بھول\s+جاؤ\b|\bسب\s+بھول\s+جاؤ\b")
_NAME_RE = re.compile(
    r"\b(mera\s+naam\s+bhool\s+jao|forget\s+my\s+name|"
    r"naam\s+bhool\s+jao|naam\s+yaad\s+mat\s+rakho|"
    r"naam\s+delete\s+kar\s+do|"
    r"naam\s+(?:apne\s+)?zehen\s+se\s+nikal\s+do)\b|"
    r"\bمیرا\s+نام\s+بھول\s+جاؤ\b")
_BARE_RE = re.compile(
    r"\b(bhool\s+jao|forget\s+it|forget\s+all\s+this|"
    r"forget\s+this)\b|\bبھول\s+جاؤ\b")
# "Ye sab bhool jao" (this all — the current conversation) is a
# BARE session deletion, not the 'sab' confirm flow: the pack's
# DEL-B-02 expects an immediate clear_session, while "Sab kuch
# bhool jao" (everything) asks first. Checked before _ALL_RE
# because "sab bhool jao" is a substring of "ye sab bhool jao".
_BARE_SAB_RE = re.compile(
    r"\b(?:ye|yeh|is|in)\s+sab\s+bhool\s+jao\b")
_FUTURE_RE = re.compile(
    r"\b(bhool\s+jao\s+(ga|gi|ge|gha)|bhool\s+jana|bhool\s+jaye)\b")

# Personal-memory forget (owner order 2026-12-16 ~16:28 PKT): "meri
# ye aadat bhool jao" / "mera favourite khana bhool jao" forgets
# ONE personal fact, not the whole memory. The action carries the
# key (``delete_key:fav_food`` / ``delete_key:people.ami``) so the
# server clears exactly that key on disk AND in the account store;
# ``delete_personal`` clears every personal-memory key at once.
# Checked before _BARE_RE ("bhool jao" alone would swallow these).
_KEY_FORGET = (
    (r"\bmera favourite khana bhool jao\b", "fav_food"),
    (r"\bmera pasandeeda khana bhool jao\b", "fav_food"),
    (r"\bmera favourite drink bhool jao\b", "fav_drink"),
    (r"\bmera favourite music bhool jao\b", "fav_music"),
    (r"\bmera favourite gaana bhool jao\b", "fav_music"),
    (r"\bmeri favourite film bhool jao\b", "fav_film"),
    (r"\bmeri favourite kitab bhool jao\b", "fav_book"),
    (r"\bmera favourite game bhool jao\b", "fav_game"),
    (r"\bmera shauq bhool jao\b", "hobby"),
    (r"\bmeri neend bhool jao\b", "sleep_time"),
    (r"\bmain kab sota hoon bhool jao\b", "sleep_time"),
    (r"\bmain kab uthta hoon bhool jao\b", "wake_time"),
    (r"\bmera mood bhool jao\b", "mood"),
    (r"\bmeri (ami|abba|abbu|behan|bhai|dost|biwi|shohar|beti) ka "
     r"naam bhool jao\b", "people."),
    (r"\bmeri birthday bhool jao\b", "my_birthday"),
    (r"\bmera exam bhool jao\b", "exam_date"),
    (r"\bwo yaad rakho wali baat bhool jao\b", "remember_note"),
    (r"\bmeri aadat bhool jao\b", "delete_personal"),
    (r"\bmeri aadatein bhool jao\b", "delete_personal"),
    (r"\bmeri aadatain bhool jao\b", "delete_personal"),
    (r"\bforget my favourite food\b", "fav_food"),
    (r"\bforget my favourite drink\b", "fav_drink"),
    (r"\bforget my habit\b", "delete_personal"),
    (r"\bforget my mood\b", "mood"),
    (r"میرا پسندیدہ کھانا بھول جاؤ", "fav_food"),
    (r"میری عادت بھول جاؤ", "delete_personal"),
    (r"میری عادتیں بھول جاؤ", "delete_personal"),
)
_KEY_FORGET_RES = [(re.compile(p), k) for p, k in _KEY_FORGET]

_CONFIRM_Q = {
    "ur-Latn": "Sab kuch bhool jaun — naam, yaad ki hui baatein, sab?",
    "ur": "سب کچھ بھول جاؤں — نام، یاد کی ہوئی باتیں، سب؟",
    "en": "Forget everything — your name, everything I remembered, all of it?",
    "pa": "سبھ کچھ بھل جاواں — ناں، یاد کیتیاں گلاں، سبھ؟",
    "pa-Latn": "Sab kuch bhul jawan — naam, yaad kitiyan gallan, sab?",
}

_REPLY = {
    "clear_session": {
        "ur-Latn": "Theek hai, jo baat hui thi wo bhool gaya — ab nayi baat karte hain. Batao, kya poochna hai?",
        "ur": "ٹھیک ہے، جو بات ہوئی تھی وہ بھول گیا — اب نئی بات کرتے ہیں۔ بتاؤ، کیا پوچھنا ہے؟",
        "en": "Alright, I have forgotten what we talked about — let's start fresh. What would you like to ask?",
        "pa": "ٹھیک اے، جو گل ہوئی سی اوہ بھل گیا — ہن نویں گل کردے آں۔ دسو، کی پوچھنا اے؟",
        "pa-Latn": "Theek hai, jo gal hui si oh bhul gaya — hun naveen gal karde aan. Dasso, ki puchhna hai?",
    },
    "delete_name": {
        "ur-Latn": "Theek hai, aap ka naam bhool gaya.",
        "ur": "ٹھیک ہے، آپ کا نام بھول گیا۔",
        "en": "Alright, I have forgotten your name.",
        "pa": "ٹھیک اے، تواڈا ناں بھل گیا۔",
        "pa-Latn": "Theek hai, tuhada naam bhul gaya.",
    },
    "clear_all": {
        "ur-Latn": "Theek hai, sab kuch bhool gaya — naam, yaad ki hui baatein, sab. Ab nayi shuruaat karte hain.",
        "ur": "ٹھیک ہے، سب کچھ بھول گیا — نام، یاد کی ہوئی باتیں، سب۔ اب نئی شروعات کرتے ہیں۔",
        "en": "Alright, I have forgotten everything — your name, everything I remembered, all of it. Let's start fresh.",
        "pa": "ٹھیک اے، سبھ کچھ بھل گیا — ناں، یاد کیتیاں گلاں، سبھ۔ ہن نویں شروعات کردے آں۔",
        "pa-Latn": "Theek hai, sab kuch bhul gaya — naam, yaad kitiyan gallan, sab. Hun naveen shuruaat karde aan.",
    },
    "cancel_all": {
        "ur-Latn": "Theek hai, kuch nahi bhoola — sab kuch waisa hi yaad hai.",
        "ur": "ٹھیک ہے، کچھ نہیں بھولا — سب کچھ ویسا ہی یاد ہے۔",
        "en": "Alright, I haven't forgotten anything — everything is still remembered.",
        "pa": "ٹھیک اے، کچھ نہیں بھلیا — سبھ کچھ اویں ای یاد اے۔",
        "pa-Latn": "Theek hai, kuch nahi bhulya — sab kuch owein hi yaad hai.",
    },
    "delete_key": {
        "ur-Latn": "Theek hai, woh baat bhool gaya.",
        "ur": "ٹھیک ہے، وہ بات بھول گیا۔",
        "en": "Alright, I have forgotten that.",
        "pa": "ٹھیک اے، اوہ گل بھل گیا۔",
        "pa-Latn": "Theek hai, oh gal bhul gaya.",
    },
    "delete_personal": {
        "ur-Latn": "Theek hai, aap ki aadatein aur pasand bhool gaya — naam aur baaki baatein yaad hain.",
        "ur": "ٹھیک ہے، آپ کی عادتیں اور پسند بھول گیا — نام اور باقی باتیں یاد ہیں۔",
        "en": "Alright, I have forgotten your habits and likes — your name and the rest are still remembered.",
        "pa": "ٹھیک اے، تواڈیاں عادتاں تے پسند بھل گیا — ناں تے باقی گلاں یاد نیں۔",
        "pa-Latn": "Theek hai, tuhadiyan aadatan te pasand bhul gaya — naam te baaki gallan yaad ne.",
    },
}

_AFFIRM = {
    "haan", "han", "ji", "jee", "yes", "theek hai", "kar do", "karo",
    "bilkul", "zaroor", "haan kar do", "ji haan", "haan ji", "ok",
    "theek", "krdo", "kr do",
}
_DENY = {
    "nahi", "nahin", "nhi", "no", "mat karo", "rehne do", "chhoro",
    "nahi chahiye", "nahi karna", "bilkul nahi",
}


def _is_affirm(message: str) -> bool:
    norm = _norm_text(message).strip()
    if norm in _AFFIRM:
        return True
    return norm.startswith(("haan ", "han ", "ji ", "jee ", "yes ",
                            "theek hai"))


def _is_deny(message: str) -> bool:
    norm = _norm_text(message).strip()
    if norm in _DENY:
        return True
    return norm.startswith(("nahi ", "nahin ", "nhi ", "no ", "mat karo"))


def _confirm_pending(history: list) -> bool:
    """Was the last assistant turn the 'forget everything'
    confirmation question? (Stateless: the app owns the session,
    so the pending state is read back from the history it sends.)"""
    for turn in reversed(history or []):
        if turn.get("role") != "assistant":
            continue
        text = (turn.get("text") or "")
        return ("bhool jaun" in text or "بھول جاؤں" in text
                or "Forget everything" in text)
    return False


def detect_deletion(message: str, lang: str,
                    history: list) -> dict | None:
    """M-26: a memory-deletion command, or None.

    Returns {"action", "reply"} — action is the signal for the app
    (memory_action in the /v1/answer response): "clear_session",
    "delete_name", "clear_all", "cancel_all" (user declined the
    confirm), plus personal-memory actions "delete_key:<key>"
    (one fact, e.g. fav_food or people.ami) and "delete_personal"
    (all habits/likes at once). The 'sab' request turn emits NO action (action is
    None) — it only asks the one confirmation question; the
    app clears on the turn-2 "clear_all" / "cancel_all" signal
    (DEL-A gate, live runner 2026-12-15: an action on the
    request turn fails the gate). The server itself holds no
    session state — the reply text is the confirmation the user
    sees, the action is what the app acts on.
    A future-tense "bhool jao ga" or infinitive "bhool jana" is a
    statement about forgetting, never a command."""
    norm = _norm_text(message)
    # A pending "sab bhool jao" confirmation is answered first:
    # "haan" clears everything, "nahi" clears nothing (DEL-A-04).
    if _confirm_pending(history):
        if _is_affirm(message):
            table = _REPLY["clear_all"]
            return {"action": "clear_all",
                    "reply": table.get(lang) or table["ur-Latn"]}
        if _is_deny(message):
            table = _REPLY["cancel_all"]
            return {"action": "cancel_all",
                    "reply": table.get(lang) or table["ur-Latn"]}
        return None
    if _FUTURE_RE.search(norm):
        return None
    # "Ye sab bhool jao" is bare session deletion (DEL-B-02) —
    # before _ALL_RE, whose "sab bhool jao" is a substring of it.
    if _BARE_SAB_RE.search(norm):
        table = _REPLY["clear_session"]
        return {"action": "clear_session",
                "reply": table.get(lang) or table["ur-Latn"]}
    if _ALL_RE.search(norm):
        table = _CONFIRM_Q
        return {"action": None,
                "reply": table.get(lang) or table["ur-Latn"]}
    # Personal-memory forget BEFORE _NAME_RE: "meri ami ka naam
    # bhool jao" contains "naam bhool jao", which _NAME_RE would
    # swallow as a name forget.
    for _re, _key in _KEY_FORGET_RES:
        m = _re.search(norm)
        if m:
            if _key == "delete_personal":
                table = _REPLY["delete_personal"]
                return {"action": "delete_personal",
                        "reply": table.get(lang) or table["ur-Latn"]}
            if _key == "people.":
                role = m.group(1)
                table = _REPLY["delete_key"]
                return {"action": f"delete_key:people.{role}",
                        "reply": table.get(lang) or table["ur-Latn"]}
            table = _REPLY["delete_key"]
            return {"action": f"delete_key:{_key}",
                    "reply": table.get(lang) or table["ur-Latn"]}
    if _NAME_RE.search(norm):
        table = _REPLY["delete_name"]
        return {"action": "delete_name",
                "reply": table.get(lang) or table["ur-Latn"]}
    if _BARE_RE.search(norm):
        table = _REPLY["clear_session"]
        return {"action": "clear_session",
                "reply": table.get(lang) or table["ur-Latn"]}
    return None
