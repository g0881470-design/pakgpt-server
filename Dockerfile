# PakGPT server — Docker image (design §7.1: plain Docker, portable,
# no vendor lock-in; a free-tier change means a redeploy, not a rewrite).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Vision (Round 2): Tesseract OCR for /v1/vision — no key, no paid
# service. eng is the default; urd reads Urdu-script text in photos.
# Video (owner order 2026-12-14 ~12:41 PKT): ffmpeg encodes the own
# code renderer's frames (H.264) and burns in the logo watermark.
RUN apt-get update -qq && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-urd ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY app/ ./app/
COPY data/ ./data/
COPY scripts/assemble_fasih_model.sh ./scripts/assemble_fasih_model.sh

# Server TTS (owner order 2026-12-16 ~06:57 PKT): the Fasih ONNX
# model ships split into 8 MB chunks (the GitHub API refuses a
# single 63 MB blob) — reassemble it here and verify the SHA256
# of the APK's exact model file. A mismatch fails the build.
# piper-tts bundles its own espeak-ng data + bridge .so, so no
# system espeak-ng package is needed.
RUN sh scripts/assemble_fasih_model.sh && rm -f app/voice_models/fasih/ur_PK-fasih-medium.onnx.part-*

# Round 2 cold-start cheap win (measured 2026-12-13): importing
# app.main costs ~0.92s with cold bytecode, ~0.43s with it (the
# uvicorn time-to-first-health-response drops from ~1.09s to
# ~0.5s). Pre-compile so the container does not pay the compile cost
# on every cold start. Honest note: this is ~0.5s of a ~20s Railway
# free-tier cold start — the other ~19s is Railway container boot /
# scheduling, which no code change on the free tier can remove. The
# only true fix is an always-on tier (Railway Hobby $5/month,
# includes $5 usage — NEVER buy without the owner's explicit
# approval). PYTHONDONTWRITEBYTECODE only stops WRITES at runtime;
# pre-compiled .pyc files are still READ.
RUN python -m compileall -q app

# No secrets are copied into the image. Keys come from the host's
# environment at runtime (Render/Cloud Run secret management).
# The service-account file (if Firestore is enabled) is mounted by the
# host, never baked into the image.

EXPOSE 8000

# Single worker fits Render Free (0.1 CPU / 512 MB).
# Render (and most hosts) assign the port via $PORT — bind to it, default 8000 locally.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
