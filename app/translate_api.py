"""Translate — jumla badalna (owner order 2026-12-16 ~22:55 PKT).

NOT the dictionary (app/dictionary.py answers single WORDS);
this translates whole SENTENCES between languages.

Layers, in order — the first one that can answer, answers:
1. OWN phrase bank (common sentences, written for this module).
2. OWN dictionary (single words, via app/dictionary.py).
3. OWN transliteration Roman Urdu <-> Urdu script.
4. MyMemory — a FREE PUBLIC translation service (NOT ours, never
   claimed as ours). Opportunistic only: it has a small daily
   quota on a shared IP and is often exhausted; when it fails the
   reply is an honest limitation, never an invented translation.
   No key, no account, $0.

Honest scope: no free on-server engine translates arbitrary
sentences in all 9 languages. Common sentences + words + Roman/
script Urdu are covered; anything else gets the honest reply.
"""
import re

from . import cache as cache_mod
from . import http_client
from .language import detect_language

_CACHE = cache_mod.TTLCache(max_size=256)
_MYMEMORY_URL = "https://api.mymemory.translated.net/get"

# Language codes used across the server.
LANG_NAMES = {
    "english": "en", "angrezi": "en", "انگریزی": "en",
    "urdu": "ur", "اردو": "ur",
    "roman urdu": "ur-Latn", "romanurdu": "ur-Latn",
    "sindhi": "sd", "سندھی": "sd",
    "punjabi": "pa", "پنجابی": "pa",
    "pashto": "ps", "pushto": "ps", "پشتو": "ps",
    "balochi": "bal", "baluchi": "bal", "بلوچی": "bal",
    "saraiki": "skr", "seraiki": "skr", "سرائیکی": "skr",
    "bengali": "bn", "bangla": "bn", "بنگالی": "bn",
    "arabic": "ar", "arbi": "ar", "عربی": "ar",
    "hindi": "hi", "ہندی": "hi",
}
# MyMemory (free public API) language codes it accepts.
_MYMEMORY_OK = {"en", "ur", "sd", "pa", "ps", "bn", "ar", "hi"}

# Own phrase bank: (en, ur-Latn, ur) — the most-asked sentences.
PHRASES = [
    ("How are you?", "Aap kaise hain?", "آپ کیسے ہیں؟"),
    ("I am fine.", "Main theek hoon.", "میں ٹھیک ہوں۔"),
    ("What is your name?", "Aap ka naam kya hai?", "آپ کا نام کیا ہے؟"),
    ("My name is Ali.", "Mera naam Ali hai.", "میرا نام علی ہے۔"),
    ("Where are you from?", "Aap kahan se hain?", "آپ کہاں سے ہیں؟"),
    ("I am from Pakistan.", "Main Pakistan se hoon.", "میں پاکستان سے ہوں۔"),
    ("Thank you very much.", "Aap ka bahut shukriya.", "آپ کا بہت شکریہ۔"),
    ("Good morning.", "Subah bakhair.", "صبح بخیر۔"),
    ("Good night.", "Shab bakhair.", "شب بخیر۔"),
    ("How much is this?", "Ye kitne ka hai?", "یہ کتنے کا ہے؟"),
    ("I do not understand.", "Mujhe samajh nahi aaya.", "مجھے سمجھ نہیں آیا۔"),
    ("Please help me.", "Meherbani kar ke meri madad karein.", "مہربانی کر کے میری مدد کریں۔"),
    ("Where is the hospital?", "Hospital kahan hai?", "ہسپتال کہاں ہے؟"),
    ("I love you.", "Main aap se pyaar karta hoon.", "میں آپ سے پیار کرتا ہوں۔"),
    ("What time is it?", "Kitne baj gaye hain?", "کتنے بج گئے ہیں؟"),
    ("I am hungry.", "Mujhe bhook lagi hai.", "مجھے بھوک لگی ہے۔"),
    ("I am thirsty.", "Mujhe pyaas lagi hai.", "مجھے پیاس لگی ہے۔"),
    ("Where do you live?", "Aap kahan rehte hain?", "آپ کہاں رہتے ہیں؟"),
    ("I live in Lahore.", "Main Lahore mein rehta hoon.", "میں لاہور میں رہتا ہوں۔"),
    ("How old are you?", "Aap ki umar kitni hai?", "آپ کی عمر کتنی ہے؟"),
    ("I am seventeen years old.", "Meri umar satrah saal hai.", "میری عمر سترہ سال ہے۔"),
    ("See you tomorrow.", "Kal milte hain.", "کل ملتے ہیں۔"),
    ("Congratulations!", "Mubarak ho!", "مبارک ہو!"),
    ("I am sorry.", "Mujhe maaf karein.", "مجھے معاف کریں۔"),
    ("No problem.", "Koi baat nahi.", "کوئی بات نہیں۔"),
    ("Please sit down.", "Meherbani kar ke baith jayein.", "مہربانی کر کے بیٹھ جائیں۔"),
    ("What is this?", "Ye kya hai?", "یہ کیا ہے؟"),
    ("I want water.", "Mujhe pani chahiye.", "مجھے پانی چاہیے۔"),
    ("Where is the market?", "Bazaar kahan hai?", "بازار کہاں ہے؟"),
    ("How are you feeling?", "Aap kaisa mehsoos kar rahe hain?", "آپ کیسا محسوس کر رہے ہیں؟"),
    ("I am happy.", "Main khush hoon.", "میں خوش ہوں۔"),
    ("I am sad.", "Main udaas hoon.", "میں اداس ہوں۔"),
    ("God bless you.", "Allah aap ko khush rakhe.", "اللہ آپ کو خوش رکھے۔"),
    ("Welcome to Pakistan.", "Pakistan mein khush aamdeed.", "پاکستان میں خوش آمدید۔"),
    ("What is the price?", "Is ki qeemat kya hai?", "اس کی قیمت کیا ہے؟"),
    ("It is too expensive.", "Ye bahut mehenga hai.", "یہ بہت مہنگا ہے۔"),
    ("Please give me a discount.", "Meherbani kar ke discount dein.", "مہربانی کر کے رعایت دیں۔"),
    ("I am a student.", "Main aik talib-e-ilm hoon.", "میں ایک طالب علم ہوں۔"),
    ("I am a teacher.", "Main aik ustad hoon.", "میں ایک استاد ہوں۔"),
    ("I love Pakistan.", "Mujhe Pakistan se pyaar hai.", "مجھے پاکستان سے پیار ہے۔"),
    ("Pakistan Zindabad.", "Pakistan Zindabad.", "پاکستان زندہ باد۔"),
    ("Where is the school?", "School kahan hai?", "اسکول کہاں ہے؟"),
]
_PHRASE_IDX = {"en": 0, "ur-Latn": 1, "ur": 2}

# OFFLINE 9-language phrases (owner order 2026-12-16 ~23:09 PKT:
# the translator must work OFFLINE too). The most-asked sentences,
# in all 9 languages — own translations, written for this module.
# (en, ur-Latn, ur, sd, pa, ps, bal, skr, bn). Empty = not
# confident — that language is skipped, never guessed.
PHRASES_9 = [
    ("How are you?", "Aap kaise hain?", "آپ کیسے ہیں؟",
     "Tawhan kiyan aahyo?", "Tusi kiven ho?", "Taso sanga yast?",
     "Taw chone?", "Tusan kiven ho?", "আপনি কেমন আছেন?"),
    ("I am fine.", "Main theek hoon.", "میں ٹھیک ہوں۔",
     "Man theek aahiyan.", "Main theek haan.", "Za kha yam.",
     "Man washam.", "Main theek haan.", "আমি ভালো আছি।"),
    ("What is your name?", "Aap ka naam kya hai?", "آپ کا نام کیا ہے؟",
     "Tuhinjo naalo chha aahe?", "Tuhada naam ki hai?",
     "Sta num tsa de?", "Tayi naam chi ent?", "Tuhada naam ki hai?",
     "আপনার নাম কি?"),
    ("My name is Ali.", "Mera naam Ali hai.", "میرا نام علی ہے۔",
     "Muhnjo naalo Ali aahe.", "Mera naam Ali hai.", "Zma num Ali de.",
     "Mani naam Ali ent.", "Mera naam Ali hai.", "আমার নাম আলি।"),
    ("Thank you very much.", "Aap ka bahut shukriya.", "آپ کا بہت شکریہ۔",
     "Tuhinji wadi mehrbani.", "Tuhada bahut shukriya.", "Dera manana.",
     "Tayi bahut shukriya.", "Tuhadi bahut mehrbani.",
     "আপনাকে অনেক ধন্যবাদ।"),
    ("Good morning.", "Subah bakhair.", "صبح بخیر۔",
     "Subah bakhair.", "Shubh savere.", "Sahar pakhair.",
     "Subah bakhair.", "Subah bakhair.", "শুভ সকাল।"),
    ("Good night.", "Shab bakhair.", "شب بخیر۔",
     "Shab bakhair.", "Shubh raat.", "Shpa pakhair.",
     "Shab bakhair.", "Shab bakhair.", "শুভ রাত্রি।"),
    ("Goodbye.", "Allah hafiz.", "اللہ حافظ۔",
     "Allah hafiz.", "Rab rakha.", "Da khuday pa aman.",
     "Allah hafiz.", "Allah hafiz.", "বিদায়।"),
    ("Please.", "Meherbani se.", "براہ کرم۔",
     "Meherbani kare.", "Meherbani.", "Lotfan.",
     "Meherbani.", "Meherbani.", "দয়া করে।"),
    ("Sorry.", "Maafi.", "معافی۔",
     "Maafi.", "Maafi.", "Bakhena.",
     "Maafi.", "Maafi.", "দুঃখিত।"),
    ("Welcome.", "Khush aamdeed.", "خوش آمدید۔",
     "Khush aamdeed.", "Ji aayan nu.", "Kher raaghle.",
     "Wash aatk.", "Khush aamdeed.", "স্বাগতম।"),
    ("Where are you from?", "Aap kahan se hain?", "آپ کہاں سے ہیں؟",
     "Tuhin kithan aahyo?", "Tusi kithon ho?", "Ta da kom zay yast?",
     "", "Tusan kithon ho?", "আপনি কোথা থেকে এসেছেন?"),
    ("I love you.", "Main aap se pyaar karta hoon.", "میں آپ سے پیار کرتا ہوں۔",
     "Man tokhe pyaar karyan tho.", "Main tuhanu pyaar karda haan.",
     "Za ta sara meena kom.", "", "Main tukun pyaar karenda haan.",
     "আমি তোমাকে ভালোবাসি।"),
    ("How much is this?", "Ye kitne ka hai?", "یہ کتنے کا ہے؟",
     "He khatre jo aahe?", "Eh kinne da hai?", "Da tsa qimat de?",
     "", "Eh kinne da hai?", "এটা কত?"),
    ("I love Pakistan.", "Mujhe Pakistan se pyaar hai.",
     "مجھے پاکستان سے پیار ہے۔",
     "Mukhe Pakistan saan pyaar aahe.", "Mainu Pakistan naal pyaar hai.",
     "Za Pakistan sara meena kom.", "", "Mainu Pakistan naal pyaar hai.",
     "আমি পাকিস্তানকে ভালোবাসি।"),
]
_PHRASE9_IDX = {"en": 0, "ur-Latn": 1, "ur": 2, "sd": 3, "pa": 4,
                "ps": 5, "bal": 6, "skr": 7, "bn": 8}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9\u0600-\u06ff ]+", "", s.lower()).strip()


def _phrase_lookup(text: str, src: str, tgt: str):
    if src in _PHRASE9_IDX and tgt in _PHRASE9_IDX:
        key = _norm(text)
        for row in PHRASES_9:
            if _norm(row[_PHRASE9_IDX[src]]) == key:
                val = row[_PHRASE9_IDX[tgt]]
                if val:
                    return val
    if src not in _PHRASE_IDX or tgt not in _PHRASE_IDX:
        return None
    key = _norm(text)
    for row in PHRASES:
        if _norm(row[_PHRASE_IDX[src]]) == key:
            return row[_PHRASE_IDX[tgt]]
    return None


def _reverse_roman(text: str) -> str:
    """Urdu script -> Roman Urdu, word by word (dictionary-bound:
    only the 135 words in app/roman_urdu.py are covered; the rest
    stay in script — never guessed)."""
    from .roman_urdu import ROMAN_TO_URDU
    inv = {}
    for roman, script in ROMAN_TO_URDU.items():
        inv.setdefault(script, roman)
    out = []
    for w in re.split(r"(\s+)", text):
        out.append(inv.get(w, w))
    return "".join(out)


def _mymemory(text: str, src: str, tgt: str):
    """Opportunistic free-service translation. Returns the text or
    None (quota / network / unsupported) — never raises."""
    if src not in _MYMEMORY_OK or tgt not in _MYMEMORY_OK:
        return None
    if len(text) > 400:
        return None
    key = f"mm|{src}|{tgt}|{text}"
    hit = _CACHE.get(key)
    if hit is not None:
        return hit
    try:
        client = http_client.make_client(timeout=8.0)
        r = client.get(_MYMEMORY_URL, params={
            "q": text, "langpair": f"{src}|{tgt}"})
        if r.status_code != 200:
            return None
        data = r.json()
        out = (data.get("responseData") or {}).get("translatedText")
        if not out or "MYMEMORY WARNING" in out or "QUERY LENGTH LIMIT" in out:
            return None
        out = out.strip()
        _CACHE.set(key, out, ttl_s=3600.0)
        return out
    except Exception:
        return None


def _to_mymemory_code(code: str, text: str):
    """ur-Latn is not a MyMemory language: transliterate to Urdu
    script first. Returns (code, text) or (None, None)."""
    if code == "ur-Latn":
        from .roman_urdu import transliterate_line
        return "ur", transliterate_line(text)
    return code, text


def translate(text: str, src: str, tgt: str, offline_only: bool = False):
    """-> (translation, method) or (None, None).

    method: "phrase" | "dictionary" | "transliteration" |
    "mymemory". src/tgt are server lang codes; "auto" detects src.
    OFFLINE methods (phrase / dictionary / transliteration) need no
    network at all; "mymemory" is the ONLINE layer and is skipped
    when offline_only is True.
    """
    text = (text or "").strip()
    if not text:
        return None, None
    if src == "auto":
        src = detect_language(text)
        if src == "other":
            src = "en"
    if src == tgt:
        if {src, tgt} == {"ur-Latn", "ur"}:
            pass
        else:
            return text, "same"
    # Roman <-> script Urdu is pure transliteration (own code).
    if {src, tgt} == {"ur-Latn", "ur"}:
        if src == "ur-Latn":
            from .roman_urdu import transliterate_line
            return transliterate_line(text), "transliteration"
        return _reverse_roman(text), "transliteration"
    # Own phrase bank.
    hit = _phrase_lookup(text, src, tgt)
    if hit:
        return hit, "phrase"
    # Own dictionary (single words).
    if len(text.split()) == 1:
        from . import dictionary as dict_mod
        entry = dict_mod.lookup(text)
        if entry is not None:
            from .dictionary import _IDX
            pos = _IDX.get(tgt)
            if pos is not None and pos < len(entry) and entry[pos]:
                return entry[pos], "dictionary"
    # Free public service, opportunistic (ONLINE only).
    if offline_only:
        return None, None
    src_mm, text_mm = _to_mymemory_code(src, text)
    tgt_mm, _ = _to_mymemory_code(tgt, text)
    if src_mm and tgt_mm:
        out = _mymemory(text_mm, src_mm, tgt_mm)
        if out:
            if tgt == "ur-Latn":
                out = _reverse_roman(out)
            return out, "mymemory"
    return None, None


def parse_target(message: str):
    """The target language named in a translate request, or None."""
    low = (message or "").lower()
    # Longest names first ("roman urdu" before "urdu").
    for name in sorted(LANG_NAMES, key=len, reverse=True):
        if name in low:
            return LANG_NAMES[name]
    return None


_QUOTED_RE = re.compile(r"['\"“”]([^'\"“”]+)['\"“”]")


def detect_translate_request(message: str):
    """-> (text, target_code) or None.

    "'I love Pakistan' ka Urdu mein tarjuma karo" /
    "translate 'hello' to Urdu" / "tarjuma karo: '...'" /
    "'...' ko Sindhi mein translate karo".
    """
    text = (message or "").strip()
    low = text.lower()
    if "tarjuma" not in low and "translate" not in low \
            and "tarjama" not in low:
        return None
    # A meaning question is the dictionary's job, not translate's.
    if re.search(r"\bka matlab\b", low) and "tarjuma" not in low \
            and "translate" not in low:
        return None
    quoted = _QUOTED_RE.findall(text)
    target = parse_target(text)
    if quoted:
        return quoted[0].strip(), target
    m = re.search(r"translate\s+(.+?)\s+(?:to|into|in)\s+\w+\s*$",
                  low)
    if m:
        return m.group(1).strip(), target
    m = re.search(r"(?:tarjuma|tarjama)\s+karo\s*[:\-]?\s*(.+)$", low)
    if m:
        return m.group(1).strip(), target
    return None


_LIMITATION = {
    "en": ("I could not translate that sentence yet — try a short, "
           "common sentence, or a single word."),
    "ur-Latn": ("Is jumle ka tarjuma main abhi nahi kar saka — chhota "
                "aur aam jumla likhein, ya aik lafz poochhein."),
    "ur": ("اس جملے کا ترجمہ میں ابھی نہیں کر سکا — چھوٹا اور عام جملہ لکھیں، یا ایک لفظ پوچھیں۔"),
}


def limitation_text(lang: str) -> str:
    return _LIMITATION.get(lang) or _LIMITATION["ur-Latn"]
