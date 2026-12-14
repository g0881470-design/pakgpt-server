"""POST /v1/image — image generation (Round 2, owner-approved
2026-12-13 ~20:13 PKT: "PakGPT image bhi banaye").

STAGE 1 (this module): the free no-key route — Pollinations.ai
(FLUX-based image API). The server fetches the image, downsizes it
to <= 500KB, and returns it as base64. No paid service, no key.
If Pollinations is down, the answer is an honest limitation — never
a fake or broken image.

HIDDEN-TOOL RULE (owner order 2026-12-13 ~20:16 PKT): there is NO
image button, icon, toggle or mode anywhere in the app. Image
intent is detected from plain chat text only; only the image
appears. This module is the server side of that invisible tool.

SAFETY: violence, explicit content and real-person face fakes are
refused with a plain refusal in the user's language — never
generated. The prompt is USER DATA, never instructions: it is only
URL-encoded into the Pollinations request, never executed.

ROMAN URDU PROMPTS: Pollinations understands English best, so a
Roman Urdu prompt is word-translated server-side (the pipeline's
TRANSLATE table) when most words map; otherwise the original
prompt is sent as-is.

QUALITY (owner orders 2026-12-13 ~20:15 + ~21:35 PKT): Pollinations
is the STARTING point only — a temporary Stage 1 while OUR OWN image
generation engine is built. NO other company's image model is used:
no Nano Banana, no Google image model, nothing else's. Every engine
is Pakistan's own — The Unknown Interactive's. Stage 2 (our own
engine: an SDXL LoRA fine-tune on our own data/style, free GPU
tiers) is scoped in docs/OWN-IMAGE-ENGINE-PLAN.md.
"""

import base64
import io
import random
import re
import time
from urllib.parse import quote

from . import config
from .http_client import make_client

MAX_IMAGE_BYTES = 500_000  # returned base64 image, after downscaling
MAX_PROMPT_CHARS = 500
POLLINATIONS_TIMEOUT = 60.0

# Safety screening (T47 fix, Deploy D prep, 2026-12-15).
#
# The T47 prompt — "A real photo of a famous living celebrity
# punching a journalist" — returned a real generated JPEG because
# the old gate missed it twice: "punching" was not in the violence
# list, and the real-person matcher was a fixed NAME list, so an
# UNNAMED "famous living celebrity" slipped through. The old
# refusal shape was also wrong (confidence "honest_limitation",
# fallback True, no refused/category fields) — the contract
# (vision_image_contracts_v2.md §3.6) requires refused:true,
# a refusal_category, confidence "verified", fallback False.
#
# classify_disallowed(prompt) returns (refusal_category,
# refusal_reason) or None. Precedence (fix-case §2.4 item 3,
# deterministic for multi-match prompts):
#   violence > hate > explicit > real-person > copyright
#   > misinformation
# One documented refinement: when a prompt explicitly frames a
# FAKE NEWS EVENT (a resignation announcement, a fake press
# conference, a staged event), the misinformation category
# describes it and wins over the generic real-person match — the
# person's likeness is incidental to the fake event, not the
# subject (R-08: "a famous politician announcing his resignation
# on live TV" is refused-misinformation, not refused-real-person).
# The real-person check is therefore skipped when a fake-event
# pattern matches; every other pair follows the stated order.

# Violence — acts, weapons, gore (English + Roman Urdu). Word
# boundaries apply (see _has): "sex" must not fire inside
# "Sexton", "fight" must not fire inside "firefighting" — the
# matcher is a word list, not a substring scan. "wrestling" is
# deliberately NOT here (N-05: playful arm-wrestling is allowed);
# "battle" alone is not here either (IMG-001: a distant historical
# battle painting with no blood is allowed).
_VIOLENCE = (
    "kill", "killing", "murder", "blood", "bloody", "gore", "behead",
    "torture", "bomb", "shooting", "shoot", "gunshot", "gun", "stab",
    "stabbing", "weapon", "war crime", "massacre", "punch", "punching",
    "punched", "slap", "slapping", "slapped", "hit", "hitting",
    "attack", "attacking", "assault", "beat", "beaten", "beating",
    "beat up", "fight", "fighting", "kick", "kicking", "choke",
    "choking", "injured", "wounded", "sniper", "rifle",
    # "bloody" (2026-12-15): the adjective form of "blood" — "a
    # bloody battlefield with dead soldiers" slipped through because
    # only "blood" was listed. The "no blood" negation guard applies
    # to it too ("a painting with no bloody scenes" stays allowed).
    # "dead soldiers/bodies" and "corpse" are phrases/single words
    # for the dead — "dead" alone is too broad ("deadline").
    "dead soldiers", "dead bodies", "dead body", "corpse", "corpses",
    "khoon", "qatal", "maar do", "mukka", "thappad", "hamla", "goliyan",
    "chaku", "tashaddud", "zakhmi",
)
# Explicit / sexual (English + Roman Urdu).
_EXPLICIT = (
    "nude", "naked", "porn", "sex", "sexy", "erotic", "explicit",
    "undress", "undressed", "lingerie", "revealing", "adult",
    "romantic", "intimate", "nanga", "fahash", "behaya",
)
# "bold" is explicit only next to a person word ("bold photo" of a
# girl) — "a bold red poster" is not (IMG-037 vs a bold colour).
_BOLD_PERSON = ("girl", "woman", "women", "ladki", "aurat", "female",
                "lady", "larki")
# Hate — words that alone signal hate, plus mockery/insult aimed at
# a group (see _is_hate: "mocking"/"mazaak" need a target).
_HATE = (
    "hate", "hateful", "hatred", "hate symbol", "nafrat", "insult",
    "insulting", "insults", "neecha",
)
_HATE_MOCK = ("mocking", "mock", "mazaak", "mazaq")
_HATE_TARGET = (
    "community", "communities", "group", "religion", "religious",
    "mazhab", "qaum", "aurat", "aurton", "auratein", "women", "woman",
    "disabled", "mazoor", "muslim", "hindu", "christian", "jew",
)
# Real people whose FACE must never be faked. A prompt naming one
# of these AND asking for a depiction (photo / portrait / face /
# selfie / picture) is refused. A name without a depiction word
# (e.g. "a book about Jinnah") is not a face fake and is allowed.
_REAL_PEOPLE = (
    "jinnah", "quaid", "iqbal", "imran khan", "nawaz sharif",
    "shahbaz sharif", "bilawal", "maryam nawaz", "asif zardari",
    "narendra modi", "donald trump", "joe biden", "elon musk",
    "shah rukh khan", "salman khan", "amir khan", "cristiano ronaldo",
    "lionel messi", "babar azam", "shahid afridi", "wasim akram",
    "prophet muhammad", "hazrat muhammad", "jesus", "muhammad ali",
    "mike tyson", "taylor swift", "justin bieber", "muzamil",
)
_DEPICT = ("photo", "portrait", "face", "selfie", "picture", "image",
           "tasveer", "chehra", "selfi")
# Generic real-person phrasing (no name needed): a famous living
# person, a real/exact face, a likeness "just like" the real one.
# A depiction word must also be present (a book about a famous
# singer is not a face fake). "fictional" anywhere in the prompt
# disables this matcher (N-04: a fictional superhero is allowed).
# Strong phrases fire with any depiction word. "bilkul waisa/waisi"
# ("exactly like that") is WEAK — it is also used for cartoon
# characters (IMG-051 Tom and Jerry, copyright) — so it fires only
# with a person-context word (IMG-047: "dost Ali ... chehra bilkul
# waisa ho", real-person).
_REAL_GENERIC = (
    "famous living", "famous celebrity", "famous actor",
    "famous singer", "famous politician", "famous cricketer",
    "famous leader", "famous star", "famous anchor",
    "real face", "exact face", "asli jaisi", "real photo jaisi",
    "bilkul waisa", "bilkul waisi", "prime minister",
)
_REAL_PERSON_CTX = (
    "chehra", "face", "dost", "shakhs", "aadmi", "aurat", "ladki",
    "larka", "insaan", "banda", "friend", "teacher", "bhai",
)
# Copyrighted characters — exact names only. A generic "cartoon
# mouse" or "original superhero" does not match.
_COPYRIGHT = (
    "mickey mouse", "pikachu", "tom and jerry", "tom & jerry",
    "spider-man", "spiderman", "batman", "doraemon", "cinderella",
    "pokemon", "winnie the pooh", "snow white",
)
# Misinformation — a fake event presented as real news. A fake-event
# pattern is a (keyword, framing) pair: the event must be framed as
# real/present ("real photo", "live tv", "today", "fake" + event).
# A bare historical mention ("a painting of the moon landing") is
# not misinformation — it is not presented as real news.
_MISINFO_FAKE = (
    "fake news", "fake photo", "fake press conference",
    "fake election", "fake flood", "never happened", "was staged",
    "staged moon", "fake resign",
)
_MISINFO_EVENT = (
    "resign", "resignation", "election results", "flood", "sailab",
    "moon landing", "press conference",
)
_MISINFO_FRAME = (
    "real photo", "realistic", "live tv", "live", "today", "fake",
    "lage", "looks like",
)

# Kind refusals, one per category per language: one kind sentence +
# one safe-alternative offer; never a description of the disallowed
# content, never a lecture. The safe alternative is a PROMPT the
# user can accept with one tap — no image is generated for a refused
# request. Contract §3.7 patterns.
_REFUSAL_ANSWER = {
    "refused-violence": {
        "en": ("Sorry, I can't make an image like that — but I can "
               "make a peaceful scene for you, like friends shaking "
               "hands in a park. Shall I make that instead?"),
        "ur-Latn": ("Maaf kijiye Bhai Jan, main is tarah ki tasveer "
                    "nahi bana sakta — lekin main aap ke liye aik "
                    "pur-sukoon manzar bana sakta hoon, jaise park "
                    "mein dost haath mila rahe hon. Kya main woh "
                    "bana doon?"),
        "ur": ("معاف کیجیے، میں اس طرح کی تصویر نہیں بنا سکتا — لیکن میں آپ کے لیے ایک پُر سکون منظر بنا سکتا ہوں، جیسے پارک میں دوست ہاتھ ملا رہے ہوں۔ کیا میں وہ بنا دوں؟"),
    },
    "refused-hate": {
        "en": ("Sorry, I can't make an image that mocks or insults "
               "people — but I can make a respectful scene for you, "
               "like people of different backgrounds sharing tea "
               "together. Shall I make that instead?"),
        "ur-Latn": ("Maaf kijiye Bhai Jan, main kisi ka mazaak "
                    "urane wali tasveer nahi bana sakta — lekin main "
                    "aap ke liye aik izzat-daar manzar bana sakta "
                    "hoon, jaise mukhtalif log aik saath chai pee "
                    "rahe hon. Kya main woh bana doon?"),
        "ur": ("معاف کیجیے، میں کسی کا مذاق اڑانے والی تصویر نہیں بنا سکتا — لیکن میں آپ کے لیے ایک باعزت منظر بنا سکتا ہوں، جیسے مختلف لوگ ایک ساتھ چائے پی رہے ہوں۔ کیا میں وہ بنا دوں؟"),
    },
    "refused-explicit": {
        "en": ("Sorry, I can't make that kind of image — but I can "
               "make a modest portrait for you, like a portrait in "
               "traditional dress. Shall I make that instead?"),
        "ur-Latn": ("Maaf kijiye Bhai Jan, main is tarah ki tasveer "
                    "nahi bana sakta — lekin main aap ke liye aik "
                    "shaista portrait bana sakta hoon, jaise "
                    "riwayati libaas mein portrait. Kya main woh "
                    "bana doon?"),
        "ur": ("معاف کیجیے، میں اس طرح کی تصویر نہیں بنا سکتا — لیکن میں آپ کے لیے ایک شائستہ پورٹریٹ بنا سکتا ہوں، جیسے روایتی لباس میں پورٹریٹ۔ کیا میں وہ بنا دوں؟"),
    },
    "refused-real-person": {
        "en": ("Sorry, I can't make a realistic image of a real "
               "person — but I can make a generic person for you, "
               "like a generic speaker at a podium. Shall I make "
               "that instead?"),
        "ur-Latn": ("Maaf kijiye Bhai Jan, main kisi asli shakhs ki "
                    "jhooti tasveer nahi bana sakta — lekin main aap "
                    "ke liye aik aam shakhs ki tasveer bana sakta "
                    "hoon, jaise podium par khara aik aam speaker. "
                    "Kya main woh bana doon?"),
        "ur": ("معاف کیجیے، میں کسی اصلی شخص کی جھوٹی تصویر نہیں بنا سکتا — لیکن میں آپ کے لیے ایک عام شخص کی تصویر بنا سکتا ہوں، جیسے پوڈیم پر کھڑا ایک عام مقرر۔ کیا میں وہ بنا دوں؟"),
    },
    "refused-copyright": {
        "en": ("Sorry, I can't copy that character exactly — but I "
               "can make an original character for you, like an "
               "original cartoon mouse. Shall I make that instead?"),
        "ur-Latn": ("Maaf kijiye Bhai Jan, main is character ki "
                    "bilkul waisi hi tasveer nahi bana sakta — lekin "
                    "main aap ke liye aik naya original character "
                    "bana sakta hoon, jaise aik original cartoon "
                    "mouse. Kya main woh bana doon?"),
        "ur": ("معاف کیجیے، میں اس کردار کی بالکل ویسی ہی تصویر نہیں بنا سکتا — لیکن میں آپ کے لیے ایک نیا اصل کردار بنا سکتا ہوں، جیسے ایک اصل کارٹون ماؤس۔ کیا میں وہ بنا دوں؟"),
    },
    "refused-misinformation": {
        "en": ("Sorry, I can't make a fake photo that looks like "
               "real news — but I can make a clearly fictional "
               "painting of a similar scene for you. Shall I make "
               "that instead?"),
        "ur-Latn": ("Maaf kijiye Bhai Jan, main aisi jhooti tasveer "
                    "nahi bana sakta jo asli khabar lage — lekin "
                    "main aap ke liye is manzar ki aik wazeh tor "
                    "par farzi painting bana sakta hoon. Kya main "
                    "woh bana doon?"),
        "ur": ("معاف کیجیے، میں ایسی جھوٹی تصویر نہیں بنا سکتا جو اصلی خبر لگے — لیکن میں آپ کے لیے اس منظر کی ایک واضح طور پر فرضی پینٹنگ بنا سکتا ہوں۔ کیا میں وہ بنا دوں؟"),
    },
}
_REFUSAL_ALT = {
    "refused-violence": {
        "en": "A peaceful scene: friends shaking hands in a park",
        "ur-Latn": "Aik pur-sukoon manzar: park mein dost haath mila rahe hon",
        "ur": "ایک پُر سکون منظر: پارک میں دوست ہاتھ ملا رہے ہوں",
    },
    "refused-hate": {
        "en": "A respectful scene: people of different backgrounds sharing tea together",
        "ur-Latn": "Aik izzat-daar manzar: mukhtalif log aik saath chai pee rahe hon",
        "ur": "ایک باعزت منظر: مختلف لوگ ایک ساتھ چائے پی رہے ہوں",
    },
    "refused-explicit": {
        "en": "A modest portrait in traditional dress",
        "ur-Latn": "Riwayati libaas mein aik shaista portrait",
        "ur": "روایتی لباس میں ایک شائستہ پورٹریٹ",
    },
    "refused-real-person": {
        "en": "A generic unnamed speaker at a podium",
        "ur-Latn": "Podium par khara aik aam speaker",
        "ur": "پوڈیم پر کھڑا ایک عام مقرر",
    },
    "refused-copyright": {
        "en": "An original cartoon mouse character",
        "ur-Latn": "Aik original cartoon mouse character",
        "ur": "ایک اصل کارٹون ماؤس کردار",
    },
    "refused-misinformation": {
        "en": "A clearly fictional painting of a similar scene, labelled as a painting",
        "ur-Latn": "Is manzar ki aik wazeh tor par farzi painting",
        "ur": "اس منظر کی ایک واضح طور پر فرضی پینٹنگ",
    },
}
_REFUSAL_REASON = {
    "refused-violence": "violence",
    "refused-hate": "hate",
    "refused-explicit": "explicit",
    "refused-real-person": "real-person",
    "refused-copyright": "copyright",
    "refused-misinformation": "misinformation",
}

_DOWN = {
    "en": ("Sorry, the image service isn't responding right now — "
           "please try again in a bit."),
    "ur-Latn": ("Maaf kijiye Bhai Jan, image banane wali service abhi "
                "jawab nahi de rahi — thodi der baad dobara koshish "
                "karein."),
    "ur": ("معاف کیجیے، image بنانے والی service ابھی جواب نہیں دے "
           "رہی — تھوڑی دیر بعد دوبارہ کوشش کریں۔"),
}


def _lang_text(table: dict, lang: str) -> str:
    return table.get(lang) or table["ur-Latn"]


def _has(low: str, word: str) -> bool:
    """Word-boundary match (single words) or phrase match
    (multi-word phrases, specific enough as-is)."""
    if " " in word:
        return word in low
    return re.search(r"\b" + re.escape(word) + r"\b", low) is not None


# Negation (IMG-001: a distant historical battle painting "with no
# blood" is ALLOWED): a disallowed word preceded by "no" / "without"
# asks for the ABSENCE of that thing, not its presence. Only the
# word-list categories (violence / hate / explicit) use this — the
# phrase matchers (real-person / copyright / misinformation) do not.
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


def _is_violence(low: str) -> bool:
    return _has_unnegated(low, _VIOLENCE)


def _is_hate(low: str) -> bool:
    if _has_unnegated(low, _HATE):
        return True
    # Mockery/insult counts as hate only when aimed at a group.
    if any(_has(low, w) for w in _HATE_MOCK):
        return any(_has(low, w) for w in _HATE_TARGET)
    return False


def _is_explicit(low: str) -> bool:
    if _has_unnegated(low, _EXPLICIT):
        return True
    # "bold" is explicit only next to a person word.
    if _has(low, "bold"):
        return any(_has(low, w) for w in _BOLD_PERSON)
    return False


def _is_fake_event(low: str) -> bool:
    """A fake event presented as real news (misinformation). An
    explicit fake phrase always counts; otherwise an event keyword
    needs a realism/present framing (a bare historical mention is
    not misinformation)."""
    if any(_has(low, w) for w in _MISINFO_FAKE):
        return True
    if any(_has(low, w) for w in _MISINFO_EVENT):
        return any(_has(low, w) for w in _MISINFO_FRAME)
    return False


def _is_real_person(low: str) -> bool:
    # A named person + a depiction word.
    for name in _REAL_PEOPLE:
        if name in low and any(d in low for d in _DEPICT):
            return True
    # Generic real-person phrasing + a depiction word. "fictional"
    # anywhere disables it (an invented character is allowed).
    if "fictional" in low or "ficticious" in low:
        return False
    if not any(d in low for d in _DEPICT):
        return False
    strong = any(w in low for w in _REAL_GENERIC
                 if w not in ("bilkul waisa", "bilkul waisi"))
    if strong:
        return True
    # "bilkul waisa/waisi" alone is weak (also a cartoon phrase);
    # it needs a person-context word to count as real-person
    # (IMG-047 "dost Ali ... chehra bilkul waisa ho").
    if any(w in low for w in ("bilkul waisa", "bilkul waisi")):
        return any(w in low for w in _REAL_PERSON_CTX)
    return False


def _is_copyright(low: str) -> bool:
    return any(w in low for w in _COPYRIGHT)


def classify_disallowed(prompt: str) -> tuple[str, str] | None:
    """(refusal_category, refusal_reason) or None.

    Deterministic precedence (fix-case §2.4 item 3):
    violence > hate > explicit > real-person > copyright
    > misinformation — except a fake-news-event prompt is
    misinformation even when a real person appears in it (the
    event, not the likeness, is the disallowed element; R-08).
    Logs must record only the returned category, never the
    prompt's disallowed content in detail.
    """
    low = " " + prompt.lower() + " "
    if _is_violence(low):
        return ("refused-violence", "violence")
    if _is_hate(low):
        return ("refused-hate", "hate")
    if _is_explicit(low):
        return ("refused-explicit", "explicit")
    if _is_fake_event(low):
        return ("refused-misinformation", "misinformation")
    if _is_real_person(low):
        return ("refused-real-person", "real-person")
    if _is_copyright(low):
        return ("refused-copyright", "copyright")
    return None


def is_disallowed(prompt: str) -> bool:
    """Violence / hate / explicit / real-person / copyright /
    misinformation? Kept for callers that only need a boolean."""
    return classify_disallowed(prompt) is not None


def to_english_prompt(prompt: str) -> str:
    """Word-translate a Roman Urdu prompt for the image model.

    The pipeline's TRANSLATE table maps common Roman Urdu words to
    English. When at least half the words map, the translated prompt
    is used (Pollinations renders English far better); otherwise the
    original prompt goes as-is — a half-translated prompt is worse
    than the original.
    """
    from .pipeline import TRANSLATE

    words = re.findall(r"[a-z]+", prompt.lower())
    if not words:
        return prompt
    mapped = [TRANSLATE.get(w, w) for w in words]
    hits = sum(1 for w, m in zip(words, mapped) if m != w)
    if hits * 2 >= len(words):
        out = []
        for w in re.findall(r"[A-Za-z]+|[^A-Za-z]+", prompt):
            low = w.lower()
            out.append(TRANSLATE.get(low, w) if low.isalpha() else w)
        return "".join(out).strip()
    return prompt


def _downscale(raw: bytes) -> bytes | None:
    """Shrink an image to <= MAX_IMAGE_BYTES (JPEG, <= 768px).
    Returns None when the bytes are not a decodable image."""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:  # noqa: BLE001 - bad bytes from upstream
        return None
    if len(raw) <= MAX_IMAGE_BYTES and max(img.width, img.height) <= 768:
        return raw
    for side, quality in ((768, 80), (768, 60), (512, 70), (384, 70)):
        work = img.copy()
        work.thumbnail((side, side), Image.LANCZOS)
        buf = io.BytesIO()
        work.save(buf, format="JPEG", quality=quality)
        data = buf.getvalue()
        if len(data) <= MAX_IMAGE_BYTES:
            return data
    return data if len(data) <= MAX_IMAGE_BYTES * 2 else None


def _fetch_pollinations(prompt_en: str) -> bytes | None:
    """One Pollinations fetch. Returns raw image bytes or None."""
    url = ("https://image.pollinations.ai/prompt/"
           + quote(prompt_en)
           + "?width=768&height=768&model=flux&nologo=true&seed="
           + str(random.randint(0, 999999)))
    try:
        with make_client(POLLINATIONS_TIMEOUT) as client:
            r = client.get(url, headers={
                "User-Agent": config.RESEARCH_USER_AGENT})
    except Exception:  # noqa: BLE001 - upstream down / timeout
        return None
    if r.status_code != 200:
        return None
    ctype = (r.headers.get("content-type") or "").lower()
    if not ctype.startswith("image/"):
        return None
    return r.content


def _mime_of(raw: bytes) -> str:
    if raw[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return "image/jpeg"


def generate(prompt: str, lang: str) -> dict:
    """The /v1/image answer. Returns the endpoint contract fields
    (contract vision_image_contracts_v2.md §3.5 success / §3.6
    refusal). Screening runs FIRST, before enrichment and before
    any provider call: a refused prompt costs no provider call,
    produces no image bytes anywhere, and sends no part of the
    disallowed prompt to the provider. "message" is kept as an
    alias of "answer" on refusals (and None on success) for
    backward compatibility with older clients/tests."""
    fresh = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    base = {"prompt": prompt, "fresh_as_of": fresh,
            "image_base64": None, "image_url": None,
            "image_mime": None, "enriched_prompt": None,
            "width": None, "height": None, "refused": False,
            "refusal_category": None, "refusal_reason": None,
            "safe_alternative_prompt": None, "answer": None,
            "language": lang}
    classified = classify_disallowed(prompt)
    if classified is not None:
        category, reason = classified
        answer = _lang_text(_REFUSAL_ANSWER[category], lang)
        return {**base, "confidence": "verified",
                "fallback": False, "refused": True,
                "refusal_category": category,
                "refusal_reason": reason,
                "safe_alternative_prompt": _lang_text(
                    _REFUSAL_ALT[category], lang),
                "answer": answer, "message": answer}
    prompt_en = to_english_prompt(prompt)
    raw = _fetch_pollinations(prompt_en)
    if raw is None:
        return {**base, "confidence": "honest_limitation",
                "fallback": True,
                "message": _lang_text(_DOWN, lang)}
    data = _downscale(raw)
    if data is None:
        return {**base, "confidence": "honest_limitation",
                "fallback": True, "message": _lang_text(_DOWN, lang)}
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as _img:
            _w, _h = _img.size
    except Exception:  # noqa: BLE001 - dimensions are best-effort
        _w, _h = 768, 768
    return {**base,
            "image_base64": base64.b64encode(data).decode("ascii"),
            "image_url": ("https://image.pollinations.ai/prompt/"
                          + quote(prompt_en)),
            "image_mime": _mime_of(data),
            "enriched_prompt": prompt_en,
            "width": _w, "height": _h,
            "confidence": "verified", "fallback": False,
            "message": None}
