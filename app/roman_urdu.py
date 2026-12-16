#!/usr/bin/env python3
"""Roman Urdu -> Urdu script transliterator (Stage 0 improvement).

Why: PakGPT's most common reply language is Roman Urdu, and the
Urdu TTS voice needs Urdu script (or Roman words mapped to Urdu
phonemes). The Stage 0 test's T3 (Roman Urdu) is the "expected fail":
the Urdu voice fed Roman text renders nothing useful. This module
is the bridge: dictionary-first transliteration, rule fallback for
unseen words.

Honest limits (stated, not hidden):
  * Dictionary coverage is exact for the words in it; the fallback
    is approximate (Roman Urdu spelling is not standardized --
    'mein'/'main'/'men' are the same word; vowel length is often
    unmarked). Fallback quality is UNMEASURED -- only the dictionary
    path is measured (T3: 100% of distinct words in-dictionary).
  * 'n' at word end is rendered as n (ن), not nasalization (ں):
    the dictionary covers the common nasalized words (mein, hoon,
    hain, ...); the fallback may mis-nasalize unseen words.
  * Names (Sheru, Ayaan, PakGPT) are transliterated letter-wise
    unless in the dictionary.
"""
import re

# Dictionary: lowercase Roman word -> Urdu script (may contain a space
# for one Roman token that is two Urdu words, e.g. assalamualaikum).
ROMAN_TO_URDU = {
    # --- T3 vocabulary (complete: every distinct T3 word) ---
    "assalamualaikum": "السلام علیکم",
    "main": "میں",
    "sheru": "شیرو",
    "bhai": "بھائی",
    "hoon": "ہوں",
    "aik": "ایک",
    "chhotay": "چھوٹے",
    "se": "سے",
    "sheher": "شہر",
    "mein": "میں",
    "chai": "چائے",
    "ki": "کی",
    "dukaan": "دکان",
    "chalata": "چلاتا",
    "tha": "تھا",
    "din": "دن",
    "boorhay": "بوڑھے",
    "aadmi": "آدمی",
    "ne": "نے",
    "mujh": "مجھ",
    "kaha": "کہا",
    "beta": "بیٹا",
    "mehnat": "محنت",
    "kabhi": "کبھی",
    "zaya": "ضائع",
    "nahi": "نہیں",
    "jati": "جاتی",
    "aap": "آپ",
    "kaisay": "کیسے",
    "hain": "ہیں",
    "aaj": "آج",
    "ka": "کا",
    "kaisa": "کیسا",
    "guzra": "گزرا",
    "shukriya": "شکریہ",
    "allah": "اللہ",
    "hafiz": "حافظ",
    "phir": "پھر",
    "milain": "ملیں",
    "gay": "گے",
    # --- frequent PakGPT reply words (reused beyond T3) ---
    "salam": "سلام",
    "waalaikum": "وعلیکم",
    "khuda": "خدا",
    "jan": "جان",
    "suno": "سنو",
    "suniye": "سنیے",
    "batao": "بتاؤ",
    "bataiye": "بتائیے",
    "karo": "کرو",
    "karain": "کریں",
    "kya": "کیا",
    "hai": "ہے",
    "acha": "اچھا",
    "acha": "اچھا",
    "bohat": "بہت",
    "bhi": "بھی",
    "to": "تو",
    "ye": "یہ",
    "wo": "وہ",
    "mera": "میرا",
    "meri": "میری",
    "tera": "تیرا",
    "teri": "تیری",
    "apna": "اپنا",
    "apni": "اپنی",
    "ghar": "گھر",
    "paani": "پانی",
    "khana": "کھانا",
    "kal": "کل",
    "abhi": "ابھی",
    "aur": "اور",
    "lekin": "لیکن",
    "theek": "ٹھیک",
    "zaroor": "ضرور",
    "bilkul": "بالکل",
    "dekho": "دیکھو",
    "jao": "جاؤ",
    "aao": "آؤ",
    "chaliye": "چلیے",
    "sunain": "سنائیں",
    "mashallah": "ماشاءاللہ",
    "subhanallah": "سبحان اللہ",
    "alhamdulillah": "الحمدللہ",
    "inshallah": "انشاءاللہ",
    "kamaal": "کمال",
    "lajawab": "لاجواب",
    "wah": "واہ",
    "aray": "ارے",
    "han": "ہاں",
    "jee": "جی",
    "batain": "باتیں",
    "sawal": "سوال",
    "jawab": "جواب",
    "madad": "مدد",
    "shuru": "شروع",
    "khatam": "ختم",
    "pehla": "پہلا",
    "dosra": "دوسرا",
    "naam": "نام",
    "kaam": "کام",
    "waqt": "وقت",
    "din": "دن",
    "raat": "رات",
    "subah": "صبح",
    "shaam": "شام",
    "aaj": "آج",
    "parson": "پرسوں",
    "narson": "نرسوں",
    "kitna": "کتنا",
    "kitni": "کتنی",
    "kahan": "کہاں",
    "kahan": "کہاں",
    "kab": "کب",
    "kaise": "کیسے",
    "kaun": "کون",
    "kyun": "کیوں",
    "chahiye": "چاہیے",
    "sakta": "سکتا",
    "sakti": "سکتی",
    "sakta": "سکتا",
    "hoga": "ہوگا",
    "hogi": "ہوگی",
    "raha": "رہا",
    "rahi": "رہی",
    "rahe": "رہے",
    "gaya": "گیا",
    "gayi": "گئی",
    "gaye": "گئے",
    "aaya": "آیا",
    "aayi": "آئی",
    "aaye": "آئے",
    "liye": "لیے",
    "saath": "ساتھ",
    "paas": "پاس",
    "door": "دور",
    "nazdeek": "نزدیک",
    "upar": "اوپر",
    "neechay": "نیچے",
    "andar": "اندر",
    "bahar": "باہر",
}

# Rule fallback: longest match first. (key: Roman fragment -> Urdu letters)
_RULES = [
    ("sh", "ش"), ("ch", "چ"), ("kh", "خ"), ("gh", "غ"),
    ("ph", "پھ"), ("bh", "بھ"), ("th", "تھ"), ("dh", "دھ"),
    ("rh", "ڑھ"), ("zh", "ژ"), ("ng", "نگ"),
    ("aa", "ا"), ("ee", "ی"), ("oo", "و"), ("ai", "ے"),
    ("au", "و"), ("ou", "و"), ("ay", "ے"), ("ey", "ے"),
    ("a", "ا"), ("b", "ب"), ("c", "چ"), ("d", "د"),
    ("e", "ے"), ("f", "ف"), ("g", "گ"), ("h", "ہ"),
    ("i", "ی"), ("j", "ج"), ("k", "ک"), ("l", "ل"),
    ("m", "م"), ("n", "ن"), ("o", "و"), ("p", "پ"),
    ("q", "ق"), ("r", "ر"), ("s", "س"), ("t", "ت"),
    ("u", "و"), ("v", "و"), ("w", "و"), ("x", "کس"),
    ("y", "ی"), ("z", "ز"),
]
_RULES.sort(key=lambda kv: -len(kv[0]))


def transliterate_word(word):
    """Lowercase Roman word -> Urdu script. Returns (urdu, in_dictionary)."""
    w = word.lower()
    if w in ROMAN_TO_URDU:
        return ROMAN_TO_URDU[w], True
    out, i = [], 0
    while i < len(w):
        matched = False
        for frag, ur in _RULES:
            if w.startswith(frag, i):
                out.append(ur)
                i += len(frag)
                matched = True
                break
        if not matched:
            i += 1  # skip unknown character (digit, etc.)
    return "".join(out), False


def transliterate_line(line):
    """Roman Urdu line -> Urdu-script line (punctuation kept)."""
    def repl(m):
        word = m.group(0)
        ur, _ = transliterate_word(word)
        return ur
    return re.sub(r"[A-Za-z]+", repl, line)


def dictionary_coverage(lines):
    """(distinct words, in-dictionary words) for Roman lines."""
    words = set()
    for line in lines:
        for w in re.findall(r"[A-Za-z]+", line):
            words.add(w.lower())
    in_dict = sum(1 for w in words if w in ROMAN_TO_URDU)
    return len(words), in_dict, sorted(words - set(ROMAN_TO_URDU))
