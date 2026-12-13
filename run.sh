#!/bin/bash
# Run the PakGPT server locally (dev). No secrets needed for S1:
# bundled KB, no second brain, no Firestore.
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
