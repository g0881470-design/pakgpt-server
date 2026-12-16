"""Security helpers — PakGPT server (design §7.4).

- Prompt-injection guard: fetched webpages are DATA, never instructions.
  HTML is stripped; sentences that look like instructions are dropped;
  page text can never override the system instruction.
- Input validation + size caps (contract).
- Per-token / per-IP rate limiting (in-memory; single instance, S1).
- Token format validation: per-install anonymous token only.
- Metadata-only logging: never log message text, keys, or tokens.
"""
import re
import time
import uuid
from collections import defaultdict

# Sentences that look like injected instructions — dropped from any
# fetched page before the text is used (design §7.4).
_INSTRUCTION_PATTERNS = [
    r"ignore (all |any |the |previous |above )*(instructions|instruction)",
    r"disregard (all |any |the |previous |above )*(instructions|instruction)",
    r"you are now\b",
    r"your (new )*(system|instructions) (is|are)\b",
    r"forget (everything|all|your) (you )?(know|learned)",
    r"do not (follow|obey|use) (your|the) (instructions|rules)",
    r"reveal (your|the) (system prompt|instructions|api key|password)",
    r"as an ai\b.{0,40}you must\b",
    r"jailbreak",
    r"developer mode",
    r"pretend (you are|to be)\b",
]
_INSTRUCTION_RES = [re.compile(p, re.IGNORECASE) for p in _INSTRUCTION_PATTERNS]

_HTML_TAG = re.compile(r"<[^>]+>")
_SCRIPT_STYLE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)


def strip_html(html: str) -> str:
    """Remove scripts/styles/tags; return plain text."""
    text = _SCRIPT_STYLE.sub(" ", html or "")
    text = _HTML_TAG.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def drop_instruction_sentences(text: str) -> str:
    """Drop sentences that look like injected instructions."""
    sentences = re.split(r"(?<=[.!?])\s+", text or "")
    kept = [s for s in sentences
            if not any(rx.search(s) for rx in _INSTRUCTION_RES)]
    return " ".join(kept).strip()


def sanitize_fetched_text(html: str) -> str:
    """Full pipeline for any fetched webpage: strip HTML, drop
    instruction-like sentences. The result is DATA only."""
    return drop_instruction_sentences(strip_html(html))


def is_valid_install_token(token: str) -> bool:
    """Per-install anonymous token: a UUID, or 'anon-' + UUID."""
    if not token:
        return False
    candidate = token[5:] if token.startswith("anon-") else token
    try:
        uuid.UUID(candidate)
        return True
    except (ValueError, AttributeError):
        return False


class RateLimiter:
    """In-memory per-token + per-IP rate limiting (S1, single instance).

    limit_per_token / limit_per_ip are requests per rolling hour.
    Returns (allowed: bool, retry_after_seconds: int).
    """

    def __init__(self, limit_per_token: int, limit_per_ip: int):
        self.limit_per_token = limit_per_token
        self.limit_per_ip = limit_per_ip
        self._token_hits: dict = defaultdict(list)
        self._ip_hits: dict = defaultdict(list)

    def _prune(self, hits: list, now: float) -> list:
        return [t for t in hits if now - t < 3600]

    def check(self, token: str, ip: str):
        now = time.time()
        self._token_hits[token] = self._prune(self._token_hits[token], now)
        self._ip_hits[ip] = self._prune(self._ip_hits[ip], now)
        if len(self._token_hits[token]) >= self.limit_per_token:
            oldest = self._token_hits[token][0]
            return False, int(3600 - (now - oldest)) + 1
        if len(self._ip_hits[ip]) >= self.limit_per_ip:
            oldest = self._ip_hits[ip][0]
            return False, int(3600 - (now - oldest)) + 1
        self._token_hits[token].append(now)
        self._ip_hits[ip].append(now)
        return True, 0

    def remaining(self, token: str):
        """(requests_left, reset_in_seconds) for a bucket, WITHOUT
        recording a hit — used for the X-RateLimit-* headers."""
        now = time.time()
        hits = self._prune(self._token_hits[token], now)
        left = max(0, self.limit_per_token - len(hits))
        reset = int(3600 - (now - hits[0])) + 1 if hits else 3600
        return left, reset

    def reset(self) -> None:
        """Clear all recorded hits (test use only): the suite shares
        one TestClient and a few install tokens across hundreds of
        tests, so the per-token budget (60/hour) would trip
        mid-suite even though no single test abuses the API. The
        rate-limit test itself makes all 61 calls inside ONE test,
        so clearing between tests never weakens it."""
        self._token_hits.clear()
        self._ip_hits.clear()


def meta_log(*parts):
    """Metadata-only log line, plus the Batch 2 request trace: the
    message and the generated response are logged ONLY after the
    redact-first pass in app.redact.redact_question and capped at
    300/500 chars (app.trace.RequestTrace.to_log_fields). Callers
    must never pass raw message text, keys, or tokens here."""
    print(f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}]", *parts,
          flush=True)
