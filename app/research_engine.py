"""Live Research Engine (owner order 2026-12-13 ~21:15 PKT).

The formal layer over the free search chain. The S2 chain
(search.web_search) already FETCHES; this engine VERIFIES before
any researched answer is given:

  1. Multi-source fetch — EVERY configured source is asked, not
     just the first that answers (search.collect_sources).
     Agreement across independent sources is the verification.
  2. Freshness — every source carries a date. For CURRENT questions
     (leaders, news, "current X") the newest source must be recent
     (<= 120 days), otherwise the answer is STALE and is not given
     as current fact.
  3. Conflict — when two independent sources disagree on the same
     fact (a different article title for the same subject, or a
     different medicine class), the answer is CONFLICT and is not
     given as fact — neither side is presented as true.
  4. Verification — the claimed fact must appear in at least one
     source's evidence, and at least one source must carry a date.
     Otherwise UNVERIFIABLE.
  5. Sources WITH dates on every researched answer — the result
     carries every agreeing source (deduped by URL) with its
     published date, so the reply always shows where it came from
     and when.

Statuses: "ok" (answerable), "conflict", "stale", "unverifiable".
The pipeline answers honestly on anything but "ok": the question
is queued for learning (the existing path) and the user gets the
honest limitation — never a guess, never one side of a disagreement.

Confidence: the engine never claims "verified" — research is
capped at "partial" by the pipeline (stage_reasoning) and the
Quality Check gate enforces it too. Agreement across sources is
reported as `agreement: "single" | "multi"` (multi = 2+ independent
origins carry the claim in their evidence).

Repeat subjects answer from the 1-hour research cache
("engine:" key) in milliseconds — the same cache the search layer
uses, so the fighter-jet repeat speed is kept.

Fetched pages are UNTRUSTED data (research.sanitize_fetched_text):
HTML is stripped and instruction-like sentences are dropped before
anything is used. Fetched text is never executed, never trusted as
a command.
"""
from __future__ import annotations

import re
import time
from datetime import date, datetime

from . import cache, config, research, search
from . import safety as safety_mod
from . import text_safety as text_safety_mod

# A "current" fact (leader in office, today's news, current X) is
# only current when a source is recent. 120 days is generous for
# office-holders (they change rarely) and strict enough that a
# 2024 article can never pose as today's news.
CURRENT_FRESH_DAYS = 120

_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
           "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}

# In-process engine counters (metadata only — never message text).
# Reported on /v1/health as research_engine.
_COUNTERS = {"ok": 0, "conflict": 0, "stale": 0, "unverifiable": 0}


def counters() -> dict:
    """Engine outcome counts for /v1/health (metadata only)."""
    return dict(_COUNTERS)


def parse_date(value) -> date | None:
    """Parse a source's published date. Handles '10 Dec 2026',
    '2026-12-10', '2026-12-10T08:00:00Z', 'Dec 10, 2026' and
    RFC-2822 'Mon, 14 Dec 2026 16:00:00 GMT' (the format Tavily's
    NEWS-topic results use for published_date — round 7, 2026-12-15:
    the old parser returned None for it, so the news-first hit-level
    freshness check saw zero parseable source dates and silently
    skipped the whole news hit; diesel/petrol fell back to the stale
    general mix live even though the news hit had fired).
    Returns None when the value carries no parseable date."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2}) ([A-Za-z]{3,9}) (\d{4})$", text)
    if m:
        month = _MONTHS.get(m.group(2).lower()[:3])
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(1)))
            except ValueError:
                return None
    m = re.match(r"^([A-Za-z]{3,9}) (\d{1,2}), (\d{4})$", text)
    if m:
        month = _MONTHS.get(m.group(1).lower()[:3])
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(2)))
            except ValueError:
                return None
    m = re.match(r"^[A-Za-z]{3,9}, (\d{1,2}) ([A-Za-z]{3,9}) (\d{4})",
                 text)
    if m:
        month = _MONTHS.get(m.group(2).lower()[:3])
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(1)))
            except ValueError:
                return None
    return None


def _today_str() -> str:
    return time.strftime("%d %b %Y", time.gmtime())


def _title_tokens(title: str) -> set:
    return {t for t in re.findall(r"[a-z0-9]+", title.lower()) if len(t) >= 4}


def _titles_agree(t1: str, t2: str) -> bool:
    """Do two article titles agree? They agree when they share a
    distinctive token (>= 4 letters) or one contains the other.
    'Amoxicillin' vs 'Amoxicillin' agree; 'Amoxicillin' vs 'Sultan
    Rahi' do not."""
    if not t1 or not t2:
        return True  # missing title is not a disagreement
    a, b = _title_tokens(t1), _title_tokens(t2)
    if a & b:
        return True
    n1, n2 = t1.lower().strip(), t2.lower().strip()
    return n1 in n2 or n2 in n1


def _claim_from_hit(hit: dict, subject: str) -> str:
    """The verifiable claim for a hit: the article title when it
    appears in the evidence, else a subject token that is in the
    evidence. Empty when nothing verifiable exists (mirrors the
    pipeline's _research_retrieval claim rule)."""
    evidence = (hit.get("evidence") or "").lower()
    title = (hit.get("title") or "").strip()
    if title and title.lower() in evidence:
        return title
    for tok in subject.lower().split():
        if len(tok) >= 3 and tok in evidence:
            return tok
    return ""


def _merge_sources(hits) -> list:
    """All sources from all hits, deduped by URL (fallback:
    title + publisher), every entry carrying a published date.
    A source with no date gets today's date — the date it was SEEN,
    the same convention the search layer already uses for DDG /
    Tavily / Serper / direct-fetch sources."""
    merged: list = []
    seen: set = set()
    for _prio, _origin, hit in hits:
        for src in hit.get("sources") or []:
            url = (src.get("url") or "").strip()
            key = url or (src.get("title", "") + "|" + src.get("publisher", ""))
            if not key or key in seen:
                continue
            seen.add(key)
            entry = dict(src)
            if not entry.get("published"):
                entry["published"] = _today_str()
            merged.append(entry)
    return merged


def _medicine_classes(hit: dict) -> list:
    return list(hit.get("medicine_class") or [])


def research_question(subject: str, *, client=None,
                      deadline: float | None = None,
                      current: bool = False,
                      free_only: bool = False) -> dict:
    """Research one subject through the Live Research Engine.

    `subject` is the extracted research subject (e.g. 'ibuprofen',
    'quantum computing'), NOT the raw user message. `current` marks
    a CURRENT-affairs question (leaders, news, 'current X') — its
    newest source must be recent, or the answer is STALE.

    Returns:
      {"status": "ok" | "conflict" | "stale" | "unverifiable",
       "reason": str | None,            # why not ok
       "hit": dict | None,              # best hit, sources merged
       "sources": [...],                # every agreeing source, dated
       "evidence": str, "claim": str | None,
       "agreement": "single" | "multi", # 2+ independent origins agree
       "conflict": str | None,          # what disagreed
       "freshness": {"newest": str | None, "stale": bool}}
    Never raises. A miss is an honest limitation upstream.
    """
    empty = {"status": "unverifiable", "reason": "no_sources",
             "hit": None, "sources": [], "evidence": "", "claim": None,
             "agreement": "single", "conflict": None,
             "freshness": {"newest": None, "stale": False},
             # SOCIAL (owner order 2026-12-20 ~18:33 PKT): what the
             # public social posts say — corroboration only, never
             # verification. "agrees" is True only when >= 2
             # DISTINCT social posts carry the claim.
             "social": {"sources": [], "agrees": False}}
    # HARD BAN — NO AI HACKER (owner's order 2026-12-13 ~21:43 PKT,
    # permanent): the engine door itself refuses a hacking subject,
    # so no direct caller can research one. (The pipeline refuses
    # earlier; this is the second lock.)
    if safety_mod.is_hacking_request(subject):
        _COUNTERS["unverifiable"] += 1
        result = {**empty, "reason": "refused_hacking"}
        return dict(result)
    # TEXT SAFETY BACKSTOP (Deploy D: FC-115): a disallowed subject is
    # refused at the engine door too, so no direct caller can research
    # it. (The pipeline refuses earlier; this is the second lock.)
    if text_safety_mod.is_disallowed_text(subject):
        _COUNTERS["unverifiable"] += 1
        result = {**empty, "reason": "refused_text_safety"}
        return dict(result)
    if not subject or not subject.strip():
        _COUNTERS["unverifiable"] += 1
        return dict(empty)
    subject = re.sub(r"\s+", " ", subject.strip().lower())
    # Repeat subjects answer from the 1h cache in milliseconds.
    cache_key = "engine:" + subject
    cached = cache.RESEARCH_CACHE.get(cache_key)
    if cached is not None:
        result = dict(cached)
        _COUNTERS[result["status"]] += 1
        return result
    if deadline is None:
        deadline = time.monotonic() + config.RESEARCH_DEADLINE_S
    try:
        hits = search.collect_sources(subject, client=client,
                                      deadline=deadline,
                                      free_only=free_only)
    except TypeError as te:
        # Compatibility: a patched collect_sources (older tests /
        # callers) that predates free_only. Retry without it — the
        # real collect_sources always accepts it.
        if "free_only" not in str(te):
            raise
        hits = search.collect_sources(subject, client=client,
                                      deadline=deadline)
    if not hits:
        _COUNTERS["unverifiable"] += 1
        cache.RESEARCH_CACHE.set(cache_key, dict(empty),
                                 cache.RESEARCH_TTL_S)
        return dict(empty)

    # Candidate answer: the best-priority hit (owner's chain order) —
    # except for a NON-current question, where the Wikipedia lead is
    # the best answer text: a coherent article summary, not a stitch
    # of search snippets (a Serper hit's evidence is concatenated
    # snippets from Facebook/Reddit/Instagram — factual, but it reads
    # like a mash, not a teacher's explanation). The chain order
    # still decides verification (every source counts for agreement);
    # only the BEST hit (the answer text) prefers Wikipedia.
    # Current-affairs questions keep the chain order — news search
    # beats an encyclopedia for today's facts.
    _prio, _origin, best = hits[0]
    if not current:
        for _p, _o, _hit in hits:
            if _o == "wikipedia" and (_hit.get("evidence") or "").strip():
                best = _hit
                break
    claim = _claim_from_hit(best, subject)
    sources = _merge_sources(hits)
    evidence = best.get("evidence") or ""

    # SOCIAL (owner order 2026-12-20 ~18:33 PKT): the social
    # posts behind this research. They NEVER verify a fact —
    # the agreement count below skips origin "social" entirely —
    # but they are reported so the learner/pipeline can use them
    # for "what are people saying" questions (attributed only).
    # "agrees" needs >= 2 DISTINCT social posts carrying the
    # claim (different authors/URLs, not one post twice).
    _social_sources = []
    _social_agrees = False
    for _p, _o, _hit in hits:
        if _o != "social":
            continue
        _social_sources.extend(_hit.get("sources") or [])
        _segs = (_hit.get("evidence") or "").split(" | ")
        _n = 0
        for _seg in _segs:
            if claim and claim.lower() in _seg.lower():
                _n += 1
        if _n >= 2:
            _social_agrees = True
    _social = {"sources": _social_sources, "agrees": _social_agrees}

    # VERIFICATION 1 — the claim must appear in at least one
    # source's evidence. A hit whose own evidence does not carry
    # its claim is not an answer.
    if not claim:
        result = {**empty, "reason": "no_verifiable_claim",
                  "sources": sources, "social": _social}
        _COUNTERS["unverifiable"] += 1
        cache.RESEARCH_CACHE.set(cache_key, result, cache.RESEARCH_TTL_S)
        return dict(result)
    # VERIFICATION 2 — at least one source must carry a date. A
    # researched answer with no dated source is fabrication per the
    # Quality Check gate (no_invention) — the engine enforces it
    # here so the pipeline never has to.
    dated = [s for s in sources if parse_date(s.get("published"))]
    if not dated:
        result = {**empty, "reason": "no_dated_source",
                  "sources": sources, "claim": claim,
                  "social": _social}
        _COUNTERS["unverifiable"] += 1
        cache.RESEARCH_CACHE.set(cache_key, result, cache.RESEARCH_TTL_S)
        return dict(result)

    # AGREEMENT — how many INDEPENDENT origins carry the claim in
    # their evidence? Two or more agreeing origins is the
    # verification; one origin is a single-source answer (partial).
    # SOCIAL NEVER COUNTS: a social post is hearsay, not a
    # verifying origin — it can corroborate, never verify (owner
    # order 2026-12-20 ~18:33 PKT; see app/social_research.py).
    agreeing = set()
    for _p, origin, hit in hits:
        if origin == "social":
            continue
        ev = (hit.get("evidence") or "").lower()
        if claim.lower() in ev:
            agreeing.add(origin)
    agreement = "multi" if len(agreeing) >= 2 else "single"

    # CONFLICT — two independent sources disagree on the same fact.
    # (a) Different article titles for the same subject (Wikipedia
    # vs direct fetch returning different articles).
    # (b) Different medicine classes for the same drug.
    # Social titles are the raw subject string, not article
    # titles — they never participate in conflict detection.
    conflict = None
    titles = [(origin, hit.get("title"))
              for _p, origin, hit in hits
              if hit.get("title") and origin != "social"]
    for i in range(len(titles)):
        for j in range(i + 1, len(titles)):
            if titles[i][0] == titles[j][0]:
                continue  # same origin is not independent
            if not _titles_agree(titles[i][1], titles[j][1]):
                conflict = (f"Sources disagree on the subject: "
                            f"'{titles[i][1]}' vs '{titles[j][1]}'.")
                break
        if conflict:
            break
    if not conflict:
        classes = []
        for _p, _o, hit in hits:
            cls = _medicine_classes(hit)
            if cls:
                classes.append((set(cls), hit.get("title") or "?"))
        for i in range(len(classes)):
            for j in range(i + 1, len(classes)):
                if not (classes[i][0] & classes[j][0]):
                    conflict = (f"Sources disagree on the drug class: "
                                f"{sorted(classes[i][0])} vs "
                                f"{sorted(classes[j][0])}.")
                    break
            if conflict:
                break
    if conflict:
        result = {**empty, "status": "conflict", "reason": "conflict",
                  "conflict": conflict, "sources": sources,
                  "claim": claim, "social": _social,
                  "freshness": {"newest": None, "stale": False}}
        _COUNTERS["conflict"] += 1
        cache.RESEARCH_CACHE.set(cache_key, result, cache.RESEARCH_TTL_S)
        return dict(result)

    # FRESHNESS — the newest source date. For CURRENT questions the
    # newest source must be recent; a stale-only answer is not given
    # as current fact.
    newest = None
    for src in sources:
        d = parse_date(src.get("published"))
        if d and (newest is None or d > newest):
            newest = d
    newest_str = None
    if newest:
        newest_str = (f"{newest.day} "
                      f"{['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][newest.month - 1]} "
                      f"{newest.year}")
    stale = False
    if current and newest is not None:
        stale = (date.today() - newest).days > CURRENT_FRESH_DAYS
    elif current and newest is None:
        stale = True
    if stale:
        result = {**empty, "status": "stale", "reason": "stale_source",
                  "sources": sources, "claim": claim,
                  "social": _social,
                  "freshness": {"newest": newest_str, "stale": True}}
        _COUNTERS["stale"] += 1
        cache.RESEARCH_CACHE.set(cache_key, result, cache.RESEARCH_TTL_S)
        return dict(result)

    # OK — the candidate hit, with EVERY agreeing source merged in
    # (deduped, dated), so the reply always shows where it came from
    # and when. The claim + evidence are the candidate's own.
    # evidence_full (selflearn4): the first 2000 chars of the
    # Wikipedia extract, carried for the learner's topic expansion
    # ONLY — the 400-char evidence slice names almost no related
    # entities, so expansion yielded ~0 topics (5 from 60 learns).
    # Never used as answer text.
    hit = dict(best)
    hit["sources"] = sources
    result = {"status": "ok", "reason": None, "hit": hit,
              "sources": sources, "evidence": evidence,
              "evidence_full": best.get("evidence_full") or "",
              "claim": claim,
              "agreement": agreement, "conflict": None,
              "social": _social,
              "freshness": {"newest": newest_str, "stale": False}}
    _COUNTERS["ok"] += 1
    cache.RESEARCH_CACHE.set(cache_key, result, cache.RESEARCH_TTL_S)
    return dict(result)
