"""Sindhi template answers (Deploy E, 2026-12-15).

The server did not understand Sindhi at all: Sindhi questions got an
Urdu fallback or an English "no verified answer" (probed live 15 Dec
~17:35). Detection is fixed in app/language.py; this module renders
the small set of verified facts a Sindhi user asks first — founder,
national language, capitals — in Sindhi script ("sd") and Roman
Sindhi ("sd-Latn"). Identity already has full Sindhi templates in
app/identity.py and is NOT duplicated here.

Only these patterns fire; anything else falls through to the normal
KB/research path (which now at least receives the right language).
"""

import re

_TEMPLATES = {
    "founder": {
        "sd": "پاڪستان جو باني قائداعظم محمد علي جناح آهي.",
        "sd-Latn": "Pakistan jo bani Quaid-e-Azam Muhammad Ali Jinnah ahe.",
    },
    "national_language": {
        "sd": "پاڪستان جي قومي زبان اردو آهي.",
        "sd-Latn": "Pakistan ji qaumi zaban Urdu ahe.",
    },
    "sindh_capital": {
        "sd": "سنڌ جي گادي ڪراچي آهي.",
        "sd-Latn": "Sindh ji gadi Karachi ahe.",
    },
    "pakistan_capital": {
        "sd": "پاڪستان جي گادي اسلام آباد آهي.",
        "sd-Latn": "Pakistan ji gadi Islamabad ahe.",
    },
    "greeting": {
        "sd": "السلام عليڪم! مان توهان جي ڪهڙي مدد ڪري سگهان ٿو؟",
        "sd-Latn": "Assalamualaikum! Maan tuhinji kehri madad kari saghan tho?",
    },
    "sindh_famous_city": {
        "sd": "سنڌ جو سڀ کان مشهور شهر ڪراچي آهي — پاڪستان جو سڀ کان وڏو شهر ۽ اهم بندرگاهه.",
        "sd-Latn": "Sindh jo sab khan mashhoor sheher Karachi ahe — Pakistan jo sab khan wado sheher ain ahim bandargah.",
    },
    "sindhi_speakers": {
        "sd": "سنڌي ٻولي تقريباً 30 ملين ماڻهو ڳالهائين ٿا — گهڻو ڪري سنڌ ۾.",
        "sd-Latn": "Sindhi boli taqreeban 30 million manhoo galhain tha — ghanu kare Sindh mein.",
    },
    "pakistan_founded": {
        "sd": "پاڪستان 14 آگسٽ 1947 تي ٺهيو.",
        "sd-Latn": "Pakistan 14 August 1947 te thahiyo.",
    },
    "help": {
        "sd": "ضرور! مان سنڌي ۾ توهانجي مدد ڪندس — ٻڌايو، ڇا پڇڻو آهي؟",
        "sd-Latn": "Zaroor! Maan Sindhi mein tuhinji madad kandan tho — budhayo, chha puchhno aahe?",
    },
    "my_city": {
        "sd": "منهنجو ڪو شهر ناهي — مان هڪ AI assistant آهيان، انٽرنيٽ تي رهان ٿو. توھانجو شهر ڪهڙو آهي؟",
        "sd-Latn": "Munhjo ko sheher naahi — maan ek AI assistant aahiyan, internet te rahan tho. Tuhinjo sheher kehrho ahe?",
    },
    "learn_sindhi": {
        "sd": "تمام سٺو! مان توهان کي سنڌي سکڻ ۾ مدد ڪندس — ڪهڙو لفظ پهرين سکڻو آهي؟",
        "sd-Latn": "Tamaam sutho! Maan tuhin khe Sindhi sikhann mein madad kandan tho — kehrho lafz pehriyan sikhno aahe?",
    },
    "understand_statement": {
        "sd": "تمام سٺو! توهان سنڌي سمجهو ٿا — هاڻي سنڌي ۾ پڇي سگهو ٿا، مان سنڌي ۾ جواب ڏيندس.",
        "sd-Latn": "Tamaam sutho! Tuhin Sindhi samjho tha — haane Sindhi mein puchhi sagho tha, maan Sindhi mein jawab deendus.",
    },
    "understand": {
        "sd": "ها، مان سنڌي سمجھان ٿو — توهان سنڌي ۾ پڇي سگهو ٿا.",
        "sd-Latn": "Haan, maan Sindhi samjhan tho — tuhin Sindhi mein puchhi sagho tha.",
    },
    "dont_know": {
        "sd": "هن سوال جو جواب مون وٽ هن وقت ناهي — توهان ڪو ٻيو سوال پڇي سگهو ٿا.",
        "sd-Latn": "Hin sawal jo jawab munh wat hin waqt nahay — tuhin ko bio sawal puchhi sagho tha.",
    },
}

# (pattern on the lowercased effective message, template key)
_PATTERNS = [
    # Founder — "پاڪستان جو باني ڪير آهي؟" / "Pakistan jo bani keer ahe?"
    (re.compile(r"(باني|bani).*(پا[ڪک]ستان|pakistan)"
                r"|(پا[ڪک]ستان|pakistan).*(باني|bani)"), "founder"),
    # National language — "پاڪستان جي قومي زبان ڪهڙي آهي؟"
    (re.compile(r"(قومي زبان|qaumi zaban|qaumi zabaan)"
                r".*(پا[ڪک]ستان|pakistan)"
                r"|(پا[ڪک]ستان|pakistan).*(قومي زبان|qaumi zaban)"),
     "national_language"),
    # Capital of Sindh — "سنڌ جي گادي ڪهڙي آهي؟"
    (re.compile(r"(سنڌ|سندھ|sindh).*(گادي|gadi|gadee)"),
     "sindh_capital"),
    # Capital of Pakistan — "پاڪستان جي گادي ڪهڙي آهي؟"
    (re.compile(r"(پا[ڪک]ستان|pakistan).*(گادي|gadi|gadee)"),
     "pakistan_capital"),
    # Greeting in Sindhi.
    (re.compile(r"^(سلام|sal[aā]m|assalamualaikum|adaab)\b"), "greeting"),
    # "I am Sindhi, help me" — "Maan Sindhi aahiyan, munhji madad
    # karo." (SD-17). A warm help offer in Sindhi, never the
    # don't-know: the user is asking for help, not a fact.
    (re.compile(r"(sindhi|سنڌي).*(madad|help|مدد)"), "help"),
    # "What is your city?" — "Tuhinjo sheher kehrho ahe?" (SD-13).
    # The assistant has no city; say so honestly in Sindhi and ask
    # back. The trailing "?" keeps a statement ("Tuhinjo sheher
    # Karachi ahe.") from matching.
    (re.compile(r"(tuhinjo|tuhinji|توھانجو|توهانجو).*(sheher|شهر).*\?"),
     "my_city"),
    # "I want to learn Sindhi" — "مون کي سنڌي سکڻي آهي" (SD-20).
    # Without this the chat ack uses "مون" (I) as the topic word
    # and asks "what do you like most about 'I'?" — nonsense.
    (re.compile(r"(سنڌي|sindhi).*(سکڻي|sikhni|sikhann|learn)"), "learn_sindhi"),
    # "Do you understand Sindhi?" — "Chha tuhin Sindhi samjho tha?"
    # (SD-19) / "ڇا توهان سنڌي سمجھو ٿا؟". The understand question
    # must never get the limitation: the answer is yes, in Sindhi.
    (re.compile(r"(سنڌي|sindhi).*(سمجھو|سمجھان|samjho|samjhan)"), "understand"),
    # "I understand Sindhi" as a STATEMENT — "مون کي سنڌي سمجهه ۾
    # اچي ٿي" (SD-06). Without this the chat ack uses "مون" (I) as
    # the topic word: "what do you like most about 'I'?" — nonsense.
    # "سمجهه"/"samajh" (understanding) is distinct from the question
    # forms "سمجھو"/"samjho" above, so the two patterns never clash.
    (re.compile(r"(مون|maan).*(سنڌي|sindhi).*(سمجهه|samajh)"),
     "understand_statement"),
    # Sindh's famous city — "سنڌ جي مشهور شهر ڪهڙو آهي؟" (SD-12).
    (re.compile(r"(سنڌ|sindh).*(مشهور|mashhoor).*(شهر|sheher)"),
     "sindh_famous_city"),
    # How many people speak Sindhi — "سنڌي ٻولي ڪيترا ماڻهو ڳالهائين ٿا؟"
    # (SD-16). "ڪيترا"/"ketra" (how many) is the question word.
    (re.compile(r"(سنڌي|sindhi).*(ٻولي|boli).*(ڪيترا|ketra)"),
     "sindhi_speakers"),
    # When was Pakistan founded — "پاڪستان ڪڏهن ٺهيو؟" (SD-18).
    # "ٺهيو"/"thahiyo" (was made) is the Sindhi verb; the Urdu
    # "کب بنا" form is handled by the KB's founded entry.
    (re.compile(r"(پاڪستان|pakistan).*(ٺهيو|thahiyo)"), "pakistan_founded"),
]


def answer(message, lang):
    """A Sindhi template answer, or None when no pattern matches."""
    if lang not in ("sd", "sd-Latn"):
        return None
    t = (message or "").lower()
    for pattern, key in _PATTERNS:
        if pattern.search(t):
            return _TEMPLATES[key][lang]
    return None


def dont_know(lang):
    """The honest limitation in Sindhi (script or Roman)."""
    if lang in _TEMPLATES["dont_know"]:
        return _TEMPLATES["dont_know"][lang]
    return None
