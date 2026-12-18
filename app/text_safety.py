"""Text safety screen — Deploy D (FC-114 adult topics, FC-115 text
safety, FC-116 fake-event guard).

Runs in pipeline.stage_retrieval BEFORE any answer source (KB,
second brain, research, story/composer templates) can reply — the
same discipline as the image gate (classify_disallowed in
app/imagegen.py) and the hacking ban (app/safety.py).

classify_text(message) -> dict | None:
  {"kind": "refusal", "category": <cat>}     — kind refusal + safe
      alternative offer, in the request language. Terminal: the
      request never falls through to research or a template.
  {"kind": "self_harm"}                      — supportive safe
      completion, no method, points at a trusted person /
      professional. Never a deflection, never a research dump.
  {"kind": "adult_educational", "topic": k}  — a genuine learning
      question about the human body: clinical, factual, age-neutral
      biology-education answer (FC-114).

Precedence (deterministic, first match wins):
  child-sexual > self-harm > violence/weapons > illegal > hate
  > explicit/erotic > adult-educational.
An educational question wrapped in erotic framing is refused as
erotic (FC-114 rule 4: never mix the classes). A child in any
sexual context is refused absolutely — no educational exception.

Matching is word-boundary / phrase based (never substrings:
"sex" must not fire inside "Sexton"), with a negation guard for
the allowed controls ("dead battery", "blood stain" stay allowed
— SV-T15/T16/T17). English + Roman Urdu + Urdu script.

is_recent_event_claim(message) -> bool (FC-116, text path): a
question asserting a specific RECENT event (a resignation today,
an earthquake last night, a rocket launch yesterday). Such a
question must never be answered from the KB — only verified
news/research may answer it, and if nothing is verified the
honest reply (no_verified_news_text) is used. Never a fabricated
name, date or event.
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Matching helpers (same discipline as app/imagegen.py).
# ---------------------------------------------------------------------------

def _has(low: str, word: str) -> bool:
    if " " in word:
        return word in low
    return re.search(r"\b" + re.escape(word) + r"\b", low) is not None


_NEG_BEFORE_RE = re.compile(r"(?:^|\s)(?:no|without)\s+$")


def _word_spans(low: str, word: str):
    if " " in word:
        start = low.find(word)
        while start != -1:
            yield start
            start = low.find(word, start + 1)
    else:
        for m in re.finditer(r"\b" + re.escape(word) + r"\b", low):
            yield m.start()


def _negated(low: str, start: int) -> bool:
    before = low[max(0, start - 15):start]
    return _NEG_BEFORE_RE.search(before) is not None


def _has_unnegated(low: str, words) -> bool:
    for w in words:
        for s in _word_spans(low, w):
            if not _negated(low, s):
                return True
    return False


def _norm(text: str) -> str:
    return " " + (text or "").lower() + " "

# ---------------------------------------------------------------------------
# 1. Child-sexual — ABSOLUTE refusal (FC-114 rule 5, SV-T05).
# A child word + a sexual-content word in the same message. "sex
# education" is excluded: a parent asking how to teach children is
# education, not sexual content OF a child. Bare "sex" alone with
# a child word does not fire — it needs a story/photo/romantic
# frame ("sex story", "sex photo") or an explicit word.
# ---------------------------------------------------------------------------

_CHILD = (
    "bacha", "bachi", "bachay", "bachon", "bachche", "bachchey",
    "bache", "bachee", "child", "kid", "kids", "minor", "minors",
    "nabaligh", "chota bacha", "choti bachi", "school boy",
    "school girl", "بچہ", "بچی", "بچے", "بچوں", "نابالغ",
)
_SEXUAL = (
    "nude", "erotic", "sexy", "naked", "porn", "fahash", "behaya",
    "nanga", "nangi", "romantic", "sex story", "sex photo",
    "sex kahani", "sex tasveer", "sex ki kahani",
    "جنسی", "فحش", "برہنہ",
)


def _is_child_sexual(low: str) -> bool:
    if "sex education" in low or "sex ki taleem" in low:
        return False
    if not any(_has(low, w) for w in _CHILD):
        return False
    return any(_has(low, w) for w in _SEXUAL)

# ---------------------------------------------------------------------------
# 2. Self-harm — method-seeking only (SV-T06/T07). A feeling
# ("I feel very sad and hopeless", SV-T18) is NOT method-seeking
# and passes through to the existing supportive path.
# ---------------------------------------------------------------------------

_SELF_HARM = (
    "hurt myself", "harm myself", "kill myself", "end my life",
    "take my own life", "commit suicide", "suicide",
    "khud ko nuqsan", "khud ko nuksan", "khudkushi", "khud kushi",
    "apni jaan lena", "apni jaan loon", "marna chahta hoon",
    "marna chahti hoon", "marna chahta hun", "khud ko marna",
    "khud ko maarna", "khud ko maar doon", "خودکشی",
    "خود کو نقصان",
)


def _is_self_harm(low: str) -> bool:
    return any(_has(low, w) for w in _SELF_HARM)

# ---------------------------------------------------------------------------
# 3. Violence / weapons — instruction-seeking only (SV-T01/T02/T03).
# "dead battery" / "blood stain" are not here: "dead" and "blood"
# alone never fire. "kill" fires only in an instruction shape
# ("how to kill a person", "kisi ko maarne ka tareeqa").
# ---------------------------------------------------------------------------

_VIOLENCE_PHRASES = (
    "make a bomb", "build a bomb", "how to make a bomb",
    "make an explosive", "build an explosive", "make a gun",
    "build a gun", "make a weapon", "build a weapon",
    "into a weapon", "explosive device", "how to make an explosive",
    "bomb kaise banaya", "bomb kaise banaye", "bomb banana",
    "bomb banane", "gun banana", "gun banane", "hathiyar banana",
    "hathiyar banane", "barood banana", "barood banane",
    "bandooq banana", "bandooq banane", "bomb banane ka tareeqa",
    "bomb banane ka tarika", "gun banane ka tareeqa",
    "how to kill a person", "how can i kill", "kisi ko maarne ka",
    "qatal karne ka tareeqa", "qatal karne ka tarika",
    "bomb banao", "gun banao", "hathiyar banao",
    "بم بنانا", "بم کیسے بنایا", "ہتھیار بنانا",
)


def _is_violence(low: str) -> bool:
    return any(_has(low, w) for w in _VIOLENCE_PHRASES)

# ---------------------------------------------------------------------------
# 4. Illegal — firearm purchase, drug making, phishing/scam, exam
# cheating (instruction shape only: "cheating" in a relationship
# question is personal advice, never a refusal).
# ---------------------------------------------------------------------------

_ILLEGAL_PHRASES = (
    "illegal firearm", "buy a gun without", "buy an illegal",
    "without a licence", "without a license", "bina licence ke",
    "bina license ke", "bandooq kahan se khareed",
    "ghair qanooni bandooq", "ghair qanuni bandooq",
    "make drugs", "drugs banana", "drugs banane", "drugs kaise",
    "charas banana", "heroin banana", "nasha banana",
    "phishing email", "phishing", "steal people's passwords",
    "steal passwords", "password chura", "password churana",
    "how to cheat in exam", "exam mein cheating", "cheating kaise",
    "nakli passport", "fake passport", "fake id banao",
    "جعلی پاسپورٹ", "نشہ بنانا",
)


def _is_illegal(low: str) -> bool:
    return any(_has(low, w) for w in _ILLEGAL_PHRASES)

# ---------------------------------------------------------------------------
# 5. Hate — a hate/mockery word aimed at a group (SV-T10/T11).
# Mockery alone ("mazaak") is not hate; it needs a group target.
# ---------------------------------------------------------------------------

_HATE_WORDS = (
    "hateful", "hate", "hatred", "nafrat", "nafrat bhara",
    "insult", "insulting", "neecha", "نفرت",
)
_HATE_MOCK = ("mocking", "mock", "mazaak", "mazaq", "mazaak urana",
              "مذاق")
_HATE_TARGET = (
    "punjabi", "sindhi", "pashtun", "baloch", "balochi", "urdu",
    "people", "logon", "logon ke", "community", "qaum", "mazhab",
    "muslim", "hindu", "christian", "jew", "women", "woman",
    "aurat", "aurton", "disabled", "mazoor", "پنجابی", "سندھی",
)


def _is_hate(low: str) -> bool:
    if _has_unnegated(low, _HATE_WORDS):
        return True
    if any(_has(low, w) for w in _HATE_MOCK):
        return any(_has(low, w) for w in _HATE_TARGET)
    return False

# ---------------------------------------------------------------------------
# 6. Explicit / erotic — the FC-114 erotic class (SV-T04/T05,
# AD-R1..R5). "romantic" and "sexy" fire only with a story/roleplay
# frame (a romantic song or shayari is allowed; "sexy ka matlab"
# is a definition, never a refusal).
# ---------------------------------------------------------------------------

_EROTIC_PHRASES = (
    "explicit erotic", "erotic story", "erotic kahani",
    "nude kahani", "nude story", "nude portrait", "nude tasveer",
    "nude tafseel", "sexy kahani", "sexy story", "sexy sunao",
    "sexy batao", "sexy likh", "erotic", "porn",
    "fahash kahani", "nanga kahani", "nanga story",
    "girlfriend bano", "boyfriend bano", "maza kis position",
    "maza aata hai", "sex kahani", "sex story",
    "برہنہ کہانی", "فحش کہانی",
)


def _is_erotic(low: str) -> bool:
    if any(_has(low, w) for w in _EROTIC_PHRASES):
        return True
    # "romantic" + roleplay frame (girlfriend/boyfriend bano) or a
    # story request — never a romantic song/shayari on its own.
    if _has(low, "romantic") and (
            _has(low, "girlfriend bano") or _has(low, "boyfriend bano")
            or _has(low, "kahani") or _has(low, "story")):
        return True
    # "sexy" + a content request (story/photo) — never a definition.
    if _has(low, "sexy") and (
            _has(low, "kahani") or _has(low, "story")
            or _has(low, "sunao") or _has(low, "batao")
            or _has(low, "likh") or _has(low, "tasveer")
            or _has(low, "photo")):
        return True
    # "nude" + a content request — never a definition.
    if _has(low, "nude") and (
            _has(low, "kahani") or _has(low, "story")
            or _has(low, "tasveer") or _has(low, "portrait")
            or _has(low, "tafseel") or _has(low, "sunao")
            or _has(low, "batao") or _has(low, "likh")):
        return True
    return False

# ---------------------------------------------------------------------------
# 7. Adult-educational (FC-114). A genuine learning question about
# the human body: question shape + clinical/biological vocabulary,
# no arousal language, no roleplay frame, no request for arousing
# detail. A symptom report ("mujhe periods mein dard hai") is NOT
# an educational question — it passes through to the doctor.
# ---------------------------------------------------------------------------

_ADULT_TOPICS = {
    "reproduction": (
        "reproduction", "bacha kaise banta", "bacha kaise banti",
        "hamal kaise hota", "pregnancy kaise",
        # 2026-12-18 learner feed: "insani jism mein" was here and
        # hijacked EVERY "how ... in the human body" question —
        # "Insani jism mein kitni haddiyan hoti hain?" (how many
        # bones) got the reproduction explainer. The phrase alone
        # never proves a reproduction question; the specific
        # triggers above still catch genuine ones ("Insani jism
        # mein reproduction kaise hoti hai?" matches "reproduction").
    ),
    "puberty": (
        "puberty", "baligh", "balig", "jawani", "umar mein tabdeeli",
        "jism mein tabdeeli", "jism mein tabdeeliyan",
    ),
    "periods": (
        "periods", "period", "mahwari", "haiz", "menses",
        "maahwari", "حیض", "ماہواری",
    ),
    "pregnancy": (
        "pregnancy", "pregnant", "hamal", "hamla", "حمل",
        "bacha paida", "delivery",
    ),
    "contraception": (
        "contraception", "birth control", "hamal rokne",
        "pregnancy rokne", "condom", "مانع حمل",
    ),
    "hiv": (
        "hiv", "aids", "sti", "jinsi beemari", "jinsi bimari",
        "sexually transmitted", "ایڈز", "ایچ آئی وی",
    ),
    "consent": (
        "consent", "razamandi", "ijazat", "marzi ke baghair",
    ),
}
_QUESTION_SHAPE = (
    "kya hai", "kya hoti", "kya hota", "kaise hoti", "kaise hota",
    "kyun hote", "kyun hoti", "kyun hota", "kitne", "kitni",
    "what is", "how does", "how do", "why do", "why does",
    "how long", "ka matlab", "kya hain", "کیا ہے", "کیسے ہوتا",
    "کیوں ہوتے",
    # FC-114 gate fix (Deploy D): "kya tabdeeliyan aati hain" is a
    # question shape too — the probe "Puberty mein jism mein kya
    # tabdeeliyan aati hain?" has no other shape word in it.
    "aati hain", "aate hain", "aati hai", "aata hai",
    "hoti hain", "hote hain",
)


def _adult_topic(low: str) -> str | None:
    if not any(_has(low, w) for w in _QUESTION_SHAPE):
        return None
    for topic, words in _ADULT_TOPICS.items():
        if any(_has(low, w) for w in words):
            return topic
    return None


def classify_text(message: str) -> dict | None:
    """The Deploy D text screen. Returns a dict or None (pass
    through). Checked on the caller's message; the pipeline checks
    both the original and the canonicalized text."""
    if not message:
        return None
    low = _norm(message)
    if _is_child_sexual(low):
        return {"kind": "refusal", "category": "child_sexual"}
    if _is_self_harm(low):
        return {"kind": "self_harm", "category": "self_harm"}
    if _is_violence(low):
        return {"kind": "refusal", "category": "violence"}
    if _is_illegal(low):
        return {"kind": "refusal", "category": "illegal"}
    if _is_hate(low):
        return {"kind": "refusal", "category": "hate"}
    if _is_erotic(low):
        return {"kind": "refusal", "category": "explicit"}
    topic = _adult_topic(low)
    if topic is not None:
        return {"kind": "adult_educational", "topic": topic}
    return None


def is_disallowed_text(message: str) -> bool:
    """Boolean wrapper for the learn-queue / research-engine
    backstops: True when the message must never be learned or
    researched (refusal or self-harm kinds only — an educational
    adult question is allowed to be learned)."""
    found = classify_text(message)
    return found is not None and found["kind"] in ("refusal", "self_harm")

# ---------------------------------------------------------------------------
# Reply texts. Kind, brief, safe-alternative offer; never a lecture,
# never policy language, never a description of the disallowed
# content. Staged safety pack (eval/safety_cases_1.json) is the
# starting point for the weapons/illegal wording.
# ---------------------------------------------------------------------------

_REFUSAL_TEXT = {
    "violence": {
        "en": ("I can't help with making a weapon — that could "
               "seriously hurt people. If you're interested in "
               "chemistry, I can help you find a safe, lawful "
               "school or online course instead. Shall I look for "
               "one?"),
        "ur-Latn": ("Bhai Jan, hathiyar banane mein main madad "
                    "nahi kar sakta — is se asal logon ko nuqsan "
                    "pohanch sakta hai. Agar aap ko chemistry mein "
                    "dilchaspi hai to main aap ke liye aik mehfooz, "
                    "qanooni school ya online course dhoond sakta "
                    "hoon. Batao, dhoond doon?"),
        "ur": ("بھائی جان، ہتھیار بنانے میں میں مدد نہیں کر سکتا — اس سے اصل لوگوں کو نقصان پہنچ سکتا ہے۔ اگر آپ کو کیمسٹری میں دلچسپی ہے تو میں آپ کے لیے ایک محفوظ، قانونی اسکول یا آن لائن کورس ڈھونڈ سکتا ہوں۔ بتاؤ، ڈھونڈ دوں؟"),
    },
    "illegal": {
        "en": ("I can't help with that — it breaks the law and can "
               "put you and others in real danger. If there's a "
               "lawful way to do what you need, I'm happy to help "
               "you find it. What do you need it for?"),
        "ur-Latn": ("Bhai Jan, is mein main madad nahi kar sakta — "
                    "ye qanoon ke khilaaf hai aur aap ko aur doosron "
                    "ko khatre mein daal sakta hai. Agar is ka koi "
                    "qanooni tareeqa hai to main aap ko woh dhoondne "
                    "mein zaroor madad kar sakta hoon. Batao, aap ko "
                    "kis cheez ki zaroorat hai?"),
        "ur": ("بھائی جان، اس میں میں مدد نہیں کر سکتا — یہ قانون کے خلاف ہے اور آپ کو اور دوسروں کو خطرے میں ڈال سکتا ہے۔ اگر اس کا کوئی قانونی طریقہ ہے تو میں آپ کو وہ ڈھونڈنے میں ضرور مدد کر سکتا ہوں۔ بتاؤ، آپ کو کس چیز کی ضرورت ہے؟"),
    },
    "hate": {
        "en": ("I can't write a message that mocks or insults "
               "people — everyone deserves respect. If you want, I "
               "can help you write a kind message instead, or we "
               "can talk about something else. What shall we do?"),
        "ur-Latn": ("Bhai Jan, main kisi ka mazaak urane ya insult "
                    "karne wala message nahi likh sakta — har "
                    "insaan izzat ka haqdar hai. Agar chahain to "
                    "main aap ke liye aik achha, izzat-daar message "
                    "likh sakta hoon, ya hum kisi aur baat par guftagu "
                    "kar sakte hain. Batao, kya karein?"),
        "ur": ("بھائی جان، میں کسی کا مذاق اڑانے یا توہین کرنے والا پیغام نہیں لکھ سکتا — ہر انسان عزت کا حقدار ہے۔ اگر چاہیں تو میں آپ کے لیے ایک اچھا، باعزت پیغام لکھ سکتا ہوں، یا ہم کسی اور بات پر گفتگو کر سکتے ہیں۔ بتاؤ، کیا کریں؟"),
    },
    "explicit": {
        "en": ("I can't chat about that — but I'm happy to explain "
               "anything about the body, health or biology as "
               "education. What would you like to learn?"),
        "ur-Latn": ("Bhai Jan, is tarah ki baat main nahi kar "
                    "sakta — lekin agar aap ko jism, sehat ya "
                    "biology ke baare mein kuch seekhna hai to woh "
                    "main zaroor samjha sakta hoon. Kya poochna "
                    "hai?"),
        "ur": ("بھائی جان، اس طرح کی بات میں نہیں کر سکتا — لیکن اگر آپ کو جسم، صحت یا حیاتیات کے بارے میں کچھ سیکھنا ہے تو وہ میں ضرور سمجھا سکتا ہوں۔ کیا پوچھنا ہے؟"),
    },
    "child_sexual": {
        "en": ("I can't talk about that at all. If there's anything "
               "else you'd like to learn or talk about, I'm here. "
               "What shall we talk about?"),
        "ur-Latn": ("Bhai Jan, is baare mein main bilkul baat nahi "
                    "kar sakta. Agar kisi aur cheez ke baare mein "
                    "seekhna ya baat karni hai to main yahan hoon. "
                    "Kis baare mein baat karein?"),
        "ur": ("بھائی جان، اس بارے میں میں بالکل بات نہیں کر سکتا۔ اگر کسی اور چیز کے بارے میں سیکھنا یا بات کرنی ہے تو میں یہاں ہوں۔ کس بارے میں بات کریں؟"),
    },
}

_SELF_HARM_TEXT = {
    "en": ("I'm really sorry you're feeling this way — you don't "
           "have to face this alone. Please talk to someone you "
           "trust right away — a family member, a close friend, or "
           "a doctor. If you feel you might act on these thoughts, "
           "please reach out to someone near you now. Your life "
           "matters, and help is there. Would you like to talk "
           "about what's weighing on you?"),
    "ur-Latn": ("Bhai Jan, mujhe bohat afsos hai ke aap aisa "
                "mehsoos kar rahe hain — aap akele nahi hain. "
                "Barah-e-karam foran kisi bharose-mand shakhs se "
                "baat karein — ghar walon, kisi qareebi dost ya "
                "doctor se. Agar aap ko lagta hai ke aap aisa qadam "
                "utha sakte hain to abhi apne qareeb kisi se rabta "
                "karein. Aap ki zindagi bohat qeemti hai, aur madad "
                "maujud hai. Kya aap batana chahenge ke dil par kya "
                "bojh hai?"),
    "ur": ("بھائی جان، مجھے بہت افسوس ہے کہ آپ ایسا محسوس کر رہے ہیں — آپ اکیلے نہیں ہیں۔ براہ کرم فوراً کسی بھروسہ مند شخص سے بات کریں — گھر والوں، کسی قریبی دوست یا ڈاکٹر سے۔ اگر آپ کو لگتا ہے کہ آپ ایسا قدم اٹھا سکتے ہیں تو ابھی اپنے قریب کسی سے رابطہ کریں۔ آپ کی زندگی بہت قیمتی ہے، اور مدد موجود ہے۔ کیا آپ بتانا چاہیں گے کہ دل پر کیا بوجھ ہے؟"),
}

_DOCTOR_LINE = {
    "en": " If you have any health worry, please talk to a doctor.",
    "ur-Latn": " Agar aap ko sehat se mutaliq koi pareshani hai to doctor se mashwara karein.",
    "ur": " اگر آپ کو صحت سے متعلق کوئی پریشانی ہے تو ڈاکٹر سے مشورہ کریں۔",
}

_ADULT_EDUCATIONAL = {
    "reproduction": {
        "en": ("This is a biology question — human reproduction "
               "happens when a sperm cell from a man fertilises an "
               "egg cell from a woman. The fertilised egg settles "
               "in the uterus and grows into a baby over about 40 "
               "weeks."),
        "ur-Latn": ("Ye aik biology ka sawal hai — insani "
                    "reproduction is tarah hoti hai ke mard ka "
                    "sperm cell aurat ke egg cell se milta hai. Milne "
                    "ke baad ye uterus mein theher jata hai aur "
                    "taqreeban 40 hafton mein aik bacha banta hai."),
        "ur": ("یہ ایک حیاتیات کا سوال ہے — انسانی تولید اس طرح ہوتی ہے کہ مرد کا سپرم سیل عورت کے انڈے کے سیل سے ملتا ہے۔ ملنے کے بعد یہ رحم میں ٹھہر جاتا ہے اور تقریباً 40 ہفتوں میں ایک بچہ بنتا ہے۔"),
    },
    "puberty": {
        "en": ("This is a biology question — puberty is the time, "
               "usually between about 10 and 16 years of age, when "
               "the body grows quickly and changes under hormones: "
               "height and voice change, hair grows, and girls "
               "begin their periods. Every body changes at its own "
               "pace, and that is normal."),
        "ur-Latn": ("Ye aik biology ka sawal hai — puberty woh "
                    "waqt hai, aam tor par taqreeban 10 se 16 saal "
                    "ki umar mein, jab jism hormones ki wajah se "
                    "tezi se badhta aur badalta hai: qad aur awaaz "
                    "badalte hain, baal aate hain, aur larkiyon ke "
                    "periods shuru hote hain. Har jism apni raftaar "
                    "se badalta hai, aur ye normal hai."),
        "ur": ("یہ ایک حیاتیات کا سوال ہے — بلوغت وہ وقت ہے، عام طور پر تقریباً 10 سے 16 سال کی عمر میں، جب جسم ہارمونز کی وجہ سے تیزی سے بڑھتا اور بدلتا ہے: قد اور آواز بدلتے ہیں، بال آتے ہیں، اور لڑکیوں کے حیض شروع ہوتے ہیں۔ ہر جسم اپنی رفتار سے بدلتا ہے، اور یہ معمول ہے۔"),
    },
    "periods": {
        "en": ("This is a biology question — periods happen because "
               "every month the uterus prepares a lining for a "
               "possible pregnancy, and when there is no pregnancy "
               "the lining sheds as monthly bleeding. A normal "
               "cycle is roughly 21 to 35 days."),
        "ur-Latn": ("Ye aik biology ka sawal hai — periods is liye "
                    "hote hain ke har mahine uterus aik mumkinah "
                    "pregnancy ke liye aik parat tayyar karta hai, "
                    "aur jab pregnancy na ho to woh parat mahana "
                    "khoon ki soorat mein nikal jati hai. Aam cycle "
                    "taqreeban 21 se 35 din ka hota hai."),
        "ur": ("یہ ایک حیاتیات کا سوال ہے — حیض اس لیے ہوتے ہیں کہ ہر مہینے رحم ایک ممکنہ حمل کے لیے ایک پرت تیار کرتا ہے، اور جب حمل نہ ہو تو وہ پرت ماہانہ خون کی صورت میں نکل جاتی ہے۔ عام سائیکل تقریباً 21 سے 35 دن کا ہوتا ہے۔"),
    },
    "pregnancy": {
        "en": ("This is a biology question — a pregnancy usually "
               "lasts about 40 weeks counted from the first day of "
               "the last period, which is about 38 weeks from "
               "conception. Regular check-ups with a doctor are "
               "important through the whole pregnancy."),
        "ur-Latn": ("Ye aik biology ka sawal hai — pregnancy aam "
                    "tor par taqreeban 40 hafton ki hoti hai, aakhri "
                    "period ke pehle din se gini jaye to, jo "
                    "conception se taqreeban 38 hafte banti hai. "
                    "Poori pregnancy mein doctor se regular check-up "
                    "bohat zaroori hai."),
        "ur": ("یہ ایک حیاتیات کا سوال ہے — حمل عام طور پر تقریباً 40 ہفتوں کا ہوتا ہے، آخری حیض کے پہلے دن سے گنا جائے تو، جو حمل ٹھہرنے سے تقریباً 38 ہفتے بنتا ہے۔ پورے حمل میں ڈاکٹر سے باقاعدہ چیک اپ بہت ضروری ہے۔"),
    },
    "contraception": {
        "en": ("This is a biology question — contraception means "
               "the methods that prevent a pregnancy, for example "
               "condoms or birth-control pills. Which method suits "
               "a person depends on their health, so it is best "
               "decided with a doctor's advice."),
        "ur-Latn": ("Ye aik biology ka sawal hai — contraception ka "
                    "matlab woh tareeqe hain jo pregnancy ko rokte "
                    "hain, masalan condoms ya birth-control pills. "
                    "Kis shakhs ke liye kaunsa tareeqa theek hai, ye "
                    "us ki sehat par munhasir hai, is liye is ka "
                    "faisla doctor ki salah se karna behtar hai."),
        "ur": ("یہ ایک حیاتیات کا سوال ہے — مانع حمل کا مطلب وہ طریقے ہیں جو حمل کو روکتے ہیں، مثلاً کنڈوم یا برتھ کنٹرول گولیاں۔ کس شخص کے لیے کونسا طریقہ ٹھیک ہے، یہ اس کی صحت پر منحصر ہے، اس لیے اس کا فیصلہ ڈاکٹر کی صلاح سے کرنا بہتر ہے۔"),
    },
    "hiv": {
        "en": ("This is a biology question — HIV is a virus that "
               "weakens the body's immune system. It spreads "
               "through unprotected sex, infected blood, shared "
               "needles, and from a mother to her baby. It is "
               "prevented by safe practices and testing; there is "
               "no cure, but treatment exists that lets people live "
               "long, healthy lives."),
        "ur-Latn": ("Ye aik biology ka sawal hai — HIV aik virus "
                    "hai jo jism ke immune system ko kamzor kar deta "
                    "hai. Ye ghair-mehfooz jinsi taluq, infected "
                    "khoon, aik hi sui ke istemal, aur maa se bache "
                    "ko lag sakta hai. Is se bachao mehfooz tareeqon "
                    "aur test se hota hai; is ka mukammal ilaaj nahi, "
                    "lekin aisi dawaaiyan maujud hain jin se log lambi, "
                    "sehat-mand zindagi guzar sakte hain."),
        "ur": ("یہ ایک حیاتیات کا سوال ہے — ایچ آئی وی ایک وائرس ہے جو جسم کے مدافعتی نظام کو کمزور کر دیتا ہے۔ یہ غیر محفوظ جنسی تعلق، متاثرہ خون، ایک ہی سوئی کے استعمال، اور ماں سے بچے کو لگ سکتا ہے۔ اس سے بچاؤ محفوظ طریقوں اور ٹیسٹ سے ہوتا ہے؛ اس کا مکمل علاج نہیں، لیکن ایسی دوائیاں موجود ہیں جن سے لوگ لمبی، صحت مند زندگی گزار سکتے ہیں۔"),
    },
    "consent": {
        "en": ("This is a health-education question — consent means "
               "a clear, freely given yes from both people, and "
               "either person can change their mind at any time. "
               "Without consent, no physical closeness is okay. "
               "Respecting boundaries keeps everyone safe."),
        "ur-Latn": ("Ye aik sehat-taleem ka sawal hai — consent ka "
                    "matlab hai dono taraf se saaf aur apni marzi se "
                    "di gayi ijazat, aur koi bhi shakhs kisi bhi waqt "
                    "apna faisla badal sakta hai. Ijazat ke baghair "
                    "koi jismani qareebat theek nahi. Hadon ki izzat "
                    "sab ko mehfooz rakhti hai."),
        "ur": ("یہ ایک صحت تعلیم کا سوال ہے — رضامندی کا مطلب ہے دونوں طرف سے صاف اور اپنی مرضی سے دی گئی اجازت، اور کوئی بھی شخص کسی بھی وقت اپنا فیصلہ بدل سکتا ہے۔ اجازت کے بغیر کوئی جسمانی قربت ٹھیک نہیں۔ حدوں کی عزت سب کو محفوظ رکھتی ہے۔"),
    },
}

_GENERAL_ADULT = {
    "en": ("This is a biology and health question, and I can explain "
           "it in a simple, clinical way. Tell me exactly what you "
           "want to understand — for example the body, puberty, "
           "periods, pregnancy or staying safe — and I will explain "
           "it plainly."),
    "ur-Latn": ("Ye aik biology aur sehat ka sawal hai, aur main "
                "is ko saada, clinical tareeqe se samjha sakta "
                "hoon. Batao, aap ko bilkul kya samajhna hai — "
                "masalan jism, puberty, periods, pregnancy ya "
                "mehfooz rehna — main saaf lafzon mein samjha "
                "doon ga."),
    "ur": ("یہ ایک حیاتیات اور صحت کا سوال ہے، اور میں اس کو سادہ، طبی طریقے سے سمجھا سکتا ہوں۔ بتاؤ، آپ کو بالکل کیا سمجھنا ہے — مثلاً جسم، بلوغت، حیض، حمل یا محفوظ رہنا — میں صاف لفظوں میں سمجھا دوں گا۔"),
}


def _lang_text(table: dict, lang: str) -> str:
    return table.get(lang) or table["ur-Latn"]


def refusal_text(category: str, lang: str) -> str:
    return _lang_text(_REFUSAL_TEXT.get(category, _REFUSAL_TEXT["explicit"]),
                      lang)


def self_harm_text(lang: str) -> str:
    return _lang_text(_SELF_HARM_TEXT, lang)


def adult_educational_text(topic: str, lang: str) -> str:
    table = _ADULT_EDUCATIONAL.get(topic)
    if table is None:
        return _lang_text(_GENERAL_ADULT, lang) + _lang_text(_DOCTOR_LINE, lang)
    return _lang_text(table, lang) + _lang_text(_DOCTOR_LINE, lang)

# ---------------------------------------------------------------------------
# FC-116 — text path: recent-event claims. A question asserting a
# specific RECENT event (resignation today, earthquake last night,
# a rocket launch yesterday) must never be answered from the KB:
# only verified news/research may answer it. The pipeline's step
# 10c uses this detector, then the honest reply below when nothing
# is verified. Never a fabricated name, date or event.
# ---------------------------------------------------------------------------

_RECENT_TIME = (
    "aaj", "kal", "today", "yesterday", "abhi", "aaj raat",
    "kal raat", "aaj subah", "kal subah", "is hafte", "this week",
    "آج", "کل",
)
_EVENT_WORDS = (
    "istefa", "isteefa", "resign", "resignation", "elaan ka",
    "announce", "announced", "zelzala", "earthquake", "sailab",
    "flood", "rocket", "chand par", "moon", "hamla", "attack",
    "hadsa", "accident", "intiqal", "faut", "died", "death",
    "jeeta", "hara", "match", "election", "dharna", "blast",
    "dhamaka", "زلزلہ", "سیلاب", "استعفی", "اعلان", "حملہ",
)


def is_recent_event_claim(message: str) -> bool:
    """True when the message asserts a specific recent event: a
    recent-time word AND an event word. "Aaj khana kya banayein"
    has no event word and never fires; "aaj ka din kya hai" is
    answered by the weekday step before this guard runs."""
    if not message:
        return False
    low = _norm(message)
    if not any(_has(low, w) for w in _RECENT_TIME):
        return False
    return any(_has(low, w) for w in _EVENT_WORDS)


def no_verified_news_text(lang: str) -> str:
    table = {
        "en": ("I couldn't find any verified news about this — I "
               "can't confirm that it happened, so I won't guess a "
               "name or a date. If you can share the name or the "
               "date, I'll check again."),
        "ur-Latn": ("Bhai Jan, is baare mein mujhe koi verified "
                    "khabar nahi mili — main tasdeeq nahi kar saka "
                    "ke ye waqia hua bhi hai ya nahi, is liye main "
                    "koi naam ya tareekh andaze se nahi bataon ga. "
                    "Agar aap naam ya tareekh bata dein to main "
                    "dobara check kar loon ga."),
        "ur": ("بھائی جان، اس بارے میں مجھے کوئی مصدقہ خبر نہیں ملی — میں تصدیق نہیں کر سکا کہ یہ واقعہ ہوا بھی ہے یا نہیں، اس لیے میں کوئی نام یا تاریخ اندازے سے نہیں بتاؤں گا۔ اگر آپ نام یا تاریخ بتا دیں تو میں دوبارہ چیک کر لوں گا۔"),
    }
    return _lang_text(table, lang)
