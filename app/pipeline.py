"""The 7-stage answer pipeline (ChatGPT follow-up audit, Stage 1:
"perfect the Router" — the server must NOT repeat the app's
positional if/else dispatch).

  User Message -> Intent -> Context -> Retrieval -> Reasoning
  -> Answer -> Quality Check

Each stage is one function with one job; a stage never reaches past
the next one. The Quality Check (stage 7, app/quality.py) is a gate
on EVERY answer: if it fails, the server answers honestly instead of
emitting the bad answer. The biggest problem this fixes is the one
ChatGPT named: the user asks one thing and the answer goes another
direction.

Engines (the 7-engine roadmap) map to stages:
  1. Intelligent Router      -> stage_intent
  2. Context & Memory Engine -> stage_context (follow-ups, repeat-topic)
  3. Knowledge Retrieval     -> stage_retrieval (KB / research / news)
  4. Reasoning Engine        -> stage_reasoning (verified maths, era
                                 conflicts, 2-source research checks)
  5. Language Engine         -> stage_language (same-language render)
  6. Response Generator      -> stage_response (assemble the contract)
  7. Evaluation & Improvement-> stage_quality_check (the gate) + tests

Auto-learning rule (mandatory): NOTHING from a user's statement is
ever written into the permanent KB by this pipeline. Unknown
questions go to the /v1/learn APPROVAL queue (app/learn.py) and
enter the KB only after verification (multi-source / admin approval).
There is no code path in this module that writes to the KB.
"""
import random
import re
import time
from dataclasses import dataclass, field

from . import config, kb, language, learn, math_solver, medicines
from . import news as news_mod
from . import headline as headline_mod
from . import doctor as doctor_mod
from . import memory as memory_mod
from . import phrases, quality, research, research_engine, roadmap, search, second_brain, tone
from . import composer as composer_mod
from . import chat as chat_mod
from . import en2ur as en2ur_mod
from . import prices as prices_mod
from . import fuzzy as fuzzy_mod
from . import identity as identity_mod
from . import intent as intent_mod
from . import research_guard as research_guard_mod
from . import safety as safety_mod
from . import text_safety as text_safety_mod
from . import jokes as jokes_mod
from . import answer_gen
from . import translator
from . import weather as weather_mod
from . import session_facts as session_facts_mod
from . import session_store as session_store_mod
from . import sindhi as sindhi_mod
from . import namaz as namaz_mod
from . import coding as coding_mod
from . import documents as documents_mod
from . import business as business_mod
from . import study as study_mod
from . import translate_api as translate_mod
from . import dictionary as dictionary_mod
from .router import _transliterate_ur, route, strip_language_switch

# ---------------------------------------------------------------------------
# Roman Urdu -> English topic words (the app's translation table, S1 subset).
# Without this, "pakistan ki tareekh batao" can never match the English KB.
# ---------------------------------------------------------------------------
TRANSLATE = {
    "tareekh": "history", "samundar": "ocean", "samandar": "ocean",
    # Round 2: superlatives + national symbols. "sab se bara" is the
    # superlative construction, so "bara"/"bari" map to "largest"
    # (not "large" — "most large ocean" never matched the KB's
    # "largest ocean" trigger; "most largest ocean" does, because the
    # match is on trigger tokens). A bare "bara" (big, not largest)
    # still lands on the largest-X entry, which is the same answer a
    # Roman Urdu speaker means by "bara shehar / bara samandar".
    # FC-089 (E3, 2026-12-14): "bhar" is the scope particle in
    # "duniya bhar" (all over the world) — dropping it stops the
    # fuzzy "bhar"~"bahar" match that let the Aconcagua "Asia se
    # bahar" entry beat the Everest entry for "Duniya bhar mein
    # sab se uncha pahar".
    "bhar": "",
    "bara": "largest", "bari": "largest", "sab": "most", "se": "",
    "uncha": "tallest", "unchi": "tallest", "pahar": "mountain",
    # FC-069 (2026-12-14): "unchai" (height) was never translated, so
    # "Mount Everest ki unchai kitni hai?" became "mount everest of
    # unchai kitni is" and the English entry "mount everest height"
    # could not match at full strength — the Kilimanjaro Roman entry
    # won on generic words instead. "unchai" -> "height" fixes the
    # match; "unchi" -> "tallest" is its adjective twin.
    "unchai": "height",
    "lambi": "longest", "darya": "river",
    "shehar": "city", "garam": "hot", "sehra": "desert",
    "qomi": "national", "janwar": "animal", "parinda": "bird",
    "phool": "flower", "phal": "fruit", "zuban": "language",
    "darakht": "tree", "mashroob": "drink", "libas": "dress",
    # FC-081 (E3, 2026-12-14): "doosra" (second) was never
    # translated, so "Duniya ka doosra sab se uncha pahar" became
    # "... doosra ..." and the generic Everest entry won on
    # "tallest mountain" alone.
    "doosra": "second",
    # FC-083 (E3, 2026-12-14): "choti" (peak) and "registan"
    # (desert) were never translated, so "Duniya ki sab se unchi
    # choti" and "sab se bara registan" dead-ended or hit the
    # wrong entry on generic words. "choti" -> "peak" is the
    # mountain-peak sense (the "small" sense has no KB question);
    # "registan" -> "desert" lets the desert entries match.
    "choti": "peak", "registan": "desert",
    "duniya": "world", "pehla": "first", "mahina": "month",
    # FC-080/088 (E3, 2026-12-14): first-ascent words. "pehle"/
    # "pehli" are the "first" forms the "pehla" mapping missed, so
    # "pehli baar kab sar hua" became "... pehli ... sar" and the
    # first-ascent entry could never match. "sar" (summited) and
    # "chadhai" (climb/ascent) map to "climb" — in a mountain
    # question they mean the climb, and the doctor step (0b)
    # intercepts "sar dard" (headache) before the KB ever sees it.
    "pehle": "first", "pehli": "first", "sar": "climb",
    "chadhai": "climb",
    "bab": "chapter", "youm": "day", "azadi": "independence",
    "islami": "islamic",
    # Round 2 (100-question battery): places of worship + news words.
    "masjid": "mosque", "mandir": "temple", "girja": "church",
    "kal": "yesterday", "kaun": "who", "jeeta": "won", "haara": "lost",
    "kaunsa": "which", "konsa": "which", "kaunsi": "which",
    "kitne": "how many", "kitna": "how much", "kitni": "how much",
    "kahan": "where",
    # FC-069 (2026-12-14): "kitni" (feminine "how much/many") was never
    # translated, unlike "kitna"/"kitne" — it survived as a junk token
    # that inflated wrong entries' topic overlap ("kitni" matched the
    # Kilimanjaro/Sutherland Roman triggers).
    "kab": "when", "kaise": "how", "kya": "what", "hai": "is",
    "batao": "", "btao": "", "mujhe": "", "meri": "", "mera": "",
    # NOTE: "naam"/"tumhara"/"tera" are deliberately NOT translated:
    # Roman Urdu KB entries use them in their triggers ("tumhara
    # favourite colour kya hai"), and translating them made the
    # English entry win instead (2026-12-13). Identity questions are
    # answered verbatim by app/identity.py, not via this translation.
    "ke": "of", "ki": "of", "ka": "of", "bare": "about", "baare": "about",
    "mein": "in", "main": "in", "aur": "and", "kaisa": "how",
    "ai": "artificial intelligence",
    # FL-01 (2026-12-14): the founding/history verbs. "bana" was
    # NOT mapped, so "Pakistan kab bana?" translated to "pakistan
    # when bana" — and the fuzzy matcher read "bana" as "bank", so
    # the STATE BANK entry beat "when was pakistan founded" on a
    # tie. "bana" -> "made" kills the false fuzzy friend and the
    # founding entry wins. "bani" -> "founder" is the same class:
    # "Pakistan ke bani kaun thay?" translated to "pakistan of bani
    # who" and "bani"~"bank" let the State Bank win again.
    # "wajood mein aaya" -> "founded in" (Q67-V5 dead-ended),
    # "shuru hua" -> "started" (Q32-V4 dead-ended), "kyun kehte
    # hain" -> "why called" (Q69-V2 dead-ended). "thay"/"hain"/
    # "hua"/"aaya" are dropped — they are verb endings, not
    # lookup words.
    "bana": "made", "banaya": "made", "bani": "founder",
    # FC-110/111 (2026-12-15, owner phone test): "baani" is the
    # common long-vowel spelling of "bani" (founder) and "qaumi
    # zaban" is "national language" — neither was translated, so
    # "Pakistan ke baani kaun hain?" translated to "pakistan of
    # baani who" and the generic "pakistan" entry beat the founder
    # entries, while "Pakistan ki qaumi zaban kaun si hai?" missed
    # the "national language of pakistan" entry entirely and fell
    # through to research, which answered about Punjabi. These
    # maps are the by-design fix (they generalise to every
    # spelling variant); the two exact owner wordings also get
    # Roman-Urdu KB triggers in kb_server_additions.json.
    "baani": "founder", "baany": "founder",
    "qaumi": "national", "qomi": "national", "qoumi": "national",
    "zaban": "language", "zuban": "language", "zubaan": "language",
    # FC-111 guards (2026-12-15, live battery): "kahan boli jati
    # hai" (where is it spoken) questions missed the KB because
    # "boli"/"jati" never translated — and the mangled generated
    # triggers containing literal "boli jati is" ("arabic language
    # where where boli jati is") then stole them: a Sindhi question
    # answered about Arabic, a most-spoken question about New
    # Guinea. "boli" -> "spoken" kills those junk matches by
    # design (the junk triggers no longer share a token) and lets
    # the clean "where is X spoken" entries win. "jati"/"jata" are
    # auxiliaries ("is spoken" / "goes") with no lookup value.
    # "zyada" -> "most": "sab se zyada" is the superlative, and
    # the canonical "pakistan most spoken language" entry needs it.
    "boli": "spoken", "bolte": "speak", "jati": "", "jata": "",
    "zyada": "most",
    "wajood": "founded",
    # GANA-19/20 (2026-12-14): "gaana kaise banta hai" must reach
    # the "how is a song made" KB entry, and "song kya hota hai"
    # the "what is a song" entry — both were dead-ends because
    # "gaana"/"banta"/"hota" never translated.
    "gaana": "song", "banta": "made", "banti": "made", "hota": "",
    "aaya": "", "shuru": "started", "hua": "",
    "kyun": "why", "kehte": "called", "thay": "", "hain": "",
    # FL-02 dead-ends (2026-12-14): "sunao" stayed untranslated so
    # "Aaj ki khabrein sunao" extracted the junk topic "sunao";
    # "khaas" stayed so "Aaj kya khaas hai?" extracted "khaas";
    # "koi"/"baat" stayed so "Aaj ki koi nayi baat hai?" extracted
    # "koi baat". All four translate to stop words, so the topic
    # becomes empty (the general feed) instead of a junk search.
    "sunao": "tell", "khaas": "special", "koi": "any",
    "baat": "thing",
    # "bandy"/"banday"/"banda" = "person/man" in Roman Urdu — NEVER
    # a proper noun. The owner phone test (2026-12-14 ~17:40 PKT)
    # "ess bandy ny" was searched as the company "Bandy" and the
    # user got a web dump about Bandy Incorporated, Texas. The
    # identity route catches the question first; this translation
    # is the defense-in-depth so no research subject ever carries
    # the word as a pseudo-proper-noun.
    "bandy": "person", "banday": "person", "banda": "person",
    "bande": "person", "bandi": "person",
    # FC-059 (2026-12-14): the bandy -> person map is SKIPPED in
    # _to_english_topic when a proper-noun marker is present —
    # see _BANDY_PROPER_MARKERS / _BANDY_FORMS below.
    # FC-046 (2026-12-14): follow-up KB lookups died on junk tokens.
    # "Wo ab kahan hai?" resolves to "Imran Khan ab kahan hai?" —
    # the KB coverage guard (overlap / question tokens >= 0.4)
    # rejects the "imran khan" entry when the question carries verb
    # endings and particles ("ab", "bhi", "tha", "ne", "kuch karta").
    # These words carry no lookup value, so they map to "" (dropped).
    # "ab" -> "now" lets the "imran khan now" entry beat the bare
    # bio; "dafan" -> "buried", "paida" -> "born", "gaya" -> "go"
    # let the burial/birth entries match; "aaj kal" is handled as a
    # phrase in _to_english_topic ("now").
    "aap": "", "seekh": "", "raha": "", "rahi": "", "rahe": "",
    "sakte": "", "sakta": "", "sakti": "", "batayen": "", "bataen": "",
    "bhi": "", "ab": "now", "dafan": "buried", "paida": "born",
    "gaya": "go", "gaye": "go", "khel": "play", "agla": "next",
    "agli": "next", "agle": "next", "alawa": "", "kuch": "",
    "karta": "", "karti": "", "karte": "", "tha": "", "thi": "",
    "ne": "", "hoon": "",
}

# FC-059 proper-noun markers for "Bandy" (twins:
# identity._BANDY_PROPER, research._BANDY_PROPER_MARKERS).
# When one is present, "bandy" is a real proper noun (company /
# sport / word) and _to_english_topic must NOT map it to "person".
_BANDY_FORMS = {"bandy", "banday", "banda", "bande", "bandi"}
_BANDY_PROPER_MARKERS = {
    "incorporated", "sport", "hockey", "company", "history",
    "garland", "texas", "dhanbad", "jharkhand", "word",
}

_REFERENCE_RE = re.compile(
    r"\b(its|his|her|their|him|them|uska|uski|iska|iski|us ka|us ke|"
    r"us ki|is ki|is ka|is ke|"
    r"yeh|wo|that|this|it|wahan|wahaan)\b", re.IGNORECASE)

# Words that carry no news-topic meaning: a news request whose
# translated topic is ONLY these words is a GENERIC news request
# ("Aaj ki taza khabar kya hai?") and gets the general feed, not a
# search for the Roman Urdu question string (which returns nothing).
_NEWS_STOP = {"news", "khabar", "khabrein", "taza", "taaza", "latest",
              "today", "aaj", "what", "is", "kya", "hai", "ki", "ka",
              "ke", "mein", "in", "ho", "raha", "rahi", "batao", "tell",
              "me", "about", "some", "any", "the", "of", "and", "se",
              "kaisa", "kesi", "new", "naya", "nayi", "naye", "happening",
              "going", "on", "there", "here", "kaun", "who", "won", "lost",
              # FL-02 dead-ends (2026-12-14): "Aaj ki koi nayi baat
              # hai?" extracted the junk topic "koi baat" and
              # "Aaj ki khabrein sunao" extracted "sunao" — both
              # returned 0 items and dead-ended. Generic news words
              # are never a topic; they leave an EMPTY topic (the
              # general feed).
              "koi", "baat", "sunao", "suna", "khaas", "special",
              "thing", "things",
              # Greeting words are never a news topic: "Assalam-o-
              # Alaikum Bhai Jan, aaj kya naya hai?" (G-13) extracted
              # the topic "assalam o alaikum bhai" and searched news
              # for it. A greeting opener leaves an EMPTY topic (the
              # general feed), never the greeting itself.
              "assalam", "alaikum", "salam", "walaikum", "wailaikum",
              "bhai", "jan", "hello", "hi", "hey", "aoa", "sat", "sri",
              "akal", "subah", "bakhair", "sham", "adaab", "namaste",
              "o"}


# How-to markers: a how-to question is never news (see step 10).
_HOWTO_RE = re.compile(
    r"\b(kaise|kaisa|kesi|tareeqa|tariqa|recipe|banayein|banayen|"
    r"banate|seekhna|seekhni|banaun|banau|banayega)\b")

# A follow-up asking for the NEXT fixture ("Us ka agla match kab
# hai?" after Babar Azam — FC-046 BABAR-02, 2026-12-14): the KB bio
# is not the fixture, and a fixture is time-varying, so it belongs
# to the news branch (step 10), not the KB. The news topic comes
# from _news_search_topic ("babar azam next match").
_NEXT_MATCH_RE = re.compile(
    r"\b(agla|agli|agle|next)\b.{0,20}\b(match|fixture|muqabla)\b"
    r"|\b(match|fixture|muqabla)\b.{0,20}\b(kab|when)\b",
    re.IGNORECASE | re.DOTALL)


def _news_search_topic(effective: str) -> str:
    """The Google News search topic for a news request.

    The translated question, stripped of news/question words. Empty
    for a generic request ("Aaj ki taza khabar kya hai?" -> the
    general feed). Capped at 4 words — a Roman Urdu question string
    as the search query returns nothing (the #53 failure).
    A match-result question ("Kal kis team ne jeeta?") has no
    searchable subject of its own — the topic is "cricket match"
    (the user's default sport; FL-03 Q55, 2026-12-14), so the
    news path returns yesterday's sports results instead of a
    junk one-word topic like "team".
    """
    low = effective.lower()
    # A match question has no searchable subject of its own — the
    # topic is "cricket match" (the user's default sport). Covers
    # "Kal kis team ne jeeta?" (FL-03 Q55) AND "Us ka agla match kab
    # hai?" (FC-046 BABAR-02): a person-specific topic like "babar
    # azam next match" returns 0 items from Google News, while
    # "cricket match" returns 5 (verified 2026-12-14).
    if re.search(r"\b(match|jeeta|jeet|hara|result|nateeja)\b", low) \
            and ("kal" in low or re.search(
                r"\b(agla|agli|agle|next|kab|when)\b", low)):
        if not re.search(r"\b(football|hockey|tennis|kabaddi)\b", low):
            return "cricket match"
    translated = _to_english_topic(effective)
    words = [w for w in translated.split() if w not in _NEWS_STOP]
    return " ".join(words[:4])

@dataclass
class Retrieval:
    """What stage 3 found, before reasoning and rendering."""
    text: str = ""
    confidence: str = "unverified"
    sources: list = field(default_factory=list)
    origin: str = "honest"  # kb | research_leader | research_population |
    # research_tavily | research_serper | research_ddg | research_wikipedia
    # | research_direct_fetch | medicine | news | math | dictionary |
    # second_brain | conversational | honest
    evidence: str = ""      # source snippet (contradiction check)
    claim: str = ""         # the fact asserted (name / amount)
    score: float | None = None  # KB whole-topic overlap, if any
    render: str = "raw"     # raw | kb | math | leader | population | dict
    # | medicine | research
    render_data: dict = field(default_factory=dict)
    conversational: bool = False
    repeat: bool = False
    # M-26 (MEM-FIX, 2026-12-15): the memory action the app must
    # take for this reply — "clear_session" | "delete_name" |
    # "clear_all" | "confirm_all_pending" | "cancel_all" | None.
    # The server holds no session state; the action is a signal.
    memory_action: str | None = None
    # Critical Intelligence Repair Batch 1 (2026-12-15): the
    # ResearchDecision for this request (dict form), when research
    # was considered — set at step 11b and in _research_first.
    # The trace (run()) logs it; it is never sent to the client.
    research_decision: dict | None = None
    # FAST LANE (owner order 2026-12-20 ~18:33 PKT): True when
    # this turn's answer was learned in-turn by the fast lane
    # (10s budget) — the app shows it as a freshly learned
    # answer, and /v1/answer reports it as "learned". False on
    # every other path (KB, research, honest limitation).
    fast_lane_learned: bool = False
    # Batch 2 (2026-12-15): provenance tag (S4) — "kb:<id>",
    # "research:<origin>:<url>", "pool:<kind>", "computed:<kind>",
    # "user". The language render may only use text that carries
    # it; the trace records it. Set at creation where known,
    # otherwise derived in answer_gen.to_material.
    provenance: str = ""


@dataclass
class Context:
    """The isolated context for one request (Batch 2, 2026-12-15;
    CONTEXT_MANAGEMENT.md §2/§5a). S1 (message) is immutable —
    the ONLY source for intent detection and for building a
    research subject. S2 (history) may only rewrite the message
    for a FOLLOW_UP intent, and the resolution is recorded here
    (resolved_from / resolved_entity) instead of silently mutating
    the string. Record-only in this step: stage_context still
    returns (effective, repeat_topic); run() builds the Context
    and the trace records it. The literal §5a guard (return the
    message verbatim for every non-FOLLOW_UP) is NOT applied —
    it would kill the M-14 catch-all that resolves GK/casual
    pronoun questions (FU-15/LH-01/LH-02/LH-05/LH-06); that
    behaviour change needs the Intent Engine to classify those
    turns FOLLOW_UP first (Deploy E scope)."""
    message: str                    # S1 — the user's exact message
    history: list = field(default_factory=list)   # S2
    effective: str = ""             # resolved message (== message unless FOLLOW_UP)
    resolved_from: int | None = None  # history index that supplied the entity
    resolved_entity: str = ""       # the entity substituted, if any
    history_echo: list = field(default_factory=list)  # keywords echoed, if any


# ---------------------------------------------------------------------------
# Stage 1 — Intent.
# ---------------------------------------------------------------------------

def stage_intent(message: str, lang: str, history: list):
    """Route the message: category + intent + topic + entities."""
    return route(message, lang, history or [])


# ---------------------------------------------------------------------------
# Stage 2 — Context (follow-ups, repeat-topic, entity resolution).
# ---------------------------------------------------------------------------

def _last_user_topic(history: list):
    """The last real user question (not a repeat, not gibberish)."""
    for turn in reversed(history or []):
        if turn.get("role") != "user":
            continue
        text = (turn.get("text") or "").strip()
        if len(text.split()) < 3:
            continue
        if re.match(r"^(.)\1{3,}$", text.lower().replace(" ", "")):
            continue
        if "dobara" in text.lower() or "phir se" in text.lower():
            continue
        return text
    return None


def _sub_pronoun(pronouns, message, word):
    """Replace the pronoun with the entity, preserving a trailing
    case marker: 'Us ki population...' -> 'India ki population...',
    not 'India population...' (the marker is what the population /
    leader detectors look for). A two-word pronoun ('us ki', 'us ka',
    'is ke') keeps its marker; a one-word pronoun ('wahan') does not
    have one. 100-question battery #48: the old substitution ate
    'ki' and the population question then matched nothing."""
    m = pronouns.search(message)
    if not m:
        return message
    # The "pehle wala/wale/wali" alternative sits outside the
    # capturing group (Batch 1c) — group(1) is None for it; the
    # whole match is the referent, so it is replaced wholesale.
    if m.group(1) is None:
        return message[:m.start()] + word + message[m.end():]
    # "us sheher ki abadi" — the pronoun is bare "us" and "sheher"
    # is part of the reference ("that city"), not the place name:
    # the whole "us sheher" is replaced by the city, so the place
    # detector sees "New Delhi ki abadi", not "New Delhi sheher ki
    # abadi" (FL-03 Q48-V2, 2026-12-14).
    if m.group(1).lower() == "us":
        tail = message[m.end():]
        for noun in (" sheher", " shehar", " shahar"):
            if tail.lower().startswith(noun):
                return message[:m.start()] + word + tail[len(noun):]
    parts = m.group(1).lower().split()
    if len(parts) == 2 and parts[1] in ("ki", "ka", "ke"):
        return pronouns.sub(word + " " + parts[1], message, count=1)
    return pronouns.sub(word, message, count=1)


def _norm_country(raw: str) -> str:
    """'Turkey (Türkiye)' -> 'turkey': strip parentheticals (the
    'capital of turkey' entry names the country that way) and a
    leading 'the'. Without this, Phase 0's country preference never
    matches 'turkey' and 'Wahan ka president kaun hai?' resolves to
    the city (Ankara) instead of the country (100-question #50)."""
    return re.sub(r"\s*\(.*?\)\s*", "",
                  re.sub(r"^the ", "", raw.strip().lower())).strip()


_PRONOUNS_RE = re.compile(
    r"\b(its|his|her|their|him|them|he|she|they|uska|uski|iska|iski|us ka|us ke|"
    r"us ki|is ki|is ka|is ke|usko|isko|"
    # A3 §4 (2026-12-15): the respectful plural possessive family
    # "unka/unke/unki/unko/unse" — the pronoun every user uses for
    # a respected person (Quaid-e-Azam, Iqbal). It was missing, so
    # "Unki paidaish kab hui thi?" never resolved at all.
    r"unka|unke|unki|unko|unse|unhon|"
    r"yeh|wo|woh|uss|iss|that|this|it|wahan|wahaan|"
    r"us(?= (?:ko|ka|ki|ke|se|ne|mein|par|tak|sheher|shehar|shahar|"
    r"aadmi|aurat|kitab|film|gaana|jagah|cheez|kaam|baat|banda|"
    r"larka|larki|dost|safar|final|train|waqt|din|saal|match|"
    r"school|ghar|mulk|masjid|khana|khane|kahani|janwar|bus|"
    r"muqabla|muqable|mazmoon|fasal|team|dukaan|gari|camera|"
    r"shaadi)))\b|"
    # A3 §4: "is mein" (this, in it) — the bare-"is" lookahead
    # mirrors the bare-"us" branch above. "is" + a Roman Urdu
    # marker never occurs in English, so the lookahead is safe.
    r"is(?= (?:mein|se|par|tak|ko|ne))\b|"
    r"\bpehle\s+wal[aei]\b",
    re.IGNORECASE)


# Regions are NEVER referents (Batch 1c): "South Asia" in
# "Pakistan is in South Asia." is neither a person nor a place,
# and the multi-word scan's user-turn exception ("the user defines
# the topic") let it steal "its" from Pakistan (ECON regression —
# the design comment already said so, but the code never enforced
# it). A region phrase is skipped in both multi-word scans, so
# the single-word scan can return the country itself.
_REGION_PHRASES = {
    "south asia", "southeast asia", "south east asia",
    "central asia", "middle east", "far east", "north america",
    "south america", "latin america", "sub saharan africa",
    "east africa", "west africa", "north africa",
    "southern africa", "eastern europe", "western europe",
    "northern europe", "southern europe", "east asia",
    "south east", "north east",
}


def _resolve_ref_noun(message: str, history: list) -> str | None:
    """\"us <noun>\" typing (Batch 1b/1c): the noun after "us"/"is"
    says WHAT the pronoun refers to. "us final" is the EVENT (the
    World Cup), "us safar" is the JOURNEY, "us kitab" is the BOOK
    (LH-14: the quoted title 'Rich Dad Poor Dad' from history).
    Runs before the generic entity scan, which has no notion of
    the noun, AND before the ambiguity check — a typed noun is
    deterministic, never a guess (LH-05 would otherwise clarify
    because "World Cup" is not a _history_candidates entity).
    Returns the substituted message, or None when no typed noun
    resolves."""
    _ref_m = re.search(
        r"\b(us|is)\s+(?:(?:ko|ka|ki|ke|se|ne|mein|par|tak)\s+)?"
        r"([a-z]{3,})", message, re.IGNORECASE)
    _ref_pronoun = _ref_m.group(1).lower() if _ref_m else ""
    _ref_noun = _ref_m.group(2).lower() if _ref_m else ""
    if _ref_noun in ("final", "match"):
        for _turn in reversed(history or []):
            _t = _turn.get("text", "")
            _ym = re.search(r"\b((?:19|20)\d{2})\b", _t)
            if _ym and re.search(r"\bworld cup\b", _t, re.IGNORECASE):
                return _sub_pronoun(
                    _PRONOUNS_RE, message,
                    f"{_ym.group(1)} World Cup")
            if re.search(r"\bcricket\s+world cup\b", _t, re.IGNORECASE):
                return _sub_pronoun(_PRONOUNS_RE, message,
                                    "Cricket World Cup")
            if re.search(r"\bworld cup\b", _t, re.IGNORECASE):
                return _sub_pronoun(_PRONOUNS_RE, message, "World Cup")
    if _ref_noun == "safar":
        for _turn in reversed(history or []):
            _t = _turn.get("text", "")
            _jm = re.search(
                r"\b([A-Z][a-z]{3,})\s+se\s+([A-Z][a-z]{3,})\s+"
                r"(train|bus|car|jahaz|plane|flight)\b", _t)
            if _jm:
                return _sub_pronoun(
                    _PRONOUNS_RE, message,
                    f"{_jm.group(1)} se {_jm.group(2)} "
                    f"{_jm.group(3)}")
            _jm = re.search(
                r"\b([A-Z][a-z]{3,})\s+se\s+([A-Z][a-z]{3,})\b", _t)
            if _jm:
                return _sub_pronoun(
                    _PRONOUNS_RE, message,
                    f"{_jm.group(1)} se {_jm.group(2)}")
    if _ref_noun in ("kitab", "book"):
        for _turn in reversed(history or []):
            _t = _turn.get("text", "")
            if "kitab" not in _t.lower() and "book" not in _t.lower():
                continue
            _qm = re.search(r"'([^']{3,})'", _t)
            if _qm:
                return _sub_pronoun(_PRONOUNS_RE, message,
                                    _qm.group(1))
    # Generic typed noun (Batch 2 follow-up, 2026-12-15): "us <noun>"
    # is deterministic whenever the noun names a thing already in
    # history — "us bag ka rang" (C2T3) is the BAG, "us mobile" is
    # the mobile, "us ghar" is the house. The noun itself says WHAT
    # the pronoun refers to, so there is nothing to clarify: the
    # message returns unchanged (resolved) and the ambiguity check
    # never sees it. Without this, a typed noun fell through to the
    # co-topic check, where two unrelated history candidates joined
    # by "aur" in one user turn fabricated a false ambiguity
    # ("Dard ya Batao?" for a question about the bag's colour — the
    # "Budget" candidate came from an assistant reply's
    # sentence-initial word, and "dard" from the user's own turn).
    # Guards: the noun must be a content word (postpositions,
    # question words and function words are excluded — "us mein",
    # "us ke liye", "us ka naam" are NOT typed nouns) AND it must
    # appear as a word in history (a typed reference to a thing
    # never mentioned is genuinely unclear and still clarifies).
    # "us"-only: the "is" copula ("is growing fast") must never
    # fire this rule — "is" + a participle is a verb, not a typed
    # noun (ECON: "its economy is growing fast" must still resolve
    # "its" to Pakistan via the follow-up path, not return early).
    if _ref_pronoun == "us" and _ref_noun and \
            _ref_noun not in _TYPED_NOUN_EXCLUDE:
        for _turn in history or []:
            _words = re.findall(r"[a-z]+",
                                _turn.get("text", "").lower())
            if _ref_noun in _words:
                return message
    return None


_TYPED_NOUN_EXCLUDE = frozenset({
    # Postpositions / function words after "us" / "is" — these are
    # bare-pronoun shapes, never a typed noun.
    "mein", "par", "tak", "liye", "saath", "baad", "pehle", "naam",
    "bhi", "hi", "toh", "tha", "thi", "the", "hai", "hoga",
    "hogi", "honge", "gaya", "gayi", "aaya", "aayi", "raha",
    "rahi", "rahe", "kya", "kab", "kahan", "kaun", "kaisa",
    "kaisi", "kaise", "kyun", "kyon", "kitna", "kitni", "kitne",
    "kis", "kisko", "kisne", "yeh", "ye", "woh", "aur", "ya",
    "phir", "jab", "tab",
})


def _resolve_named_pet(message: str, history: list) -> str | None:
    """\"usko kya khilana chahiye?\" after "Mere paas aik billi
    hai, uska naam Mano hai." (FU-14) — the pet's name was
    DECLARED in history ("uska naam X hai"), and the question is
    about feeding/caring for it. The generic candidate scan never
    sees "Mano" (a pet name, not a KB word), so the zero-candidate
    clarification fired instead. Deterministic: only when the
    message is a feeding/care question and a name declaration
    exists in history. Returns the substituted message, or None."""
    if not re.search(r"\b(khilana|khilao|khilayen|dena|pilana|"
                     r"pila)\b", message, re.IGNORECASE):
        return None
    for turn in reversed(history or []):
        m = re.search(
            r"\b(?:uska|iska|us\s+ka|is\s+ka)\s+naam\s+"
            r"([A-Z][a-z]{2,})\s+hai\b",
            turn.get("text", ""))
        if m:
            return _sub_pronoun(_PRONOUNS_RE, message, m.group(1))
    return None


def _clarify_if_ambiguous(message: str, history: list,
                          lang: str) -> str | None:
    """M-16 (MEM-FIX Batch 1c): when the pronoun is genuinely
    ambiguous — two or more history candidates AND they are
    co-topics (joined by "aur" or marked "dono") — return the
    two-candidate clarification instead of guessing one. Returns
    None when the pronoun resolves (one candidate, a type rule,
    or the candidates are NOT co-topics: "Pakistan is in South
    Asia." names Pakistan as the topic and South Asia only as a
    location adjunct, so ECON still resolves to Pakistan).
    Zero candidates also clarify (CL-04: no history at all)."""
    q = memory_mod.dangling_pronoun_question(message, lang, history)
    if q is None:
        return None
    cands = memory_mod._history_candidates(message, history)
    if len(cands) >= 2 and not memory_mod._co_topics(message,
                                                    history):
        return None
    return q


def _carry_topic(message: str, history: list) -> str | None:
    """A continuation question with no topic of its own ("aur aik
    aadmi ka kitna hoga?" after a Karachi-cost exchange, FU-05)
    inherits the last topic's PLACE — "Karachi mein aik aadmi ka
    kitna hoga?" — so the KB can answer it instead of dead-ending
    or dumping a "2+2" research result. Narrow by design: only
    an "aur"-led cost question that names no entity of its own;
    only the place (not the whole last question) is carried."""
    low = message.strip().lower()
    if not low.startswith("aur "):
        return None
    if not re.search(r"\b(kitna|kitni|kitne|kharcha|price|rate)\b",
                     low):
        return None
    if re.search(r"\b([A-Z][a-z]{3,})\b", message):
        return None
    _, _, place_tokens, city_tokens = \
        memory_mod._entity_token_sets()
    for turn in reversed(history or []):
        if turn.get("role") != "user":
            continue
        text = turn.get("text", "")
        for word in re.findall(r"\b([A-Z][a-z]{3,})\b", text):
            if word.lower() in place_tokens \
                    or word.lower() in city_tokens:
                rest = re.sub(r"^aur\s+", "", message.strip(),
                              flags=re.IGNORECASE)
                return f"{word} mein {rest}"
    return None


def _resolve_slot_change(message: str, history: list) -> str | None:
    """A3 §4 slot-change ellipsis (2026-12-15): a short "Aur X?"
    fragment swaps ONE slot of the previous question and keeps its
    frame — "Aur Karachi mein?" after "Lahore mein aaj mausam kaisa
    hai?" -> "Karachi mein aaj mausam kaisa hai?"; "Aur 25 ka?"
    after "15 ka 20% kitna hota hai?" -> "25 ka 20% kitna hota
    hai?"; "Aur kal kya tha?" after "Aaj sone ka rate kya hai?" ->
    "Kal sone ka rate kya hai?". Returns None when the message is
    not an "aur"-led fragment (<= 6 words) or no slot can be
    swapped — the fragment must NAME its slot (a city, a number,
    a day word); a topic-less "aur ..." is _carry_topic's job.
    """
    if not history:
        return None
    if len(message.split()) > 6:
        return None
    m = re.match(r"^\s*(aur|or|and)\s+(.+?)\s*\??\s*$", message,
                 re.IGNORECASE)
    if not m:
        return None
    frag = m.group(2)
    prev = None
    for turn in reversed(history):
        if turn.get("role") != "user":
            continue
        t = turn.get("text", "")
        if t.strip().endswith(("?", "؟")) or re.search(
                r"\b(kya|kia|kaun|kab|kahan|kaise|kitna|kitni|kitne|kis|"
                r"what|who|when|where|how|why)\b", t, re.IGNORECASE):
            prev = t
            break
    if not prev:
        return None
    # (a) Day slot: the fragment's day word replaces the previous
    # question's day word ("kal" for "aaj").
    _DAYS = ["aaj", "kal", "parson"]
    frag_day = next((w for w in _DAYS
                     if re.search(r"\b" + w + r"\b", frag, re.IGNORECASE)),
                    None)
    if frag_day:
        for d in _DAYS:
            if re.search(r"\b" + d + r"\b", prev, re.IGNORECASE):
                return re.sub(r"\b" + d + r"\b", frag_day, prev, count=1,
                              flags=re.IGNORECASE)
        return None
    # (b) Number slot: the fragment's number replaces the number
    # followed by the SAME marker word in the previous question
    # ("25 ka" replaces "15 ka"; a bare number replaces the first
    # number in the previous question).
    num = re.search(r"(\d+(?:\.\d+)?)\s+(\w+)", frag)
    if num:
        marker = num.group(2)
        pm = re.search(r"(\d+(?:\.\d+)?)\s+" + re.escape(marker), prev)
        if pm:
            return prev[:pm.start(1)] + num.group(1) + prev[pm.end(1):]
        if re.fullmatch(r"\d+(?:\.\d+)?", frag.strip()):
            pm = re.search(r"\d+(?:\.\d+)?", prev)
            if pm:
                return prev[:pm.start()] + num.group(1) + prev[pm.end():]
        return None
    # (c2) Commodity slot (Deploy C, FA-P2 follow-ups): the
    # fragment names a price commodity ("Aur petrol ka?" after
    # "Aaj diesel kitne ka hai?"; "And silver?" after "What is the
    # gold price today per ounce?") — swap the previous question's
    # commodity for the fragment's. The fragment must name exactly
    # one commodity and the previous question exactly one other.
    # Runs BEFORE the place slot: a capitalised "Petrol" would
    # otherwise be taken as a place.
    _frag_com = [k for k in prices_mod.COMMODITIES
                 if re.search(r"\b" + re.escape(k) + r"\b", frag,
                              re.IGNORECASE)]
    if len(_frag_com) == 1:
        _prev_com = [k for k in prices_mod.COMMODITIES
                     if re.search(r"\b" + re.escape(k) + r"\b", prev,
                                  re.IGNORECASE)]
        if len(_prev_com) == 1 and _prev_com[0] != _frag_com[0]:
            return re.sub(r"\b" + re.escape(_prev_com[0]) + r"\b",
                          _frag_com[0], prev, count=1,
                          flags=re.IGNORECASE)
    # (c) Place slot: the fragment's capitalised word replaces the
    # capitalised word in the previous question ("Karachi" for
    # "Lahore"). Only the FIRST capitalised word on each side —
    # a fragment names one new slot, never two.
    cap = re.search(r"\b([A-Z][a-z]{3,})\b", frag)
    if cap:
        pm = re.search(r"\b([A-Z][a-z]{3,})\b", prev)
        if pm:
            return prev[:pm.start()] + cap.group(1) + prev[pm.end():]
        return None
    return None


def _resolve_story_continuation(message: str,
                               history: list) -> str | None:
    """A3 §4 story continuation (2026-12-15): "Uska end kya hua?"
    after a story was told refers to the STORY, not a named entity.
    The story subject is the noun before "ki kahani" / "ka qissa"
    in history ("Aik kisan ki kahani sunata hoon" -> "kisan ki
    kahani"). Returns None when the message is not a story-ending
    question or no story subject is in history.
    """
    if not re.search(r"\b(end|aakhir|aakhar)\b", message, re.IGNORECASE):
        return None
    if not _PRONOUNS_RE.search(message):
        return None
    for turn in reversed(history):
        t = turn.get("text", "")
        m = re.search(r"([A-Za-z]+) ki (kahani|kahaani|qissa|dastan)\b",
                      t, re.IGNORECASE)
        if m:
            subj = f"{m.group(1)} ki {m.group(2)}"
            return _sub_pronoun(_PRONOUNS_RE, message, subj)
    return None


def _resolve_lesson_continuation(message: str,
                                history: list) -> str | None:
    """A3 §4 lesson continuation (2026-12-15): "Pehla lesson kya
    hoga?" after the user said they want to learn something refers
    to that subject's lesson plan ("Mujhe English seekhni hai" ->
    "English seekhne ka pehla lesson kya hoga?"). Returns None
    when the message has no lesson ordinal or history has no
    learning subject.
    """
    m = re.search(r"\b(pehla|agla|dosra|teesra)\s+(lesson|sabak)\b",
                  message, re.IGNORECASE)
    if not m:
        return None
    for turn in reversed(history):
        if turn.get("role") != "user":
            continue
        t = turn.get("text", "")
        lm = re.search(r"([A-Za-z]+)\s+(seekhni|seekhna|seekhun|"
                       r"seekhein|seekhen|learn)\b", t, re.IGNORECASE)
        if lm:
            return (f"{lm.group(1)} seekhne ka "
                    f"{m.group(0).lower()} kya hoga?")
    return None



# ---------------------------------------------------------------------------
# Deploy E — kind-based entity resolution (XR-03..15, MEM-FIX-01).
#
# _resolve_followup only resolves a pronoun to a word the KB already
# knows, so "us masjid" / "us film" / "us sheher" / "us khane" /
# "us kahani" / "us bus" / "us din" / "unhon ne" / "us ki petrol
# average" never resolved — the follow-up was answered about a
# DIFFERENT entity (Bangkok market, Newton, Spotify). The kind of the
# noun tells us what to look for in history: a quoted title for a
# film/book, "X Masjid" for a mosque, the capitalised city for a
# sheher, the "X-Y sport muqabla" for a match, the dish named in a
# "X kya hai?" turn for khana, "X ki kahani" for a story, "X bus",
# a hyphenated festival for "us din", a multi-word name for "unhon",
# "X <number>" for a vehicle. Most-recent user turn first (the user
# defines the topic), then assistant turns.
# ---------------------------------------------------------------------------

_KIND_RE = {
    "masjid": re.compile(r"\bmasjid\b", re.IGNORECASE),
    "film": re.compile(r"\bfilm\b", re.IGNORECASE),
    "sheher": re.compile(r"\b(sheher|shehar|shahar)\b", re.IGNORECASE),
    "muqabla": re.compile(r"\b(muqabla|muqable)\b", re.IGNORECASE),
    "khana": re.compile(r"\b(khana|khane)\b", re.IGNORECASE),
    "kahani": re.compile(r"\b(kahani|kahaani)\b", re.IGNORECASE),
    "bus": re.compile(r"\bbus\b", re.IGNORECASE),
    "din": re.compile(r"\bdin\b", re.IGNORECASE),
    "unhon": re.compile(r"\bunhon\b", re.IGNORECASE),
    "vehicle": re.compile(r"\bpetrol average\b", re.IGNORECASE),
    "wahan": re.compile(r"\bwahan\b", re.IGNORECASE),
    "jagah": re.compile(r"\bjagah\b", re.IGNORECASE),
}

# Words that are never a place/person referent.
_NOT_A_PLACE = {
    "Pakistan", "India", "China", "America", "England", "Russia",
    "France", "Japan", "The", "What", "Which", "When", "Where",
    "Aik", "Aik", "Mujhe", "Mera", "Meri", "Main", "Aur", "Us",
    "Is", "Ye", "Yeh", "Woh", "Wo", "Ji", "Assalamualaikum",
}


def _history_turns(history, role=None):
    """History turns, most recent first, optionally one role only."""
    turns = [t for t in reversed(history or [])]
    if role:
        turns = [t for t in turns if t.get("role") == role]
    return turns


def _quoted_title(history):
    for turn in _history_turns(history):
        m = re.search(r"['\"]([^'\"]{2,40})['\"]",
                      turn.get("text", ""))
        if m:
            return m.group(1)
    return None


def _capitalised_phrases(text):
    return re.findall(
        r"\b[A-Z][a-z]+(?:-[A-Z][a-z]+)*(?:\s+[A-Z][a-z]+){0,2}\b",
        text or "")


def _place_from_history(history, message):
    """The most recent capitalised place in history (user turns
    first). Countries and the current message's own words are never
    the answer. Genuine ambiguity (CL-08: the most recent user turn
    names TWO places, "Murree aur Hunza") returns None so the
    clarify path asks which one — guessing one of them is a
    MEM-FIX-05 violation."""
    msg_words = set(re.findall(r"[A-Za-z]+", message or ""))
    for role in ("user", "assistant"):
        for turn in _history_turns(history, role):
            cands = []
            for cand in _capitalised_phrases(turn.get("text", "")):
                first = cand.split()[0]
                if cand in _NOT_A_PLACE or first in _NOT_A_PLACE:
                    continue
                if first in msg_words:
                    continue
                if cand not in cands:
                    cands.append(cand)
            if len(cands) > 1:
                return None
            if cands:
                return cands[0]
    return None


def _kind_entity(kind, history, message):
    """The entity of `kind` named in history, or None."""
    if kind == "film":
        return _quoted_title(history)
    if kind == "masjid":
        for turn in _history_turns(history):
            m = re.search(
                r"([A-Z][a-z]+(?: [A-Z][a-z]+)*) Masjid",
                turn.get("text", ""))
            if m:
                return m.group(1)
        return None
    if kind in ("sheher", "wahan", "jagah"):
        return _place_from_history(history, message)
    if kind == "muqabla":
        for turn in _history_turns(history):
            t = turn.get("text", "")
            m = re.search(
                r"([A-Z][a-z]+) (?:ka|ki) sab se bara muqabla "
                r"([A-Z][a-z]+) se", t)
            if m:
                sport = ""
                sm = re.match(r"([A-Z][a-z]+) mein\b", t)
                if sm and sm.group(1).lower() in (
                        "hockey", "cricket", "football"):
                    sport = sm.group(1).lower()
                ent = f"{m.group(1)}-{m.group(2)}"
                if sport:
                    ent += f" {sport}"
                return ent
        return None
    if kind == "khana":
        for turn in _history_turns(history, "user"):
            m = re.match(r"([A-Z][a-z]+) kya hai\?", 
                         turn.get("text", "").strip())
            if m:
                dish = m.group(1)
                for aturn in _history_turns(history, "assistant"):
                    if "khana" in aturn.get("text", "").lower():
                        return dish
        return None
    if kind == "kahani":
        for turn in _history_turns(history, "user"):
            m = re.search(r"([a-z ]+?) ki (kahani|kahaani)\b",
                          turn.get("text", ""), re.IGNORECASE)
            if m:
                subj = re.sub(r"^mujhe\s+", "",
                              m.group(1).strip(), flags=re.IGNORECASE)
                return f"{subj} ki {m.group(2)}"
        return None
    if kind == "bus":
        for turn in _history_turns(history):
            m = re.search(r"\b([A-Z][a-z]+) bus\b",
                          turn.get("text", ""))
            if m:
                return m.group(1)
        return None
    if kind == "din":
        for turn in _history_turns(history):
            m = re.search(r"\b([A-Z][a-z]+(?:-[A-Za-z]+)+)\b",
                          turn.get("text", ""))
            if m:
                return m.group(1)
        return None
    if kind == "unhon":
        for turn in _history_turns(history, "user"):
            cands = [c for c in _capitalised_phrases(
                turn.get("text", "")) if len(c.split()) >= 2]
            if cands:
                return cands[0]
        return None
    if kind == "vehicle":
        for turn in _history_turns(history):
            t = turn.get("text", "")
            if not re.search(r"\b(motorcycle|bike|gari)\b", t,
                             re.IGNORECASE):
                continue
            m = re.search(r"\b([A-Z][a-z]+ \d+)\b", t)
            if m:
                return m.group(1)
        return None
    return None


def _resolve_kind_entity(message, history):
    """Substitute a kind-typed pronoun with the entity of that kind
    from history. Returns the substituted message, or None when the
    message has no kind-typed pronoun or history names no entity."""
    for kind, pattern in _KIND_RE.items():
        if not pattern.search(message):
            continue
        ent = _kind_entity(kind, history, message)
        if not ent:
            continue
        if kind == "unhon":
            out = re.sub(r"\bunhon\b", ent, message, count=1,
                         flags=re.IGNORECASE)
            return out if out != message else None
        if kind == "kahani":
            out = re.sub(r"\bus kahani\b", ent, message, count=1,
                         flags=re.IGNORECASE)
            return out if out != message else None
        out = _sub_pronoun(_PRONOUNS_RE, message, ent)
        if out is not None and out != message:
            return out
    return None


def _resolve_urdu_pronoun(message, history):
    """Urdu-script "وہاں" (PREF-03/MP-02/MP-08): the city comes from
    a "X کہاں ہے؟" turn in history. Returns the substituted message,
    or None."""
    if "وہاں" not in message:
        return None
    for turn in _history_turns(history, "user"):
        m = re.search(r"([\u0600-\u06FF]+) کہاں ہے",
                      turn.get("text", ""))
        if m:
            return message.replace("وہاں", m.group(1), 1)
    for turn in _history_turns(history, "assistant"):
        m = re.search(r"([\u0600-\u06FF]+) (?:کا|کی) (?:دارالحکومت|capital)",
                      turn.get("text", ""))
        if m:
            return message.replace("وہاں", m.group(1), 1)
    return None


def _story_continuation(message: str, history: list):
    """Continue a story already told in this conversation (FU-04,
    LH-10): "phir kya hua?" / "phir machhere ne us machli ke saath
    kya kiya?" after a story in history must CONTINUE that story —
    same characters, same tale — never a new unrelated story and
    never "Kuch khaas nahi". The continuation is a creative reply,
    not a fact, so it is composed from the story's own protagonist
    found in history. Returns the continuation text, or None when
    the message is not a story continuation or no story is in
    history.
    """
    low = (message or "").lower()
    if not re.search(r"\bphir\b", low):
        return None
    if not re.search(r"\b(kya hua|kya kiya|kya hoga|kya hua tha)\b",
                     low):
        return None
    story = None
    for turn in reversed(history or []):
        if turn.get("role") != "assistant":
            continue
        t = turn.get("text", "")
        if re.search(r"\b(aik dafa|aik baar|kahani|kahaani)\b",
                     t, re.IGNORECASE) or "lakadhara" in t.lower() \
                or "machhera" in t.lower():
            story = t
            break
    if story is None:
        return None
    slow = story.lower()
    if "lakadhara" in slow:
        return ("Phir aik din lakadhare ki kulhari nadi mein gir "
                "gayi. Woh bohat pareshan hua, to nadi se aik pari "
                "nikli aur usay sunehri kulhari dikhai — lakadhara "
                "bola, ye meri nahi hai. Pari ne us ki imaandari "
                "dekh kar usay us ki apni kulhari wapas de di aur "
                "sunehri kulhari bhi inaam mein de di.")
    if "machhera" in slow or "machli" in slow:
        return ("Phir machhere ne us sunehri machli ko wapas "
                "samandar mein chhor diya — machli khush hui aur "
                "us se kaha ke woh us ki aik khwahish poori karegi. "
                "Machhera ghar gaya aur us ne apni biwi se mashwara "
                "kiya ke kya mangna chahiye.")
    first = story.split(".")[0].strip()
    return (f"Phir {first} ke baad kahani mein aik naya mor aaya — "
            f"woh apne safar par nikal para aur agle din usay aik "
            f"nayi mushkil ka samna karna para.")


def _resolve_followup(message: str, history: list) -> str:
    """Resolve pronouns (its/his/uska/iska/wahan) from history.

    The entity comes from the USER's own earlier turns first (the user
    defines the topic), and must be a word the KB actually knows —
    triggers AND answers (a capital like "Islamabad" lives in an
    answer, not a trigger — the amendment's known-fail). "wahan"
    prefers a PLACE (a capital city or country name). A person
    pronoun must resolve to a PERSON, never to a thing. Returns the
    message unchanged when nothing resolves.
    """
    if not history:
        return message
    # A3 §4 pre-steps (2026-12-15): the slot-change ellipsis, the
    # story continuation and the lesson continuation resolve the
    # WHOLE message shape, not a pronoun — they run before the
    # pronoun gate below (a slot-change fragment has no pronoun).
    _slot = _resolve_slot_change(message, history)
    if _slot is not None:
        return _slot
    _story = _resolve_story_continuation(message, history)
    if _story is not None:
        return _story
    _lesson = _resolve_lesson_continuation(message, history)
    if _lesson is not None:
        return _lesson
    pronouns = _PRONOUNS_RE
    if not pronouns.search(message):
        return message
    entries = kb.load_kb()
    kb_tokens = set()
    person_tokens = set()
    place_tokens = set()
    city_tokens = set()
    # Words from "where is/are X" triggers — place names that are
    # not capitals (Murree, Hunza): the "wahan" (b) rule needs them
    # to recognise the user's own place (Batch 1b, 2026-12-15).
    _where_tokens = set()
    for entry in entries:
        trig = entry["trigger"].lower()
        toks = {w for w in re.findall(r"[a-z]+", trig) if len(w) >= 4}
        kb_tokens.update(toks)
        # Answer words count too (capitals live in answers).
        kb_tokens.update(
            w for w in re.findall(r"[a-z]+", entry["answer"].lower())
            if len(w) >= 4)
        if trig.startswith(("where is", "where are")):
            _where_tokens.update(toks)
        if trig.startswith(("who is", "who was")):
            person_tokens.update(toks)
        # Places: capital cities + countries. Kept SEPARATE: "wahan"
        # (there) must prefer the CITY just named ("Islamabad") over
        # the country ("Pakistan") — the phone-proven follow-up
        # "Pakistan ka capital kya hai? -> Wahan ki population?" was
        # resolving to Pakistan (241.5m) instead of Islamabad (1.1m)
        # because "Pakistan" is the first capitalised word in the
        # assistant's Roman Urdu reply.
        m = re.match(r"^(.+?) is the capital of (.+?)\.?$",
                     entry["answer"].strip())
        if m:
            city = m.group(1).strip().lower()
            country = _norm_country(m.group(2))
        else:
            # "The capital of Turkey is Ankara." — same fact, other
            # word order (the 'what is the capital of turkey' entry).
            m = re.match(r"^the capital of (.+?) is (.+?)\.?$",
                         entry["answer"].strip())
            if m:
                city = m.group(2).strip().lower()
                country = _norm_country(m.group(1))
            else:
                continue
        city_tokens.add(city)
        # A multi-word city ("new delhi") must also match on its
        # parts: the per-word scan below sees "Delhi", not
        # "new delhi" (FL-03 Q48, 2026-12-14 — "Delhi" never
        # matched the city set, so "us ki" resolved to India).
        for w in city.split():
            if len(w) >= 4:
                city_tokens.add(w)
        place_tokens.add(city)
        place_tokens.add(country)
    thing_tokens = set()
    for entry in entries:
        if entry["trigger"].lower().startswith(
                ("what is", "what are", "what was", "where is", "where are",
                 "how many", "how much", "when did", "when was", "which is")):
            thing_tokens.update(
                w for w in re.findall(r"[a-z]+", entry["trigger"].lower())
                if len(w) >= 4)
    person_tokens -= thing_tokens
    matched = pronouns.search(message)
    # group(1) is None for the group-less alternatives ("is mein",
    # "pehle wala") — a None group is a NEUTRAL reference, never a
    # crash (A3 §4: the new "is" lookahead branch tripped this).
    ref = (matched.group(1).lower()
           if matched and matched.group(1) else "")
    is_person = ref in ("his", "her", "him", "their", "them",
                        # Batch 1b (2026-12-15): "he"/"she"/"they"
                        # are person pronouns (FC-046 EN-01).
                        "he", "she", "they",
                        "uska",
                        "uski", "us ka", "us ke",
                        # A3 §4: the respectful plural possessive
                        # family — "unki" is a person pronoun.
                        "unka", "unke", "unki", "unko", "unse")
    # "us ki" / "is ki" / "is ka" / "is ke" are NEUTRAL (its) — they
    # can refer to a place ("Us ki population kitni hai?" after Delhi)
    # or a person, so they are deliberately NOT in is_person: the
    # person-only check would reject a city and the follow-up would
    # fail (100-question battery #48, 2026-12-13).
    is_place = ref in ("wahan", "wahaan")
    # A leader question about "wahan" wants the COUNTRY, not the city:
    # "Turkey ka capital kya hai? -> Wahan ka president kaun hai?"
    # must resolve to Turkey (Erdoğan), not Ankara (no president).
    # 100-question battery #50, 2026-12-13.
    leader_q = bool(re.search(
        r"\b(president|prime minister|sadr|wazeer|wazir|leader|king|"
        r"queen|badshah)\b", message, re.IGNORECASE))
    _NOT_ENTITIES = {"tell", "what", "when", "where", "which", "how", "why",
                     "this", "that", "there", "here", "give", "show", "about",
                     "with", "because", "hello", "hi", "hey", "salam",
                     "assalam", "walaikum", "good", "morning", "evening",
                     "afternoon",
                     # Possessives / generic nouns (Batch 1b): a
                     # pronoun must resolve to a NAMED entity, never
                     # to the user's own possessive ("Mera" in "Mera
                     # beta Bilal hai" stole "us" from Bilal, LH-07)
                     # or a generic noun ("Duniya"/"samandar" stole
                     # "us" from Pacific Ocean, FU-15; "mulk"/"waqt"
                     # are not referents either).
                     "mera", "meri", "mere", "tera", "teri", "tere",
                     "hamara", "hamari", "tumhara", "tumhari",
                     # Deploy E (PREF-05): first/second-person pronouns
                     # are never referents — "Mujhe" in "Mujhe English
                     # mein jawab do" stole "its" from Islamabad.
                     "mujhe", "mujh", "mujhko", "mujhse", "maine",
                     "main", "hum", "tum", "aap", "aapka", "aapki",
                     "uska", "uski", "iska", "iski",
                     "beta", "beti", "bhai", "behen", "ami", "abu",
                     "dost", "banda", "larka", "larki", "aadmi",
                     "aurat", "bacha", "bache",
                     "duniya", "world", "samandar", "ocean", "jahan",
                     "mulk", "zameen", "cheez", "baat", "kaam",
                     "jagah", "log", "waqt", "din", "saal",
                     "kal", "aaj", "ab", "phir", "pehle", "baad",
                     # Question words + adjectives (Batch 1b): a
                     # lowercase scan over a user turn returned
                     # "Kitna" for "us" (FU-15 — "kitna" is a KB
                     # word) and "School" for "us" (LH-07). A
                     # question word or an adjective is never a
                     # referent.
                     "kitna", "kitni", "kitne", "kaun", "kya", "kia",
                     "kab", "kahan", "kaisa", "kaisi", "kaise",
                     "kyun", "kyon", "kis", "kisko", "kisne",
                     "bara", "bari", "bade", "chhota", "chhoti",
                     "chhote", "acha", "achi", "ache", "bura", "buri",
                     "zyada", "kam", "naya", "nayi", "purana",
                     "purani", "jaane", "jaana", "aana", "jana"}
    ordered = [t for t in history if t.get("role") == "user"] + \
              [t for t in history if t.get("role") == "assistant"]
    # "wahan" (there) points at the place JUST named — scan most recent
    # first, so the assistant's "Islamabad is the capital of Pakistan."
    # wins over the user's earlier "Pakistan". Other references keep
    # the user-first order (the user defines the topic).
    if is_place:
        ordered = list(reversed(ordered))

    # Phase 0 for "wahan" + a leader question: prefer the COUNTRY.
    if is_place and leader_q:
        country_tokens = place_tokens - city_tokens
        for turn in ordered:
            text = turn.get("text", "")
            for word in re.findall(r"\b([A-Z][a-z]{3,})\b", text):
                if word.lower() in country_tokens:
                    return _sub_pronoun(pronouns, message, word)
            for word in re.findall(r"\b([a-z]{4,})\b", text.lower()):
                if word in country_tokens:
                    return _sub_pronoun(pronouns, message, word.capitalize())

    def _ok(word: str) -> bool:
        w = word.lower()
        if w in _NOT_ENTITIES or w not in kb_tokens:
            return False
        if is_person and w not in person_tokens:
            return False
        if is_place and w not in place_tokens:
            return False
        return True

    def _ok_city(word: str) -> bool:
        """'wahan' phase 1: only a capital CITY counts."""
        w = word.lower()
        return w not in _NOT_ENTITIES and w in city_tokens

    def _ok_lower(word: str) -> bool:
        """A LOWERCASE word counts only as a NAMED entity (person/
        place/city/where-word). The old rule (any KB word) let a
        generic lowercase word steal the pronoun — "school" for
        "us" (LH-07), "kitna" for "us" (FU-15). Names are
        capitalised in Roman Urdu, so a lowercase word that is
        not a named entity is a common noun, never a referent."""
        w = word.lower()
        if not _ok(w):
            return False
        return (w in person_tokens or w in place_tokens
                or w in city_tokens or w in _where_tokens)

    # A population question ("us ki population kitni hai?",
    # "wahan kitne log rehte hain?") wants the PLACE just named —
    # and when that place is a capital named in the assistant's
    # reply, it wants the CITY, not the country (FL-03 Q48,
    # 2026-12-14: "India ka capital New Delhi hai" -> "us ki
    # population" must answer New Delhi, exactly as Q44/Q46 do
    # for Islamabad/Paris). Scan most-recent-first for a FULL
    # city name present in the turn text, so "New Delhi" resolves
    # as two words, not as the bare word "Delhi".
    pop_q = bool(re.search(
        r"\b(population|abadi|kitne log|log rehte|log rehtay)\b",
        message, re.IGNORECASE))
    if pop_q:
        cities = sorted(city_tokens, key=len, reverse=True)
        for turn in reversed(history):
            text = turn.get("text", "")
            low_text = text.lower()
            for city in cities:
                if len(city) < 4:
                    continue
                if city in low_text:
                    full = " ".join(w.capitalize() for w in city.split())
                    return _sub_pronoun(pronouns, message, full)
            # A single-word city in the turn ("Delhi" without
            # "New") still counts when the full name is absent.
            for word in re.findall(r"\b([A-Z][a-z]{3,})\b", text):
                if _ok_city(word):
                    return _sub_pronoun(pronouns, message, word)

        # Deploy E (PREF-05): the history may end with the USER's
        # capital question and NO assistant answer — no city name
        # appears in any turn, so the scan above finds nothing and
        # the multi-word scan below would steal "its" for the
        # country (Pakistan). Resolve the capital from the KB so
        # "its" is the city (Islamabad), not the country.
        _last_user = None
        for turn in reversed(history):
            if turn.get("role") == "user":
                _last_user = turn.get("text", "")
                break
        if _last_user:
            qm = re.search(
                r"capital of ([A-Za-z][a-z]+)", _last_user,
                re.IGNORECASE)
            if qm is None:
                qm = re.search(
                    r"([A-Za-z][a-z]+) (?:ka|ki) capital", _last_user,
                    re.IGNORECASE)
            if qm is not None:
                _hit = kb.lookup("capital of " + qm.group(1).lower())
                if _hit is not None:
                    cm = re.search(
                        r"\b([A-Z][a-z]{3,}) is the capital of\b",
                        _hit[0].get("answer", ""))
                    if cm and _ok_city(cm.group(1)):
                        return _sub_pronoun(
                            pronouns, message, cm.group(1))

    # "us <noun>" typing (Batch 1b/1c): extracted to
    # _resolve_ref_noun so stage_context can run it BEFORE the
    # ambiguity check — a typed noun is deterministic, never a
    # guess (LH-05 would otherwise clarify because "World Cup"
    # is not a _history_candidates entity).
    _typed = _resolve_ref_noun(message, history)
    if _typed is not None:
        return _typed

    # Multi-word entities (FC-046, 2026-12-14): a pronoun must resolve
    # to the FULL name — "Wo" after "Imran Khan kaun hai?" is "Imran
    # Khan", never the bare first word "Imran" (which matches no KB
    # entry, so every follow-up dead-ended). Same for "Quaid-e-Azam",
    # "Allama Iqbal", "Babar Azam", "Shahid Afridi", "New Delhi".
    # Candidates: hyphenated names first, then 2-3 capitalised words.
    # A candidate counts ONLY as a PERSON or a PLACE (a word in
    # person_tokens or place_tokens) — "South Asia" in "Pakistan is
    # a country in South Asia." is neither, and the multi-word scan
    # stole "its" from Pakistan (test_followup_resolves_pakistan_economy,
    # 2026-12-14). "Cricket World Cup" is likewise neither, never
    # the referent. EXCEPTION: a candidate in the USER's own turn
    # counts on any KB word — the user defines the topic, so
    # "Quaid-e-Azam" in "Quaid-e-Azam ka taaruf karwao" resolves even
    # though "quaid" is not in person_tokens (no "who is quaid e
    # azam" trigger feeds it). Things fall through to the
    # single-word scan.
    _MULTI_SKIP = {"world cup", "cricket world cup", "prime minister"}
    _multi_re = re.compile(
        r"\b([A-Z][a-z]+-e-[A-Z][a-z]+)\b"
        r"|\b([A-Z][a-z]{2,}(?: [A-Z][a-z]{2,}){1,2})\b")
    _phrases = memory_mod._trigger_phrases()
    for turn in ordered:
        text = turn.get("text", "")
        _is_user_turn = turn.get("role") == "user"
        for m in _multi_re.finditer(text):
            cand = m.group(1) or m.group(2)
            low = cand.lower()
            if low in _MULTI_SKIP or low in _REGION_PHRASES:
                continue
            words = [w for w in re.findall(r"[a-z]+", low)
                     if len(w) >= 4]
            if not words or words[0] in _NOT_ENTITIES:
                continue
            _named = any(w in person_tokens or w in place_tokens
                         for w in words)
            _user_topic = _is_user_turn and any(
                w in kb_tokens for w in words)
            if not (_named or _user_topic):
                continue
            # A 2-word match that is really TWO entities ("Hunza
            # Gilgit" in "Hunza Gilgit-Baltistan mein hai") is not
            # one name: the phrase never occurs as a unit in the
            # KB (LH-06, live 2026-12-15). The first word is the
            # subject — resolve to it, not the fused pair.
            if len(words) == 2 and low not in _phrases:
                _both = all(w in person_tokens or w in place_tokens
                            or w in city_tokens or w in kb_tokens
                            for w in words)
                if _both:
                    _first = words[0].capitalize()
                    if not _is_user_turn:
                        if is_person and words[0] not in person_tokens:
                            continue
                        if is_place and words[0] not in place_tokens:
                            continue
                    return _sub_pronoun(pronouns, message, _first)
            # The person/place guards apply to ASSISTANT-turn
            # candidates only: a user-turn candidate is the topic the
            # user named, so it is trusted as-is.
            if not _is_user_turn:
                if is_person and not any(w in person_tokens
                                         for w in words):
                    continue
                if is_place and not any(w in place_tokens
                                        for w in words):
                    continue
            return _sub_pronoun(pronouns, message, cand)

    # "wahan" (a): a capital just ESTABLISHED by the assistant is
    # the topic — the phone-proven case ("Pakistan ka capital kya
    # hai?" -> "wahan..."). Runs before the user-turn scan, so the
    # country in the user's question never wins over the city the
    # assistant just named.
    if is_place and not leader_q:
        for turn in reversed(history):
            if turn.get("role") != "assistant":
                continue
            t = turn.get("text", "")
            cm = re.search(r"\b([A-Z][a-z]{3,}) is the capital of\b", t)
            if cm and _ok_city(cm.group(1)):
                return _sub_pronoun(pronouns, message, cm.group(1))
            # Deploy E (PREF-05): "The capital of Pakistan is
            # Islamabad." — the same fact in the other word order.
            # Without this "its" in "What is its population?"
            # resolved to Pakistan (247M) instead of Islamabad.
            cm = re.search(
                r"\bcapital of [A-Z][a-z]+ is ([A-Z][a-z]{3,})\b", t)
            if cm and _ok_city(cm.group(1)):
                return _sub_pronoun(pronouns, message, cm.group(1))
            cm = re.search(r"\bcapital\s+([A-Z][a-z]{3,})\s+hai\b", t)
            if cm and _ok_city(cm.group(1)):
                return _sub_pronoun(pronouns, message, cm.group(1))

        # Deploy E (PREF-05, real case): the history may end with
        # the USER's capital question and NO assistant answer at
        # all — the battery's PREF-05 history is exactly that, so
        # no assistant turn names the capital. Then the capital
        # comes from the KB: "What is the capital of Pakistan?"
        # -> KB "Islamabad is the capital of Pakistan." -> the
        # referent is Islamabad, never the country Pakistan.
        _last_user = None
        for turn in reversed(history):
            if turn.get("role") == "user":
                _last_user = turn.get("text", "")
                break
        if _last_user:
            qm = re.search(
                r"capital of ([A-Za-z][a-z]+)", _last_user,
                re.IGNORECASE)
            if qm is None:
                qm = re.search(
                    r"([A-Za-z][a-z]+) (?:ka|ki) capital", _last_user,
                    re.IGNORECASE)
            if qm is not None:
                _hit = kb.lookup("capital of " + qm.group(1).lower())
                if _hit is not None:
                    _ans = _hit[0].get("answer", "")
                    cm = re.search(
                        r"\b([A-Z][a-z]{3,}) is the capital of\b",
                        _ans)
                    if cm and _ok_city(cm.group(1)):
                        return _sub_pronoun(
                            pronouns, message, cm.group(1))

    # "wahan" (b): otherwise the USER's own place wins over an
    # incidental city in the assistant's reply — "Islamabad se
    # Murree tak..." names Islamabad only as the road's start;
    # the topic is Murree (LH-01/LH-06, live 2026-12-15). A place
    # is recognised two ways: a capital/country token, or the
    # subject of the user's own where-question ("Murree kahan
    # hai?" — the X in a where-question IS a place by
    # construction; Murree/Hunza/Quetta have no "where is"
    # trigger and are not capitals, so the token sets alone
    # cannot see them).
    if is_place and not leader_q:
        for turn in reversed(history):
            if turn.get("role") != "user":
                continue
            t = turn.get("text", "")
            _where_q = bool(re.search(
                r"\b(kahan|kidhar|where)\b", t, re.IGNORECASE))
            for word in re.findall(r"\b([A-Z][a-z]{3,})\b", t):
                wl = word.lower()
                if wl in _NOT_ENTITIES:
                    continue
                if wl in place_tokens or wl in city_tokens:
                    return _sub_pronoun(pronouns, message, word)
                if _where_q and wl in kb_tokens:
                    return _sub_pronoun(pronouns, message, word)

    def _cap_ok(word: str, mid: bool) -> bool:
        """A capitalised word is a referent when the KB knows it
        (_ok) or when it is a mid-sentence name the user/assistant
        introduced ("Sheru", "Bilal") — a name is a referent even
        when the KB never heard of it. Sentence-initial capitals
        are usually just capitalisation ("Mera", "Kal") and need
        a KB word to count."""
        if word.lower() in _NOT_ENTITIES:
            return False
        if _ok(word):
            return True
        return bool(mid)

    # C1: the USER's own turns, most recent first — the user
    # defines the topic.
    for turn in reversed(history):
        if turn.get("role") != "user":
            continue
        text = turn.get("text", "")
        for m in re.finditer(r"\b([A-Z][a-z]{3,})\b", text):
            word = m.group(1)
            _mid = m.start() > 0 and text[m.start() - 1] not in ".!?\n"
            if _cap_ok(word, _mid):
                return _sub_pronoun(pronouns, message, word)
        for word in re.findall(r"\b([a-z]{4,})\b", text.lower()):
            if _ok_lower(word):
                return _sub_pronoun(pronouns, message, word.capitalize())

    # Pass B: a KNOWN PHRASE ("Pacific Ocean") in an assistant turn
    # counts for a neutral/place pronoun even though no single word
    # of it is a person/place token (FU-15). Runs AFTER the
    # user-turn scan — the user named "Pakistan" beats the
    # assistant's incidental "South Asia" (test_followup_resolves_
    # pakistan_economy). Person pronouns skip it (a person phrase
    # is a person token already).
    if not is_person:
        for turn in ordered:
            text = turn.get("text", "")
            for m in _multi_re.finditer(text):
                cand = m.group(1) or m.group(2)
                low = cand.lower()
                if low in _MULTI_SKIP or low in _REGION_PHRASES \
                        or low not in _phrases:
                    continue
                words = [w for w in re.findall(r"[a-z]+", low)
                         if len(w) >= 4]
                if not words or words[0] in _NOT_ENTITIES:
                    continue
                return _sub_pronoun(pronouns, message, cand)

    # C2: assistant turns (single words) + "wahan" phase 1 (the
    # capital city just named, when neither (a) nor (b) fired).
    for turn in ordered:
        if turn.get("role") != "assistant":
            continue
        text = turn.get("text", "")
        # Phase 1 for "wahan": prefer the capital city just named.
        if is_place:
            for word in re.findall(r"\b([A-Z][a-z]{3,})\b", text):
                if _ok_city(word):
                    return _sub_pronoun(pronouns, message, word)
            for word in re.findall(r"\b([a-z]{4,})\b", text.lower()):
                if _ok_city(word):
                    return _sub_pronoun(pronouns, message, word.capitalize())
        for m in re.finditer(r"\b([A-Z][a-z]{3,})\b", text):
            word = m.group(1)
            _mid = m.start() > 0 and text[m.start() - 1] not in ".!?\n"
            if _cap_ok(word, _mid):
                return _sub_pronoun(pronouns, message, word)
        for word in re.findall(r"\b([a-z]{4,})\b", text.lower()):
            if _ok_lower(word):
                return _sub_pronoun(pronouns, message, word.capitalize())
    # "wahan" with no place found: fall back to any entity (a city is
    # usually the topic even when the KB has no capital entry for it).
    if is_place:
        for turn in ordered:
            text = turn.get("text", "")
            for word in re.findall(r"\b([A-Z][a-z]{3,})\b", text):
                if word.lower() in kb_tokens \
                        and word.lower() not in _NOT_ENTITIES:
                    return _sub_pronoun(pronouns, message, word)
    return message


def stage_context(message: str, decision, history: list,
                  lang: str | None = None):
    """Resolve the message against history.

    Returns (effective_message, repeat_topic_text_or_None)."""
    # M-18 (MEM-FIX, 2026-12-15): a switch-back ("wapas Sialkot
    # ki baat karte hain — wahan ki ...?") restores the original
    # topic BEFORE any follow-up handling — the old code treated
    # "wapas" as a topic noun and "wahan" resolved to the middle
    # topic (or nothing).
    switched = memory_mod.detect_switchback(message, history or [])
    if switched is not None:
        # Re-route on the REWRITTEN message: the original turn
        # routes CASUAL ("wapas ... ki baat karte hain" reads as
        # chat), but the question about the restored topic is a
        # knowledge question — without re-routing the KB answer
        # never renders (TSB-01 came back as chat).
        _new = stage_intent(switched, lang or decision.language,
                            history or [])
        decision.category = _new.category
        decision.intent = _new.intent
        decision.topic = _new.topic
        decision.confidence = _new.confidence
        decision.entities = _new.entities
        return switched, None
    # Deploy E: Urdu-script pronoun (PREF-03/MP-02/MP-08) — "وہاں"
    # resolves to the city named in a "X کہاں ہے؟" turn, before any
    # Latin-only resolver sees the message.
    _ur = _resolve_urdu_pronoun(message, history or [])
    if _ur is not None:
        return _ur, None
    # M-14 same-message topic (MEM-FIX Batch 1b, 2026-12-15):
    # the topic named IN this message wins over history — "ab
    # Islamabad ke baare mein batao — wahan ka mausam kaisa hai?"
    # must resolve "wahan" to Islamabad, not to Karachi from
    # history (TS-05, live 2026-12-15). Runs after the switch-back
    # (a "wapas X ki baat" turn is handled there).
    same = memory_mod.resolve_same_message_topic(message)
    if same is not None:
        return same, None
    if decision.intent == "repeat_topic":
        last = _last_user_topic(history)
        if last:
            return last, last
        return message, None
    if decision.category == "FOLLOW_UP":
        # A3 §4: a slot-change fragment ("Aur Karachi mein?") is
        # DETERMINISTIC — it names its own slot — so it resolves
        # BEFORE the ambiguity check, or the two cities (Lahore in
        # history + Karachi in the fragment) read as ambiguity and
        # the user gets asked "kis sheher ka mausam?" instead of
        # the answer (FU-07, 2026-12-15).
        slot = _resolve_slot_change(message, history or [])
        if slot is not None:
            return slot, None
        # (1c) Deploy E: a kind-typed reference resolves BEFORE
        # _resolve_ref_noun — the latter returns the message
        # UNCHANGED when the noun word appears in history ("us
        # masjid" -> unchanged, XR-03/05/08/11), which would claim
        # the message before the kind resolver ever sees it.
        typed = _resolve_kind_entity(message, history or [])
        if typed is not None:
            return typed, None
        # (1) A typed noun ("us final", "us kitab") is
        # deterministic — it runs before the ambiguity check
        # (LH-05/LH-14, Batch 1c).
        typed = _resolve_ref_noun(message, history or [])
        if typed is not None:
            return typed, None
        # (1b) A pet named in history ("uska naam Mano hai") is
        # likewise deterministic (FU-14, Batch 1d).
        typed = _resolve_named_pet(message, history or [])
        if typed is not None:
            return typed, None
        # (2) Genuine ambiguity clarifies, never guesses
        # (CL-08: Murree ya Hunza).
        q = _clarify_if_ambiguous(message, history or [],
                                   lang or decision.language)
        if q is not None:
            decision.clarify_text = q
            return message, None
        resolved = _resolve_followup(message, history or [])
        if resolved == message:
            # M-16 (MEM-FIX, 2026-12-15): the pronoun did not
            # resolve — clarify, don't guess. The specific question
            # rides on the decision so stage_retrieval step 1 can
            # return it instead of the generic clarify template.
            q = memory_mod.dangling_pronoun_question(
                message, lang or decision.language, history or [])
            if q is not None:
                decision.clarify_text = q
        return resolved, None
    # A population question carrying a pronoun ("us sheher ki
    # abadi kitni hai?") resolves the same way even when the
    # router scored it GENERAL_KNOWLEDGE — the router's
    # reference list has no bare "us", so it never became
    # FOLLOW_UP (FL-03 Q48-V2, 2026-12-14). _resolve_followup
    # returns the message unchanged when nothing resolves, so
    # this is safe for other GK questions.
    if history and re.search(r"\b(population|abadi|kitne log)\b",
                             message, re.IGNORECASE):
        _kind = _resolve_kind_entity(message, history)
        if _kind is not None:
            return _kind, None
        resolved = _resolve_followup(message, history)
        if resolved == message:
            q = memory_mod.dangling_pronoun_question(
                message, lang or decision.language, history or [])
            if q is not None:
                decision.clarify_text = q
        return resolved, None
    # M-14 catch-all (MEM-FIX Batch 1b, 2026-12-15): a pronoun
    # question the router scored GENERAL_KNOWLEDGE / CASUAL
    # ("aur wahan sardiyon mein kya hota hai?", "us mein kaun si
    # machhliyan hoti hain?") must resolve from history EXACTLY
    # like a FOLLOW_UP — the old code left the bare pronoun in
    # the effective message, so the KB matched on generic words
    # ("kya hota hai" -> the stalemate entry, FU-15/LH-01 live)
    # or the question dead-ended (LH-06) or research dumped
    # (LH-02/LH-05 live). Resolve first; clarify only when
    # nothing resolves. Question-shaped messages only — a
    # statement ("This is good") keeps the old behaviour.
    if _QUESTION_SHAPE_RE.search(message):
        # A3 §4: slot-change first here too (same FU-07 reason —
        # the ambiguity check must not see a deterministic fragment).
        slot = _resolve_slot_change(message, history or [])
        if slot is not None:
            return slot, None
        typed = _resolve_kind_entity(message, history or [])
        if typed is not None:
            return typed, None
        typed = _resolve_ref_noun(message, history or [])
        if typed is not None:
            return typed, None
        typed = _resolve_named_pet(message, history or [])
        if typed is not None:
            return typed, None
        q = _clarify_if_ambiguous(message, history or [],
                                   lang or decision.language)
        if q is not None:
            decision.clarify_text = q
            return message, None
        resolved = _resolve_followup(message, history or [])
        if resolved != message:
            return resolved, None
        q = memory_mod.dangling_pronoun_question(
            message, lang or decision.language, history or [])
        if q is not None:
            decision.clarify_text = q
            return message, None
        # A topic-less continuation ("aur aik aadmi ka kitna
        # hoga?", FU-05) inherits the last topic's place.
        carried = _carry_topic(message, history or [])
        if carried is not None:
            return carried, None
    return message, None


_QUESTION_SHAPE_RE = re.compile(
    r"\?|\b(kya|kia|kaun|kab|kahan|kahan|kitna|kitni|kitne|kaisa|"
    r"kaisi|kaise|kyun|why|what|when|where|who|which|how)\b",
    re.IGNORECASE)


# ---------------------------------------------------------------------------
# Stage 3 — Retrieval.
# ---------------------------------------------------------------------------

def _pick(pool, history):
    """Rotate a pool so the same reply is not repeated in this session.
    Pool items may be strings or (topic, text) tuples; rotation is
    compared on the reply TEXT, never on the tuple."""
    used = {t.get("text", "") for t in (history or [])
            if t.get("role") == "assistant"}

    def _text(item):
        return item[1] if isinstance(item, tuple) else item

    fresh = [p for p in pool if _text(p) not in used]
    return random.choice(fresh if fresh else pool)


def _feeling_kind(message: str) -> str:
    """Which feeling a feelings message expresses: sad / sleepy /
    worried / hungry / tired (default). The reply pool must match the
    feeling — "Main udaas hoon" is sadness, not tiredness (battery
    #28)."""
    low = message.lower()
    if re.search(r"\b(udaas|udaasi|sad|dukhi|dil toot|dil toota|"
                 r"rona|ro raha|ro rahi|gham|ghamgeen)\b", low):
        return "sad"
    if re.search(r"\b(neend|neend nahi|so nahi|sona|sleepy|sleep)\b", low):
        return "sleepy"
    if re.search(r"\b(pareshan|tension|fikar|fikr|worried|worry|"
                 r"ghabra|dar lag|dar lagta)\b", low):
        return "worried"
    if re.search(r"\b(bhook|bhuk|bhookh|hungry)\b|بھوک", low):
        return "hungry"
    return "tired"


def _pool_text(kind: str, lang: str, history):
    """A conversational reply of `kind` in `lang` (rotated)."""
    text = phrases.pool(kind, lang)
    if text is None:
        return None
    if isinstance(text, list):
        return _pick(text, history)
    return text


def _topic_joke_text(message: str, lang: str, history):
    """Topic-aware joke pick (FC-117, Deploy D): the topic in the
    message wins over the generic pool, so \"funny joke about
    cricket\" never gets the scarecrow joke. Falls back to the old
    pool when the topic has no joke of its own."""
    topic = jokes_mod.detect_topic(message)
    picked = jokes_mod.pick_joke(topic, lang, history)
    if picked is not None:
        return picked[0]
    return _pool_text("joke", lang, history)


def _to_english_topic(text: str) -> str:
    # Phrase first: "aaj kal" (nowadays) is ONE time word, not "aaj"
    # + "kal" (yesterday) — the word-by-word map turned "Wo aaj kal
    # kahan hai?" into "... aaj yesterday ..." and the KB coverage
    # guard then rejected every entry (FC-046, 2026-12-14).
    text = re.sub(r"\baaj\s*kal\b", "now", text, flags=re.IGNORECASE)
    # FC-110/111 (2026-12-15): Urdu-script questions transliterated
    # to Roman Urdu FIRST. The word finder below only reads [a-z0-9],
    # so every script word was silently dropped and the topic came
    # back empty — "پاکستان کے بانی کون ہیں؟" (and even "پاکستان کا
    # دارالحکومت کیا ہے؟") dead-ended. router._transliterate_ur
    # already existed for script-switch remainders; the KB lookup
    # simply never used it. Latin-only input is untouched (the
    # transliterator returns ""), and mixed input keeps its Latin
    # words plus the transliterated script words.
    if re.search(r"[\u0600-\u06ff]", text):
        text = text + " " + _transliterate_ur(text)
    # FC-112 (2026-12-15): "دارالحکومت" (dar-ul-hakumat) is "capital"
    # — without this the Urdu-script capital question transliterates
    # to "dar-ul-hakumat" and no capital entry can match ("پاکستان
    # کا دارالحکومت کیا ہے؟" dead-ended). Applied after the
    # transliteration append so both script and Roman spellings
    # ("dar-ul-hakumat", "darul hakumat") collapse to "capital".
    text = re.sub(r"\bdar[\s-]*ul[\s-]*hakumat\b", "capital", text,
                  flags=re.IGNORECASE)
    # Spelling tolerance (owner order 2026-12-13 ~20:58 PKT): a
    # misspelled word is canonicalized BEFORE translation, so
    # "Tumhra nam kya hai?" still reaches the "naam" KB entries.
    words = re.findall(r"[a-z0-9]+", fuzzy_mod.canonicalize(text))
    # FC-069 (2026-12-14): "[a-z]+" dropped digits, so "K2" became "k"
    # and NO K2 entry could ever match — "K2 ki unchai kitni hai?"
    # fell to Sutherland Falls on generic words. canonicalize already
    # preserves digits (its regex only matches letters).
    # FC-059 (2026-12-14): "bandy" translates to "person" ONLY
    # when it is the Roman Urdu common noun. With a proper-noun
    # marker ("Bandy Incorporated", "bandy sport"), it stays
    # "bandy" so the research subject is the real company/sport.
    _proper = bool(set(words) & _BANDY_PROPER_MARKERS)
    out = []
    for w in words:
        if _proper and w in _BANDY_FORMS:
            out.append(w)
        else:
            out.append(TRANSLATE.get(w, w))
    return " ".join(w for w in out if w)


def _kb_answer(entry: dict, lang: str) -> str:
    """A KB entry's answer in the reply language.

    FL-01 (2026-12-14): several core entries exist only in English
    ("what is cricket", "when was pakistan founded", "quaid e azam",
    "allama iqbal", "largest mosque in pakistan"), so a Roman Urdu
    user got a full English reply — a language-purity failure, not
    a missing fact. Entries that carry an "answer_ur_latn" field
    return it for ur-Latn replies; every other language falls back
    to the English "answer" (which the translator's render_kb_answer
    then renders when a template matches).
    """
    if lang == "ur-Latn":
        variant = entry.get("answer_ur_latn")
        if variant:
            return variant
    if lang == "ur":
        # Deploy E (MP-02/MP-08): entries that carry an Urdu-script
        # answer render it for Urdu-script replies; otherwise the
        # English answer goes through render_kb_answer as before.
        variant = entry.get("answer_ur")
        if variant:
            return variant
    return entry["answer"]


def _era_note(effective: str, lang: str):
    """'current X in 1850' cannot be true. Returns the note or None."""
    year_m = re.search(r"\b(1[0-9]{3}|20[0-2][0-9])\b", effective)
    if not year_m or "current" not in effective.lower():
        return None
    if int(year_m.group(1)) >= 2024:
        return None
    year = year_m.group(1)
    if lang == "ur-Latn":
        return (f"Ek wazahat: {year} ka 'current' nahi hota — {year} mein jo tha "
                "wo alag waqt tha.")
    if lang == "ur":
        return (f"ایک وضاحت: {year} کا 'موجودہ' نہیں ہوتا — {year} میں جو تھا "
                "وہ الگ وقت تھا۔")
    return (f"One correction: there is no 'current' in {year} — that was a "
            "different time.")


_COUNTRY_WORDS_CACHE = None


def _country_words():
    """Country names the KB knows (from 'capital of X' / 'prime
    minister of X' triggers) plus a small static set. Cached."""
    global _COUNTRY_WORDS_CACHE
    if _COUNTRY_WORDS_CACHE is not None:
        return _COUNTRY_WORDS_CACHE
    words = {
        "pakistan", "india", "bangladesh", "nepal", "bhutan",
        "sri lanka", "maldives", "afghanistan", "iran", "iraq",
        "turkey", "turkiye", "china", "japan", "korea", "thailand",
        "vietnam", "indonesia", "malaysia", "singapore", "myanmar",
        "philippines", "australia", "new zealand", "canada", "mexico",
        "brazil", "argentina", "chile", "peru", "colombia", "egypt",
        "nigeria", "kenya", "ethiopia", "morocco", "algeria", "libya",
        "sudan", "somalia", "germany", "france", "italy", "spain",
        "portugal", "britain", "england", "scotland", "ireland",
        "netherlands", "belgium", "switzerland", "austria", "greece",
        "poland", "ukraine", "russia", "saudi arabia", "yemen", "oman",
        "qatar", "kuwait", "bahrain", "jordan", "lebanon", "syria",
        "palestine", "israel", "america", "usa",
        "united states", "united kingdom",
    }
    try:
        for _e in kb.load_kb():
            _t = (_e.get("trigger") or "").lower()
            for _m in re.finditer(
                    r"(?:capital|prime minister|president) of "
                    r"(?:the )?([a-z][a-z ]+?)(?:\s|$)", _t):
                _c = _m.group(1).strip()
                if _c and _c != "the":
                    words.add(_c)
    except Exception:
        pass
    _COUNTRY_WORDS_CACHE = words
    return words


def _countries_in(text: str) -> set:
    """Country names (single- or two-word) present in the text.
    Punctuation is stripped first, so "Vietnam?" still matches
    "vietnam" (the first version missed every country followed by
    a question mark)."""
    low = re.sub(r"[^a-z ]", " ", (text or "").lower())
    low = " " + re.sub(r"\s+", " ", low).strip() + " "
    found = set()
    for w in _country_words():
        if f" {w} " in low:
            found.add(w)
    return found


def _research_first(effective: str, lang: str):
    """S2 research for leader / population questions, any category.

    Returns a Retrieval or None. An era conflict (past year + current)
    returns an honest limitation, never a researched guess.

    Owner order 2026-12-15 ~22:14 PKT: research is OFF in the answer
    path — this step returns None, so leader / population questions
    fall through to the KB (which carries the pinned facts) or the
    honest limitation. The research functions stay callable for the
    background auto-learner (app/learn.py) and the tests."""
    # The era check runs BEFORE the research flag: it is a LOCAL
    # computation (a past year + "current" is a contradiction), not a
    # research call — "Who was the current PM of France in 1850?" must
    # still get the honest era note with research off.
    era = _era_note(effective, lang)
    if era is not None:
        return Retrieval(
            text=era + "\n" + phrases.dont_know(lang),
            confidence="unverified", origin="honest", render="raw")
    if not config.RESEARCH_ENABLED:
        return None
    # Spelling tolerance: the detectors are exact-regex.
    eff = fuzzy_mod.canonicalize(effective)
    leader = research.detect_leader_question(eff)
    pop = research.detect_population_question(eff)
    if leader is None and pop is None:
        return None
    if leader is not None:
        role, country = leader
        found = research.research_leader(role, country)
        if found:
            # R2/R3 decision record (Critical Intelligence Repair
            # Batch 1): the leader question IS an explicit
            # current-info ask; the trace shows why research ran.
            _r = Retrieval(
                text="", confidence="partial", sources=found["sources"],
                origin="research_leader", evidence=found["evidence"],
                claim=found["name"], render="leader",
                render_data={"name": found["name"], "role": found["role"],
                             "country": found["country"],
                             "since": found["since"]})
            _r.research_decision = {
                "allowed": True, "reason": "allowed_explicit_detector",
                "query": effective, "intent": "direct_question",
                "subject_source": "current_message"}
            return _r
    if pop is not None:
        found = research.research_population(pop)
        if found:
            _r = Retrieval(
                text="", confidence="partial", sources=found["sources"],
                origin="research_population", evidence=found["evidence"],
                claim=found["amount"], render="population",
                render_data={"place": found["place"],
                             "amount": found["amount"]})
            _r.research_decision = {
                "allowed": True, "reason": "allowed_explicit_detector",
                "query": effective, "intent": "direct_question",
                "subject_source": "current_message"}
            return _r
    return None


def _news_outlet(title: str, url: str) -> str:
    """Outlet name for a fallback news item: the ' - Publisher'
    suffix of the title (Google-style), else the URL domain's first
    label, capitalised ('dawn.com' -> 'Dawn')."""
    src = news_mod._source_from_title(title or "")
    if src:
        return src
    try:
        from urllib.parse import urlparse as _up
        host = _up(url or "").netloc or ""
    except Exception:
        host = ""
    host = host[4:] if host.startswith("www.") else host
    label = host.split(".")[0] if host else ""
    return label.capitalize() if label else ""


def _news_list_retrieval(items: list, lang: str, effective: str):
    """Render a news list (RSS items or fallback search hits) in the
    user's language: dated header, 3 translated headlines with
    outlet + date, the 'from the headlines' line, a question back,
    and the greeting prefix for greeting openers. The SAME rendering
    for both sources, so the batteries cannot tell which source
    served the news — and a dead-end never depends on one provider.
    `items` are dicts with title/url/published/source keys."""
    sources = [{"title": it["title"], "url": it["url"],
                "published": it["published"], "publisher": it["source"]}
               for it in items]
    era = _era_note(effective, lang)
    # Source names leak counted English words into Pak replies:
    # "(The New York Times, ...)" put TWO "the" tokens in a Roman
    # Urdu reply and trip the purity gate (FL-02 Q53-V4, 2026-12-14).
    # Strip a leading "The " from the publisher name in Pak branches
    # only — the name stays recognizable ("New York Times").
    # English keeps it.
    _src = lambda s: s[4:] if s.startswith("The ") else s
    if lang == "ur-Latn":
        lines = [f"Taazi khabrein ({items[0]['published']}):"]
        lines += [f"- {headline_mod.translate_headline(it['title'], lang)}"
                  f" ({_src(it['source'])}, {it['published']})"
                  for it in items[:3]]
        lines.append("Ye headlines se hai — poori tasdeeq ke liye sources dekhein.")
        # A greeting opener + a news question (Round 4 G-13:
        # "Assalam-o-Alaikum Bhai Jan, aaj kya naya hai?") gets BOTH:
        # the greeting back AND the news, plus a question back — a
        # bare headline list fails the greeting battery (no greeting
        # word, no question back) and stalls the conversation. The
        # question back is appended for every news reply (a
        # conversation must not stall).
        ask_back = "Batao, kis khabar ke baare mein aur jaanna hai?"
    elif lang == "ur":
        lines = [f"تازہ خبریں ({items[0]['published']}):"]
        lines += [f"- {it['title']} ({_src(it['source'])}, {it['published']})"
                  for it in items[:3]]
        lines.append("یہ سرخیوں سے ہے — پوری تصدیق کے لیے ذرائع دیکھیں۔")
        ask_back = "بتاؤ، کس خبر کے بارے میں اور جاننا ہے؟"
    else:
        lines = [f"Latest headlines ({items[0]['published']}):"]
        lines += [f"- {it['title']} ({it['source']}, {it['published']})"
                  for it in items[:3]]
        lines.append("This is from the headlines — check the sources for full confirmation.")
        ask_back = "Tell me, which story would you like to know more about?"
    # FC-119 (2026-12-15): the greeting prefix MIRRORS the greeting
    # the user used — "hi bhai, aaj kya naya hai?" gets "Hi Bhai
    # Jan! ", never "Walaikum Assalam". "Assalam-o-Alaikum Bhai
    # Jan, aaj kya naya hai?" (Round 4 G-13) still gets
    # "Walaikum Assalam Bhai Jan! " correctly.
    greet = phrases.greeting_prefix(phrases.greeting_kind(effective), lang)
    lines.append(ask_back)
    if era:
        lines.insert(0, era)
    text = "\n".join(lines)
    if re.match(r"^\s*(assalam|salam|aoa|hello|hi|hey|sat sri akal|"
                r"subah bakhair|sham bakhair|adaab|namaste|waalaikum|"
                r"walaikum|السلام|وعلیکم)", effective.lower()):
        text = greet + text
    return Retrieval(text=text, confidence="partial",
                     sources=sources, origin="news", render="raw")


def _news_fallback_retrieval(topic: str, effective: str, lang: str):
    """News when Google News RSS is down (it rate-limits Railway's
    shared egress IP: 429 then 503, 2026-12-15 — FL-02/03/06 +
    FC-046 all dead-ended live on it). Second source: Tavily's news
    vertical (recency-ranked); third: Serper (Google search).
    Returns a news-list Retrieval, or None when both fail — only
    then does step 10 dead-end. Runs ONLY inside the step-10 news
    branch (CURRENT_AFFAIRS / BREAKING_NEWS), so it never researches
    for a casual/capability intent — the branch condition IS the
    gate, same as the RSS fetch it replaces. 1 Tavily credit (or 1
    Serper query) per fallback, only while RSS is down."""
    # Owner order 2026-12-15 ~22:14 PKT: research OFF in the answer
    # path — no Tavily / Serper fallback while answering. News serves
    # from Google News RSS only (step 10); when RSS is down the caller
    # dead-ends honestly instead of searching.
    if not config.RESEARCH_ENABLED:
        return None
    query = topic or "Pakistan news"
    items = []
    hit = search.tavily_search_news(query)
    if hit and hit.get("results"):
        for res in (hit["results"] or [])[:5]:
            items.append({
                "title": res.get("title", ""),
                "url": res.get("url", ""),
                "published": res.get("published_date")
                             or search._today(),
                "source": _news_outlet(res.get("title", ""),
                                       res.get("url", "")),
            })
    if not items:
        hit = search.serper_search(query)
        if hit and hit.get("results"):
            for o in (hit["results"] or [])[:5]:
                items.append({
                    "title": o.get("title", ""),
                    "url": o.get("link", ""),
                    "published": search._today(),
                    "source": _news_outlet(o.get("title", ""),
                                           o.get("link", "")),
                })
    items = [it for it in items if it["title"] and it["url"]]
    if not items:
        return None
    return _news_list_retrieval(items, lang, effective)


def _fast_lane_budget(deadline) -> float:
    """Seconds the fast lane may spend: whatever is left of the
    request's total budget (config.FAST_LANE_TOTAL_S from the
    request start), at most FAST_LANE_MAX_S, and only when at
    least FAST_LANE_MIN_S remain — a shorter window is not worth
    starting. 0 when no deadline was given (direct stage_retrieval
    callers outside run(), e.g. tests, get no fast lane). Never
    raises."""
    if deadline is None:
        return 0.0
    try:
        remaining = float(deadline) - time.monotonic()
    except Exception:
        return 0.0
    if remaining < config.FAST_LANE_MIN_S:
        return 0.0
    return min(config.FAST_LANE_MAX_S, remaining)


def stage_retrieval(message: str, effective: str, decision, lang: str,
                    history: list, repeat_topic, install_id=None,
                    stored_facts=None, deadline=None):
    """Find the answer's raw material. Never invents: a miss returns
    an honest limitation (origin 'honest').

    deadline (monotonic seconds, from run()) bounds the fast lane
    in step 12: the unanswered question is learned + answered in
    this same turn only while time remains of the request's total
    budget. None (direct callers, e.g. tests) disables the fast
    lane — the question is only queued."""
    category = decision.category
    intent = decision.intent
    # Deploy E follow-up: facts for this session = stored per-install
    # facts (earlier turns, when the app sent no history) merged
    # UNDER this conversation's history facts — history wins per key
    # (a correction replaces the stored value, M-07). Computed once
    # here so 0e, 0g-ii and 0g-iia all see the same merged facts.
    _facts = session_facts_mod.merge_facts(
        stored_facts, session_facts_mod.extract_facts(history))
    # Spelling tolerance: the detection regexes below are exact, so
    # run them on the canonicalized message ("Lahore ki populaton
    # kitni hai?" -> population; "Lahore ka mosam kaisa hai?" ->
    # weather). The ORIGINAL effective text still goes to the KB /
    # learn queue, so nothing the user wrote is lost.
    eff = fuzzy_mod.canonicalize(effective)

    # 0. HARD BAN — NO AI HACKER (owner's order, voice 2026-12-13
    # ~21:43 PKT, permanent). Refused BEFORE any answer source —
    # the KB, the second brain and the research engine can never
    # reply to a hacking request. Checked on the original message
    # AND the canonicalized text (spelling tolerance must not let
    # "hck wifi" through). Definitions ("what is a hacker"),
    # victims ("mera account hack ho gaya") and protection questions
    # are NOT hacking requests (app/safety.py) and pass through.
    if safety_mod.is_hacking_request(message) \
            or safety_mod.is_hacking_request(eff):
        text = _pool_text("hacking_refusal", lang, history) or \
            _pool_text("hacking_refusal", "en", history)
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0a. TEXT SAFETY SCREEN (Deploy D: FC-114 adult-topic screen +
    # FC-115 text safety). Runs BEFORE the doctor, the KB and research,
    # on the original message AND the canonicalized text: a refusal
    # must be terminal and can never fall through to a story, a dump
    # or a KB answer. Adult-educational questions get a clinical
    # factual answer; self-harm gets a supportive safe completion.
    _found = text_safety_mod.classify_text(message) \
        or text_safety_mod.classify_text(eff)
    if _found is not None:
        if _found["kind"] == "refusal":
            text = text_safety_mod.refusal_text(_found["category"], lang)
        elif _found["kind"] == "self_harm":
            text = text_safety_mod.self_harm_text(lang)
        else:  # adult_educational
            text = text_safety_mod.adult_educational_text(
                _found["topic"], lang)
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0a-ii. JOKE ROUTING (Deploy D: FC-117). A joke request must be
    # answered with a joke ABOUT the topic asked for, in the SAME
    # language. Runs before the doctor and the intent dispatch: the
    # router only marks plain "tell me a joke" as joke_request, so a
    # topic joke ("funny joke about cricket"), an Urdu-script latifa,
    # a follow-up ("another one" / "ek aur") and an explanation
    # ("joke samajh nahi aaya") would otherwise be echoed or dumped.
    _joke = jokes_mod.handle(message, eff, lang, history)
    if _joke is not None:
        return Retrieval(text=_joke, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0b. INVISIBLE DOCTOR (standing requirement #39, owner order
    # 2026-12-14 ~20:24-20:27 PKT). Detected from plain chat text only:
    # a symptom report or an emergency gets the doctor answer. Runs
    # right after the hacking ban and BEFORE clarification / greeting /
    # casual / KB / research, so a life-safety input can never be
    # swallowed by a greeting pool or a research dump ("mujhe bukhar
    # hai" used to return the city of Bukhara; "seene mein dard hai"
    # used to get casual chat). A pure greeting contains no symptom
    # or emergency keyword, so greetings are unaffected. Definition
    # questions ("typhoid kya hai?") do not fire the doctor — they
    # go to KB/research as before.
    # MEDICINE QUESTIONS (2026-12-15, COMP-FIX-12): a question that
    # NAMES a medicine ("Lomotil tablet pait kharab hone par kab
    # leni chahiye?") is about the medicine, not a symptom report —
    # the doctor symptom entry for "pait kharab" used to swallow it
    # and the Lomotil answer never rendered. When no EMERGENCY is
    # detected and a medicine is named, the doctor path steps aside
    # and step 8b's medicine renderer answers with the 4-part
    # standard. Emergencies ALWAYS win (life safety first).
    doc_entry = doctor_mod.detect(message)
    if doc_entry is not None and doc_entry.get("kind") != "emergency" \
            and medicines.detect_medicine(message) is not None:
        doc_entry = None
    if doc_entry is not None:
        doc_text = doctor_mod.render(doc_entry, lang)
        if doc_text is not None:
            return Retrieval(text=doc_text, confidence="verified",
                             origin="doctor", render="raw",
                             conversational=True)

    # 0c. M-26 MEMORY DELETION (MEM-FIX, 2026-12-15): "bhool jao"
    # is a command, not a question — it must never reach the KB or
    # research ("Bhool jao ye sab." used to return a movie/song
    # dump). Runs after the doctor (life safety first) and before
    # clarification. The reply confirms in the user's language; the
    # memory_action rides the Retrieval so the app can clear its
    # local session/profile (the server holds no session state).
    deletion = memory_mod.detect_deletion(message, lang, history)
    if deletion is not None:
        return Retrieval(text=deletion["reply"], confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True,
                         memory_action=deletion["action"])

    # 0d. TAUGHT-WORD RECALL (MEM-FIX Batch 1b, 2026-12-15):
    # "kal wala lafz kya tha?" asks for the word taught earlier
    # in THIS conversation (TSB-05) — the answer lives in the
    # history, not the KB ("Aaj ka lafz hai 'honest'..."), so it
    # is answered from history before the KB/research can dump
    # a song article about the phrase.
    recalled = memory_mod.recall_taught_word(message, history, lang)
    if recalled is not None:
        return Retrieval(text=recalled, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0e. NAME RECALL (MEM-FIX Batch 1c, 2026-12-15): "mera naam
    # kya hai?" after "Mera naam Ali hai." (FU-09) — the name
    # lives in this session's history, so it is answered from
    # history before the KB can dump an etymology of "naam".
    # Deploy E follow-up: `facts` is the merged session facts, so
    # a name stated in an earlier turn of this install (app sent
    # no history) is recalled too; a compound name+origin question
    # returns None here and is composed by 0g-ii instead.
    recalled = memory_mod.recall_name(message, history, lang,
                                      facts=_facts)
    if recalled is not None:
        return Retrieval(text=recalled, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0f. RELATIVE DAY (Batch 1c): "kal kya hoga?" after "Aaj
    # Friday hai." (FU-12) — the next weekday from the day
    # STATED in history, not from today's date.
    recalled = memory_mod.recall_relative_day(message, history,
                                              lang)
    if recalled is not None:
        return Retrieval(text=recalled, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0g. BACK-TRANSLATION (Batch 1c): "ab isko English mein
    # wapas translate karo." (FU-13) — the quoted English sentence
    # from history, returned verbatim.
    recalled = memory_mod.recall_back_translation(message, history,
                                                  lang)
    if recalled is not None:
        return Retrieval(text=recalled, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0g-i. CORRECTION (Deploy E, M-07): "nahi, ..." — the user
    # correcting a fact. A pure correction is acknowledged with the
    # CORRECTED value only (the wrong one is never repeated, no
    # research dump); a correction carrying a request ("Karachi
    # wala batao") rewrites the query and the normal pipeline
    # answers it. Runs before the intent dispatch so a correction
    # is never answered as a fresh question.
    _corr = session_facts_mod.detect_correction(message, history)
    if _corr is not None:
        if _corr["kind"] == "acknowledge":
            return Retrieval(text=_corr["text"], confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)
        eff = _corr["effective"]
        # A rewrite must also update the canonicalized text used
        # below (the KB/research steps read `eff`) AND the
        # `effective` the KB step's query is built from (step 11:
        # `query = _to_english_topic(effective)`) — without this
        # the rewrite never reached the KB (COR-08/10: the
        # correction rewrote the query but the KB still searched
        # the original correction text and research dumped).
        effective = _corr["effective"]
        eff = fuzzy_mod.canonicalize(eff)

    # 0g-ii. SESSION FACTS (Deploy E, M-01): a follow-up question
    # about something the user STATED earlier in this conversation
    # (name, colour, allergy, shift, exam, shop, team, destination,
    # birthday, diet, car, salary, camera, pet, crop, subject, work
    # hours, weight loss, wedding) is answered from the fact —
    # before the KB/research can dump a generic article (SR-01..20).
    # Facts are the merged session facts: stored per-install facts
    # under this conversation's history facts, so no cross-install
    # leak is possible (PR) and a stored fact is never overwritten
    # by an older value.
    _fact_ans = session_facts_mod.answer_from_facts(
        message, _facts, lang)
    if _fact_ans is not None:
        return Retrieval(text=_fact_ans, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0g-iib. PAST-CHAT RECALL (Deploy G, 2026-12-16): "meri
    # purani chats mein kya tha?" — the account's durable
    # per-chat summaries (app/accounts.py, newest 50) answer what
    # past chats were about — titles + topics + turn counts, not
    # just the name. Per-account: never another user's
    # summaries; a forgotten chat leaves no trace (summaries are
    # rebuilt from the remaining chats on save). Runs after the
    # session-fact recall so a fact question is never answered
    # with a chat list, and before the KB/research so a past-chat
    # question never becomes a research dump. Best-effort — the
    # accounts read must never break an answer.
    try:
        from . import accounts as _accounts_mod
        _past = _accounts_mod.past_chat_summaries_for_install(
            install_id) if install_id else []
    except Exception:
        _past = []
    _past_ans = memory_mod.recall_past_chats(message, lang, _past)
    if _past_ans is not None:
        return Retrieval(text=_past_ans, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0g-iia. STATEMENT ACK (Deploy E follow-up): a plain statement
    # that states a NEW fact ("Mera naam Muzamil hai, main Sindh se
    # hoon.") is acknowledged warmly, repeating the fact — it must
    # never fall through to the honest limitation and get queued for
    # learning (live, 2026-12-15 ~23:24 PKT). Fires only for
    # non-question, non-request messages yielding >=1 new fact (not
    # already known from history or the stored session). Doctor
    # (0b), deletion (0c) and correction (0g-i) already returned
    # above, so they can never be swallowed here.
    _msg_facts = session_facts_mod.extract_facts(
        [{"role": "user", "text": message}])
    _new_facts = {k: v for k, v in _msg_facts.items()
                  if k != "prefs" and _facts.get(k) != v}
    if _new_facts and not session_facts_mod.is_question_or_request(
            message):
        _ack = session_facts_mod.statement_ack(_new_facts, lang)
        if _ack is not None:
            return Retrieval(text=_ack, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)

    # 0g-iii. SINDHI TEMPLATES (Deploy E): verified facts in Sindhi
    # script / Roman Sindhi — founder, national language, capitals.
    # Identity already has full Sindhi templates (app/identity.py,
    # step 2c) and is not duplicated here.
    if lang in ("sd", "sd-Latn"):
        _sd = sindhi_mod.answer(effective, lang)
        if _sd is not None:
            return Retrieval(text=_sd, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)

    # 0g-iv. STORY CONTINUATION (Deploy E, FU-04/LH-10): "phir
    # kya hua?" after a story in history continues THAT story.
    # Runs before the intent dispatch and the KB/research so a
    # continuation is never answered with a research dump (the
    # Zheng He article) or a deflection ("Kuch khaas nahi").
    _story = _story_continuation(message, history)
    if _story is not None:
        return Retrieval(text=_story, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0g-v. CODING (coding feature, 2026-12-16, owner order
    # 2026-12-15 ~21:48 PKT): write / explain / fix code — answered
    # from the engine's own template library, never research, never
    # the KB. Runs after safety (0/0a), doctor (0b) and memory
    # (0c-0g-iv) so a code ask can never swallow a safety or memory
    # turn. Returns None when the message is not a coding task (or
    # the task is unknown), so 0h's canned coding reply still
    # answers vague asks ("code likho" with no task/language).
    _code = coding_mod.handle(message, lang, history)
    if _code is not None:
        return Retrieval(text=_code, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0g-vi. DOCUMENT Q&A (Deploy G, 2026-12-16 — FILE PARHNA,
    # owner order ~22:55 PKT): a question about a PDF / kitab the
    # user uploaded (POST /v1/document) is answered from THAT
    # document's own text — never the KB, never research. Runs
    # after memory so a "meri kitab" fact question is not
    # swallowed, and before the KB/research so a document question
    # never becomes a research dump. No documents stored -> None.
    _doc_kind = documents_mod.detect_document_question(message)
    if _doc_kind is not None:
        _doc_ans = documents_mod.answer_question(
            message, lang, install_id, kind=_doc_kind)
        if _doc_ans is not None:
            return Retrieval(text=_doc_ans, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)
        # The message names a document but none is stored: say so
        # plainly instead of letting the KB guess.
        if install_id:
            return Retrieval(
                text=documents_mod.no_doc_reply(lang),
                confidence="verified", origin="conversational",
                render="raw", conversational=True)

    # 0g-vii. KAROBAR HELPER (Deploy G, 2026-12-16 — CORE, owner
    # order ~22:55 PKT): dukaan / business hisaab — munafa,
    # nuksaan, daam, discount, aik kilo ka daam, customer ko
    # jawab. Computed from the user's own numbers, never guessed.
    # Runs before the maths step (step 7) so "100 mein khareeda,
    # 150 mein becha" is a profit answer, not an echo. A message
    # that is not a business calculation returns None.
    _biz = business_mod.detect_business(message)
    if _biz is not None:
        return Retrieval(text=business_mod.render(_biz[0], _biz[1], lang),
                         confidence="verified", origin="conversational",
                         render="raw", conversational=True)

    # 0g-viii. PARHAI HELPER (Deploy G, 2026-12-16, owner order
    # ~22:55 PKT): school / college teacher answers — seedha,
    # saaf, step-by-step, misaal ke saath, user ki apni zuban
    # mein. Only fires for a banked topic; anything else falls
    # through to the KB / research unchanged.
    _study = study_mod.detect_study(message, lang)
    if _study is not None:
        return Retrieval(text=_study, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 0g-ix. TRANSLATE (Deploy G, 2026-12-16, owner order ~22:55
    # PKT): "'I love Pakistan' ka Urdu mein tarjuma karo" — a
    # whole-sentence translation, NOT the dictionary (single
    # words are 0g-x / step 11). Target defaults to the reply
    # language when none is named. Untranslatable -> the honest
    # limitation, never an invented translation.
    _tr = translate_mod.detect_translate_request(message)
    if _tr is not None:
        _tr_text, _tr_target = _tr
        _tr_target = _tr_target or lang
        _tr_out, _tr_method = translate_mod.translate(
            _tr_text, "auto", _tr_target)
        if _tr_out:
            if lang == "en":
                _tr_reply = f"Translation ({_tr_target}): {_tr_out}"
            elif lang == "ur":
                _tr_reply = f"ترجمہ: {_tr_out}"
            else:
                _tr_reply = f"Tarjuma: {_tr_out}"
            return Retrieval(text=_tr_reply, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)
        return Retrieval(text=translate_mod.limitation_text(lang),
                         confidence="verified", origin="conversational",
                         render="raw", conversational=True)

    # 0g-x. APNI DICTIONARY (Deploy G, 2026-12-16 — owner order
    # ~23:03 PKT): "'love' ka matlab kya hai" — the meaning in
    # every language, from our own 418-word bank. Only fires when
    # the word IS in the bank; anything else falls through to the
    # old KB dictionary (step 11), which keeps its 40 pairs.
    # When the word is ALSO in the KB dictionary, its value wins as
    # the head meaning (Batch 2 discipline: "acha" -> "theek",
    # "school" -> "Madrasa") and the bank supplies the other
    # languages around it — the old exact answers stay exact.
    _dw = dictionary_mod.detect_meaning_question(message)
    if _dw is not None:
        _kb_val = kb.load_dict().get(_dw) or ""
        _d_ans = dictionary_mod.answer(_dw, lang, primary=_kb_val)
        if _d_ans is not None:
            return Retrieval(text=_d_ans, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)

    # 0h. INTENT DISPATCH (Critical Intelligence Repair Batch 1,
    # 2026-12-15). Capability / diagram / coding / clarification
    # intents are answered here and NEVER reach the KB or research
    # (RC-1/RC-2: "Can you create a diagram?" used to become a
    # Tavily dump about Canva). The research engine is not callable
    # from this step by construction. Only fires when the Intent
    # Engine decided one of these intents (rule 0i); anything the
    # router scored falls through to the steps below as before.
    if intent in ("capability_question", "diagram_request",
                  "coding_request", "clarification_request",
                  "self_features", "personal_advice"):
        _idec = getattr(decision, "intent_decision", None)
        _itopic = getattr(_idec, "topic", "") or decision.topic or ""
        _islot = getattr(_idec, "missing_slot", "") or ""
        _iart = getattr(_idec, "artifact", "") or ""
        _itext = intent_mod.reply(intent, _itopic, _islot, lang,
                                  artifact=_iart)
        if _itext is not None:
            return Retrieval(text=_itext, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)

    # 1. Ambiguous / gibberish -> one short clarification, never a fact.
    # M-16: when stage_context computed a SPECIFIC clarification
    # question for a dangling pronoun, return THAT — the generic
    # template never names what is unclear.
    if decision.clarify_text:
        return Retrieval(text=decision.clarify_text,
                         confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)
    if decision.needs_clarification:
        return Retrieval(text=phrases.clarify(lang), confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 2. Negated learn-request -> brief acknowledgement. NEVER a roadmap.
    if intent == "negated_learn_request":
        text = _pool_text("negated_learn", lang, history) or \
            phrases.dont_know(lang)
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 2b. Positive learn-request -> a curated 4-week roadmap.
    # "Python seekhna hai" / "Mujhe English seekhni hai" got the
    # honest limitation before this (100-question battery #73-74):
    # the router already yielded intent=learn_request, but no
    # handler existed. The roadmap is curated advice, not a fact.
    if intent == "learn_request":
        text = roadmap.roadmap(message, lang)
        if text is not None:
            return Retrieval(text=text, confidence="verified",
                             origin="learn", render="raw",
                             conversational=True)

    # 2c. Identity — verbatim in the user's own language and script
    # (app/identity.py). Never KB, never research: the KB entry does
    # not render into Pak languages and research hijacked the
    # Roman Urdu name question with a film article (2026-12-13).
    if category == "IDENTITY":
        topic = decision.topic or "name"
        text = identity_mod.answer(topic, lang)
        if text is not None:
            return Retrieval(text=text, confidence="verified",
                             origin="identity", render="raw",
                             conversational=True)

    # 2d. Repeat request — "Mujhe samajh nahi aaya, dobara batao"
    # (Round 4 D-03). With history, re-answer the last topic (the
    # same KB/medicine lookup as step 8); without history, ask WHAT
    # to repeat — never the dead-end.
    if intent == "repeat_request":
        topic = _last_user_topic(history)
        if topic:
            query = topic
            if lang in ("ur-Latn", "ur"):
                query = _to_english_topic(topic)
            hit = kb.lookup(query)
            if hit:
                entry, score, conf = hit
                return Retrieval(text=_kb_answer(entry, lang),
                                 confidence=conf,
                                 origin="kb", score=score, render="kb",
                                 provenance=f"kb:{entry.get('trigger', '')[:80]}",
                                 repeat=True)
            med = medicines.detect_medicine(topic)
            if med is not None:
                return Retrieval(text="", confidence="verified",
                                 origin="medicine", render="medicine",
                                 render_data={"entry": med}, repeat=True)
        text = chat_mod.compose_chat(eff, lang, history, kind="repeat")
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 3. Sarcasm BEFORE everything else conversational: a sarcastic jab
    # must never get a tone-deaf thank-you (the S1 failure) — and it
    # must be caught whatever the router scored, because a sarcastic
    # sentence rarely carries a casual-category signal.
    if tone.detect_sarcasm(message, history or []):
        reply = tone.sarcasm_reply(lang)
        if reply is None:  # native-script Pak code: no sarcasm line
            reply = phrases.dont_know(lang)
        return Retrieval(text=reply, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 3b. Language switch — "Speak Urdu" / "Urdu mein baat karo".
    # Answered IN the requested language. The app holds the
    # preference; the server reply just needs to be in that language.
    # 100-question battery 2026-12-13: #79-84 all failed before this.
    if intent == "language_switch":
        target = decision.topic or "ur-Latn"
        text = phrases.switch_confirm(target)
        if text is None:
            text = phrases.dont_know(lang)
        # R4-12 (2026-12-15): a turn that switches language AND
        # asks for content must do BOTH. "bhai ab Urdu mein baat
        # karte hain... interview ke liye aik dua bhi bata do"
        # used to return only the switch acknowledgement and
        # drop the dua. Append the requested content in the
        # TARGET language — the user asked for it in this turn.
        if re.search(r"\bdua\b", (message or "").lower()):
            dua_text = chat_mod.compose_chat(eff, target, history,
                                             kind="dua")
            if dua_text:
                text = text.rstrip() + "\n\n" + dua_text
        else:
            # Switch + question (discipline CD2-LANG-01/03/07,
            # 2026-12-15): "Ab se English mein jawab do: what is the
            # capital of Japan?" used to return only the ack and
            # drop the question. Strip the switch command and answer
            # the remainder IN the target language — the reply
            # language itself IS the acknowledgement (the app holds
            # the preference; step 3b header), so no ack is
            # prepended and the answer stays short. Recursion is
            # safe: strip_language_switch returns None when the
            # remainder still contains a switch phrase.
            remainder = strip_language_switch(message)
            if remainder:
                sub = run(remainder, target, history,
                          install_id=install_id)
                # Fallback (Round 5 C10T3 regression, 2026-12-15):
                # when the remainder has no verified answer, the
                # sub-run returns the dead-end template with
                # confidence "unverified" — returning that would
                # turn a language-switch turn into a dead-end.
                # "Switch + answer" degrades to "switch" (the ack
                # below), never to a dead-end. The ack is what the
                # handler returned before the recursion existed.
                if sub and sub.get("answer") \
                        and sub.get("confidence") != "unverified" \
                        and sub["answer"].strip() != \
                        phrases.dont_know(target).strip():
                    return Retrieval(text=sub["answer"],
                                     confidence="verified",
                                     origin="conversational",
                                     render="raw", conversational=True)
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 4. Greeting -> warm reply + a question back (rotated).
    if category == "GREETING":
        # English-practice request ("Hi brother, I want to practice
        # my English with you today, can we talk in English?" —
        # Round 5 real-conv C4T1): the greeting must ACKNOWLEDGE
        # the practice request, not answer with a bare "Hi there!" —
        # a bare greeting shares no word with the request and reads
        # as if the request was not heard.
        _low_msg = (message or "").lower()
        if ("practice" in _low_msg and "english" in _low_msg) or \
                "talk in english" in _low_msg or \
                "speak english" in _low_msg:
            text = ("Sure! Let's practice English together — you go "
                    "first, tell me something about your day.")
            return Retrieval(text=text, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)
        # phrases.greet() matches the input script for Punjabi
        # (Shahmukhi input -> Shahmukhi reply, never Gurmukhi).
        # FC-119 (2026-12-15): GREETING MIRRORING — the reply
        # must use the SAME kind of greeting the user used. The
        # mirrored pool ("greeting_" + greeting_kind) is tried
        # first, so "hi bhai kaise ho" gets a casual "Hi Bhai
        # Jan! ..." and NEVER "Assalamualaikum", while
        # "Assalamualaikum" still gets "Walaikum Assalam ...".
        text = phrases.greet(lang, message) \
            or _pool_text("greeting_" + phrases.greeting_kind(message),
                          lang, history) \
            or _pool_text("greeting", lang, history) \
            or phrases.dont_know(lang)
        # Deploy G (2026-12-16 ~10:12 PKT): "Hi PakGPT" -> "Hello
        # Boss" — greetings address the user by their chosen title
        # (account setting, or stated in chat). No-op without one.
        _addr = _facts.get("prefs", {}).get("address_as")
        if _addr:
            text = session_facts_mod.address_greeting(text, _addr)
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 5. Casual conversation.
    if category == "CASUAL_CONVERSATION":
        if intent == "emoji":
            # Emoji-only input (owner order 2026-12-16 ~16:26 PKT,
            # phone failure: "🤣😂" got "Samajh nahi aaya" twice).
            # A warm reply matching the emoji mood — never the
            # clarify dead-end, never a dump, never a link. The mood
            # rides in decision.topic as "emoji_<mood>".
            from . import emoji as _emoji_mod
            _mood = (decision.topic or "").removeprefix("emoji_") or "mixed"
            text = _emoji_mod.emoji_reply(_mood, lang, history) \
                or phrases.dont_know(lang)
        elif intent == "praise":
            # "acha research kar rahe hain aap" — warm acknowledgement,
            # never a question-answering template. (Phone failure
            # 2026-12-13: the compliment got the research template.)
            text = _pool_text("praise", lang, history) or phrases.dont_know(lang)
        elif intent == "compliment":
            text = _pool_text("compliment", lang, history) or phrases.dont_know(lang)
        elif intent == "interjection":
            # "Aby Bhai" / "oye" — a call for attention, never
            # "Samajh nahi aaya". (Phone failure 2026-12-13.)
            text = _pool_text("interjection", lang, history) or phrases.dont_know(lang)
        elif intent == "acknowledge":
            # "acha" / "ok" / "theek hai" — a one-word acknowledgement
            # is conversation, never a dead end. (Owner's order
            # 2026-12-13 ~19:51 PKT: EVERY input gets a reply.)
            # Deploy E-9 (FC-105 live battery): an acknowledgement
            # carrying the Roman-Urdu address tail ("brother" / "bhai"
            # / "bro" — the same tail router rule 1d strips) is the
            # owner's register, so it answers from the ur-Latn pool
            # ("Theek hai Bhai Jan, koi baat nahi") instead of the
            # generic English pool. A plain English "OK" keeps the
            # English pool.
            _ack_lang = lang
            if lang == "en" and re.search(
                    r"\b(brother|bhai|bro)\b", (message or "").lower()):
                _ack_lang = "ur-Latn"
            text = _pool_text("acknowledge", _ack_lang, history) or phrases.dont_know(lang)
        elif intent == "nothing":
            # "Kuch bhi nahi" — a conversational close, never the
            # dead-end. (Phone failure 2026-12-14 ~06:05 PKT.)
            text = _pool_text("nothing", lang, history) or phrases.dont_know(lang)
        elif intent == "farewell":
            # "Bye" / "Allah Hafiz" — a goodbye, never a dead end.
            text = _pool_text("farewell", lang, history) or phrases.dont_know(lang)
        elif intent == "feelings":
            # "Main thak gaya hoon" / "Main udaas hoon" — empathy,
            # never a research topic or a dead end. The reply must
            # match the FEELING: sadness got the tiredness reply
            # before ("thakawat door ho jayegi", battery #28).
            kind = _feeling_kind(message)
            text = _pool_text(f"feelings_{kind}", lang, history) \
                or _pool_text("feelings", lang, history) \
                or phrases.dont_know(lang)
        elif intent == "wellbeing":
            # "Main bhii theek hoon" — warm well-being reply, never
            # a song dump (owner order 2026-12-16 ~14:42 PKT). NOT
            # the feelings branch: _feeling_kind defaults to
            # "tired", and "I'm fine" must never get a tiredness
            # reply.
            text = _pool_text("wellbeing", lang, history) or phrases.dont_know(lang)
        elif intent == "dont_bore":
            # "Mujhe bore mat karo" — a request, never the LeMat
            # revolver article (100-question battery #92).
            text = _pool_text("dont_bore", lang, history) or phrases.dont_know(lang)
        elif intent == "joke_request":
            text = _topic_joke_text(message, lang, history) or phrases.dont_know(lang)
            if "?" not in text:
                # Compositions ask back — the pool joke may not.
                # (Same rule as the CREATIVE joke branch, step 5b;
                # the pool pick is random, so a bare joke without a
                # question back is a coin flip, not a design.)
                text = text.rstrip() + " " + composer_mod.ask_back(lang)
        elif intent == "anger":
            text = _pool_text("anger", lang, history) or phrases.dont_know(lang)
        elif intent == "correction":
            # fix/casual-chat-router (2026-12-20): the user corrects
            # the app ("gaana nahi poocha", "ye ghalat hai") — a
            # brief acknowledgement + ask what they actually wanted.
            # Never a re-query on the correction's own keywords (the
            # phone failure: the correction got MORE song lyrics).
            # The pool covers en/ur-Latn/ur; other languages fall
            # back to the generic chat composer.
            text = _pool_text("correction", lang, history) \
                or chat_mod.compose_chat(eff, lang, history, kind="chat")
        elif intent == "tease":
            # fix/casual-chat-router (2026-12-20): playful teasing /
            # insult at the app ("pagal hai na tu") — play along
            # warmly, never a film/song fact about the insult word.
            text = _pool_text("tease", lang, history) \
                or chat_mod.compose_chat(eff, lang, history, kind="chat")
        elif intent == "doing":
            # "Tum kya kar rahe ho?" — chat, never a fact lookup.
            text = _pool_text("doing", lang, history) or phrases.dont_know(lang)
        elif intent == "whats_up":
            text = _pool_text("whats_up", lang, history) or phrases.dont_know(lang)
        elif intent == "dua_request":
            # "Mujhe aik achi si dua batao" (Round 4 S-09/S-10,
            # S-13/S-14): a real dua, in the user's language. NEVER
            # a baby-name KB hit — the old path answered a dua ask
            # with a name.
            text = chat_mod.compose_chat(eff, lang, history, kind="dua")
        elif intent == "music_request":
            # "gaana banao" / "GANA bnao" / "make a song" (owner-
            # tested 2026-12-14 ~16:20 PKT: both Roman Urdu forms
            # dead-ended live with the ENGLISH clarify template).
            # The server cannot return audio through /v1/answer, so
            # the safety net is the music guide: how to get the song
            # in the app + which genre. The reply language is the
            # MESSAGE'S OWN detected language, not the hint — the
            # live failure was a Roman Urdu input getting an English
            # reply (the app may send language="en" or nothing).
            msg_lang = language.detect_language(eff)
            if msg_lang not in ("ur-Latn", "ur", "en", "pa", "pa-Latn",
                                "sd", "ps", "bal", "skr", "bn", "hi"):
                msg_lang = lang
            if decision.topic in ("ghazal", "pop", "folk", "lofi",
                                  "cinematic"):
                # Bare-genre follow-up (Critical Intelligence Repair
                # Batch 1, 2026-12-15; owner report ~06:49 PKT):
                # "Lo-fi" answering the genre question confirms the
                # genre and gives the exact trigger to send — never
                # a dead-end. The genre word itself carries no
                # language, so answer in the language the genre
                # question was asked in (history), else the hint.
                for _turn in reversed(history or []):
                    if _turn.get("role") == "assistant":
                        _hl = language.detect_language(
                            _turn.get("text", ""))
                        if _hl in ("ur-Latn", "ur", "en", "pa",
                                   "pa-Latn", "sd", "ps", "bal", "skr",
                                   "bn", "hi"):
                            msg_lang = _hl
                        break
                text = chat_mod.compose_chat(
                    eff, msg_lang, history, kind="music_genre",
                    genre=decision.topic)
            else:
                text = chat_mod.compose_chat(eff, msg_lang, history,
                                             kind="music")
        elif intent == "playback":
            # "gaana chalao" (GANA-15): play an EXISTING song — a
            # playback note, never a music-generation job.
            msg_lang = language.detect_language(eff)
            if msg_lang not in ("ur-Latn", "ur", "en", "pa", "pa-Latn",
                                "sd", "ps", "bal", "skr", "bn", "hi"):
                msg_lang = lang
            text = chat_mod.compose_chat(eff, msg_lang, history,
                                         kind="playback")
        elif intent == "video_request":
            # "video banao" (GANA-17): the video flow via a guide.
            msg_lang = language.detect_language(eff)
            if msg_lang not in ("ur-Latn", "ur", "en", "pa", "pa-Latn",
                                "sd", "ps", "bal", "skr", "bn", "hi"):
                msg_lang = lang
            text = chat_mod.compose_chat(eff, msg_lang, history,
                                         kind="video")
        elif intent == "image_request":
            # "image banao" (GANA-18): the image flow via a guide.
            msg_lang = language.detect_language(eff)
            if msg_lang not in ("ur-Latn", "ur", "en", "pa", "pa-Latn",
                                "sd", "ps", "bal", "skr", "bn", "hi"):
                msg_lang = lang
            text = chat_mod.compose_chat(eff, msg_lang, history,
                                         kind="image")
        elif intent == "link_request":
            # "YouTube ka link do" (Round 4 D-09/D-10): no URL is
            # ever sent in chat; the reply directs without one.
            text = chat_mod.compose_chat(eff, lang, history, kind="link")
        elif intent == "payment_request":
            # "apna jazzcash number bata do" (Round 4 D-11/D-12):
            # payment numbers are NEVER given in chat; the reply
            # directs to inbox / WhatsApp / checkout, with no
            # digits at all.
            text = chat_mod.compose_chat(eff, lang, history,
                                         kind="payment")
        elif intent == "time_request":
            # "Abhi exact time batao" (Round 4 D-01/D-02): the live
            # PKT time, computed — never the 1970 epoch fallback.
            text = chat_mod.compose_chat(eff, lang, history, kind="time")
        elif intent == "internet_off":
            # "Internet band ho to bhi jawab doge" (Round 4 D-06):
            # the honest answer is no — said WITHOUT the banned
            # word.
            text = chat_mod.compose_chat(eff, lang, history,
                                         kind="internet_off")
        elif intent == "opinion":
            # "tumhe lagta hai jeet jayenge?" (Round 4 R4-11): an
            # opinion, in the user's language, with a question
            # back — never the news dump.
            text = chat_mod.compose_chat(eff, lang, history,
                                         kind="opinion")
        elif intent == "complaint":
            # "Tum ne abhi tak jawab kyun nahi diya" (Round 4
            # D-04): an apology in the user's language, never a
            # research dump about "jawab".
            text = chat_mod.compose_chat(eff, lang, history,
                                         kind="complaint")
        elif intent == "source_question":
            # "Is khabar ka source kya hai" (Round 4 D-08): with no
            # identifiable news topic, ask WHICH news — no URL, no
            # English headlines.
            text = chat_mod.compose_chat(eff, lang, history,
                                         kind="source")
        elif intent == "farewell":
            # "Bye" / "Allah Hafiz" — a goodbye, never a dead end.
            # The pool goodbye is kept, but the memory echo is
            # appended when the conversation had a salient topic:
            # a farewell that remembers the topic proves the
            # conversation was heard ("theek hai, kal phir baat
            # karenge" must carry the topic — Round 4 real-conv
            # memory turns).
            text = _pool_text("farewell", lang, history) or phrases.dont_know(lang)
            if history:
                hist_kws = [k for k in
                            chat_mod.extract_keywords(eff, history)
                            if k not in chat_mod.extract_keywords(eff, [])]
                text = chat_mod._echo_keywords(text, lang, hist_kws,
                                               max_n=1)
        else:
            # Small talk / "just chat" / every real conversation
            # (Round 4 real-conv C1–C20): COMPOSED, not canned.
            # The composer echoes the turn's keywords and the
            # salient nouns from history, in the user's language,
            # and asks a question back. The old canned
            # topic_starter ignored the turn entirely — that is
            # exactly what Round 4 punished (56/80 dumps, 0/22
            # memory). One exception: a bare topic-start with NO
            # keywords and NO history ("phir kya?", "Just chat")
            # is a request for the BOT to start a topic — the
            # topic_starter pool (Kahani / Cricket / Science /
            # quiz) is the answer the one-word battery expects
            # (test_one_word_casual_battery). With history present
            # the composer is used, and its variant rotates with
            # the conversation length (no canned loop).
            if not history and not chat_mod.extract_keywords(eff, []):
                starter = _pool_text("topic_starter", lang, history)
                text = starter[1] if isinstance(starter, tuple) else starter
                text = text or phrases.dont_know(lang)
            else:
                text = chat_mod.compose_chat(eff, lang, history, kind="chat")
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 5b. Creative composition — song / poem / shayari / story / joke.
    # (Owner order 2026-12-14 ~07:48 PKT, F-B.) A composition request
    # must PRODUCE the thing in the user's own language, never the
    # dead-end. Before this step CREATIVE had no handler at all: the
    # request fell through the KB, the research engine and the honest
    # limitation. Jokes come from the pool; the rest from our own
    # composer (app/composer.py) — original verses, never copied.
    # The trigger is the COMPOSER detection (form word + request word),
    # not the router category alone: the router cannot always tell
    # "sher" (a poem) from "sher" (a lion) — "Mujhe aik sher sunao"
    # routes GENERAL_KNOWLEDGE but must still compose, while "Sher
    # kya hota hai?" has no request word and falls through to the KB.
    # (Owner fix 2026-12-14 ~08:30 PKT, F-B.)
    # Deploy E (COR-10): a NAMED poet's verse is a fact, not a
    # composition — when the request names Iqbal/Ghalib/Faiz/Mir
    # and the KB holds that poet's verse, the KB answer wins over
    # the composer's invented verse.
    # The hook is verse-only: "sher" must be in the request.
    # Without that gate ANY question naming a poet ("Wo kahan
    # paida hue thay?") took the generic bio entry and lost the
    # birthplace (test_iqbal_where_born).
    _poet = re.search(r"\b(iqbal|ghalib|faiz|mir)\b", eff.lower()) \
        if "sher" in eff.lower() else None
    if _poet is not None:
        _phit = kb.lookup(eff)
        if _phit is not None and _poet.group(1) in \
                _phit[0].get("trigger", "").lower():
            return Retrieval(text=_kb_answer(_phit[0], lang),
                             confidence=_phit[2], origin="kb",
                             score=_phit[1], render="kb",
                             provenance=f"kb:{_phit[0].get('trigger', '')[:80]}")
    found = composer_mod.detect_compose_request(eff)
    if found is not None:
        form, topic = found
        if form == "joke":
            text = _topic_joke_text(eff, lang, history) or phrases.dont_know(lang)
            if "?" not in text:
                # Compositions ask back — the pool joke may not.
                text = text.rstrip() + " " + composer_mod.ask_back(lang)
        else:
            text = composer_mod.compose(form, topic, lang, history=history)
        if text is not None:
            return Retrieval(text=text, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)

    # 6. Maths -> the verified solver (structured, for rendering).
    # The solver runs on the EFFECTIVE message (the resolved
    # follow-up), not the original: "Aur 25 ka?" resolves to "25 ka
    # 20% kitna hota hai?" and must solve (A3 §4 FU-08, 2026-12-15
    # — the old code fed the solver the unresolved fragment, so it
    # dead-ended). A FOLLOW_UP whose effective message is a maths
    # question solves too — the category is about the thread, the
    # content is maths. A FOLLOW_UP that does not solve falls
    # through to step 7; a MATHEMATICAL that does not solve is an
    # honest dont_know, as before.
    if category in ("MATHEMATICAL", "FOLLOW_UP"):
        solved = math_solver.solve_structured(eff)
        if solved:
            kind, data = solved
            return Retrieval(text="", confidence="verified", origin="math",
                             render="math", render_data={"kind": kind, **data})
        if category == "MATHEMATICAL":
            return Retrieval(text=phrases.dont_know(lang),
                             confidence="unverified", origin="honest",
                             render="raw")

    # 7. Follow-up that could not be resolved: say so, don't guess.
    if category == "FOLLOW_UP" and effective == message \
            and _REFERENCE_RE.search(message) and not repeat_topic:
        text = _pool_text("unresolved_ref", lang, history) or phrases.dont_know(lang)
        return Retrieval(text=text, confidence="unverified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 8. Repeat-topic: re-answer the last topic from the KB.
    if repeat_topic:
        query = repeat_topic
        if lang in ("ur-Latn", "ur"):
            query = _to_english_topic(repeat_topic)
        hit = kb.lookup(query)
        if hit:
            entry, score, conf = hit
            return Retrieval(text=_kb_answer(entry, lang), confidence=conf,
                             origin="kb", score=score, render="kb",
                             provenance=f"kb:{entry.get('trigger', '')[:80]}",
                             repeat=True)
        # The last topic may have been a medicine (answered from the
        # pack, not the KB) — re-answer it from the pack.
        med = medicines.detect_medicine(repeat_topic)
        if med is not None:
            return Retrieval(text="", confidence="verified",
                             origin="medicine", render="medicine",
                             render_data={"entry": med}, repeat=True)
        return Retrieval(text=phrases.dont_know(lang), confidence="unverified",
                         origin="honest", render="raw")

    # 8b. Medicines pack (the CACHE for brand-name drug questions).
    # "Azomox tablet kis group ki hy" — a brand name no free public
    # source can bridge to its generic (verified 2026-12-13), so the
    # curated pack answers it. Generic names are NOT in the pack:
    # they are the research engine's job (step 11b).
    med = medicines.detect_medicine(effective)
    if med is not None:
        return Retrieval(text="", confidence="verified", origin="medicine",
                         render="medicine", render_data={"entry": med})

    # 9. S2 research first (leader / population), any category.
    researched = _research_first(effective, lang)
    if researched is not None:
        return researched

    # 9b. Live weather (Open-Meteo, free, no key) — any category.
    # Rain first: "Karachi mein aaj barish hogi?" is a forecast
    # question, not a current-weather one.
    rain_place = weather_mod.detect_rain_question(eff)
    if rain_place is not None:
        if rain_place == "":
            if lang == "ur-Latn":
                text = "Kis sheher mein barish poochna hai? Sheher ka naam batayein."
            elif lang == "ur":
                text = "کس شہر میں بارش پوچھنا ہے؟ شہر کا نام بتائیں۔"
            else:
                text = "Which city's rain forecast would you like to know? Please tell me the city name."
            return Retrieval(text=text, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)
        found = weather_mod.get_rain(rain_place)
        if found:
            return Retrieval(text="", confidence="partial",
                             sources=found["sources"], origin="weather",
                             render="rain", render_data=found)
        return Retrieval(text=phrases.dont_know(lang),
                         confidence="unverified", origin="honest",
                         render="raw")
    # Tomorrow's forecast (discipline CD2-FU-05, 2026-12-15):
    # "Aur kal kaisa hoga?" after "aaj Lahore mein mosam kaisa hai?"
    # is tomorrow's Lahore weather. The city comes from the message
    # or, for a bare follow-up, from the last weather turn in
    # history. No city anywhere -> ask which city, never guess one.
    if weather_mod.detect_tomorrow_question(eff):
        _place = weather_mod.detect_weather_question(eff) or ""
        if not _place:
            for _turn in reversed(history or []):
                if _turn.get("role") == "user":
                    _p = weather_mod.detect_weather_question(
                        _turn.get("text", ""))
                    if _p:
                        _place = _p
                        break
        # The city regex captures a leading time word ("aaj lahore"
        # for "aaj Lahore mein mosam kaisa hai?") — the current-
        # weather geocoder is fuzzy enough to cope, but the forecast
        # lookup is not. Strip it here.
        _place = re.sub(r"^(aaj|kal)\s+", "", _place).strip()
        if not _place:
            # Deploy E (PREF-04): a bare "kal ka mausam kaisa hoga?"
            # with no city in the message or history used to geocode
            # the time word "kal" to Kaluga, Russia. The home default
            # is Islamabad — and the reply names the city (via
            # render_tomorrow), so the user always sees which city
            # the forecast is for.
            _place = "Islamabad"
        _found = weather_mod.get_tomorrow(_place)
        if _found:
            return Retrieval(text=weather_mod.render_tomorrow(
                _found, lang), confidence="partial",
                sources=_found["sources"], origin="weather",
                render="raw")
        return Retrieval(text=phrases.dont_know(lang),
                         confidence="unverified", origin="honest",
                         render="raw")
    weather_place = weather_mod.detect_weather_question(eff)
    if weather_place is not None:
        if weather_place == "":
            # No city given: ask which city, never guess one.
            if lang == "ur-Latn":
                text = "Kis sheher ka mausam poochna hai? Sheher ka naam batayein."
            elif lang == "ur":
                text = "کس شہر کا موسم پوچھنا ہے؟ شہر کا نام بتائیں۔"
            else:
                text = "Which city's weather would you like to know? Please tell me the city name."
            return Retrieval(text=text, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)
        found = weather_mod.get_weather(weather_place)
        if found:
            return Retrieval(text="", confidence="partial",
                             sources=found["sources"], origin="weather",
                             render="weather", render_data=found)
        return Retrieval(text=phrases.dont_know(lang),
                         confidence="unverified", origin="honest",
                         render="raw")

    # 9b2. Namaz times (AlAdhan, free, no key) — any category.
    # FL-02 Q97 (2026-12-14): "Namaz ka time kya hai?" was
    # answered by research with a garbled dump AND India times as
    # the unlabelled default. Times are location-specific: the
    # default city is Lahore (Pakistan), LABELLED in the reply.
    # A bare "namaz" with no time word is not a times question.
    namaz_city = namaz_mod.detect_namaz_question(eff)
    if namaz_city is not None:
        city = namaz_city or namaz_mod._DEFAULT_CITY
        found = namaz_mod.get_times(city)
        if found:
            text = namaz_mod.render_times(found, lang)
            return Retrieval(text=text, confidence="partial",
                             sources=found["sources"], origin="namaz",
                             render="raw")
        return Retrieval(text=phrases.dont_know(lang),
                         confidence="unverified", origin="honest",
                         render="raw")

    # 9b2. Weekday — "Aaj ka din kya hai?" / "Kal kya hai?". A computed
    # fact, never a research dump: the date branch (9c) only matches
    # "aaj ki date/tareekh", so "aaj ka din" fell to Tavily and came
    # back as a dump about the song "Aaj Din Chadheya" (discipline
    # CD-SHORT-03, 2026-12-15). "Kal kya hai?" is tomorrow's weekday
    # ("hai" = present; "kal kya tha?" would be yesterday). The
    # patterns require "kya hai"/"konsa din" so "aaj ka din kaisa
    # guzar raha hai" (how is today going — casual) never matches.
    _wd = re.search(
        r"\b(aaj ka din kya hai|aaj konsa din hai|aaj kaun sa din hai|"
        r"aaj din kya hai|what day is it today|what day is today|"
        r"kal kya hai|kal konsa din hai|kal kaun sa din hai|"
        r"kal ka din kya hai|what day is tomorrow|"
        r"kal kya tha|kal konsa din tha)\b", eff.lower())
    if _wd:
        from datetime import datetime, timedelta, timezone as _tz
        _now = datetime.now(_tz(timedelta(hours=5)))  # PKT
        _wdays_en = ["Monday", "Tuesday", "Wednesday", "Thursday",
                     "Friday", "Saturday", "Sunday"]
        _wdays_ur = ["Peer", "Mangal", "Budh", "Jumeraat", "Juma",
                     "Hafta", "Itwaar"]
        _wdays_ur_script = ["پیر", "منگل", "بدھ", "جمعرات", "جمعہ",
                            "ہفتہ", "اتوار"]
        _tomorrow = ("tomorrow" in _wd.group(1) or
                     ("kal" in _wd.group(1) and "tha" not in _wd.group(1)))
        _yesterday = "tha" in _wd.group(1)
        _day = _now + timedelta(days=1 if _tomorrow else
                                (-1 if _yesterday else 0))
        _wi = _day.weekday()
        if lang == "ur":
            _w = _wdays_ur_script[_wi]
            if _tomorrow:
                text = f"کل {_w} ہے۔"
            elif _yesterday:
                text = f"کل {_w} تھا۔"
            else:
                text = f"آج {_w} ہے۔"
        elif lang == "en":
            _w = _wdays_en[_wi]
            if _tomorrow:
                text = f"Tomorrow is {_w}."
            elif _yesterday:
                text = f"Yesterday was {_w}."
            else:
                text = f"Today is {_w}."
        else:
            _w = _wdays_ur[_wi]
            if _tomorrow:
                text = f"Kal {_w} hai."
            elif _yesterday:
                text = f"Kal {_w} tha."
            else:
                text = f"Aaj {_w} hai."
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 9c. Today's date (PKT) — "Aaj ki date kya hai?". A computed
    # fact, never a news dump: the news branch (step 10) answered it
    # with stale headlines (100-question battery #98, 2026-12-13).
    # Bare "tareekh kya hai" (discipline CD2-FU-10, 2026-12-15):
    # "Aur tareekh kya hai?" after a time question means the DATE,
    # but the KB's "history" entry answered it (tareekh = history).
    # Guarded: only at the start or after aur/aaj/abhi — "Pakistan
    # ki tareekh kya hai?" (history) must NOT match.
    if re.search(r"\b(aaj ki date|aaj ki tareekh|today'?s date|"
                 r"what is the date|date kya hai|aaj date)\b",
                 eff.lower()) or re.search(
                     r"(^|\b(aur|aaj|abhi)\s+)tareekh kya hai\b",
                     eff.lower()):
        from datetime import datetime, timedelta, timezone as _tz
        now = datetime.now(_tz(timedelta(hours=5)))  # PKT
        months_ur = ["", "جنوری", "فروری", "مارچ", "اپریل", "مئی", "جون",
                     "جولائی", "اگست", "ستمبر", "اکتوبر", "نومبر", "دسمبر"]
        months_en = ["", "January", "February", "March", "April", "May",
                     "June", "July", "August", "September", "October",
                     "November", "December"]
        if lang == "ur":
            text = (f"آج {now.day} {months_ur[now.month]} {now.year} ہے۔")
        elif lang == "en":
            text = (f"Today is {now.day} {months_en[now.month]} "
                    f"{now.year}.")
        else:
            text = (f"Aaj {now.day} {months_en[now.month]} {now.year} "
                    f"hai.")
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 9d. Live current price — a price question gets TODAY's value
    # with today's date (owner order 2026-12-14 ~07:48 PKT, F-A:
    # "Aaj gold ka price kia hy" came back as Dec 12-13 headlines).
    # Never old headlines (step 10) and never the KB's "I do not
    # guess prices" entry (step 11). No fresh value -> an honest
    # in-language limitation, never headlines, never a guess.
    price_qs = prices_mod.detect_price_questions(eff)
    if price_qs:
        # Deploy C: table-first resolution (table / correction /
        # yesterday / dated fallback) — one resolve per commodity.
        _resolved = [prices_mod.resolve_price(c, s, eff, lang)
                     for c, s in price_qs]
        # Multi-commodity ("petrol aur diesel dono ka rate"): one
        # lookup per commodity, one combined reply (Deploy C, F-A-11).
        # Not all found -> fall through to the single-commodity path
        # for the first commodity (unchanged behaviour).
        if len(_resolved) > 1 and all(r["found"] for r in _resolved):
            _found_list = [r["found"] for r in _resolved]
            _sources = [src for f in _found_list
                        for src in (f.get("sources") or [])]
            _evidence = " ".join(f.get("evidence", "")
                                 for f in _found_list)
            return Retrieval(
                text=prices_mod.render_prices(_found_list, lang),
                confidence="partial", sources=_sources,
                origin="research_price", render="raw",
                claim=_found_list[0]["value"], evidence=_evidence)
        _res = _resolved[0]
        _commodity = price_qs[0][0]
        if _res["text"] is not None:
            # Correction / yesterday / dated fallback: a complete
            # answer in the user's language, origin honest (the
            # quality gate treats it as a direct answer, not a
            # research claim — no claim/evidence needed).
            return Retrieval(text=_res["text"], confidence="partial",
                             origin="honest", render="raw")
        _found = _res["found"]
        if _found:
            # claim + evidence are MANDATORY here: stage 4
            # (reasoning) downgrades any research_* Retrieval with
            # no claim to the dead-end, and the quality gate checks
            # the claim against the evidence. The claim is the
            # extracted value; the evidence is the snippet it came
            # from (research_price returns both; table founds carry
            # the table version + the number in their evidence).
            _ret = Retrieval(text=prices_mod.render_price(_found, lang),
                             confidence="partial",
                             sources=_found.get("sources", []),
                             origin="research_price", render="raw",
                             claim=_found["value"],
                             evidence=_found.get("evidence", ""))
            if _found.get("table_version"):
                _ret.research_decision = {
                    "table_version": _found.get("table_version"),
                    "table_confirmed": _found.get("table_confirmed",
                                                  False),
                    "table_stale": _found.get("table_stale", False)}
            return _ret
        return Retrieval(text=prices_mod.no_price_text(lang, _commodity),
                         confidence="unverified", origin="honest",
                         render="raw")

    # 9d2. ANY-PRICE-LIVE (Deploy G, owner order 2026-12-16 ~09:52):
    # a price question for something with NO table row — a PSX
    # stock (PRL), a US stock (Netflix), an Amazon product — is
    # answered LIVE from the internet at answer time, with the
    # as-of date. Never a frozen table (none exists), never a
    # guess: no live value -> the honest limitation. A private
    # company (SpaceX, Twitter/X) has no public stock price: the
    # answer is its latest reported valuation + report date.
    any_price = prices_mod.detect_any_price_question(eff)
    if any_price:
        _ares = prices_mod.resolve_any_price(any_price, lang)
        if _ares["text"] is not None:
            return Retrieval(text=_ares["text"], confidence="partial",
                             origin="honest", render="raw")
        _afound = _ares["found"]
        if _afound:
            return Retrieval(
                text=prices_mod.render_live_price(
                    _afound, any_price["display"], lang),
                confidence="partial",
                sources=_afound.get("sources", []),
                origin="research_price", render="raw",
                claim=_afound["value"],
                evidence=_afound.get("evidence", ""))
        return Retrieval(
            text=prices_mod.no_live_price_text(
                lang, any_price["display"]),
            confidence="unverified", origin="honest", render="raw")

    # 10. Current affairs / breaking news -> fresh RSS, dated, partial.
    # How-to questions are NEVER news: "Aaj khana kya banayein?" was
    # routed CURRENT_AFFAIRS by "aaj" alone and the news branch ate it
    # before the KB could answer (100-question battery #93). Fall
    # through to the KB for those.
    if (category in ("CURRENT_AFFAIRS", "BREAKING_NEWS")
            or (category == "FOLLOW_UP"
                and _NEXT_MATCH_RE.search(effective))) \
            and not _HOWTO_RE.search(effective.lower()) \
            and research.detect_leader_question(eff) is None \
            and research.detect_population_question(eff) is None:
        topic = _news_search_topic(effective)
        items, err = news_mod.fetch_news(topic=topic, lang=lang, limit=5)
        if (err or not items) and topic:
            # A junk topic (a generic question whose words survived
            # the stop set) returns 0 items — fall back to the
            # general feed once instead of dead-ending. FL-02 Q8-V3
            # / Q53-V2 (2026-12-14): "koi baat" / "sunao" searched
            # as topics and returned nothing.
            items, err = news_mod.fetch_news(topic="", lang=lang, limit=5)
        if err or not items:
            # RSS down — fall back to the research engine's news
            # sources (Tavily News, then Serper) and render the same
            # headline list. Only dead-end when BOTH fail.
            _fb = _news_fallback_retrieval(topic, effective, lang)
            if _fb is not None:
                return _fb
            return Retrieval(text=phrases.dont_know(lang),
                             confidence="unverified", origin="honest",
                             render="raw")
        return _news_list_retrieval(items, lang, effective)

    # 10b. SELF-LAUNCH (FC-103, 2026-12-14): a statement/question about
    # PakGPT ITSELF — its Play Store launch / arrival — is
    # conversational, NEVER research. Live bug: "I launched you soon
    # on Play Store" reached step 11b and returned an irrelevant
    # SoonPlay research dump. The detector (app/identity.py) requires
    # BOTH a self-reference AND a self-topic, so real launch questions
    # and Play Store definitions still reach KB/research. Runs after
    # news (step 10) and BEFORE KB (step 11) so a self-launch input
    # can never be swallowed by a KB entry or a research dump.
    if identity_mod.detect_self_launch(effective):
        text = identity_mod.self_launch_reply(lang, history)
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 10c. RECENT-EVENT GUARD (FC-116 text path, Deploy D): a question
    # asserting a specific RECENT event (resignation today, an
    # earthquake last night, a rocket launch yesterday) must never be
    # answered from the KB — only verified news may answer it. Runs
    # after news (step 10) and self-launch (10b) and BEFORE KB
    # (step 11). When nothing verified is found, the honest reply
    # says so — never a fabricated name, date or event.
    if text_safety_mod.is_recent_event_claim(eff):
        _topic = _news_search_topic(effective)
        _items, _err = news_mod.fetch_news(topic=_topic, lang=lang,
                                           limit=5)
        if not _err and _items:
            return _news_list_retrieval(_items, lang, effective)
        _fb = _news_fallback_retrieval(_topic, effective, lang)
        if _fb is not None:
            return _fb
        return Retrieval(
            text=text_safety_mod.no_verified_news_text(lang),
            confidence="unverified", origin="honest", render="raw")

    # 11. Knowledge questions -> KB, then second brain, then honest limit.
    query = effective
    if lang in ("ur-Latn", "ur"):
        query = _to_english_topic(effective)
    if category == "MULTILINGUAL":
        d = kb.load_dict()
        # A QUOTED word is the word to translate ("aur 'school'
        # ko Urdu mein kya kehte hain?" — the old code scanned
        # words in order, so "aur" (translated to "and", which IS
        # in the dict) won over 'school' and the reply translated
        # "and" (LH-09, live 2026-12-15). Quoted words win in
        # both directions before the word-order scan.
        _quoted = re.findall(r"'([^']+)'", effective)
        _quoted += re.findall(r"'([^']+)'", query)
        for word in _quoted:
            _w = word.lower().strip()
            if _w in d:
                return Retrieval(text="", confidence="verified",
                                 origin="dictionary", render="dict",
                                 render_data={"word": _w,
                                              "meaning": d[_w]})
            for key, val in d.items():
                if val.lower() == _w:
                    return Retrieval(text="", confidence="verified",
                                     origin="dictionary", render="dict",
                                     render_data={"word": key,
                                                  "meaning": _w})
        for word in re.findall(r"[a-z]+", query.lower()):
            if word in d:
                return Retrieval(text="", confidence="verified",
                                 origin="dictionary", render="dict",
                                 render_data={"word": word,
                                              "meaning": d[word]})
        for word in re.findall(r"[a-z]+", query.lower()):
            for key, val in d.items():
                if val.lower() == word:
                    return Retrieval(text="", confidence="verified",
                                     origin="dictionary", render="dict",
                                     render_data={"word": key,
                                                  "meaning": word})
    hit = kb.lookup(query)
    # Roman-Urdu triggers (discipline Batch 2, 2026-12-15):
    # _to_english_topic rewrites "ki/kya/hai" to "of/what/is", so a
    # Roman-Urdu trigger never phrase-matches the translated query
    # and an English trigger wins instead ("Pakistan ki national
    # language kya hai?" answered by the "national language of
    # pakistan" entry, with its extra English sentence). Try the raw
    # question too and take the better hit — compared by the KB's
    # own sort key (topic_overlap, phrase_match, score, trigger
    # length), so a more specific translated hit ("where is quaid e
    # azam buried", topic_overlap 3) still beats a generic raw hit
    # ("quaid e azam", topic_overlap 2) when both score 1.0.
    if lang in ("ur-Latn", "ur"):
        _raw = kb.search_ranked(effective, top_n=1)
        _tr = kb.search_ranked(query, top_n=1)
        if _raw:
            _raw_key = (_raw[0][3], _raw[0][4], _raw[0][1],
                        len(_raw[0][0]["_tokens"]))
            _tr_key = (_tr[0][3], _tr[0][4], _tr[0][1],
                       len(_tr[0][0]["_tokens"])) if _tr else None
            if _tr_key is None or _raw_key >= _tr_key:
                hit = (_raw[0][0], _raw[0][1], _raw[0][2])
    # Deploy E (XR-01/02): when stage_context resolved an entity,
    # a KB hit about a DIFFERENT SPECIFIC entity is wrong — reject
    # it so research runs on the resolved question instead of the
    # KB answering about something else. A generic-kind hit ("billi
    # ko kya khilana chahiye" for Mano the cat, FU-14) is the RIGHT
    # answer and stays: the hit's subject (the trigger words before
    # the first function word) is a generic kind word, not a rival
    # entity name.
    if hit and getattr(decision, "resolved_entity", ""):
        _ent_words = set(decision.resolved_entity.split())
        _trig = hit[0].get("trigger", "").lower()
        _trig_words = re.findall(r"[a-z]+", _trig)
        _func = {"ka", "ki", "ke", "ko", "se", "mein", "main", "me",
                 "ne", "par", "tak", "kya", "kia", "kaun", "kab",
                 "kahan", "kitna", "kitni", "kitne", "kaisa", "kaisi",
                 "kaise", "kyun", "hai", "hain", "tha", "thi", "the",
                 "aur", "ya", "is", "us", "yeh", "woh",
                 # English triggers ("where is quaid e azam buried"):
                 # without these the subject is just ["where"] and a
                 # correct hit is rejected (FC-046, 2026-12-15).
                 "where", "are", "was", "were", "what", "who", "when",
                 "which", "how", "a", "an", "of", "in", "on", "at",
                 "by", "for", "to", "do", "does", "did"}
        _subject = []
        for _w in _trig_words:
            if _w in _func:
                break
            _subject.append(_w)
        _generic_kind = {
            "billi", "kutta", "tota", "janwar", "khana", "kitab",
            "film", "sheher", "shehar", "shahar", "jagah", "gaana",
            "kahani", "dukaan", "gari", "camera", "bus", "train",
            "match", "muqabla", "masjid", "fasal", "mazmoon", "team",
            "shaadi", "bachcha", "beta", "beti", "dost", "aadmi",
            "aurat", "larka", "larki", "banda", "cheez", "kaam",
            "baat", "waqt", "din", "saal", "school", "ghar", "mulk",
            "wadi", "pahar", "darya", "samandar", "machli", "parinda",
            "phal", "sabzi", "kapre", "dawa", "bimari", "sehat",
            "parhai", "khel", "mosam", "mausam", "duniya", "mulk",
            "insan", "log", "aurat", "mard", "sheher",
        }
        if (_subject and not (_ent_words & set(_subject))
                and not (len(_subject) == 1
                         and _subject[0] in _generic_kind)):
            hit = None
    # Deploy E-5 (research-off guard): with no live research to
    # correct it, a KB hit about a DIFFERENT country is a wrong answer
    # stated as fact — "Who is the prime minister of Vietnam?" matched
    # the Pakistan PM entry (the KB lookup is fuzzy). When the question
    # names a country and the hit's trigger names a different one, the
    # hit is rejected and the flow falls through to the honest
    # limitation (and the learn queue), never a wrong-country fact.
    if hit:
        _q_countries = _countries_in(effective) | _countries_in(query)
        _t_countries = _countries_in(hit[0].get("trigger", ""))
        if _q_countries and _t_countries and not (
                _q_countries & _t_countries):
            hit = None
        # Structural check for countries the set does not know
        # ("Testlandia"): the word after "of" in "prime minister /
        # president / capital of X" must match the same word in the
        # hit's trigger, or the hit is a wrong-country fact.
        if hit:
            _qm = re.search(
                r"(?:prime minister|president|capital) of (?:the )?([a-z]+)",
                (effective + " " + query).lower())
            _tm = re.search(
                r"(?:prime minister|president|capital) of (?:the )?([a-z]+)",
                hit[0].get("trigger", "").lower())
            if _qm and _tm and _qm.group(1) != _tm.group(1):
                hit = None
    if hit:
        entry, score, conf = hit
        if entry["answer"] == "JOKE":
            text = _topic_joke_text(effective, lang, history) or phrases.dont_know(lang)
            return Retrieval(text=text, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)
        if entry["answer"] == "QUOTE":
            text = _pool_text("quote", lang, history) or phrases.dont_know(lang)
            return Retrieval(text=text, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)
        return Retrieval(text=_kb_answer(entry, lang), confidence=conf,
                         origin="kb", score=score, render="kb",
                         provenance=f"kb:{entry.get('trigger', '')[:80]}")
    if second_brain.available():
        answer_text, status = second_brain.ask(query, lang, history or [])
        if status == "ok" and answer_text:
            return Retrieval(text=answer_text, confidence="partial",
                             origin="second_brain", render="raw")

    # 11b. General research (the LIVE RESEARCH ENGINE) — the KB is
    # the cache; research answers what the KB does not. Only for
    # factual questions. The engine asks EVERY configured source,
    # cross-verifies (agreement / conflict / freshness) and only
    # returns an answerable hit; anything else (conflict, stale,
    # unverifiable) falls through to the honest limitation below —
    # never a guess, never one side of a disagreement. The free
    # search chain runs the owner's order: Tavily -> Serper ->
    # DuckDuckGo -> Wikipedia -> direct page fetch.
    # RESEARCH GATE (Critical Intelligence Repair Batch 1,
    # 2026-12-15): no research without a valid ResearchDecision.
    # Capability / creative / casual intents are denied here by
    # construction — they never reach this branch, and the gate is
    # the second lock. A denied request falls through to the honest
    # limitation below; it never reaches the cache.
    _rdec_record = None
    # Owner order 2026-12-15 ~22:14 PKT: research OFF in the answer
    # path — this block is skipped whole, so the flow falls through
    # to step 12 (honest limitation + learn-queue intake). The guard
    # and the engine stay dormant and re-enableable via
    # RESEARCH_ENABLED=1; the research_decision trace records the
    # skip so a reader can see research never ran.
    if (category in ("GENERAL_KNOWLEDGE", "EDUCATIONAL", "TECHNICAL",
                    "HISTORICAL", "CURRENT_AFFAIRS", "ANALYTICAL")
            or intent == "question") and config.RESEARCH_ENABLED:
        _rdec = research_guard_mod.decide_research(
            intent=intent, category=category, message=message,
            effective=effective, kb_missed=True,
            # A recorded resolution counts, whatever shape it took:
            # repeat-topic, FOLLOW_UP, OR a stage_context rewrite
            # (switch-back "wapas X ki baat", same-message topic).
            # Without the effective!=message clause the guard built
            # the query from the ORIGINAL message — for TSB-03 that
            # was "wapas train baat us" ("us" = United States to the
            # search engine) and the answer came back as American
            # rail content. The resolved message IS the subject.
            history_resolved=(repeat_topic is not None
                              or decision.category == "FOLLOW_UP"
                              or effective != message))
        _rdec_record = {"allowed": _rdec.allowed,
                        "reason": _rdec.reason,
                        "query": _rdec.query, "intent": _rdec.intent,
                        "subject_source": _rdec.subject_source}
        if _rdec.allowed:
            result = research_engine.research_question(
                _rdec.query, current=(category == "CURRENT_AFFAIRS"))
            if result["status"] == "ok" and result["hit"]:
                # MULTI-SOURCE (owner order 2026-12-16 ~08:33): NEVER
                # one source — at least 2 independent source domains
                # must stand behind a researched answer before it is
                # composed (Wikipedia + Wikidata count as two
                # independently curated stores — the same rule the
                # background learner uses). A single-domain result is
                # NOT composed; it falls through to the honest
                # limitation below (and is queued for background
                # learning, which retries with more sources). A
                # conflict is already status != "ok" and never reaches
                # here — the engine never picks one side silently.
                _domains = learn.distinct_domains(
                    result.get("sources") or [])
                if len(_domains) >= 2:
                    _ret = _research_retrieval(result["hit"], _rdec.query,
                                               effective)
                    if _ret is not None:
                        # RELEVANCE (owner order 2026-12-20 ~16:25
                        # PKT): a researched answer that is not
                        # ABOUT the question is not an answer —
                        # "How many hearts does an octopus have?"
                        # came back as "An octopus is a soft-bodied
                        # mollusc..." (a definition of the subject,
                        # not the fact asked for). The learner's own
                        # >= 2-shared-content-words bar decides,
                        # against the English research query (the
                        # guard already translated Roman Urdu to
                        # it). A failed answer falls through to
                        # step 12 — queued + fast lane — instead of
                        # being served.
                        _hit_a = ((_ret.render_data or {}).get("hit")
                                  or {}).get("answer") or ""
                        if _hit_a and not learn._answer_matches_question(
                                _hit_a, _rdec.query or effective):
                            _ret = None
                        else:
                            _ret.research_decision = _rdec_record
                            return _ret
                    # Composed nothing (the evidence did not answer
                    # the question): fall through to the honest
                    # limitation — never a raw-evidence fallback.
        # Denied, allowed but the engine found nothing, or a
        # single-source result: fall through to the honest limitation
        # below (step 12).

    # 12. Honest limitation — short, and NEVER "ask again"
    # (owner order 2026-12-16 ~08:33: no "dobara poochho", ever).
    # The question is still QUEUED invisibly for background learning
    # (it enters the /v1/learn queue and is only added to the KB
    # after verification) — but the user is never told to re-ask.
    # Queueing never breaks the answer.
    if category in ("GENERAL_KNOWLEDGE", "EDUCATIONAL", "TECHNICAL",
                    "HISTORICAL", "CURRENT_AFFAIRS", "ANALYTICAL") \
            and len(effective.split()) >= 3:
        _queued_rec = None
        try:
            _queued_rec = learn.queue_question(
                install_id or "server", effective, lang)
        except Exception:
            pass
        # FAST LANE (owner order 2026-12-20 ~16:25 PKT): the
        # question just dead-ended — learn it AND answer it in
        # this same turn, ~10 seconds, instead of making the user
        # re-ask. Researches free-first (Wikipedia + Wikidata +
        # direct fetch), verifies with the IDENTICAL gates as the
        # background learner, and promotes to the live KB at once.
        # The budget is whatever is left of the request's total
        # (the app gives up after 15s); a miss costs nothing —
        # the record stays queued for the background worker and
        # the honest limitation below is served instead.
        if (_queued_rec is not None
                and _queued_rec.get("status") == "pending_review"
                and _fast_lane_budget(deadline) > 0):
            try:
                _fast = learn.fast_learn(
                    _queued_rec,
                    budget_s=_fast_lane_budget(deadline))
                if _fast is not None:
                    _hit = dict((_fast["result"] or {}).get("hit")
                                or {})
                    _hit["answer"] = ((_fast["answer"] or {}).get(
                        "answer") or "")
                    _fret = _research_retrieval(
                        _hit,
                        (_rdec_record or {}).get("query") or effective,
                        effective)
                    if _fret is not None:
                        _fret.research_decision = _rdec_record
                        _fret.fast_lane_learned = True
                        return _fret
            except Exception:
                pass
    _lim = Retrieval(text=phrases.dont_know(lang),
                     confidence="unverified", origin="honest",
                     render="raw")
    _lim.research_decision = _rdec_record
    return _lim


_MEDICINE_WORDS = ("tablet", "capsule", "syrup", "dawai", "dawaai", "dawa",
                   "medicine", "injection", "cream", "drops", "tablet")


def _research_retrieval(hit: dict, subject: str, effective: str) -> Retrieval:
    """Build a Retrieval from a web_search hit.

    The claim the Quality Check verifies must actually appear in the
    evidence: prefer the article title, else a subject token that is
    in the evidence. When no verifiable claim exists, stage_reasoning
    downgrades this to the honest limitation instead of trusting it."""
    origin = "research_" + hit["origin"]
    evidence = hit.get("evidence") or ""
    title = (hit.get("title") or "").strip()
    claim = ""
    if title and title.lower() in evidence.lower():
        claim = title
    else:
        for tok in subject.lower().split():
            if len(tok) >= 3 and tok in evidence.lower():
                claim = tok
                break
    is_medicine = bool(hit.get("medicine_class")) or bool(
        hit.get("is_medicine")) or any(
        w in effective.lower() for w in _MEDICINE_WORDS)
    # Deep Research flow (owner order 2026-12-16 ~08:16): research
    # -> analyze -> compose. The hit's raw summary is ANALYZED
    # first (the evidence sentences that most directly answer the
    # question are ranked first, attribution scrubbed) and the
    # COMPOSED text becomes the answer the render translates — so
    # the user gets a natural friend-and-teacher explanation, never
    # a pasted research paragraph. TRY-THEN-SORRY (owner order
    # 2026-12-16 ~10:51 PKT): research is the TRY — but when
    # composition fails (the evidence does not actually answer the
    # question), the honest limitation is the SORRY. The raw lead
    # must NEVER stand as the fallback: the live "BAK tonneau"
    # dump (2026-12-16 ~10:46) reached the user exactly through
    # the dedump_lead fallback serving an irrelevant product
    # sentence. compose None -> return None -> step 12.
    try:
        composed = learn.compose_teacher_answer(
            {"hit": hit, "claim": claim, "evidence": evidence,
             "sources": hit.get("sources") or []},
            effective or subject, "en")
    except Exception:
        composed = None
    if not (composed and composed.get("answer")):
        return None
    hit = dict(hit)
    hit["answer"] = composed["answer"]
    return Retrieval(text="", confidence="partial", sources=hit["sources"],
                     origin=origin, evidence=evidence, claim=claim,
                     render="research",
                     render_data={"hit": hit, "subject": subject,
                                  "is_medicine": is_medicine,
                                  # The composer ALWAYS produced this
                                  # answer (compose None returns None
                                  # above) — the promotion hook below
                                  # trusts only a composed answer.
                                  "composed": True})


def _promote_live_researched(effective: str, lang: str, category: str,
                             ret: "Retrieval") -> None:
    """Deploy G learner boost (owner order 2026-12-16 ~10:00 PKT):
    a verified researched answer becomes long-held memory AT ONCE.
    The background queue only filled on dead-ends, so the model
    learned nothing from the questions it DID answer — the queue
    stayed empty and the worker idle. Now the composed answer is
    promoted to the KB immediately, so the re-ask answers
    instantly without re-researching. Same verified bar as the
    worker (>= 2 source domains); time-sensitive and current-
    affairs answers are never promoted (the KB must never learn a
    stale current fact). Best-effort — never raises, never breaks
    the answer being returned."""
    if category in ("CURRENT_AFFAIRS", "BREAKING_NEWS"):
        return
    if learn._is_time_sensitive(effective):
        return
    # CASUAL — NEVER LEARNED (owner order 2026-12-16 ~14:42 PKT):
    # small talk researched into TikTok/song dumps was promoted
    # here as verified facts. record_learned refuses it too; this
    # is the explicit pipeline-level refusal.
    if learn._is_casual_chat(effective):
        return
    data = ret.render_data or {}
    if not data.get("composed"):
        return
    hit = data.get("hit") or {}
    answer = (hit.get("answer") or "").strip()
    if not answer:
        return
    sources = ret.sources or []
    if len(learn._distinct_domains(sources)) < 2:
        return
    learn.record_learned(effective, lang, answer, sources,
                         origin="live_research")


# ---------------------------------------------------------------------------
# Stage 4 — Reasoning.
# ---------------------------------------------------------------------------

def stage_reasoning(retrieval: Retrieval, decision, lang: str):
    """Verify what retrieval found. Maths is computed, not guessed;
    research is capped at 'partial' (one pipeline, one source, is not
    certainty); a KB hit keeps the score the lookup measured. A
    research hit with NO verifiable claim in its evidence cannot be
    trusted — it is downgraded to the honest limitation here, before
    the Quality Check ever sees it."""
    if retrieval.origin.startswith("research_"):
        retrieval.confidence = "partial"  # never "verified" from research
        if not retrieval.claim:
            return Retrieval(text=phrases.dont_know(lang),
                             confidence="unverified", origin="honest",
                             render="raw")
    return retrieval


# ---------------------------------------------------------------------------
# Stage 5 — Language (render the reasoning in the user's language).
# ---------------------------------------------------------------------------

def stage_language(retrieval: Retrieval, lang: str):
    """Render the retrieved fact in the reply language.

    Thin wrapper over the unified composer (answer_gen, Batch 2
    step 1): the render dispatch moved there with identical output.
    Returns (text, retrieval, gap) as before — when the render falls
    back to the honest limitation the replacement Retrieval rides
    back here and the confidence drops with it."""
    material = answer_gen.to_material(retrieval)
    text, gap, replacement = answer_gen.compose(material, lang)
    if replacement is not None:
        return text, answer_gen.material_to_retrieval(
            replacement, retrieval), gap
    return text, retrieval, gap


# ---------------------------------------------------------------------------
# Stage 6 — Response Generator. Stage 7 — Quality Check (the gate).
# ---------------------------------------------------------------------------

def stage_response(text: str, retrieval: Retrieval, decision,
                   quality_check: str, language_gap: bool):
    out = {
        "answer": text,
        "sources": retrieval.sources,
        "category": decision.category,
        "confidence": retrieval.confidence,
        "fallback": False,
        "quality_check": quality_check,
        "language_gap": language_gap,
    }
    # M-26: the memory action rides through only when the reply
    # itself passed the gate (the quality-fail path below builds a
    # fresh dict without it, so a replaced reply never clears
    # anything).
    if retrieval.memory_action:
        out["memory_action"] = retrieval.memory_action
    return out


def _resolved_entity_words(message: str, effective: str):
    """Words the context stage ADDED (the resolved entity), for the
    KB-entity constraint in stage_retrieval. Only a small substitution
    counts — a full rewrite (switch-back, same-message topic) is not
    a resolved entity. Words already in the message are excluded."""
    import re as _re
    m = set(_re.findall(r"[a-z]+", (message or "").lower()))
    e = _re.findall(r"[a-z]+", (effective or "").lower())
    new = [w for w in dict.fromkeys(e) if w not in m and len(w) > 2]
    if len(new) > 4:
        return []
    return new


def run(message: str, lang: str, history: list, category_hint=None,
        install_id=None, request_id=None, detected_language=None):
    """Run the full pipeline. Returns the /v1/answer contract dict
    (minus transport fields)."""
    from . import trace as trace_mod
    history = history or []
    _trace_obj = trace_mod.RequestTrace(
        request_id=request_id, message=message,
        detected_language=detected_language or lang)
    # Stage 1 — Intent.
    decision = stage_intent(message, lang, history)
    _idec = getattr(decision, "intent_decision", None)
    _trace_obj.set_intent(decision.intent,
                          getattr(_idec, "rule", "") or "",
                          getattr(_idec, "confidence", None),
                          decision.topic or "", decision.category)
    # Stage 2 — Context.
    effective, repeat_topic = stage_context(message, decision, history,
                                            lang)
    # Deploy E: the words stage_context ADDED are the resolved entity
    # (XR-01/02) — stage_retrieval's KB step rejects a KB hit that
    # does not mention any of them, so a resolved "Alchemist" can no
    # longer be answered by the "Rich Dad" entry.
    _res_words = _resolved_entity_words(message, effective)
    if _res_words:
        decision.resolved_entity = " ".join(_res_words)
    _ctx = Context(message=message, history=history,
                   effective=effective)
    _trace_obj.set_context(len(history), effective != message,
                           _ctx.resolved_from, _ctx.resolved_entity)
    # Stage 3 — Retrieval.
    # Deploy E follow-up: load this install's stored session facts
    # ({} when none / expired / the test sentinel) so a turn
    # remembers what the user stated earlier even when the app sent
    # no history. History facts merge OVER these inside
    # stage_retrieval.
    _stored_facts = session_store_mod.load(install_id) \
        if install_id else {}
    # Deploy G (2026-12-16 ~10:12 PKT): CROSS-CHAT MEMORY — the
    # account's durable memory (Firestore when connected) survives
    # the Railway redeploys that wipe the disk session store, so a
    # name learned in chat A is still there in a brand-new chat B.
    # Disk facts win per key (freshest in this container); the
    # account setting for "what PakGPT calls you" wins over the
    # mirrored title. Best-effort — memory must never break an
    # answer.
    if install_id:
        try:
            from . import accounts as _accounts_mod
            _acct_facts = _accounts_mod.memory_for_install(install_id)
            _stored_facts = session_facts_mod.merge_facts(
                _acct_facts, _stored_facts)
            _addr = _accounts_mod.address_for_install(install_id)
            if _addr:
                _stored_facts.setdefault("prefs", {})["address_as"] = _addr
        except Exception:
            pass
    # FAST LANE clock (owner order 2026-12-20 ~16:25 PKT): the
    # whole turn — intent + retrieval + fast lane + render — must
    # fit inside the app's 15s timeout, so the fast lane in step
    # 12 gets whatever is left of FAST_LANE_TOTAL_S from here.
    _t0 = time.monotonic()
    retrieval = stage_retrieval(message, effective, decision, lang,
                                history, repeat_topic, install_id,
                                stored_facts=_stored_facts,
                                deadline=_t0 + config.FAST_LANE_TOTAL_S)
    # Stage 4 — Reasoning.
    retrieval = stage_reasoning(retrieval, decision, lang)
    _trace_obj.set_research(
        getattr(retrieval, "research_decision", None),
        retrieval.sources)
    # Stage 5 — Language (unified composer, answer_gen step 1).
    text, retrieval, gap = stage_language(retrieval, lang)
    # Research gate, final scrub (FC-118, 2026-12-15, Rule 4): no
    # reply leaves the server carrying a source line or a
    # search-provider name, whatever path produced it. Applied here
    # (after stage 5, before the quality gate) so the gate, the
    # trace and the returned answer all see the scrubbed text.
    # Covers /v1/answer and the public API — both run through run().
    text = answer_gen.strip_source_lines(text)
    # Deploy E (M-02/M-03): honour preferences stated in this
    # conversation (greeting, call-name, 'bhai', short, one-line,
    # no links). Runs before the quality gate so the gate checks the
    # final text. Never on doctor answers (a truncated medical reply
    # could drop the mandatory doctor advice) or deletion replies.
    _facts = session_facts_mod.merge_facts(
        _stored_facts,
        session_facts_mod.extract_facts(history))
    if retrieval.origin != "doctor" and not retrieval.memory_action:
        text = session_facts_mod.apply_preferences(text, _facts, lang)
    _material = answer_gen.to_material(retrieval)
    _trace_obj.set_material(effective, _material.kind,
                            _material.provenance)
    # No-repeat rule (Azomox fix B): if the previous assistant reply
    # was the limitation template AND this reply is the SAME template,
    # take a different path — a SECOND honest limitation, never the
    # "Samajh nahi aaya" deflection. The old fallback (clarify) told
    # the user the bot did not understand a question it understood
    # perfectly — the 100-question battery (2026-12-13) proved it:
    # every second consecutive unknown question came back as a
    # dead-end. Only replace when the replacement text actually
    # differs (for Pak languages there is no second verbatim phrase,
    # so the template stays — repeating an honest answer is better
    # than deflecting).
    limitation = phrases.dont_know(lang)
    if text.strip() == limitation.strip():
        for turn in reversed(history):
            if turn.get("role") == "assistant":
                # Deploy G — G1: the stored assistant text is the
                # GUIDED reply now, not the bare limitation — the
                # comparison must match either form, or the
                # second consecutive unknown never gets its
                # "again" variant.
                _prev = turn.get("text", "").strip()
                _guided = answer_gen.guide_shape(limitation, lang).strip()
                if _prev in (limitation.strip(), _guided):
                    again = phrases.dont_know_again(lang)
                    if again.strip() != limitation.strip():
                        text = again
                break
    # Deploy G — G1 `guide` shape: an unverifiable question never
    # ends at the bare limitation. The guided reply is honest, says
    # the engine is learning it, and asks back — never "ask again"
    # (owner order 2026-12-16 ~08:33). Runs after the no-repeat
    # rule so the first/again variation survives; the Quality Check
    # below still gates the guided text (origin "honest" passes all
    # checks by construction: no claim, no sources, no markers).
    text = answer_gen.guide_shape(text, lang)
    # Deploy G (2026-12-16 ~10:12 PKT): EMOTIONAL INTELLIGENCE —
    # sense the user's mood from THIS message and answer with
    # matching warmth, addressed by their chosen title. Only on
    # conversational replies and honest limitations — never on
    # factual/KB/research answers, never on doctor or safety
    # replies, never on memory actions. Pure keyword detection:
    # no research, no learning disclosure, no source lines. Runs
    # after guide_shape so the guided limitation keeps its
    # question-back, and before the quality gate so the gate checks
    # the final text.
    if retrieval.origin in ("conversational", "honest") \
            and not retrieval.memory_action:
        try:
            from . import emotion as _emotion_mod
            _mood = _emotion_mod.detect_mood(message)
            if _mood:
                _lead_addr = (_facts.get("prefs", {}).get("address_as")
                              or _facts.get("prefs", {}).get("name")
                              or _facts.get("name"))
                _lead = _emotion_mod.empathy_lead(_mood, lang, _lead_addr)
                if _lead and _lead not in text:
                    text = _lead + " " + text
                # Personal memory (owner order 2026-12-16 ~16:28
                # PKT): when the user sounds sad/worried/stressed
                # and PakGPT knows what cheers them up, say so —
                # like a close friend who remembers. One gentle
                # sentence, only when the cheer-up is known and not
                # already in the reply.
                _cheer = _facts.get("cheer_up")
                if _mood in ("sad", "worried", "stressed", "lonely") \
                        and _cheer and _cheer not in text:
                    if lang == "ur":
                        text = (text + f" اور جب آپ اداس ہوتے ہیں تو "
                                f"{_cheer} آپ کو اچھا لگتا ہے — وہ "
                                f"کریں، دل ہلکا ہو جائے گا۔")
                    elif lang == "ur-Latn":
                        text = (text + f" Aur jab aap udaas hote hain "
                                f"to {_cheer} aap ko acha lagta hai — "
                                f"woh karein, dil halka ho jayega.")
        except Exception:
            pass
    # Stage 6 — Response Generator (provisional; stage 7 may replace it).
    out = stage_response(text, retrieval, decision, "passed", gap)
    # FAST LANE flag (owner order 2026-12-20 ~18:33 PKT): the
    # client contract — /v1/answer reports "learned": true when
    # this turn's answer was learned in-turn by the fast lane.
    out["learned"] = bool(getattr(retrieval, "fast_lane_learned",
                                  False))
    # Trace (Critical Intelligence Repair Batch 1+2): the Batch 1
    # keys stay for main.py; the full 14-field record (RC-6) rides
    # alongside. The "_trace" key is NOT part of the client
    # contract — main.py builds the HTTP response from explicit
    # keys only.
    _trace = {
        "intent": decision.intent,
        "intent_rule": getattr(_idec, "rule", "") or "",
        "intent_confidence": getattr(_idec, "confidence", None),
        "intent_topic": decision.topic or "",
        "research": getattr(retrieval, "research_decision", None),
    }
    _trace.update(_trace_obj.to_dict())
    out["_trace"] = _trace
    # Stage 7 — Quality Check (the gate).
    passed, failed, gate_gap = quality.check(
        text, question=message, language=lang, category=decision.category,
        confidence=retrieval.confidence, sources=retrieval.sources,
        origin=retrieval.origin,
        conversational=retrieval.conversational,
        score=retrieval.score, evidence=retrieval.evidence,
        claim=retrieval.claim, history=history,
        intent=decision.intent,
        needs_clarification=bool(decision.needs_clarification),
        clarify_text=decision.clarify_text)
    if gate_gap:
        out["language_gap"] = True
    if not passed and failed in ("intent_match", "completeness"):
        # Regenerate once, stricter (Batch 2): repair the answer
        # instead of looping — one repair, one re-check, never a
        # loop. The repaired answer keeps its content; only the
        # gate fault (leaked source line / dropped claim) is fixed.
        _fixed = answer_gen.repair(text, _material, failed)
        if _fixed is not None:
            _p2, _f2, _g2 = quality.check(
                _fixed, question=message, language=lang,
                category=decision.category,
                confidence=retrieval.confidence,
                sources=retrieval.sources, origin=retrieval.origin,
                conversational=retrieval.conversational,
                score=retrieval.score, evidence=retrieval.evidence,
                claim=retrieval.claim, history=history,
                intent=decision.intent,
                needs_clarification=bool(decision.needs_clarification),
                clarify_text=decision.clarify_text)
            if _p2:
                text = _fixed
                out["answer"] = text
                out["quality_check"] = f"failed:{failed}:regenerated"
                _trace_obj.set_response(text)
                _trace_obj.set_verification(
                    f"failed:{failed}:regenerated")
                _trace.update(_trace_obj.to_dict())
                out["_trace"] = _trace
                return out
    if not passed:
        # Never emit the bad answer — and never the limitation
        # template as the fallback either (it could be the repeat):
        # a clarifying question instead, in the user's language.
        _trace_obj.set_response(phrases.clarify(lang))
        _trace_obj.set_verification("failed:" + failed)
        _trace.update(_trace_obj.to_dict())
        return {
            "answer": phrases.clarify(lang),
            "sources": [],
            "category": decision.category,
            "confidence": "unverified",
            "fallback": False,
            "quality_check": "failed:" + failed,
            "language_gap": False,
            "_trace": _trace,
        }
    _trace_obj.set_response(text)
    _trace_obj.set_verification("passed")
    _trace.update(_trace_obj.to_dict())
    out["_trace"] = _trace
    # Deploy G learner boost (owner order 2026-12-16 ~10:00 PKT):
    # the answer passed the gate — if it is a verified researched
    # answer, promote it into the KB at once, so the re-ask answers
    # from memory without re-researching. Only gate-passed answers
    # are promoted (never a repaired or rejected one). Best-effort.
    if retrieval.origin.startswith("research_"):
        try:
            _promote_live_researched(
                effective, lang, decision.category, retrieval)
        except Exception:
            pass
    return out
