# PakGPT server — Docker image (design §7.1: plain Docker, portable,
# no vendor lock-in; a free-tier change means a redeploy, not a rewrite).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY data/kb.json ./data/kb.json

# No secrets are copied into the image. Keys come from the host's
# environment at runtime (Render/Cloud Run secret management).
# The service-account file (if Firestore is enabled) is mounted by the
# host, never baked into the image.

EXPOSE 8000

# Single worker fits Render Free (0.1 CPU / 512 MB).
# Render (and most hosts) assign the port via $PORT — bind to it, default 8000 locally.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
