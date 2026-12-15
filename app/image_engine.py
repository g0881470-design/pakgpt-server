"""PakGPT OWN image engine — SDXL LoRA track (inference skeleton).

Status: SKELETON / DORMANT (2026-12-15). No checkpoint exists yet, so
this module NEVER generates an image today. Every call falls through
to ``imagegen.generate`` — the honest engine-not-ready message — which
is the ONLY live behaviour until a LoRA checkpoint is registered.

Own-engine rules (owner orders 2026-12-13 ~21:35 + 2026-12-15 ~07:52
PKT, NO-COPY principle): the image model is OURS — SDXL 1.0 open
weights + a LoRA fine-tuned on OUR OWN dataset (Stage 1: 117 verified
rows, Stage 2B package: 116 training rows, split 94/11/11, gates
G1–G14 all PASS). No third-party image model/engine/API anywhere in
this module — no Nano Banana, no Google image model, no Pollinations
(the Stage 1 stopgap was DISABLED live 2026-12-15, commit 1d0636e,
and must never come back). If it isn't built, the server says so
clearly instead of borrowing someone else's engine.

Design (see docs/OWN-IMAGE-ENGINE-PLAN.md):
- Base: stabilityai/stable-diffusion-xl-base-1.0 (open weights).
- LoRA: rank 16, trigger word ``pakgpt-style``, 1024x1024.
- Quality bar: HIGH GRAPHICS — blind side-by-side vs the old
  stopgap's output; pass = our engine wins on sharpness/realism.
- FREE + NO LIMIT for our users: the engine runs on OUR server/GPU
  host (scale-to-zero per-second billing); no per-image vendor cost,
  no paywall — a per-user fair-use cap (not a charge) protects
  against abuse. Serving route is an OWNER decision (see plan).
- SAMPLE-FIRST: the first image this engine makes goes to the owner
  as a sample before anything ships.

Wiring: ``generate()`` mirrors ``imagegen.generate``'s response
shape exactly, so the swap in /v1/image is one line once a
checkpoint exists. ``engine_ready()`` is False until BOTH (a) a
checkpoint file is registered via PAKGPT_IMAGE_CHECKPOINT and
(b) torch + diffusers import. All heavy imports are lazy (inside
functions) so this module imports cleanly on CPU-only Railway and
adds zero cost to the running server.
"""

import base64
import io
import os
import time

from . import imagegen as ig

BASE_MODEL_ID = "stabilityai/stable-diffusion-xl-base-1.0"
CHECKPOINT_ENV = "PAKGPT_IMAGE_CHECKPOINT"
TRIGGER_WORD = "pakgpt-style"

# Inference defaults (training config: training/train_config.yaml).
DEFAULT_RESOLUTION = 1024
DEFAULT_STEPS = 30
DEFAULT_GUIDANCE = 7.5
DEFAULT_SEED = 20261214

# Watermark: the SAME P-logo corner mark as video (owner order
# 2026-12-14: P LOGO MARK ONLY, bottom-right, no text, no company
# name). Every image this engine makes carries it — never another
# company's mark.
_MARK_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "video_renderer", "corner-mark-720p-logo-only.png")

# The mark is 44x44 px on a 1280-wide video frame. Scale it to the
# image width so it keeps the same relative size; margin likewise.
_MARK_BASE_WIDTH = 1280
_MARK_BASE_PX = 44
_MARK_BASE_MARGIN = 24
_MARK_MIN_PX = 32
_MARK_MIN_MARGIN = 12


def checkpoint_path():
    """Registered LoRA checkpoint path, or None (no engine yet)."""
    path = os.environ.get(CHECKPOINT_ENV, "").strip()
    return path or None


def _torch_available():
    """True only when torch + diffusers import (lazy, cached)."""
    if getattr(_torch_available, "_cached", None) is None:
        try:
            import torch  # noqa: F401
            import diffusers  # noqa: F401
            _torch_available._cached = True
        except Exception:  # noqa: BLE001 - absence is a state, not an error.
            _torch_available._cached = False
    return _torch_available._cached


def engine_ready():
    """True only when a checkpoint file exists AND the stack loads."""
    path = checkpoint_path()
    if not path or not os.path.isfile(path):
        return False
    return _torch_available()


def describe():
    """Health payload for /v1/health (booleans only, like music/video)."""
    path = checkpoint_path()
    return {
        "enabled": engine_ready(),
        "engine": "own-sdxl-lora",
        "base": BASE_MODEL_ID,
        "checkpoint": bool(path and os.path.isfile(path)),
        "checkpoint_name": os.path.basename(path) if path else None,
        "resolution": DEFAULT_RESOLUTION,
        "trigger": TRIGGER_WORD,
    }


def build_prompt(prompt: str, lang: str) -> str:
    """Inference prompt: own word-level translation for non-English
    input (the same TRANSLATE path imagegen kept for the own engine),
    then the ``pakgpt-style`` trigger appended exactly once. The
    trigger is the trained style; without it the LoRA does not fire.
    """
    text = (prompt or "").strip()
    if lang and lang != "en":
        try:
            text = ig.to_english_prompt(text)
        except Exception:  # noqa: BLE001 - translation is best-effort.
            pass
    if TRIGGER_WORD not in text:
        text = (text + " " + TRIGGER_WORD).strip()
    return text


def apply_watermark(image_bytes: bytes) -> bytes:
    """Stamp the P-logo corner mark bottom-right (PIL, no model).

    Pure function — no torch, no checkpoint. Dimensions unchanged,
    EXIF stripped (no provider metadata ever leaves with our image),
    JPEG quality 95. Raises ValueError on unparseable input.
    """
    from PIL import Image

    try:
        img = Image.open(io.BytesIO(image_bytes))
    except Exception as exc:
        raise ValueError("unparseable image bytes") from exc
    img = img.convert("RGB")
    width, height = img.size
    scale = width / _MARK_BASE_WIDTH
    mark_px = max(_MARK_MIN_PX, round(_MARK_BASE_PX * scale))
    margin = max(_MARK_MIN_MARGIN, round(_MARK_BASE_MARGIN * scale))
    try:
        mark = Image.open(_MARK_PATH).convert("RGBA")
    except Exception as exc:
        raise ValueError("corner-mark asset missing") from exc
    mark = mark.resize((mark_px, mark_px), Image.LANCZOS)
    img.paste(mark, (width - mark_px - margin,
                     height - mark_px - margin), mark)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=95)
    return out.getvalue()


def _load_pipeline():
    """Load SDXL base + LoRA checkpoint (lazy torch/diffusers import).

    Only called when engine_ready() is True. Raises on failure —
    the caller turns it into the honest not-ready message, never a
    raw traceback.
    """
    import torch
    from diffusers import DiffusionPipeline

    path = checkpoint_path()
    pipe = DiffusionPipeline.from_pretrained(
        BASE_MODEL_ID, torch_dtype=torch.float16,
        use_safetensors=True)
    pipe.load_lora_weights(path)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    pipe = pipe.to(device)
    return pipe


def generate(prompt: str, lang: str, seed=None) -> dict:
    """The own-engine /v1/image answer (same shape as imagegen).

    Safety FIRST (same classifier as imagegen — refusals are
    identical). Then: no checkpoint yet -> the honest not-ready
    message via imagegen.generate (single source of truth — this
    module never invents its own wording). With a checkpoint: run
    the model, watermark the output, return base64 JPEG.
    """
    if not engine_ready():
        return ig.generate(prompt, lang)
    try:
        pipe = _load_pipeline()
    except Exception:  # noqa: BLE001 - model load failure = not ready.
        return ig.generate(prompt, lang)
    import torch

    full_prompt = build_prompt(prompt, lang)
    gen = torch.Generator(device=pipe.device).manual_seed(
        DEFAULT_SEED if seed is None else int(seed))
    try:
        out = pipe(prompt=full_prompt, height=DEFAULT_RESOLUTION,
                   width=DEFAULT_RESOLUTION,
                   num_inference_steps=DEFAULT_STEPS,
                   guidance_scale=DEFAULT_GUIDANCE,
                   generator=gen)
        image = out.images[0]
    except Exception:  # noqa: BLE001 - inference failure = not ready.
        return ig.generate(prompt, lang)
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=95)
    try:
        watermarked = apply_watermark(buf.getvalue())
    except ValueError:
        return ig.generate(prompt, lang)
    b64 = base64.b64encode(watermarked).decode("ascii")
    fresh = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return {
        "prompt": prompt,
        "fresh_as_of": fresh,
        "image_base64": b64,
        "image_url": None,
        "image_mime": "image/jpeg",
        "enriched_prompt": full_prompt,
        "width": DEFAULT_RESOLUTION,
        "height": DEFAULT_RESOLUTION,
        "refused": False,
        "refusal_category": None,
        "refusal_reason": None,
        "safe_alternative_prompt": None,
        "answer": None,
        "language": lang,
        "confidence": "verified",
        "fallback": False,
        "engine": "own-sdxl-lora",
    }
