"""Pak Nexus AI — security guard v1 (owner order 2026-12-22 ~07:11 PKT).

What it does (live on the Railway server once deployed):
  1. Probe/attack detection on the URL path + query string of every
     request — SQL injection, XSS and path-traversal signatures, plus
     known scanner paths (/.env, /.git/, wp-admin, phpmyadmin...).
     A pattern hit is answered 403 and recorded. Two attack hits from
     one IP in 10 minutes block that IP for 30 minutes.
  2. Login-attempt guard on OTP verify — 5 failed OTP verifies from
     one IP in 10 minutes block that IP for 30 minutes (the OTP code
     itself already dies after 5 wrong tries; this stops an attacker
     hammering many accounts from one IP).
  3. Every event is kept in an in-memory ring buffer (last 300) and
     counted for /v1/health ("security" block, counts only).

What it NEVER does:
  - Never reads request BODIES — chat/answer/learn text is never
    scanned, so a user asking "SQL kya hai?" or pasting code can
    never trip it. Only the URL path + query string are checked.
  - Never logs raw input, a Gmail, a password, a code or a token.
    Events carry only a short hash of the IP / Gmail, the event type
    and the pattern name.
  - Never breaks the app: every guard step is fail-open — any guard
    error lets the request straight through, and main.py imports this
    module defensively (a missing/broken guard.py still boots).

No system gives a 100% guarantee. This catches and blocks the common
automated attacks and makes a bigger attack visible before it lands.
"""

import hashlib
import re
import time
from collections import deque
from urllib.parse import unquote_plus

# ---------------------------------------------------------------------------
# Tuning (v1, deliberately conservative).
# ---------------------------------------------------------------------------
AUTH_FAILS_TO_BLOCK = 5      # failed OTP verifies from one IP...
AUTH_WINDOW_S = 600          # ...inside 10 minutes...
BLOCK_S = 1800               # ...block that IP for 30 minutes.
ATTACK_HITS_TO_BLOCK = 2     # attack-pattern hits from one IP...
ATTACK_WINDOW_S = 600        # ...inside 10 minutes -> same 30-min block.
PROBES_TO_BLOCK = 3          # scanner-probe paths from one IP...
PROBE_WINDOW_S = 600         # ...inside 10 minutes -> same block.
MAX_EVENTS = 300             # in-memory ring buffer (no disk writes).
_BLOCKED_HIT_EVENT_MIN_S = 300  # at most one "blocked IP knocked" event
#                               # per IP per 5 minutes (no log spam).

# ---------------------------------------------------------------------------
# Signatures. Matched against the URL-decoded path + query string.
# ---------------------------------------------------------------------------
# (name, pattern) — keep these specific: a normal question or topic
# word must never match. Quoted SQL, script tags and ".." traversals
# do not occur in legitimate PakGPT URLs (questions travel in POST
# bodies, which are never scanned here).
_ATTACK_PATTERNS = [
    ("sqli-or", re.compile(r"""['"]\s*or\s+['"]?\d['"]?\s*=\s*['"]?\d""", re.I)),
    ("sqli-union-select", re.compile(r"union(\s+all)?\s+select\b", re.I)),
    ("sqli-drop-table", re.compile(r"drop\s+table\b", re.I)),
    ("sqli-insert-into", re.compile(r"insert\s+into\b", re.I)),
    ("sqli-comment", re.compile(r"(--\s*$|;\s*--)", re.I)),
    ("sqli-sleep", re.compile(r"\bsleep\s*\(\s*\d+\s*\)", re.I)),
    ("xss-script", re.compile(r"<\s*script\b", re.I)),
    ("xss-iframe", re.compile(r"<\s*iframe\b", re.I)),
    ("xss-event-handler", re.compile(r"\bon(error|load|click|mouseover)\s*=", re.I)),
    ("xss-javascript-uri", re.compile(r"javascript\s*:", re.I)),
    ("traversal", re.compile(r"(\.\./|\.\.\\|%2e%2e%2f|%2e%2e/)", re.I)),
]

# Scanner-probe paths — not an attack by themselves (they 404), but
# three from one IP in 10 minutes means a scanner is mapping us.
_PROBE_PATTERNS = [
    ("probe-env", re.compile(r"^/\.env(\.|$)", re.I)),
    ("probe-git", re.compile(r"^/\.git(/|$)", re.I)),
    ("probe-wp", re.compile(r"^/(wp-admin|wp-login|wordpress)", re.I)),
    ("probe-phpmyadmin", re.compile(r"^/phpmyadmin", re.I)),
    ("probe-aws", re.compile(r"^/\.aws(/|$)", re.I)),
    ("probe-svn", re.compile(r"^/\.svn(/|$)", re.I)),
    ("probe-config-php", re.compile(r"^/config\.php$", re.I)),
    ("probe-admin-php", re.compile(r"^/(admin|administrator)\.php$", re.I)),
]


def hash_key(value: str) -> str:
    """Short opaque fingerprint of an IP or a Gmail — for correlation
    in events only. Never a raw IP or Gmail in any log or response."""
    if not value:
        return "unknown"
    return hashlib.sha256(value.encode("utf-8", "ignore")).hexdigest()[:12]


def client_ip(request) -> str:
    """Same extraction as the server's own rate limiter."""
    try:
        return request.client.host if request.client else "unknown"
    except Exception:
        return "unknown"


class Guard:
    """In-memory counters + event buffer. Single instance, one process
    (Railway runs one replica) — a restart clears it, which is fine:
    the health counts restart from zero honestly."""

    def __init__(self, auth_fails_to_block=AUTH_FAILS_TO_BLOCK,
                 auth_window_s=AUTH_WINDOW_S, block_s=BLOCK_S,
                 attack_hits_to_block=ATTACK_HITS_TO_BLOCK,
                 attack_window_s=ATTACK_WINDOW_S,
                 probes_to_block=PROBES_TO_BLOCK,
                 probe_window_s=PROBE_WINDOW_S):
        self.auth_fails_to_block = auth_fails_to_block
        self.auth_window_s = auth_window_s
        self.block_s = block_s
        self.attack_hits_to_block = attack_hits_to_block
        self.attack_window_s = attack_window_s
        self.probes_to_block = probes_to_block
        self.probe_window_s = probe_window_s
        self._auth_fails: dict[str, list[float]] = {}
        self._attack_hits: dict[str, list[float]] = {}
        self._probe_hits: dict[str, list[float]] = {}
        self._blocked: dict[str, float] = {}   # ip_hash -> unblock epoch
        self._blocked_hit_logged: dict[str, float] = {}
        self._events: deque = deque(maxlen=MAX_EVENTS)
        self._counters: dict[str, int] = {}

    # -- internals ------------------------------------------------------
    @staticmethod
    def _now() -> float:
        return time.time()

    @staticmethod
    def _prune(hits: list, now: float, window_s: float) -> list:
        return [t for t in hits if now - t < window_s]

    def _count(self, event_type: str) -> None:
        self._counters[event_type] = self._counters.get(event_type, 0) + 1

    def record_event(self, event_type: str, ip: str, detail: str = "") -> dict:
        """Append one event (metadata only). Returns the event dict."""
        event = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "type": event_type,
            "ip": hash_key(ip),
            "detail": (detail or "")[:120],
        }
        self._events.append(event)
        self._count(event_type)
        return event

    def _block(self, ip: str, reason: str) -> None:
        self._blocked[hash_key(ip)] = self._now() + self.block_s
        self.record_event("ip_blocked", ip, reason)

    # -- auth guard -----------------------------------------------------
    def record_auth_fail(self, ip: str, kind: str = "otp",
                         key_hash: str = "") -> bool:
        """One failed login attempt. Returns True if this trip just
        blocked the IP. A success clears the streak (see below)."""
        now = self._now()
        key = hash_key(ip)
        hits = self._prune(self._auth_fails.get(key, []), now,
                           self.auth_window_s)
        hits.append(now)
        self._auth_fails[key] = hits
        self.record_event(f"{kind}_fail", ip,
                          f"key={key_hash[:12]}" if key_hash else "")
        if len(hits) >= self.auth_fails_to_block and not self.is_blocked(ip):
            self._block(ip, f"{len(hits)} {kind} fails in "
                        f"{self.auth_window_s // 60} min")
            return True
        return False

    def record_auth_success(self, ip: str) -> None:
        """A good login clears the fail streak for that IP."""
        self._auth_fails.pop(hash_key(ip), None)

    # -- probes + attacks ----------------------------------------------
    def record_probe(self, ip: str, probe_name: str) -> bool:
        """One scanner-probe path hit. Returns True if it just
        blocked the IP."""
        now = self._now()
        key = hash_key(ip)
        hits = self._prune(self._probe_hits.get(key, []), now,
                           self.probe_window_s)
        hits.append(now)
        self._probe_hits[key] = hits
        self.record_event("probe", ip, probe_name)
        if len(hits) >= self.probes_to_block and not self.is_blocked(ip):
            self._block(ip, f"{len(hits)} probes in "
                        f"{self.probe_window_s // 60} min")
            return True
        return False

    def record_attack(self, ip: str, pattern_name: str) -> bool:
        """One attack-signature hit (already answered 403 by the
        middleware). Returns True if it just blocked the IP."""
        now = self._now()
        key = hash_key(ip)
        hits = self._prune(self._attack_hits.get(key, []), now,
                           self.attack_window_s)
        hits.append(now)
        self._attack_hits[key] = hits
        self.record_event("attack_blocked", ip, pattern_name)
        if len(hits) >= self.attack_hits_to_block and not self.is_blocked(ip):
            self._block(ip, f"{len(hits)} attacks in "
                        f"{self.attack_window_s // 60} min")
            return True
        return False

    # -- request verdict -------------------------------------------------
    def is_blocked(self, ip: str) -> bool:
        """True while the IP's block is still running."""
        until = self._blocked.get(hash_key(ip))
        if until is None:
            return False
        if self._now() >= until:
            self._blocked.pop(hash_key(ip), None)
            return False
        return True

    def check_request(self, path: str, query: str = ""):
        """Verdict for one request from its URL only.

        Returns ("ok", None) | ("probe", probe_name) |
        ("attack", pattern_name). Never raises."""
        try:
            # Probes are path-only; attacks are path + query.
            decoded_path = unquote_plus(path or "")
            for name, rx in _PROBE_PATTERNS:
                if rx.search(decoded_path):
                    return ("probe", name)
            target = unquote_plus(f"{path or ''}?{query or ''}")
            for name, rx in _ATTACK_PATTERNS:
                if rx.search(target):
                    return ("attack", name)
            return ("ok", None)
        except Exception:
            return ("ok", None)

    def blocked_hit(self, ip: str) -> None:
        """A blocked IP knocked again — one event per IP per 5 min,
        so a hammering bot cannot flood the buffer."""
        now = self._now()
        key = hash_key(ip)
        last = self._blocked_hit_logged.get(key, 0)
        if now - last >= _BLOCKED_HIT_EVENT_MIN_S:
            self._blocked_hit_logged[key] = now
            self.record_event("blocked_hit", ip, "blocked IP knocked")

    # -- reads (health + admin endpoint) ---------------------------------
    def events(self, limit: int = 100) -> list:
        """Newest first, at most `limit`."""
        items = list(self._events)
        items.reverse()
        return items[:max(0, limit)]

    def stats(self) -> dict:
        """Counts only — safe for the public /v1/health response."""
        now = self._now()
        live_blocked = sum(1 for until in self._blocked.values()
                           if until > now)
        last = self._events[-1]["ts"] if self._events else None
        return {
            "guard": "v1",
            "blocked_ips": live_blocked,
            "events_24h": sum(self._counters.values()),
            "attacks_blocked_24h": self._counters.get("attack_blocked", 0),
            "otp_fails_24h": self._counters.get("otp_fail", 0),
            "probes_24h": self._counters.get("probe", 0),
            "last_event": last,
        }

    def reset(self) -> None:
        """Clear everything (tests only)."""
        self._auth_fails.clear()
        self._attack_hits.clear()
        self._probe_hits.clear()
        self._blocked.clear()
        self._blocked_hit_logged.clear()
        self._events.clear()
        self._counters.clear()


# Module-level singleton — main.py wires this in.
GUARD = Guard()


async def guard_middleware(request, call_next):
    """ASGI middleware body (registered in main.py). Fail-open: any
    guard error returns the request untouched. Bodies are never read."""
    try:
        ip = client_ip(request)
        if GUARD.is_blocked(ip):
            GUARD.blocked_hit(ip)
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=429,
                content={"detail": "too many failed attempts — try again later"},
            )
        verdict, name = GUARD.check_request(request.url.path,
                                            request.url.query)
        if verdict == "attack":
            GUARD.record_attack(ip, name)
            from fastapi.responses import JSONResponse
            return JSONResponse(status_code=403,
                                content={"detail": "blocked"})
        if verdict == "probe":
            GUARD.record_probe(ip, name)
    except Exception:
        pass  # fail-open: never break a real request
    return await call_next(request)
