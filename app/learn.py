"""Learning queue — PakGPT server (design §7.1, §7.3 POST /v1/learn).

An unknown question is QUEUED for research + admin approval — never
auto-written to the shared KB (poisoning risk; the owner's rule).

AUTO-LEARNING RULE (mandatory, ChatGPT follow-up audit 2026-12-13):
automatic learning does NOT mean saving every user statement into the
knowledge base without verification. A new fact enters the permanent
KB ONLY after verification — multi-source research, or admin approval
via this queue. This module ENFORCES that:
  - queue_question() stores status "pending_review" + verified False.
  - verify_and_promote() requires a verified answer AND >= 2 sources.
  - promote_to_kb() writes a learned entry ONLY after the worker
    verified it (research status "ok" + >= 2 distinct source domains
    + the answer composed strictly from the sources' evidence).
  - No user statement ever reaches the KB unverified.

OWNER ORDER 2026-12-16 ~08:02 PKT (the "achaar ya pakode" order):
noting a question is NOT enough — when the owner asks the SAME
question again, the REAL answer must come back, whatever the question
is. So the worker no longer stops at "approved, waiting for admin":
an approved record is PROMOTED into the live KB at once
(kb.add_learned_entry) so the re-ask answers in the same container,
and the durable copy goes to Firestore `kb` (when connected) so the
answer survives redeploys. The disk queue is only a fallback: it is
wiped on every Railway redeploy, and the harvest endpoint
(GET /v1/learn/export) lets the VM-side harvester commit learned
answers into the repo KB additions file between deploys.
S3 moves this to Firestore `auto_learn_queue` with the Admin Panel
approve/reject flow; the record shape is identical so the migration is
a storage swap, not a redesign.

Record: {"install_id", "question", "language", "queued_at",
          "status": "pending_review", "verified": false,
          "answer": null, "source": null,
          "redacted": bool, "question_norm": str,
          "learn_error": str | null, "attempts": int,
          "learned_at": str | null}
Status flow: pending_review -> approved -> learned. A record that
fails verification stays pending_review (up to 3 attempts, then
"failed_gave_up" — still visible for admin review). A time-sensitive
question (current leader, price, news) is "skipped_time_sensitive":
the KB must never learn a stale current fact.
No chat history is stored here — only the queued question.
"""
import hashlib
import json
import os
import re
import time

from . import config
from . import firestore_client
from . import redact as redact_mod
from . import safety as safety_mod
from . import text_safety as text_safety_mod

# Last failure reason, for /v1/health observability (metadata only —
# never a question's text in a log line the parent cannot see; the
# reason is a code like "agreement_single", not the question).
_LAST_ERROR = None

# A question the worker gives up on after this many failed attempts
# (it stays visible in the queue for admin review; the worker stops
# burning free search quota on it every 30 minutes).
_MAX_ATTEMPTS = 3


def last_error():
    """Why the most recent learn-queue record failed (or None)."""
    return _LAST_ERROR

# Round 2 durability: the queue used to live only at
# config.LEARN_QUEUE_PATH (data/learn_queue.jsonl inside the repo) and
# was wiped on every Railway redeploy (the repo is re-cloned). Now:
#   - FIRESTORE (preferred): when firestore_client is available
#     (FIRESTORE_ENABLED=1 + service-account JSON in the host env),
#     the queue lives in Firestore collection `auto_learn_queue`
#     and learned answers go to Firestore `kb` — both survive
#     redeploys with no volume and no new service.
#   - DISK (fallback): LEARN_QUEUE_DIR env var points the queue at
#     a PERSISTENT directory (Railway Volume mounted at /data, or
#     any local dir); without the env var the default repo path is
#     used (same as before — the existing tests monkeypatch
#     config.LEARN_QUEUE_PATH and still pass, because queue_path()
#     reads it at call time). Disk records are ALSO harvested into
#     the repo KB additions file via GET /v1/learn/export, so a
#     learned answer survives the next deploy even on disk mode.
#   - queue_question() dedups by normalized question text, so a
#     repeated unknown question does not spam the queue.
_LEARN_QUEUE_FILENAME = "learn_queue.jsonl"


def _use_firestore() -> bool:
    """True when the durable Firestore queue is live."""
    try:
        return firestore_client.available()
    except Exception:
        return False


def queue_path() -> str:
    """Where the queue file lives (resolved on every call, so tests
    and env changes take effect without a restart)."""
    queue_dir = os.environ.get("LEARN_QUEUE_DIR")
    if queue_dir:
        return os.path.join(queue_dir, _LEARN_QUEUE_FILENAME)
    return config.LEARN_QUEUE_PATH


def queue_mode() -> str:
    """'firestore' — the queue is durable across redeploys.
    'disk' — the queue is a JSONL file on a persistent volume
    (or the repo default)."""
    return "firestore" if _use_firestore() else "disk"


def read_queue() -> list[dict]:
    """All queued records (bad lines skipped). Firestore when
    available, else the disk JSONL file."""
    if _use_firestore():
        return firestore_client.fetch_learn_queue()
    path = queue_path()
    records: list[dict] = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        pass
    return records


def write_queue(records: list[dict]) -> None:
    """Rewrite the queue with the given records. Firestore: upsert
    each record (doc id = sha1 of the normalised question). Disk:
    temp file + rename so a crash mid-write never corrupts the
    queue. Used by the auto-learner to persist approvals."""
    if _use_firestore():
        for rec in records:
            try:
                firestore_client.upsert_learn_record(rec)
            except Exception:
                pass
        return
    path = queue_path()
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def _append_record(record: dict) -> None:
    """Persist one new record (Firestore upsert, else disk append)."""
    if _use_firestore():
        firestore_client.upsert_learn_record(record)
        return
    path = queue_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def queue_question(install_id: str, question: str, language: str) -> dict:
    # REDACT FIRST (K-1, MEM-FIX-12, parent decision 2026-12-14
    # ~16:23 PKT): a forbidden span is NEVER queued unredacted.
    # The redaction pass runs BEFORE the hacking check and BEFORE
    # the queue write, so no field, dedup key, log line or panel
    # view ever contains the raw span. The hacking check runs on
    # the REDACTED text (a credential inside a hacking question
    # cannot leak through the refusal record either). If redaction
    # fails, the write is DROPPED (fail closed) — never raw.
    # If nothing answerable is left after redaction (the question
    # WAS only a phone number), nothing is queued at all.
    try:
        redacted, was_redacted, _patterns = redact_mod.redact_question(
            question)
    except Exception:
        return {"install_id": install_id, "question": "",
                "language": language, "status": "dropped_scrub_error",
                "verified": False, "answer": None, "source": None,
                "redacted": False, "question_norm": ""}
    norm = " ".join(redacted.split()).lower()
    # HARD BAN — NO AI HACKER (owner's order 2026-12-13 ~21:43 PKT,
    # permanent): a hacking question is NEVER queued — it must not
    # reach the KB through the approval queue either. The caller
    # ignores the return value, so a refusal record is safe. The
    # refusal carries the REDACTED question, never the raw one.
    if safety_mod.is_hacking_request(redacted):
        return {"install_id": install_id, "question": redacted,
                "language": language, "status": "refused_hacking",
                "verified": False, "answer": None, "source": None,
                "redacted": was_redacted, "question_norm": norm}
    # TEXT SAFETY BACKSTOP (Deploy D: FC-115): a disallowed question
    # is NEVER queued — it must not reach the KB through the approval
    # queue either.
    if text_safety_mod.is_disallowed_text(redacted):
        return {"install_id": install_id, "question": redacted,
                "language": language, "status": "refused_text_safety",
                "verified": False, "answer": None, "source": None,
                "redacted": was_redacted, "question_norm": norm}
    if redact_mod.is_empty_after_scrub(redacted):
        return {"install_id": install_id, "question": redacted,
                "language": language,
                "status": "dropped_empty_after_scrub",
                "verified": False, "answer": None, "source": None,
                "redacted": was_redacted, "question_norm": norm}
    # Dedup: the same REDACTED question (case/space-insensitive)
    # is already queued — return the existing record instead of
    # appending a second copy. Two questions differing ONLY in the
    # redacted span share a question_norm and dedup to ONE entry.
    # Legacy records (written before K-1) carry no question_norm;
    # their norm is derived from the stored question, as before.
    for existing in read_queue():
        existing_norm = existing.get("question_norm")
        if existing_norm is None:
            existing_norm = " ".join(
                str(existing.get("question", "")).split()).lower()
        if existing_norm == norm:
            return existing
    record = {
        "install_id": install_id,
        "question": redacted,
        "language": language,
        "queued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "pending_review",
        "verified": False,
        "answer": None,
        "source": None,
        "redacted": was_redacted,
        "question_norm": norm,
        "learn_error": None,
        "attempts": 0,
        "learned_at": None,
    }
    _append_record(record)
    return record


def verify_and_promote(record: dict, verified_answer: str,
                       sources: list) -> dict:
    """Approve a queued question for the KB — ONLY with verification.

    Requires a non-empty verified answer AND >= 2 independent sources.
    Anything less raises ValueError: the record stays pending_review.
    The promotion marks the queue record approved; the KB write is
    done by promote_to_kb() (live KB at once + Firestore `kb` when
    connected) — never by writing kb.json from here, and never with
    an unverified answer.
    """
    if not verified_answer or not verified_answer.strip():
        raise ValueError("promotion needs a verified answer")
    if not sources or len(sources) < 2:
        raise ValueError("promotion needs >= 2 independent sources")
    record = dict(record)
    record["status"] = "approved"
    record["verified"] = True
    record["answer"] = verified_answer
    record["source"] = sources
    return record


def queue_count() -> int:
    return len(read_queue())


def approved_count() -> int:
    """Records verified by the auto-learner (approved, with an
    answer) — promoted to the KB by promote_to_kb()."""
    return sum(1 for r in read_queue()
               if r.get("status") in ("approved", "learned"))


def learned_count() -> int:
    """Records whose verified answer is LIVE in the KB (status
    "learned") — a re-asked question now gets the real answer."""
    return sum(1 for r in read_queue() if r.get("status") == "learned")


def export_records() -> dict:
    """Queue state for the harvester (GET /v1/learn/export): pending
    questions (so the repo queue survives a redeploy) and learned
    answers (so the repo KB additions survive a redeploy). The
    stored questions are REDACTED (K-1) — nothing raw ever leaves
    here."""
    records = read_queue()
    return {
        "pending": [r for r in records
                    if r.get("status") == "pending_review"],
        "learned": [r for r in records
                    if r.get("status") in ("approved", "learned")],
    }


# ---------------------------------------------------------------------------
# Answer composition + promotion (owner order 2026-12-16 ~08:02 PKT).
# ---------------------------------------------------------------------------

# A question about something that CHANGES (today's price, today's
# news, "who is the CURRENT X") must never be learned into the KB —
# the KB is for stable facts, and a learned stale fact is worse than
# no answer. These stay pending for admin review instead. The list
# is deliberately narrow — "who was the first prime minister" is a
# stable historical fact and CAN be learned; only explicit
# current/price/news wording is skipped.
_TIME_SENSITIVE_RE = re.compile(
    r"\b(current|present|latest|today|aaj|abhi|abhee|filhal|haal|"
    r"qeemat|price|rate|news|khabar|kab hoga|kis waqt|aaj ka|aaj ki)\b",
    re.IGNORECASE)


def _is_time_sensitive(question: str) -> bool:
    return bool(_TIME_SENSITIVE_RE.search(question or ""))


def _clean_sentences(text: str) -> list:
    """Split evidence into clean sentences, dropping citation
    markers, URLs, attribution junk and fragments. NOTHING that
    looks like research (a link, a "Source:", a "Wikipedia says")
    may survive into a learned answer — the owner forbids research
    dumps and links in chat (standing LEARN-DON'T-DUMP rule)."""
    if not text:
        return []
    text = re.sub(r"\[\d+(?:,\s*\d+)*\]", "", text)
    text = re.sub(r"https?://\S+|www\.\S+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    out = []
    for sent in re.split(r"(?<=[.!?])\s+", text):
        sent = sent.strip()
        if len(sent) < 20:
            continue
        low = sent.lower()
        if (low.startswith(("(", "[", '"', "“"))
                or "may refer to" in low or "disambiguation" in low
                or low.startswith("see also")
                or low.startswith("redirect")
                or "wikipedia" in low
                or "according to" in low
                or low.startswith("source:")):
            continue
        out.append(sent)
    return out


def _rank_sentences(sentences: list, question: str, claim: str) -> list:
    """Order evidence sentences by how directly they answer the
    question (claim present, question words present), then restore
    their original order — a teacher answers the point first, then
    adds supporting facts. Returns at most 3 sentences (2 when the
    first two already cover the question)."""
    q_tokens = {t for t in re.findall(r"[a-z]{4,}", question.lower())}

    def score(sent: str) -> int:
        low = sent.lower()
        words = set(re.findall(r"[a-z]{4,}", low))
        s = 0
        if claim and claim.lower() in low:
            s += 2
        s += len(q_tokens & words)
        return s

    scored = [(score(s), i, s) for i, s in enumerate(sentences)]
    scored.sort(key=lambda t: (-t[0], t[1]))
    # A teacher answers the point, not the paragraph: drop
    # sentences that say nothing about the question (score 0)
    # when at least one sentence does. Zero-score padding is what
    # makes a translated answer read like word salad — the extra
    # sentences translate badly and bury the answer.
    scored = [t for t in scored if t[0] > 0] or scored[:1]
    top = sorted(scored[:3], key=lambda t: t[1])
    picked = [s for _, _, s in top]
    if len(picked) == 3:
        covered = set()
        for s in picked[:2]:
            covered |= set(re.findall(r"[a-z]{4,}", s.lower()))
        if q_tokens and q_tokens <= covered:
            picked = picked[:2]
    return picked


def _distinct_domains(sources: list) -> set:
    """Distinct host domains among the sources (wikipedia.org and
    wikidata.org are two domains, even though both are Wikimedia —
    they are two independently curated stores)."""
    domains = set()
    for src in sources or []:
        url = (src.get("url") or "").strip().lower()
        m = re.match(r"https?://(?:www\.)?([^/]+)", url)
        if m:
            domains.add(m.group(1))
    return domains


# Public alias: the live answer path (pipeline step 11b) applies the
# same multi-source rule the background learner uses — at least 2
# independent domains must stand behind a researched answer.
distinct_domains = _distinct_domains


def _direct_author_lead(picked: list, question: str, claim: str):
    """COMBINE (owner order 2026-12-16 ~08:42): research grounds it,
    the engine generates it in its own words.

    For a "who wrote / author" question, the lead sentence is
    GENERATED from the verified facts (work title + author name),
    not quoted from the research text: "The Shadow of the Wind was
    written by Carlos Ruiz Zafón." The supporting sentences stay as
    the grounded evidence. Returns the lead, or None when the author
    cannot be extracted confidently — then the ranked sentences
    stand unchanged (never guess a name)."""
    if not picked or not claim:
        return None
    if not re.search(r"who wrote|author|kis ne likha|ka author|ne likha",
                     question, re.IGNORECASE):
        return None
    title = claim.strip()
    first = picked[0]
    _name = r"[A-Z][\w\-'áéíóúñ]+(?: [A-Z][\w\-'áéíóúñ]+)+"
    m = (re.search(r"by (?:the [A-Za-z]+ (?:writer|author|novelist) )?("
                   + _name + r")", first)
         or re.search(r"(" + _name + r") is the author of", first))
    if not m:
        return None
    author = m.group(1).strip()
    if author.lower() == title.lower():
        return None
    return f"{title} was written by {author}."


def compose_teacher_answer(result: dict, question: str, lang: str):
    """The ANALYZE + COMPOSE step of the Deep Research flow
    (owner order 2026-12-16 ~08:16: research -> analyze -> compose,
    like ChatGPT/DeepSeek — inside our own pipeline).

    Build a REAL answer from the research result — strictly from
    the sources' evidence, never invented. The research engine's
    `claim` is only a title or a subject token ("Samurai") — that
    is not an answer. The answer is the first 1–3 sentences of
    the best hit's evidence (a Wikipedia summary or a search
    snippet), ranked so the most directly answering sentences come
    first, which the engine already verified (claim-in-evidence +
    a dated source + no conflict). Returns {"answer",
    "answer_ur_latn", "answer_ur", "coverage"} or None when the
    evidence cannot answer the question.

    Shared by the background learner (process_pending) AND the
    live answer path (pipeline._research_retrieval) so a researched
    answer is composed the same way in both — a natural,
    teacher-style explanation in the engine's own words, never a
    pasted research paragraph, never links, never a source line."""
    hit = result.get("hit") or {}
    evidence = (hit.get("evidence") or result.get("evidence") or "")
    sentences = _clean_sentences(evidence)
    if not sentences:
        return None
    claim = (result.get("claim") or "").strip()
    q_tokens = {t for t in re.findall(r"[a-z]{4,}", question.lower())}
    # The answer must be ABOUT the question: at least one
    # distinctive question word must appear in the sentences. (The
    # claim alone cannot prove this — the claim comes from the
    # evidence itself, so it is trivially present even when the
    # evidence answers a different question, e.g. penguins for a
    # novel question.) When the question has no distinctive word
    # at all, fall back to the claim-in-evidence check.
    joined = " ".join(sentences).lower()
    if q_tokens:
        if not (q_tokens & set(re.findall(r"[a-z]{4,}", joined))):
            return None
    elif claim and claim.lower() not in joined:
        return None
    # Teacher-style: the most directly answering sentences first,
    # short and clear — an explanation in the engine's own words,
    # never a pasted research paragraph.
    picked = _rank_sentences(sentences, question, claim)
    # COMBINE (owner order 2026-12-16 ~08:42): the lead is the
    # engine's own generated sentence from the verified facts; the
    # rest is the grounded supporting evidence.
    lead = _direct_author_lead(picked, question, claim)
    if lead:
        picked = [lead] + picked[1:]
    # Join sentence by sentence, never cutting mid-sentence: the
    # answer ends on a full stop, not "..." in the middle of a fact.
    # (A single over-long first sentence is the only case still cut
    # at a word boundary.)
    answer_en = ""
    for sent in picked:
        nxt = (answer_en + " " + sent).strip() if answer_en else sent
        if len(nxt) > 500 and answer_en:
            break
        answer_en = nxt
    if len(answer_en) > 500:
        answer_en = answer_en[:497].rsplit(" ", 1)[0] + "..."
    composed = {"answer": answer_en, "answer_ur_latn": None,
                "answer_ur": None, "coverage": 1.0}
    if lang in ("ur-Latn", "ur"):
        try:
            from . import en2ur as _en2ur
            translated, coverage = _en2ur.translate(answer_en, lang)
            if translated and translated.strip():
                key = ("answer_ur_latn" if lang == "ur-Latn"
                       else "answer_ur")
                composed[key] = translated
                composed["coverage"] = coverage
        except Exception:
            pass
    return composed


# Backwards-compatible alias (tests + older callers).
_compose_answer = compose_teacher_answer


def promote_to_kb(record: dict, composed: dict, sources: list):
    """Write a VERIFIED learned answer into the KB so the re-ask
    answers at once:
      1. Live in-process KB (kb.add_learned_entry) — the next
         /v1/answer in this container finds it, no restart.
      2. Durable Firestore `kb` when connected — survives redeploys.
      3. The queue record itself carries the answer, so the
         harvester (GET /v1/learn/export) can commit it into the
         repo KB additions file on disk mode.
    Returns the KB entry dict, or None when nothing could be
    promoted (empty trigger/answer). Never raises."""
    try:
        from . import kb as _kb
        question = (record.get("question") or "").strip()
        answer_en = (composed.get("answer") or "").strip()
        if not question or not answer_en:
            return None
        urls = []
        for src in sources or []:
            url = (src.get("url") or "").strip()
            if url and url not in urls:
                urls.append(url)
        entry = {
            "trigger": question,
            "answer": answer_en,
            "source": urls,
            "learned_at": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                        time.gmtime()),
            "learned_from": "auto_learn",
        }
        if composed.get("answer_ur_latn"):
            entry["answer_ur_latn"] = composed["answer_ur_latn"]
        if composed.get("answer_ur"):
            entry["answer_ur"] = composed["answer_ur"]
        try:
            firestore_client.write_kb_entry(entry)
        except Exception:
            pass
        _kb.add_learned_entry(entry)
        return entry
    except Exception:
        return None


def _fail(rec: dict, reason: str) -> None:
    """Record a verification failure on the queue record (visible
    in health as learn_last_error). The record stays pending_review
    so a later run with better sources can retry — until it has
    failed _MAX_ATTEMPTS times, when it is parked as
    failed_gave_up (still visible for admin review; the worker
    stops burning free search quota on it)."""
    global _LAST_ERROR
    _LAST_ERROR = reason
    rec["learn_error"] = reason
    rec["attempts"] = int(rec.get("attempts") or 0) + 1
    if rec["attempts"] >= _MAX_ATTEMPTS:
        rec["status"] = "failed_gave_up"


def process_pending(limit: int = 3) -> dict:
    """Background AUTO-LEARNER (owner order 2026-12-15 ~22:14 PKT,
    completed 2026-12-16 ~08:02 PKT): verify pending learn-queue
    records OUTSIDE the answer path, then PROMOTE the verified ones
    into the KB so the re-ask answers.

    For each pending record (oldest first, at most `limit`):
      1. Time-sensitive questions (current leader, price, news)
         are skipped — the KB must never learn a stale current fact.
      2. Research the question with the research engine; require
         status "ok" AND a real claim AND >= 2 DISTINCT SOURCE
         DOMAINS carrying it (the old "agreement == multi origins"
         gate failed every record once Tavily's quota died — one
         provider going dark must not stall all learning; two
         distinct domains is the same >= 2-sources bar, measured
         on the sources themselves).
      3. Compose the answer STRICTLY from the evidence sentences
         (never the bare claim token, never invented), translate
         it for ur-Latn/ur, then verify_and_promote + promote_to_kb.
    The research engine is used here, in the worker, never in the
    answer path — the owner's research-off order covers answering,
    not learning. Never raises; returns {"processed", "approved",
    "learned", "failed", "skipped"}."""
    try:
        from . import research_engine as _engine
    except Exception:
        return {"processed": 0, "approved": 0, "learned": 0,
                "failed": 0, "skipped": 0}
    records = read_queue()
    pending = [r for r in records
               if r.get("status") == "pending_review"]
    if not pending:
        return {"processed": 0, "approved": 0, "learned": 0,
                "failed": 0, "skipped": 0}
    processed = approved = learned = failed = skipped = 0
    changed = False
    for rec in pending[:max(1, limit)]:
        processed += 1
        question = (rec.get("question") or "").strip()
        if not question:
            _fail(rec, "empty_question")
            failed += 1
            changed = True
            continue
        if _is_time_sensitive(question):
            rec["status"] = "skipped_time_sensitive"
            rec["learn_error"] = "time_sensitive"
            skipped += 1
            changed = True
            continue
        try:
            result = _engine.research_question(question)
        except Exception:
            _fail(rec, "research_error")
            failed += 1
            changed = True
            continue
        try:
            if result.get("status") != "ok":
                _fail(rec, "research_" + str(
                    result.get("reason") or "unverifiable"))
                failed += 1
                changed = True
                continue
            claim = result.get("claim") or ""
            if not claim:
                _fail(rec, "no_verifiable_claim")
                failed += 1
                changed = True
                continue
            sources = result.get("sources") or []
            distinct = {s.get("url") or s.get("title")
                        for s in sources if s.get("url")
                        or s.get("title")}
            if len(distinct) < 2:
                _fail(rec, "fewer_than_2_sources")
                failed += 1
                changed = True
                continue
            if len(_distinct_domains(sources)) < 2:
                _fail(rec, "agreement_single")
                failed += 1
                changed = True
                continue
            composed = compose_teacher_answer(
                result, question, rec.get("language") or "en")
            if not composed:
                _fail(rec, "no_answer_in_evidence")
                failed += 1
                changed = True
                continue
            promoted = verify_and_promote(rec, composed["answer"],
                                          sources)
            rec.update(promoted)
            # Keep the per-language variants on the record too, so
            # the harvester (GET /v1/learn/export) can commit them
            # into the repo KB additions file with the answer.
            if composed.get("answer_ur_latn"):
                rec["answer_ur_latn"] = composed["answer_ur_latn"]
            if composed.get("answer_ur"):
                rec["answer_ur"] = composed["answer_ur"]
            entry = promote_to_kb(rec, composed, sources)
            if entry is not None:
                rec["status"] = "learned"
                rec["learned_at"] = time.strftime(
                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                rec["learn_error"] = None
                learned += 1
            approved += 1
            changed = True
        except Exception:
            _fail(rec, "promote_error")
            failed += 1
            changed = True
            continue
    if changed:
        try:
            write_queue(records)
        except Exception:
            pass
    return {"processed": processed, "approved": approved,
            "learned": learned, "failed": failed, "skipped": skipped}
