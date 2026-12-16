"""Export the dictionary bank for OFFLINE use (owner order 2026-12-16
~23:09 PKT: the dictionary must work offline — the data lives
inside the phone / app).

Outputs (run: python3 scripts/export_dictionary.py):
- data/dictionary.json — the verified bank (every word + meanings
  in 9 languages) in JSON, for the app to bundle inside the APK.
  No network, no key, $0. This file IS the dictionary data.
- data/dictionary_headwords_10k.json — the 10,000 most common
  English words (wordfreq, MIT-licensed frequency list) as the
  growth TARGET, each marked "full" (verified meanings in the
  bank) or "pending". The bank grows row by row towards 10,000,
  then 50,000+, then complete.

The server itself reads app/dictionary.py (the same data); this
export is for the app bundle + the coverage report.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import dictionary as dict_mod  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
LANGS = ("en", "ur", "ur-Latn", "sd", "pa", "ps", "bal", "skr", "bn")


def main():
    os.makedirs(DATA, exist_ok=True)
    words = []
    for row in dict_mod.WORDS:
        entry = {"en": row[0], "gloss": row[1]}
        for code in LANGS[1:]:
            pos = dict_mod._IDX[code]
            if pos < len(row) and row[pos]:
                entry[code] = row[pos]
        words.append(entry)
    cov = dict_mod.coverage()
    out = {
        "version": 1,
        "words": words,
        "coverage": cov,
        "note": ("Own curated data for Pak Nexus AI. "
                 "Sindhi/Punjabi/Pashto/Balochi/Saraiki are in Roman; "
                 "Bengali is in Bengali script."),
    }
    with open(os.path.join(DATA, "dictionary.json"), "w",
              encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    # 10,000-word target list (wordfreq top_n_list, MIT).
    try:
        from wordfreq import top_n_list
        headwords = top_n_list("en", 10000)
    except Exception as exc:  # noqa: BLE001 - wordfreq is a dev-time dep.
        print("wordfreq unavailable, skipping 10k list:", exc)
        headwords = []
    if headwords:
        banked = {row[0] for row in dict_mod.WORDS}
        target = [{"word": w,
                   "status": "full" if w in banked else "pending"}
                  for w in headwords]
        with open(os.path.join(DATA, "dictionary_headwords_10k.json"),
                  "w", encoding="utf-8") as f:
            json.dump({"source": "wordfreq top_n_list('en', 10000) — "
                                 "MIT-licensed frequency list",
                       "total": len(target),
                       "full": sum(1 for t in target
                                   if t["status"] == "full"),
                       "pending": sum(1 for t in target
                                      if t["status"] == "pending"),
                       "words": target}, f, ensure_ascii=False)
        print(f"10k target: {len(target)} words, "
              f"{sum(1 for t in target if t['status'] == 'full')} full, "
              f"{sum(1 for t in target if t['status'] == 'pending')} pending")
    print(f"dictionary.json: {len(words)} words")
    print("coverage:", cov)


if __name__ == "__main__":
    main()
