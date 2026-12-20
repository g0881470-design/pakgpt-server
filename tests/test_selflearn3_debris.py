"""selflearn3 tests (owner order 2026-12-20 ~08:15 PKT): the composer
debris wart + self-driven topic expansion + per-record durable
queue writes.

1. DEBRIS: research evidence from Tavily/Serper carries YouTube
   title / channel / auto-dubbed fragments. The composer must strip
   them BEFORE composing — a debris sentence that becomes picked[0]
   is exempt from the verbatim guard and was served as the answer
   ("| Summary of Midnight's Children Way To Knowledge
   Auto-dubbed…").
2. EXPANSION: after each verified learn the learner grows its own
   frontier from the research evidence (definitional entities become
   new topics), so the 76-topic curriculum never runs dry.
3. DURABILITY: queue writes are per-record with a visible failure
   counter — a learn whose record write fails must not vanish
   silently on restart (the 08:14 Rushdie wipe).
"""
import pytest

from app import learn as learn_mod
from app import pipeline
from app import self_learn as self_mod
from app import kb as kb_mod

INSTALL = "11111111-1111-4111-8111-111111111111"

QUESTION = "Midnight's Children kis ne likhi"
CLAIM = "Midnight's Children"  # the real research claim is the title

DEBRIS_CASES = [
    ("debris as its own sentence",
     "Midnight's Children is a 1981 novel by Indian-British writer "
     "Salman Rushdie. | Summary of Midnight's Children Way To "
     "Knowledge Auto-dubbed"),
    ("debris first, then the fact",
     "Summary of Midnight's Children | Way To Knowledge Auto-dubbed. "
     "Midnight's Children is a 1981 novel by Indian-British writer "
     "Salman Rushdie. The novel won the Booker Prize in 1981."),
    ("channel tail on a good sentence",
     "Midnight's Children is a 1981 novel by Indian-British writer "
     "Salman Rushdie | Way To Knowledge. It won the Booker Prize "
     "in 1981."),
    ("provided-to-youtube clause",
     "Midnight's Children is a 1981 novel by Indian-British writer "
     "Salman Rushdie, provided to YouTube by Way To Knowledge. "
     "It won the Booker Prize in 1981."),
]

DEBRIS_MARKERS = ("auto-dubbed", "auto-generated", "|",
                  "way to knowledge", "provided to youtube")


def _compose(evidence, question=QUESTION, claim=CLAIM, lang="en"):
    result = {"hit": {"evidence": evidence}, "claim": claim,
              "evidence": evidence}
    return learn_mod.compose_teacher_answer(result, question, lang)


# ---------------------------------------------------------------------------
# Fixtures (mirroring test_auto_learn.py — module-local here).
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_queue(monkeypatch, tmp_path):
    """Point the learn queue at an empty temp dir (disk mode)."""
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_path))
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: False)
    return tmp_path


@pytest.fixture
def clean_kb():
    """Drop in-memory learned entries after each test."""
    yield
    kb_mod.reload_kb()


# ---------------------------------------------------------------------------
# 1. Debris sanitizer
# ---------------------------------------------------------------------------

def test_strip_video_debris_removes_title_fragments():
    for name, evidence in DEBRIS_CASES:
        clean = learn_mod.strip_video_debris(evidence)
        for marker in DEBRIS_MARKERS:
            assert marker not in clean.lower(), (name, clean)
        assert "Salman Rushdie" in clean, (name, clean)
    # A clean sentence is untouched.
    clean = learn_mod.strip_video_debris(
        "Midnight's Children is a 1981 novel by Indian-British "
        "writer Salman Rushdie. It won the Booker Prize in 1981.")
    assert clean == ("Midnight's Children is a 1981 novel by "
                     "Indian-British writer Salman Rushdie. It won "
                     "the Booker Prize in 1981.")


def test_clean_sentences_drops_debris_sentences():
    sents = learn_mod._clean_sentences(
        "Midnight's Children is a 1981 novel by Indian-British "
        "writer Salman Rushdie. | Summary of Midnight's Children "
        "Way To Knowledge Auto-dubbed")
    assert len(sents) == 1
    assert "Salman Rushdie" in sents[0]


@pytest.mark.parametrize("name,evidence", DEBRIS_CASES)
def test_compose_clean_rushdie_from_debris_evidence(name, evidence):
    composed = _compose(evidence)
    assert composed is not None, name
    ans = composed["answer"]
    assert "Salman Rushdie" in ans, (name, ans)
    for marker in DEBRIS_MARKERS:
        assert marker not in ans.lower(), (name, ans)


def test_compose_debris_only_evidence_returns_none():
    composed = _compose(
        "Summary of Midnight's Children | Way To Knowledge "
        "Auto-dubbed")
    assert composed is None


def test_process_pending_learns_clean_from_debris_evidence(
        tmp_queue, clean_kb, monkeypatch):
    """End to end: the worker learns Rushdie from debris-carrying
    evidence, and the re-ask answers clean — no title debris, no
    Hamlet fallback."""
    learn_mod.queue_question(INSTALL, QUESTION, "en")
    evidence = ("Summary of Midnight's Children | Way To Knowledge "
                "Auto-dubbed. Midnight's Children is a 1981 novel "
                "by Indian-British writer Salman Rushdie. The novel "
                "won the Booker Prize in 1981.")
    sources = [
        {"url": "https://en.wikipedia.org/wiki/Midnight%27s_Children",
         "title": "Midnight's Children"},
        {"url": "https://www.britannica.com/topic/Midnights-Children",
         "title": "Midnight's Children"},
    ]

    def _fake_engine(q, **kw):
        return {"status": "ok", "reason": None, "claim": CLAIM,
                "agreement": "multi",
                "sources": sources, "evidence": evidence,
                "hit": {"title": CLAIM, "evidence": evidence,
                        "origin": "wikipedia", "sources": sources}}

    monkeypatch.setattr(
        "app.research_engine.research_question", _fake_engine)
    stats = learn_mod.process_pending(3)
    assert stats == {"processed": 1, "approved": 1, "learned": 1,
                     "failed": 0, "skipped": 0}
    out = pipeline.run(QUESTION, "en", [])
    assert out.get("quality_check") == "passed"
    ans = out["answer"]
    assert "Salman Rushdie" in ans
    for marker in DEBRIS_MARKERS:
        assert marker not in ans.lower(), ans
    assert "Hamlet" not in ans and "Shakespeare" not in ans


# ---------------------------------------------------------------------------
# 2. Self-driven topic expansion
# ---------------------------------------------------------------------------

DICKENS_EVIDENCE = (
    "Charles Dickens was an English writer and social critic. "
    "Oliver Twist is a novel by Charles Dickens. "
    "Bleak House is a novel by Charles Dickens. "
    "A Tale of Two Cities is a novel by Charles Dickens. "
    "Great Expectations is a novel by Charles Dickens.")


def _seed_dickens(tmp_queue):
    res = self_mod.add_topic(
        "Charles Dickens", "literature",
        ["Who was Charles Dickens?"])
    assert res["ok"]
    return res


def test_expand_from_evidence_grows_frontier(tmp_queue):
    _seed_dickens(tmp_queue)
    out = self_mod.expand_from_evidence(
        DICKENS_EVIDENCE, "Who was Charles Dickens?")
    # Cap is 3 per learn (selflearn4: was 2); the source topic
    # itself never re-adds.
    assert out["added"] == 3, out
    assert out["skipped"] >= 1, out  # Charles Dickens himself
    docs = {d["topic"]: d for d in self_mod.topics_state()}
    generated = [d for d in docs.values() if d.get("generated")]
    assert len(generated) == 3
    assert all(d["status"] == "pending" for d in generated)
    # First-seen order in the evidence: Oliver Twist, Bleak House
    # (topics_state() sorts alphabetically, so check by name).
    assert set(d["topic"] for d in generated) == {
        "Oliver Twist", "Bleak House", "Great Expectations"}
    assert docs["Oliver Twist"]["questions"] == [
        "What is Oliver Twist?"]
    assert docs["Oliver Twist"]["category"] == "literature"
    # Health shows the frontier.
    stats = self_mod.stats()
    assert stats["generated_total"] == 3
    assert stats["generated_pending"] == 3


def test_expand_from_evidence_dedups(tmp_queue):
    _seed_dickens(tmp_queue)
    first = self_mod.expand_from_evidence(
        DICKENS_EVIDENCE, "Who was Charles Dickens?")
    assert first["added"] == 3
    # The cap (3 per learn, selflearn4: was 2) now takes all three
    # extractable names in one expansion — the second call finds
    # nothing new left.
    second = self_mod.expand_from_evidence(
        DICKENS_EVIDENCE, "Who was Charles Dickens?")
    assert second["added"] == 0, second
    third = self_mod.expand_from_evidence(
        DICKENS_EVIDENCE, "Who was Charles Dickens?")
    assert third["added"] == 0, third
    # "A Tale of Two Cities" never extracts: the lowercase "of"
    # breaks the Capitalized-name chain (and "A" is a stopword).
    assert len(self_mod.topics_state()) == 4  # Dickens + 3 generated


def test_expand_from_evidence_skips_known_entities(tmp_queue):
    _seed_dickens(tmp_queue)
    # Oliver Twist already a topic: it is skipped, the next
    # entity fills the slot instead.
    self_mod.add_topic("Oliver Twist", "literature",
                       ["What is Oliver Twist?"])
    out = self_mod.expand_from_evidence(
        DICKENS_EVIDENCE, "Who was Charles Dickens?")
    assert out["added"] == 2, out
    topics = {d["topic"] for d in self_mod.topics_state()}
    assert "Bleak House" in topics
    assert "Great Expectations" in topics
    assert len([t for t in topics if t == "Oliver Twist"]) == 1


def test_expand_from_evidence_person_question(tmp_queue):
    _seed_dickens(tmp_queue)
    evidence = ("Oliver Twist is a novel by Charles Dickens. "
                "Charles Dickens was an English writer and social "
                "critic. William Shakespeare was an English "
                "playwright and poet.")
    out = self_mod.expand_from_evidence(
        evidence, "What is Oliver Twist?")
    assert out["added"] >= 1, out
    docs = {d["topic"]: d for d in self_mod.topics_state()}
    assert docs["William Shakespeare"]["questions"] == [
        "Who was William Shakespeare?"]


def test_expand_from_evidence_empty_and_debris_only(tmp_queue):
    assert self_mod.expand_from_evidence("", "Who was X?") == {
        "added": 0, "skipped": 0}
    assert self_mod.expand_from_evidence(
        "Summary of X | Channel Auto-dubbed", "Who was X?") == {
        "added": 0, "skipped": 0}


# ---------------------------------------------------------------------------
# 3. Per-record durable queue writes
# ---------------------------------------------------------------------------

def test_write_records_counts_failures(monkeypatch, tmp_queue):
    """Firestore upsert failing: the record is reported failed and
    the failure counter moves — nothing vanishes silently."""
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: True)
    monkeypatch.setattr(
        learn_mod.firestore_client, "upsert_learn_record",
        lambda rec: (_ for _ in ()).throw(RuntimeError("boom")))
    before = learn_mod.queue_write_failures()
    rec = {"question": "What is Oliver Twist?",
           "question_norm": "what is oliver twist?",
           "status": "learned"}
    failed = learn_mod.write_records([rec])
    assert failed == [rec]
    assert learn_mod.queue_write_failures() == before + 1
    # The cache keeps the OLD state (no record yet) so the next
    # tick re-processes it instead of believing it learned.
    assert learn_mod.read_queue() == []


def test_write_records_success_caches(monkeypatch, tmp_queue):
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: True)
    written = []
    monkeypatch.setattr(
        learn_mod.firestore_client, "upsert_learn_record",
        lambda rec: written.append(rec) or True)
    rec = {"question": "What is Oliver Twist?",
           "question_norm": "what is oliver twist?",
           "status": "learned"}
    failed = learn_mod.write_records([rec])
    assert failed == []
    assert written == [rec]
    assert learn_mod.read_queue() == [rec]


def test_append_record_never_raises(monkeypatch, tmp_queue):
    monkeypatch.setattr(learn_mod.firestore_client, "available",
                        lambda: True)
    monkeypatch.setattr(
        learn_mod.firestore_client, "upsert_learn_record",
        lambda rec: (_ for _ in ()).throw(RuntimeError("boom")))
    before = learn_mod.queue_write_failures()
    ok = learn_mod._append_record(
        {"question": "What is Oliver Twist?",
         "question_norm": "what is oliver twist?",
         "status": "pending_review"})
    assert ok is False
    assert learn_mod.queue_write_failures() == before + 1
    # The question still enters the LIVE cache so the worker gets
    # its chance in this container's lifetime.
    assert learn_mod.queue_count() == 1
