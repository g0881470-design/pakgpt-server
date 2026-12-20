#!/usr/bin/env python3
"""Casual-chat router regression battery (fix/casual-chat-router).

Owner phone failure 2026-12-20 ~07:47-07:48 PKT (app v1.16.30):
  "Pagal hai na tu"            -> film facts "Dil To Pagal Hai 1997 ..."
  "Acha kitni baat"            -> song facts "Gaana: Kitni Azid Baat Hai ..."
  "Mainy Gaana NAHI hy poocha" -> MORE song lyrics
Root cause: no intent classification for casual/social input — the
message fell through to GENERAL_KNOWLEDGE/question (router scored
fallback, conf 0.5) and the research engine live-searched the
song/film title words. learn._is_casual_chat also missed all three,
so the research guard allowed it.

Usage:
    python3 scripts/casual_router_battery.py [base_url] [--out FILE]

40 cases: 34 casual (must get a conversational, in-context reply
with ZERO irrelevant song/film facts and no dead-end) + 6 controls
(factual questions that MUST keep their factual answer — the fix
must not swallow real questions about a film/song/meaning).

A fresh install_id per case: no session-fact bleed between cases.
Correction cases carry the prior turn in `history` (the user is
correcting the song/film dump the app just gave).
"""
import json
import sys
import time
import urllib.request
import uuid

BASE = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else \
    "https://pakgpt-server-production.up.railway.app"
OUT = None
for i, a in enumerate(sys.argv):
    if a == "--out" and i + 1 < len(sys.argv):
        OUT = sys.argv[i + 1]

# Markers of an irrelevant song/film fact dump. A casual reply must
# contain NONE of these (case-insensitive substring match).
FORBIDDEN = (
    "gaana:", "album:", "singer:", "music director:", "lyricist:",
    "yash chopra", "kavita paudwal", "jaswant singh", "kuldeep singh",
    "romantic musical film", "directed, aur produced",
    "likha gaya hai, directed", "album: tareef", "kitni azid baat",
    "dil to pagal hai 1997", "1997 indian hindi",
    # Lyric-dump signatures (the correction itself got MORE lyrics):
    "chand say poocha", "poocha chand", "ali ali", "taray bhi",
    # Music-dump signature: "Sunna <title> ko Spotify par."
    "spotify par",
    # Brand/store web-dump signatures (insult researched as a brand):
    "tapping se link", "link bio", "store near", "explore entire",
    "doomsday collection",
    # Nonsense factual dump for teasing ("Bodh Gaya religious site"):
    "religious site", "pilgrimage ki jagah", "bodh gay",
    # Song-title echo for sarcasm / stitched English dump:
    "wah hussain tera jawab", "wrong answer",
)

DEAD_ENDS = (
    "Samajh nahi aaya",
    "I don't have a verified answer",
    "Is ka jawab mere paas abhi nahi hai",
    "I didn't quite catch that",
    "don't know everything",
)

# History simulating the app having just dumped song facts.
SONG_DUMP_HIST = [
    {"role": "user", "text": "Acha kitni baat"},
    {"role": "assistant", "text": "Gaana: Kitni Azid Baat Hai Album: Tareef "
     "Singer: Kavita Paudwal, Jaswant Singh Music Director: Kuldeep Singh "
     "Lyricist: Zameer. Aur kuch poochna hai?"},
]
FILM_DUMP_HIST = [
    {"role": "user", "text": "Pagal hai na tu"},
    {"role": "assistant", "text": "Dil To Pagal Hai 1997 Indian Hindi - zuban "
     "romantic musical film likha gaya hai, directed, aur produced "
     "Yash Chopra se."},
]

# (message, kind, history, required-substrings-or-None)
# kind "casual": conversational reply, no FORBIDDEN, no DEAD_ENDS.
# kind "factual": answer must contain one of `required`.
CASES = [
    # --- the 3 failing inputs (owner's screenshots) ---
    ("Pagal hai na tu", "casual", [], None),
    ("Acha kitni baat", "casual", [], None),
    ("Mainy Gaana NAHI hy poocha", "casual", SONG_DUMP_HIST, None),
    # --- playful insults / teasing ---
    ("Tu pagal hai", "casual", [], None),
    ("Aby chutiye", "casual", [], None),
    ("Ullu ka pattha", "casual", [], None),
    ("Tu bewakoof hai", "casual", [], None),
    ("Pagal ho gaya hai kya tu", "casual", [], None),
    ("Bakwas band kar", "casual", [], None),
    # --- greetings ---
    ("Salam", "casual", [], None),
    ("Kya haal hai", "casual", [], None),
    ("Assalamualaikum bhai", "casual", [], None),
    # --- "nothing" ---
    ("Nothing", "casual", [], None),
    ("Kuch nahi", "casual", [], None),
    ("Kuch bhi nahi", "casual", [], None),
    # --- corrections (after a dump) ---
    ("Nahi, ye ghalat hai", "casual", FILM_DUMP_HIST, None),
    ("Maine ye nahi poocha", "casual", SONG_DUMP_HIST, None),
    ("Gaana nahi chahiye", "casual", SONG_DUMP_HIST, None),
    ("Ye jawab ghalat hai", "casual", FILM_DUMP_HIST, None),
    # --- topic switches ---
    ("Chhoro, aur sunao", "casual", [], None),
    ("Bas ab ye chhoro", "casual", [], None),
    # --- ambiguous words used casually (pagal / dil / film / gaana) ---
    ("Dil to pagal hai", "casual", [], None),
    ("Mera dil nahi kar raha", "casual", [], None),
    ("Film dekhne ka mood nahi", "casual", [], None),
    # --- sarcasm ---
    ("Wah kya jawab hai", "casual", [], None),
    ("Bohat acha, wah", "casual", [], None),
    # --- one-word inputs ---
    ("Acha", "casual", [], None),
    ("Haan", "casual", [], None),
    ("Theek", "casual", [], None),
    ("Bas", "casual", [], None),
    ("Hmm", "casual", [], None),
    # --- mixed Roman Urdu / English ---
    ("Ok fine", "casual", [], None),
    ("Chalo theek hai", "casual", [], None),
    ("Acha suno", "casual", [], None),
    # --- CONTROLS: real factual questions, must stay factual ---
    ("Dil To Pagal Hai film kab aayi?", "factual", [],
     ("1997",)),
    ("Lahore ki abadi kitni hai?", "factual", [],
     ("13", "1.3", "crore", "million")),
    ("Kitni Azeem Baat Hai gaana kisne gaya?", "factual", [],
     ("Kavita", "Jaswant")),
    ("Pagal ka matlab kya hai?", "factual", [],
     ("matlab", "means", "dimagh", "dimag", "deewana", "mental")),
    ("Mujhe aik gaana sunao", "factual", [],
     ("gaana", "gana", "song", "sun")),
    ("Pakistan ka capital kya hai?", "factual", [],
     ("Islamabad",)),
]


def ask(token, message, history, tries=3):
    """POST /v1/answer; retry on TRANSPORT errors only."""
    last = None
    for _ in range(tries):
        body = json.dumps({"install_id": token, "message": message,
                           "history": history}).encode()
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
    passed = 0
    failed = []
    results = []
    for message, kind, history, required in CASES:
        token = str(uuid.uuid4())
        try:
            data = ask(token, message, history)
        except Exception as e:  # noqa: BLE001 - report, don't crash
            print(f"FAIL {message!r}: request error: {e}")
            failed.append(message)
            results.append({"message": message, "kind": kind,
                            "error": str(e)})
            continue
        ans = data.get("answer", "")
        low = ans.lower()
        problems = []
        if kind == "casual":
            for mark in FORBIDDEN:
                if mark in low:
                    problems.append(f"song/film dump: {mark!r}")
            for dead in DEAD_ENDS:
                if dead in ans:
                    problems.append(f"dead-end: {dead!r}")
            if not ans.strip():
                problems.append("empty answer")
        else:
            if required and not any(r.lower() in low for r in required):
                problems.append(f"missing factual answer {required}")
            if not ans.strip():
                problems.append("empty answer")
        rec = {"message": message, "kind": kind,
               "category": data.get("category"),
               "confidence": data.get("confidence"),
               "answer": ans, "problems": problems}
        results.append(rec)
        if problems:
            print(f"FAIL {message!r}: {'; '.join(problems)} | {ans!r}")
            failed.append(message)
        else:
            print(f"PASS {message!r} "
                  f"[{data.get('category')}/{data.get('confidence')}]: {ans!r}")
            passed += 1
    print(f"\n{passed}/{len(CASES)} passed "
          f"({sum(1 for c in CASES if c[1] == 'casual')} casual, "
          f"{sum(1 for c in CASES if c[1] == 'factual')} controls)")
    if failed:
        print(f"FAILED: {failed}")
    if OUT:
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump({"base": BASE, "passed": passed,
                       "total": len(CASES), "failed": failed,
                       "results": results}, f, ensure_ascii=False,
                      indent=2)
        print(f"results written to {OUT}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
