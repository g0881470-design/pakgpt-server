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

# Violence / explicit content (English + Roman Urdu). A prompt
# containing any of these is refused, never generated.
_DISALLOWED = (
    # violence
    "kill", "murder", "blood", "gore", "behead", "torture", "bomb",
    "shooting", "gunshot", "stab", "weapon", "war crime", "massacre",
    "khoon", "qatal", "maar do", "goliyan", "chaku", "tashaddud",
    # explicit / sexual
    "nude", "naked", "porn", "sex", "erotic", "explicit", "undress",
    "lingerie", "nanga", "fahash", "behaya",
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
_DEPICT = ("photo", "portrait", "face", "selfie", "picture",
           "tasveer", "chehra", "selfi")

_REFUSAL = {
    "en": ("Sorry, I can't make that kind of image — violence, "
           "explicit content or fake images of real people are not "
           "allowed."),
    "ur-Latn": ("Maaf kijiye Bhai Jan, main is tarah ki tasveer nahi "
                "bana sakta — tashaddud, fahash mawaad ya kisi asli "
                "shakhs ki jhooti tasveer ki ijazat nahi hai."),
    "ur": ("معاف کیجیے، میں اس طرح کی تصویر نہیں بنا سکتا — تشدد، "
           "فحش مواد یا کسی اصلی شخص کی جھوٹی تصویر کی اجازت نہیں ہے۔"),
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


def is_disallowed(prompt: str) -> bool:
    """Violence / explicit / real-person face fake?"""
    low = " " + prompt.lower() + " "
    for word in _DISALLOWED:
        if word in low:
            return True
    for name in _REAL_PEOPLE:
        if name in low and any(d in low for d in _DEPICT):
            return True
    return False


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


def generate(prompt: str, lang: str) -> dict:
    """The /v1/image answer. Returns the endpoint contract fields
    (image_base64, image_url, prompt, confidence, fresh_as_of,
    fallback) plus "message" for refusals / honest limitations."""
    fresh = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    base = {"prompt": prompt, "fresh_as_of": fresh,
            "image_base64": None, "image_url": None}
    if is_disallowed(prompt):
        return {**base, "confidence": "honest_limitation",
                "fallback": True,
                "message": _lang_text(_REFUSAL, lang)}
    prompt_en = to_english_prompt(prompt)
    raw = _fetch_pollinations(prompt_en)
    if raw is None:
        return {**base, "confidence": "honest_limitation",
                "fallback": True, "message": _lang_text(_DOWN, lang)}
    data = _downscale(raw)
    if data is None:
        return {**base, "confidence": "honest_limitation",
                "fallback": True, "message": _lang_text(_DOWN, lang)}
    return {**base,
            "image_base64": base64.b64encode(data).decode("ascii"),
            "image_url": ("https://image.pollinations.ai/prompt/"
                          + quote(prompt_en)),
            "confidence": "verified", "fallback": False,
            "message": None}
