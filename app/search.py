"""Free web-search layer (owner order 2026-12-13 ~18:23 PKT).

Google Custom Search JSON API is NOT an option: closed to NEW
customers since 20 Jan 2026, DISCONTINUED entirely 1 Jan 2027
(price was 100 free queries/day, then $5 per 1,000, pay-as-you-go,
card required). We use FREE sources only, in this order:

  a. Tavily (primary) — 1,000 free credits/month, no card, 1 credit
     per basic search, built for LLM apps, returns search + content.
     Key ONLY from the TAVILY_API_KEY env var (Railway Variables) —
     never hardcoded, never in chat, never logged. Key absent = skip
     silently; the server still works on (b)+(c).
  b. DuckDuckGo Instant Answer API — no key, no account, free.
     Instant answers/summaries for common facts.
  c. Wikipedia API — no key, free (see research.research_general).
  d. Serper (backup) — 2,500 free Google queries at sign-up, no
     card, ONE-TIME trial (does NOT refill monthly). Key ONLY from
     the SERPER_API_KEY env var. Used when Tavily fails (no key /
     quota) and before the free DDG/Wikipedia steps, per the owner's
     chain — the one-time quota is watched in the health counters.

Fallback chain (owner, 2026-12-13 ~18:26 PKT):
  Tavily -> Serper -> DuckDuckGo -> Wikipedia -> direct page fetch
  -> honest "cannot verify".

Quota behaviour: when a source's quota ends (402/429 or an error),
skip it silently and use the next — never error, never tell the user
about quotas. Usage is tracked in metadata logs only (never message
text): in-process call counters, exposed on /v1/health as
search.tavily.calls / search.serper.calls.

Fetched pages are UNTRUSTED data (see research.sanitize_fetched_text):
HTML is stripped and instruction-like sentences are dropped before
anything is used. Fetched text is never executed, never trusted as
a command.
"""
from __future__ import annotations

import re
import time

from . import cache, config, http_client, research

TAVILY_URL = "https://api.tavily.com/search"
DDG_IA_URL = "https://api.duckduckgo.com/"
SERPER_URL = "https://google.serper.dev/search"

# In-process usage counters (metadata only — never message text).
_USAGE = {
    "tavily": {"calls": 0, "last_status": None},
    "ddg": {"calls": 0, "last_status": None},
    "serper": {"calls": 0, "last_status": None},
}


def tavily_configured() -> bool:
    return bool(config.TAVILY_API_KEY)


def serper_configured() -> bool:
    return bool(config.SERPER_API_KEY)


def usage() -> dict:
    """Search-layer status for /v1/health (metadata only)."""
    return {
        "tavily": {
            "configured": tavily_configured(),
            "calls": _USAGE["tavily"]["calls"],
            "last_status": _USAGE["tavily"]["last_status"],
        },
        "ddg": {
            "configured": True,
            "calls": _USAGE["ddg"]["calls"],
            "last_status": _USAGE["ddg"]["last_status"],
        },
        "wikipedia": {"configured": True, "calls": None},
        "serper": {
            "configured": serper_configured(),
            "calls": _USAGE["serper"]["calls"],
            "last_status": _USAGE["serper"]["last_status"],
        },
    }


def _client(client=None):
    if client is not None:
        return client, False
    return http_client.make_client(config.RESEARCH_TIMEOUT_S), True


def _today() -> str:
    return time.strftime("%d %b %Y", time.gmtime())


def tavily_search(query: str, client=None, topic: str | None = None,
                  max_results: int = 10):
    """Tavily basic search. Returns {"answer", "results", "sources"}
    or None (no key / quota exhausted / error — all silent)."""
    if not tavily_configured():
        return None
    http, owned = _client(client)
    try:
        _USAGE["tavily"]["calls"] += 1
        payload = {
            "api_key": config.TAVILY_API_KEY,
            "query": query,
            "search_depth": "basic",
            # 10 results, not 3 (Deploy C round 4, 2026-12-15): with
            # 3, Tavily returned only stale SEO pages for fuel
            # ("diesel price Pakistan today" -> Nov-13 Shareide,
            # Nov-8 Vagabond, Dec-2025 article) and the Dec-15 OGRA
            # revision articles never entered the mix — petrol Rs 311
            # had ZERO supporting texts, diesel Rs 323 had one Serper
            # snippet. The true price cannot win a vote it is not in.
            "max_results": max_results,
            "include_answer": True,
            "include_raw_content": False,
        }
        if topic is not None:
            payload["topic"] = topic
        r = http.post(TAVILY_URL, json=payload)
        _USAGE["tavily"]["last_status"] = r.status_code
        if r.status_code != 200:
            # 402/429 = quota exhausted -> silent fallback, never an
            # error to the user, never a quota message.
            return None
        data = r.json()
        results = data.get("results") or []
        if not results and not data.get("answer"):
            return None
        sources = []
        for res in results:
            sources.append({
                "title": res.get("title", ""),
                "url": res.get("url", ""),
                "published": res.get("published_date") or _today(),
                "publisher": "Tavily",
            })
        return {
            "origin": "tavily",
            "answer": (data.get("answer") or "").strip() or None,
            "results": results,
            "sources": sources,
            "evidence": " ".join(
                (res.get("content") or "")[:300] for res in results),
        }
    except Exception:
        return None
    finally:
        if owned:
            http.close()


def tavily_search_news(query: str, client=None):
    """Tavily NEWS-topic search (Deploy C round 5, 2026-12-15).

    The general-topic mix for fuel is dominated by stale SEO pages
    ("price today" pages that have not been updated for weeks) — the
    Dec-15 OGRA revision articles never ranked in it (live debug
    mixes: diesel Rs 323 ZERO texts, petrol Rs 311 two texts vs
    Rs 313 eight). News-topic search queries Tavily's news vertical,
    which ranks by recency, so the hours-old Dawn/Geo revision
    articles enter the mix. Same hit shape as tavily_search, origin
    "tavily-news"; callers must treat its generated answer like any
    other generated answer (never a verbatim snippet). 1 extra
    Tavily credit per price question; None on any failure — the
    general mix still works without it.
    """
    hit = tavily_search(query, client=client, topic="news",
                        max_results=5)
    if hit is None:
        return None
    hit = dict(hit)
    hit["origin"] = "tavily-news"
    # News-vertical texts are identifiable in the price vote by
    # publisher: they are the recency-ranked authoritative source
    # for an official same-day revision (see the +2 news bonus in
    # prices._pick). Sources are copied, never mutated in place.
    hit["sources"] = [dict(s, publisher="Tavily News")
                      for s in (hit.get("sources") or [])]
    return hit


def ddg_instant_answer(query: str, client=None):
    """DuckDuckGo Instant Answer API. Returns {"abstract", "source",
    "url", "sources"} or None (no abstract for this query)."""
    http, owned = _client(client)
    try:
        _USAGE["ddg"]["calls"] += 1
        r = http.get(DDG_IA_URL, params={
            "q": query, "format": "json", "no_html": 1,
            "skip_disambig": 1,
        })
        _USAGE["ddg"]["last_status"] = r.status_code
        if r.status_code != 200:
            return None
        data = r.json()
        abstract = (data.get("AbstractText") or "").strip()
        if not abstract:
            return None
        source = data.get("AbstractSource") or "DuckDuckGo"
        url = data.get("AbstractURL") or ""
        return {
            "origin": "ddg",
            "answer": abstract,
            "results": [],
            "sources": [{
                "title": source,
                "url": url,
                "published": _today(),
                "publisher": "DuckDuckGo",
            }],
            "evidence": research.sanitize_fetched_text(abstract)[:400],
        }
    except Exception:
        return None
    finally:
        if owned:
            http.close()


def serper_search(query: str, client=None):
    """Serper (Google) search — ONE-TIME 2,500 free queries, used
    SPARINGLY: only when Tavily + DDG + Wikipedia all fail. Returns
    {"results", "sources"} or None (no key / error — silent)."""
    if not serper_configured():
        return None
    http, owned = _client(client)
    try:
        _USAGE["serper"]["calls"] += 1
        r = http.post(SERPER_URL,
                      headers={"X-API-KEY": config.SERPER_API_KEY,
                               "Content-Type": "application/json"},
                      # num=10, not 3 (Deploy C round 4, 2026-12-15):
                      # Serper's single Geo snippet was the ONLY text
                      # stating diesel Rs 323 in the whole live mix.
                      # Same query count (num is results per query).
                      json={"q": query, "num": 10})
        _USAGE["serper"]["last_status"] = r.status_code
        if r.status_code != 200:
            return None
        data = r.json()
        organic = data.get("organic") or []
        if not organic:
            return None
        sources = [{
            "title": o.get("title", ""),
            "url": o.get("link", ""),
            "published": _today(),
            "publisher": "Serper",
        } for o in organic]
        return {
            "origin": "serper",
            "answer": None,
            "results": organic,
            "sources": sources,
            "evidence": " ".join(
                (o.get("snippet") or "")[:300] for o in organic),
        }
    except Exception:
        return None
    finally:
        if owned:
            http.close()


def direct_page_fetch(subject: str, client=None):
    """Direct page fetch — the last step of the chain.

    Fetches the subject's Wikipedia article page HTML directly (not
    via the search API) and extracts the lead paragraph. Used only
    when the four search sources all fail. The lead paragraph of a
    Wikipedia article is a factual summary; the page title is the
    claim the Quality Check verifies against this text."""
    http, owned = _client(client)
    try:
        from urllib.parse import quote as _q
        title = " ".join(w.capitalize() for w in subject.split())
        r = http.get(
            f"https://en.wikipedia.org/wiki/{_q(title.replace(' ', '_'))}",
            headers={"User-Agent": config.RESEARCH_USER_AGENT})
        if r.status_code != 200:
            return None
        html = r.text
        # First paragraph of the article body.
        m = re.search(r"<p>(.{40,1200}?)</p>", html, re.S)
        if not m:
            return None
        lead = research.sanitize_fetched_text(m.group(1))
        if len(lead) < 40 or "may refer to" in lead.lower():
            return None
        if not research._subject_matches(subject, title, lead):
            return None
        return {
            "origin": "direct_fetch",
            "answer": lead,
            "results": [],
            "sources": [{
                "title": title,
                "url": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
                "published": _today(),
                "publisher": "Wikipedia",
            }],
            "evidence": lead[:400],
            "title": title,
            "medicine_class": research.extract_medicine_class(lead),
        }
    except Exception:
        return None
    finally:
        if owned:
            http.close()


def _social_hit(query: str, client=None):
    """Social media as a search-layer source (same shape as the
    others, origin "social"). The hit's evidence is public-post
    text; the engine treats it as corroboration only — never as
    one of the two verifying origins for a factual claim."""
    try:
        from . import social_research as _sr
    except Exception:
        return None
    return _sr.social_search(query, client=client)


def _wikipedia_hit(query: str, client=None):
    """Wikipedia as a search-layer source (same shape as the others)."""
    wiki = research.research_general(query, client=client)
    if not wiki:
        return None
    return {
        "origin": "wikipedia",
        "answer": wiki["summary"],
        "results": [],
        "sources": wiki["sources"],
        "evidence": wiki["evidence"],
        "evidence_full": wiki.get("evidence_full") or "",
        "title": wiki["title"],
        "medicine_class": wiki["medicine_class"],
        # Round 2: carry the curated-table detail + the 2-sentence
        # summary through, so the pipeline can render the four-part
        # medicine answer (verified use + who) instead of a bare
        # class sentence. is_medicine is carried too, so a drug page
        # with no class in its lead (ranitidine) still gets the
        # doctor warning on its honest summary.
        "medicine_detail": wiki.get("medicine_detail"),
        "summary": wiki["summary"],
        "is_medicine": wiki.get("is_medicine", bool(wiki["medicine_class"])),
    }


def _run_parallel(sources, deadline: float):
    """Run the sources concurrently; return the best-priority hit.

    sources: list of (priority, name, fn). Stops waiting as soon as
    no still-pending source can outrank the best hit so far — so a
    fast DDG answer is not held hostage by a slow Tavily call, and a
    fast Tavily answer is not beaten by a slower DDG one. Bounded by
    the deadline — never hangs. A source that raises is a miss."""
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
    pool = ThreadPoolExecutor(max_workers=len(sources))
    try:
        futures = {pool.submit(fn): (prio, name)
                   for prio, name, fn in sources}
        pending = dict(futures)
        best = None  # (priority, hit)
        while pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            done, _ = wait(pending, timeout=remaining,
                           return_when=FIRST_COMPLETED)
            if not done:
                break
            for fut in done:
                prio, name = pending.pop(fut)
                try:
                    hit = fut.result()
                except Exception:
                    hit = None
                if hit and (best is None or prio < best[0]):
                    best = (prio, hit)
            if best is not None and not any(
                    p < best[0] for p, _ in pending.values()):
                break
        return best[1] if best else None
    finally:
        # Do not block on stragglers: cancel what never started; a
        # running fetch finishes on its own (each has a 4s cap).
        pool.shutdown(wait=False, cancel_futures=True)


def web_search(query: str, client=None, deadline: float | None = None,
               parallel: bool | None = None):
    """The free search layer, in the owner's chain order
    (2026-12-13 ~18:26 PKT):

      Tavily -> Serper -> DuckDuckGo Instant Answer -> Wikipedia
      -> direct page fetch -> None (honest 'cannot verify' upstream)

    FAST (fighter-jet): repeat subjects answer from the 1h research
    cache in milliseconds; first-time subjects fan out to all
    configured sources IN PARALLEL and the best-priority hit wins
    (fastest source does not beat a higher-priority one). Bounded by
    the research deadline (10s) — never hangs, never exceeds the
    app's 15s read timeout.

    Returns the first hit as {"origin", "answer", "results",
    "sources", "evidence", ...} or None when nothing reliable can be
    fetched. Never raises, never errors to the user — a miss is an
    honest limitation upstream. A source whose key is absent or whose
    quota ended is skipped silently (never a quota message).

    `query` is the research subject (e.g. 'ibuprofen', 'quantum
    computing'), NOT the raw user message. `parallel` defaults to
    True in production (no client passed) and False in tests (a
    shared mock client must stay deterministic); pass True
    explicitly to test the parallel path.
    """
    if deadline is None:
        deadline = time.monotonic() + config.RESEARCH_DEADLINE_S
    # 0. Cache first — repeat questions in milliseconds.
    cache_key = "web:" + re.sub(r"\s+", " ", query.strip().lower())
    cached = cache.RESEARCH_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached)
    if time.monotonic() > deadline:
        return None
    # Sources in the owner's chain order (priority = list order).
    sources = []
    if tavily_configured():
        sources.append((0, "tavily",
                        lambda: tavily_search(query, client=client)))
    if serper_configured():
        sources.append((1, "serper",
                        lambda: serper_search(query, client=client)))
    sources.append((2, "ddg",
                    lambda: ddg_instant_answer(query, client=client)))
    sources.append((3, "wikipedia",
                    lambda: _wikipedia_hit(query, client=client)))
    sources.append((4, "direct_fetch",
                    lambda: direct_page_fetch(query, client=client)))
    if parallel is None:
        parallel = client is None
    if parallel:
        hit = _run_parallel(sources, deadline)
    else:
        hit = None
        for _prio, _name, fn in sources:
            if time.monotonic() > deadline:
                break
            hit = fn()
            if hit:
                break
    if hit:
        cache.RESEARCH_CACHE.set(cache_key, dict(hit),
                                 cache.RESEARCH_TTL_S)
    return hit


def _source_list(query: str, client=None, free_only: bool = False):
    """The configured sources in the owner's chain order, as
    (priority, origin, fn) triples — shared by web_search (best hit
    only) and collect_sources (every hit). With free_only=True the
    paid/quota sources (Tavily, Serper) are skipped: Wikipedia +
    DuckDuckGo + direct fetch + public social posts (Mastodon,
    free) only. The auto-learner researches
    FREE-FIRST (selflearn4, 2026-12-20): its questions are
    definitional, Wikipedia + Wikidata verify them on their own,
    and every researched question would otherwise burn 1 of the
    2,500 one-time Serper queries — at learner pace the whole
    budget dies in hours. The LIVE answer path never uses
    free_only — user questions keep the full mix."""
    sources = []
    if not free_only and tavily_configured():
        sources.append((0, "tavily",
                        lambda: tavily_search(query, client=client)))
    if not free_only and serper_configured():
        sources.append((1, "serper",
                        lambda: serper_search(query, client=client)))
    sources.append((2, "ddg",
                    lambda: ddg_instant_answer(query, client=client)))
    sources.append((3, "wikipedia",
                    lambda: _wikipedia_hit(query, client=client)))
    sources.append((4, "direct_fetch",
                    lambda: direct_page_fetch(query, client=client)))
    # SOCIAL (owner order 2026-12-20 ~18:33 PKT): public social
    # posts (Mastodon hashtag timelines — the only unauthenticated
    # social search that works from a server; Threads/Instagram/
    # Facebook/X need a login, DDG/Reddit/Bluesky are bot-blocked
    # from datacenter IPs). Lowest priority, free, so it rides the
    # learner's free-first path too. It NEVER verifies a fact on
    # its own — research_engine excludes origin "social" from the
    # agreement count and the learner's 2-domain gate counts
    # non-social domains only (see app/social_research.py).
    sources.append((5, "social",
                    lambda: _social_hit(query, client=client)))
    return sources


def collect_sources(query: str, client=None, deadline: float | None = None,
                    parallel: bool | None = None,
                    free_only: bool = False):
    """Run EVERY configured source and return all hits.

    Unlike web_search (best-priority hit only), this returns
    [(priority, origin, hit), ...] for every source that answered —
    the Live Research Engine (app/research_engine.py) needs all of
    them to cross-verify (agreement across independent sources,
    conflict detection, freshness). A source that misses (no key,
    quota, error, no answer) is simply absent from the list — never
    an error, never a quota message. Bounded by the deadline; never
    raises. `parallel` defaults to True in production (no client
    passed) and False in tests (a shared mock client must stay
    deterministic); pass True explicitly to test the parallel path.
    """
    if deadline is None:
        deadline = time.monotonic() + config.RESEARCH_DEADLINE_S
    sources = _source_list(query, client, free_only=free_only)
    if parallel is None:
        parallel = client is None
    hits = []
    if parallel:
        from concurrent.futures import ThreadPoolExecutor, wait
        pool = ThreadPoolExecutor(max_workers=len(sources))
        try:
            futures = {pool.submit(fn): (prio, name)
                       for prio, name, fn in sources}
            remaining = deadline - time.monotonic()
            if remaining > 0:
                wait(list(futures), timeout=remaining)
            for fut, (prio, name) in futures.items():
                if not fut.done():
                    fut.cancel()
                    continue
                try:
                    hit = fut.result()
                except Exception:
                    hit = None
                if hit:
                    hits.append((prio, name, hit))
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    else:
        for prio, name, fn in sources:
            if time.monotonic() > deadline:
                break
            try:
                hit = fn()
            except Exception:
                hit = None
            if hit:
                hits.append((prio, name, hit))
    hits.sort(key=lambda item: item[0])
    return hits
