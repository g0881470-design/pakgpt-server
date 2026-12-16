"""Per-install documents — FILE PARHNA (owner order 2026-12-16 ~22:55 PKT).

The user sends a PDF / kitab (or plain text) to POST /v1/document;
the server reads it, keeps it per-install, and answers questions
ABOUT that document from its own text — never from the KB, never
from research, never guessed.

Scope (honest):
- .txt (plain text) and .pdf (pypdf, pure Python, $0). Anything
  else is refused with an honest error — never a fake reading.
- Extractive Q&A only: the best matching passage is quoted with a
  short framing in the user's language. No generative paraphrase
  (there is no on-server LLM; the second brain is off).
- Disk-only storage (Firestore is disabled): at most 3 documents
  per install, 200,000 chars each, 30-day expiry. Raw file bytes
  are never kept — only the extracted text. File contents are never
  logged. The test-suite sentinel install_id is never stored.
"""
import base64
import binascii
import json
import os
import re
import time
import uuid

from . import config

MAX_DOCS_PER_INSTALL = 3
MAX_TEXT_CHARS = 200_000
MAX_UPLOAD_BYTES = 2_000_000
_EXPIRY_S = 30 * 24 * 3600
_ZERO = "00000000-0000-0000-0000-000000000000"

_CACHE = {"path": None, "mtime_ns": None, "size": None, "data": None}


def _path():
    return os.environ.get("USER_DOCUMENTS_PATH") or os.path.join(
        os.path.dirname(config.SESSION_FACTS_PATH), "user_documents.json")


def _load_all():
    path = _path()
    try:
        st = os.stat(path)
    except OSError:
        return {}
    if (_CACHE["path"] == path and _CACHE["mtime_ns"] == st.st_mtime_ns
            and _CACHE["size"] == st.st_size and _CACHE["data"] is not None):
        return _CACHE["data"]
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    _CACHE.update({"path": path, "mtime_ns": st.st_mtime_ns,
                   "size": st.st_size, "data": data})
    return data


def _save_all(data):
    path = _path()
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + f".tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)
    try:
        st = os.stat(path)
        _CACHE.update({"path": path, "mtime_ns": st.st_mtime_ns,
                       "size": st.st_size, "data": data})
    except OSError:
        pass


def _clean_filename(name: str) -> str:
    name = (name or "document").strip().replace("\\", "/")
    name = name.rsplit("/", 1)[-1].strip()
    return name[:120] or "document"


def extract_text(data: bytes, filename: str):
    """-> (text, pages, error or None).

    error: "unsupported_type" | "empty" | "too_large" | "unreadable".
    """
    name = _clean_filename(filename).lower()
    if len(data) > MAX_UPLOAD_BYTES:
        return "", 0, "too_large"
    if name.endswith(".txt"):
        text = data.decode("utf-8", errors="replace")
        text = text.strip()
        if not text:
            return "", 0, "empty"
        return text[:MAX_TEXT_CHARS], 0, None
    if name.endswith(".pdf"):
        try:
            from pypdf import PdfReader
        except ImportError:
            return "", 0, "unreadable"
        try:
            import io
            reader = PdfReader(io.BytesIO(data))
            pages = len(reader.pages)
            parts = []
            for page in reader.pages:
                try:
                    parts.append(page.extract_text() or "")
                except Exception:
                    parts.append("")
            text = "\n".join(p for p in parts if p).strip()
        except Exception:
            return "", 0, "unreadable"
        if not text:
            return "", 0, "empty"
        return text[:MAX_TEXT_CHARS], pages, None
    return "", 0, "unsupported_type"


def save_document(install_id: str, filename: str, file_base64: str):
    """Store one uploaded document. -> (doc-meta dict, error or None).

    error: "bad_install" | "not_base64" | "too_large" |
    "unsupported_type" | "empty" | "unreadable".
    """
    if not install_id or install_id == _ZERO:
        return None, "bad_install"
    try:
        raw = base64.b64decode(file_base64, validate=True)
    except (binascii.Error, ValueError):
        return None, "not_base64"
    text, pages, err = extract_text(raw, filename)
    if err is not None:
        return None, err
    title = _clean_filename(filename)
    doc = {"id": str(uuid.uuid4())[:8], "title": title,
           "chars": len(text), "pages": pages,
           "created": int(time.time()), "text": text}
    data = _load_all()
    docs = [d for d in data.get(install_id, {}).get("docs", [])
            if time.time() - d.get("created", 0) < _EXPIRY_S]
    docs.append(doc)
    docs = docs[-MAX_DOCS_PER_INSTALL:]
    data[install_id] = {"docs": docs}
    _save_all(data)
    return {k: v for k, v in doc.items() if k != "text"}, None


def list_documents(install_id: str):
    """Meta (no text) for one install's documents, newest last."""
    if not install_id or install_id == _ZERO:
        return []
    data = _load_all()
    docs = [d for d in data.get(install_id, {}).get("docs", [])
            if time.time() - d.get("created", 0) < _EXPIRY_S]
    return [{k: v for k, v in d.items() if k != "text"} for d in docs]


def get_documents(install_id: str):
    """Full docs (with text) for one install, newest last."""
    if not install_id or install_id == _ZERO:
        return []
    data = _load_all()
    return [d for d in data.get(install_id, {}).get("docs", [])
            if time.time() - d.get("created", 0) < _EXPIRY_S]


def delete_document(install_id: str, doc_id: str) -> bool:
    if not install_id or install_id == _ZERO:
        return False
    data = _load_all()
    docs = data.get(install_id, {}).get("docs", [])
    kept = [d for d in docs if d.get("id") != doc_id]
    if len(kept) == len(docs):
        return False
    data[install_id] = {"docs": kept}
    _save_all(data)
    return True


def document_count() -> int:
    data = _load_all()
    now = time.time()
    return sum(1 for rec in data.values()
               for d in rec.get("docs", [])
               if now - d.get("created", 0) < _EXPIRY_S)


# ---------------------------------------------------------------- Q&A

_DOC_WORDS = ("kitab", "kitaab", "book", "document", "dastavez",
              "file", "pdf", "note", "notes", "chapter", "sabaq")
_ASK_RE = re.compile(
    r"\b(kitab|kitaab|book|document|dastavez|file|pdf)\b.{0,40}"
    r"\b(kya|kaun|kab|kitna|kitne|kaise|kahan|batao|likha|hai|hain)\b",
    re.I)
_SUMMARY_RE = re.compile(
    r"\b(kitab|kitaab|book|document|dastavez|file|pdf)\b.{0,30}"
    r"\b(khulasa|summary|mukhtasar|kya likha|kya hai)\b",
    re.I)

_STOP = frozenset((
    "kya", "hai", "hain", "mein", "main", "ka", "ki", "ke", "ko",
    "ye", "wo", "is", "us", "aur", "batao", "batayein", "karo",
    "likha", "the", "a", "an", "is", "in", "of", "to", "par",
    "se", "ne", "jo", "kuch", "kis", "kitab", "document", "file",
    "pdf", "bare", "me", "baare", "liye", "tha", "thi", "ho",
))


def detect_document_question(message: str):
    """-> "ask" | "summary" | None. Narrow: the message must name a
    document AND ask about it — a bare "kitab kya hai?" (what is a
    book?) is a general question, not a document question."""
    text = (message or "").strip()
    low = text.lower()
    if _SUMMARY_RE.search(low):
        return "summary"
    if _ASK_RE.search(low):
        return "ask"
    return None


def _tokens(text: str):
    words = re.findall(r"[A-Za-z\u0600-\u06FF\u0750-\u077F]+", text.lower())
    return [w for w in words if len(w) >= 3 and w not in _STOP]


def _chunks(text: str, size: int = 600):
    """Sentence-aware chunks of ~size chars."""
    sentences = re.split(r"(?<=[.!?\n])\s+", text)
    chunks, cur = [], ""
    for s in sentences:
        s = s.strip()
        if not s:
            continue
        if len(cur) + len(s) + 1 > size and cur:
            chunks.append(cur)
            cur = s
        else:
            cur = (cur + " " + s).strip() if cur else s
    if cur:
        chunks.append(cur)
    return chunks


def _best_chunk(question: str, text: str):
    qtok = set(_tokens(question))
    if not qtok:
        return None, 0
    best, best_score = None, 0
    for chunk in _chunks(text):
        ctok = set(_tokens(chunk))
        score = len(qtok & ctok)
        # A long rare word counts double — it is the real topic.
        score += sum(1 for w in qtok & ctok if len(w) >= 7)
        if score > best_score:
            best, best_score = chunk, score
    return best, best_score


_INTRO = {
    "en": "Aap ki kitab mein ye likha hai:",
    "ur-Latn": "Aap ki kitab mein ye likha hai:",
    "ur": "آپ کی کتاب میں یہ لکھا ہے:",
}
_NO_MATCH = {
    "en": "Is kitab mein is ke baare mein kuch nahi mila.",
    "ur-Latn": ("Is kitab mein is ke baare mein kuch nahi mila — "
                 "koi aur sawal poochhein, ya kitab ka khulasa poochhein."),
    "ur": "اس کتاب میں اس کے بارے میں کچھ نہیں ملا۔",
}
_SUMMARY_INTRO = {
    "en": "Is kitab ka khulasa:",
    "ur-Latn": "Is kitab ka khulasa:",
    "ur": "اس کتاب کا خلاصہ:",
}
_NO_DOC = {
    "en": "Aap ne abhi koi kitab ya file nahi bheji — pehle bhej dein, phir is ke baare mein poochhein.",
    "ur-Latn": ("Aap ne abhi koi kitab ya file nahi bheji — pehle bhej dein, "
                 "phir is ke baare mein poochhein."),
    "ur": "آپ نے ابھی کوئی کتاب یا فائل نہیں بھیجی — پہلے بھیج دیں، پھر اس کے بارے میں پوچھیں۔",
}


def _t(table: dict, lang: str) -> str:
    return table.get(lang) or table["ur-Latn"]


def summarize_doc(doc: dict, lang: str) -> str:
    text = doc["text"]
    sents = [s.strip() for s in re.split(r"(?<=[.!?\n])\s+", text)
             if s.strip()]
    head = " ".join(sents[:3])[:900]
    title = doc["title"]
    if lang == "en":
        return (f"Summary of '{title}':\n{head}\n"
                f"({doc['chars']} characters"
                + (f", {doc['pages']} pages" if doc["pages"] else "") + ".)")
    if lang == "ur":
        return (f"”{title}“ کا خلاصہ:\n{head}\n"
                f"({doc['chars']} حروف"
                + (f"، {doc['pages']} صفحات" if doc["pages"] else "") + "۔)")
    return (f"'{title}' ka khulasa:\n{head}\n"
            f"({doc['chars']} harf"
            + (f", {doc['pages']} safhe" if doc["pages"] else "") + ".)")


def answer_question(question: str, lang: str, install_id: str,
                    kind: str = "ask"):
    """Answer a document question from the install's stored docs.
    Returns the reply text, or None when this is not a document
    question (no docs / no match / not a doc question)."""
    docs = get_documents(install_id) if install_id else []
    if not docs:
        return None
    doc = docs[-1]  # newest document is the one being asked about
    if kind == "summary":
        return summarize_doc(doc, lang)
    best, score = _best_chunk(question, doc["text"])
    if best is None or score < 1:
        return _t(_NO_MATCH, lang)
    passage = best[:800]
    return f"{_t(_INTRO, lang)}\n{passage}"


def no_doc_reply(lang: str) -> str:
    return _t(_NO_DOC, lang)
