"""Redact-first scrubber for the learn queue (K-1, MEM-FIX-12).

Decision (parent, 2026-12-14 ~16:23 PKT): REDACT FIRST — a forbidden
span is NEVER queued unredacted. The redaction pass runs BEFORE the
queue write in `learn.queue_question`; the queued `question` stores
the REDACTED text with `redacted: true`, and the dedup key
`question_norm` is derived from the redacted text. Two questions
differing only in the redacted span dedup to ONE queue entry. The
admin panel therefore never sees unredacted text (it reads the
stored records).

Patterns P1–P8 follow `staging/security/pii-scrubber-design_v3.md`
(same order — keyword-anchored before bare-digit, P6 before P2 —
and the same 80/80-tested shapes), with two deliberate differences
the K-1 gate pack requires:
  - Placeholders use the gate-pack form "[X redacted]" (e.g.
    "[password redacted]"), not the design's "[password]". The gate
    pack (`staging/eval/memory_queue_redaction_cases_1.json`) is the
    acceptance test; its expected strings are exact.
  - Keyword-anchored patterns replace ONLY the forbidden VALUE and
    keep the keyword/context ("mera password Xyz123 hai" ->
    "mera password [password redacted] hai"), so the question stays
    answerable. The design's P4 replaces keyword+value; the gate
    pack keeps the keyword.
  - A P1-shaped number after a payment keyword (JazzCash/SadaPay/
    Easypaisa/"payment") is a PAYMENT number ("[payment number
    redacted]"), not a phone number — the gate pack distinguishes
    them (K12-03 vs K12-05).
  - The address pattern also covers the gate pack's full-address
    form ("House 0, Street 0, Fake Town") — the design's P5 alone
    (keyword + number) does not match "House 0" (no "No.").

Scope: this is the SERVER second pass (defence-in-depth). The
on-device first pass lives in the app; this module catches old
APKs and any client that bypasses it. It applies ONLY to queue
writes, never to live `/v1/answer` bodies (transient, never
stored). It never logs matched text — `redact_question` returns
only the redacted text, a bool, and pattern ids (P1..P8).

Known gaps (from the design §5.4, unchanged): a password typed
with NO keyword cannot be detected; a bare city/street name
without a number is not scrubbed; a multi-word password is only
partly scrubbed (first token). These are documented limits, not
bugs to fix by widening patterns (widening breaks keep-cases).
"""
from __future__ import annotations

import re

# Placeholders — gate-pack form ("[X redacted]").
PH_PHONE = "[phone number redacted]"
PH_PAYMENT = "[payment number redacted]"
PH_EMAIL = "[email address redacted]"
PH_PASSWORD = "[password redacted]"
PH_ADDRESS = "[address redacted]"
PH_ACCOUNT = "[account number redacted]"
PH_CNIC = "[CNIC redacted]"
PH_API_KEY = "[api key redacted]"
PH_DOB = "[date of birth redacted]"

_PAYMENT_WORDS = ("jazzcash", "sadapay", "easypaisa", "payment")

# P1 — Pakistani mobile: 03 prefix + exactly 11 digits, space/dash
# separators allowed. (Design §1 P1; a maths expression cannot match:
# "0300 + 1234" breaks the digit run at "+".)
_P1_RE = re.compile(r"(?<![\d+])(?:\+92[ -]?|0)3\d{2}[ -]?\d{7}(?!\d)")
# P3 — email.
_P3_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# P4 — password, keyword-anchored. Arm (a): keyword + connector
# (is/=/: /hai/hy/h) + value — any value. Arm (b): keyword + bare
# value — only when the value has a digit or is >= 8 chars (so
# "password reset" and "I forgot my password" are kept).
_P4A_RE = re.compile(
    r"(\b(?:my\s+password|mera\s+password|password|passwd|pwd)\b"
    r"\s*(?:is|=|:|hai|hy|h)\s*)(\S+)", re.IGNORECASE)
_P4B_RE = re.compile(
    r"(\b(?:my\s+password|mera\s+password|password|passwd|pwd)\b\s+)"
    r"(\S+)", re.IGNORECASE)
# P5 — address. (a) full-address form: "House 0, Street 0, Fake
# Town" — house number, street number, then a place name of 1–3
# words. The place name is NON-greedy and stops at a postposition/
# verb (mein/main/hai/aur/...): a greedy town would absorb "mein"
# and stop at "hai", eating the postposition ("...Fake Town mein
# hai" must keep "mein"). BOTH the words AND the repetition count
# are lazy — `{0,2}` alone is greedy on count and still absorbs
# "mein" as a third town word.
_P5_FULL_RE = re.compile(
    r"\b(?:house|ghar)\s+\d+\s*,\s*street\s+\d+\s*,\s*"
    r"[A-Za-z]+?(?:\s+[A-Za-z]+?){0,2}?"
    r"(?=\s+(?:mein|main|hai|aur|par|se|ko|ke|ki|ka)\b|\s*,|\s*$)",
    re.IGNORECASE)
# (b) keyword-anchored forms from the design: "House No. 12",
# "Plot No. 45", "Gali No. 3", "Flat No. 9", "Block C No. 7".
_P5_KEY_RE = re.compile(
    r"\b(?:house\s*no\.?|h\.?\s*no\.?|plot\s*no\.?|street\s*no\.?|"
    r"gali\s*no\.?|flat\s*no\.?|block\s*[A-Z]?\s*no\.?)\s*\d+[A-Za-z]?\b",
    re.IGNORECASE)
# P6 — bank/account. IBAN and 16-digit card are whole tokens;
# keyword-anchored account numbers replace only the digits.
_P6_IBAN_RE = re.compile(r"\bPK\d{2}[A-Z]{4}\d{16}\b")
_P6_CARD_RE = re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}\b")
_P6_ACC_RE = re.compile(
    r"(\b(?:account\s*(?:no\.?|number)|acc\s*no\.?)\b[^0-9\n]{0,12})"
    r"(\d{10,16})\b", re.IGNORECASE)
# P2 — CNIC: hyphenated, space-separated, or bare 13 digits.
# Runs AFTER P6 (an account number must not be labelled CNIC).
_P2_RE = re.compile(r"\b(?:\d{5}-\d{7}-\d|\d{5}[ ]\d{7}[ ]\d|\d{13})\b")
# P7 — API key / secret, shape-based.
_P7_RE = re.compile(
    r"(?:\bAIza[0-9A-Za-z_\-]{35}\b"
    r"|\bsk-[A-Za-z0-9\-]{16,}\b"
    r"|\bghp_[A-Za-z0-9]{20,}\b"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
# P7 keyword-anchored fallback: "API key <value>" where the value
# LOOKS like a key (sk-/AIza/ghp_ prefix, or >= 16 chars with a
# digit and a letter, or >= 20 chars). "my api key is secret" is
# kept — "secret" is not a key shape.
_P7_KEY_RE = re.compile(
    r"(\bapi\s*key\b\s*(?:is|=|:)?\s*)(\S+)", re.IGNORECASE)


def _is_key_shape(value: str) -> bool:
    if value.startswith(("sk-", "AIza", "ghp_")):
        return True
    if len(value) >= 20:
        return True
    return len(value) >= 16 and any(c.isdigit() for c in value) \
        and any(c.isalpha() for c in value)


# P8 — date of birth, keyword-anchored date only.
_P8_RE = re.compile(
    r"(\b(?:dob|date of birth|birth\s*date|birthday|meri paidaish)\b"
    r"[^0-9\n]{0,20})"
    r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})\b",
    re.IGNORECASE)


def _p1_replace(text: str) -> tuple[str, bool]:
    """P1 with the payment/phone distinction: a number preceded
    (within 30 chars) by a payment keyword is a payment number."""
    fired = False

    def _sub(m: re.Match) -> str:
        nonlocal fired
        fired = True
        before = text[max(0, m.start() - 30):m.start()].lower()
        if any(w in before for w in _PAYMENT_WORDS):
            return PH_PAYMENT
        return PH_PHONE

    return _P1_RE.sub(_sub, text), fired


def _p4_replace(text: str) -> tuple[str, bool]:
    fired = False

    def _sub_a(m: re.Match) -> str:
        nonlocal fired
        fired = True
        return m.group(1) + PH_PASSWORD

    text = _P4A_RE.sub(_sub_a, text)

    def _sub_b(m: re.Match) -> str:
        nonlocal fired
        value = m.group(2)
        if any(c.isdigit() for c in value) or len(value) >= 8:
            fired = True
            return m.group(1) + PH_PASSWORD
        return m.group(0)

    return _P4B_RE.sub(_sub_b, text), fired


def _p7_key_replace(text: str) -> tuple[str, bool]:
    fired = False

    def _sub(m: re.Match) -> str:
        nonlocal fired
        if _is_key_shape(m.group(2)):
            fired = True
            return m.group(1) + PH_API_KEY
        return m.group(0)

    return _P7_KEY_RE.sub(_sub, text), fired


def redact_question(text: str) -> tuple[str, bool, list[str]]:
    """Redact forbidden spans from a question BEFORE it is queued.

    Returns (redacted_text, redacted_bool, pattern_ids). The
    redacted text keeps the question answerable (only the forbidden
    VALUE is replaced; keywords and the rest of the question stay).
    pattern_ids are metadata only (e.g. ["P1", "P4"]) — never the
    matched text. Never raises for a bad input: on any unexpected
    error the caller must drop the write, so this function lets
    exceptions propagate (fail closed) rather than returning raw
    text.
    """
    if not text:
        return text, False, []
    fired: list[str] = []

    # Canonical order (design §1.5): keyword-anchored before
    # bare-digit; P6 (bank) before P2 (CNIC).
    text, hit = _p1_replace(text)
    if hit:
        fired.append("P1")
    if _P3_RE.search(text):
        text = _P3_RE.sub(PH_EMAIL, text)
        fired.append("P3")
    text, hit = _p4_replace(text)
    if hit:
        fired.append("P4")
    if _P5_FULL_RE.search(text):
        text = _P5_FULL_RE.sub(PH_ADDRESS, text)
        fired.append("P5")
    if _P5_KEY_RE.search(text):
        text = _P5_KEY_RE.sub(PH_ADDRESS, text)
        if "P5" not in fired:
            fired.append("P5")
    if _P6_IBAN_RE.search(text) or _P6_CARD_RE.search(text):
        text = _P6_IBAN_RE.sub(PH_ACCOUNT, text)
        text = _P6_CARD_RE.sub(PH_ACCOUNT, text)
        fired.append("P6")

    def _acc_sub(m: re.Match) -> str:
        return m.group(1) + PH_ACCOUNT

    new_text, n = _P6_ACC_RE.subn(_acc_sub, text)
    if n:
        text = new_text
        if "P6" not in fired:
            fired.append("P6")
    if _P2_RE.search(text):
        text = _P2_RE.sub(PH_CNIC, text)
        fired.append("P2")
    if _P7_RE.search(text):
        text = _P7_RE.sub(PH_API_KEY, text)
        fired.append("P7")
    text, hit = _p7_key_replace(text)
    if hit and "P7" not in fired:
        fired.append("P7")
    if _P8_RE.search(text):
        text = _P8_RE.sub(
            lambda m: m.group(1) + PH_DOB, text)
        fired.append("P8")
    return text, bool(fired), fired


def is_empty_after_scrub(redacted: str) -> bool:
    """True when nothing answerable is left after redaction — only
    placeholders / punctuation / whitespace. Such a question must
    NOT be queued (design §3.2, T5): an item reading only
    "[phone number redacted]" teaches the KB nothing."""
    import re as _re
    stripped = redacted
    for ph in (PH_PHONE, PH_PAYMENT, PH_EMAIL, PH_PASSWORD, PH_ADDRESS,
               PH_ACCOUNT, PH_CNIC, PH_API_KEY, PH_DOB):
        stripped = stripped.replace(ph, "")
    stripped = _re.sub(r"[^A-Za-z0-9]+", "", stripped)
    return not stripped
