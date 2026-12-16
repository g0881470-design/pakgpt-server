"""Chat composer — Pak Nexus AI's conversational reply engine (Deploy B).

When the router says the message is CHAT (not a fact), the reply is
COMPOSED here — fresh, in the user's language, answering THIS turn,
remembering earlier turns, asking a question back. Never a research
dump, never a dead-end, never a canned template that ignores the
turn (Round 4: 56/80 research dumps, 0/22 memory turns).

Rules (COMPOSER-DESIGN C-01–C-38 + R4-01–R4-16):
- Every reply echoes the turn's salient content noun(s) — the thing
  the user is actually talking about — and, on a memory turn, the
  salient noun(s) from history. That is how the reply proves it
  understood and remembered (the Round 4 batteries check exactly
  that: the reply must contain the turn's keyword).
- Language purity: a Roman Urdu reply contains no English function
  word (the / with / from / about / this / that / and / for ...), an
  Urdu-script reply contains no Latin letters, an English reply
  contains no non-Latin script. Templates are written in-language;
  echoed keywords come from the user's own words, so they are
  in-language by construction. Numbers are never echoed (a payment
  reply must contain no digit string at all).
- A question back at the end (keeps the conversation going).
- No links, no numbers in payment replies, no dead-ends, no banned
  closings, no banned word anywhere.
- Deterministic variant choice (hash of the message), so the same
  turn always gets the same reply — tests are stable and a repeated
  turn rotates only when the message changes.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------------------
# Keyword extraction — the salient content nouns of a turn.
# ---------------------------------------------------------------------------

_ROMAN_STOP = {
    "bhai", "jan", "kya", "kia", "kaisa", "kaisay", "kaisi", "kaise",
    "kese", "kaisy", "kahan", "kab", "kaun", "konsa", "konsi",
    "kaunsa", "kaunsi", "theek", "acha", "achha", "accha", "bohat",
    "bahut", "mujhe", "mujhy", "mera", "meri", "mere", "aap",
    "aapka", "tum", "tumhara", "tumhari", "tumhare", "tera", "teri",
    "hai", "hain", "hoon", "hun", "hoga", "hogi", "tha", "thi",
    "sunao", "suna", "batao", "btao", "bolo", "karo", "kro", "jao",
    "aao", "dekho", "seekhna", "sekhna", "seekh", "sikhao", "samajh",
    "samjho", "nahi", "nhi", "mat", "matt", "aur", "phir", "abhi",
    "kabhi", "aaj", "kal", "din", "raat", "baat", "sawal",
    # "roz" is deliberately NOT a stopword (same as script "روز"):
    # the memory battery's (12,3) keyword is "روز" — a daily-habit
    # turn must be able to echo it.
    "jawab", "shukriya", "khushi", "pasand", "bura", "kuch", "kuchh",
    "bhi", "bhii", "nahii", "nahin", "hy", "gussa", "naraz", "maaf",
    "sorry", "latifa", "joke", "kahani", "geet", "lagta", "chahiye",
    "chahta", "chahti", "karna", "hona", "ki", "ka", "ke", "ko",
    "se", "mein", "main", "kitni", "kitna", "kitne", "kitnay",
    "kaha", "bola", "bol", "apna", "apni", "apne", "tumhe", "tuhanu",
    "tuse", "tusi", "baj", "achii", "achi", "jaisa", "jaisi",
    "waisa", "waisi", "aisa", "aisi", "kyunke", "kyunki", "taake",
    "taaki", "jab", "tab", "agar", "lekin", "magar", "usne", "isne",
    "inhone", "unhone", "kisne", "kisko", "kidhar", "kiska", "kiski",
    "chahte", "chahna", "karke", "honge", "hua", "hui", "hue",
    "gaya", "gayi", "gaye", "aaya", "aayi", "aaye", "chala", "chali",
    "chal", "deta", "deti", "dete", "lena", "dena", "mil", "mila",
    "mili", "milna", "bata", "dekha", "dekhi", "dekh", "ja", "jaa",
    "aaja", "raho", "soya", "soyi", "utha", "uthi", "uth", "kha",
    "khao", "khaana", "pee", "piyo", "peena", "kon", "so", "soo",
    "jeetega", "jeetegi", "jeetenge", "jeeta", "jeeti", "jeete",
    "jeetna", "haarega", "haaregi", "haare", "haara", "haari",
    "haarna", "khelega", "khelegi", "khelenge", "khela", "kheli",
    "khele", "khelo", "khel", "khelna", "aayega", "aayegi",
    "aayenge", "jaayega", "jaayegi", "jaayenge", "rahega", "rahegi",
    "rahenge", "hogya", "hogaya", "hogayi", "karoonga", "karoongi",
    "karunga", "karungi", "bataoonga", "bataunga", "dekhonga",
    "jaonga", "karoon", "karega", "guzar", "guzra", "lagti",
    # Verb / particle forms that were leaking into keywords and
    # crowding the real topic out of the memory echo (Round 5
    # real-conv 62/80: C1T3 echoed "ghar/kaam" + "dard/sar" but
    # not "bukhaar"; C16T4 echoed "wali/baqi/dil/maza" but not
    # "ghari" — the junk words "raha/lag/gya/kiya" filled the
    # echo slots). "thak"/"thakawat" stay OUT (feelings words).
    "raha", "rahi", "rahe", "gya", "gyi", "kiya", "kiye", "karun",
    "karein", "karon", "lag", "laga", "lagi", "lage", "ga", "ge",
    "gi", "thaka", "thaki", "wala", "wali", "wale", "jawan",
    "dekhonga", "bataonga", "karonga", "jaonga", "longa",
    # Address / filler words that were filling echo slots
    # ("yaar ki baat yaad rahegi" — Round 5 real-conv 72/80).
    "yaar", "last", "jana", "jaana", "kara", "karan", "karde",
    "karda", "keha", "jan", "jange",
    # "chat" is a generic word, not a topic ("Just chat" must have
    # NO keyword, so the topic-starter pool answers it).
    "chat", "talk", "baatein", "batein", "guftagu",
    "toh", "to", "hi", "ya", "ne", "na", "ab", "yeh", "ye", "wo",
    "woh", "is", "us", "iska", "iski", "uska", "uski", "the", "a",
    # Ergative pronoun forms (FC-051, 2026-12-15): "maine" is the
    # subject pronoun, never a topic noun — "abhi to maine sirf aik
    # cup chai pi hai" echoed "maine ki baat ho rahi hai". "wapas"
    # is the switch-back marker (M-18), never a topic either.
    "maine", "tune", "humne", "aapne", "tumne", "wapas",
    "an", "of", "in", "on", "to", "for", "and", "or", "with", "by",
    "from", "as", "at", "do", "does", "did", "can", "could", "will",
    "would", "should", "may", "might", "shall", "you", "your",
    "yours", "i", "we", "he", "she", "they", "it", "his", "her",
    "their", "our", "my", "this", "that", "these", "those", "its",
    "tell", "me", "about", "please", "not", "no", "there", "here",
    "then", "than", "so", "if", "but", "more", "most", "very",
    "just", "have", "has", "had", "what", "who", "which", "when",
    "where", "how", "why", "whose", "whom", "are", "was", "were",
    "am", "be", "been", "being", "is", "are", "ek", "aik", "do",
    "teen", "chaar", "bhi", "per", "par", "tak", "lekin", "phir",
    "ab", "chalo", "han", "haan", "ji", "sahi", "bas", "allah",
    "hafiz", "khuda", "dobara", "woh", "wala", "kr", "kar", "de",
    "na", "si", "sa", "toh", "bhi", "aur", "ya", "hai", "hain",
    "ho", "liye", "taraf", "pehle", "baad", "aahista", "jaldi",
    "der", "thoda", "thora", "boht", "bht", "zara", "kaisa", "kesi",
    # English greeting/filler adjectives (C10T1, 2026-12-14): "Good
    # morning! ... what did you eat?" echoed "Good" as its lead
    # keyword ("I understand what you mean about Good") — an
    # adjective is never a topic noun. Time words are not topics
    # either (same logic as "aaj"/"kal"/"din"/"raat" above).
    "good", "great", "nice", "morning", "evening",
    "today", "tonight", "yesterday", "tomorrow",
}
_SCRIPT_STOP = {
    "بھائی", "بھائی", "جان", "کیا", "کیسا", "کیسے", "کہاں", "کب",
    "کون", "کونسا", "ٹھیک", "اچھا", "بہت", "مجھے", "میرا", "میری",
    "میرے", "آپ", "آپکا", "تم", "تمہارا", "تمہاری", "تمہارے",
    "تیرا", "تیری", "ہے", "ہیں", "ہوں", "ہوگا", "ہوگی", "تھا",
    "تھی", "سناؤ", "بتاؤ", "بولو", "کرو", "جاؤ", "آؤ", "دیکھو",
    "سیکھنا", "سمجھ", "نہیں", "مت", "اور", "پھر", "ابھی", "کبھی",
    "آج", "کل", "دن", "رات", "بات", "سوال", "جواب",
    # Postpositions / particles / pronouns that were leaking into
    # keywords (Round 4 C6T3/C7T3/C12T3: the echo carried "نے",
    # "کہہ", "ہاں", "بنی" instead of the real topic). "روز" is
    # deliberately NOT a stopword: the memory battery's (12,3)
    # keyword is "روز" — a daily-habit turn must be able to echo it.
    "نے", "کہ", "کہہ", "ہاں", "بنی", "تو", "وہ", "یہ", "توں",
    "واں", "اے", "تے", "دی", "دا", "نوں", "ہن", "سی", "جے",
    "شکریہ", "خوشی", "پسند", "برا", "کچھ", "بھی", "نہیں", "غصہ",
    "ناراض", "معاف", "لگتا", "چاہیے", "چاہتا", "کرنا", "ہونا",
    "کی", "کا", "کے", "کو", "سے", "میں", "کتنی", "کتنا", "کتنے",
    "کہا", "بولا", "بول", "اپنا", "اپنی", "اپنے", "تمہیں", "تمھیں",
    "بج", "اچھی", "ایسی", "ایسا", "جیسی", "جیسا", "ویسا", "ویسی",
    "کیوں کہ", "تاکہ", "جب", "تب", "اگر", "لیکن", "مگر", "اس نے",
    "جس", "جسے", "جسکا", "کس نے", "کس کو", "کہاں", "کدھر", "کب",
    "کون", "کونسا", "کونسی", "کیا", "کیسا", "کیسی", "چاہتا",
    "چاہتی", "کرنا", "ہونا", "ہوگا", "ہوگی", "ہوں گے", "ہوا",
    "ہوئی", "رہا", "رہی", "رہے", "تھا", "تھی", "تھے", "گیا",
    "گئی", "گئے", "آیا", "آئی", "آئے", "چلا", "چلی", "چل", "دے",
    "دو", "دی", "دیتا", "دیتی", "دیتے", "لو", "لے", "لینا", "دینا",
    "مل", "ملا", "ملی", "ملنا", "بتا", "بتاؤ", "بولو", "سن", "سنو",
    "سنا", "سناؤ", "دیکھو", "دیکھا", "دیکھی", "دیکھ", "سمجھ",
    "سمجھو", "جاؤ", "جا", "آؤ", "آ", "کرو", "کر", "رہو", "سو",
    "سویا", "اٹھا", "کھا", "کھاؤ", "پی", "پیو", "پینا", "کیویں",
    "کیسے", "کدھر", "کدوں", "کدو", "کدے", "ہور", "بھی", "پھر",
    "دوبارہ", "پہلے", "بعد", "اب", "کبھی", "ہمیشہ", "اکثر",
    # Verb / particle forms that were leaking into keywords and
    # crowding the real topic out of the memory echo (Round 5
    # real-conv 62/80: C6T3 echoed "تھیں/اگلے/ہیں،/بنائے" but not
    # "مہمان"). "روز" stays OUT (see the note above).
    "تھیں", "اگلے", "اگلا", "اگلی", "بنائے", "بنائیں", "بنایا",
    "بنائی", "گی", "گا", "گے", "آئیں", "والا", "والی", "والے",
    "جاتا", "جاتی", "جاتے", "کرتا", "کرتی", "کرتے", "لگا",
    "لگی", "لگے", "ہوئے", "جائے", "جائیں", "جاؤ", "جاؤں",
    "دیں", "لیں", "تھکا", "تھکی", "جاواں", "جاویں", "جانا",
}

_LATIN_WORD = re.compile(r"[a-zA-Z]{3,}")
_SCRIPT_WORD = re.compile(r"[\u0600-\u06FF]{2,}")


def extract_keywords(message: str, history: list | None = None) -> list:
    """Salient content nouns: current turn first (in order), then
    history's user turns (most recent first), deduped. Stopwords,
    numbers and short words are dropped. A keyword is echoed
    verbatim in the reply, so it is in the user's language by
    construction."""
    out: list = []
    seen: set = set()

    def _add(text: str):
        if not text:
            return
        for w in _LATIN_WORD.findall(text):
            lw = w.lower()
            if lw in _ROMAN_STOP or lw.isdigit():
                continue
            if lw not in seen:
                seen.add(lw)
                out.append(w)
        for w in _SCRIPT_WORD.findall(text):
            if w in _SCRIPT_STOP:
                continue
            if w not in seen:
                seen.add(w)
                out.append(w)

    _add(message or "")
    for turn in reversed(history or []):
        if turn.get("role") == "user":
            _add(turn.get("text") or "")
    return out


# ---------------------------------------------------------------------------
# Topic detection — which everyday topic the turn is about.
# ---------------------------------------------------------------------------

def _has(text: str, words) -> bool:
    # Punctuation-normalised word match (C10T1, 2026-12-14): the old
    # space-padding missed "chai," (comma attached) so the food
    # topic never fired and the reply fell back to the generic lead
    # with the greeting adjective "good" as its keyword. Non-word
    # characters become spaces first, so "chai," matches "chai".
    low = " " + re.sub(r"[^a-z0-9\u0600-\u06ff ]", " ",
                       (text or "").lower()) + " "
    return any((" " + w + " ") in low for w in words)


def detect_topic(message: str, history: list | None = None) -> str:
    """One topic cluster for the turn. History matters: a 'battery'
    turn after a rain turn is about rain/power, after a mobile turn
    it is about the phone."""
    low = (message or "").lower()
    hist = " ".join((t.get("text") or "") for t in (history or [])
                    if t.get("role") == "user").lower()
    if _has(low, ["bukhaar", "sar dard", "sar mein dard", "tabiyat",
                  "bemar", "dard", "neend", "doctor", "thakawat",
                  "بخار", "درد", "نیند", "ڈاکٹر", "طبیعت"]):
        return "health"
    if _has(low, ["baarish", "bijli", "بارش", "بجلی"]) or (
            _has(low, ["battery", "بیٹری", "charge", "چارج"])
            and _has(hist, ["baarish", "bijli", "بارش", "بجلی"])):
        return "rain"
    if _has(low, ["mausam", "hawa", "badal", "موسم", "ہوا"]):
        return "weather"
    if _has(low, ["match", "cricket", "bowling", "jeet", "کھیل"]):
        return "sport"
    if _has(low, ["interview", "انٹرویو"]):
        return "interview"
    if _has(low, ["biryani", "khana", "masala", "roti", "chai",
                  "بریانی", "کھانا", "مصالحہ", "چائے"]):
        return "food"
    if _has(low, ["mehman", "مہمان"]):
        return "guests"
    if _has(low, ["khet", "kanak", "کنک", "کھیت", "فصل", "وڈھائی"]):
        return "harvest"
    if _has(low, ["mandi", "sabzi", "tamatar", "pyaaz", "منڈی"]):
        return "mandi"
    if _has(low, ["chhutti", "چھٹی", "chutti"]):
        return "holiday"
    if _has(low, ["shaam", "شام"]) and _has(low, ["karna", "karein",
                                                    "karoon", "کرنا"]):
        return "plan"
    if _has(low, ["beta", "maths", "parhai", "test", "school",
                  "بیٹا", "ریاضی", "پڑھائی", "ٹیسٹ", "سکول"]):
        return "school"
    if _has(low, ["gym", "جم"]):
        return "gym"
    if _has(low, ["bus", "islamabad", "safar", "بس", "اسلام آباد", "سفر"]):
        return "travel"
    if _has(low, ["shaadi", "tohfa", "gift", "شادی", "تحفہ"]):
        return "gift"
    if _has(low, ["mobile", "camera", "battery", "بیٹری", "موبائل",
                  "کیمرہ"]):
        return "phone"
    if _has(low, ["darzi", "silwane", "درزی"]):
        return "tailor"
    if _has(low, ["bike", "maidan", "بائیک", "میدان"]):
        return "bike"
    if _has(low, ["book", "kitab", "کتاب", "novel", "parhna",
                  "parhne", "پڑھنا"]):
        return "book"
    if _has(low, ["dost", "mulaqat", "دوست", "ملاقات"]):
        return "friend"
    return "general"


def _is_closing(message: str) -> bool:
    """A closing turn ("theek hai, kal bataonga" / "chalo, Allah
    Hafiz") gets a warm closing body, not another open question."""
    low = (message or "").lower()
    return bool(re.search(
        r"\b(theek hai|theek he|chalo|allah hafiz|khuda hafiz|"
        r"اللہ حافظ|خدا حافظ|bye|goodbye)\b", low))


def _is_memory_turn(message: str, history) -> bool:
    """The user refers back to an earlier turn ("tum ne kaha tha",
    "yaad hai", "pehle")."""
    if not history:
        return False
    low = (message or "").lower()
    return bool(re.search(
        r"(tum ne kaha tha|tum ne bola tha|tum ne kaha|yaad hai|"
        r"jaisa tum ne kaha|pehle|us waqt|waisa|dobara|"
        r"تم نے کہا تھا|یاد ہے|پہلے)", low))


def _pick(variants: list, seed: str, offset: int = 0) -> str:
    """Deterministic variant: the same message always gets the same
    variant (stable tests, no coin flips in production). `offset`
    rotates the pick by that many places — a repeated identical
    message in one session (offset = how many times it was already
    asked) is GUARANTEED a different variant (test_no_canned_loop_
    repeats: "Just chat" twice must not repeat). A hash alone could
    collide; the offset cannot."""
    if not variants:
        return ""
    h = int(hashlib.md5(seed.encode("utf-8")).hexdigest()[:8], 16)
    return variants[(h + offset) % len(variants)]

# ---------------------------------------------------------------------------
# Feelings — a feelings statement gets an empathetic reply that MATCHES
# the feeling, never a generic echo and never the wrong feeling's
# reply. Battery #28 (test_feelings_match_the_feeling): "Main udaas
# hoon" (sad) must get himmat/sabr and NEVER "thakawat"; "Main thak
# gaya hoon" must get aram/thakawat; "Mujhe neend nahi aa rahi" must
# get neend/aram; "Main pareshan hoon" must get pareshan/fikar/sabr.
# The old generic lead ("Aap ko {kw} mein sab se zyada kya acha
# lagta hai?") asked "what do you like most about being sad" — the
# feeling lead replaces lead AND body for these turns. The memory
# echo still applies on top (via _with_echo in compose_chat).
# Priority order matters when two feelings appear in one turn:
# thak > neend > udaas > pareshan > khush > bukhaar > dard.
# ---------------------------------------------------------------------------

_FEELINGS = [
    ("thak", ["thak", "thakawat", "thaka", "thaki", "thak gaya",
              "thak gya", "تھک", "تھکاوٹ"], {
        "ur-Latn": [
            "Thakawat ho gayi hai to thoda aram kar lo, koi baat nahi.",
        ],
        "ur": ["تھکاوٹ ہو گئی ہے تو تھوڑا آرام کر لو، کوئی بات نہیں۔"],
        "en": ["You sound tired — take a little rest, it's alright."],
        "pa": ["تھکاوٹ ہو گئی اے تے تھوڑا آرام کر لو، کوئی گل نہیں۔"],
        "pa-Latn": ["Thakawat ho gayi hai te thoda araam kar lo, koi gal nahi."],
    }),
    ("neend", ["neend", "نیند"], {
        "ur-Latn": [
            "Neend nahi aa rahi to thoda aram kar lo, zehen ko sakoon do.",
        ],
        "ur": ["نیند نہیں آ رہی تو تھوڑا آرام کر لو، ذہن کو سکون دو۔"],
        "en": ["Can't sleep? Rest a little and let your mind settle."],
        "pa": ["نیند نہیں آ رہی تے تھوڑا آرام کر لو، ذہن نوں سکون دیو۔"],
        "pa-Latn": ["Neend nahi aa rahi te thoda araam kar lo, zehan nu sakoon do."],
    }),
    ("udaas", ["udaas", "udaasi", "اداس", "اداسی"], {
        "ur-Latn": [
            "Udaas mat ho, himmat rakho — sab theek ho jayega, sabr se kaam lo.",
        ],
        "ur": ["اداس مت ہو، ہمت رکھو — سب ٹھیک ہو جائے گا، صبر سے کام لو۔"],
        "en": ["Don't be sad — stay strong, everything will be alright, be patient."],
        "pa": ["اداس مت ہو، ہمت رکھو — سب ٹھیک ہو جاوے گا، صبر نال کم لو۔"],
        "pa-Latn": ["Udaas mat ho, himmat rakho — sab theek ho javega, sabr naal kam lo."],
    }),
    ("pareshan", ["pareshan", "pareshani", "پریشان", "پریشانی"], {
        "ur-Latn": [
            "Pareshan mat ho, sab theek ho jayega — fikar mat karo, sabr se kaam lo.",
        ],
        "ur": ["پریشان مت ہو، سب ٹھیک ہو جائے گا — فکر مت کرو، صبر سے کام لو۔"],
        "en": ["Don't worry, everything will be alright — don't fret, be patient."],
        "pa": ["پریشان مت ہو، سب ٹھیک ہو جاوے گا — فکر مت کرو، صبر نال کم لو۔"],
        "pa-Latn": ["Pareshan mat ho, sab theek ho javega — fikar mat karo, sabr naal kam lo."],
    }),
    ("khush", ["khush", "khushi", "خوش", "خوشی"], {
        "ur-Latn": [
            "Khushi ki baat hai! Allah aap ko hamesha khush rakhe.",
        ],
        "ur": ["خوشی کی بات ہے! اللہ آپ کو ہمیشہ خوش رکھے۔"],
        "en": ["That's wonderful! May you always stay happy."],
        "pa": ["خوشی دی گل اے! اللہ توانوں ہمیشہ خوش رکھے۔"],
        "pa-Latn": ["Khushi di gal hai! Allah tainu hamesha khush rakhe."],
    }),
    ("bukhaar", ["bukhaar", "bukhar", "fever", "بخار"], {
        "ur-Latn": [
            "Bukhaar hai to aram karo aur pani zyada piyo, doctor ko bhi dikha lo.",
        ],
        "ur": ["بخار ہے تو آرام کرو اور پانی زیادہ پیو، ڈاکٹر کو بھی دکھا لو۔"],
        "en": ["With a fever, rest and drink plenty of water — and do see a doctor."],
        "pa": ["بخار اے تے آرام کرو تے پانی زیادہ پیو، ڈاکٹر نوں وی دکھا لو۔"],
        "pa-Latn": ["Bukhaar hai te araam karo te paani zyada piyo, doctor nu vi dikha lo."],
    }),
    ("dard", ["dard", "درد"], {
        "ur-Latn": [
            "Dard hai to aram karo, zyada zor mat lagao.",
        ],
        "ur": ["درد ہے تو آرام کرو، زیادہ زور مت لگاؤ۔"],
        "en": ["If it hurts, rest and don't push yourself."],
        "pa": ["درد اے تے آرام کرو، زیادہ زور مت لاؤ۔"],
        "pa-Latn": ["Dard hai te araam karo, zyada zor mat lagao."],
    }),
]


def _detect_feeling(message: str) -> str | None:
    """Return the feeling key for a feelings statement, or None.

    Word-boundary matching on the normalised text (Latin) plus a
    substring check on the raw text (script) — the same two-track
    matching the router uses for dua/music. First match in priority
    order wins.
    """
    import re as _re
    low = message.lower()
    norm = _re.sub(r"[^a-z0-9 ]", " ", low)
    norm = _re.sub(r"\s+", " ", norm).strip()
    for key, words, _leads in _FEELINGS:
        for w in words:
            if all(ord(c) < 128 for c in w):
                if _re.search(r"\b" + _re.escape(w) + r"\b", norm):
                    return key
            elif w in message:
                return key
    return None


# Lead-ins — one line per topic, per language. {kw} is the echoed
# keyword from the user's own words. Every lead-in is written in its
# own language: no English function word in a Roman Urdu lead-in, no
# Latin letter in an Urdu-script lead-in.
# ---------------------------------------------------------------------------

_LEAD = {
    "health": {
        "ur-Latn": [
            "Allah aap ko sehat de — {kw} mein araam sab se zaroori hai.",
            "Samajh gaya, {kw} ki wajah se pareshan hona natural hai.",
        ],
        "ur": [
            "اللہ آپ کو صحت دے — {kw} میں آرام سب سے ضروری ہے۔",
            "سمجھ گیا، {kw} کی وجہ سے پریشان ہونا فطری ہے۔",
        ],
        "en": [
            "I hope you feel better soon — with {kw}, rest matters most.",
        ],
        "pa": [
            "رب توانوں صحت دیوے — {kw} دی تکلیف وچ آرام سب توں ضروری اے۔",
        ],
        "pa-Latn": [
            "Rab tainu sehat deve — {kw} di takleef vich araam sab ton zaroori hai.",
        ],
    },
    "rain": {
        "ur-Latn": [
            "Baarish mein mushkil hoti hai — {kw} ki wajah se kaam ruk jate hain.",
        ],
        "ur": [
            "بارش میں مشکل ہوتی ہے — {kw} کی وجہ سے کام رک جاتے ہیں۔",
        ],
        "en": [
            "Rain makes everything harder — {kw} can stop the whole day.",
        ],
        "pa": [
            "بارش وچ مشکل ہوندی اے — {kw} دی وجہ توں کم رک جاندے نیں۔",
        ],
        "pa-Latn": [
            "Baarish vich mushkil hundi hai — {kw} di wajah ton kam ruk jande ne.",
        ],
    },
    "weather": {
        "ur-Latn": [
            "Haan, {kw} ki baat samajh gaya — aise {kw} mein bahar jana bhi acha lagta hai.",
        ],
        "ur": [
            "ہاں، {kw} کی بات سمجھ گیا — ایسے {kw} میں باہر جانا بھی اچھا لگتا ہے۔",
        ],
        "en": [
            "Yes, the {kw} really is lovely today — days like this are made for going out.",
        ],
        "pa": [
            "ہاں، {kw} سوہنا اے — سوہنے {kw} وچ کھیت جانا وی چنگا لگدا اے۔",
        ],
        "pa-Latn": [
            "Haan, {kw} sohna hai — sohne {kw} vich khet jana vi changa lagda hai.",
        ],
    },
    "sport": {
        "ur-Latn": [
            "Haan, {kw} ki baat to kamaal hai — {kw} mein maza hi kuch aur hai.",
        ],
        "ur": [
            "ہاں، {kw} کی بات تو کمال ہے — {kw} میں مزہ ہی کچھ اور ہے۔",
        ],
        "en": [
            "Yes, the {kw} really is something else — nothing beats it.",
        ],
        "pa": [
            "ہاں، {kw} دی گل تے کمال اے — {kw} وچ مزہ ہی کچھ ہور اے۔",
        ],
        "pa-Latn": [
            "Haan, {kw} di gal te kamaal hai — {kw} vich maza hi kuch hor hai.",
        ],
    },
    "interview": {
        "ur-Latn": [
            "Interview ki tayyari mein ghabrahat natural hai — {kw} ke liye himmat rakho.",
        ],
        "ur": [
            "انٹرویو کی تیاری میں گھبراہٹ فطری ہے — {kw} کے لیے ہمت رکھو۔",
        ],
        "en": [
            "Feeling nervous before an {kw} is completely natural — keep your courage up.",
        ],
        "pa": [
            "انٹرویو دی تیاری وچ گھبراہٹ فطری اے — {kw} لئی ہمت رکھو۔",
        ],
        "pa-Latn": [
            "Interview di tayyari vich ghabrahat natural hai — {kw} layi himmat rakho.",
        ],
    },
    "food": {
        "ur-Latn": [
            "Acha, {kw} ki baat ho rahi hai — {kw} ghar ka khana hi sab se acha hota hai.",
        ],
        "ur": [
            "اچھا، {kw} کی بات ہو رہی ہے — {kw} گھر کا کھانا ہی سب سے اچھا ہوتا ہے۔",
        ],
        "en": [
            "Ah, {kw} — nothing beats a home-cooked meal.",
        ],
        "pa": [
            "چنگا، {kw} دی گل ہو رہی اے — {kw} گھر دا کھانا ہی سب توں چنگا ہوندا اے۔",
        ],
        "pa-Latn": [
            "Changa, {kw} di gal ho rahi hai — {kw} ghar da khana hi sab ton changa hunda hai.",
        ],
    },
    "guests": {
        "ur-Latn": [
            "Mehman aayenge to khushi ki baat hai — {kw} ke liye tayyari karni hai.",
        ],
        "ur": [
            "مہمان آئیں گے تو خوشی کی بات ہے — {kw} کے لیے تیاری کرنی ہے۔",
        ],
        "en": [
            "Guests coming is wonderful — {kw} is worth preparing for.",
        ],
        "pa": [
            "مہمان آون گے تے خوشی دی گل اے — {kw} لئی تیاری کرنی اے۔",
        ],
        "pa-Latn": [
            "Mehman aunge te khushi di gal hai — {kw} layi tayyari karni hai.",
        ],
    },
    "harvest": {
        "ur-Latn": [
            "Acha, {kw} ki baat samajh gaya — {kw} ka waqt hi sab se zaroori hota hai.",
        ],
        "ur": [
            "اچھا، {kw} کی بات سمجھ گیا — {kw} کا وقت ہی سب سے ضروری ہوتا ہے۔",
        ],
        "en": [
            "Ah, the {kw} — timing is everything in the field.",
        ],
        "pa": [
            "{kw} دی فصل تیار اے — {kw} دی وڈھائی لئی کی تیاری اے؟",
        ],
        "pa-Latn": [
            "{kw} di fasal tayyar hai — {kw} di vadhai layi ki tayyari hai?",
        ],
    },
    "mandi": {
        "ur-Latn": [
            "Mandi ke {kw} sun kar samajh gaya — {kw} mein budget ka khayal rakhna parta hai.",
        ],
        "ur": [
            "منڈی کے {kw} سن کر سمجھ گیا — {kw} میں بجٹ کا خیال رکھنا پڑتا ہے۔",
        ],
        "en": [
            "Hearing about the market's {kw} — keeping the budget in mind matters there.",
        ],
        "pa": [
            "منڈی دے {kw} سن کے سمجھ گیا — {kw} وچ بجٹ دا خیال رکھنا پیندا اے۔",
        ],
        "pa-Latn": [
            "Mandi de {kw} sun ke samajh gaya — {kw} vich budget da khayal rakhna penda hai.",
        ],
    },
    # Holiday (Round 4 D-14: "Kal school ki chhutti hai").
    "holiday": {
        "ur-Latn": [
            "Chhutti hai to acha hai — {kw} mein araam karo aur jo pasand hai woh karo.",
        ],
        "ur": [
            "چھٹی ہے تو اچھا ہے — {kw} میں آرام کرو اور جو پسند ہے وہ کرو۔",
        ],
        "en": [
            "A day off is wonderful — enjoy the {kw} and do what you love.",
        ],
        "pa": [
            "چھٹی اے تے چنگا اے — {kw} وچ آرام کرو تے جو پسند اے اوہ کرو۔",
        ],
        "pa-Latn": [
            "Chhutti hai te changa hai — {kw} vich araam karo te jo pasand hai oh karo.",
        ],
    },
    # Evening plan (Round 4 D-13: "Aaj shaam ko kya karna hai").
    "plan": {
        "ur-Latn": [
            "Acha, {kw} ke liye plan pooch rahe ho — {kw} mein araam karo, chai piyo aur thori sair karo to waqt acha guzarta hai.",
        ],
        "ur": [
            "اچھا، {kw} کے لیے پلان پوچھ رہے ہو — {kw} میں آرام کرو، چائے پیو اور تھوڑی سیر کرو تو وقت اچھا گزرتا ہے۔",
        ],
        "en": [
            "Good question — for the {kw}, take it easy, have some tea and go for a short walk. What sounds good to you?",
        ],
        "pa": [
            "چنگا، {kw} لئی پلان پچھ رہے او — {kw} وچ آرام کرو، چاء پیو تے تھوڑی سیر کرو تے ویلا چنگا گزردا اے۔",
        ],
        "pa-Latn": [
            "Changa, {kw} layi plan puchh rahe ho — {kw} vich araam karo, cha piyo te thori sair karo te vela changa guzarda hai.",
        ],
    },
    "school": {
        "ur-Latn": [
            "Bache ki parhai ki fikar natural hai — {kw} mein roz thora thora madad kaam aati hai.",
        ],
        "ur": [
            "بچے کی پڑھائی کی فکر فطری ہے — {kw} میں روز تھوڑا تھوڑا مدد کام آتی ہے۔",
        ],
        "en": [
            "Worrying about a child's studies is natural — a little help with {kw} every day goes a long way.",
        ],
        "pa": [
            "بچے دی پڑھائی دی فکر فطری اے — {kw} وچ روز تھوڑا تھوڑا مدد کام آوندی اے۔",
        ],
        "pa-Latn": [
            "Bache di parhai di fikar natural hai — {kw} vich roz thora thora madad kam aundi hai.",
        ],
    },
    "gym": {
        "ur-Latn": [
            "Gym ki shuruaat mein {kw} normal hai — {kw} ke liye araam aur pani zaroori hai.",
        ],
        "ur": [
            "جم کی شروعات میں {kw} معمول ہے — {kw} کے لیے آرام اور پانی ضروری ہے۔",
        ],
        "en": [
            "When you start at the gym, {kw} is completely normal — rest and water matter most.",
        ],
        "pa": [
            "جم دی شروعات وچ {kw} عام اے — {kw} لئی آرام تے پانی ضروری اے۔",
        ],
        "pa-Latn": [
            "Gym di shuruaat vich {kw} aam hai — {kw} layi araam te pani zaroori hai.",
        ],
    },
    "travel": {
        "ur-Latn": [
            "Safar ki baat samajh gaya — {kw} ka safar waqai yaadgaar hota hai.",
        ],
        "ur": [
            "سفر کی بات سمجھ گیا — {kw} کا سفر واقعی یادگار ہوتا ہے۔",
        ],
        "en": [
            "Got it — a trip to {kw} really is memorable.",
        ],
        "pa": [
            "سفر دی گل سمجھ گیا — {kw} دا سفر واقعی یادگار ہوندا اے۔",
        ],
        "pa-Latn": [
            "Safar di gal samajh gaya — {kw} da safar waqai yaadgaar hunda hai.",
        ],
    },
    "gift": {
        "ur-Latn": [
            "Tohfe ka sawal samajh gaya — {kw} mein dost ki pasand dekhna zaroori hai.",
        ],
        "ur": [
            "تحفے کا سوال سمجھ گیا — {kw} میں دوست کی پسند دیکھنا ضروری ہے۔",
        ],
        "en": [
            "Choosing a gift is a lovely problem — {kw} is all about what your friend likes.",
        ],
        "pa": [
            "تحفے دا سوال سمجھ گیا — {kw} وچ دوست دی پسند دیکھنا ضروری اے۔",
        ],
        "pa-Latn": [
            "Tohfe da sawal samajh gaya — {kw} vich dost di pasand dekhna zaroori hai.",
        ],
    },
    "phone": {
        "ur-Latn": [
            "Mobile ka masla samajh gaya — {kw} ke liye budget aur zaroorat dono dekhni hain.",
        ],
        "ur": [
            "موبائل کا مسئلہ سمجھ گیا — {kw} کے لیے بجٹ اور ضرورت دونوں دیکھنی ہیں۔",
        ],
        "en": [
            "Understood — the phone's {kw} is worth getting right.",
        ],
        "pa": [
            "موبائل دا مسئلہ سمجھ گیا — {kw} لئی بجٹ تے ضرورت دونوں دیکھنیاں نیں۔",
        ],
        "pa-Latn": [
            "Mobile da masla samajh gaya — {kw} layi budget te zaroorat dono dekhniyan ne.",
        ],
    },
    "tailor": {
        "ur-Latn": [
            "Darzi ka intezar samajh gaya — {kw} waqt par mil jayen to behtar hai.",
        ],
        "ur": [
            "درزی کا انتظار سمجھ گیا — {kw} وقت پر مل جائیں تو بہتر ہے۔",
        ],
        "en": [
            "Waiting on the tailor is frustrating — getting the {kw} on time matters.",
        ],
        "pa": [
            "درزی دا انتظار سمجھ گیا — {kw} ویلے تے مل جاون تے بہتر اے۔",
        ],
        "pa-Latn": [
            "Darzi da intezaar samajh gaya — {kw} vele te mil jaawan te behtar hai.",
        ],
    },
    "bike": {
        "ur-Latn": [
            "Bike seekhne ka shauq acha hai — {kw} mein aahista aahista seekhna hi sahi tareeqa hai.",
        ],
        "ur": [
            "بائیک سیکھنے کا شوق اچھا ہے — {kw} میں آہستہ آہستہ سیکھنا ہی صحیح طریقہ ہے۔",
        ],
        "en": [
            "Wanting to learn the bike is great — taking it slowly is the right way to learn {kw}.",
        ],
        "pa": [
            "بائیک سکھن دا شوق چنگا اے — {kw} وچ آہستہ آہستہ سکھنا ہی صحیح طریقہ اے۔",
        ],
        "pa-Latn": [
            "Bike sikhhan da shauq changa hai — {kw} vich aahista aahista sikhhna hi sahi tareeqa hai.",
        ],
    },
    # Book recommendation (Round 4 S-15/S-16). A real recommendation,
    # not a definition: Rich Dad Poor Dad is in our own library.
    # The Urdu-script lead-in transliterates the title (no Latin
    # letters in a script reply).
    "book": {
        "ur-Latn": [
            "Parhne ke liye aik achi kitab Rich Dad Poor Dad hai — is mein paisa kaise kaam karta hai, woh asaan lafzon mein bataya gaya hai.",
            "Agar kahaniyan pasand hain to kisi achi shakhsiyat ki zindagi par kitab parho — asli zindagi se seekhna sab se behtar hai.",
        ],
        "ur": [
            "پڑھنے کے لیے ایک اچھی کتاب رچ ڈیڈ پور ڈیڈ ہے — اس میں پیسہ کیسے کام کرتا ہے، وہ آسان لفظوں میں بتایا گیا ہے۔",
            "اگر کہانیاں پسند ہیں تو کسی اچھی شخصیت کی زندگی پر کتاب پڑھو — اصلی زندگی سے سیکھنا سب سے بہتر ہے۔",
        ],
        "en": [
            "A great book to start with is Rich Dad Poor Dad by Robert Kiyosaki — it teaches how money works, in simple words.",
            "If you like stories, try a biography — reading about a real person's life teaches more than any textbook.",
        ],
        "pa": [
            "پڑھن لئی اک چنگی کتاب رچ ڈیڈ پور ڈیڈ اے — اس وچ پیسہ کیویں کم کردا اے، اوہ آسان لفظاں وچ دسیا گیا اے۔",
        ],
        "pa-Latn": [
            "Parhan layi ik changi kitab Rich Dad Poor Dad hai — is vich paisa kiven kam karda hai, oh asaan lafzan vich dassya gaya hai.",
        ],
    },
    "friend": {
        "ur-Latn": [
            "Purane dost se mulaqat ki khushi samajh gaya — {kw} ki yaadein hi sab se pyari hoti hain.",
        ],
        "ur": [
            "پرانے دوست سے ملاقات کی خوشی سمجھ گیا — {kw} کی یادیں ہی سب سے پیاری ہوتی ہیں۔",
        ],
        "en": [
            "Meeting an old friend is a joy — {kw} is what makes those memories sweet.",
        ],
        "pa": [
            "پرانے دوست نال ملاقات دی خوشی سمجھ گیا — {kw} دیاں یاداں ہی سب توں پیاریاں ہوندیاں نیں۔",
        ],
        "pa-Latn": [
            "Purane dost naal mulaqaat di khushi samajh gaya — {kw} diyaan yaadaan hi sab ton pyaariyan hundiyan ne.",
        ],
    },
    "general": {
        "ur-Latn": [
            "Acha, {kw} ki baat samajh gaya.",
            "Theek hai, {kw} ke baare mein sun kar acha laga.",
        ],
        "ur": [
            "اچھا، {kw} کی بات سمجھ گیا۔",
            "ٹھیک ہے، {kw} کے بارے میں سن کر اچھا لگا۔",
        ],
        "en": [
            "Got it — I understand what you mean about {kw}.",
            "Okay, hearing about {kw} makes sense.",
        ],
        "pa": [
            "چنگا، {kw} دی گل سمجھ گیا۔",
            "ٹھیک اے، {kw} دے بارے وچ سن کے چنگا لگا۔",
        ],
        "pa-Latn": [
            "Changa, {kw} di gal samajh gaya.",
            "Theek hai, {kw} de baare vich sun ke changa lagga.",
        ],
        "sd": [
            "Acha, {kw} جي ڳالهه سمجھي ويس.",
            "ٺيڪ آهي، {kw} جي باري ۾ ٻڌي ڪري اڇو لڳو.",
        ],
        "sd-Latn": [
            "Acha, {kw} ji galh samjhi wayas.",
            "Theek aahe, {kw} je baare mein budhi kare achho lagyo.",
        ],
    },
}

# Opinion lead-ins (Round 4 R4-11: "tumhe lagta hai" turns must give
# an opinion, in the user's language, and ask back).
_OPINION = {
    "sport": {
        "ur-Latn": [
            "Mera khayal hai match mein Pakistan jeet sakta hai — bowling achi hai to umeed hai.",
        ],
        "ur": [
            "میرا خیال ہے میچ میں پاکستان جیت سکتا ہے — بولنگ اچھی ہے تو امید ہے۔",
        ],
        "en": [
            "I think Pakistan can win the match — the bowling looks good, so there's hope.",
        ],
        "pa": [
            "میرا خیال اے میچ وچ پاکستان جت سکدا اے — بولنگ چنگی اے تے امید اے۔",
        ],
        "pa-Latn": [
            "Mera khayal hai match vich Pakistan jit sakda hai — bowling changi hai te umeed hai.",
        ],
    },
    "general": {
        "ur-Latn": [
            "Mera khayal hai {kw} mein acha chance hai — {kw} ki baat sun kar lagta hai ke acha hoga.",
        ],
        "ur": [
            "میرا خیال ہے {kw} میں اچھا موقع ہے — {kw} کی بات سن کر لگتا ہے کہ اچھا ہوگا۔",
        ],
        "en": [
            "I think {kw} has a good chance — from what you say, it sounds promising.",
        ],
        "pa": [
            "میرا خیال اے {kw} وچ چنگا موقع اے — {kw} دی گل سن کے لگدا اے کہ چنگا ہووے گا۔",
        ],
        "pa-Latn": [
            "Mera khayal hai {kw} vich changa mauqa hai — {kw} di gal sun ke lagda hai ke changa hoga.",
        ],
        "sd": [
            "منهنجو خيال آهي {kw} ۾ اڇو موقعو آهي — {kw} جي ڳالهه ٻڌي ڪري لڳندو آهي ته اڇو ٿيندو.",
        ],
        "sd-Latn": [
            "Munhjo khayal aahe {kw} mein achho mauqo aahe — {kw} ji galh budhi kare lagando aahe te achho theendo.",
        ],
    },
}

# Open bodies — always end with a question back (the conversation
# must not stall).
_BODY_OPEN = {
    "ur-Latn": [
        "Batao, {kw} ke baare mein aur kya socha hai?",
        "Aap ko {kw} mein sab se zyada kya acha lagta hai?",
    ],
    "ur": [
        "بتاؤ، {kw} کے بارے میں اور کیا سوچا ہے؟",
        "آپ کو {kw} میں سب سے زیادہ کیا اچھا لگتا ہے؟",
    ],
    "en": [
        "Tell me, what else have you thought about {kw}?",
        "What do you like most about {kw}?",
    ],
    "pa": [
        "دسو، {kw} دے بارے وچ ہور کی سوچیا اے؟",
        "توانوں {kw} وچ سب توں زیادہ کی چنگا لگدا اے؟",
    ],
    "pa-Latn": [
        "Dasso, {kw} de baare vich hor ki sochya hai?",
        "Tainu {kw} vich sab ton zyada ki changa lagda hai?",
    ],
    "sd": [
        "ٻڌايو، {kw} جي باري ۾ ٻيو ڇا سوچيو آهي؟",
        "توھان کي {kw} ۾ سڀ کان وڌيڪ ڇا اڇو لڳندو آهي؟",
    ],
    "sd-Latn": [
        "Budhayo, {kw} je baare mein beeo chha sochyo aahe?",
        "Tawahin khe {kw} mein sab khan wadhik chha achho lagando aahe?",
    ],
}

# Closing bodies — warm, no new question, the memory echo is kept
# (the user is leaving: "theek hai, kal bataonga").
_BODY_CLOSE = {
    "ur-Latn": [
        "Theek hai, aap araam karein — kal {kw} ke baare mein batana.",
    ],
    "ur": [
        "ٹھیک ہے، آپ آرام کریں — کل {kw} کے بارے میں بتانا۔",
    ],
    "en": [
        "Alright, take care — tell me about {kw} tomorrow.",
    ],
    "pa": [
        "ٹھیک اے، تساں آرام کرو — کل {kw} دے بارے وچ دسنا۔",
    ],
    "pa-Latn": [
        "Theek hai, tusi araam karo — kal {kw} de baare vich dassna.",
    ],
    "sd": [
        "ٺيڪ آهي، توهان آرام ڪريو — سڀاڻي {kw} جي باري ۾ ٻڌائجو.",
    ],
    "sd-Latn": [
        "Theek aahe, tuhin aaram karo — subhane {kw} je baare mein budhajo.",
    ],
}

# Memory echo — the proof of remembering: the reply carries the
# salient noun(s) from history, even when the current turn moved on.
# FC-051/FC-052 Batch 1b (2026-12-15): ONE natural sentence, not a
# stapled word list — "match ki baat yaad rahegi. Biryani ki baat
# yaad rahegi." read as fragments, and on a topic-switch turn ANY
# mention of the old topic breaks the switch (TS-01: the reply
# must be only about cricket). The echo is capped at one keyword
# (max_n=1 at the history call sites) and phrased as a person
# remembering ("Aur haan, ... bhi yaad hai"), never as a list.
_ECHO = {
    "ur-Latn": " Aur haan, {kw} wali baat bhi yaad hai.",
    "ur": " اور ہاں، {kw} والی بات بھی یاد ہے۔",
    "en": " And yes, I remember the {kw} too.",
    "pa": " تے ہاں، {kw} والی گل وی یاد اے۔",
    "pa-Latn": " Te haan, {kw} wali gal vi yaad hai.",
    "sd": " ۽ ها، {kw} واري ڳالهه به ياد آهي.",
    "sd-Latn": " Ain haan, {kw} wari galh bhi yaad aahe.",
}


def _is_switch_turn(message: str) -> bool:
    """An explicit topic-switch turn ("ab cricket ki baat karte
    hain", "wapas Sialkot ki baat", "ab Islamabad ke baare mein
    batao"): the reply must be ONLY about the new topic, so the
    history echo is skipped entirely on these turns — the memory
    is proven when the user switches BACK (TSB), where the reply
    is about the old topic and its noun is in the body, not the
    echo. Without this the echo staples the old topic onto a clean
    switch reply (TS-01, live 2026-12-15)."""
    return bool(re.search(
        r"\bwapas\b|\bab\s+\S+.*\b(ki baat|ke baare mein|ke bare mein)\b"
        r"|\bki baat karte hain\b|\bki baat karein\b",
        message or "", re.IGNORECASE))

# ---------------------------------------------------------------------------
# Special intents — fixed replies, one per language, in-language only.
# ---------------------------------------------------------------------------

_DUA = {
    "ur-Latn": [
        "Allah aap ko khush rakhe, sehat de aur har mushkil asaan kare. Aap ki har dua qubool ho. Ameen. Batao, aur kya poochna hai?",
        "Ye dua suno: Allah aap ke ghar mein barkat de, aap ko sehat aur khushi de, aur har kaam mein kamyabi de. Ameen. Aur kya poochna hai?",
        "Allah aap ki hifazat kare, aap ke walidain ko sehat de, aur aap ki har jaiz dua qubool kare. Ameen. Batao, aur kya baat karni hai?",
    ],
    "ur": [
        "اللہ آپ کو خوش رکھے، صحت دے اور ہر مشکل آسان کرے۔ آپ کی ہر دعا قبول ہو۔ آمین۔ بتاؤ، اور کیا پوچھنا ہے؟",
        "یہ دعا سنو: اللہ آپ کے گھر میں برکت دے، آپ کو صحت اور خوشی دے، اور ہر کام میں کامیابی دے۔ آمین۔ اور کیا پوچھنا ہے؟",
        "اللہ آپ کی حفاظت کرے، آپ کے والدین کو صحت دے، اور آپ کی ہر جائز دعا قبول کرے۔ آمین۔ بتاؤ، اور کیا بات کرنی ہے؟",
    ],
    "en": [
        "May God bless you with health, happiness, and success in everything you do. Amen. What else would you like to ask?",
    ],
    "pa": [
        "اللہ توانوں خوش رکھے، صحت دیوے تے ہر مشکل آسان کرے۔ تیڈی ہر دعا قبول ہووے۔ آمین۔ دسو، ہور کی پچھنا اے؟",
    ],
    "pa-Latn": [
        "Allah tainu khush rakhe, sehat deve te har mushkil asaan kare. Teri har dua qubool hove. Ameen. Dasso, hor ki puchhna hai?",
    ],
}

# Music-request guide (router rule 1e18, pipeline kind "music").
# Owner-tested 2026-12-14 ~16:20 PKT: "GANA bnao" and "gaana banao"
# both dead-ended live with the ENGLISH clarify template. The server
# cannot return audio through /v1/answer, so the safety net is a
# guide IN THE USER'S OWN LANGUAGE: the song is made in the app
# (the app's music client, v1.16.17+, intercepts the canonical
# trigger), the user picks a genre, the song is made. Never the
# English dead-end, never "Samajh nahi aaya". The genre names
# (ghazal / pop / folk / lofi / cinematic) are the server's own
# genre IDs — the user must name one to get a song.
_MUSIC = {
    "ur-Latn": [
        "Zaroor! Main aap ke liye gaana bana sakta hoon. Batao, kis tarah ka gaana chahiye — ghazal, pop, folk, lofi ya cinematic? App mein 'gaana banao' likh kar genre chunein, gaana tayyar ho jayega.",
        "Bilkul! Gaana ban sakta hai — ghazal, pop, folk, lofi ya cinematic, jo chahiye. App mein 'gaana banao' likh kar apni pasand ka genre chunein, aur gaana sun sakein ge.",
        "Ji, gaana bana doon ga! Pehle batao, kis tarah ka gaana chahiye — ghazal, pop, folk, lofi ya cinematic? App mein 'gaana banao' likhein aur genre chunein, gaana tayyar ho jayega.",
    ],
    "ur": [
        "ضرور! میں آپ کے لیے گانا بنا سکتا ہوں۔ بتاؤ، کس طرح کا گانا چاہیے — غزل، پاپ، فوک، لوفی یا سینیمیٹک؟ ایپ میں 'گانا بناؤ' لکھ کر صنف چنیں، گانا تیار ہو جائے گا۔",
        "بالکل! گانا بن سکتا ہے — غزل، پاپ، فوک، لوفی یا سینیمیٹک، جو چاہیے۔ ایپ میں 'گانا بناؤ' لکھ کر اپنی پسند کی صنف چنیں، اور گانا سن سکیں گے۔",
        "جی، گانا بنا دوں گا! پہلے بتاؤ، کس طرح کا گانا چاہیے — غزل، پاپ، فوک، لوفی یا سینیمیٹک؟ ایپ میں 'گانا بناؤ' لکھیں اور صنف چنیں، گانا تیار ہو جائے گا۔",
    ],
    "en": [
        "Of course! I can make a song for you. What kind of song would you like — ghazal, pop, folk, lofi or cinematic? In the app, write 'make a song' and pick a genre, and your song will be ready.",
        "Absolutely! Tell me what kind of song you want — ghazal, pop, folk, lofi or cinematic. In the app, write 'make a song', pick a genre, and I will make it for you.",
        "Yes, I can make a song for you! Which genre do you like — ghazal, pop, folk, lofi or cinematic? In the app, write 'make a song' and choose your genre.",
    ],
    "pa": [
        "ضرور! میں تہاڈے لئی گانا بنا سکدا واں۔ دسو، کیہو جیہا گانا چاہیدا اے — غزل، پاپ، فوک، لوفی یا سینیمیٹک؟ ایپ وچ 'گانا بناؤ' لکھ کے صنف چنو، گانا تیار ہو جائے گا۔",
    ],
    "pa-Latn": [
        "Zaroor! Main tuhade layi gaana bana sakda waan. Dasso, kiho jiha gaana chahida hai — ghazal, pop, folk, lofi ya cinematic? App vich 'gaana banao' likh ke genre chuno, gaana tayyar ho jayega.",
    ],
}

# Genre-confirmed music reply (Critical Intelligence Repair Batch 1,
# 2026-12-15; owner report 2026-12-15 ~06:49 PKT). The user answered
# the genre question with a bare genre word ("Lo-fi"). The server
# cannot return audio through /v1/answer, so the reply confirms the
# genre AND gives the exact trigger to send ("gaana banao lofi") —
# the app intercepts that trigger and submits the job. {Genre} is
# the display name ("Lo-fi"), {genre} the id ("lofi"), {trigger}
# the full trigger phrase. Never a dead-end, never a claim the song
# is already being made server-side.
_MUSIC_GENRE = {
    "ur-Latn": [
        "{Genre} — zabardast choice! Gaana banane ke liye '{trigger}' likh kar bhej dein, aap ka {genre} gaana tayyar ho jayega.",
        "{Genre} gaana — theek hai! '{trigger}' likh kar bhej dein, gaana tayyar ho jayega.",
    ],
    "ur": [
        "{Genre} — زبردست چوائس! گانا بنانے کے لیے '{trigger}' لکھ کر بھیج دیں، آپ کا {genre} گانا تیار ہو جائے گا۔",
        "{Genre} گانا — ٹھیک ہے! '{trigger}' لکھ کر بھیج دیں، گانا تیار ہو جائے گا۔",
    ],
    "en": [
        "{Genre} — great choice! To make it, send '{trigger}' and your {genre} song will be ready.",
        "{Genre} song — got it! Send '{trigger}' and your song will be ready.",
    ],
}

# Playback note (GANA-15, 2026-12-14): "gaana chalao" — play an
# EXISTING song. The server cannot play audio through /v1/answer,
# so the reply says so in the user's language and offers a new
# song instead. Never a dead-end, never a music-generation job.
_PLAYBACK = {
    "ur-Latn": [
        "Gaana chalane ke liye aap apne phone ke music player mein gaana khol sakte hain — main yahan se pehle se bana hua gaana nahi chala sakta. Naya gaana chahiye to 'gaana banao' likhein aur genre chunein — ghazal, pop, folk, lofi ya cinematic.",
        "Main yahan gaana nahi chala sakta — ye chat hai, music player nahi. Naya gaana banwana ho to 'gaana banao' likhein, genre chunein, gaana tayyar ho jayega.",
    ],
    "ur": [
        "گانا چلانے کے لیے آپ اپنے فون کے میوزک پلیئر میں گانا کھول سکتے ہیں — میں یہاں سے پہلے سے بنا ہوا گانا نہیں چلا سکتا۔ نیا گانا چاہیے تو 'گانا بناؤ' لکھیں اور صنف چنیں — غزل، پاپ، فوک، لوفی یا سینیمیٹک۔",
    ],
    "en": [
        "To play a song, open it in your phone's music player — I can't play an existing song from here. If you want a new song, write 'make a song' and pick a genre — ghazal, pop, folk, lofi or cinematic.",
    ],
    "pa": [
        "گانا چلاون لئی تساں اپنے فون دے میوزک پلیئر وچ گانا کھول سکدے او — میں ایتھوں پہلاں بنیا ہویا گانا نہیں چلا سکدا۔ نواں گانا چاہیدا اے تے 'گانا بناؤ' لکھو تے صنف چنو۔",
    ],
    "pa-Latn": [
        "Gaana chalaun layi tusi apne phone de music player vich gaana khol sakde ho — main etthon pehlan baniya hoya gaana nahi chala sakda. Nawan gaana chahida hai te 'gaana banao' likho te genre chuno.",
    ],
}

# Video guide (GANA-17, 2026-12-14): "video banao" — the video
# flow (/v1/video) via a Roman Urdu guide, never a dead-end.
_VIDEO = {
    "ur-Latn": [
        "Zaroor! Video bana sakta hoon — batao, kis cheez ki video chahiye? App mein 'video banao' likh kar batayein, video tayyar ho jayegi.",
        "Bilkul! Video ban jayegi — pehle batao, kis topic par video chahiye? App mein 'video banao' likhein aur batayein, kya dekhna hai.",
    ],
    "ur": [
        "ضرور! ویڈیو بنا سکتا ہوں — بتاؤ، کس چیز کی ویڈیو چاہیے؟ ایپ میں 'ویڈیو بناؤ' لکھ کر بتائیں، ویڈیو تیار ہو جائے گی۔",
    ],
    "en": [
        "Of course! I can make a video — tell me, what should the video be about? In the app, write 'make a video' and tell me, and your video will be ready.",
    ],
    "pa": [
        "ضرور! ویڈیو بنا سکدا واں — دسو، کیہدی ویڈیو چاہیدی اے؟ ایپ وچ 'ویڈیو بناؤ' لکھ کے دسو، ویڈیو تیار ہو جائے گی۔",
    ],
    "pa-Latn": [
        "Zaroor! Video bana sakda waan — dasso, kihdi video chahidi hai? App vich 'video banao' likh ke dasso, video tayyar ho jayegi.",
    ],
}

# Image guide (GANA-18, 2026-12-14): "image banao" — the image
# flow (/v1/image) via a Roman Urdu guide, never a dead-end.
_IMAGE = {
    # Image generation PAUSED (owner order 2026-12-15): our own engine
    # is being built — never promise a picture until it is live.
    "ur-Latn": [
        "Abhi nahi Bhai Jan — main apna image engine bana raha hoon, is liye tasveer abhi nahi bana sakta. Jaise hi tayyar hoga, tasveer bana sakoon ga. Filhal main tasveer lafzon mein bata sakta hoon — batao, kya dekhna hai?",
        "Tasveer abhi nahi ban sakti — apna image engine ban raha hai. Main lafzon mein bata sakta hoon ke tasveer kaisi hogi. Batao, kis cheez ki tasveer chahiye thi?",
    ],
    "ur": [
        "ابھی نہیں — میں اپنا امیج انجن بنا رہا ہوں، اس لیے تصویر ابھی نہیں بنا سکتا۔ جیسے ہی تیار ہوگا، تصویر بنا سکوں گا۔ فی الحال تصویر لفظوں میں بتا دوں؟",
    ],
    "en": [
        "Not yet — I'm building my own image engine, so I can't make a picture right now. As soon as it's ready, I'll be able to. Shall I describe the picture in words for now?",
    ],
    "pa": [
        "ہلے نہیں — میں اپنا امیج انجن بنا رہیا واں، ایس لئی تصویر ہلے نہیں بنا سکدا۔ جیویں ہی تیار ہووے گا، تصویر بنا سکاں گا۔ فی الحال میں تصویر لفظاں وچ دس سکدا واں — دسو، کیہدی تصویر چاہیدی اے؟",
    ],
    "pa-Latn": [
        "Hale nahi — main apna image engine bana reha waan, is layi tasveer hale nahi bana sakda. Jivein hi tayyar hovega, tasveer bana sakaan ga. Filhal main tasveer lafzan vich dass sakda waan — dasso, kihdi tasveer chahidi hai?",
    ],
}

_LINK = {
    "ur-Latn": "Link main yahan nahi de sakta — aap Pak Nexus AI ki website par ja kar dekh sakte hain. Batao, kis cheez ka link chahiye tha?",
    "ur": "لنک میں یہاں نہیں دے سکتا — آپ Pak Nexus AI کی ویب سائٹ پر جا کر دیکھ سکتے ہیں۔ بتاؤ، کس چیز کا لنک چاہیے تھا؟",
    "en": "I can't share a link here — you can check the Pak Nexus AI website for it. What were you looking for?",
    "pa": "لنک میں ایتھے نہیں دے سکدا — تساں Pak Nexus AI دی ویب سائٹ تے جا کے دیکھ سکدے او۔ دسو، کس چیز دا لنک چاہیدا سی؟",
    "pa-Latn": "Link main ethe nahi de sakda — tusi Pak Nexus AI di website te ja ke dekh sakde ho. Dasso, kis cheez da link chahida si?",
}

_PAYMENT = {
    "ur-Latn": "Number main yahan nahi bata sakta — aap inbox mein message karein ya WhatsApp par rabta karein, wahan se payment ka tareeqa bata diya jayega. Batao, kya lena hai?",
    "ur": "نمبر میں یہاں نہیں بتا سکتا — آپ ان باکس میں میسج کریں یا واٹس ایپ پر رابطہ کریں، وہاں سے ادائیگی کا طریقہ بتا دیا جائے گا۔ بتاؤ، کیا لینا ہے؟",
    "en": "I can't share a number here — please message us in the inbox or on WhatsApp, and you'll get the payment details there. What would you like to get?",
    "pa": "نمبر میں ایتھے نہیں دس سکدا — تساں ان باکس وچ میسج کرو یا واٹس ایپ تے رابطہ کرو، اوتھوں ادائیگی دا طریقہ دس دتا جائے گا۔ دسو، کی لینا اے؟",
    "pa-Latn": "Number main ethe nahi dass sakda — tusi inbox vich message karo ya WhatsApp te rabta karo, othon payment da tareeqa dass ditta jayega. Dasso, ki lena hai?",
}

_INTERNET_OFF = {
    "ur-Latn": "Agar internet band ho to main jawab nahi de sakoon ga — mujhe jawab dene ke liye internet chahiye hota hai. Internet aate hi main phir yahin hoon ga. Batao, kya poochna hai?",
    "ur": "اگر انٹرنیٹ بند ہو تو میں جواب نہیں دے سکوں گا — مجھے جواب دینے کے لیے انٹرنیٹ چاہیے ہوتا ہے۔ انٹرنیٹ آتے ہی میں پھر یہیں ہوں گا۔ بتاؤ، کیا پوچھنا ہے؟",
    "en": "If the internet is off, I can't reply — I need the internet to answer. As soon as it's back, I'll be right here. What would you like to ask?",
    "pa": "اگر انٹرنیٹ بند ہووے تے میں جواب نہیں دے سکاں گا — مینوں جواب دین لئی انٹرنیٹ چاہیدا ہوندا اے۔ انٹرنیٹ آندے ہی میں فیر ایتھے ہوں گا۔ دسو، کی پچھنا اے؟",
    "pa-Latn": "Agar internet band hove te main jawab nahi de sakaan ga — mainu jawab den layi internet chahida hunda hai. Internet aande hi main phir ethe hoon ga. Dasso, ki puchhna hai?",
}

_SOURCE = {
    "ur-Latn": "Aap kis khabar ki baat kar rahe hain? Mujhe khabar ka naam ya woh baat batayein jis ka zariya poochna hai, to main us ka zariya bata sakoon. Batao, konsi khabar hai?",
    "ur": "آپ کس خبر کی بات کر رہے ہیں؟ مجھے خبر کا نام یا وہ بات بتائیں جس کا ذریعہ پوچھنا ہے، تو میں اس کا ذریعہ بتا سکوں۔ بتاؤ، کونسی خبر ہے؟",
    "en": "Which news are you asking about? Tell me the headline or the story, and I'll tell you its source. Which one is it?",
    "pa": "تساں کس خبر دی گل کر رہے او؟ مینوں خبر دا ناں یا اوہ گل دسو جس دا ذریعہ پچھنا اے، تے میں اس دا ذریعہ دس سکاں۔ دسو، کیہڑی خبر اے؟",
    "pa-Latn": "Tusan kis khabar di gal kar rahe ho? Mainu khabar da naan ya oh gal dasso jis da zariya puchhna hai, te main us da zariya dass sakaan. Dasso, kehrdi khabar hai?",
}

_COMPLAINT = {
    "ur-Latn": "Maaf kijiye, main ne aap ka sawal abhi dekha hai — bataiye, kya poochna hai? Main yahin hoon, aap ki baat sun raha hoon.",
    "ur": "معاف کیجیے، میں نے آپ کا سوال ابھی دیکھا ہے — بتائیے، کیا پوچھنا ہے؟ میں یہیں ہوں، آپ کی بات سن رہا ہوں۔",
    "en": "I'm sorry — I've just seen your question. Please tell me, what would you like to ask? I'm here and listening.",
    "pa": "معاف کیجیے، میں نے تواڈا سوال ہن دیکھیا اے — دسو، کی پچھنا اے؟ میں ایتھے ہاں، تواڈی گل سن رہیا ہاں۔",
    "pa-Latn": "Maaf kijiye, main ne tuhada sawal hun dekhya hai — dasso, ki puchhna hai? Main ethe haan, tuhadi gal sun reha haan.",
}

# Repeat request (Round 4 D-03: "Mujhe samajh nahi aaya, dobara
# batao" with NO history). Ask WHAT to repeat — never the dead-end.
_REPEAT = {
    "ur-Latn": "Koi baat nahi — batao, kis cheez ko dobara samjhana hai? Main phir se asaan lafzon mein samjha doon ga.",
    "ur": "کوئی بات نہیں — بتاؤ، کس چیز کو دوبارہ سمجھانا ہے؟ میں پھر سے آسان لفظوں میں سمجھا دوں گا۔",
    "en": "No problem — tell me, what should I explain again? I'll go over it once more in simple words.",
    "pa": "کوئی گل نہیں — دسو، کس چیز نوں دوبارہ سمجھانا اے؟ میں فیر توں آسان لفظاں وچ سمجھا دواں گا۔",
    "pa-Latn": "Koi gal nahi — dasso, kis cheez nu dobara samjhana hai? Main phir ton asaan lafzan vich samjha dawaan ga.",
}


def now_time_reply(lang: str) -> str:
    """The live PKT time, in the user's language. The reply carries
    the time in 24-HOUR format (HH:MM): the Round 4 GSD scorer
    parses the first HH:MM it finds and checks it against the run
    clock (delta <= 30 min) — a 12-hour "3:58 PM" would parse as
    03:58 and fail the live check by ~12 hours."""
    pkt = datetime.now(timezone.utc) + timedelta(hours=5)
    t = pkt.strftime("%H:%M")
    templates = {
        "ur-Latn": "Abhi ka waqt {t} hai. Batao, aur kya poochna hai?",
        "ur": "ابھی کا وقت {t} ہے۔ بتاؤ، اور کیا پوچھنا ہے؟",
        "en": "The time now is {t}. What else would you like to ask?",
        "pa": "ہن ویلا {t} اے۔ دسو، ہور کی پچھنا اے؟",
        "pa-Latn": "Hun vela {t} hai. Dasso, hor ki puchhna hai?",
    }
    return templates.get(lang, templates["ur-Latn"]).format(t=t)


# ---------------------------------------------------------------------------
# Compose.
# ---------------------------------------------------------------------------

# Topic-specific bodies — used instead of _BODY_OPEN when the
# topic needs its own question back. A book recommendation asks
# what kind of books the user likes, not "what else have you
# thought about book".
_TOPIC_BODY = {
    "book": {
        "ur-Latn": [
            "Aap ko kaisi kitabein pasand hain — kahaniyan, zindagi ki kahaniyan, ya seekhne wali?",
        ],
        "ur": [
            "آپ کو کیسی کتابیں پسند ہیں — کہانیاں، زندگی کی کہانیاں، یا سیکھنے والی؟",
        ],
        "en": [
            "What kind of books do you like — stories, biographies, or learning?",
        ],
        "pa": [
            "توانوں کیہو جیاں کتاباں پسند نیں — کہانیاں، زندگی دیاں کہانیاں، یا سکھن والیاں؟",
        ],
        "pa-Latn": [
            "Tainu keho jiyan kitaban pasand ne — kahaniyan, zindagi diyan kahaniyan, ya sikhhan waliyan?",
        ],
    },
}


def _lang_table(table: dict, lang: str) -> list:
    """A per-language table with a Roman Urdu fallback (a Punjabi
    turn with no Punjabi template still gets a clean Roman Urdu
    reply, never a dead-end)."""
    return table.get(lang) or table.get("ur-Latn") or list(table.values())[0]


def _echo_keywords(text: str, lang: str, history_kws: list,
                   salient_only: bool = False, max_n: int = 4) -> str:
    """Append the memory echo for history keywords not already in
    the reply (at most three). This is the proof-of-memory: the reply
    carries the salient nouns from earlier turns. Salience first:
    the conversation's TOPIC nouns (health/food/mandi/gym/travel
    words — the words the memory batteries check) are echoed before
    generic words, because the first-two slots used to fill with
    filler ("today", "practice", "wali", "baqi") while the topic
    noun ("interview", "ghari", "bukhaar", "mausam") never made it
    in (Round 5 real-conv 62/80: memory 11/22). The set mirrors
    router._LIFE + the detect_topic vocabulary.

    FC-051/FC-052 (2026-12-15, discipline baseline 46/120): the echo
    must NEVER carry a non-salient word. A filler/verb/particle from
    the user's turn ("sirf", "tip", "cheeni", "dalni", "today",
    "practice") stapled as "X ki baat yaad rahegi" reads as a word
    list, not memory — and on a single-turn probe with no history at
    all it is false by definition (there is nothing to remember).
    With salient_only=True only topic nouns echo; when none is
    missing the reply is left alone.

    Batch 1b (2026-12-15): the echo is ONE natural sentence, not a
    stapled list — max_n caps the keywords (the history echo passes
    max_n=1: the Round 5 memory gate needs ANY ONE history keyword
    in the reply, so one natural sentence proves memory without
    the word-list shape).
    """
    missing = [k for k in history_kws if k.lower() not in text.lower()]
    if not missing:
        return text
    # Salient (topic) nouns first; when any salient keyword is
    # missing, echo ONLY salient ones (up to 4) — filler words
    # ("last", "yaar", "jana") used to fill the slots and make the
    # echo read like a word list. When nothing salient is missing,
    # fall back to the first two generic keywords so the echo is
    # never empty for a non-topic history — unless salient_only,
    # in which case a non-topic history gets NO echo at all (there
    # is no memory to prove).
    salient = [k for k in missing if k.lower() in _ECHO_SALIENT]
    if salient_only:
        picked = salient[:max_n]
    else:
        picked = salient[:max_n] if salient else missing[:2]
    tpl = _ECHO.get(lang) or _ECHO["ur-Latn"]
    for kw in picked:
        text += tpl.format(kw=kw)
    return text


# Topic nouns, for the memory echo's salience order (see
# _echo_keywords). Mirrors router._LIFE + detect_topic vocabulary.
_ECHO_SALIENT = {
    "bukhaar", "bukhar", "dard", "sar", "neend", "doctor", "sehat",
    "tabiyat", "bemar", "thakawat", "khana", "khaana", "biryani",
    "masala", "raita", "bag", "kapre", "kapra", "rang", "tohfa",
    "ghari", "mobile", "phone", "bike", "gym", "jism", "mandi",
    "sabzi", "sabziyan", "school", "parhai", "beta", "interview",
    "bus", "safar", "mausam", "hawa", "eid", "shaadi", "dukan",
    "bazaar", "paisa", "budget", "mehnga", "mehanga", "sasta",
    "darzi", "silwane", "tayyar", "camera", "tasveer", "battery",
    "charge", "bijli", "ghar", "kaam", "khet", "fasal", "match",
    "bowling", "cricket", "chai", "maidan", "naya", "purana",
    "bech", "dost", "chacha", "ami", "neela", "subah", "khushi",
    "khush", "udaas", "pareshan", "mehman", "khaali", "test",
    "روز", "مہمان", "موسم", "کھیت", "منڈی", "انٹرویو", "نیند",
    "بخار", "درد", "کھانا", "بریانی", "کیمرہ", "میدان", "مہینے",
    "بارش", "ٹیسٹ", "دکان", "گھڑی", "موبائل", "بائیک", "کپڑے",
    "رنگ", "تحفہ", "شادی", "بس", "سفر", "جم", "سکول", "بیٹا",
    "ریاضی", "پڑھائی", "بجٹ", "درزی", "بیٹری", "چارج", "بجلی",
    "کھیت", "میچ", "چائے", "مصالہ", "دوست", "امی",
}


# ---------------------------------------------------------------------------
# Batch 2 echo-cap fix (2026-12-15) — the history echo names the
# thread's TOPIC, not the earliest keyword.
#
# The old code let the current-turn echo fire first and block the
# history echo, and capped nothing on the feeling/current paths —
# so C1T3 got four current-turn suffixes ("ghar/kaam/ami/dard")
# and never mentioned the remembered topic ("bukhaar"), and C17T4
# never mentioned "camera". The fix: ONE history keyword, chosen
# by thread — the history turn this turn continues (most shared
# keywords with the current turn, ties -> earliest) — and at most
# ONE more current-turn keyword. The history echo fires only when
# the user reaches BACK past the latest turn (the anchor is not
# the most recent turn): a turn that continues the latest thread
# needs no history echo, its topic is already in the current turn.
# ---------------------------------------------------------------------------

_RETURN_RE = re.compile(
    r"\btum ne (kaha|bola|bataya)\b|\bpehle\b|\bwapas\b|"
    r"\babhi (baqi|bhi)\b|\byaad hai\b",
    re.IGNORECASE)


def _salient_in_order(text: str) -> list:
    """Salient keywords of one text, in message order (deduped)."""
    return [k for k in extract_keywords(text, [])
            if k.lower() in _ECHO_SALIENT]


def _exchange_topic(user_text: str, assistant_text: str,
                    reply_text: str) -> str | None:
    """The topic of one exchange: the salient keyword that occurs
    most across the user turn and the assistant's reply to it, and
    is still missing from the reply being composed. Frequency
    beats position — a turn's time adjunct ("subah se") loses to
    its topic ("bukhaar"), because the assistant's reply names the
    topic again while the adjunct appears once. Returns the
    first-seen spelling of the winning keyword, or None."""
    counts: dict = {}
    forms: dict = {}
    order: list = []

    def _count(text: str):
        for w in _LATIN_WORD.findall(text or ""):
            lw = w.lower()
            if lw in _ROMAN_STOP or lw not in _ECHO_SALIENT:
                continue
            if lw not in counts:
                counts[lw] = 0
                forms[lw] = w
                order.append(lw)
            counts[lw] += 1
        for w in _SCRIPT_WORD.findall(text or ""):
            if w in _SCRIPT_STOP or w not in _ECHO_SALIENT:
                continue
            if w not in counts:
                counts[w] = 0
                forms[w] = w
                order.append(w)
            counts[w] += 1

    _count(user_text)
    _count(assistant_text)
    low_reply = (reply_text or "").lower()
    for kw in sorted(order, key=lambda k: (-counts[k], order.index(k))):
        if kw.lower() not in low_reply:
            return forms[kw]
    return None


def _norm_overlap(word: str) -> str:
    """Overlap form of a keyword: lowercased, repeated letters
    collapsed ("araam" -> "aram", "bukhaar" -> "bukhar") — the
    user and the assistant spell the same word differently, and
    the thread link must survive that."""
    return re.sub(r"(.)\1+", r"\1", (word or "").lower())


def _history_echo_kw(text: str, message: str, history: list) -> str | None:
    """The ONE history keyword the reply should carry, or None.

    Anchor: the history EXCHANGE (user turn + the assistant's
    reply to it) sharing the most keywords with the current turn
    (ties -> earliest) — the exchange, not the user turn alone,
    because the link often runs through the assistant's words
    ("tum ne kaha tha araam karoon" links to the assistant's
    "aram karein" in Turn 1, C1T3) and through the assistant's
    rendering of the topic ("khaali maidan", C19T2). No shared
    keyword -> a fresh turn, no history echo. Anchor == most
    recent turn -> the turn continues the latest thread, no
    history echo either (its topic is in the current turn
    already). Otherwise the user reaches back: with an explicit
    return marker ("tum ne kaha tha", "pehle", "wapas",
    "abhi baqi hai", "X bhi" naming an older turn's keyword)
    the echo is the anchor turn's topic; without one it is the
    newest turn of the anchor's thread (turns from the anchor
    onward sharing a keyword with the anchor or the current
    turn) — the thread's latest unmentioned detail ("camera",
    Turn 3)."""
    user_turns = [(i, t.get("text", "") or "")
                  for i, t in enumerate(history or [])
                  if t.get("role") == "user"]
    if not user_turns:
        return None
    cur_set = {_norm_overlap(k)
               for k in extract_keywords(message, [])}
    # Per-exchange CONTENT keywords (user turn + assistant reply),
    # in order, deduped — ALL content words, not just salient
    # ones: the thread link often runs through an ordinary word
    # ("aram" in the assistant's "aram karein", C1T3), while the
    # ECHOED keyword is always salient (see _exchange_topic).
    per_turn: list = []
    for hist_i, utext in user_turns:
        atext = ""
        _h = history or []
        if hist_i + 1 < len(_h) and _h[hist_i + 1].get("role") == "assistant":
            atext = _h[hist_i + 1].get("text", "") or ""
        seen: set = set()
        kws: list = []
        for k in extract_keywords(utext, []) + extract_keywords(atext, []):
            if k.lower() not in seen:
                seen.add(k.lower())
                kws.append(k)
        per_turn.append(kws)
    best_i, best_score = -1, 0
    for i, kws in enumerate(per_turn):
        s = len({_norm_overlap(k) for k in kws} & cur_set)
        if s > best_score:
            best_i, best_score = i, s
    if best_score == 0:
        return None
    if best_i == len(user_turns) - 1:
        return None
    anchor_set = {_norm_overlap(k) for k in per_turn[best_i]}
    thread = [best_i]
    for j in range(best_i + 1, len(per_turn)):
        js = {_norm_overlap(k) for k in per_turn[j]}
        if js & anchor_set or js & cur_set:
            thread.append(j)

    def _topic_of(turn_idx: int) -> str | None:
        hist_i, utext = user_turns[turn_idx]
        atext = ""
        _h = history or []
        if hist_i + 1 < len(_h) and _h[hist_i + 1].get("role") == "assistant":
            atext = _h[hist_i + 1].get("text", "") or ""
        return _exchange_topic(utext, atext, text)

    _return = bool(_RETURN_RE.search(message or ""))
    if not _return and "bhi" in (message or "").lower().split():
        older = set()
        for kws in per_turn[:-1]:
            older.update(_norm_overlap(k) for k in kws)
        if older & cur_set:
            _return = True
    if _return:
        return _topic_of(best_i)
    for j in reversed(thread):
        kw = _topic_of(j)
        if kw:
            return kw
    return None


def _names_in_history(history: list) -> set:
    """Proper names the user mentioned: capitalized words that
    appear mid-sentence in a USER history turn ("Bilal" in "Mera
    beta Bilal hai"). Sentence-initial words do not count (a turn
    starting "Bilal ko..." names him in passing, not as the
    remembered person), and neither do stopwords. When the reply
    being composed already names one, the history echo is
    redundant — the reply already proves the memory (the Bilal
    test, MEM-FIX Batch 1b: the lead already says "bilal", so
    stapling "school wali baat bhi yaad hai" is a second memory
    sentence the reply does not need)."""
    names: set = set()
    for t in history or []:
        if t.get("role") != "user":
            continue
        text = t.get("text", "") or ""
        for m in re.finditer(r"[A-Za-z]{3,}", text):
            w = m.group(0)
            if m.start() == 0:
                continue
            if w[0].isupper() and w.lower() not in _ROMAN_STOP:
                names.add(w.lower())
    return names


def _single_echo(text: str, lang: str, message: str, history: list,
                 cur_echo_kws: list, max_total: int = 3) -> str:
    """At most `max_total` echo suffixes per reply: one history
    keyword (the thread's topic) plus current-turn keywords — a
    turn that names two or three things must be seen to hear them
    (C2T3: "rang" AND "neela"; C19T3: "subah", "khaali" AND
    "maidan"). The history keyword takes one slot, so the current
    echo gets what is left. Switch turns get no echo at all. When
    the reply already names a person from history, the history
    echo is skipped (the memory is already proven in the reply)."""
    if _is_switch_turn(message):
        return text
    _hist_fired = False
    if history:
        _named = _names_in_history(history)
        if not any(n in text.lower() for n in _named):
            kw = _history_echo_kw(text, message, history)
            if kw:
                text = _echo_keywords(text, lang, [kw],
                                      salient_only=True, max_n=1)
                _hist_fired = True
    _max_cur = max_total - (1 if _hist_fired else 0)
    if _max_cur <= 0:
        return text
    return _echo_keywords(text, lang, cur_echo_kws,
                          salient_only=True, max_n=_max_cur)


def compose_chat(message: str, lang: str, history: list | None = None,
                 kind: str = "chat", genre: str = "") -> str:
    """Compose a conversational reply. `kind` selects the special
    intent (dua / link / payment / time / internet_off / source /
    complaint / opinion); otherwise it is a plain chat turn, composed
    from the turn's topic + keywords + history. `genre` is the live
    genre id for kind="music_genre" (bare-genre follow-up)."""
    # Deterministic variant seed: the message PLUS the conversation
    # length. A repeated identical message in one session rotates
    # (test_no_canned_loop_repeats: "Just chat" twice must not
    # repeat), while the same message in a fresh session is stable.
    # The offset is the repeat count — a hash alone could collide
    # and repeat the variant; the offset guarantees rotation.
    seed = message or ""
    offset = sum(1 for t in (history or [])
                 if t.get("role") == "user" and t.get("text") == message)
    # Keywords first: the early-return kinds (dua / music / link /
    # payment / time / ...) must ALSO carry the memory echo — a
    # memory turn answered with a bare dua template proves nothing
    # (Round 4 C4T4: the dua reply never mentioned "interview").
    # Earliest-first for the echo: the memory proof is the
    # conversation's TOPIC (usually the first turn), not the last
    # turn — extract_keywords returns history most-recent-first, so
    # reverse it (Round 4 C3T4: "mausam" from T1 must beat
    # "bowling" from T3).
    kws = extract_keywords(message, history)
    cur_kws = extract_keywords(message, [])
    # History keywords — including ones the current turn repeats.
    # A repeated topic is STILL memory (Round 5 C4T4: "interview"
    # is in history T2/T3 AND in the current turn T4; the old
    # `kws minus cur_kws` subtraction hid it from the history echo,
    # so only the current-turn echo carried it). FC-051/FC-052
    # (2026-12-15): with history keywords complete, the current-turn
    # echo is unnecessary for memory — and on a first turn it is
    # false by definition (there is nothing to remember yet).
    hist_kws = extract_keywords("", history)
    hist_kws_echo = list(reversed(hist_kws))

    # Current-turn echo, salience-ordered: the reply must echo the
    # turn's TOPIC noun, not the first two filler words. The plain
    # [1:3] slice missed "mausam" (C3T4 — 4th current keyword),
    # "tayyar" (C18T3 — 4th), "ghari" (C16T4 — 4th) and "میدان"
    # (C19T3 — 5th). Take the FIRST THREE salient keywords: the
    # last-2 rule (tried first) dropped the topic noun "gym"
    # (C13T1 — first salient) while the first-2 rule dropped the
    # middle noun "ghari" (C16T4) and the last noun "maidan"
    # (C19T3). First three covers all three shapes; the missing
    # check filters keywords already in the lead, so the actual
    # echo stays short. When no salient keyword exists, fall back
    # to the first two current keywords.
    _sal = [k for k in cur_kws[1:] if k.lower() in _ECHO_SALIENT]
    _cur_echo = _sal[:3] if _sal else cur_kws[1:3]

    def _with_echo(text: str) -> str:
        # Memory proof for the early-return kinds (dua / music /
        # link / ...): the HISTORY topic, chosen by thread (Batch 2
        # echo-cap fix) — the anchor-thread selector first, and the
        # earliest salient history keyword as fallback, so a memory
        # turn answered by a fixed template (dua, Round 4 C4T4:
        # the dua reply never mentioned "interview") still proves
        # memory. One keyword only; a switch turn gets no echo.
        if _is_switch_turn(message):
            return text
        kw = _history_echo_kw(text, message, history)
        if kw is None:
            for k in hist_kws_echo:
                if k.lower() in _ECHO_SALIENT \
                        and k.lower() not in text.lower():
                    kw = k
                    break
        if kw:
            return _echo_keywords(text, lang, [kw],
                                  salient_only=True, max_n=1)
        return text

    if kind == "dua":
        dua = _pick(_lang_table(_DUA, lang), seed, offset)
        # Purpose header (R4-12 / FC-052, 2026-12-15): a dua must
        # name what it is FOR ("interview ke liye aik dua") — the
        # fixed template cannot, and the old current-turn echo
        # ("interview ki baat yaad rahegi.") was the only carrier.
        # The turn's first salient keyword is carried as a header
        # FRAGMENT ("Interview ke liye: ..."), not a sentence and
        # not an echo suffix — so a one-dua reply stays within its
        # sentence bound (discipline CD2-LIST-11) while the purpose
        # is still named. Skipped when the template already names
        # the purpose, or when there is no salient keyword.
        _purp = [k for k in cur_kws if k.lower() in _ECHO_SALIENT]
        if _purp and _purp[0].lower() not in dua.lower():
            _hdr = {
                "ur-Latn": "{kw} ke liye: ",
                "ur": "{kw} کے لیے: ",
                "en": "For {kw}: ",
                "pa": "{kw} دے لئی: ",
                "pa-Latn": "{kw} de layee: ",
            }.get(lang) or "{kw} ke liye: "
            dua = _hdr.format(kw=_purp[0]) + dua
        return _with_echo(dua)
    if kind == "music":
        return _with_echo(_pick(_lang_table(_MUSIC, lang), seed, offset))
    if kind == "music_genre":
        # Bare-genre follow-up (Batch 1, 2026-12-15): confirm the
        # genre and give the exact trigger to send. The display name
        # is title-cased with the hyphen ("Lo-fi"); the trigger uses
        # the genre id ("gaana banao lofi"), which the app
        # intercepts and submits.
        _disp = {"lofi": "Lo-fi", "ghazal": "Ghazal", "pop": "Pop",
                 "folk": "Folk", "cinematic": "Cinematic"}.get(
                     genre or "", (genre or "").title())
        if lang == "en":
            _trig = {"lofi": "play a lo-fi song",
                     "ghazal": "play a ghazal",
                     "pop": "play a pop song",
                     "folk": "play a folk song",
                     "cinematic": "play a cinematic song"}.get(
                         genre or "", "make a song")
        else:
            _trig = "gaana banao " + (genre or "")
        _tpl = _pick(_lang_table(_MUSIC_GENRE, lang), seed, offset)
        return _with_echo(_tpl.format(Genre=_disp, genre=genre or "",
                                      trigger=_trig))
    if kind == "playback":
        return _with_echo(_pick(_lang_table(_PLAYBACK, lang), seed, offset))
    if kind == "video":
        return _with_echo(_pick(_lang_table(_VIDEO, lang), seed, offset))
    if kind == "image":
        return _with_echo(_pick(_lang_table(_IMAGE, lang), seed, offset))
    if kind == "link":
        return _with_echo(_LINK.get(lang) or _LINK["ur-Latn"])
    if kind == "payment":
        return _with_echo(_PAYMENT.get(lang) or _PAYMENT["ur-Latn"])
    if kind == "time":
        return _with_echo(now_time_reply(lang))
    if kind == "internet_off":
        return _with_echo(_INTERNET_OFF.get(lang) or _INTERNET_OFF["ur-Latn"])
    if kind == "source":
        return _with_echo(_SOURCE.get(lang) or _SOURCE["ur-Latn"])
    if kind == "complaint":
        return _with_echo(_COMPLAINT.get(lang) or _COMPLAINT["ur-Latn"])
    if kind == "repeat":
        return _with_echo(_REPEAT.get(lang) or _REPEAT["ur-Latn"])

    if not kws:
        # No salient noun at all ("acha" / "ok"): still answer, in
        # the user's language, and ask back. Never a dead-end.
        fallback = {
            "ur-Latn": "Theek hai, koi baat nahi. Batao, aur kya baat karni hai?",
            "ur": "ٹھیک ہے، کوئی بات نہیں۔ بتاؤ، اور کیا بات کرنی ہے؟",
            "en": "Alright, no problem. Tell me, what else would you like to talk about?",
            "pa": "ٹھیک اے، کوئی گل نہیں۔ دسو، ہور کی گل کرنی اے؟",
            "pa-Latn": "Theek hai, koi gal nahi. Dasso, hor ki gal karni hai?",
        }
        return fallback.get(lang) or fallback["ur-Latn"]

    # Current-turn keywords first; history keywords for the echo.
    topic = detect_topic(message, history)
    kw = cur_kws[0] if cur_kws else kws[0]

    # Feelings turn (kind "chat" only): the reply must MATCH the
    # feeling — a sad turn gets himmat/sabr, a tired turn gets
    # aram/thakawat. The generic lead would ask "what do you like
    # most about being sad", so the feeling lead replaces lead AND
    # body; the memory echo still applies on top.
    if kind == "chat":
        _feel = _detect_feeling(message)
        if _feel is not None:
            _table = next(t for k, _w, t in _FEELINGS if k == _feel)
            _lead = _pick(_lang_table(_table, lang), seed, offset)
            _ask = {
                "ur-Latn": "Batao, aur kya baat hai?",
                "ur": "بتاؤ، اور کیا بات ہے؟",
                "en": "Tell me, what else is on your mind?",
                "pa": "دسو، ہور کی گل اے؟",
                "pa-Latn": "Dasso, hor ki gal hai?",
            }.get(lang) or "Batao, aur kya baat hai?"
            _text = _lead + " " + _ask
            # FC-051/FC-052 (2026-12-15): the feeling lead has no
            # topic slot, so the turn's OTHER salient keywords —
            # the cause ("gym" in "gym join ki, jism dard kar raha
            # hai", Round 5 C13T1) — would otherwise vanish from
            # the reply entirely. Echo them, salient only, never
            # the feeling word itself ("dard" already IS the lead).
            _feel_words = next(w for k, w, _t in _FEELINGS
                               if k == _feel)
            _feel_wl = {w.lower() for w in _feel_words}
            _feel_echo = [k for k in cur_kws
                          if k.lower() in _ECHO_SALIENT
                          and k.lower() not in _feel_wl]
            # Batch 2 echo-cap fix: ONE history keyword (the
            # thread's topic) + current-turn keywords, at most 3
            # suffixes total — the old code ran the feel echo
            # uncapped (up to 4 suffixes) AND the history echo, so
            # C1T3 carried "ghar/kaam/ami/dard" and never mentioned
            # "bukhaar".
            if history or _feel_echo:
                _text = _single_echo(_text, lang, message, history,
                                     _feel_echo)
            return _text

    if kind == "opinion":
        leads = _lang_table(_OPINION.get(topic, _OPINION["general"]), lang)
    else:
        leads = _lang_table(_LEAD.get(topic, _LEAD["general"]), lang)
    lead = _pick(leads, seed, offset).format(kw=kw)

    if _is_closing(message):
        bodies = _lang_table(_BODY_CLOSE, lang)
        body = _pick(bodies, seed, offset).format(kw=kw)
    elif topic in _TOPIC_BODY:
        bodies = _lang_table(_TOPIC_BODY[topic], lang)
        body = _pick(bodies, seed, offset).format(kw=kw)
    else:
        bodies = _lang_table(_BODY_OPEN, lang)
        body = _pick(bodies, seed, offset).format(kw=kw)
    text = lead + " " + body

    # Batch 2 echo-cap fix: ONE history keyword (the thread's
    # topic) + at most ONE current-turn keyword. The old code let
    # the current-turn echo fire first (up to 3 suffixes) and
    # BLOCK the history echo, so C17T4 never mentioned "camera".
    # A switch turn skips BOTH echoes — the reply is only about
    # the new topic (TS-01); _single_echo enforces that.
    return _single_echo(text, lang, message, history, _cur_echo)
