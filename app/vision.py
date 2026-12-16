"""POST /v1/vision — photo understanding (Round 2, owner order
2026-12-13 ~20:05 PKT: "camera wala option add hi nahi kiya, ye
bhi add kar do"). The v1.16.15 Android app sends camera/gallery
photos here.

Flow:
1. Decode + validate the image (base64, <= 1MB raw, JPEG/PNG/WebP,
   <= 4000px a side — a decompression-bomb guard).
2. OCR it with Tesseract (no key, no paid service; the binary comes
   from the Dockerfile). If readable text is found, answer ABOUT
   that text — the reading goes through the Quality Check gate, and
   a specific question about the text goes through the normal
   pipeline.
3. No readable text + GROQ_API_KEY present -> the Groq vision model
   (meta-llama/llama-4-scout-17b-16e-instruct, free tier) describes
   the photo. It is told to say when it cannot tell — never guess.
4. No readable text + no key -> the honest limitation, in the
   user's language.

Never invent what is in a photo. Never log image contents or
base64 — only metadata (size bucket, OCR chars, Groq used) leaves
this module, and the caller logs that.
"""

import base64
import binascii
import io
import shutil

from . import config, quality, second_brain

MAX_IMAGE_BYTES = 1_000_000  # raw decoded bytes; larger -> 422
MAX_SIDE_PX = 4000
MIN_OCR_CHARS = 3  # fewer readable chars than this is "no text"

_OCR_INTRO = {
    "en": "The photo says:",
    "ur-Latn": "Photo mein ye likha hai:",
    "ur": "تصویر میں یہ لکھا ہے:",
}

_LIMITATION = {
    "en": ("I can't fully understand this photo yet — send a photo "
           "with text in it and I'll read it for you."),
    "ur-Latn": ("Is photo ko main abhi poori tarah samajh nahi sakta — "
                "photo mein likha text bhej dein to main parh kar "
                "bata dunga."),
    "ur": ("میں اس تصویر کو ابھی پوری طرح سمجھ نہیں سکتا — تصویر میں "
           "لکھا text بھیج دیں تو میں پڑھ کر بتا دوں گا۔"),
}

_VISION_SYSTEM = (
    "You describe photos for Pak Nexus AI, an AI assistant made by The "
    "Unknown Interactive. Describe briefly what is actually visible "
    "in the photo, in the user's language. If you cannot tell what "
    "something is, say so honestly — never guess, never invent "
    "details, people, or text that is not clearly visible."
)


def _lang_text(table: dict, lang: str) -> str:
    return table.get(lang) or table["ur-Latn"]


def decode_image(b64: str):
    """-> (PIL Image or None, error or None).

    error: "not_base64" | "too_large" | "bad_image".
    """
    from PIL import Image

    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        return None, "not_base64"
    if len(raw) > MAX_IMAGE_BYTES:
        return None, "too_large"
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception:  # noqa: BLE001 - any undecodable bytes
        return None, "bad_image"
    if img.format not in ("JPEG", "PNG", "WEBP"):
        return None, "bad_image"
    if img.width > MAX_SIDE_PX or img.height > MAX_SIDE_PX:
        return None, "too_large"
    return img.convert("RGB"), None


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def ocr_text(image) -> str:
    """Readable text in the image, or "".

    English + Urdu traineddata (the Dockerfile installs
    tesseract-ocr-urd too). Small images are upscaled 2x first —
    Tesseract reads big clear text far better. No binary -> "".
    """
    if not ocr_available():
        return ""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return ""
    try:
        work = image.convert("L")
        if max(work.width, work.height) < 1000:
            work = work.resize((work.width * 2, work.height * 2),
                               Image.LANCZOS)
        langs = "eng+urd" if _urd_traineddata() else "eng"
        text = pytesseract.image_to_string(work, lang=langs)
    except Exception:  # noqa: BLE001 - OCR must never crash the endpoint
        return ""
    # Tesseract returns stray single letters and noise on photos
    # without text; keep only lines with a real word in them.
    lines = []
    for line in (text or "").splitlines():
        line = line.strip()
        if len(line) >= 2 and any(ch.isalnum() for ch in line):
            lines.append(line)
    return "\n".join(lines).strip()


def _urd_traineddata() -> bool:
    try:
        import pytesseract
        return "urd" in pytesseract.get_languages()
    except Exception:  # noqa: BLE001
        return False


def _groq_describe(image_b64: str, message: str, lang: str):
    """Groq vision description, or (None, status).

    The image goes as a data-URI image_url part — the same Groq
    chat-completions endpoint the second brain uses. No key ->
    (None, "disabled").
    """
    if not config.GROQ_API_KEY:
        return None, "disabled"
    prompt = message.strip() or "Is photo mein kya hai?"
    messages = [
        {"role": "system", "content": _VISION_SYSTEM},
        {"role": "user", "content": [
            {"type": "text",
             "text": f"[Reply in language: {lang}] {prompt}"},
            {"type": "image_url", "image_url": {
                "url": "data:image/jpeg;base64," + image_b64}},
        ]},
    ]
    return second_brain._groq(messages, config.GROQ_VISION_MODEL)


def answer_vision(image_b64: str, message: str, lang: str) -> dict:
    """The /v1/vision answer. Returns the endpoint contract fields
    (answer, category, confidence, fallback) plus metadata for the
    caller's log (ocr_chars, groq_used, error)."""
    image, error = decode_image(image_b64)
    if error is not None:
        return {"answer": "", "category": "VISION",
                "confidence": "honest_limitation", "fallback": True,
                "ocr_chars": 0, "groq_used": False, "error": error}
    text = ocr_text(image)
    ocr_chars = len(text)
    msg = (message or "").strip()

    # 1. Readable text -> answer about it. A specific question goes
    #    through the normal pipeline (same Quality Check gate); a
    #    generic/no question gets the reading itself, QC-gated as a
    #    direct reading.
    if ocr_chars >= MIN_OCR_CHARS:
        from . import pipeline

        if msg and not _is_generic_photo_question(msg):
            out = pipeline.run(
                f"Photo mein ye likha hai:\n{text}\n\nSawal: {msg}",
                lang, [])
            if out["confidence"] in ("verified", "partial") and \
                    out["answer"] and "Is ka jawab" not in out["answer"]:
                return {"answer": out["answer"], "category": "VISION",
                        "confidence": out["confidence"],
                        "fallback": False, "ocr_chars": ocr_chars,
                        "groq_used": False, "error": None}
        answer = _lang_text(_OCR_INTRO, lang) + "\n" + text
        passed, _, _ = quality.check(
            answer, question=msg or text, language=lang,
            category="VISION", confidence="verified", sources=[],
            origin="conversational", conversational=True)
        if not passed:
            answer = text
        return {"answer": answer, "category": "VISION",
                "confidence": "verified", "fallback": False,
                "ocr_chars": ocr_chars, "groq_used": False,
                "error": None}

    # 2. No text: Groq vision when the key exists.
    if config.GROQ_API_KEY:
        described, status = _groq_describe(image_b64, msg, lang)
        if described:
            passed, _, _ = quality.check(
                described, question=msg or "Is photo mein kya hai?",
                language=lang, category="VISION",
                confidence="verified", sources=[],
                origin="conversational", conversational=True)
            if passed:
                return {"answer": described, "category": "VISION",
                        "confidence": "verified", "fallback": False,
                        "ocr_chars": 0, "groq_used": True,
                        "error": None}
        # Groq failed (quota / http error): fall through to the
        # honest limitation — never a fake description.

    # 3. No text and no vision model: say so honestly.
    return {"answer": _lang_text(_LIMITATION, lang),
            "category": "VISION", "confidence": "honest_limitation",
            "fallback": False, "ocr_chars": 0,
            "groq_used": False, "error": None}


def _is_generic_photo_question(message: str) -> bool:
    low = message.lower()
    return any(p in low for p in (
        "kya likha", "kya hai", "is photo", "is tasveer", "ye kya",
        "what is", "what's in", "what does it say", "read this",
        "parh", "padh", "batao", "samjhao"))
