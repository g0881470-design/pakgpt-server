"""Fresh news — PakGPT server (design §7.3 GET /v1/news).

Google News RSS, the same source the Android app uses. S1 scope:
headlines only, with a 48-hour freshness filter (the app's rule — a
2014/2020 item must never be served as news). Full article fetch +
extraction is S2 (live research).

Returns items with title, url, source, published date, or an honest
error — never fabricated items, never stale items.
"""
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

from . import cache as cache_mod
from . import config
from .http_client import make_client

_FRESHNESS_SECONDS = 48 * 3600  # 48 hours, same as the app.
_NEWS_TTL_S = 900.0  # 15 minutes — headlines are re-fetched, not stale.


def _parse_date(s: str):
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        return None


def _source_from_title(title: str) -> str:
    # Google News RSS titles end with " - Publisher".
    if " - " in title:
        return title.rsplit(" - ", 1)[-1].strip()
    return ""


def _clean_title(title: str) -> str:
    if " - " in title:
        return title.rsplit(" - ", 1)[0].strip()
    return title.strip()


def fetch_news(topic: str = "", lang: str = "en", limit: int = 10):
    """Fetch fresh news items. Returns (items, error_or_None).

    items: [{"title", "url", "source", "published"}] — published is an
    ISO date string. Only items younger than 48h are returned.

    Cached 15 minutes per (topic, lang, limit): repeat news questions
    answer from memory in milliseconds. The 48h filter ran at fetch
    time, so a 15-minute-old cache is still fresh."""
    topic = topic or ""  # a None topic is the general feed, not a crash.
    cache_key = f"news:{topic.lower().strip()}:{lang}:{limit}"
    cached = cache_mod.NEWS_CACHE.get(cache_key)
    if cached is not None:
        return list(cached), None
    params = {"hl": "en-PK" if lang.startswith("ur") else "en-US",
              "gl": "PK" if lang.startswith("ur") else "US",
              "ceid": "PK:en" if lang.startswith("ur") else "US:en"}
    if topic:
        params["q"] = topic
        url = config.NEWS_RSS_BASE + "/search"
    else:
        url = config.NEWS_RSS_BASE
    try:
        with make_client(config.NEWS_TIMEOUT) as client:
            r = client.get(url, params=params,
                           headers={"User-Agent": "PakGPT-Server/1.0"})
    except httpx.RequestError:
        return [], "news_unreachable"
    if r.status_code != 200:
        return [], f"news_http_{r.status_code}"
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError:
        return [], "news_bad_feed"
    now = datetime.now(timezone.utc)
    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub = _parse_date(item.findtext("pubDate") or "")
        if not title or not link or pub is None:
            continue
        if (now - pub).total_seconds() > _FRESHNESS_SECONDS:
            continue  # stale — never served as news.
        items.append({
            "title": _clean_title(title),
            "url": link,
            "source": _source_from_title(title),
            "published": pub.date().isoformat(),
        })
        if len(items) >= limit:
            break
    cache_mod.NEWS_CACHE.set(cache_key, list(items), _NEWS_TTL_S)
    return items, None


def as_of_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
