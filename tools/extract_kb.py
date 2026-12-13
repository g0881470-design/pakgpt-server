r"""Extract the on-device KB tables (ENTRIES, MORE_ENTRIES..12) from
PakGptApi.java into data/kb.json. Read-only on the Android project.
Java string literals are unescaped (backslash escapes and unicode escapes)."""
import json, re, sys
from pathlib import Path

SRC = Path.home() / "workspace/apk-build/pakgpt-native/app/src/main/java/com/unknowninteractive/pakgpt/PakGptApi.java"
OUT = Path(__file__).resolve().parent.parent / "data" / "kb.json"

def unescape_java(s: str) -> str:
    out = []
    i = 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            n = s[i + 1]
            if n == "n": out.append("\n"); i += 2
            elif n == "t": out.append("\t"); i += 2
            elif n == "r": out.append("\r"); i += 2
            elif n == '"': out.append('"'); i += 2
            elif n == "\\": out.append("\\"); i += 2
            elif n == "'": out.append("'"); i += 2
            elif n == "u" and i + 5 < len(s):
                try: out.append(chr(int(s[i+2:i+6], 16)))
                except ValueError: out.append(s[i:i+6])
                i += 6
            else: out.append(n); i += 2
        else:
            out.append(c); i += 1
    return "".join(out)

PAIR = re.compile(r'\{\s*"((?:\\.|[^"\\])*)"\s*,\s*"((?:\\.|[^"\\])*)"\s*\}')

text = SRC.read_text(encoding="utf-8")
entries, seen = [], set()
for m in PAIR.finditer(text):
    trig = unescape_java(m.group(1)).strip()
    ans = unescape_java(m.group(2)).strip()
    if not trig or not ans:
        continue
    key = trig.lower()
    if key in seen:
        continue
    seen.add(key)
    entries.append({"trigger": trig, "answer": ans})

OUT.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"extracted {len(entries)} unique KB entries -> {OUT}")
