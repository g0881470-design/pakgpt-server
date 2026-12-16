"""Emotional intelligence (Deploy G, owner order 2026-12-16 ~10:12 PKT).

PakGPT must sense the USER's feelings/mood while chatting and
respond with matching warmth — like a loyal servant who notices
how the boss is feeling. Pure keyword detection on THIS message
only: no research, no model call, no cost, no learning/research
disclosure anywhere (the owner order: the user must never feel the
model is researching or learning).

detect_mood(message) -> mood key ("sad" | "happy" | "angry" |
"stressed" | "tired" | "worried" | "lonely" | "bored" | "sick")
or None. A mood counts only when the user is talking about
THEMSELVES (first-person markers, or a short message) — a
question ABOUT an emotion ("udaas hone par kya karein?") is not
the user being sad.

empathy_lead(mood, lang, address=None) -> one warm sentence in
the user's language, addressed by their chosen title when given
("Boss, aap udaas lag rahe hain — main yahan hoon..."). The lead
is prepended to conversational replies and honest limitations
only (pipeline.run) — never to factual/KB/research answers, never
to doctor or safety replies.
"""
import re

_MOODS = (
    ("sad", (
        "udaas", "udas", "dukh", "dukhi", "depress", "dil toot",
        "dil toota", "rona", "ro raha", "ro rahi", "crying",
        "dil bhar", "heartbroken", "heart broken",
    )),
    ("angry", (
        "gussa", "ghussa", "naraz", "frustrat", "bezaar",
        "gussa aa raha", "ghussa aa raha",
    )),
    ("worried", (
        "pareshan", "fikar", "fikr", "worried", "anxious", "anxiety",
        "dar lag", "ghabra", "dar raha", "dar rahi",
    )),
    ("stressed", (
        "tension", "stress", "pressure", "overwhelmed",
        "bohat kaam", "bahut kaam",
    )),
    ("lonely", (
        "akela", "akeli", "alone", "lonely", "koi dost nahi",
        "koi nahi hai",
    )),
    ("sick", (
        "beemar", "bimar", "tabiyat kharab", "tabiyat theek nahi",
        "sick", "feel ill", "feeling ill",
    )),
    ("tired", (
        "thak", "tired", "neend aa rahi", "nend aa rahi",
        "exhausted", "thakan",
    )),
    ("happy", (
        "khush", "khushi", "happy", "excited", "khushkhabri",
        "bohat acha lag", "bahut acha lag", "maza aa",
        "great day", "best day",
    )),
    ("bored", (
        "bore ho", "boriyat", "boring", "bore ho raha", "bore ho rahi",
    )),
)

# Short English words need a word boundary ("sad" must not match
# inside another word); Roman Urdu markers are distinctive enough
# for plain substring matching.
_WORD_RE = re.compile(r"\b(sad|ill|sick|alone|lonely|bored|boring|"
                      r"happy|angry|tired)\b")

_FIRST_PERSON = (
    "main ", "mujhe", "mera ", "meri ", "mein ", "me ", " my ",
    "i am", "i'm", " i ", "hoon", "lag raha", "lag rahi",
    "kar raha", "kar rahi", "ho raha", "ho rahi",
)

_LEADS = {
    "sad": {
        "en": "You sound sad — I'm here, talk to me, we'll get through this together.",
        "ur-Latn": "aap udaas lag rahe hain — main yahan hoon, dil ki baat karein, dil halka ho jayega.",
        "ur": "آپ اداس لگ رہے ہیں — میں یہاں ہوں، دل کی بات کریں، دل ہلکا ہو جائے گا۔",
    },
    "angry": {
        "en": "I can hear the frustration — take a breath, I'm here, let's sort it out together.",
        "ur-Latn": "gussa aa raha hai, samajh sakta hoon — aaram se baat karein, main yahan hoon, mil kar hal nikalte hain.",
        "ur": "غصہ آ رہا ہے، سمجھ سکتا ہوں — آرام سے بات کریں، میں یہاں ہوں۔",
    },
    "worried": {
        "en": "I can tell you're worried — tell me what's on your mind, we'll figure it out.",
        "ur-Latn": "aap pareshan lag rahe hain — bataein kya baat hai, mil kar hal nikalte hain.",
        "ur": "آپ پریشان لگ رہے ہیں — بتائیں کیا بات ہے، مل کر حل نکالتے ہیں۔",
    },
    "stressed": {
        "en": "That sounds stressful — let's take it one step at a time, together.",
        "ur-Latn": "tension lag rahi hai — aaram se, aik aik kar ke hal karte hain, main aap ke saath hoon.",
        "ur": "ٹینشن لگ رہی ہے — آرام سے، ایک ایک کر کے حل کرتے ہیں۔",
    },
    "lonely": {
        "en": "You don't sound alone anymore — I'm right here with you.",
        "ur-Latn": "aap akele mehsoos kar rahe hain — main yahin hoon, aap akele nahi hain.",
        "ur": "آپ اکیلے محسوس کر رہے ہیں — میں یہیں ہوں، آپ اکیلے نہیں ہیں۔",
    },
    "sick": {
        "en": "I hope you feel better soon — take care of yourself.",
        "ur-Latn": "tabiyat theek nahi lag rahi — apna khayal rakhein, jaldi theek ho jayenge, InshaAllah.",
        "ur": "طبیعت ٹھیک نہیں لگ رہی — اپنا خیال رکھیں، جلد ٹھیک ہو جائیں گے، ان شاء اللہ۔",
    },
    "tired": {
        "en": "You sound tired — rest a little, I'm here whenever you need me.",
        "ur-Latn": "thak gaye lag rahe hain — thoda aaram kar lein, main yahin hoon, jab chahein baat karein.",
        "ur": "تھک گئے لگ رہے ہیں — تھوڑا آرام کر لیں، میں یہیں ہوں۔",
    },
    "happy": {
        "en": "You sound happy — that's wonderful to hear!",
        "ur-Latn": "aap khush lag rahe hain — bohat achha laga, Allah aap ko hamesha khush rakhe!",
        "ur": "آپ خوش لگ رہے ہیں — بہت اچھا لگا!",
    },
    "bored": {
        "en": "Bored, huh? Let's find something fun to talk about.",
        "ur-Latn": "bore ho rahe hain — chalein koi mazay ki baat karte hain!",
        "ur": "بور ہو رہے ہیں — چلیں کوئی مزے کی بات کرتے ہیں!",
    },
}


_QUESTION_RE = re.compile(
    r"\b(kya|kia|kaise|kaisa|kyun|kyu|kab|kahan|kaun|kon|what|why|"
    r"how|when|where|who)\b")


def detect_mood(message: str) -> str | None:
    """The mood the user is expressing about themselves, or None."""
    if not message or not isinstance(message, str):
        return None
    t = message.strip().lower()
    if not t:
        return None
    # First person — the user talking about themselves, not asking
    # about an emotion in general ("udaas hone par kya karein?" is
    # a question ABOUT sadness, not the user being sad). A short
    # statement ("thak gaya", "udaas hoon") counts without a
    # pronoun; a question never does without one.
    _padded = " " + t + " "
    _self = any(m in _padded for m in _FIRST_PERSON) or (
        len(t) < 40 and "?" not in t and not _QUESTION_RE.search(t))
    if not _self:
        return None
    for mood, markers in _MOODS:
        for marker in markers:
            if marker in t:
                return mood
    if _WORD_RE.search(t):
        word = _WORD_RE.search(t).group(1)
        for mood, markers in _MOODS:
            if word in markers:
                return mood
    # Emoji mood (owner order 2026-12-16 ~16:26 PKT): an emoji in a
    # message with real words colours the mood — "😢 match haar
    # gaye" is sad even with no sad word in it. Only when the
    # message has letters: an emoji-ONLY message is handled by the
    # router's emoji branch, not here (no words, no lead — the pool
    # reply already fits the mood, a prepended lead would double it).
    try:
        from . import emoji as _emoji_mod
        if re.search(r"[A-Za-z\u0600-\u06FF\u0900-\u097F"
                     r"\u0A00-\u0A7F\u0980-\u09FF]", t):
            _emood = _emoji_mod.detect_emoji_mood(message)
            _mapped = _emoji_mod.EMOJI_TO_EMOTION.get(_emood or "")
            if _mapped:
                return _mapped
    except Exception:
        pass
    return None


def empathy_lead(mood: str, lang: str = "ur-Latn",
                 address: str | None = None) -> str:
    """One warm sentence for the mood, in `lang`, addressed by the
    user's chosen title when given. Empty string for unknown mood."""
    leads = _LEADS.get(mood or "")
    if not leads:
        return ""
    text = leads.get(lang) or leads.get("ur-Latn") or ""
    if not text:
        return ""
    if address:
        # Roman Urdu / English: "Boss, ..." in front. Urdu script:
        # the title reads naturally after the address too, but the
        # servant tone is the same — prefix it as well.
        return f"{address}, {text}"
    return text
