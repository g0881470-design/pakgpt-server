"""Tiny thread-safe TTL cache — the fighter-jet speed layer.

Repeat questions (the owner re-asks the same questions: Azomox, the
capitals, the same greetings) answer from memory in milliseconds
instead of re-fetching the web. The cache is a SPEED layer, never
the source of truth: a restart clears it, and every cached hit is
still a sourced, dated answer (the date travels with the hit).

TTLs:
  research results (web_search hits): 1 hour — facts change slowly,
    and a cached hit is never presented as fresh news.
  news: 15 minutes (see news.py — the headlines cache lives there).

Max 512 entries; oldest evicted first. Thread-safe: the search
fan-out runs sources on worker threads, and the server itself is
multi-threaded. In-memory only (one process, Railway free tier).
"""
from __future__ import annotations

import threading
import time


class TTLCache:
    def __init__(self, max_size: int = 512):
        self._lock = threading.Lock()
        self._store: dict = {}
        self._max = max_size
        self.hits = 0
        self.misses = 0

    def get(self, key: str):
        with self._lock:
            item = self._store.get(key)
            if item is None:
                self.misses += 1
                return None
            expires, value = item
            if time.monotonic() > expires:
                del self._store[key]
                self.misses += 1
                return None
            self.hits += 1
            return value

    def set(self, key: str, value, ttl_s: float):
        with self._lock:
            if len(self._store) >= self._max:
                oldest = next(iter(self._store))
                del self._store[oldest]
            self._store[key] = (time.monotonic() + ttl_s, value)

    def stats(self) -> dict:
        with self._lock:
            return {
                "entries": len(self._store),
                "max": self._max,
                "hits": self.hits,
                "misses": self.misses,
            }

    def clear(self):
        """Empty the cache (tests; a restart does the same)."""
        with self._lock:
            self._store.clear()


# Research results cache (1h TTL, set by search.web_search).
RESEARCH_CACHE = TTLCache()

# News cache (15m TTL, set by news.fetch_news).
NEWS_CACHE = TTLCache()

RESEARCH_TTL_S = 3600.0
