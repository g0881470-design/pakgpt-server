#!/usr/bin/env python3
"""Live casual-battery check against the deployed PakGPT server.

Same 30 cases as tests/test_casual_battery.py, run against the live
Railway URL after every deploy. Usage:

    python3 scripts/casual_battery_live.py [base_url]

Prints PASS/FAIL per case and exits non-zero if any case fails.
Owner phone test 2026-12-14 ~06:05 PKT: "Kia baat hy" got the praise
pool and "Kuch bhii nahii" got the English dead-end — both must be
fixed live before this script can pass.
"""
import json
import sys
import time
import urllib.request
import uuid

BASE = sys.argv[1] if len(sys.argv) > 1 else \
    "https://pakgpt-server-production.up.railway.app"

DEAD_ENDS = (
    "I don't have a verified answer",
    "Is ka jawab mere paas abhi nahi hai",
    "Samajh nahi aaya",
    "I didn't quite catch that",
    "don't know everything",
    "built-in knowledge",
    "tafseel nahi hai",
)

ROMAN_URDU_MARKERS = ("Bhai Jan", "Bataiye", "kya", "theek", "acha",
                      "sunao", "batao", "khayal", "milte")

# (message, expected category, reply must be Roman Urdu)
CASES = [
    ("acha", "CASUAL_CONVERSATION", True),
    ("theek hai", "CASUAL_CONVERSATION", True),
    ("kuch nahi", "CASUAL_CONVERSATION", True),
    ("kuch bhi nahi", "CASUAL_CONVERSATION", True),
    ("kia baat hy", "CASUAL_CONVERSATION", True),
    ("kya haal hai", "GREETING", True),
    ("salam", "GREETING", True),
    ("assalamualaikum", "GREETING", True),
    ("shukriya", "CASUAL_CONVERSATION", True),
    ("bye", "CASUAL_CONVERSATION", False),
    ("Allah Hafiz", "CASUAL_CONVERSATION", True),
    ("han", "CASUAL_CONVERSATION", True),
    ("nahi", "CASUAL_CONVERSATION", True),
    ("sahi", "CASUAL_CONVERSATION", True),
    ("ok", "CASUAL_CONVERSATION", False),
    ("good", "CASUAL_CONVERSATION", False),
    ("theek", "CASUAL_CONVERSATION", True),
    ("bas", "CASUAL_CONVERSATION", True),
    ("kuch nahi bas", "CASUAL_CONVERSATION", True),
    ("kya kar rahe ho", "CASUAL_CONVERSATION", True),
    ("sunao", "CASUAL_CONVERSATION", True),
    ("bolo", "CASUAL_CONVERSATION", True),
    ("ji", "CASUAL_CONVERSATION", True),
    ("haan ji", "CASUAL_CONVERSATION", True),
    ("kya baat hai", "CASUAL_CONVERSATION", True),
    ("Kuch bhii nahii", "CASUAL_CONVERSATION", True),
    ("kuch nahi hai", "CASUAL_CONVERSATION", True),
    ("kya baat hy", "CASUAL_CONVERSATION", True),
    ("kuch bhi nahi hai", "CASUAL_CONVERSATION", True),
    ("khuda hafiz", "CASUAL_CONVERSATION", True),
]


def ask(token, message, tries=3):
    """POST /v1/answer with a retry on TRANSPORT errors only — the
    Railway endpoint drops a connection now and then under a burst of
    requests (a dropped connection is not a wrong answer, and every
    dropped case passed on immediate retry in the 2026-12-14 live
    runs). An answer failure is never retried."""
    last = None
    for _ in range(tries):
        body = json.dumps({"install_id": token, "message": message,
                           "history": []}).encode()
        req = urllib.request.Request(
            f"{BASE}/v1/answer", data=body, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:  # noqa: BLE001 - transport error, retry
            last = e
            time.sleep(2)
    raise last


def main():
    token = str(uuid.uuid4())
    passed = 0
    failed = []
    replies = {}
    for message, category, roman in CASES:
        try:
            data = ask(token, message)
        except Exception as e:  # noqa: BLE001 - report, don't crash
            print(f"FAIL {message!r}: request error: {e}")
            failed.append(message)
            continue
        ans = data.get("answer", "")
        replies[message] = ans
        problems = []
        if data.get("category") != category:
            problems.append(f"category={data.get('category')}")
        if data.get("confidence") != "verified":
            problems.append(f"confidence={data.get('confidence')}")
        for dead in DEAD_ENDS:
            if dead in ans:
                problems.append(f"dead-end: {dead!r}")
        if roman and not any(m in ans for m in ROMAN_URDU_MARKERS):
            problems.append("reply not Roman Urdu")
        if problems:
            print(f"FAIL {message!r}: {'; '.join(problems)} | {ans!r}")
            failed.append(message)
        else:
            print(f"PASS {message!r}: {ans!r}")
            passed += 1
    print(f"\n{passed}/{len(CASES)} passed")
    if failed:
        print(f"FAILED: {failed}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
