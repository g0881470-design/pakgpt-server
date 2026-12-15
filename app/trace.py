"""Per-request trace record (Critical Intelligence Repair RC-6,
Batch 2, 2026-12-15).

14 fields (RC-6): request_id, original_message, detected_language,
detected_intent, history_selected, router_decision, research_decision,
research_query, research_sources, model_input, generated_response,
verification_detail, model_version, latency_ms.

Secrets are never logged: the message and the response are REDACTED
first (the same redact-first rule as the learn queue, K-1 — the
`app/redact` scrubber) so a pasted password / API key / card number
never sits verbatim in a log line. The install_id is never logged
either — the request_id is a fresh UUID per request, uncorrelated
with the install. Only the provider name (tavily / serper / ddg /
wikipedia / direct_fetch) is recorded, never a key.

The trace is metadata for debugging, not part of the client
contract: main.py builds the HTTP response from explicit keys only,
and the "_trace" key never leaves the server.
"""
from __future__ import annotations

import uuid

from . import config
from . import redact as redact_mod

# The trace log line stays readable: long values are capped.
_MAX_MESSAGE = 300
_MAX_RESPONSE = 500
_MAX_SOURCES = 5


def _redacted(text: str, limit: int) -> str:
    """Redact-first, then cap. Never raises: on any scrubber error
    the value is dropped rather than logged raw (fail closed)."""
    if not text:
        return ""
    try:
        redacted, _was, _ids = redact_mod.redact_question(text)
    except Exception:
        return "[redacted]"
    if len(redacted) > limit:
        return redacted[:limit] + f"…[{len(redacted) - limit} more chars]"
    return redacted


class RequestTrace:
    """The 14-field record for one /v1/answer request. Filled
    progressively by the pipeline; main.py adds latency_ms and
    logs the line."""

    FIELDS = (
        "request_id", "original_message", "detected_language",
        "detected_intent", "history_selected", "router_decision",
        "research_decision", "research_query", "research_sources",
        "model_input", "generated_response", "verification_detail",
        "model_version", "latency_ms",
    )

    def __init__(self, request_id: str | None = None,
                 message: str = "", detected_language: str = ""):
        self.request_id = request_id or str(uuid.uuid4())
        self.original_message = _redacted(message, _MAX_MESSAGE)
        self.detected_language = detected_language or ""
        self.detected_intent = ""
        self.history_selected = ""
        self.router_decision = ""
        self.research_decision = "n/a"
        self.research_query = ""
        self.research_sources = ""
        self.model_input = ""
        self.generated_response = ""
        self.verification_detail = ""
        self.model_version = config.VERSION
        self.latency_ms: int | None = None

    def set_intent(self, intent: str, rule: str, confidence,
                   topic: str, category: str) -> None:
        """Stage 1 — intent + router decision."""
        self.detected_intent = intent or ""
        _rule = rule or ""
        _conf = "" if confidence is None else f":{confidence}"
        _topic = f" topic={topic}" if topic else ""
        self.router_decision = f"{category or '?'}" \
            f"{f' rule={_rule}' if _rule else ''}{_conf}{_topic}"

    def set_context(self, history_len: int, resolved: bool,
                    resolved_from: int | None = None,
                    resolved_entity: str = "") -> None:
        """Stage 2 — which history was used. S2 is client-held;
        the trace records the count and whether the message was
        resolved against it (the Context record)."""
        _res = "resolved" if resolved else "verbatim"
        _from = f" from_turn={resolved_from}" if resolved_from is not None else ""
        _ent = f" entity={resolved_entity}" if resolved_entity else ""
        self.history_selected = f"{history_len} turns; {_res}{_from}{_ent}"

    def set_research(self, decision: dict | None,
                     sources: list | None = None) -> None:
        """Stage 3 — the research gate decision + sources. The
        query is the exact string sent to the provider; the sources
        are IDs (title + URL + publisher + date), never content."""
        if not decision:
            self.research_decision = "n/a"
            return
        self.research_decision = (
            f"{'allowed' if decision.get('allowed') else 'denied'}:"
            f"{decision.get('reason', '')}")
        self.research_query = decision.get("query", "") or ""
        if sources:
            parts = []
            for s in (sources or [])[:_MAX_SOURCES]:
                title = (s.get("title") or "").strip()
                url = (s.get("url") or "").strip()
                pub = (s.get("publisher") or "").strip()
                date = (s.get("published") or "").strip()
                parts.append(f"{title}|{url}|{pub}|{date}".strip("|"))
            if len(sources) > _MAX_SOURCES:
                parts.append(f"+{len(sources) - _MAX_SOURCES} more")
            self.research_sources = "; ".join(parts)

    def set_material(self, effective: str, kind: str,
                     provenance: str) -> None:
        """Stages 3–5 — the exact input to the composer: the
        resolved message (redacted) + the material kind and
        provenance. There is no third-party model; the "model
        input" is what compose() renders from."""
        self.model_input = _redacted(effective, _MAX_MESSAGE) \
            + f" [material={kind} provenance={provenance}]"

    def set_response(self, answer: str) -> None:
        """Stage 6 — the generated response, redacted + capped."""
        self.generated_response = _redacted(answer, _MAX_RESPONSE)

    def set_verification(self, quality_check: str,
                         extra: str = "") -> None:
        """Stage 7 — the quality gate result."""
        self.verification_detail = quality_check or "passed"
        if extra:
            self.verification_detail += f" {extra}"

    def to_dict(self) -> dict:
        """All 14 fields, in order. Safe to log (redacted)."""
        return {
            "request_id": self.request_id,
            "original_message": self.original_message,
            "detected_language": self.detected_language,
            "detected_intent": self.detected_intent,
            "history_selected": self.history_selected,
            "router_decision": self.router_decision,
            "research_decision": self.research_decision,
            "research_query": self.research_query,
            "research_sources": self.research_sources,
            "model_input": self.model_input,
            "generated_response": self.generated_response,
            "verification_detail": self.verification_detail,
            "model_version": self.model_version,
            "latency_ms": self.latency_ms,
        }

    def to_log_fields(self) -> list:
        """meta_log fields: "k=v" strings, one per field."""
        return [f"{k}={self.to_dict()[k]}" for k in self.FIELDS]
