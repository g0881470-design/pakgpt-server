#!/usr/bin/env python3
"""Issue a PakGPT public API key (owner/admin only — no public
signup exists yet, owner decision D5).

The key is printed ONCE — only its SHA-256 hash is stored in
data/api_keys.json (mode 600), with the developer name, tier and
creation date. To revoke a key, set "disabled": true on its row.

Usage:
    python tools/issue_api_key.py --name "Acme Corp"
    python tools/issue_api_key.py --name "live-verification" --test
"""
import argparse
import hashlib
import json
import os
import secrets
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _keys_path() -> str:
    return os.environ.get("API_KEYS_PATH") or os.path.join(
        ROOT, "data", "api_keys.json")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--name", required=True, help="developer / key name")
    p.add_argument("--test", action="store_true",
                   help="issue a pk_test_ key instead of pk_live_")
    p.add_argument("--tier", default="testing",
                   help="tier label (default: testing)")
    args = p.parse_args()

    prefix = "pk_test_" if args.test else "pk_live_"
    key = prefix + secrets.token_hex(16)
    path = _keys_path()
    data = {"keys": []}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    data.setdefault("keys", []).append({
        "hash": hashlib.sha256(key.encode()).hexdigest(),
        "name": args.name,
        "tier": args.tier,
        "created": date.today().isoformat(),
        "last4": key[-4:],
        "disabled": False,
    })
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.chmod(path, 0o600)
    print("API key issued for:", args.name)
    print("KEY (save it now — it is printed only once, only the hash "
          "is stored):")
    print(key)
    print("Stored as SHA-256 hash in:", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
