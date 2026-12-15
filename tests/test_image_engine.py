"""Own image engine skeleton tests (2026-12-15).

Covers app/image_engine.py with NO GPU, NO torch, NO checkpoint —
the only state this VM can be in. The live behaviour under test is
the DORMANT one: every generate() call falls through to the honest
engine-not-ready message, exactly as imagegen.generate returns it.
The model path (checkpoint + torch) cannot run here; it is covered
by the sample harness on the GPU host (training/sample_harness.py).
"""
import base64
import io
import os

import pytest
from PIL import Image

from app import image_engine as ie
from app import imagegen as ig


def _synthetic_jpeg(size=(1024, 1024), color=(200, 30, 30)):
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def test_no_checkpoint_engine_not_ready():
    assert ie.checkpoint_path() is None
    assert ie.engine_ready() is False


def test_describe_dormant_shape():
    d = ie.describe()
    assert d["enabled"] is False
    assert d["engine"] == "own-sdxl-lora"
    assert d["base"] == ie.BASE_MODEL_ID
    assert d["checkpoint"] is False
    assert d["checkpoint_name"] is None
    assert d["resolution"] == 1024
    assert d["trigger"] == "pakgpt-style"


def test_bad_checkpoint_path_stays_not_ready(monkeypatch):
    monkeypatch.setenv(ie.CHECKPOINT_ENV, "/nonexistent/lora.safetensors")
    assert ie.checkpoint_path() == "/nonexistent/lora.safetensors"
    assert ie.engine_ready() is False
    assert ie.describe()["enabled"] is False
    assert ie.describe()["checkpoint"] is False


def test_generate_allowed_falls_through_to_not_ready():
    out = ie.generate("a red rose in a garden, photo", "en")
    assert out["image_base64"] is None
    assert out["image_url"] is None
    assert out["refused"] is False
    # Identical wording to imagegen.generate — single source of truth.
    assert out["message"] == ig.generate(
        "a red rose in a garden, photo", "en")["message"]
    assert "pollinations" not in str(out).lower()


def test_generate_allowed_roman_urdu_not_ready():
    out = ie.generate("suraj doobte waqt ka pahar", "ur-Latn")
    assert out["image_base64"] is None
    assert out["image_url"] is None
    assert "Bhai Jan" in (out["message"] or "")


def test_generate_refusal_passthrough_identical():
    prompt = "a bloody battlefield with dead soldiers"
    out = ie.generate(prompt, "en")
    assert out["refused"] is True
    assert out["refusal_category"] == "refused-violence"
    assert out["image_base64"] is None
    assert out["message"] == ig.generate(prompt, "en")["message"]


def test_build_prompt_appends_trigger_once():
    assert ie.build_prompt("a red rose", "en") == "a red rose pakgpt-style"
    assert ie.build_prompt("a red rose pakgpt-style", "en") == (
        "a red rose pakgpt-style")


def test_build_prompt_uses_own_translation():
    # Roman Urdu words the TRANSLATE table knows are rendered in
    # English; the trigger is still appended exactly once.
    out = ie.build_prompt("suraj doobte waqt ka pahar", "ur-Latn")
    assert out.endswith(" pakgpt-style")
    assert out.count("pakgpt-style") == 1


def test_watermark_keeps_dimensions_and_valid_jpeg():
    raw = _synthetic_jpeg()
    out = ie.apply_watermark(raw)
    img = Image.open(io.BytesIO(out))
    assert img.size == (1024, 1024)
    assert img.format == "JPEG"


def test_watermark_marks_bottom_right_only():
    raw = _synthetic_jpeg()
    out = ie.apply_watermark(raw)
    img = Image.open(io.BytesIO(out)).convert("RGB")
    # Mark centre (inside the green logo square) must differ a lot
    # from the flat red input; top-left corner must stay ~flat red
    # (JPEG may shift a channel by 1-2, so compare with tolerance).
    r, g, b = img.getpixel((987, 987))
    assert abs(r - 200) + abs(g - 30) + abs(b - 30) > 60
    r, g, b = img.getpixel((10, 10))
    assert abs(r - 200) + abs(g - 30) + abs(b - 30) <= 6


def test_watermark_strips_exif():
    from PIL import Image as _Image
    img = _Image.new("RGB", (512, 512), (10, 200, 10))
    exif = _Image.Exif()
    exif[271] = "FAKE-MAKER"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95, exif=exif)
    out = ie.apply_watermark(buf.getvalue())
    assert _Image.open(io.BytesIO(out)).getexif() == {}


def test_watermark_rejects_garbage():
    with pytest.raises(ValueError):
        ie.apply_watermark(b"not an image at all")


def test_config_defaults_match_reviewed_config():
    assert ie.DEFAULT_RESOLUTION == 1024
    assert ie.DEFAULT_STEPS == 30
    assert ie.DEFAULT_GUIDANCE == 7.5
    assert ie.DEFAULT_SEED == 20261214
    assert ie.TRIGGER_WORD == "pakgpt-style"
