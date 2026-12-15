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
