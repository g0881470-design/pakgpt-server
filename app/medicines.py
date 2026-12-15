"""Medicines knowledge pack (the CACHE for brand-name drug questions).

Pakistani brand names (Azomox, Panadol, Brufen, ...) cannot be bridged to
their generic by any free public source (verified 2026-12-13: Wikipedia,
Wikidata, RxNorm, OpenFDA, epharmacyy, medinzo, oladoc, drugs.com and
DuckDuckGo HTML search all have no Azomox entry). This curated pack is
therefore the ONLY reliable source for brand-name questions — it is a
cache, not a shortcut.

Owner order 2026-12-15 ~22:14 PKT (research OFF in the answer path):
generic-name questions (omeprazole, metformin, losartan, ondansetron,
ibuprofen, amoxicillin, ...) are now answered from this pack too —
detect_medicine() falls back to the entry's `generic` field when no
brand/alias matches. The pack is curated knowledge; a generic that has
NO pack entry still gets the honest limitation (and the learn queue),
never an invented group.

GENERAL INFORMATION ONLY. No dosage instructions anywhere in this module
or in the pack. Every rendered answer carries the doctor/pharmacist
disclaimer. Never invent a dose, never suggest a medicine for a person.
"""
from __future__ import annotations

import json
import os
import re

from . import fuzzy
_DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "medicines.json")

_cache: dict | None = None


def load_pack() -> dict:
    """Load (and cache) the medicines pack."""
    global _cache
    if _cache is None:
        with open(_DATA_PATH, encoding="utf-8") as fh:
            _cache = json.load(fh)
    return _cache


def entries() -> list[dict]:
    return load_pack().get("medicines", [])


def count() -> int:
    return len(entries())


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower()).strip()


def _norm_script(text: str) -> str:
    """Normalize Urdu-script text (keep Arabic-script letters)."""
    return re.sub(r"[^\u0600-\u06ff ]+", " ", text).strip()


def detect_medicine(message: str) -> dict | None:
    """Return the pack entry whose brand name (or alias) appears in the
    message, or None. Word-boundary match, longest key wins (so
    'nuberol forte' beats 'nuberol', 'panadol extra' beats 'panadol').

    Matches BOTH scripts: a Roman Urdu question matches the Latin
    key/aliases, an Urdu-script question matches the entry's `script`
    name (e.g. 'ایزوموکس').

    Generic names are NOT keys, but they DO resolve: when no brand/alias
    matches, the entry's `generic` field is matched instead (owner order
    2026-12-15 ~22:14 PKT, research off — the pack is the curated source
    for generics now). First generic match in pack order wins (so
    "omeprazole" answers from Risek, the first omeprazole entry).
    A generic with no pack entry returns None — honest limitation.
    """
    norm = " " + _norm(message) + " "
    best: dict | None = None
    best_len = 0
    for entry in entries():
        names = [entry["key"]] + list(entry.get("aliases") or [])
        for name in names:
            needle = " " + _norm(name) + " "
            if needle in norm and len(needle) > best_len:
                best = entry
                best_len = len(needle)
    if best is not None:
        return best
    # Generic fallback (research-off design): "omeprazole kis group ki
    # hai?" -> the entry whose generic IS omeprazole (Risek).
    for entry in entries():
        generic = (entry.get("generic") or "").strip().lower()
        if generic and (" " + generic + " ") in norm:
            return entry
    # Spelling tolerance (owner order 2026-12-13 ~20:58 PKT): a typo'd
    # brand name ("Augmentn", "Brufan") still matches its pack entry.
    # Runs ONLY when no exact name matched, so exact behaviour never
    # changes. Single-word names need one fuzzy word match; multi-word
    # names need every word fuzzy-matched. Short names (< 4 letters,
    # e.g. "ORS") never fuzzy-match — a 1-letter typo there is a
    # different word.
    words = _norm(message).split()
    for entry in entries():
        names = [entry["key"]] + list(entry.get("aliases") or [])
        for name in names:
            parts = _norm(name).split()
            if all(any(fuzzy.close_enough(w, p) for w in words)
                   for p in parts) and len(name) > best_len:
                best = entry
                best_len = len(name)
    if best is not None:
        return best
    script_norm = " " + _norm_script(message) + " "
    for entry in entries():
        script = entry.get("script") or ""
        if script and (" " + script + " ") in script_norm:
            return entry
    return None


def render_medicine(entry: dict, lang: str) -> str | None:
    """Render the medicine answer in the reply language.

    THE FOUR-PART MEDICINE STANDARD (owner's order 2026-12-13
    ~19:04 PKT): every medicine answer MUST tell (a) what it is /
    which group, (b) WHY it is used, (c) WHO it is for, (d) a CLEAR
    doctor/pharmacist warning — take ONLY after consulting a doctor.
    General information only, NO dosage anywhere.

    en / ur-Latn / ur: fully rendered. Roman-script Pakistani codes
    (pa-Latn, sd-Latn, ps-Latn, bal-Latn, skr-Latn): Roman Urdu template
    (understood across Pakistan; documented fallback, not claimed as
    native Punjabi/Sindhi/Pashto/Balochi/Saraiki). Native-script Pak
    codes: None (caller falls back to the in-language honest limitation).
    """
    pack = load_pack()
    name = entry["name"]
    generic = entry["generic"]
    if lang == "en":
        return (
            f"{name} is {generic} — a {entry['group']} medicine. "
            f"It is used for {entry['use']}. "
            f"It is for {entry['for']}. {pack['disclaimer_en']}"
        )
    if lang in ("ur-Latn", "pa-Latn", "sd-Latn", "ps-Latn", "bal-Latn", "skr-Latn"):
        return (
            f"{name} {generic} hai — {entry['group_ur']} hai. "
            f"Ye {entry['use_ur']} ke liye use hoti hai. "
            f"Ye un logon ke liye hoti hai {entry['for_ur']}. "
            f"{pack['disclaimer_ur_latn']}"
        )
    if lang == "ur":
        script = entry.get("script") or name
        return (
            f"{script} {generic} ہے — {entry['group_script']} ہے۔ "
            f"یہ {entry['use_script']} کے لیے استعمال ہوتی ہے۔ "
            f"یہ ان لوگوں کے لیے ہے {entry['for_script']}۔ {pack['disclaimer_ur']}"
        )
    return None
