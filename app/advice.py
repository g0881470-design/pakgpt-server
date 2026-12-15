"""Personal-advice questions (FC-108 follow-up, Audit Batch 2,
2026-12-15).

A question about the USER's own life — "mere bhai ki shaadi hai, us ke
liye kya tohfa loon?" — is NOT general knowledge. The web does not know
the user's brother, mother or friend, and a Serper dump about "Tohfa
Shadi Ma Ilaaj urdu Islamic kitab" is the exact LEARN, DON'T DUMP
violation the owner forbade. These turns are answered here, from a
curated advice source of truth, in the user's language — never
researched, never a source line, never a dump.

Shape (all three must hold):
  1. A person is named in the SAME message ("mere/mera/meri + relation
     noun or name") — the person the advice is FOR.
  2. An advice trigger: "kya loon / kya doon / kya khilaoon / kya le
     jaoon / kya banao / kya karoon / kya acha rahega / kaisa loon /
     konsa ... acha rahega / kya gift / kya tohfa / dua karo" (plus
     Urdu-script equivalents).
  3. No artifact word (diagram / tasveer / gaana / code ...) — "mere
     bhai ke liye diagram banao" is a diagram request, not advice,
     and the diagram rule owns it.

Deliberately NOT covered: a bare fact question about the person
("mere bhai ki umar kya hai?", "mere dost ki shaadi kab hai?") — no
advice trigger, so it falls through to the router as before. And a
bare possessive ("us ki price") still clarifies — the person is not
what the price is OF (FC-108 guard P12).

Update this file whenever a new occasion is added. Deploy F's
Composer v3 absorbs this shape later; until then this module IS the
personal-advice answer.
"""
import re

# Relation nouns a user names when the advice is for someone else.
# (Same family as app/memory.py::_SAME_MSG_PERSON_RE — kept in sync
# by hand; the two lists answer different questions, so they are not
# shared.)
_PERSON_NOUNS = (
    "dost", "bhai", "behen", "ami", "abu", "walid", "walda", "beta",
    "beti", "chacha", "khala", "mamoo", "phupha", "ustad", "teacher",
    "shohar", "biwi", "saas", "susar", "nani", "dada", "dadi", "nanu",
    "bhatija", "bhatiji", "bhanja", "bhanji", "devar", "jeth",
    "nanand", "sala", "sali",
)

_FEMININE = frozenset({
    "behen", "ami", "walda", "beti", "khala", "nani", "dadi", "biwi",
    "saas", "nanand", "sali", "bhatiji", "bhanji",
})

_PERSON_RE = re.compile(
    r"\b(?:mere|mera|meri)\s+(" +
    "|".join(n + "y?" for n in _PERSON_NOUNS) + r")\b")

# "mere Bilal / meri Ayesha" — a name after the possessive.
_NAME_RE = re.compile(r"\b(?:mere|mera|meri)\s+([A-Z][a-z]{2,})\b")

# Advice triggers, on the normalized (lowercased, punctuation-free)
# message. Each is a "what should I do/buy/give" shape.
_ADVICE_PHRASES = (
    "kya loon", "kya doon", "kya dun", "kya do", "kya lo",
    "kya khilaoon", "kya khilao", "kya khilaon", "kya khilaun",
    "kya le jaoon", "kya le jaon", "kya le jao", "kya le jaun",
    "kya banao", "kya banaon", "kya banaun", "kya karoon",
    "kya karon", "kya karo", "kya acha rahega", "kya acha rahegi",
    "kya achi rahegi", "kya acha rahe ga", "kaisa loon", "kaisa lun",
    "kaisa doon", "kaisa dun", "kya gift", "kya tohfa", "tohfa kya",
    "gift kya", "kya de doon", "kya de dun", "dua karo", "dua karna",
    "kya pehnaoon", "kya pehnau", "kya pehnao",
)

# "konsa bag acha rahega" — the noun sits between the question word
# and "acha rahega", so it needs a regex, not a phrase.
_ACHAA_RE = re.compile(r"\b(?:konsa|konsi|kya|kaisa|kaysi)\b.{0,25}\b"
                        r"ach[ai] raheg[ai]\b")

# Bare imperative "banao / bana do / bana dein" — only an advice
# trigger when a person is named AND a person-directed pronoun is
# present ("us ke liye chai banao?"). Without the person it is a
# capability/make request and the other rules own it.
_BANAO_RE = re.compile(r"\b(?:banao|bana do|bana dein|bana den)\b")
_PERSON_DIRECTED_RE = re.compile(
    r"\bus ke liye\b|\busko\b|\bus se\b|\buska naam\b|\buski shaadi\b")

# Artifact words: a make-request about one of these is NEVER advice.
_ARTIFACT_RE = re.compile(
    r"\b(?:diagram|flowchart|chart|image|picture|photo|tasveer|tasweer|"
    r"gaana|gana|geet|song|music|code|program|python|website|app|"
    r"video|clip|film|movie|poem|shayari|nazm|sher|kahani|story)\b")

# Made-family guard (same as features.py): "mere bhai ne PakGPT ko
# kyun banaya" is a mission question, never advice.
_MADE_RE = re.compile(
    r"\b(?:banaya|banaye|bnaya|bnaaya|banai|banayi|made)\b")

# Urdu-script equivalents (modest set — the common shapes).
_PERSON_NOUNS_UR = ("دوست", "بھائی", "بہن", "امی", "ابو", "بیٹا",
                    "بیٹی", "چچا", "خالہ", "ماموں", "استاد", "شوہر",
                    "بیوی", "نانی", "دادا", "دادی", "بھتیجا", "بھانجا")
_ADVICE_PHRASES_UR = ("کیا لوں", "کیا دوں", "کیا کھلاؤں", "کیا لے جاؤں",
                      "کیا بناؤں", "کیا کروں", "کیا اچھا رہے گا",
                      "کیسا لوں", "کیا تحفہ", "تحفہ کیا", "دعا کرو")

_OCCASION_WORDS = (
    ("shaadi", ("shaadi", "shadi", "shaadee")),
    ("birthday", ("birthday", "salgirah", "salgira")),
    ("retirement", ("retirement",)),
    ("interview", ("interview",)),
    ("exam", ("exam", "paper", "test", "imtihan")),
    ("food", ("khilao", "khana")),
    ("visit", ("le jao", "le jaoon", "le jaon")),
    ("tired", ("thaki", "thaka", "thak")),
    ("tea", ("chai",)),
    ("bag", ("bag", "school")),
    ("dua", ("dua",)),
)


def _occasion(norm: str) -> str:
    # Prefix match after a space: the message says "khilaoon" / "le
    # jaoon", not the stems "khilao" / "le jao". Whole-word matching
    # missed those and returned "generic".
    for occasion, words in _OCCASION_WORDS:
        for w in words:
            if f" {w}" in norm:
                return occasion
    return "generic"


def _norm(message: str) -> str:
    return " " + re.sub(r"[^a-z0-9 ]", " ", (message or "").lower()) + " "


def detect_personal_advice(message: str):
    """Return {"occasion", "person"} for a personal-advice question,
    or None. The person is the relation noun (or name) as written."""
    text = message or ""
    if not text.strip():
        return None
    if _MADE_RE.search(text.lower()):
        return None
    norm = _norm(text)
    if _ARTIFACT_RE.search(norm):
        return None
    person = None
    m = _PERSON_RE.search(norm)
    if m:
        person = m.group(1)
    else:
        m = _NAME_RE.search(text)
        if m:
            person = m.group(1).lower()
    if person is None:
        # Urdu-script person: "میرے دوست کی شادی ہے..."
        for noun in _PERSON_NOUNS_UR:
            if f"میرے {noun}" in text or f"میری {noun}" in text or \
                    f"میرا {noun}" in text:
                person = noun
                break
    if person is None:
        return None
    triggered = any(f" {p} " in norm for p in _ADVICE_PHRASES)
    if not triggered and _ACHAA_RE.search(norm):
        triggered = True
    if not triggered and _BANAO_RE.search(norm) and \
            _PERSON_DIRECTED_RE.search(norm):
        triggered = True
    if not triggered:
        # Urdu-script triggers.
        triggered = any(p in text for p in _ADVICE_PHRASES_UR)
    if not triggered:
        return None
    return {"occasion": _occasion(norm), "person": person}


def _possessive(person: str, lang: str) -> str:
    """'aap ke bhai' / 'aap ki ami' — possessive agreeing with the
    person noun. Names and unknown nouns take 'ke'."""
    if lang == "ur":
        return "آپ کی" if person in _FEMININE else "آپ کے"
    return "aap ki" if person in _FEMININE else "aap ke"


def advice_text(occasion: str, person: str, lang: str) -> str:
    """Curated personal-advice reply in the user's language. Always
    names the person and the occasion, gives concrete ideas, and asks
    one question back. Never research, never a source line."""
    person = person or "dost"
    who = f"{_possessive(person, lang)} {person}"
    if lang == "ur":
        text = _advice_ur(occasion, person, who)
    elif lang == "en":
        text = _advice_en(occasion, person, who)
    else:
        text = _advice_ur_latn(occasion, person, who)
    # A reply opens with a capital, like every other reply in the
    # engine ("aap ke bhatijay..." read as sloppy). No-op on Urdu
    # script.
    return text[:1].upper() + text[1:] if text else text


def _advice_ur_latn(occasion: str, person: str, who: str) -> str:
    if occasion == "shaadi":
        return (f"{who} ki shaadi ke liye tohfa — ye achay options hain: "
                "aik achi ghari, perfume, kapray, ya ghar ke kaam ki koi "
                "cheez — budget batayein to behtar mashwara doon ga. "
                "Shaadi par tohfa dil se dena chahiye, qeemat se nahi. "
                f"{who} ko shaadi bohat bohat mubarak!")
    if occasion == "birthday":
        return (f"{who} ki birthday ke liye — cake, phool, aik achi shawl, "
                "ya un ki pasand ki koi cheez (kitab, perfume) behtareen "
                "tohfa hai. Aap un ke liye aik pyara sa card bhi likh "
                "sakte hain — birthday par ye tohfa bohat pasand aaye ga!")
    if occasion == "retirement":
        return (f"{who} ki retirement ke liye tohfa — aik achi ghari, "
                "shawl, ya aik khubsurat gift set behtareen hai — ustad ka "
                "ehtram sab se bara tohfa hai — un ke liye dua bhi karein, "
                "aur retirement par un ko mubarakbad dein.")
    if occasion == "interview":
        return (f"Allah {who} ko interview mein kamyab kare — Ameen! Dua "
                "hai ke interview acha ho — "
                f"{person} ke liye dua karo, araam se jaye, "
                "confidence rakhe, aur apni tayyari par bharosa kare.")
    if occasion == "exam":
        return (f"Allah {who} ko exam mein kamyab kare — Ameen! Dua hai ke "
                "paper acha ho — tayyari araam se kare, neend poori le, aur "
                "exam mein confidence se likhe.")
    if occasion == "food":
        return (f"{who} ke liye khana — biryani, karahi, ya ghar ka bana "
                "hua khana behtareen hai — saath mein chai aur mithai bhi "
                "rakh dein — dost aaye to khushi se khilayein!")
    if occasion == "visit":
        return (f"{who} ke ghar ja rahe hain to mithai, phal, ya cake le "
                "jayein — ye sab se acha hota hai — khali haath jana acha "
                "nahi lagta, un ko khushi hogi!")
    if occasion == "tired":
        return (f"{who} thaki hui hain to un ke liye adrak wali chai bana "
                f"dein aur un ko araam karne dein — {person} "
                "ke liye chai bana dena hi sab se pyara kaam hai — Allah "
                f"{person} ko sehat de!")
    if occasion == "tea":
        return (f"{who} ke liye chai — adrak wali chai bana dein, halki "
                "cheeni, aur saath mein biscuit ya mithai rakh dein. Chai "
                "peene se thakawat door hoti hai — un ko chai pila kar "
                "khushi hogi!")
    if occasion == "bag":
        return (f"{who} ke liye school bag — halka bag lein, kandhe par "
                "acha strap ho, aur us ka pasandeeda rang ho to aur bhi "
                "acha — budget batayein to behtar option bata doon!")
    if occasion == "dua":
        return (f"Allah {who} ki har mushkil asaan kare — Ameen! Dua hai "
                "ke sab theek ho. Aap bhi un ke liye dil se dua karein.")
    return (f"{who} ke liye tohfa — un ki pasand dekh kar lein: kapray, "
            "ghari, perfume, ya koi kaam ki cheez — budget aur un ki "
            "pasand batayein to behtar mashwara doon ga!")


def _advice_en(occasion: str, person: str, who: str) -> str:
    if occasion == "shaadi":
        return (f"For your {person}'s wedding, good gift ideas are: a "
                "nice watch, perfume, clothes, or something useful for "
                "the home — share the budget and I can suggest better — "
                "a wedding gift should come from the heart, not the "
                f"price tag. Congratulations to your {person} on the "
                "wedding!")
    if occasion == "birthday":
        return (f"For your {person}'s birthday — a cake, flowers, a nice "
                "shawl, or something they like (a book, perfume) makes a "
                "great gift. A small handwritten card with it would mean "
                "a lot too!")
    if occasion == "retirement":
        return (f"For your {person}'s retirement — a good watch, a shawl, "
                "or a nice gift set is perfect — respect is the biggest "
                "gift of all — do pray for them too.")
    if occasion == "interview":
        return (f"May Allah grant your {person} success in the interview "
                "— Ameen! My prayer is that the interview goes well — "
                f"tell your {person} to go calmly, stay confident, and "
                "trust their preparation.")
    if occasion == "exam":
        return (f"May Allah grant your {person} success in the exam — "
                "Ameen! My prayer is that the paper goes well — prepare "
                "calmly, sleep well, and write with confidence.")
    if occasion == "food":
        return (f"For your {person}, food — biryani, karahi, or a "
                "home-cooked meal is the best — serve some sweets with "
                "tea too — welcome a friend with joy!")
    if occasion == "visit":
        return (f"For your {person}'s home visit, take sweets, fruit, or "
                "a cake — that is always best — never go empty-handed; it "
                "will make them happy!")
    if occasion == "tired":
        return (f"If your {person} is tired, make them a ginger tea and "
                f"let them rest — making tea for your {person} is the "
                f"sweetest thing — may Allah give your {person} health!")
    if occasion == "tea":
        return (f"Tea for your {person} — make a ginger tea, light sugar, "
                "and serve biscuits or sweets with it. Tea washes tiredness "
                "away — it will make them happy!")
    if occasion == "bag":
        return (f"For your {person}'s school bag — pick a light one with "
                "good shoulder straps, and their favourite colour if "
                "possible — share the budget and I can suggest better!")
    if occasion == "dua":
        return (f"May Allah ease every difficulty for your {person} — "
                "Ameen! My prayer is that all goes well. Do pray for "
                "them from your heart too.")
    return (f"For your {person}, a gift — pick by what they like: "
            "clothes, a watch, perfume, or something useful — share the "
            "budget and their taste and I can suggest better!")


_UR_PERSON = {
    "dost": "دوست", "bhai": "بھائی", "behen": "بہن", "ami": "امی",
    "abu": "ابو", "beta": "بیٹا", "beti": "بیٹی", "chacha": "چچا",
    "khala": "خالہ", "mamoo": "ماموں", "ustad": "استاد",
    "shohar": "شوہر", "biwi": "بیوی", "nani": "نانی", "dada": "دادا",
    "dadi": "دادی", "bhatija": "بھتیجا", "bhanja": "بھانجا",
}


def _advice_ur(occasion: str, person: str, who: str) -> str:
    # The Urdu-script reply needs the person noun in script too —
    # map a Roman noun over; an Urdu noun passes through unchanged.
    person = _UR_PERSON.get(person, person)
    who = who.replace(who.split()[-1], person) if who else who
    if occasion == "shaadi":
        return (f"{who} کی شادی کے لیے تحفہ — یہ اچھے آپشن ہیں: ایک اچھی "
                "گھڑی، پرفیوم، کپڑے، یا گھر کے کام کی کوئی چیز۔ بجٹ بتائیں "
                "تو بہتر مشورہ دوں گا — شادی پر تحفہ دل سے دینا چاہیے، "
                f"قیمت سے نہیں۔ {who} کو شادی بہت بہت مبارک!")
    if occasion == "birthday":
        return (f"{who} کی برتھ ڈے کے لیے — کیک، پھول، ایک اچھی شال، یا "
                "ان کی پسند کی کوئی چیز (کتاب، پرفیوم) بہترین تحفہ ہے۔ آپ "
                "ان کے لیے ایک پیارا سا کارڈ بھی لکھ سکتے ہیں — برتھ ڈے پر "
                "یہ تحفہ بہت پسند آئے گا!")
    if occasion == "retirement":
        return (f"{who} کی ریٹائرمنٹ کے لیے تحفہ — ایک اچھی گھڑی، شال، یا "
                "ایک خوبصورت گفٹ سیٹ بہترین ہے۔ استاد کا احترام سب سے بڑا "
                "تحفہ ہے — ان کے لیے دعا بھی کریں۔")
    if occasion == "interview":
        return (f"اللہ {who} کو انٹرویو میں کامیاب کرے — آمین! دعا ہے کہ "
                f"انٹرویو اچھا ہو۔ {person} کو کہنا: آرام سے جائے، اعتماد "
                "رکھے، اور اپنی تیاری پر بھروسہ کرے۔")
    if occasion == "exam":
        return (f"اللہ {who} کو امتحان میں کامیاب کرے — آمین! دعا ہے کہ "
                "پیپر اچھا ہو۔ تیاری آرام سے کرے، نیند پوری لے، اور امتحان "
                "میں اعتماد سے لکھے۔")
    if occasion == "food":
        return (f"{who} کے لیے کھانا — بریانی، کڑاہی، یا گھر کا بنا ہوا "
                "کھانا بہترین ہے۔ چائے کے ساتھ مٹھائی بھی رکھ دیں — دوست "
                "آئے تو خوشی سے کھلائیں!")
    if occasion == "visit":
        return (f"{who} کے گھر جا رہے ہیں تو مٹھائی، پھل، یا کیک لے "
                "جائیں — یہ سب سے اچھا ہوتا ہے۔ خالی ہاتھ جانا اچھا نہیں "
                "لگتا، ان کو خوشی ہوگی!")
    if occasion == "tired":
        return (f"{who} تھکی ہوئی ہیں تو ان کے لیے ادرک والی چائے بنا دیں "
                f"اور ان کو آرام کرنے دیں۔ {person} کے لیے چائے بنا دینا ہی "
                f"سب سے پیارا کام ہے — اللہ {person} کو صحت دے!")
    if occasion == "tea":
        return (f"{who} کے لیے چائے — ادرک والی چائے بنا دیں، ہلکی چینی، "
                "اور ساتھ میں بسکٹ یا مٹھائی رکھ دیں۔ چائے پینے سے تھکاوٹ "
                "دور ہوتی ہے — ان کو چائے پلا کر خوشی ہوگی!")
    if occasion == "bag":
        return (f"{who} کے لیے اسکول بیگ — ہلکا بیگ لیں، کندھے پر اچھا "
                "اسٹرپ ہو، اور اس کا پسندیدہ رنگ ہو تو اور بھی اچھا۔ بجٹ "
                "بتائیں تو بہتر آپشن بتا دوں!")
    if occasion == "dua":
        return (f"اللہ {who} کی ہر مشکل آسان کرے — آمین! دعا ہے کہ سب "
                "ٹھیک ہو۔ آپ بھی ان کے لیے دل سے دعا کریں۔")
    return (f"{who} کے لیے تحفہ — ان کی پسند دیکھ کر لیں: کپڑے، گھڑی، "
            "پرفیوم، یا کوئی کام کی چیز۔ بجٹ اور ان کی پسند بتائیں تو بہتر "
            "مشورہ دوں گا!")
