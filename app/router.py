"""Knowledge Router — PakGPT server (design §3.2, §3.3).

The router is NOT OpenRouter. It is PakGPT's own routing layer: it reads
the user's message (plus recent history) and decides, by SCORED signals,
which of the 16 categories applies and which source should answer.

Rules that fix the on-device engine's bugs (design §2, R1–R4):
- Scored signals, never positional if/else: highest score wins; ties and
  low confidence fall back to AMBIGUOUS (clarify) or GENERAL_KNOWLEDGE.
- The NEGATION check runs BEFORE any positive check: "Roadmap matt do"
  must never reach the learn-request branch (R4 — the bug the phone
  caught twice while the harness passed).
- No single-keyword retrieval: the router returns a topic + entities;
  retrieval scores whole-topic overlap (see kb.py), never one word.
- The router never calls an LLM and never fetches the web itself; it
  only selects which piece answers.
"""
import re
from dataclasses import dataclass, field

CATEGORIES = [
    "GENERAL_KNOWLEDGE", "CURRENT_AFFAIRS", "BREAKING_NEWS", "HISTORICAL",
    "CASUAL_CONVERSATION", "GREETING", "FOLLOW_UP", "ANALYTICAL",
    "MATHEMATICAL", "EDUCATIONAL", "TECHNICAL", "CODING", "CREATIVE",
    "MULTILINGUAL", "MIXED", "AMBIGUOUS",
]

# ---------------------------------------------------------------------------
# Signal word lists (lowercase, word-boundary matched).
# ---------------------------------------------------------------------------

_GREETING = [
    "hello", "hi", "hey", "salam", "assalamualaikum", "salaam", "aoa",
    "good morning", "good evening", "good afternoon", "how are you",
    "kaisay ho", "kaisa hai", "kaisy hain", "kya haal", "kia haal",
    "kya hall", "kia hall", "hall hain", "haal hain",
    "aap sunao", "how's it going",
    # Islamic greetings / acknowledgements (phone-proven 2026-12-13:
    # "Allhamdulliah" x2 was answered "samajh nahi aaya"). Spelling
    # variants included — users type them many ways.
    "alhamdulillah", "alhamdulliah", "allhamdulliah", "alhamdu lillah",
    "mashallah", "mashaallah", "masha allah", "jazakallah",
    "subhanallah", "inshallah", "inshaallah",
]
_COMPLIMENT = [
    "beautiful", "amazing", "awesome", "great", "wonderful", "bohat acha",
    "bahut acha", "bohat achay", "zabardast", "khoobsurat", "pyara",
    "love you", "you are looking", "looking so",
]
# Praise / acknowledgement — a compliment is conversation, never a
# question. Phone-proven 2026-12-13: "Bhai Jan acha research kr rhy
# Hain aap" was answered with the research-deflection template.
# Sarcasm is checked FIRST (tone.py, pipeline stage 1) so "aaj to aap
# bahut achha reply de rahe ho" stays sarcasm, not praise.
_PRAISE = ["acha research", "achha research", "acha jawab", "achha jawab",
           "sahi jawab", "bilkul sahi", "good job", "well done",
           "great work", "acha kaam", "achha kaam", "shabash",
           "bohat khoob", "bahut khoob", "aap bohat achay",
           "tum bohat achay", "aap bohat achay ho", "wah", "wah yaar",
           "kya baat", "kya baat hai", "maza aaya", "pasand aaya",
           "shukriya", "shukran", "thank you", "thanks", "bohat acha kaam",
           "aap ne acha", "aap ne achha", "acha reply", "achha reply",
           "behtareen", "umda", "lajawab"]
# Casual interjections — short messages that are conversation, not
# questions. Phone-proven 2026-12-13: "Aby Bhai" was answered
# "Samajh nahi aaya". Only matches SHORT messages (<= 3 words) so
# "Bhai Jan poochna ye hy..." never matches. Greetings ("salam bhai",
# "hello bhai") are NOT here — they route as GREETING.
_INTERJECTION = ["aby bhai", "aby", "oye", "oye bhai", "are bhai",
                 "aray bhai", "bhai jan", "ji bhai", "han bhai",
                 "haan bhai", "bhai", "jan", "sun", "suno", "batao",
                 "bolo"]
_JOKE = ["joke", "latifa", "funny", "hasao", "mazahiya", "make me laugh"]
_ANGER = ["bhar main jao", "bhaar mein jao", "shut up", "bakwas", "ghatiya",
          "stupid", "idiot", "naraz", "gussa", "kab sudhrogy", "sudhro"]
_SMALL_TALK = ["just chat", "casual chat", "bore ho raha", "bore ho raha hoon",
               "bored", "feeling bored", "i am bored", "i'm bored",
               "nothing", "nothing special", "just talking", "gupshup",
               "baat karte hain", "baat karni hai", "time pass",
               "tu btao", "tum batao", "tu batao", "aap batao", "btao bhai",
               "you tell me", "tum hi batao", "aap hi batao"]
# "What's up?" — a casual greeting of its own, never a KB question.
# Phone-proven 2026-12-13: "Bhai q ab kia hogya hy" was misrouted to a
# KB factual fallback. "q" is "kya" slang; the phrase must route casual.
_WHATS_UP = ["kya hua", "kia hua", "kya hogya", "kia hogya",
             "kya ho gaya", "kia ho gaya", "ab kia", "ab kya",
             "what happened", "what's up", "whats up", "q ab kia",
             "ab kia hogya", "ab kya hogya"]
_NEWS = ["news", "khabar", "khabrein", "latest news", "aaj ki khabar",
         "today's news", "taaza khabar", "headlines", "surkhiyan"]
_CURRENT = ["current", "aaj kal", "aaj", "abhi", "haal hi", "recent", "latest",
            "is waqt", "present", "today"]
_HISTORICAL = ["history", "tareekh", "tareekh batao", "who was", "when did",
               "in 19", "in 20", "pehle", "purana", "qadeem", "past"]
_MATH = ["calculate", "solve", "plus", "minus", "times", "divided", "percent",
         "hisab", "ginti", "jawab nikalo"]
_CODE = ["code", "python", "java", "javascript", "function", "program",
         "programming", "error", "bug", "debug", "write a program",
         "html", "css", "sql", "algorithm"]
_TECH = ["api", "server", "how does", "kaise kaam karta", "internet",
         "computer", "mobile", "app", "website", "software"]
_EDU = ["explain", "samjhao", "seekhna", "sekhna", "learn", "sikhao",
        "matlab", "meaning", "roadmap", "course",
        "parhao", "study"]
_CREATIVE = ["story", "kahani", "poem", "shayari", "ghazal", "nazm",
             "write a story", "kahaani", "song", "geet"]
_TRANSLATE = ["translate", "tarjuma", "meaning in", "meaning of",
              "in urdu", "in english", "urdu mein", "english mein"]
_ANALYTICAL = ["compare", "difference between", "farq", "pros and cons",
               "behtar", "analyse", "analyze", "should i", "which is better",
               "faida", "nuksan"]
_FOLLOWUP_WORDS = ["its", "his", "her", "their", "uska", "uski", "uska",
                   "iska", "iski", "yeh", "wo", "what about", "aur", "phir",
                   "aur batao", "us ka", "us ke", "aur us", "that", "this",
                   "it", "tell me more", "more about", "wahan", "wahaan",
                   "wahan ki", "wahan ka"]
# Weather words — a weather question must never be a greeting.
# Phone-proven 2026-12-13 (v1.16.14 live test): "Mausam kaisa hai?"
# matched the "kaisa hai" greeting phrase.
_WEATHER_WORDS = ["mausam", "mosam", "weather", "temperature", "barish",
                  "garmi", "sardi", "hawa", "badal", "dhoop", "thand"]
# Negation — checked BEFORE everything else (R4).
_NEGATION = ["matt do", "mat do", "nahi chahiye", "don't", "do not", "not",
             "nahi", "nhi", "na do", "band karo", "matlab nahi", "no roadmap",
             "no need", "chahiye nahi"]
_LEARN_WORDS = ["seekhna", "sekhna", "learn", "roadmap", "sikhao", "course",
                "seekhna hai", "parhna hai"]
_GIBBERISH_RE = re.compile(r"^(.)\1{3,}$")  # e.g. "bbbb", "hahaha" excluded below

# "Woh wala topic dobara samjhao" — repeat the last topic (engine #2,
# Context & Memory). The pipeline resolves it from history; the router
# only labels it FOLLOW_UP / repeat_topic.
_REPEAT_TOPIC_RE = re.compile(
    r"(dobara|phir se|again|repeat|dobara se)\s+(samjhao|batao|samjha|explain)"
    r"|(woh wala|wo wala|us|same|that|woh)\s+(topic|mawzu|mozu|wala)"
    r"|dobara samjhao|phir se samjhao|dobara batao", re.IGNORECASE)


@dataclass
class RouteDecision:
    category: str
    intent: str
    confidence: float
    topic: str = ""
    entities: list = field(default_factory=list)
    needs_research: bool = False
    needs_clarification: bool = False
    language: str = "en"


def _norm(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9 ]", " ", text.lower()) + " "


def _contains(norm: str, phrases) -> int:
    """Count how many phrases occur as WHOLE words/phrases.

    Word-boundary matching only — substring matching is a hijack bug:
    "hi" must never match "history", "his", or "him".
    """
    count = 0
    for p in phrases:
        if re.search(r"\b" + re.escape(p) + r"\b", norm):
            count += 1
    return count


def _has_negation(norm: str, raw_lower: str) -> bool:
    # "matt do" / "mat do" are the phone-proven negation traps.
    if "matt do" in raw_lower or "mat do" in raw_lower:
        return True
    return _contains(norm, _NEGATION) > 0


def _is_gibberish(text: str) -> bool:
    t = text.strip().lower()
    if len(t) < 2:
        return True
    if _GIBBERISH_RE.match(t.replace(" ", "")):
        return True
    # No vowels/letters that form words: mostly repeated chars or symbols.
    letters = re.sub(r"[^a-zA-Z]", "", t)
    if letters and len(set(letters)) <= 2 and len(letters) >= 4:
        return True
    return False


def _extract_topic(text: str) -> str:
    t = text.strip().lower()
    prefixes = [
        "tell me about ", "batao ", "what is ", "what are ", "who is ",
        "who was ", "what is the ", "what are the ", "which is ",
        "kya hai ", "kaunsa hai ", "kaun hai ", "ye kya hai ",
        "explain ", "samjhao ", "pakistan ki ", "pakistan ka ",
    ]
    for p in prefixes:
        if t.startswith(p):
            t = t[len(p):]
            break
    t = re.sub(r"[?.!]+$", "", t).strip()
    return t


def route(message: str, language: str, history: list) -> RouteDecision:
    """Score the message and return the routing decision.

    history: list of {"role": str, "text": str} — last turns, for
    follow-up detection only. Never stored.
    """
    raw = message or ""
    text = raw.strip()
    lower = text.lower()
    norm = _norm(lower)

    # 0. Empty / gibberish — never answer with a fact.
    if not text or _is_gibberish(text):
        return RouteDecision("AMBIGUOUS", "gibberish", 0.9,
                             needs_clarification=True, language=language)

    # 1. NEGATION FIRST (R4). A negated learn-request is a casual
    # acknowledgement, never a roadmap, never a topic.
    if _has_negation(norm, lower) and _contains(norm, _LEARN_WORDS) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "negated_learn_request",
                             0.95, language=language)

    # 1b. Repeat-topic ("woh wala topic dobara samjhao") — a follow-up
    # that re-asks the last topic. Needs history to resolve.
    if history and _REPEAT_TOPIC_RE.search(lower):
        return RouteDecision("FOLLOW_UP", "repeat_topic", 0.9,
                             topic=_extract_topic(text), language=language)

    # 1c. Casual interjection — a short message (<= 3 words) that is
    # only a call for attention ("Aby Bhai", "oye", "bhai jan").
    # Conversation, never a question, never "Samajh nahi aaya".
    # Praise wins over interjection: "Shukriya Bhai Jan" is a thanks,
    # not a call for attention (it contains "bhai jan" too).
    if len(text.split()) <= 3 and _contains(norm, _INTERJECTION) > 0 \
            and _contains(norm, _PRAISE) == 0:
        return RouteDecision("CASUAL_CONVERSATION", "interjection", 0.9,
                             language=language)

    scores: dict = {c: 0.0 for c in CATEGORIES}

    # 2. Scored signals.
    scores["GREETING"] += 3.0 * _contains(norm, _GREETING)
    # Weather guard: "Mausam kaisa hai?" is a weather question, not a
    # greeting — cancel the "kaisa hai" greeting hit when a weather
    # word is present.
    if _contains(norm, _WEATHER_WORDS) > 0:
        scores["GREETING"] = max(0.0, scores["GREETING"] - 3.0)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _WHATS_UP)
    if lower.strip() in ("hi", "hello", "hey", "salam", "aoa") or \
            lower.strip().startswith(("hi ", "hello ", "salam ")):
        scores["GREETING"] += 3.0
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _SMALL_TALK)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _COMPLIMENT)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _PRAISE)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _JOKE)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _ANGER)
    scores["BREAKING_NEWS"] += 3.0 * _contains(norm, ["breaking", "just happened", "abhi hua"])
    if "breaking" in lower:
        scores["BREAKING_NEWS"] += 2.0  # "breaking" beats generic news words
    scores["CURRENT_AFFAIRS"] += 2.0 * _contains(norm, _NEWS)
    scores["CURRENT_AFFAIRS"] += 2.0 * _contains(norm, _CURRENT)
    if "prime minister" in lower or "president" in lower:
        scores["CURRENT_AFFAIRS"] += 2.0
    scores["HISTORICAL"] += 2.0 * _contains(norm, _HISTORICAL)
    if lower.startswith(("who was", "when did")) or " in 19" in norm or " in 20" in norm:
        scores["HISTORICAL"] += 2.0  # past-tense question -> history wins
    scores["MATHEMATICAL"] += 3.0 * _contains(norm, _MATH)
    if re.search(r"\d\s*[\+\-\*/x%]\s*\d", lower) or re.search(r"\d+\s*(%|percent)\s*of", lower):
        scores["MATHEMATICAL"] += 4.0
    if re.search(r"\b\d+\s*x\s*[\+\-]\s*\d+\s*=\s*\d+", lower):
        scores["MATHEMATICAL"] += 4.0
    scores["CODING"] += 3.0 * _contains(norm, _CODE)
    scores["TECHNICAL"] += 2.0 * _contains(norm, _TECH)
    scores["EDUCATIONAL"] += 2.0 * _contains(norm, _EDU)
    scores["CREATIVE"] += 3.0 * _contains(norm, _CREATIVE)
    scores["MULTILINGUAL"] += 3.0 * _contains(norm, _TRANSLATE)
    if _contains(norm, _TRANSLATE) > 0 and any(
            lang in norm for lang in ("urdu", "english", "hindi", "arabic",
                                      "spanish", "french", "german",
                                      "chinese", "sindhi")):
        scores["MULTILINGUAL"] += 2.0  # translate/meaning + a named language
    if "roman urdu" in lower:
        scores["MULTILINGUAL"] += 4.0  # explicit "answer in Roman Urdu"
    scores["ANALYTICAL"] += 3.0 * _contains(norm, _ANALYTICAL)
    if lower.startswith("compare") or "difference between" in lower or \
            "which is better" in lower:
        scores["ANALYTICAL"] += 3.0  # comparison intent beats topic words

    # 3. Follow-up: short message + pronoun/reference + history present.
    if history and len(text.split()) <= 10 and _contains(norm, _FOLLOWUP_WORDS) > 0:
        scores["FOLLOW_UP"] += 4.0

    # 4. Mixed language: Urdu script + Latin, or Roman Urdu + English content words.
    if language == "ur" and re.search(r"[a-zA-Z]", text):
        scores["MIXED"] += 2.0
    if language == "ur-Latn" and _contains(norm, _NEWS + _CURRENT) > 0:
        scores["MIXED"] += 1.0

    # 5. Question shape -> general knowledge / educational default.
    # "What is / who is / which is" is a factual question: GENERAL_KNOWLEDGE
    # outranks EDUCATIONAL here (EDUCATIONAL wins for learn-requests like
    # "explain" / "seekhna", not for "what is").
    if lower.startswith(("what is", "what are", "who is", "who are",
                         "which is", "which are", "what's", "who's")):
        scores["GENERAL_KNOWLEDGE"] += 2.0
    if text.endswith("?") or lower.startswith(("what", "who", "which", "when",
                                               "where", "how", "why", "kya",
                                               "kaun", "kab", "kahan", "kis")):
        scores["GENERAL_KNOWLEDGE"] += 1.5
        scores["EDUCATIONAL"] += 1.0

    best = max(scores, key=lambda c: scores[c])
    best_score = scores[best]

    # 6. Low confidence / no signal -> AMBIGUOUS (clarify), not a guess.
    if best_score <= 0:
        if len(text.split()) <= 2:
            return RouteDecision("AMBIGUOUS", "unclear_short", 0.6,
                                 needs_clarification=True, language=language)
        return RouteDecision("GENERAL_KNOWLEDGE", "question", 0.5,
                             topic=_extract_topic(text), language=language)

    # Intent label from the winning category.
    intent_map = {
        "GREETING": "greeting",
        "CASUAL_CONVERSATION": "small_talk",
        "MATHEMATICAL": "math",
        "CODING": "coding",
        "CURRENT_AFFAIRS": "news_request",
        "BREAKING_NEWS": "news_request",
        "HISTORICAL": "question",
        "EDUCATIONAL": "learn_request" if _contains(norm, _LEARN_WORDS) > 0 else "question",
        "FOLLOW_UP": "follow_up",
        "ANALYTICAL": "analysis",
        "CREATIVE": "creative",
        "MULTILINGUAL": "translate",
        "TECHNICAL": "question",
        "MIXED": "question",
        "GENERAL_KNOWLEDGE": "question",
        "AMBIGUOUS": "unclear_short",
    }
    intent = intent_map.get(best, "question")
    # Refine casual intent.
    if best == "CASUAL_CONVERSATION":
        if _contains(norm, _JOKE) > 0:
            intent = "joke_request"
        elif _contains(norm, _PRAISE) > 0:
            intent = "praise"
        elif _contains(norm, _COMPLIMENT) > 0:
            intent = "compliment"
        elif _contains(norm, _ANGER) > 0:
            intent = "anger"
        elif _contains(norm, _WHATS_UP) > 0:
            intent = "whats_up"

    confidence = min(0.95, 0.55 + 0.1 * best_score)
    needs_research = best in ("CURRENT_AFFAIRS", "BREAKING_NEWS") or (
        best == "GENERAL_KNOWLEDGE" and _contains(norm, _CURRENT) > 0)
    return RouteDecision(
        category=best,
        intent=intent,
        confidence=round(confidence, 2),
        topic=_extract_topic(text),
        needs_research=needs_research,
        language=language,
    )
