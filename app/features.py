"""Pak Nexus AI's OWN features — the single source of truth (FC-106,
2026-12-15).

A question about Pak Nexus AI's OWN features ("What are your core
features?", "tum kya kya kar sakte ho?") must NEVER go to
Tavily/Serper/Wikipedia — the web does not know what Pak Nexus AI can do,
and it answered with an irrelevant "CORE FEATURES" definition dump
about ZYTE calls and geo-location (live bug, owner screenshot
2026-12-15 ~10:16 PKT). The answer comes from this curated list
only, in the user's language, with no source line and no invented
features.

Rules for this list (owner's standing rules):
  - Only features that are actually LIVE, or honestly marked as
    being built ("ban raha hai"). Image generation is PAUSED
    (owner order 2026-12-15 ~07:49 PKT): our own engine is being
    built, no third-party image model — it is listed as coming,
    never as live.
  - No "yaad rakhenge" anywhere. No paid version — Pak Nexus AI is FREE.
  - Update this file (and the app's About text) whenever a feature
    ships or pauses; never let the list drift from reality.
"""
import re

# Self-reference words (the assistant itself, or Pak Nexus AI by name).
# Mirrors identity._SELF_REF_WORDS (import would be circular).
_SELF_REF_WORDS = frozenset({
    "you", "your", "yours", "tum", "tumhe", "tumhain", "tumhara",
    "tumhari", "tumhare", "tujhe", "tera", "teri", "tere", "tu",
    "aap", "apko", "aapko", "aapka", "aapki", "aapke", "apna",
    "pakgpt",
})

# Words that make a message about FEATURES / CAPABILITIES.
_FEATURE_WORDS = (
    "feature", "features", "core feature", "core features",
    "capabilit", "capabilities", "ability", "abilities",
    "khasiyat", "khususiyat", "khususiat", "khasusiyat",
    "khaas", "khaas hai",
    "kya kar sakte", "kar sakte ho", "kar sakte hain",
    "kar sakti ho", "kya kya kar sakte", "kya kya kar sakti",
    "what can you do", "what all can you do", "what can u do",
    "kya kar sakta", "kya kar sakti",
)

# A feature question is a question or an ask — a bare statement
# ("Your features are great") is praise, not a question.
_ASK_MARKERS = (
    "?", "؟", "kya", "kia", "what", "which", "kaun", "konsa",
    "kon sa", "batao", "bataein", "batao", "btaao", "tell",
    "can i know", "can you tell", "kya hai", "kya hain",
    "kya hota", "hai?", "hain?",
)

# Negations — "tum mein kuch khaas nahi" is a put-down, not a
# feature question. A negated message never fires.
_NEGATIONS = frozenset({
    "nahi", "nahin", "nhi", "nahii", "not", "never", "kabhi nahi",
    "mat", "na",
})

# Third-party objects — "What are your phone's features?" is about
# the phone, not Pak Nexus AI. (Pak Nexus AI IS the app, so "app" is NOT in
# this list: "What are your app's features?" is a self question.)
_THIRD_PARTY_OBJECTS = frozenset({
    "phone", "mobile", "laptop", "computer", "iphone", "samsung",
    "car", "bike", "motorcycle", "tv", "television", "fridge",
    "watch", "camera", "headphone", "earphone",
})

# "Made" family — "Pak Nexus AI ko kyun banaya gaya hai? Koi khaas wajah?"
# is the MISSION (identity: why Pak Nexus AI was made), never a features
# question. "khaas" alone must not steal it (FC-106 guard,
# 2026-12-15 — the mission test failed until this guard landed).
# No legitimate features question uses a made-family word.
_MADE_WORDS = frozenset({
    "banaya", "banaye", "bnaya", "bnaaya", "banai", "banayi", "made",
})

# Urdu-script self-reference + feature words (the Latin detector
# cannot see script text — norm strips it).
_SCRIPT_SELF_REF = ("تم", "تمہاری", "تمہارے", "تمہارا", "آپ",
                    "آپ کی", "آپکی", "آپ کا", "پاک جی پی ٹی",
                    "پاک نیکسس")
_SCRIPT_FEATURES = ("خصوصیات", "خاصیت", "صلاحیت", "صلاحیتیں",
                    "کیا کر سکتے", "کیا کر سکتی")


def _contains(norm: str, words) -> bool:
    return any((" " + w + " ") in norm for w in words)


def detect_self_features(message: str) -> bool:
    """True when `message` asks about Pak Nexus AI's OWN features.

    Requires BOTH a self-reference AND a feature word (FC-103's
    design: the class, not the input), PLUS a question/ask shape,
    and NO negation and NO third-party object. A definition
    ("What is a feature?") has no self-reference; "iPhone ke
    features kya hain?" has no self-reference; "Your features are
    great" has no question shape — all pass through untouched.
    """
    text = (message or "").strip()
    if not text:
        return False
    low = text.lower()
    # Urdu-script path (Latin norm is empty for script text).
    if re.search(r"[\u0600-\u06FF]", text):
        # Mission guard (script): "بنایا گیا" is why-made, not features.
        if "بنایا" in text or "بنائی" in text or "بنائے" in text:
            return False
        if not any(w in text for w in _SCRIPT_SELF_REF):
            return False
        if not any(w in text for w in _SCRIPT_FEATURES):
            return False
        if "؟" in text or "کیا" in text or "بتاؤ" in text \
                or "بتائیں" in text:
            return True
        return False
    norm = " " + re.sub(r"[^a-z0-9 ]", " ", low) + " "
    words = set(re.findall(r"[a-z]+", low))
    # Rename (owner order 2026-12-16 ~12:27 PKT): "Pak Nexus AI" is
    # two words — the PAIR together is a self-reference, like the
    # old single word "pakgpt". A lone "nexus" (a Nexus phone) is
    # NOT one.
    if not (words & _SELF_REF_WORDS) \
            and not ("pak" in words and "nexus" in words):
        return False
    if not _contains(norm, _FEATURE_WORDS):
        return False
    if words & _NEGATIONS:
        return False
    if words & _THIRD_PARTY_OBJECTS:
        return False
    if words & _MADE_WORDS:
        return False
    if not (_contains(norm, _ASK_MARKERS) or "?" in text
            or "؟" in text):
        return False
    return True


# ---------------------------------------------------------------------------
# The curated feature list. One entry per language; the reply is the
# whole list, in the user's language. Keep it honest: only LIVE
# features, plus image generation honestly marked as being built.
# ---------------------------------------------------------------------------

_FEATURES = {
    "en": (
        "Here is what Pak Nexus AI can do:\n"
        "• Chat with you in Roman Urdu, English, Urdu, Punjabi, Sindhi, "
        "Pashto, Balochi, Saraiki and more — in your own language.\n"
        "• Voice chat — talk to me and hear my reply.\n"
        "• Make music — 5 styles (ghazal, pop, folk, lofi, cinematic), "
        "30-second instrumental tracks.\n"
        "• Make short video clips — 30 to 40 seconds.\n"
        "• Doctor — tell me your symptoms and I will ask follow-up "
        "questions, give basic advice and suggest tests. In an "
        "emergency I tell you to call 1122 first. Medicine information "
        "is general only, with no dosage — always ask a real doctor.\n"
        "• Remember things you tell me — like your name.\n"
        "• Latest news and prices — petrol, diesel and gold.\n"
        "• Images are being built right now — my own image engine is "
        "coming, so no pictures until it is ready.\n"
        "And it is all free — there is no paid version."
    ),
    "ur-Latn": (
        "Pak Nexus AI ye sab kar sakta hai:\n"
        "• Roman Urdu, English, Urdu, Punjabi, Sindhi, Pashto, Balochi, "
        "Saraiki aur mazeed zabanon mein baat — aap ki apni zaban mein.\n"
        "• Voice chat — bol kar poochein, jawab sunain.\n"
        "• Gaana banana — 5 tarz (ghazal, pop, folk, lofi, cinematic), "
        "30 second ke instrumental tracks.\n"
        "• Chhoti video clips banana — 30 se 40 second.\n"
        "• Doctor — alamat batayein to main mazeed sawal poochhoon ga, "
        "bunyadi mashwara aur test bataoon ga. Emergency mein pehle "
        "1122 par call karne ko kahoon ga. Dawai ki maloomat aam hai, "
        "koi dosage nahi — hamesha asal doctor se poochein.\n"
        "• Aap ki batayi hui baatein yaad rakhna — jaise aap ka naam.\n"
        "• Taaza khabrein aur qeematein — petrol, diesel aur sona.\n"
        "• Tasveer abhi ban rahi hai — mera apna image engine aa raha "
        "hai, is liye tayyar hone tak koi tasveer nahi.\n"
        "Aur ye sab free hai — koi paid version nahi."
    ),
    "ur": (
        "Pak Nexus AI یہ سب کر سکتا ہے:\n"
        "• رومن اردو، انگلش، اردو، پنجابی، سندھی، پشتو، بلوچی، سرائیکی اور مزید زبانوں میں بات — آپ کی اپنی زبان میں۔\n"
        "• وائس چیٹ — بول کر پوچھیں، جواب سنیں۔\n"
        "• گانا بنانا — 5 طرز (غزل، پاپ، فوک، لو فائی، سینیمیٹک)، 30 سیکنڈ کے انسٹرومینٹل ٹریک۔\n"
        "• چھوٹی ویڈیو کلپس بنانا — 30 سے 40 سیکنڈ۔\n"
        "• ڈاکٹر — علامات بتائیں تو میں مزید سوال پوچھوں گا، بنیادی مشورہ اور ٹیسٹ بتاؤں گا۔ ایمرجنسی میں پہلے 1122 پر کال کرنے کو کہوں گا۔ دوائی کی معلومات عام ہیں، کوئی ڈوز نہیں — ہمیشہ اصل ڈاکٹر سے پوچھیں۔\n"
        "• آپ کی بتائی ہوئی باتیں یاد رکھنا — جیسے آپ کا نام۔\n"
        "• تازہ خبریں اور قیمتیں — پیٹرول، ڈیزل اور سونا۔\n"
        "• تصویر ابھی بن رہی ہے — میرا اپنا امیج انجن آ رہا ہے، اس لیے تیار ہونے تک کوئی تصویر نہیں۔\n"
        "اور یہ سب فری ہے — کوئی پیڈ ورژن نہیں۔"
    ),
}


def features_text(lang: str) -> str:
    """The curated own-features list in `lang` (ur-Latn fallback)."""
    return _FEATURES.get(lang) or _FEATURES["ur-Latn"]
