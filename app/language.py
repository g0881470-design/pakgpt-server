"""Language detection for PakGPT server.

Detects the user's language from the message text so the reply matches it.
Supported: English ("en"), Roman Urdu ("ur-Latn"), Urdu script ("ur"),
Arabic ("ar"), Hindi script ("hi"), and Pakistan's five other languages
in both scripts — Punjabi ("pa" Gurmukhi / "pa-Latn"), Sindhi ("sd" /
"sd-Latn"), Pashto ("ps" / "ps-Latn"), Balochi ("bal" / "bal-Latn"),
Saraiki ("skr" / "skr-Latn"). Everything else returns "other" and the
answer pipeline replies in English unless the client hint says otherwise.

Honest limits, stated plainly:
- Roman Punjabi / Roman Saraiki share words ("kivein", "tusi") and Roman
  Urdu shares words with all of them ("ki", "main", "hai"). Detection
  scores distinctive markers per language and needs 2+ hits (or 1 hit in
  a short message); on a tie or no signal it falls back to Roman Urdu,
  the dominant case. A client `language` hint wins when detection is
  inconclusive.
- Arabic-script Sindhi / Saraiki / Pashto / Balochi / Urdu share most
  letters. Detection uses each language's distinctive letters and
  marker words; on a tie it defaults to Urdu script ("ur").
- The server answers FLUENTLY only in en / ur-Latn / ur. For the five
  Pak languages it answers with the app's own curated common phrases
  (see app/phrases.py) — greetings, thanks, jokes, identity, honest
  "I don't know" — and template-rendered facts (capitals, leaders,
  population, maths). Arbitrary factual answers in those languages
  still need the second brain (owner key) for full fluency.
"""
import re

# Roman Urdu markers (lowercase, word-boundary matched).
ROMAN_URDU_WORDS = {
    "bhai", "jan", "kya", "kia", "kaisa", "kaisay", "kaisi", "kaise", "kese",
    "kaisy", "kahan", "kab", "kaun", "konsa", "konsi", "kaisa", "theek",
    "acha", "acha", "bohat", "bahut", "mujhe", "mujhy", "mera", "meri",
    "mere", "aap", "aapka", "tum", "tumhara", "hai", "hain", "hoon", "hun",
    "hoga", "hogi", "tha", "thi", "sunao", "suna", "batao", "btao", "bolo",
    "karo", "kro", "jao", "aao", "dekho", "seekhna", "sekhna", "seekh",
    "sikhao", "samajh", "samjho", "nahi", "nhi", "mat", "matt", "aur",
    "phir", "abhi", "kabhi", "roz", "aaj", "kal", "din", "raat", "baat",
    "sawal", "jawab", "shukriya", "khushi", "pasand", "acha", "bura",
    "gussa", "naraz", "maaf", "sorry", "latifa", "joke", "kahani", "geet",
    "kaisa", "lagta", "chahiye", "chahta", "chahti", "karna", "hona",
    "pakistan", "urdu", "sindh", "punjab", "lahore", "karachi",
    # Short function words that mark Roman Urdu in short questions
    # ("Wahan ki population kitni hai?" has only "hai" without these).
    "ki", "ka", "ke", "ko", "se", "mein", "main", "kitni", "kitna",
    "wahan", "yahan", "kis", "kyun", "kyu",
    # Islamic greetings / acknowledgements typed in Latin script
    # ("Allhamdulliah" alone has no other Roman Urdu marker).
    "alhamdulillah", "alhamdulliah", "allhamdulliah", "mashallah",
    "mashaallah", "jazakallah", "subhanallah", "inshallah",
    "assalamualaikum", "salam", "walaikum", "aoa",
    # Repeat-topic words ("Woh wala topic dobara samjhao").
    "dobara", "woh", "wala",
}

ENGLISH_GREETINGS = {"hi", "hello", "hey", "good morning", "good evening",
                     "good afternoon", "how are you", "how's it going"}

ARABIC_BLOCK = re.compile(r"[\u0600-\u06FF]")
DEVANAGARI_BLOCK = re.compile(r"[\u0900-\u097F]")
GURMUKHI_BLOCK = re.compile(r"[\u0A00-\u0A7F]")

# Distinctive Roman-script markers per Pak language, taken from the
# app's PakLanguages marker tables (HOW_ARE_YOU / THANKS / BORED /
# FAREWELL markers + greeting words). Only words that do NOT also
# appear in common Roman Urdu are listed here.
ROMAN_PAK_MARKERS = {
    "pa-Latn": {"kiddan", "tusi", "tuhada", "tuhadi", "mainu", "changa",
                "kiddan ho", "tusi kiddan", "gal", "gallan", "dasda",
                "karange", "rakha", "dhannvad", "sat", "akal"},
    "sd-Latn": {"tawhin", "kiyen", "aahiyo", "aahiyan", "mukhe", "beeo",
                "galh", "galhiyoon", "khabe", "khape", "khush", "meharbani",
                "kayoon", "tawhin khe", "wadhi"},
    "ps-Latn": {"sanga", "za kha", "kha yam", "manana", "nor sa",
                "khwakha", "loba", "kawaly", "tapus", "larh", "sari",
                "ghwarhe", "pakhar"},
    "bal-Latn": {"chone", "tara chone", "wash", "bekan", "man wash",
                 "goshan", "gap", "beeth", "kanage", "laote"},
    "skr-Latn": {"tusan", "kivein", "meda", "karsaan", "karsoon",
                 "galhein", "sunawaniyaan", "hoi", "tuhadi"},
}

# Distinctive Arabic-script letters per language (Unicode code points).
# Sindhi: ٺ ٿ ڄ ڳ ڻ ڦ. Pashto: څ ځ ږ ښ ړ. Saraiki shares Sindhi's
# letters, so Saraiki is detected by words, not letters. Balochi has
# no unique letters — detected by words only.
ARABIC_SCRIPT_LETTERS = {
    "sd": set("ٺٿڄڳڻڦ"),
    "ps": set("څځږښړ"),
}

ARABIC_SCRIPT_WORDS = {
    "sd": {"آهيان", "ڪيئن", "توهان", "مونکي", "ٻيو", "مهرباني", "ڪنداسين"},
    "ps": {"څنګه", "زه", "یم", "مننه", "کولی", "شم"},
    "bal": {"چونے", "ترا", "من", "وش", "ہاں", "بکن", "گپ"},
    "skr": {"تساں", "کیویں", "میڈا", "کریسوں", "ہور", "گالھ"},
    "ur": {"ہے", "ہیں", "میں", "کا", "کی", "کو", "سے", "اور", "نہیں"},
}


def _words(text: str) -> list:
    return re.findall(r"[a-zA-Z]+", text.lower())


def _score_roman_pak(words: list, text_lower: str) -> dict:
    scores = {}
    for lang, markers in ROMAN_PAK_MARKERS.items():
        hits = 0
        for m in markers:
            if " " in m:
                if m in text_lower:
                    hits += 1
            elif m in words:
                hits += 1
        scores[lang] = hits
    return scores


def _detect_arabic_script(text: str) -> str:
    """Arabic-script text: score distinctive letters + marker words.
    Ties and no-signal default to 'ur' (the dominant case)."""
    scores = {"sd": 0, "ps": 0, "bal": 0, "skr": 0, "ur": 0}
    for lang, letters in ARABIC_SCRIPT_LETTERS.items():
        for ch in text:
            if ch in letters:
                scores[lang] += 1
    for lang, markers in ARABIC_SCRIPT_WORDS.items():
        for m in markers:
            if m in text:
                scores[lang] += 1
    best = max(scores, key=lambda k: scores[k])
    if scores[best] == 0:
        return "ur"
    # Urdu-specific letters still decide when nothing else fires.
    if best == "ur" or scores[best] <= scores["ur"] and best != "ur":
        # Prefer a distinctive-letter win over word ties: if any of
        # sd/ps scored on LETTERS, take it; otherwise Urdu.
        letter_winner = None
        for lang, letters in ARABIC_SCRIPT_LETTERS.items():
            if any(ch in text for ch in letters):
                letter_winner = lang
                break
        if letter_winner:
            return letter_winner
        return "ur"
    return best


def detect_language(text: str) -> str:
    """Return 'en', 'ur-Latn', 'ur', 'ar', 'hi', 'pa', 'pa-Latn', 'sd',
    'sd-Latn', 'ps', 'ps-Latn', 'bal', 'bal-Latn', 'skr', 'skr-Latn',
    or 'other'."""
    if not text or not text.strip():
        return "en"
    if "roman urdu" in text.lower():
        return "ur-Latn"  # explicit "answer in Roman Urdu"
    if GURMUKHI_BLOCK.search(text):
        return "pa"
    if ARABIC_BLOCK.search(text):
        # Urdu and Arabic share the script. Urdu-specific letters decide.
        if any(ch in text for ch in "ٹڈڑھےھوںںۃ"):
            return _detect_arabic_script(text)
        if any(ch in text for ch in "ٹڈڑ"):
            return _detect_arabic_script(text)
        # Heuristic: common Urdu words in script.
        if re.search(r"[\u0627\u0644\u0644\u06C1][\u06BE\u06CC]", text):
            return _detect_arabic_script(text)
        return "ar"
    if DEVANAGARI_BLOCK.search(text):
        return "hi"
    words = _words(text)
    if not words:
        return "en"
    # The five Pak languages first: their markers are distinctive.
    # 2+ hits, or 1 hit in a short message, wins over Roman Urdu.
    pak_scores = _score_roman_pak(words, text.lower())
    best_pak = max(pak_scores, key=lambda k: pak_scores[k])
    if pak_scores[best_pak] >= 2 or \
            (pak_scores[best_pak] == 1 and len(words) <= 4):
        return best_pak
    roman_hits = sum(1 for w in words if w in ROMAN_URDU_WORDS)
    # 2+ Roman Urdu markers, or 1 marker + short message, => Roman Urdu.
    if roman_hits >= 2 or (roman_hits == 1 and len(words) <= 4):
        return "ur-Latn"
    return "en"


def is_roman_urdu(text: str) -> bool:
    return detect_language(text) == "ur-Latn"


def reply_language(detected: str, hint: str | None) -> str:
    """The reply language is the user's language. A client hint is only
    used when detection is inconclusive (empty/emoji-only message)."""
    supported = ("en", "ur-Latn", "ur", "ar", "hi",
                 "pa", "pa-Latn", "sd", "sd-Latn", "ps", "ps-Latn",
                 "bal", "bal-Latn", "skr", "skr-Latn")
    if detected in supported:
        return detected
    if hint in supported:
        return hint
    return "en"
