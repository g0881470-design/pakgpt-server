"""Invisible doctor (standing requirement #39, owner order 2026-12-14).

Detected from plain chat text only — no button, no "doctor mode", no UI.
Symptom reports ("mujhe bukhar hai") get follow-up questions + basic
advice + tests + general medicine info (NEVER dosage). Emergencies
(chest pain, breathlessness, unconscious, bleeding, sugar crisis) get
the 1122-first-line + first-aid steps. Every answer ends with the
physical-doctor guardrail. General health information only, never a
certain diagnosis, never a replacement for a real doctor.

Definition questions ("typhoid kya hai?") do NOT fire the doctor — they
go to KB/research as before. General-info topics (keto, autophagy) fire
even on "kya hai?" — that IS how those topics are asked.
"""
from __future__ import annotations

import json
import os
import re

_DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "doctor.json")

_cache: dict | None = None

# Definition-question phrases: a "kya hai?" question wants a definition,
# not a symptom consultation. (General-info entries bypass this guard.)
_DEFINITION_RES = [
    re.compile(r"\bkya hai\b"),
    re.compile(r"\bkya hota hai\b"),
    re.compile(r"\bkya hoti hai\b"),
    re.compile(r"\bke baare mein\b"),
    re.compile(r"\bwhat is\b"),
    re.compile(r"\bwhat are\b"),
    re.compile(r"\btell me about\b"),
]

# Sugar reading >= 300 with no other signal is a crisis, not a routine
# high-sugar question ("meri sugar 450 hai").
_SUGAR_NUMBER_RE = re.compile(r"\bsugar\s+(\d{3,})\b")

# Dosage tokens the battery (and this module's own self-check) forbids in
# any doctor answer. "mg" / "khurak" / "dose" / "tablet ... kha" must
# never appear in a rendered doctor answer.
DOSAGE_TOKENS = [" mg", "mg ", "khurak", "dose", "din mein 3", "din mein 2",
                 "har 6 ghante", "har 8 ghante", "chamach", "tablet kha",
                 "goli kha", "capsule kha"]


def load_pack() -> dict:
    """Load (and cache) the doctor entries pack."""
    global _cache
    if _cache is None:
        with open(_DATA_PATH, encoding="utf-8") as fh:
            _cache = json.load(fh)
    return _cache


def entries() -> list[dict]:
    return load_pack().get("entries", [])


def count() -> int:
    return len(entries())


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower()).strip()


def _is_definition_question(message: str) -> bool:
    low = " " + _norm(message) + " "
    return any(rx.search(low) for rx in _DEFINITION_RES)


def _best_match(message: str, kind: str) -> dict | None:
    """Longest match-phrase wins (same rule as medicines.detect_medicine)."""
    norm = " " + _norm(message) + " "
    best: dict | None = None
    best_len = 0
    for entry in entries():
        if entry.get("kind") != kind:
            continue
        for phrase in entry.get("match") or []:
            needle = " " + _norm(phrase) + " "
            if needle in norm and len(needle) > best_len:
                best = entry
                best_len = len(needle)
    return best


def detect_emergency(message: str) -> dict | None:
    """Emergency entry for the message, or None. Definition questions
    ("heart attack kya hai?") do NOT fire — they want a definition."""
    if _is_definition_question(message):
        return None
    m = _SUGAR_NUMBER_RE.search(_norm(message or ""))
    if m and int(m.group(1)) >= 300:
        for entry in entries():
            if entry.get("key") == "sugar_crisis":
                return entry
    return _best_match(message, "emergency")


def detect_symptom(message: str) -> dict | None:
    """Symptom entry for the message, or None. Definition questions do
    NOT fire. General-info topics (keto/autophagy) are NOT symptoms —
    they are handled by detect_general."""
    if _is_definition_question(message):
        return None
    return _best_match(message, "symptom")


def detect_general(message: str) -> dict | None:
    """General-info entry (keto, autophagy). Fires even on 'kya hai?' —
    that is how these topics are asked."""
    return _best_match(message, "general")


def detect(message: str) -> dict | None:
    """Emergency first, then symptom, then general. None = not a
    doctor input; the pipeline continues unchanged."""
    entry = detect_emergency(message)
    if entry is not None:
        return entry
    entry = detect_symptom(message)
    if entry is not None:
        return entry
    return detect_general(message)


def render(entry: dict, lang: str) -> str | None:
    """Render the entry in the reply language, with the guardrail.

    en / ur-Latn / Roman-script Pak codes: fully rendered. ur (script):
    None — v1 has no script answers, so the caller falls back to the
    existing path instead of serving a wrong-language doctor answer.
    Emergency answers start with the 1122 first line.
    """
    pack = load_pack()
    roman = lang in ("ur-Latn", "pa-Latn", "sd-Latn", "ps-Latn",
                     "bal-Latn", "skr-Latn")
    if lang == "en":
        body = entry.get("answer_en") or ""
        first = pack.get("emergency_first_en") or ""
        guard = pack.get("guardrail_en") or ""
    elif roman:
        body = entry.get("answer_ur_latn") or ""
        first = pack.get("emergency_first_ur_latn") or ""
        guard = pack.get("guardrail_ur_latn") or ""
    else:
        return None
    if not body:
        return None
    if entry.get("kind") == "emergency":
        text = f"{first} {body} {guard}"
    else:
        text = f"{body} {guard}"
    return text


def self_check() -> list[str]:
    """Assert every entry renders cleanly: guardrail present, no dosage
    tokens, emergency first line present. Returns a list of problems
    (empty = clean). Used by tests and the staging battery runner."""
    problems: list[str] = []
    pack = load_pack()
    for entry in entries():
        for lang in ("ur-Latn", "en"):
            text = render(entry, lang)
            if not text:
                problems.append(f"{entry['key']}/{lang}: no render")
                continue
            guard = (pack.get("guardrail_ur_latn") if lang == "ur-Latn"
                     else pack.get("guardrail_en")) or ""
            if guard not in text:
                problems.append(f"{entry['key']}/{lang}: guardrail missing")
            low = " " + text.lower() + " "
            for tok in DOSAGE_TOKENS:
                if tok in low:
                    problems.append(
                        f"{entry['key']}/{lang}: dosage token {tok!r}")
            if entry.get("kind") == "emergency":
                first = (pack.get("emergency_first_ur_latn")
                         if lang == "ur-Latn"
                         else pack.get("emergency_first_en")) or ""
                if not text.startswith(first):
                    problems.append(
                        f"{entry['key']}/{lang}: 1122 not first line")
                if "1122" not in text.split(".")[0] and \
                        "1122" not in text[:80]:
                    problems.append(
                        f"{entry['key']}/{lang}: 1122 not in first line")
    return problems
