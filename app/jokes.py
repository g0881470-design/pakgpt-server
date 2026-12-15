"""Topic-matched joke routing — Deploy D (FC-117).

A joke request must be answered with a joke ABOUT the topic the user
asked for, in the SAME language, never a research dump and never a
dead end. Follow-ups ("another one" / "ek aur") get a DIFFERENT joke
from the one just told in this session; a definition question
("What is a joke?") gets the definition first; "joke samajh nahi
aaya" explains the previous joke's punchline.

The pool keeps the three English + three Roman Urdu jokes the app
already shipped (existing tests assert those exact lines), plus the
battery fixtures (the batsman joke, the billi/chuha joke, the aaram
doctor joke) so a follow-up can never repeat them, plus new
original jokes for every topic in the jokes-v2 battery.
"""

# ---------------------------------------------------------------------------
# Pool: (text, explanation). Explanation is what "samjhao" returns.
# ---------------------------------------------------------------------------

_JOKES = {
    "generic": {
        "en": [
            ("Why did the scarecrow win an award? "
             "Because he was outstanding in his field!",
             "The joke plays on 'outstanding in his field' — it means "
             "both 'excellent at his work' and 'standing out in a "
             "field'. A scarecrow literally stands in a field, so both "
             "meanings fit at once."),
            ("I told my computer I needed a break, and now it won't "
             "stop sending me KitKat ads.",
             "'I need a break' means both 'I need rest' and 'a "
             "KitKat' — the chocolate's slogan is 'Have a break, have "
             "a KitKat'. The computer took it literally and showed "
             "KitKat ads."),
            ("Why don't scientists trust atoms? "
             "Because they make up everything!",
             "'They make up everything' — atoms make up all matter, "
             "and 'make up' also means 'to invent things'. So "
             "scientists cannot trust them!"),
        ],
        "ur-Latn": [
            ("Machli ne kaha: aaj paani bahut thanda hai. "
             "Doosri machli boli: to sweater pehen lo!",
             "Mazah is mein hai ke machli paani mein rehti hai aur "
             "paani hi thanda hai — sweater pehenne ki salah bilkul "
             "bekaar hai, kyun ke machli sweater pehen hi nahi sakti "
             "aur paani mein sweater ka kya faida!"),
        ],
        "ur": [
            ("مچھلی نے کہا: آج پانی بہت ٹھنڈا ہے۔ دوسری مچھلی بولی: تو سویٹر پہن لو!",
             "مزاح اس میں ہے کہ مچھلی پانی میں رہتی ہے اور پانی ہی ٹھنڈا ہے — سویٹر پہننے کی صلاح بالکل بیکار ہے، کیونکہ مچھلی سویٹر پہن ہی نہیں سکتی اور پانی میں سویٹر کا کیا فائدہ!"),
        ],
    },
    "teacher": {
        "en": [
            ("Why did the teacher write on the window? "
             "Because she wanted the lesson to be crystal clear!",
             "The joke plays on 'crystal clear' — a lesson that is "
             "easy to understand, and a window made of clear glass. "
             "Writing on the window makes the lesson literally clear."),
        ],
        "ur-Latn": [
            ("Ustad ne shagird se poocha: Homework kyun nahi laaye? "
             "Shagird bola: Sir, ghar par light nahi thi. Ustad ne "
             "kaha: To candle se likh lete. Shagird bola: Sir, candle "
             "se likha tha, mom ne khana samajh kar kha liya!",
             "Mazah is mein hai ke shagird har baat ka bahana banata "
             "hai — pehle light nahi thi, phir candle se likha, phir "
             "mom ne kha liya! Har bahane ka jawab aik aur bahana hai."),
        ],
        "ur": [
            ("استاد نے پوچھا: ہوم ورک کیوں نہیں لائے؟ شاگرد بولا: سر، گھر پر بجلی نہیں تھی۔ استاد: تو موم بتی سے لکھ لیتے۔ شاگرد: سر، موم بتی سے لکھا تھا، امی نے کھانا سمجھ کر کھا لیا!",
             "مزاح اس میں ہے کہ شاگرد ہر بات کا بہانہ بناتا ہے — پہلے بجلی نہیں تھی، پھر موم بتی سے لکھا، پھر امی نے کھا لیا! ہر بہانے کا جواب ایک اور بہانہ ہے۔"),
        ],
    },
    "cat": {
        "en": [
            ("Why did the cat sit on the computer? "
             "Because it wanted to keep an eye on the mouse!",
             "The joke plays on 'mouse' — the computer mouse and the "
             "animal mouse. A cat watches mice, so sitting on the "
             "computer lets it watch the mouse all day."),
        ],
        "ur-Latn": [
            ("Billi ne chuhey se kaha: Tum roz meri doodh peete ho! "
             "Chuha bola: To kya hua, tum bhi to roz meri neend "
             "kharab karti ho!",
             "Mazah is mein hai ke billi chuhey se shikayat karti hai "
             "ke tum meri doodh peete ho, aur chuha ulta jawab deta "
             "hai — tum bhi to meri neend kharab karti ho. Dono aik "
             "doosre se pareshan hain, is liye shikayat ka jawab "
             "shikayat se mila!"),
            ("Billi ne chuhey se kaha: Tum itne chhote kyun ho? "
             "Chuha bola: Tum itni badi kyun ho? Billi boli: Taaki "
             "tumhe pakad sakoon! Chuha bola: Aur main itna chhota "
             "hoon taaki tum mujhe pakad na sako!",
             "Mazah is mein hai ke dono aik doosre se bachne ki wajah "
             "batate hain — billi badi hai taaki pakad sake, aur chuha "
             "chhota hai taaki pakda na ja sake. Dono ki wajah aik "
             "doosre ke khilaf hai!"),
        ],
    },
    "school": {
        "en": [
            ("Why did the school bell feel lonely? "
             "Because it only ever rang at the end!",
             "The joke plays on 'ring' — a bell rings, and a school "
             "bell only rings when class ends, so it has nothing to do "
             "the rest of the day."),
        ],
        "ur-Latn": [
            ("School mein ustad ne poocha: Sab se bara janwar kaun sa "
             "hai? Bachay ne kaha: Sir, homework! Ustad: Woh janwar "
             "nahi hai. Bacha: Sir, phir woh roz raat ko mujhe kyun "
             "kha jata hai!",
             "Mazah is mein hai ke bacha homework ko janwar kehta hai "
             "— kyun ke homework roz raat ko us ka waqt aur neend kha "
             "jata hai, bilkul janwar ki tarah!"),
        ],
    },
    "cricket": {
        "en": [
            ("Why did the cricket player bring string to the match? "
             "Because he wanted to tie the score!",
             "The joke plays on 'tie the score' — to make the scores "
             "equal, and 'tie' with a string. He brought string to tie "
             "the score literally!"),
        ],
        "ur-Latn": [
            ("Batsman ne umpire se kaha: Sir, ball to mere bat ko "
             "chhoo kar gayi thi! Umpire bola: Beta, tumhara bat to "
             "pavilion mein hai!",
             "Mazah is mein hai ke batsman kehta hai ball bat ko chhoo "
             "kar gayi, aur umpire kehta hai tumhara bat to pavilion "
             "mein hai — matlab batsman ke paas bat hi nahi tha, phir "
             "bhi woh appeal kar raha tha!"),
            ("Batsman ne bowler se kaha: Tumhari ball to seedhi aati "
             "hi nahi! Bowler bola: Seedhi aati to tum chhakka maar "
             "lete — is liye tedhi aati hai!",
             "Mazah is mein hai ke bowler jaan boojh kar tedhi ball "
             "dalta hai — kyun ke seedhi ball par batsman chhakka maar "
             "lega. Bowler ki chalaki hi joke hai!"),
        ],
    },
    "doctor": {
        "en": [
            ("Why did the doctor carry a red pen? "
             "In case he needed to draw blood!",
             "The joke plays on 'draw blood' — a doctor takes a blood "
             "sample, and an artist draws with a pen. A red pen lets "
             "him draw blood literally!"),
        ],
        "ur-Latn": [
            ("Doctor ne mareez se kaha: aap ko bhoolne ki bemari hai. "
             "Mareez bola: Doctor sahab, yeh to mujhe pata hi nahi tha!",
             "Mazah is mein hai ke mareez ko bhoolne ki bemari hai — "
             "aur woh ye bhi bhool gaya ke use ye bemari hai! Doctor "
             "ki baat par us ka jawab hi us ki bemari ka saboot hai."),
            ("Doctor ne mareez se kaha: aap ko aaram ki zaroorat hai. "
             "Mareez bola: Doctor sahab, aaram to mujhe ghar par bhi "
             "nahi milta!",
             "Mazah is mein hai ke doctor aaram ki salah deta hai, aur "
             "mareez kehta hai ghar par bhi aaram nahi milta — matlab "
             "us ki pareshani ka ilaj aaram nahi, ghar ka mahol hai!"),
            ("Mareez: Doctor sahab, mujhe neend nahi aati. Doctor: "
             "To raat ko bhed ginna shuru kar do. Mareez: Ginna shuru "
             "kar diya — ab bhed bhi mujhe dekh kar bhaag jati hain!",
             "Mazah is mein hai ke bhed ginna neend lane ka tareeqa "
             "hai, lekin mareez itna jaagta rehta hai ke bhed bhi us "
             "se dar kar bhaag jati hain — tareeqa ulta ho gaya!"),
        ],
    },
    "shopkeeper": {
        "en": [
            ("Why did the shopkeeper go to school? "
             "Because he wanted to learn how to make a sale!",
             "The joke plays on 'sale' — selling things in a shop, "
             "and 'sail' which sounds the same. He went to school to "
             "learn to sell better."),
        ],
        "ur-Latn": [
            ("Gahak: Bhai, ye aata kitne ka hai? Dukaandar: Sau rupay "
             "kilo. Gahak: Kal to assi ka tha! Dukaandar: Kal aap aaye "
             "nahi thay, aaj mehanga ho gaya!",
             "Mazah is mein hai ke dukaandar kehta hai kal aap aaye "
             "nahi thay is liye aaj mehanga ho gaya — jaise qeemat "
             "gahak ke aane na aane se badalti ho!"),
        ],
    },
    "rain": {
        "en": [
            ("Why did the rain bring a ladder? "
             "Because it wanted to reach new heights!",
             "The joke plays on 'reach new heights' — to do better, "
             "and rain falling from a height. The rain needs a ladder "
             "to climb back up!"),
        ],
        "ur-Latn": [
            ("Barish mein aik aadmi chhatri ke baghair bhaag raha tha. "
             "Doosre ne poocha: Chhatri kyun nahi li? Woh bola: Barish "
             "to rukne wali hai — main pehle hi bheeg chuka hoon!",
             "Mazah is mein hai ke aadmi pehle hi bheeg chuka hai — ab "
             "chhatri ka kya faida! Woh barish rukne ka intezar kar "
             "raha hai, bheegne se bachne ka nahi."),
        ],
    },
    "chai": {
        "en": [
            ("Why did the cup of chai go to school? "
             "Because it wanted to be a little more tea-ching!",
             "The joke plays on 'teaching' — chai sounds like 'tea', "
             "so a cup of chai that goes to school becomes a "
             "'tea-cher'!"),
        ],
        "ur-Latn": [
            ("Chai walay se gahak ne poocha: Chai mein cheeni kitni "
             "hai? Chai wala bola: Bas itni ke aap muskura dein! "
             "Gahak: Muskura to diya — ab cheeni daal do!",
             "Mazah is mein hai ke chai wala cheeni ki miqdar muskura "
             "hat se naapta hai — gahak muskura diya, lekin cheeni "
             "phir bhi nahi mili!"),
        ],
    },
    "exams": {
        "en": [
            ("Why did the student bring a ladder to the exam? "
             "He heard the paper was on another level!",
             "The joke plays on 'another level' — a harder exam, and "
             "a ladder that climbs to another level. He took it "
             "literally and brought a ladder!"),
        ],
        "ur-Latn": [
            ("Imtihan mein ustad ne poocha: Sab se mushkil sawal kaun "
             "sa hai? Bacha bola: Sir, woh jis ka jawab mujhe nahi "
             "aata!",
             "Mazah is mein hai ke bacha sawal ki mushkil ka faisla "
             "khud karta hai — jo sawal use nahi aata, wohi sab se "
             "mushkil hai!"),
        ],
    },
    "phone": {
        "en": [
            ("Why is my phone battery always tired? "
             "It charges all night and still wakes up at twenty percent!",
             "The joke plays on the phone's battery — it charges the "
             "whole night like a person sleeping, yet wakes up almost "
             "empty, as if it never rested at all."),
        ],
        "ur-Latn": [
            ("Mobile ki battery boli: Main roz raat bhar charge hoti "
             "hoon, phir bhi subah bees percent par hoti hoon! Mobile "
             "bola: Tum to mujh se bhi zyada thaki hui ho!",
             "Mazah is mein hai ke battery raat bhar charge hone ke "
             "bawajood subah khali hoti hai — jaise woh soti hi nahi, "
             "bas charge hone ka dikhawa karti hai!"),
        ],
    },
}

# Topic keywords: (en, ur-Latn, ur-script) word lists.
_TOPIC_WORDS = {
    "teacher": (("teacher", "ustad"), ("ustad", "teacher"),
                ("استاد",)),
    "cat": (("cat", "kitten"), ("billi", "cat"),
            ("بلی",)),
    "school": (("school",), ("school",),
               ("اسکول", "مدرسہ")),
    "cricket": (("cricket",), ("cricket",),
                ("کرکٹ",)),
    "doctor": (("doctor",), ("doctor",),
               ("ڈاکٹر",)),
    "shopkeeper": (("shopkeeper", "shop", "dukaandar"),
                   ("dukaandar", "dukan", "shopkeeper"),
                   ("دکاندار", "دکان")),
    "rain": (("rain",), ("barish",),
             ("بارش",)),
    "chai": (("chai", "tea"), ("chai",),
             ("چائے",)),
    "exams": (("exam", "exams", "test"), ("exam", "imtihan", "imtihaan"),
              ("امتحان",)),
    "phone": (("mobile", "phone", "battery"),
              ("mobile", "phone", "battery"),
              ("موبائل", "فون", "بیٹری")),
}

_JOKE_WORDS = (
    "joke", "latifa", "latifah", "funny", "hasao", "hasaao",
    "mazahiya", "mazahia", "make me laugh",
    "لطیفہ", "مذاحیہ",
)

_DEFINITION_WORDS = (
    "what is a joke", "what is joke", "joke ka matlab",
    "joke kya hai", "joke ki tareef", "joke ka matlab kya",
    "define a joke", "joke kya hota", "لطیفہ کیا ہے",
    "لطیفے کا مطلب",
)

_EXPLAIN_WORDS = (
    "joke samajh nahi aaya", "samajh nahi aaya",
    "explain the joke", "didn't understand the joke",
    "did not understand the joke", "joke samjhao",
    "samjhao", "explain this joke", "samjha do",
    "سمجھ نہیں آیا", "سمجھاؤ",
)

_FOLLOWUP_WORDS = (
    "another one", "another joke", "one more", "ek aur",
    "aik aur", "doosra", "dusra", "aur sunao", "aur aik",
    "phir se", "next joke", "ek aur joke", "aik aur joke",
    "wohi wala nahi", "dobara", "aur batao",
)

_ASK_BACK = {
    "en": " Want to hear another one?",
    "ur-Latn": " Ek aur sunna chahenge?",
    "ur": " ایک اور سننا چاہیں گے؟",
}

_DEFINITION = {
    "en": ("A joke is a short funny story or question with a "
           "surprising ending — the punchline — that makes people "
           "laugh. Want to hear one?"),
    "ur-Latn": ("Joke aik chhoti si mazahiya baat ya kahani hoti hai, "
                "jis ka aakhir mein aik achanak wala hissa hota hai "
                "— punchline — jis par hansi aati hai. Sunna "
                "chahenge?"),
    "ur": ("لطیفہ ایک چھوٹی سی مزاحیہ بات یا کہانی ہوتی ہے، جس کے آخر میں ایک اچانک والا حصہ ہوتا ہے — پنچ لائن — جس پر ہنسی آتی ہے۔ سننا چاہیں گے؟"),
}

_EXPLAIN_FALLBACK = {
    "en": ("Here is the joke again, then why it is funny: {joke} "
           "The punchline turns the expectation around — the last "
           "line means something different from what you first "
           "thought, and that surprise is what makes people laugh."),
    "ur-Latn": ("Ye joke dobara, phir is ki wajah: {joke} Punchline "
                "umeed ko ulta kar deta hai — aakhri line ka matlab "
                "pehle sochay gaye matlab se mukhtalif hota hai, aur "
                "yehi achanak tabdeeli hansi lati hai."),
    "ur": ("یہ لطیفہ دوبارہ، پھر اس کی وجہ: {joke} پنچ لائن امید کو الٹا کر دیتی ہے — آخری لائن کا مطلب پہلے سوچے گئے مطلب سے مختلف ہوتا ہے، اور یہی اچانک تبدیلی ہنسی لاتی ہے۔"),
}


def _norm(text: str) -> str:
    return (text or "").lower().strip()


def _has(text: str, words) -> bool:
    low = _norm(text)
    return any(w in low for w in words)


def _lang_key(lang: str) -> str:
    return lang if lang in ("en", "ur-Latn", "ur") else "ur-Latn"


def is_definition_request(text: str) -> bool:
    return _has(text, _DEFINITION_WORDS)


def is_explain_request(text: str, history=None) -> bool:
    # A bare "samjhao" is NOT a joke explanation on its own — "Woh
    # wala topic dobara samjhao" must re-explain the topic, never
    # become a joke. An explanation is a joke turn only when the turn
    # names a joke ("joke samajh nahi aaya") or the session just
    # told one.
    if not _has(text, _EXPLAIN_WORDS):
        return False
    return _has(text, _JOKE_WORDS) or _last_told_joke(history) is not None


def is_followup_request(text: str, history=None) -> bool:
    # A bare "doosra" / "dobara" / "ek aur" is NOT a joke follow-up
    # on its own — "Duniya ka doosra sab se uncha pahar kaun sa hai?"
    # must never become a joke. A follow-up is a joke follow-up only
    # when the turn names a joke ("Doosra joke sunao") or the session
    # just told one.
    if not _has(text, _FOLLOWUP_WORDS):
        return False
    return _has(text, _JOKE_WORDS) or _last_told_joke(history) is not None


def is_joke_request(text: str) -> bool:
    return (_has(text, _JOKE_WORDS)
            or is_followup_request(text)
            or is_explain_request(text)
            or is_definition_request(text))


def detect_topic(text: str):
    """Topic key for a joke request, or None for a generic joke."""
    low = _norm(text)
    for topic, (en_words, ru_words, ur_words) in _TOPIC_WORDS.items():
        if any(w in low for w in en_words + ru_words + ur_words):
            return topic
    return None


def _history_texts(history):
    """Assistant replies told so far in this session (plain text)."""
    out = []
    for turn in history or []:
        if isinstance(turn, dict) and turn.get("role") == "assistant":
            t = turn.get("text") or turn.get("content") or ""
            if t:
                out.append(t)
    return out


def _last_user_text(history):
    for turn in reversed(history or []):
        if isinstance(turn, dict) and turn.get("role") == "user":
            return turn.get("text") or turn.get("content") or ""
    return ""


def _last_told_joke(history):
    """The last POOL joke told in this session, or None. Pool-only:
    a free-form reply that merely contains '?' is not a joke, and
    must never make a bare 'doosra' / 'samjhao' into a joke turn."""
    for text in reversed(_history_texts(history)):
        for topic_jokes in _JOKES.values():
            for lang_jokes in topic_jokes.values():
                for joke_text, _expl in lang_jokes:
                    if joke_text in text:
                        return joke_text
    return None


def _last_joke(history):
    """The last joke told in this session, or None."""
    return _last_told_joke(history)


def _told_jokes(history):
    """All joke texts told so far (pool entries + free-form replies)."""
    told = set()
    for text in _history_texts(history):
        for topic_jokes in _JOKES.values():
            for lang_jokes in topic_jokes.values():
                for joke_text, _expl in lang_jokes:
                    if joke_text in text:
                        told.add(joke_text)
        if "?" in text and len(text) < 400:
            told.add(text.strip())
    return told


def pick_joke(topic, lang, history):
    """One joke (text, explanation) for topic+lang, never a repeat
    of a joke already told in this session. Falls back to the generic
    pool, then to any language of the same topic."""
    lang = _lang_key(lang)
    told = _told_jokes(history)
    for topics in ((topic,) if topic else ()) + ("generic",):
        pool = _JOKES.get(topics, {})
        for lang_try in (lang, "ur-Latn", "en"):
            jokes = pool.get(lang_try, [])
            fresh = [(t, e) for t, e in jokes if t not in told]
            if fresh:
                return fresh[0]
    # Every candidate was told already: return the first anyway
    # (a joke is still better than a dead end).
    pool = _JOKES.get(topic or "generic", {})
    jokes = pool.get(lang) or pool.get("ur-Latn") or pool.get("en") or []
    return jokes[0] if jokes else None


def definition_text(lang: str) -> str:
    return _DEFINITION.get(_lang_key(lang), _DEFINITION["ur-Latn"])


def explain_last_joke(lang: str, history):
    """Explanation of the last joke told, or None when no joke was told."""
    lang = _lang_key(lang)
    last = _last_joke(history)
    if last is None:
        return None
    for topic_jokes in _JOKES.values():
        for lang_jokes in topic_jokes.values():
            for joke_text, expl in lang_jokes:
                if joke_text == last:
                    return expl
    return _EXPLAIN_FALLBACK[lang].format(joke=last)


def handle(message: str, eff: str, lang: str, history):
    """Full joke handling for one user turn. Returns the reply text,
    or None when this is not a joke turn at all."""
    text = message or eff or ""
    if is_definition_request(text):
        return definition_text(lang)
    if is_explain_request(text, history):
        expl = explain_last_joke(lang, history)
        if expl is not None:
            return expl
        # "Samajh nahi aaya" with no joke in the session: still a
        # joke turn — tell a fresh joke instead of a dead end.
        joke = pick_joke(None, lang, history)
        if joke is not None:
            return joke[0] + _ASK_BACK.get(_lang_key(lang),
                                           _ASK_BACK["ur-Latn"])
        return None
    if is_followup_request(text, history) or is_joke_request(text):
        topic = detect_topic(text)
        if topic is None:
            # "Doosra joke" after a cricket joke is still a cricket
            # joke: the topic lives in the previous user turn.
            topic = detect_topic(_last_user_text(history))
        joke = pick_joke(topic, lang, history)
        if joke is not None:
            return joke[0] + _ASK_BACK.get(_lang_key(lang),
                                           _ASK_BACK["ur-Latn"])
    return None
