"""Identity answers — who PakGPT is, in EVERY language it speaks.

"Pakistan ki har language samjhe" (owner order 2026-12-13 ~20:53
PKT): identity questions (name, who made me, CEO, company, where
from) must work in English, Roman Urdu, Urdu script, Punjabi
(Gurmukhi + Roman), Sindhi (script + Roman), Pashto (script +
Roman), Balochi (script + Roman), Saraiki (script + Roman) and
Bengali (script + Roman) — each answered VERBATIM in the user's own
language and script. A KB lookup cannot do this: the English KB
entry does not render into Pak languages, and the research path
hijacked "Tumhara naam kya hai?" with a FILM article (2026-12-13).

The answers are fixed strings (the same facts as the English KB
entries) — never researched, never translated on the fly.
"""

import re

# topic -> language -> verbatim answer.
IDENTITY = {
    "name": {
        "en": "My name is PakGPT — an AI assistant made by The Unknown Interactive.",
        "ur-Latn": "Mera naam PakGPT hai — main The Unknown Interactive ka banaya hua AI assistant hoon.",
        "ur": "میرا نام PakGPT ہے — میں The Unknown Interactive کا بنایا ہوا AI assistant ہوں۔",
        "pa": "ਮੇਰਾ ਨਾਮ PakGPT ਹੈ — ਮੈਂ The Unknown Interactive ਦਾ ਬਣਾਇਆ ਹੋਇਆ AI assistant ਹਾਂ।",
        "pa-Latn": "Mera naa PakGPT hai — main The Unknown Interactive da banaya hoya AI assistant haan.",
        "sd": "منهنجو نالو PakGPT آهي — مان The Unknown Interactive جو ٺاهيل AI assistant آهيان۔",
        "sd-Latn": "Munhjo nalo PakGPT ahe — maan The Unknown Interactive jo thahil AI assistant aahiyan.",
        "ps": "زما نوم PakGPT دی — زه د The Unknown Interactive جوړ کړی AI assistant یم۔",
        "ps-Latn": "Zma num PakGPT de — za da The Unknown Interactive jor karri AI assistant yam.",
        "bal": "منی نام PakGPT انت — من The Unknown Interactive ءِ جوڑ کرتگیں AI assistant آں۔",
        "bal-Latn": "Mani naam PakGPT ent — man The Unknown Interactive e jor kurtagin AI assistant aan.",
        "skr": "میڈا ناں PakGPT ہے — میں The Unknown Interactive دا بݨایا ہویا AI assistant ہاں۔",
        "skr-Latn": "Meda naa PakGPT hai — main The Unknown Interactive da banaya hoya AI assistant haan.",
        "bn": "আমার নাম PakGPT — আমি The Unknown Interactive-এর তৈরি AI সহকারী।",
        "bn-Latn": "Amar naam PakGPT — ami The Unknown Interactive-er toiri AI shohokari.",
    },
    "maker": {
        "en": "PakGPT was made by The Unknown Interactive — its CEO is Muzamil Hussain Gupchani.",
        "ur-Latn": "PakGPT ko The Unknown Interactive ne banaya hai — is ke CEO Muzamil Hussain Gupchani hain.",
        "ur": "PakGPT کو The Unknown Interactive نے بنایا ہے — اس کے CEO مزمل حسین گپچانی ہیں۔",
        "pa": "PakGPT ਨੂੰ The Unknown Interactive ਨੇ ਬਣਾਇਆ ਹੈ — ਇਸ ਦੇ CEO Muzamil Hussain Gupchani ਹਨ।",
        "pa-Latn": "PakGPT nu The Unknown Interactive ne banaya hai — is de CEO Muzamil Hussain Gupchani han.",
        "sd": "PakGPT کي The Unknown Interactive ٺاهيو آهي — ان جو CEO Muzamil Hussain Gupchani آهي۔",
        "sd-Latn": "PakGPT khe The Unknown Interactive thahiyo ahe — hin jo CEO Muzamil Hussain Gupchani ahe.",
        "ps": "PakGPT The Unknown Interactive جوړ کړی دی — د هغه مشر (CEO) Muzamil Hussain Gupchani دی۔",
        "ps-Latn": "PakGPT The Unknown Interactive jor karri de — da hagha mashar (CEO) Muzamil Hussain Gupchani de.",
        "bal": "PakGPT The Unknown Interactive ءَ جوڑ کرتگ — اے ءِ CEO Muzamil Hussain Gupchani انت۔",
        "bal-Latn": "PakGPT The Unknown Interactive e jor kurtag — e e CEO Muzamil Hussain Gupchani ent.",
        "skr": "PakGPT کوں The Unknown Interactive نے بݨایا ہے — ایں دے CEO مزمل حسین گپچانی ہن۔",
        "skr-Latn": "PakGPT koon The Unknown Interactive ne banaya hai — ein de CEO Muzamil Hussain Gupchani hin.",
        "bn": "PakGPT-কে The Unknown Interactive তৈরি করেছে — এর CEO Muzamil Hussain Gupchani।",
        "bn-Latn": "PakGPT-ke The Unknown Interactive toiri korechhe — er CEO Muzamil Hussain Gupchani.",
    },
    "ceo": {
        "en": "The CEO of The Unknown Interactive is Muzamil Hussain Gupchani.",
        "ur-Latn": "The Unknown Interactive ke CEO Muzamil Hussain Gupchani hain.",
        "ur": "The Unknown Interactive کے CEO مزمل حسین گپچانی ہیں۔",
        "pa": "The Unknown Interactive ਦੇ CEO Muzamil Hussain Gupchani ਹਨ।",
        "pa-Latn": "The Unknown Interactive de CEO Muzamil Hussain Gupchani han.",
        "sd": "The Unknown Interactive جو CEO Muzamil Hussain Gupchani آهي۔",
        "sd-Latn": "The Unknown Interactive jo CEO Muzamil Hussain Gupchani ahe.",
        "ps": "د The Unknown Interactive مشر (CEO) Muzamil Hussain Gupchani دی۔",
        "ps-Latn": "Da The Unknown Interactive mashar (CEO) Muzamil Hussain Gupchani de.",
        "bal": "The Unknown Interactive ءِ CEO Muzamil Hussain Gupchani انت۔",
        "bal-Latn": "The Unknown Interactive e CEO Muzamil Hussain Gupchani ent.",
        "skr": "The Unknown Interactive دے CEO مزمل حسین گپچانی ہن۔",
        "skr-Latn": "The Unknown Interactive de CEO Muzamil Hussain Gupchani hin.",
        "bn": "The Unknown Interactive-এর CEO Muzamil Hussain Gupchani।",
        "bn-Latn": "The Unknown Interactive-er CEO Muzamil Hussain Gupchani.",
    },
    "company": {
        "en": "The Unknown Interactive is the company that made PakGPT.",
        "ur-Latn": "The Unknown Interactive woh company hai jis ne PakGPT banaya hai.",
        "ur": "The Unknown Interactive وہ company ہے جس نے PakGPT بنایا ہے۔",
        "pa": "The Unknown Interactive ਉਹ company ਹੈ ਜਿਸ ਨੇ PakGPT ਬਣਾਇਆ ਹੈ।",
        "pa-Latn": "The Unknown Interactive oh company hai jis ne PakGPT banaya hai.",
        "sd": "The Unknown Interactive اها company آهي جنهن PakGPT ٺاهيو آهي۔",
        "sd-Latn": "The Unknown Interactive aha company ahe janhan PakGPT thahiyo ahe.",
        "ps": "The Unknown Interactive هغه company ده چې PakGPT یې جوړ کړی دی۔",
        "ps-Latn": "The Unknown Interactive hagha company da che PakGPT ye jor karri de.",
        "bal": "The Unknown Interactive hamah company ent ke PakGPT e jor kurtag.",
        "bal-Latn": "The Unknown Interactive hamah company ent ke PakGPT e jor kurtag.",
        "skr": "The Unknown Interactive اوہ company ہے جیں PakGPT بݨایا ہے۔",
        "skr-Latn": "The Unknown Interactive oh company hai jeen PakGPT banaya hai.",
        "bn": "The Unknown Interactive সেই কোম্পানি যারা PakGPT তৈরি করেছে।",
        "bn-Latn": "The Unknown Interactive shei company jara PakGPT toiri korechhe.",
    },
    "from": {
        "en": "I was made in Pakistan by The Unknown Interactive.",
        "ur-Latn": "Main Pakistan mein The Unknown Interactive ki taraf se banaya gaya hoon.",
        "ur": "میں پاکستان میں The Unknown Interactive کی طرف سے بنایا گیا ہوں۔",
        "pa": "ਮੈਨੂੰ ਪਾਕਿਸਤਾਨ ਵਿੱਚ The Unknown Interactive ਵੱਲੋਂ ਬਣਾਇਆ ਗਿਆ ਹੈ।",
        "pa-Latn": "Mainu Pakistan vich The Unknown Interactive wallon banaya gaya hai.",
        "sd": "مان کي پاڪستان ۾ The Unknown Interactive طرفان ٺاهيو ويو آهي۔",
        "sd-Latn": "Maan khe Pakistan mein The Unknown Interactive tarfan thahiyo wayo ahe.",
        "ps": "زه په پاکستان کې د The Unknown Interactive لخوا جوړ شوی یم۔",
        "ps-Latn": "Za pa Pakistan ke da The Unknown Interactive lakhwa jor shawi yam.",
        "bal": "Man Pakistan e The Unknown Interactive e jor kurtagin.",
        "bal-Latn": "Man Pakistan e The Unknown Interactive e jor kurtagin.",
        "skr": "مینوں پاکستان وچ The Unknown Interactive ولوں بݨایا گیا ہے۔",
        "skr-Latn": "Mainu Pakistan vich The Unknown Interactive wallon banaya gaya hai.",
        "bn": "আমাকে পাকিস্তানে The Unknown Interactive তৈরি করেছে।",
        "bn-Latn": "Amake Pakistane The Unknown Interactive toiri korechhe.",
    },
}

# --- Detection patterns (lowercased message, spaces normalised). ---
# A name question must be about YOU (second person): "Us ka naam
# kya hai?" (what is HIS name) is not PakGPT's name. A maker
# question must be about YOU or PakGPT ("Ye kis ne banaya?" is
# about a thing, not us). A CEO question must not name another
# company ("Apple ka CEO kaun hai?" goes to research).
_NAME_WORDS = (
    "name", "naam", "naa", "na", "nalo", "num",
    "ਨਾਮ", "ਨਾਂ", "نالو", "نوم", "نام", "ناں", "নাম",
)
_NAME_Q = (
    "what", "kya", "kia", "ki", "chha", "cha", "chi", "tsa", "ke", "kaun",
    "kun", "kair", "ਕੀ", "ਕੌਣ", "ڇا", "څه", "چی", "کی", "کیا", "کیر",
    "কী", "কে",
)
_YOU_WORDS = (
    "your", "tumhara", "tumhari", "tumhare", "tera", "teri",
    "tuhada", "tuhadi", "tuhade", "tuhinjo", "tuhinji", "sta", "zma",
    "taw", "mani", "meda", "tusaada", "amar", "tomar", "apnar",
    "tum", "tusi", "tu", "aap", "you", "tumhe", "tuhanu",
    "تمہارا", "تمھارا", "تیرا", "تمہارے", "توهانجو", "توهان",
    "ستا",  # Pashto: your
    "تئی", "ترا",  # Balochi: your
    "تیڈا", "تہاڈا",  # Saraiki: your
    "ਤੁਹਾਡਾ", "ਤੇਰਾ", "ਤੁਸੀਂ", "ਤੂੰ",
    "তোমার", "আপনার", "তোমাকে", "তুমি", "আপনি",
)
_MAKER_PHRASES = (
    "who made", "who created", "kis ne banaya", "kisne banaya",
    "kon banaya", "kin banaya", "kine banaya", "kis ne thahiyo",
    "khin thahiyo", "cha jor", "che jor", "ke toiri", "ke banayeche",
    "banan wala", "tumhe kis ne banaya", "tuhanu kin banaya",
    "کيس ٺاهيو", "کس نے بنایا", "ਕਿਸ ਨੇ ਬਣਾਇਆ", "কে তৈরি",
)
_OTHER_COMPANIES = (
    "apple", "google", "microsoft", "meta", "facebook", "tesla",
    "amazon", "samsung", "pcb", "psl", "hbl",
)
_CEO_WORDS = ("ceo", "chief executive")
_COMPANY_Q = (
    "what", "kya", "kia", "kaun", "kon", "ki", "chha", "chi", "ke",
    "bare", "batao", "ਕੀ", "ڇا", "څه", "কী",
)
_FROM_WORDS = (
    "kahan se", "where from", "where are you from", "kidhar se",
    "kithon", "kahan ke", "kahan ka", "kithe", "kithay", "kuthe",
    "ਕਿੱਥੋਂ", "کہاں سے", "ڪٿان", "چېرې", "کجا", "কোথা", "kothe",
    "kahan se ho", "kithon de",
)


def _has_word(text: str, words) -> bool:
    """Whole-word (or whole-phrase) match only. A bare substring
    check fired the identity rule on nonsense: "na" inside "banana"
    + "tum" inside "quantum" + "what" answered a purple-quantum-
    banana question with "My name is PakGPT" (verified)."""
    padded = " " + text + " "
    return any((" " + w + " ") in padded for w in words)


def detect(message: str) -> str | None:
    """Identity topic for the message, or None.

    Order matters: maker/CEO/company first (they contain "name"-like
    words too), then name, then where-from.
    """
    low = " " + re.sub(r"[^a-z0-9\u0600-\u06ff\u0900-\u097f"
                       r"\u0a00-\u0a7f\u0980-\u09ff ]", " ",
                       message.lower()) + " "
    norm = " ".join(low.split())
    if _has_word(norm, _CEO_WORDS) and not _has_word(norm, _OTHER_COMPANIES):
        return "ceo"
    if any(p in norm for p in _MAKER_PHRASES) and (
            "pakgpt" in norm or _has_word(norm, _YOU_WORDS)):
        return "maker"
    if "unknown interactive" in norm and _has_word(norm, _COMPANY_Q):
        return "company"
    if _has_word(norm, _NAME_WORDS) and _has_word(norm, _NAME_Q) \
            and _has_word(norm, _YOU_WORDS):
        return "name"
    if _has_word(norm, _YOU_WORDS) and any(p in norm for p in _FROM_WORDS):
        return "from"
    return None


def answer(topic: str, lang: str) -> str | None:
    """The verbatim identity answer for the topic + language."""
    table = IDENTITY.get(topic)
    if table is None:
        return None
    return table.get(lang) or table.get("ur-Latn")
