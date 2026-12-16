# -*- coding: utf-8 -*-
"""Urdu-script -> Devanagari transliterator for the OpenBible Urdu VITS model.
The model's charset is 58 Devanagari chars (see config.json). Function words
come from a dictionary (most reliable); other words use letter rules.
Every output char is validated against the model charset.
"""
CHARSET = set("ँंःअआइईउऊएऐऑओऔकखगघचछजझटठडढणतथदधनपफबभमयरऱलवशसह़ािीुूॅेैॉोौ्")

FUNC = {
    "ہے": "है", "ہوں": "हूँ", "ہو": "हो", "ہوا": "हुआ", "ہوئی": "हुई", "ہوئے": "हुए",
    "میں": "मैं", "کا": "का", "کی": "की", "کے": "के", "کو": "को", "سے": "से",
    "نے": "ने", "اور": "और", "یہ": "यह", "وہ": "वह", "جو": "जो", "بھی": "भी",
    "نہیں": "नहीं", "تھا": "था", "تھی": "थी", "تھے": "थे", "کون": "कौन",
    "کیا": "क्या", "آپ": "आप", "میری": "मेरी", "میرا": "मेरा", "میرے": "मेरे",
    "تم": "तुम", "تمہارا": "तुम्हारा", "تمہاری": "तुम्हारी", "ہم": "हम", "ہمارا": "हमारा",
    "ہمارے": "हमारे", "ہماری": "हमारी", "اس": "इस", "اُس": "उस", "ان": "इन", "اُن": "उन",
    "جب": "जब", "تب": "तब", "اب": "अब", "پھر": "फिर", "بہت": "बहुत", "اچھا": "अच्छा",
    "اچھے": "अच्छे", "اچھی": "अच्छी", "بڑا": "बड़ा", "بڑی": "बड़ी", "بڑے": "बड़े",
    "کیسے": "कैसे", "کیسی": "कैसी", "کیسا": "कैसा", "کہاں": "कहाँ", "کب": "कब",
    "کیوں": "क्यों", "کتنا": "कितना", "کتنی": "कितनी", "کتنے": "कितने",
    "نہ": "न", "تو": "तो", "ہی": "ही", "تک": "तक", "پر": "पर", "میں": "मैं",
    "لیے": "लिए", "ساتھ": "साथ", "بعد": "बाद", "پہلے": "पहले", "آج": "आज",
    "کل": "कल", "صبح": "सुबह", "شام": "शाम", "رات": "रात", "دن": "दिन",
    "السلام": "अस्सलाम", "علیکم": "अलैकुम", "دوست": "दोस्त", "پاکستان": "पाकिस्तान",
    "ایک": "एक", "ملک": "मुल्क", "موسم": "मौसम", "بولا": "बोला", "بھولنے": "भूलने",
    "بھول": "भूल", "قوم": "क़ौम", "دولت": "दौलत", "مجھے": "मुझे", "گیا": "गया",
    "کیا": "क्या", "خوشگوار": "ख़ुशगवार", "بھر": "भर", "خبر": "ख़बर", "اہم": "अहम",
    "ڈاکٹر": "डॉक्टर", "صاحب": "साहब", "آدمی": "आदमी", "بیماری": "बीमारी",
    "گوار": "गवार", "خوش": "ख़ुश", "شاندار": "शानदार", "کھیل": "खेल",
    "عائشہ": "आइशा", "سن": "सुन", "بیٹھیں": "बैठें", "بیٹھ": "बैठ",
    "سانس": "साँस", "پوچھنا": "पूछना", "پوچھ": "पूछ", "ہیں": "हैं",
    "بتائیے": "बताइए", "باتیں": "बातें", "عائشہ": "आइशा", "زینب": "ज़ीनब",
    "اسلام": "इस्लाम", "آباد": "आबाद", "دارالحکومت": "दारुलहुकूमत",
}

# letter -> devanagari (consonant base; vowels handled by diacritic logic)
CONS = {
    "ب": "ब", "پ": "प", "ت": "त", "ٹ": "ट", "ث": "स", "ج": "ज", "چ": "च",
    "ح": "ह", "خ": "ख़", "د": "द", "ڈ": "ड", "ذ": "ज़", "ر": "र", "ڑ": "ड़",
    "ز": "ज़", "ژ": "झ़", "س": "स", "ش": "श", "ص": "स", "ض": "ज़", "ط": "त",
    "ظ": "ज़", "ع": "अ", "غ": "ग़", "ف": "फ़", "ق": "क़", "ک": "क", "گ": "ग",
    "ل": "ल", "م": "म", "ن": "न", "و": "व", "ہ": "ह", "ھ": "ह", "ی": "य", "ے": "ए",
    "ء": "अ", "ۃ": "त", "آ": "आ", "أ": "अ", "ؤ": "ओ", "ئ": "इ", "ۂ": "ए",
}
VOWEL_SIGNS = {"َ": "अ", "ِ": "इ", "ُ": "उ", "ً": "ं"}
MATRA = {"َ": "", "ِ": "ि", "ُ": "ु"}  # after a consonant, diacritic -> matra (zabar = inherent a)
LONG = {"ا": "ा", "و": "ू", "ی": "ी", "ے": "े", "آ": "आ"}

def word_to_deva(w):
    if w in FUNC:
        return FUNC[w]
    out = []
    i = 0
    n = len(w)
    prev_cons = False  # last emitted char was a consonant needing a matra/virama decision
    while i < n:
        ch = w[i]
        nxt = w[i + 1] if i + 1 < n else ""
        if ch in "ًَُِ":
            # diacritic on previous consonant
            if prev_cons and out:
                if ch == "َ":
                    pass  # inherent 'a'
                elif ch == "ِ":
                    out[-1] = out[-1] + "ि"
                elif ch == "ُ":
                    out[-1] = out[-1] + "ु"
                elif ch == "ً":
                    out[-1] = out[-1] + "ं"
            else:
                out.append(VOWEL_SIGNS[ch])
            prev_cons = False
            i += 1
            continue
        if ch == "ّ":  # shadda: double previous consonant
            if out:
                out.append(out[-1])
            i += 1
            continue
        if ch == "ْ":  # sukoon: halant on previous consonant
            if out:
                out[-1] = out[-1] + "्"
            prev_cons = False
            i += 1
            continue
        if ch == "ں":
            out.append("ं")
            prev_cons = False
            i += 1
            continue
        if ch == "ا":
            # long aa after consonant, or standalone 'a'
            if prev_cons and out:
                out[-1] = out[-1] + "ा"
            else:
                out.append("अ")
            prev_cons = False
            i += 1
            continue
        if ch == "ا" and False:
            pass
        if ch == "و":
            if prev_cons and out:
                if nxt in "ایےآ":  # و before a vowel letter = consonant v (گوار->गवार)
                    out.append("व")
                    prev_cons = True
                    i += 1
                    continue
                if nxt in "َ":
                    out[-1] = out[-1] + "ो"
                    i += 2
                    continue
                out[-1] = out[-1] + "ो"  # default: o (کو، ہو، تو، بول)
            else:
                out.append("ओ" if nxt in "َ" else "व")
                if nxt == "َ":
                    i += 1
            prev_cons = False
            i += 1
            continue
        if ch == "ئ":
            out.append("इ")
            prev_cons = False
            i += 1
            continue
        if ch == "ی":
            if i == 0 and nxt == "ہ":  # یہاں->यहाँ, یہ->यह
                out.append("य")
                prev_cons = True
                i += 1
                continue
            if nxt == "ں" and i + 1 == n - 1:  # word-final یں -> ें (کریں->करें, باتیں->बातें)
                if prev_cons and out:
                    out[-1] = out[-1] + "ें"
                else:
                    out.append("एं")
                i += 2
                prev_cons = False
                continue
            if nxt == "ا":  # یا -> या (gaya, kya...)
                if prev_cons and out:
                    out[-1] = out[-1] + "य"
                    out.append("ा")
                else:
                    out.append("य")
                    out.append("ा")
                i += 2
                prev_cons = False
                continue
            if prev_cons and out:
                out[-1] = out[-1] + "ी"
            else:
                out.append("ई")
            prev_cons = False
            i += 1
            continue
        if ch == "ے":
            if prev_cons and out:
                out[-1] = out[-1] + "े"
            else:
                out.append("ए")
            prev_cons = False
            i += 1
            continue
        if ch == "ھ":
            # do-chashmi he: aspirates the previous consonant (بھ->भ, جھ->झ, کھ->ख ...)
            ASP = {"ब": "भ", "प": "फ", "त": "थ", "ट": "ठ", "ज": "झ", "च": "छ",
                   "द": "ध", "ड": "ढ", "र": "ढ़", "क": "ख", "ग": "घ", "स": "स"}
            if out and out[-1] in ASP:
                out[-1] = ASP[out[-1]]
            elif out:
                out[-1] = out[-1] + "ह"
            prev_cons = False
            i += 1
            continue
        if ch == "ہ":
            # final gol-he after a consonant is pronounced 'a' (زندہ->ज़िंदा, عائشہ->आइशा)
            if i == n - 1 and out:
                out[-1] = out[-1] + "ा"
                prev_cons = False
            else:
                out.append("ह")
                prev_cons = True
            i += 1
            continue
        if ch in CONS:
            out.append(CONS[ch])
            prev_cons = True
            i += 1
            continue
        # unknown char: skip (punctuation handled by caller)
        i += 1
    return "".join(out)


# --- Sindhi letters (Perso-Arabic Sindhi script -> Devanagari) ---
SINDHI_LETTERS = {
    "ٻ": "ब", "ڄ": "ज", "ڃ": "ड", "ڳ": "ग", "ڱ": "ङ", "ڻ": "ण",
    "ڦ": "फ", "ڇ": "छ", "ڏ": "ड", "ڊ": "ड", "ڍ": "ढ", "ڙ": "ड़",
    "ڙ": "ड़", "ڀ": "भ", "ڌ": "ध", "ڪ": "क", "ې": "े",
}
SINDHI_DICT = {
    "السلام": "अस्सलाम", "عليڪم": "अलैकुम", "منهنجو": "मुंहिंजो", "منهنجي": "मुंहिंजी",
    "منهنجا": "मुंहिंजा", "مروي": "मरवी", "لطيف": "लतीफ़", "سنڌ": "सिंध", "سنڌي": "सिंधी",
    "ٻولي": "बोली", "وطن": "वतन", "پاڪستان": "पाकिस्तान", "آهي": "आहे",
    "آهيان": "आहियां", "آهن": "आहिन", "مون": "मूं", "کي": "खे", "توهان": "तव्हां",
    "جو": "जो", "۽": "अईं", "۾": "में", "وڻي": "वणी", "ٿي": "थी",
    "تمام": "तमाम", "گهڻي": "घणी", "دارالحڪومت": "दारुलहकूमत", "اسلام": "इस्लाम",
    "آباد": "आबाद", "شاهه": "शाह", "عبداللطيف": "अब्दुल लतीफ़", "ڀٽائي": "भिटाई",
    "عظيم": "अज़ीम", "شاعر": "शाइर", "هو": "हो", "لاءِ": "लाइ", "مدد": "मदद",
    "استقبال": "इस्तिक़बाल", "ڇا": "छा", "ڪهڙو": "केहड़ो", "ڪيئن": "कीअं",
    "نالو": "नालो", "دوست": "दोस्त", "عظيم": "अज़ीम",
}

def transliterate_sindhi(text):
    """Sindhi (Perso-Arabic script) -> Devanagari. Normalizes Arabic Yeh, strips diacritics."""
    import re as _re
    text = text.replace("ي", "ی")  # Arabic Yeh -> Farsi Yeh (same handling)
    text = _re.sub("[\u064b-\u0652\u0670]", "", text)  # strip Arabic diacritics
    sd = {k.replace("ي", "ی"): v for k, v in SINDHI_DICT.items()}  # normalize dict keys the same way
    def repl(m):
        w = m.group(0)
        if w in sd:
            return sd[w]
        return word_to_deva(w)
    return _re.sub(r"[^\s۔،؟!.,;:]+", repl, text)

def transliterate(text):
    import re
    def repl(m):
        w = m.group(0)
        d = word_to_deva(w)
        bad = [c for c in d if c not in CHARSET]
        if bad:
            raise ValueError(f"word {w!r} -> {d!r} has out-of-charset chars {bad}")
        return d
    # keep sentence punctuation as-is (model cleaner strips it); map Urdu punct to Devanagari/ASCII
    text = text.replace("۔", ".").replace("،", ",").replace("؟", "?").replace("؛", ";").replace("—", "-")
    return re.sub(r"[\u0600-\u06FF\u0750-\u077F]+", repl, text)

if __name__ == "__main__":
    tests = [
        "السلام علیکم، میں آپ کا دوست ہوں۔",
        "پاکستان کا دارالحکومت اسلام آباد ہے۔",
        "آج کی اہم خبر! ملک بھر میں موسم خوشگوار رہے گا۔",
        "ایک آدمی ڈاکٹر کے پاس گیا اور بولا، ڈاکٹر صاحب، مجھے بھولنے کی بیماری ہے!",
    ]
    for t in tests:
        print(t, "=>", transliterate(t))

# merge Sindhi letters into the shared consonant map
try:
    CONS.update(SINDHI_LETTERS)
except NameError:
    pass

# =====================================================================
# Round 6 — Punjabi (Shahmukhi), Pashto, Balochi transliterators
# (15 Dec 2026, voice builder). Same pattern as transliterate_sindhi:
# word dictionary first (most reliable), letter rules as fallback.
# =====================================================================

# --- Punjabi Shahmukhi -> Gurmukhi ---
# Gurmukhi nukta: U+0A3C (ੰ). Aspirated letters are separate code points.
NUKTA_G = "\u0a3c"
GURMUKHI_CONS = {
    "ب": "ਬ", "پ": "ਪ", "ت": "ਤ", "ٹ": "ਟ", "ث": "ਸ", "ج": "ਜ", "چ": "ਚ",
    "ح": "ਹ", "خ": "ਖ" + NUKTA_G, "د": "ਦ", "ڈ": "ਡ", "ذ": "ਜ਼", "ر": "ਰ",
    "ڑ": "ੜ", "ز": "ਜ਼", "ژ": "ਝ" + NUKTA_G, "س": "ਸ", "ش": "ਸ਼",
    "ص": "ਸ", "ض": "ਜ਼", "ط": "ਤ", "ظ": "ਜ਼", "ع": "ਅ", "غ": "ਗ" + NUKTA_G,
    "ف": "ਫ" + NUKTA_G, "ق": "ਕ" + NUKTA_G, "ک": "ਕ", "گ": "ਗ",
    "ل": "ਲ", "م": "ਮ", "ن": "ਨ", "و": "ਵ", "ہ": "ਹ", "ھ": "ਹ",
    "ی": "ਯ", "ے": "ਏ", "ء": "ਅ", "آ": "ਆ", "ؤ": "ਓ", "ئ": "ਇ",
}
GURMUKHI_ASP = {"ਬ": "ਭ", "ਪ": "ਫ", "ਤ": "ਥ", "ਟ": "ਠ", "ਜ": "ਝ", "ਚ": "ਛ",
                "ਦ": "ਧ", "ਡ": "ਢ", "ਕ": "ਖ", "ਗ": "ਘ", "ਸ": "ਸ", "ਹ": "ਹ"}
PUNJABI_DICT = {
    "السلام": "ਅਸਲਾਮ", "علیکم": "ਅਲੈਕੁਮ", "میں": "ਮੈਂ", "ہیر": "ਹੀਰ",
    "ہاں": "ਹਾਂ", "پنجاب": "ਪੰਜਾਬ", "میرا": "ਮੇਰਾ", "وطن": "ਵਤਨ",
    "اے": "ਐ", "تے": "ਤੇ", "پنجابی": "ਪੰਜਾਬੀ", "میری": "ਮੇਰੀ",
    "زبان": "ਜ਼ਬਾਨ", "تہاڈی": "ਤੁਹਾਡੀ", "مدد": "ਮਦਦ", "کرن": "ਕਰਨ",
    "لئی": "ਲਈ", "ایتھے": "ਇੱਥੇ", "تسیں": "ਤੁਸੀਂ", "جو": "ਜੋ",
    "وی": "ਵੀ", "پچھنا": "ਪੁੱਛਣਾ", "چاہو": "ਚਾਹੋ", "پچھ": "ਪੁੱਛ",
    "سکدے": "ਸਕਦੇ", "او": "ਓ", "لاہور": "ਲਾਹੌਰ", "دا": "ਦਾ",
    "دل": "ਦਿਲ", "لوکاں": "ਲੋਕਾਂ", "دی": "ਦੀ", "مہمان": "ਮਹਿਮਾਨ",
    "نوازی": "ਨਿਵਾਜ਼ੀ", "ساری": "ਸਾਰੀ", "دنیا": "ਦੁਨੀਆ", "وچ": "ਵਿੱਚ",
    "مشہور": "ਮਸ਼ਹੂਰ",
}

def word_to_gurmukhi(w):
    if w in PUNJABI_DICT:
        return PUNJABI_DICT[w]
    out = []
    i = 0
    n = len(w)
    prev_cons = False
    while i < n:
        ch = w[i]
        nxt = w[i + 1] if i + 1 < n else ""
        if ch in "ًَُِ":
            if prev_cons and out:
                if ch == "ِ":
                    out[-1] = out[-1] + "ਿ"
                elif ch == "ُ":
                    out[-1] = out[-1] + "ੁ"
                elif ch == "ً":
                    out[-1] = out[-1] + "ੰ"
            prev_cons = False
            i += 1
            continue
        if ch == "ّ":
            if out:
                out.append(out[-1])
            i += 1
            continue
        if ch == "ْ":
            if out:
                out[-1] = out[-1] + "੍"
            prev_cons = False
            i += 1
            continue
        if ch == "ں":
            out.append("ੰ")
            prev_cons = False
            i += 1
            continue
        if ch == "ا":
            if prev_cons and out:
                out[-1] = out[-1] + "ਾ"
            else:
                out.append("ਅ")
            prev_cons = False
            i += 1
            continue
        if ch == "و":
            if prev_cons and out:
                if nxt in "ایےآ":
                    out.append("ਵ")
                    prev_cons = True
                    i += 1
                    continue
                out[-1] = out[-1] + "ੋ"
            else:
                out.append("ਓ" if nxt in "َ" else "ਵ")
            prev_cons = False
            i += 1
            continue
        if ch == "ئ":
            out.append("ਇ")
            prev_cons = False
            i += 1
            continue
        if ch == "ی":
            if nxt == "ا":
                if prev_cons and out:
                    out[-1] = out[-1] + "ਯ"
                    out.append("ਾ")
                else:
                    out.append("ਯ")
                    out.append("ਾ")
                i += 2
                prev_cons = False
                continue
            if prev_cons and out:
                out[-1] = out[-1] + "ੀ"
            else:
                out.append("ਈ")
            prev_cons = False
            i += 1
            continue
        if ch == "ے":
            if prev_cons and out:
                out[-1] = out[-1] + "ੇ"
            else:
                out.append("ਏ")
            prev_cons = False
            i += 1
            continue
        if ch == "ھ":
            if out and out[-1] in GURMUKHI_ASP:
                out[-1] = GURMUKHI_ASP[out[-1]]
            elif out:
                out[-1] = out[-1] + "ਹ"
            prev_cons = False
            i += 1
            continue
        if ch == "ہ":
            if i == n - 1 and out:
                out[-1] = out[-1] + "ਾ"
                prev_cons = False
            else:
                out.append("ਹ")
                prev_cons = True
            i += 1
            continue
        if ch in GURMUKHI_CONS:
            out.append(GURMUKHI_CONS[ch])
            prev_cons = True
            i += 1
            continue
        i += 1
    return "".join(out)

def transliterate_punjabi_shahmukhi(text):
    """Punjabi Shahmukhi (Arabic script) -> Gurmukhi. For facebook/mms-tts-pan."""
    import re as _re
    text = text.replace("۔", "।").replace("،", ",").replace("؟", "?").replace("؛", ";")
    def repl(m):
        return word_to_gurmukhi(m.group(0))
    return _re.sub(r"[^\s।،؟!.,;:]+", repl, text)

# --- Pashto -> Devanagari ---
# Pashto-only code points mapped to their Urdu equivalents before word_to_deva.
PASHTO_PRE = {
    "ټ": "ٹ", "ٹ": "ٹ", "ډ": "ڈ", "ڈ": "ڈ", "ړ": "ڑ", "ڑ": "ڑ",
    "ږ": "غ", "ځ": "ج", "څ": "چ", "ڼ": "ڻ", "ګ": "گ",
    "ې": "ے", "ۍ": "ی", "ښ": "خ", "ڄ": "ج",
}
PASHTO_DICT = {
    "سلام": "सलाम", "زه": "ज़", "ګل": "गुल", "یم": "यम",
    "پښتو": "पख़्तो", "زما": "ज़मा", "ژبه": "झ़बा", "ده": "दे",
    "او": "ओ", "پښتونخوا": "पख़्तूनख़्वा", "وطن": "वतन", "دی": "दी",
    "ستا": "स्ता", "د": "द", "مرستې": "मरस्ते", "لپاره": "लपारा",
    "دلته": "दलता", "پېښور": "पेशावर", "زړه": "ज़ड़ा",
}

def transliterate_pashto(text):
    """Pashto (Arabic script) -> Devanagari. Dictionary first, then Urdu letter rules."""
    import re as _re
    text = text.replace("ي", "ی")
    def repl(m):
        w = m.group(0)
        if w in PASHTO_DICT:
            return PASHTO_DICT[w]
        w2 = "".join(PASHTO_PRE.get(c, c) for c in w)
        return word_to_deva(w2)
    return _re.sub(r"[^\s۔،؟!.,;:]+", repl, text)

# --- Balochi -> Devanagari ---
BALOCHI_DICT = {
    "سلام": "सलाम", "من": "मन", "ماهنور": "माहनूर", "آں": "आं",
    "بلوچی": "बलोची", "منی": "मनी", "زبان": "ज़बान", "انت": "अंत",
    "بلوچستان": "बलोचिस्तान", "وطن": "वतन", "شمی": "शमी", "کمک": "कुमक",
    "ءِ": "ए", "واستا": "वास्ता", "اید": "ईद", "کوئٹہ": "क्वेटा",
    "دلی": "दिली",
}

def transliterate_balochi(text):
    """Balochi (Arabic script) -> Devanagari. Dictionary first, then Urdu letter rules."""
    import re as _re
    text = text.replace("ي", "ی")
    def repl(m):
        w = m.group(0)
        if w in BALOCHI_DICT:
            return BALOCHI_DICT[w]
        return word_to_deva(w)
    return _re.sub(r"[^\s۔،؟!.,;:]+", repl, text)

# --- Punjabi Shahmukhi -> Devanagari (female-voice fallback path) ---
PUNJABI_DEVA_DICT = {
    "السلام": "अस्सलाम", "علیکم": "अलैकुम", "میں": "मैं", "ہیر": "हीर",
    "ہاں": "हां", "پنجاب": "पंजाब", "میرا": "मेरा", "وطن": "वतन",
    "اے": "ऐ", "تے": "ते", "پنجابی": "पंजाबी", "میری": "मेरी",
    "زبان": "ज़बान", "تہاڈی": "तुहाडी", "مدد": "मदद", "کرن": "करन",
    "لئی": "लई", "ایتھے": "इथे", "تسیں": "तुसीं", "جو": "जो",
    "وی": "वी", "پچھنا": "पुछणा", "چاہو": "चाहो", "پچھ": "पुछ",
    "سکدے": "सकदे", "او": "ओ", "لاہور": "लाहौर", "دا": "दा",
    "دل": "दिल", "لوکاں": "लोकां", "دی": "दी", "مہمان": "महिमान",
    "نوازی": "निवाज़ी", "ساری": "सारी", "دنیا": "दुनिया", "وچ": "विच",
    "مشہور": "मशहूर",
}

def transliterate_punjabi_deva(text):
    """Punjabi Shahmukhi -> Devanagari (for Piper Hindi voices)."""
    import re as _re
    text = text.replace("ي", "ی")
    def repl(m):
        w = m.group(0)
        if w in PUNJABI_DEVA_DICT:
            return PUNJABI_DEVA_DICT[w]
        return word_to_deva(w)
    return _re.sub(r"[^\s۔،؟!.,;:]+", repl, text)
