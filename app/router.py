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

# Native-script greetings (Arabic / Gurmukhi / Bengali). _norm()
# strips non-Latin letters, so these live on the raw text (see 1a2).
_GREETING_SCRIPT = [
    # Arabic script — shared by Urdu, Sindhi, Pashto, Balochi, Saraiki.
    "السلام علیکم", "اسلام علیکم", "وعلیکم السلام", "السلام",
    "کیا حال ہے", "کیسے ہیں", "کیسے ہو",
    "ڪيئن آهيو", "ڪيئن آهين",  # Sindhi: how are you
    "څنګه یې", "څنګه يې",  # Pashto: how are you
    "چونے",  # Balochi: how are you
    "کیویں ہو", "کیویں ہن",  # Saraiki: how are you
    # Gurmukhi — Punjabi.
    "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ", "ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "ਕਿਵੇਂ ਹੋ", "ਕੀ ਹਾਲ ਹੈ",
    # Bengali.
    "আসসালামু আলাইকুম", "নমস্কার", "শুভ সকাল", "শুভ সন্ধ্যা",
    "শুভ দুপুর", "কেমন আছেন", "কেমন আছো",
]
_GREETING_SCRIPT_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(p) for p in _GREETING_SCRIPT) + r")\b")

_GREETING = [
    "hello", "hi", "hey", "salam", "assalamualaikum", "salaam", "aoa",
    "good morning", "good evening", "good afternoon", "how are you",
    "kaisay ho", "kaisa hai", "kaisy hain", "kya haal", "kia haal",
    "kya hall", "kia hall", "hall hain", "haal hain",
    "aap sunao", "how's it going", "aur sunao",
    "kaise hain", "kaise ho", "kese hain", "kese ho",
    "kaise hain aap", "aap kaise hain",
    # "Aaj ka din kaisa guzra?" — how was your day (100-question
    # battery #5: honest limitation before this).
    "kaisa guzra", "din kaisa", "din kaisa guzra",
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
    # 100-question battery 2026-12-13: "Mujhe aap pasand hain" was
    # answered with a Wikipedia village ("Pasand"); "Aap ki awaz achi
    # hai" got the honest limitation. Liking the AI / its voice is a
    # compliment, never a research topic.
    "pasand hain", "pasand hai", "pasand ho",
    "pasand karta hoon", "pasand karti hoon",
    "awaz achi", "awaz achi hai", "awaz bohat achi",
    "awaz bohat achi hai", "i like you", "like you",
]
# Feelings — tired, sad, sleepy, worried, hungry. Conversation, never a
# research topic ("Main thak gaya hoon" / "Main udaas hoon" got the
# dead-end / honest limitation in the 100-question battery).
_FEELINGS = ["thak gaya", "thak gayi", "thak gaya hoon", "thak gayi hoon",
             "tired", "neend nahi aa rahi", "neend aa rahi",
             "udaas", "udaas hoon", "pareshan", "tension hai",
             "tension ho rahi", "sad hoon",
             # Hunger (Round 2 continuation): "Mujhe bhook lagi hai"
             # got the dead-end — hunger is a feeling, not a fact.
             "bhook", "bhook lagi", "bhook lagi hai", "mujhe bhook",
             "bhuk", "bhookh", "bhook lag rahi", "bhook lag rahi hai",
             "hungry", "i am hungry", "i'm hungry"]
# "Don't bore me" — a request, not a topic. 100-question battery
# 2026-12-13: "Mujhe bore mat karo" was answered with the LeMat
# revolver article ("Bore Mat"). Never research this.
_DONT_BORE = ["bore mat karo", "bore na karo", "bore mat kro",
              "bore na kro", "bore mat karna", "bore na karna",
              "mujhe bore mat karo"]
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
           "behtareen kaam", "behtareen jawab", "behtareen ho",
           "tum behtareen", "aap behtareen", "bohat behtareen",
           "bahut behtareen", "kya behtareen",
           "umda kaam", "umda jawab", "lajawab kaam", "lajawab jawab"]
# Bare superlative adjectives — praise ONLY as a short standalone
# compliment ("Behtareen!"). Inside a longer message they are the
# superlative in a factual question ("Hunza ghoomne ka behtareen waqt
# kaun sa hai?" routed CASUAL/praise before this fix, 2026-12-14 —
# the KB never got the question). Never scored; only the short-message
# early rule (1a7) uses this list.
_PRAISE_ADJ = ["behtareen", "umda", "lajawab"]
# Casual interjections — short messages that are conversation, not
# questions. Phone-proven 2026-12-13: "Aby Bhai" was answered
# "Samajh nahi aaya". Only matches SHORT messages (<= 3 words) so
# "Bhai Jan poochna ye hy..." never matches. Greetings ("salam bhai",
# "hello bhai") are NOT here — they route as GREETING.
_INTERJECTION = ["aby bhai", "aby", "oye", "oye bhai", "are bhai",
                 "aray bhai", "bhai jan", "ji bhai", "han bhai",
                 "haan bhai", "bhai", "jan", "sun", "suno", "sunao", "suna",
                 "batao", "bolo"]
# One-word / short acknowledgements + confirmations — conversation,
# never a question, never "Samajh nahi aaya". Owner's order
# 2026-12-13 ~19:51 PKT: EVERY input gets a reply, even one word
# ("acha" -> "Theek hai, koi baat nahi"). Phone-proven that day:
# "acha", "ok", "theek hai", "sahi hai", "bilkul", "haan", "ji",
# "hmm" were all answered with the AMBIGUOUS dead-end. "acha theek
# hai" (3 words) must route casual too: it once went to research
# and came back as the film "Mahaul Theek Hai". Praise and
# interjection win over acknowledge where they overlap ("bilkul
# sahi" is praise; "haan bhai" is an interjection). This list is
# used ONLY by the short-message early rule (<= 3 words) — it is
# deliberately NOT scored, so a casual word at the start of a
# longer factual request ("theek hai, capital batao") can never
# steal the answer from GENERAL_KNOWLEDGE.
_ACKNOWLEDGE = [
    "acha", "achha", "accha", "acha ji", "acha acha", "acha theek hai",
    "theek hai", "theek he", "theek", "thk", "thk hai", "tk", "tk hai",
    "sahi hai", "sahi", "bilkul", "bilkul theek",
    "ok", "okay", "okey", "ok ji", "ok theek hai",
    "haan", "han", "han ji", "ji haan", "ji", "yes", "yeah", "yep",
    "hmm", "hmmm", "umm", "ummm", "oh", "oh acha", "acha oh",
    "haha", "hahaha", "hehe", "hehehe",
    "chalo", "chalo theek hai", "theek hai phir",
    "koi baat nahi", "koi baat nahin", "koi baat nahi hai",
    "samajh gaya", "samajh gya", "samajh agaya", "acha samajh gaya",
    "na", "good",
    # Standalone "no" / "bas" (casual battery 2026-12-14): a one-word
    # "nahi" or "bas" is conversation, never a dead end. Only the
    # short-message early rule uses this list, so a longer "nahi"
    # ("mujhe nahi pata") is untouched.
    "nahi", "nhi", "nahii", "nahin", "no", "bas",
]
# The same acknowledgements in Urdu script. The router's word lists
# are Latin-only, so a short Urdu-script message is matched EXACTLY
# (whole message) — never by substring, never in a longer sentence.
_ACKNOWLEDGE_UR = {
    "اچھا", "ٹھیک ہے", "ٹھیک", "صحیح ہے", "صحیح", "بالکل",
    "ہاں", "جی", "شکریہ", "اوکے", "چلو", "کوئی بات نہیں",
    "سمجھ گیا", "واہ", "زبردست", "اچھا ٹھیک ہے",
}
_JOKE = ["joke", "latifa", "funny", "hasao", "mazahiya", "make me laugh"]
_ANGER = ["bhar main jao", "bhaar mein jao", "shut up", "bakwas", "ghatiya",
          "stupid", "idiot", "naraz", "gussa", "kab sudhrogy", "sudhro"]
_SMALL_TALK = ["just chat", "casual chat", "bore ho raha", "bore ho raha hoon",
               "bored", "feeling bored", "i am bored", "i'm bored",
               "nothing", "nothing special", "just talking", "gupshup",
               "baat karte hain", "baat karni hai", "time pass",
               "tu btao", "tum batao", "tu batao", "aap batao", "btao bhai",
               "you tell me", "tum hi batao", "aap hi batao",
               "phir kya"]  # "phir kya?" — casual "then what?", never a dead end.
# "What's up?" — a casual greeting of its own, never a KB question.
# Phone-proven 2026-12-13: "Bhai q ab kia hogya hy" was misrouted to a
# KB factual fallback. "q" is "kya" slang; the phrase must route casual.
_WHATS_UP = ["kya hua", "kia hua", "kya hogya", "kia hogya",
             "kya ho gaya", "kia ho gaya", "ab kia", "ab kya",
             "what happened", "what's up", "whats up", "q ab kia",
             "ab kia hogya", "ab kya hogya"]
# Standalone "kya baat hai?" — a check-in ("what's up?"), NEVER praise.
# Phone-proven 2026-12-14 ~06:05 PKT: "Kia baat hy" was answered with
# the praise pool ("Shukriya... tareef") because _PRAISE contains
# "kya baat" / "kya baat hai". As a STANDALONE message it is a
# question, not praise — praise needs a second signal ("wah", "bohat
# acha", "acha kaam"). Matched ONLY as the whole message (optional
# "bhai" / "bhai jan" tail) by early rule 1a4 below, so a longer
# praise sentence ("wah kya baat hai, bohat acha kaam") still routes
# as praise. Canonicalized before matching, so "kia baat hy" lands
# here too ("kia" -> "kya", "hy" -> "hai").
_CHECK_IN = ["kya baat hai", "kya baat"]
# "Nothing" — a conversational close, never a knowledge question.
# Phone-proven 2026-12-14 ~06:05 PKT: "Kuch bhii nahii" fell to
# GENERAL_KNOWLEDGE and came back as the English dead-end. "Kuch nahi"
# is not a question and must never reach the dead-end path.
_NOTHING = ["kuch nahi", "kuch nahi hai", "kuch bhi nahi",
            "kuch bhi nahi hai", "kuch khaas nahi", "kuch khaas nahi hai",
            "nothing", "nothing much"]
_NOTHING_UR = {"کچھ نہیں", "کچھ بھی نہیں"}
# "I don't know" — a conversational statement, never research.
# (Owner phone test 2026-12-14 ~07:48 PKT: "mujhy tu pta nahii"
# went to research and came back as an English dump about "mujhe
# pta nahi" variations.) "tu" / "bhi" in the middle must not break
# it, and a factual question after it ("mujhe nahi pata ke gold ka
# price kya hai") must still reach the fact — the early rule (1a6)
# only fires when there is no factual subject.
_DONT_KNOW = ["pata nahi", "nahi pata", "nahi maloom", "maloom nahi",
              "mujhe pata nahi", "mujhe nahi pata",
              "mujhe tu pata nahi", "mujhe nahi maloom",
              "i don't know", "i dont know", "dont know", "don't know",
              "do not know", "not know"]
# Farewell — "bye" / "Allah Hafiz" is a goodbye, never a dead end.
# (Casual battery 2026-12-14: both fell to AMBIGUOUS clarify.)
_FAREWELL = ["bye", "allah hafiz", "khuda hafiz", "goodbye", "good bye",
             "alvida", "chalo bye"]
_FAREWELL_UR = {"اللہ حافظ", "خدا حافظ", "الوداع"}
# "What are you doing?" — a chat question, not a fact. (Spelling
# work 2026-12-13: "Tum kya kar rahe ho?" returned the garbled
# "kahan ho".) The canonicalized norm already maps "q" -> "kya",
# so "q kar rahe ho?" lands here too.
_DOING = ["kya kar rahe ho", "kia kar rahe ho", "kya kar rahay ho",
          "tum kya kar rahe ho", "aap kya kar rahe ho",
          "kya kar rahe hain", "kya kar rahe hai",
          "what are you doing", "what are you up to", "what u doing",
          "kya ho raha hai", "kia ho raha hai"]
_NEWS = ["news", "khabar", "khabrein", "latest news", "aaj ki khabar",
         "today's news", "taaza khabar", "taza khabar", "taza khabrein",
         "taaza khabrein", "headlines", "surkhiyan"]
# Sports results — "Kal ka match kaun jeeta?" is a news question,
# not a general-knowledge one (100-question battery #55).
_SPORTS = ["match", "jeeta", "haara", "cricket match", "football match"]
_CURRENT = ["current", "aaj kal", "aaj", "abhi", "haal hi", "recent", "latest",
            "is waqt", "present", "today"]
_HISTORICAL = ["history", "tareekh", "tareekh batao", "who was", "when did",
               "in 19", "in 20", "pehle", "purana", "qadeem", "past"]
_MATH = ["calculate", "solve", "plus", "minus", "times", "divided", "percent",
         "hisab", "ginti", "jawab nikalo",
         # 100-question battery 2026-12-13: "9 squared", "125 ka half",
         # "7 multiply 8", "circle ka area radius 5" had NO maths signal.
         "squared", "square", "half", "multiply", "divide", "radius",
         "area", "circle", "cube", "power"]
_CODE = ["code", "python", "java", "javascript", "function", "program",
         "programming", "error", "bug", "debug", "write a program",
         "html", "css", "sql", "algorithm"]
_TECH = ["api", "server", "how does", "kaise kaam karta", "internet",
         "computer", "mobile", "app", "website", "software"]
_EDU = ["explain", "samjhao", "seekhna", "seekhni", "seekhni hai", "sekhna",
        "learn", "sikhao",
        "matlab", "meaning", "roadmap", "course",
        "parhao", "study"]
_CREATIVE = ["story", "kahani", "poem", "shayari", "ghazal", "nazm",
             "write a story", "kahaani", "song", "geet",
             # 100-question battery 2026-12-13: "Aik motivational line
             # sunao" got the dead-end. The KB already has QUOTE
             # entries ("motivational quotes") — the router never
             # scored the word.
             "motivational", "motivational line", "line sunao"]
_TRANSLATE = ["translate", "tarjuma", "meaning in", "meaning of",
              "in urdu", "in english", "urdu mein", "english mein"]
_ANALYTICAL = ["compare", "difference between", "farq", "pros and cons",
               "behtar", "analyse", "analyze", "should i", "which is better",
               "faida", "nuksan"]
_FOLLOWUP_WORDS = ["its", "his", "her", "their", "uska", "uski", "uska",
                   "iska", "iski", "yeh", "wo", "what about", "aur", "phir",
                   "aur batao", "us ka", "us ke", "us ki", "is ki", "is ka",
                   "is ke", "aur us", "that", "this",
                   "it", "tell me more", "more about", "wahan", "wahaan",
                   "wahan ki", "wahan ka"]
# Weather words — a weather question must never be a greeting.
# Phone-proven 2026-12-13 (v1.16.14 live test): "Mausam kaisa hai?"
# matched the "kaisa hai" greeting phrase.
_WEATHER_WORDS = ["mausam", "mosam", "weather", "temperature", "barish",
                  "garmi", "sardi", "hawa", "badal", "dhoop", "thand"]
# Negation — checked BEFORE everything else (R4).
_NEGATION = ["matt do", "mat do", "nahi chahiye", "don't", "do not", "not",
             "nahi", "nhi", "nhii", "nhe", "nahin", "nahein", "na do",
             "band karo", "matlab nahi", "no roadmap",
             "no need", "chahiye nahi"]
_LEARN_WORDS = ["seekhna", "seekhni", "seekhni hai", "sekhna", "learn",
                "roadmap", "sikhao", "course",
                "seekhna hai", "parhna hai"]
# Language switch — "Speak Urdu" / "Urdu mein baat karo" / "Mujhe Sindhi
# mein jawab do". 100-question battery 2026-12-13: #79-84 all failed
# (dead-end, or the translate path answered "'brother' ka matlab
# 'bhai' hai"). A switch is a command, never a translation question:
# it is detected by an EARLY rule (before scoring) and answered IN the
# requested language. The target language code is carried in
# RouteDecision.topic.
_LANGUAGE_SWITCH = [
    "speak urdu", "speak english", "speak sindhi", "speak punjabi",
    "speak pashto", "speak balochi", "speak saraiki", "speak bengali",
    "speak bangla",
    "urdu mein baat karo", "english mein baat karo",
    "sindhi mein baat karo", "punjabi mein baat karo",
    "pashto mein baat karo", "balochi mein baat karo",
    "saraiki mein baat karo", "bengali mein baat karo",
    "bangla mein baat karo",
    "urdu mein jawab do", "english mein jawab do",
    "sindhi mein jawab do", "punjabi mein jawab do",
    "pashto mein jawab do", "balochi mein jawab do",
    "saraiki mein jawab do", "bengali mein jawab do",
    "bangla mein jawab do",
    "urdu script mein jawab do", "urdu script mein baat karo",
    "roman urdu mein jawab do", "roman urdu mein baat karo",
]
# Question words — a message containing one (or ending with "?") has
# question shape. Used by the factual-subject guard (1f).
_QUESTION_WORDS = ["kya", "kia", "kaun", "kab", "kahan", "kaise", "kese",
                    "kitna", "kitne", "kitni", "kyun", "kyon", "kis",
                    "konsa", "kaunsa", "kaunsi", "kaunse", "kaisa", "kesi",
                    "what", "who", "which", "when", "where", "how", "why",
                    "whose", "whom"]
# Tokens that are NOT a factual subject: question words, particles,
# pronouns, imperatives ("batao", "sunao") and media nouns ("video").
# _factual_subject() strips these (plus every matched guarded phrase);
# any token left is a real subject — a name, a year, a topic word.
_SUBJECT_STRIP = {
    "kya", "kia", "kaun", "kab", "kahan", "kaise", "kese", "kitna",
    "kitne", "kitni", "kyun", "kyon", "kis", "konsa", "kaunsa",
    "kaunsi", "kaunse", "kaisa", "kesi", "sa", "se", "ka", "ki", "ke",
    "ko", "mein", "main", "me", "par", "per", "tak", "bhi", "toh",
    "to", "hi", "ya", "aur", "ne", "na", "tha", "thi", "the", "hai",
    "hain", "ho", "hu", "hun", "hoga", "hogi", "hota", "hoti", "hote",
    "hua", "hui", "hogya", "bhai", "jan", "ab", "mujhe", "mera",
    "meri", "mere", "tum", "aap", "tu", "tera", "teri", "yeh", "ye",
    "wo", "woh", "is", "us", "iska", "iski", "uska", "uski",
    "what", "who", "which", "when", "where", "how", "why", "whose",
    "whom", "are", "was", "were", "a", "an", "of", "in", "on", "for",
    "it", "this", "that", "tell", "please", "zara",
    # Time words are not subjects: "Kal ka match kaun jeeta?" must
    # stay a news question (nothing left after stripping).
    "kal", "aaj", "parson", "narson", "abhi", "aajkal", "parso",
    # Articles / numerals are not subjects either: "Aik motivational
    # line sunao?" must stay a creative request.
    "aik", "ek", "do", "teen", "chaar",
    "batao", "btao", "bolo", "sunao", "suna", "dikhao", "do", "karo",
    "de", "video", "photo", "tasveer", "gaana", "song", "audio",
    "film", "movie",
    # English pronouns / auxiliaries are function words, never a
    # subject: "I don't know" must leave nothing after stripping.
    "i", "you", "he", "she", "we", "they", "my", "your", "his",
    "her", "our", "their", "am", "does", "did", "can", "could",
    "will", "would", "should",
}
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
    # Rhetorical denial: "Mainy roadmap kab manga aapsy" (when did I
    # ask you for a roadmap?) denies ever having asked — it is a
    # negation, not a learn request (100-question battery #87,
    # 2026-12-13: it got a full roadmap). "kab" alone is NOT a
    # negation ("Roadmap kab milega?" is a real question) — the verb
    # must be an asking/saying verb.
    if re.search(r"\bkab (manga|mangi|maanga|bola|boli|kaha|kahi|"
                 r"poocha|poochi|kaha tha|bola tha)\b", raw_lower):
        return True
    return _contains(norm, _NEGATION) > 0


def _is_gibberish(text: str) -> bool:
    t = text.strip().lower()
    if len(t) < 2:
        return True
    # Round 2: a laugh or a hum is conversation, not gibberish.
    # "hmmm" / "ummm" / "hahaha" have <= 2 distinct letters and would
    # trip the repeated-letters rule below; the acknowledge list
    # exempts them (checked here, before the letter-count rules).
    if _contains(_norm(t), _ACKNOWLEDGE) > 0:
        return False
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


def _switch_target(norm: str) -> str:
    """Language code requested by a language-switch command."""
    if "roman urdu" in norm:
        return "ur-Latn"
    if "urdu script" in norm:
        return "ur"
    if "urdu" in norm:
        return "ur-Latn"
    if "english" in norm:
        return "en"
    if "sindhi" in norm:
        return "sd-Latn"
    if "punjabi" in norm:
        return "pa-Latn"
    if "pashto" in norm:
        return "ps-Latn"
    if "balochi" in norm:
        return "bal-Latn"
    if "saraiki" in norm:
        return "skr-Latn"
    if "bengali" in norm or "bangla" in norm:
        return "bn"
    return "ur-Latn"


# Time phrases that are NOT a factual subject: "aaj ka din" is
# "today" (a time expression), not a topic about "din" (day). Without
# this, "mujhe nahi pata ke aaj ka din kaisa hai" kept "din" as a
# false subject and the "I don't know" early rule never fired — the
# message fell to research and came back as a mangled translation
# (live 2026-12-14 ~08:20 PKT, F-C). "aaj ka mausam" is deliberately
# NOT here: that IS a weather question and must keep its subject.
_TIME_PHRASES = ["aaj ka din", "kal ka din"]


def _factual_subject(norm: str) -> bool:
    """True when the message carries a factual subject.

    Remove every phrase from the guarded lists (_PRAISE, _COMPLIMENT,
    _FEELINGS, _ANGER, _JOKE, _WHATS_UP, _GREETING, _CREATIVE, _SPORTS,
    _CURRENT, _NEWS), then the _SUBJECT_STRIP tokens; any token left is
    a real subject — a name ("abdus"), a year ("1947"), a topic word
    ("hockey", "dinosaur", "ghazal"). Longest phrases are stripped
    first so "kya baat hai" is removed whole, not left as "baat".
    """
    t = " " + norm + " "
    phrases = sorted(
        set(_PRAISE + _COMPLIMENT + _FEELINGS + _ANGER + _JOKE
            + _WHATS_UP + _GREETING + _CREATIVE + _SPORTS + _CURRENT
            + _NEWS + _NOTHING + _DONT_KNOW + _TIME_PHRASES),
        key=len, reverse=True)
    for p in phrases:
        t = re.sub(r"\b" + re.escape(p) + r"\b", " ", t)
    words = [w for w in re.findall(r"[a-z0-9]+", t)
             if w not in _SUBJECT_STRIP]
    return len(words) > 0


def route(message: str, language: str, history: list) -> RouteDecision:
    """Score the message and return the routing decision.

    history: list of {"role": str, "text": str} — last turns, for
    follow-up detection only. Never stored.
    """
    raw = message or ""
    text = raw.strip()
    lower = text.lower()
    norm = _norm(lower)
    # Spelling tolerance (owner order 2026-12-13 ~20:58 PKT): the
    # intent scoring below runs on the CANONICALIZED text, so a
    # misspelled greeting ("Assalamualikum", "Hlelo"), a slang
    # abbreviation ("q" = "kya", "kro" = "karo") or a typo'd keyword
    # still matches its intent. The raw text is kept for the
    # script-greeting and identity checks that need the original.
    from . import fuzzy as _fuzzy
    norm = _fuzzy.canonicalize(norm)

    # 0. Empty / gibberish — never answer with a fact.
    if not text or _is_gibberish(text):
        return RouteDecision("AMBIGUOUS", "gibberish", 0.9,
                             needs_clarification=True, language=language)

    # 1. NEGATION FIRST (R4). A negated learn-request is a casual
    # acknowledgement, never a roadmap, never a topic.
    if _has_negation(norm, lower) and _contains(norm, _LEARN_WORDS) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "negated_learn_request",
                             0.95, language=language)

    # 1a. IDENTITY. "What is your name?" and its equivalents in every
    # language must be answered verbatim in the user's own language
    # (app/identity.py) — never by the KB (which does not render into
    # Pak languages) and never by research (which hijacked
    # "Tumhara naam kya hai?" with a FILM article, 2026-12-13).
    from . import identity as _identity
    _topic = _identity.detect(_fuzzy.canonicalize(text))
    if _topic is not None:
        return RouteDecision("IDENTITY", "identity_" + _topic, 0.95,
                             topic=_topic, language=language)

    # 1a2. NATIVE-SCRIPT GREETINGS. _norm() strips every non-Latin
    # letter, so "السلام علیکم", "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ" and "আসসালামু আলাইকুম"
    # could never match the Latin _GREETING list — they fell to
    # AMBIGUOUS unclear_short (owner order 2026-12-13 ~20:55 PKT:
    # pure Sindhi / Punjabi / Bengali must be spoken back). Matched
    # on the raw text with word boundaries (Python \b is Unicode-aware,
    # so "سلام" does not match inside "اسلام آباد").
    if _GREETING_SCRIPT_RE.search(lower):
        return RouteDecision("GREETING", "greeting", 0.9,
                             language=language)

    # 1a2b. NATIVE-SCRIPT HUNGER. _norm() strips non-Latin letters, so
    # "مجھے بھوک لگی ہے" could never match the Latin _FEELINGS list —
    # it fell to AMBIGUOUS (Round 2 continuation: "Mujhe bhook lagi
    # hai" is a feeling, not a fact). Matched on the raw text with
    # word boundaries (Python \b is Unicode-aware).
    if re.search(r"\bبھوک\b", lower):
        return RouteDecision("CASUAL_CONVERSATION", "feelings", 0.9,
                             language=language)

    # 1a3. "What are you doing?" — a chat question, never a fact.
    # The "what are" prefix bonus (step 5) outscored the casual
    # signal 3.5 to 3.0, so the English form landed in
    # GENERAL_KNOWLEDGE and came back as the dictionary fragment
    # "what are you up to" (2026-12-13).
    if _contains(norm, _DOING) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "doing", 0.95,
                             language=language)

    # 1a4. Standalone check-in — "Kia baat hy?" is "what's up?", NEVER
    # praise (2026-12-14 ~06:05 PKT, owner phone test: it got the
    # praise pool). Whole message only (optional "bhai" / "bhai jan"
    # tail), so a longer praise sentence keeps routing as praise.
    _tail = norm.strip()
    for _t in (" bhai jan", " bhai"):
        if _tail.endswith(_t):
            _tail = _tail[:-len(_t)].strip()
            break
    if _tail in _CHECK_IN:
        return RouteDecision("CASUAL_CONVERSATION", "whats_up", 0.95,
                             language=language)

    # 1a5. "Nothing" — a conversational close, never a question.
    # (2026-12-14 ~06:05 PKT: "Kuch bhii nahii" got the English
    # dead-end.) Whole message only (optional "bas" / "bhai" /
    # "bhai jan" around it), so "kuch nahi samajh aaya" keeps its
    # own meaning. Checked BEFORE acknowledge (1d): "kuch nahi bas"
    # contains "bas".
    _nothing = norm.strip()
    for _t in (" bhai jan", " bhai", " bas"):
        if _nothing.endswith(_t):
            _nothing = _nothing[:-len(_t)].strip()
    if _nothing.startswith("bas "):
        _nothing = _nothing[4:].strip()
    if _nothing in _NOTHING or text.strip() in _NOTHING_UR:
        return RouteDecision("CASUAL_CONVERSATION", "nothing", 0.95,
                             language=language)

    # 1a5b. "I don't know" — a conversational statement, never
    # research. (Owner phone test 2026-12-14 ~07:48 PKT: "mujhy tu
    # pta nahii" went to research and came back as an English dump
    # about "mujhe pta nahi" variations.) Fires only when there is
    # no factual subject: "mujhe nahi pata ke gold ka price kya hai"
    # keeps its question and reaches the fact.
    if _contains(norm, _DONT_KNOW) > 0 and not _factual_subject(norm):
        return RouteDecision("CASUAL_CONVERSATION", "acknowledge", 0.9,
                             language=language)

    # 1a6. Farewell — "bye" / "Allah Hafiz" is a goodbye, never a
    # dead end (casual battery 2026-12-14: both fell to AMBIGUOUS).
    if len(text.split()) <= 3 and (
            _contains(norm, _FAREWELL) > 0
            or text.strip() in _FAREWELL_UR):
        return RouteDecision("CASUAL_CONVERSATION", "farewell", 0.9,
                             language=language)

    # 1a7. Short standalone compliment — "Behtareen!" / "Umda!" is
    # praise, never a question. Short messages only (<= 3 words): a
    # longer message keeps its own meaning (see _PRAISE_ADJ note).
    if len(text.split()) <= 3 and _contains(norm, _PRAISE_ADJ) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "praise", 0.9,
                             language=language)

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

    # 1d. Acknowledgement — a short message (<= 3 words) that is only
    # an acknowledgement / confirmation ("acha", "ok", "theek hai",
    # "haan", "ji", "hmm"). Owner's order 2026-12-13 ~19:51 PKT:
    # EVERY input gets a reply, even one word. Praise and
    # interjection win where they overlap (they are checked first).
    # Urdu-script short messages match exactly (whole message).
    if len(text.split()) <= 3 and (
            (_contains(norm, _ACKNOWLEDGE) > 0
             and _contains(norm, _PRAISE) == 0
             and _contains(norm, _INTERJECTION) == 0
             and _contains(norm, _NOTHING) == 0)
            or text.strip() in _ACKNOWLEDGE_UR):
        return RouteDecision("CASUAL_CONVERSATION", "acknowledge", 0.9,
                             language=language)

    # 1e. Language switch — "Speak Urdu" / "Urdu mein baat karo" /
    # "Mujhe Sindhi mein jawab do". A command, never a translation
    # question: it must be caught BEFORE the MULTILINGUAL scoring,
    # which would otherwise answer "'brother' ka matlab 'bhai' hai".
    if _contains(norm, _LANGUAGE_SWITCH) > 0:
        return RouteDecision("MULTILINGUAL", "language_switch", 0.9,
                             topic=_switch_target(norm), language=language)

    # 1f. FACTUAL-SUBJECT GUARD (class fix, merge 2026-12-14 — owner
    # order 2026-12-14 ~07:33 PKT: fix by DESIGN, whole classes, not
    # one phrase at a time). A factual question must never be hijacked
    # by a casual/news/creative word sitting inside it:
    #   "Hunza ghoomne ka behtareen waqt..."  -> praise "behtareen"
    #   "Great Salt Lake ka pani..."          -> compliment "great"
    #   "1947 mein kya hua tha?"             -> whats-up "kya hua"
    #   "Dr Abdus Salam kaun the?"           -> greeting "salam"
    #   "Ghazal ka har sher..."              -> creative "ghazal"
    #   "Hockey ka match kitni der ka..."    -> news "match"
    # When the message has question shape AND a real factual subject
    # (_factual_subject), the guarded lists do not score. A REAL
    # compliment keeps working: it is the whole/short message (early
    # rules above) or carries a multi-word praise/compliment phrase
    # ("bohat acha kaam", "pasand hain") — that exempts _PRAISE and
    # _COMPLIMENT from suppression. A statement ("Mujhe gussa aa raha
    # hai") has no question shape, so it is NOT suppressed.
    _is_question = (text.strip().endswith("?")
                    or _contains(norm, _QUESTION_WORDS) > 0
                    or re.search(r"\b(batao|btao)\b", norm) is not None)
    _multi_praise = any(
        len(p.split()) > 1 and _contains(norm, [p]) > 0
        for p in (_PRAISE + _COMPLIMENT))
    _has_subject = _is_question and _factual_subject(norm)
    _suppress_casual = _has_subject and not _multi_praise
    # A REAL news request exempts the news lists: "latest news",
    # "aaj ki khabar", the word "news"/"khabar" itself, or "current
    # ... situation" (asking about the current state of affairs).
    # Without this, "What is the latest news about Pakistan?" would
    # be suppressed to GK by its own subject word "pakistan".
    _words = set(re.findall(r"[a-z0-9]+", norm))
    _multi_news = any(
        len(p.split()) > 1 and _contains(norm, [p]) > 0 for p in _NEWS)
    _news_word = bool(_words & {"news", "khabar", "khabrein", "khabren",
                                "surkhiyan", "headlines"})
    _current_state = re.search(
        r"\bcurrent\b[^.?!]{0,30}\b(situation|halat|haalat|economic|"
        r"economy|maeshat|affairs|status|surat)\b", norm) is not None
    _news_request = _multi_news or _news_word or _current_state
    # A REAL creative request exempts the creative list: "write a
    # story", "motivational line", "line sunao" are the request
    # itself, not a topic the question is ABOUT.
    _multi_creative = any(
        len(p.split()) > 1 and _contains(norm, [p]) > 0
        for p in _CREATIVE)
    _suppress_other = _has_subject
    _suppress_creative = _has_subject and not _multi_creative
    _suppress_news = _has_subject and not _news_request

    scores: dict = {c: 0.0 for c in CATEGORIES}

    # 2. Scored signals.
    if not _suppress_other:
        scores["GREETING"] += 3.0 * _contains(norm, _GREETING)
    # Weather guard: "Mausam kaisa hai?" is a weather question, not a
    # greeting — cancel the "kaisa hai" greeting hit when a weather
    # word is present.
    if _contains(norm, _WEATHER_WORDS) > 0:
        scores["GREETING"] = max(0.0, scores["GREETING"] - 3.0)
    if not _suppress_casual:
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _WHATS_UP)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _DOING)
    if lower.strip() in ("hi", "hello", "hey", "salam", "aoa") or \
            lower.strip().startswith(("hi ", "hello ", "salam ")):
        scores["GREETING"] += 3.0
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _SMALL_TALK)
    if not _suppress_casual:
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _COMPLIMENT)
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _PRAISE)
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _FEELINGS)
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _DONT_KNOW)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _DONT_BORE)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _NOTHING)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _FAREWELL)
    if not _suppress_casual:
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _JOKE)
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _ANGER)
    scores["BREAKING_NEWS"] += 3.0 * _contains(norm, ["breaking", "just happened", "abhi hua"])
    if "breaking" in lower:
        scores["BREAKING_NEWS"] += 2.0  # "breaking" beats generic news words
    if not _suppress_news:
        scores["CURRENT_AFFAIRS"] += 2.0 * _contains(norm, _NEWS)
        scores["CURRENT_AFFAIRS"] += 2.0 * _contains(norm, _CURRENT)
        scores["CURRENT_AFFAIRS"] += 2.0 * _contains(norm, _SPORTS)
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
    # A learn-request ("seekhna hai") outranks a bare tech keyword:
    # "Python seekhna hai" is a request to LEARN Python, not a coding
    # question (100-question battery 2026-12-13: it got the dead-end
    # because CODING 3.0 beat EDUCATIONAL 2.0).
    if _contains(norm, _LEARN_WORDS) > 0:
        scores["EDUCATIONAL"] += 2.0
    if not _suppress_creative:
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
        elif _contains(norm, _FEELINGS) > 0:
            intent = "feelings"
        elif _contains(norm, _DONT_BORE) > 0:
            intent = "dont_bore"
        elif _contains(norm, _ANGER) > 0:
            intent = "anger"
        elif _contains(norm, _NOTHING) > 0:
            intent = "nothing"
        elif _contains(norm, _DONT_KNOW) > 0:
            intent = "acknowledge"
        elif _contains(norm, _FAREWELL) > 0:
            intent = "farewell"
        elif _contains(norm, _DOING) > 0:
            intent = "doing"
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
