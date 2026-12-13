"""Language detection for PakGPT server.

Detects the user's language from the message text so the reply matches it.
Supported in S1: English ("en"), Roman Urdu ("ur-Latn"), Urdu script
("ur"), Arabic ("ar"), Hindi script ("hi"). Everything else returns
"other" and the answer pipeline replies in English unless the second
brain (when enabled) handles it.

Roman Urdu spelling varies wildly ("kaisy/kese/kaise", "batao/btao",
"seekhna/sekhna") — detection uses word lists, never a single word.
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
}

ENGLISH_GREETINGS = {"hi", "hello", "hey", "good morning", "good evening",
                     "good afternoon", "how are you", "how's it going"}

ARABIC_BLOCK = re.compile(r"[\u0600-\u06FF]")
DEVANAGARI_BLOCK = re.compile(r"[\u0900-\u097F]")


def _words(text: str) -> list:
    return re.findall(r"[a-zA-Z]+", text.lower())


def detect_language(text: str) -> str:
    """Return 'en', 'ur-Latn', 'ur', 'ar', 'hi', or 'other'."""
    if not text or not text.strip():
        return "en"
    if "roman urdu" in text.lower():
        return "ur-Latn"  # explicit "answer in Roman Urdu"
    if ARABIC_BLOCK.search(text):
        # Urdu and Arabic share the script. Urdu-specific letters decide.
        if any(ch in text for ch in "ٹڈڑھےھوںںۃ"):
            return "ur"
        if any(ch in text for ch in "ٹڈڑ"):
            return "ur"
        # Heuristic: common Urdu words in script.
        if re.search(r"[\u0627\u0644\u0644\u06C1][\u06BE\u06CC]", text):
            return "ur"
        return "ar"
    if DEVANAGARI_BLOCK.search(text):
        return "hi"
    words = _words(text)
    if not words:
        return "en"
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
    if detected in ("en", "ur-Latn", "ur", "ar", "hi"):
        return detected
    if hint in ("en", "ur-Latn", "ur", "ar", "hi"):
        return hint
    return "en"
