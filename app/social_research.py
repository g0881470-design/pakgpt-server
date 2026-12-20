"""Social-media research source — Pak Nexus AI's OWN learner.

Owner order 2026-12-20 ~18:33 PKT: the auto-learner must learn
from the INTERNET and from SOCIAL MEDIA too — research the net,
go learn from social media. This module is the social half.

HONEST LIMITS (verified live 2026-12-20, do not claim more):
- Threads / Instagram / Facebook / X have NO unauthenticated
  public search API — their pages are JS-gated and need a login.
  DuckDuckGo HTML search, Reddit JSON and the Bluesky public API
  are all bot-blocked from datacenter IPs (403 / captcha page,
  verified from this VM on 2026-12-20). Any of those would need
  a paid key or a login — neither exists here.
- What DOES work unauthenticated from a server: Mastodon's public
  hashtag timelines (api/v1/timelines/tag/:tag, no auth, 200 live).
  So the social source is Mastodon public posts, addressed by
  hashtag. It is real public social content — what people are
  posting — but it is ONE network, hashtag-addressable only, and
  English-biased. The code says so in the result; never present
  it as "all social media".

VERIFICATION (never weakened — same gates as every other source):
- A social post NEVER verifies a factual claim on its own. The
  research engine excludes origin "social" from the agreement
  count, and the learner's 2-domain gate counts NON-social
  domains only. A fact needs Wikipedia / DDG / direct fetch /
  Tavily / Serper behind it — social can only corroborate.
- The ONLY exception is a "what are people saying" question
  (see learn._is_social_question): when >= 2 DISTINCT social
  posts (different authors/URLs) carry the same claim, the
  learner may learn it — but ONLY as an explicitly attributed
  answer ("Social media par log keh rahe hain: ..."), never as
  a plain fact. An unverifiable social claim is never learned.

Free (no key, no quota) so it rides the learner's free-first
path. Bounded by the caller's deadline; never raises — a miss
is None, never an error to the user.
"""
import html as _html
import re
import time

from . import config, http_client

MASTODON_BASE = "https://mastodon.social"
MASTODON_TAG_URL = MASTODON_BASE + "/api/v1/timelines/tag/{tag}?limit=5"

# Domains that count as SOCIAL for the verification gates — a
# social source never satisfies the 2-domain factual gate.
SOCIAL_DOMAINS = {"mastodon.social"}

# Stopwords dropped when turning a subject into hashtag
# candidates ("pakistan cricket" -> "pakistancricket"). Includes
# the Roman Urdu question/function words, so a social question
# like "social media par log Pakistan cricket ke baare mein kya
# keh rahe hain" yields pakistancricket — never a garbage join
# ("socialmedialogpakistancricket...") or the generic "social" tag.
_STOPWORDS = {
    "what", "which", "whose", "whom", "about", "latest", "news",
    "today", "current", "recent", "people", "saying", "says",
    "social", "media", "trending", "viral", "kya", "kia", "hai",
    "hain", "ka", "ki", "ke", "ko", "se", "ne", "par", "pe",
    "log", "keh", "rahe", "raha", "rahi", "kehte", "baare", "mein",
    "main", "yeh", "woh", "aur", "bhi", "tha", "thi", "me",
    "kuch", "kis", "kaun", "kab", "kahan", "kyun", "kaise", "jo",
    "na", "toh", "batao", "bata", "mujhe", "mujhy", "mera", "meri",
    "mere", "aap", "tum", "ye", "wo", "is", "us", "in", "un",
    "bol", "bolo", "bolty", "bolt",
}


def _tokens(subject: str) -> list:
    return [t for t in re.findall(r"[a-z]{3,}", subject.lower())
            if t not in _STOPWORDS]


def _hashtag_candidates(subject: str) -> list:
    """Hashtag spellings for a subject, most specific first:
    the full join of the topical tokens, then each adjacent
    pair, then single tokens. The full join alone is not enough
    — a Roman Urdu question leaves 4+ topical tokens and the
    join matches nothing, and the old fallback (first token)
    fetched a generic tag ("pakistan", "social") full of junk.
    Pairs catch the real topic ("pakistancricket") while singles
    stay as a last resort."""
    toks = _tokens(subject)
    cands = []
    if len(toks) >= 2:
        cands.append("".join(toks))
    for i in range(len(toks) - 1):
        cands.append("".join(toks[i:i + 2]))
    cands.extend(toks)
    seen = set()
    out = []
    for c in cands:
        if c and c not in seen and len(c) >= 3:
            seen.add(c)
            out.append(c)
    return out[:3]


def _strip_html(text: str) -> str:
    text = re.sub(r"<br\s*/?>", " ", text or "")
    text = re.sub(r"</p\s*>", " ", text)
    text = re.sub(r"<[^>]+>", "", text)
    return _html.unescape(text).strip()


def _post_matches(text: str, tokens: list) -> bool:
    """At least one distinctive (>= 4-letter) subject token in
    the post text — same 4-char rule the composer uses, so a
    hashtag hit about something else cannot sneak in."""
    low = text.lower()
    return any(len(t) >= 4 and t in low for t in tokens)


def _fetch_tag(tag: str, http, deadline: float) -> list:
    """One hashtag timeline -> list of post dicts (author, text,
    url, created_at). Empty on any failure. Never raises."""
    if time.monotonic() > deadline:
        return []
    try:
        r = http.get(MASTODON_TAG_URL.format(tag=tag),
                     headers={"User-Agent": config.RESEARCH_USER_AGENT})
        if r.status_code != 200:
            return []
        data = r.json()
        if not isinstance(data, list):
            return []
        posts = []
        for item in data:
            if not isinstance(item, dict):
                continue
            text = _strip_html(item.get("content") or "")
            if len(text) < 20:
                continue
            acct = ((item.get("account") or {}).get("acct")
                    or "unknown")
            created = (item.get("created_at") or "")[:10]
            url = item.get("url") or ""
            posts.append({"author": acct, "text": text,
                          "url": url, "created_at": created})
        return posts
    except Exception:
        return []


def social_search(subject: str, client=None,
                  deadline: float | None = None) -> dict | None:
    """Search public social posts (Mastodon hashtag timelines)
    for `subject`. Returns a search-layer hit (same shape as the
    other sources, origin "social") or None when nothing relevant
    is found. Never raises."""
    if not subject or not subject.strip():
        return None
    if deadline is None:
        deadline = time.monotonic() + config.RESEARCH_TIMEOUT_S
    tokens = _tokens(subject)
    if not tokens:
        return None
    http, owned = (client, False) if client is not None else (
        http_client.make_client(config.RESEARCH_TIMEOUT_S), True)
    try:
        posts = []
        for tag in _hashtag_candidates(subject):
            if time.monotonic() > deadline:
                break
            posts.extend(_fetch_tag(tag, http, deadline))
            if len(posts) >= 5:
                break
        matched = [p for p in posts
                   if _post_matches(p["text"], tokens)]
        # Dedup by URL, keep at most 5.
        seen = set()
        uniq = []
        for p in matched:
            key = p["url"] or p["text"][:80]
            if key in seen:
                continue
            seen.add(key)
            uniq.append(p)
        uniq = uniq[:5]
        if not uniq:
            return None
        evidence = " | ".join(p["text"][:200] for p in uniq)[:400]
        sources = []
        for p in uniq:
            title = "@%s: %s" % (p["author"], p["text"][:60])
            pub = ""
            try:
                from datetime import date as _date
                y, m, d = (int(x) for x in
                           p["created_at"].split("-"))
                pub = _date(y, m, d).strftime("%d %b %Y")
            except Exception:
                pub = time.strftime("%d %b %Y", time.gmtime())
            sources.append({"title": title, "url": p["url"],
                            "published": pub, "publisher": "Mastodon"})
        return {
            "origin": "social",
            "answer": uniq[0]["text"][:400],
            "results": [],
            "sources": sources,
            "evidence": evidence,
            "title": subject.strip(),
            "medicine_class": None,
        }
    except Exception:
        return None
    finally:
        if owned:
            try:
                http.close()
            except Exception:
                pass
