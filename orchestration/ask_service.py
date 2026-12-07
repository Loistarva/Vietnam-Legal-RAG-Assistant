"""Single entrypoint ``run(AskRequest) -> AskResponse`` for the CLI and the API (Sprint 10 D5.1).

One request goes through::

    AskRequest -> query_id + as_of_date (question > user date > today)
      -> Router (Dev 4, via ``RouteDecision``)
           NON_LEGAL           -> static General Chat reply, no retrieval, no LLM
           POLICY_ABSTENTION   -> Policy Abstention (out of scope / mixed), no retrieval, no LLM
           LEGAL_RETRIEVAL     -> RAGPipeline.run (retrieval -> confidence -> context -> Qwen -> Gate)
      -> AskResponse (answer only after Gate PASS; evidence, citations, disclaimer, timings)

Every stage emits a ``LogEvent`` with the same ``query_id`` (orchestration/events.py).
``RAGPipeline`` stays the only RAG pipeline: this module adds routing and the response
mapping around it, the batch runner keeps calling ``run_rag``.

Router input errors (``INVALID_*``) raise ``InvalidAskRequest`` (API: 422 ``INVALID_REQUEST``);
a router failure or a missing/unknown ``action`` raises ``RoutingFailed`` (API: 500
``INTERNAL_ERROR``). Errors after routing become ``status=ERROR`` with a stable ``error_code``.
No message carries the exception text, prompt or query.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from agent.router.adapter import RuleRouterAdapter
from caching.keys import answer_cache_key
from caching.layers import AnswerCache
from orchestration.clarification import ClarificationCatalog, build_clarification
from orchestration.events import EventSink, FanOutSink, ListEventSink, NullEventSink, StageEmitter
from orchestration.low_confidence_retry import RetryPlan, partial_answer_note, plan_retry
from orchestration.query_preparation import PreparedQuery, prepare_query
from orchestration.interfaces import Router
from orchestration.rag_pipeline import RAGPipeline, RAGRunResult
from orchestration.response_builder import (
    GENERAL_CHAT_MESSAGE,
    MIXED_SCOPE_MESSAGE,
    OUT_OF_SCOPE_MESSAGE,
    RETRYABLE_ERROR_CODES,
    build_ask_response,
    clarification_limit_message,
    gate_fail_error_code,
    general_chat_fields,
    pipeline_error_fields,
    policy_abstention_fields,
    prompt_injection_fields,
    rag_fields,
)
from sessions.manager import PendingClarification, SessionContext, VERSION_FIELDS
from retrieval.temporal import extract_question_as_of_date, normalize_as_of_date, resolve_interactive_as_of_date
from schemas.models import (
    AskRequest,
    AskResponse,
    LogEvent,
    RouteDecision,
)

# ``as_of_date`` provenance of retrieval.temporal -> contract literal
DATE_SOURCES = {"question": "query_text", "ui": "user_input", "today": "system_today"}
SKIP_ACTIONS = {"GENERAL_CHAT": "general_chat", "POLICY_ABSTENTION": "policy_abstention"}
# Router input reason codes -> ApiError INVALID_REQUEST (HTTP 422), SRS 5.3.5
INVALID_INPUT_REASONS = frozenset({"INVALID_EMPTY_QUERY", "INVALID_QUERY_TYPE", "INVALID_AS_OF_DATE"})


class InvalidAskRequest(ValueError):
    """The router rejected the input (``INVALID_*``); the API answers 422 ``INVALID_REQUEST``."""

    def __init__(self, reason_code: str):
        super().__init__(reason_code)
        self.reason_code = reason_code


class RoutingFailed(RuntimeError):
    """The router failed or returned an unsupported ``action``; the API answers 500 ``INTERNAL_ERROR``."""


def next_action(decision: RouteDecision) -> str:
    """``rag``, ``general_chat`` or ``policy_abstention``.

    Only the router's ``action`` decides (SRS 5.3.3). ``FAST_PATH`` has no approved responder
    yet, so it goes through RAG instead of answering from a template. A missing or unknown
    ``action`` is not read from ``route``: it raises ``ValueError`` (-> ``INTERNAL_ERROR``)."""
    if decision.action in ("LEGAL_RETRIEVAL", "FAST_PATH"):
        return "rag"
    if decision.action in SKIP_ACTIONS:
        return SKIP_ACTIONS[decision.action]
    raise ValueError(f"Router trả action không hỗ trợ: {decision.action!r}")


def _refused_by_confidence(rag: RAGRunResult) -> bool:
    reason = rag.record.abstention_reason or (rag.grounding.reason if rag.grounding else None)
    return rag.record.grounding_status == "ABSTAIN" and reason == "LOW_CONFIDENCE"


def new_query_id(now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    return f"q_{now:%Y%m%dT%H%M%S}_{uuid.uuid4().hex}"


@dataclass
class AskOutcome:
    response: AskResponse
    route: RouteDecision | None = None
    rag: RAGRunResult | None = None
    total_ms: float = 0.0
    events: list[LogEvent] = field(default_factory=list)
    versions: dict[str, Any] | None = None
    retrieval_trace: dict[str, Any] = field(default_factory=dict)
    effective_query: str | None = None
    clarification_round: int = 0
    clarification_root: int | None = None


def _extract_or_skip(extractor: Any, query: str, events: StageEmitter) -> Any:
    """FR2.2 filters are optional: an extractor failure is logged and the question runs unfiltered."""
    from agent.router.metadata_extraction import MetadataExtractionResult

    try:
        return extractor.extract(query)
    except Exception as exc:  # noqa: BLE001 - logged below; retrieval continues without filters
        events.emit("router", "metadata_filters_extracted", "error", error_type=type(exc).__name__,
                    fallback="extraction_failed")
        return MetadataExtractionResult(None, {"skipped": "extraction_failed", "rules": []})


class AskService:
    """CLI and API call ``run``; dependencies are injected (fakes in tests, real modules in
    ``orchestration.wiring``)."""

    def __init__(self, router: Router, pipeline: RAGPipeline, *, sink: EventSink | None = None,
                 today: Any = None, clarification_catalog: ClarificationCatalog | None = None,
                 metadata_extractor: Any | None = None, answer_cache: AnswerCache | None = None,
                 low_confidence_retry: bool = False, query_preparation: bool = False):
        self.answer_cache = answer_cache
        self.low_confidence_retry = low_confidence_retry
        self.query_preparation = query_preparation
        if answer_cache is not None and not hasattr(pipeline, "rerank_config_sha256"):
            pipeline.configure_caches()
        self.router = router
        self.pipeline = pipeline
        self.clarification_catalog = clarification_catalog
        self.metadata_extractor = metadata_extractor
        self.sink = sink or NullEventSink()
        self._today = today  # callable returning a date, for tests

    def _resolve_date(self, request: AskRequest) -> tuple[str, str]:
        today = self._today() if callable(self._today) else None
        if today is not None and not isinstance(today, date):
            raise TypeError("today() phải trả datetime.date")
        resolved, source = resolve_interactive_as_of_date(request.query, request.as_of_date, today=today)
        return resolved, DATE_SOURCES[source]

    def _clarification_date(self, request: AskRequest, pending: PendingClarification) -> tuple[str, str]:
        # FR7 spec 4.5 step 3, query_text before user_input as in FR2.1: a date in the reply, then the
        # latest date resolved from the conversation, then the UI date. The base query is not re-read:
        # its date already reached the pending turn, and re-reading it would undo a later correction.
        today = self._today() if self._today else date.today()
        extracted = extract_question_as_of_date(request.query, today=today)
        if extracted:
            return extracted, "query_text"
        if pending.as_of_date_source == "query_text":
            return pending.as_of_date, "query_text"
        if request.as_of_date is not None and str(request.as_of_date).strip():
            return normalize_as_of_date(request.as_of_date), "user_input"
        if pending.as_of_date_source == "user_input":
            return pending.as_of_date, "user_input"
        return today.isoformat(), "system_today"

    def _retry(self, first: RAGRunResult, query: str, query_id: str, as_of_date: str, as_of_date_source: str,
               events: StageEmitter, run_kwargs: dict[str, Any]) -> tuple[RAGRunResult, RetryPlan | None]:
        """One more retrieval after a Confidence Filter refusal (orchestration/low_confidence_retry.py).
        The second run is kept only if it passes the Confidence Filter; the Gate still checks it."""
        plan = plan_retry(query, self.router, query_id=query_id, as_of_date=as_of_date)
        if plan is None:
            events.emit("confidence", "low_confidence_retry", "skipped", reason="no_plan")
            return first, None
        logged = dict(reason="+".join(plan.kinds), dropped_count=len(plan.dropped_clauses), attempt=2)
        events.emit("confidence", "low_confidence_retry", "started", **logged)
        second = self.pipeline.run(query_id=query_id, query=plan.answer_query, as_of_date=as_of_date,
                                   as_of_date_source=as_of_date_source, events=events,
                                   retrieval_query=plan.retrieval_query, **run_kwargs)
        passed = not _refused_by_confidence(second)
        events.emit("confidence", "low_confidence_retry", "passed" if passed else "still_low", **logged)
        chosen = second if passed else first
        # The record holds its own copy of the trace (pydantic), so both get the entry.
        chosen.trace["low_confidence_retry"] = {**plan.trace(), "passed": passed}
        chosen.record.retrieval_trace["low_confidence_retry"] = {**plan.trace(), "passed": passed}
        return chosen, plan if passed else None

    def _prepare(self, query: str, query_id: str, as_of_date: str, events: StageEmitter) -> PreparedQuery | None:
        """Cut injected instructions and plain non-legal clauses before retrieval (orchestration/query_preparation.py).
        A failure keeps the question as typed and is logged; the Gate still checks the answer."""
        try:
            prepared = prepare_query(query, self.router, query_id=query_id, as_of_date=as_of_date)
        except Exception as exc:  # noqa: BLE001 - logged, the question goes on unchanged
            events.emit("router", "query_preparation_failed", "error", error_type=type(exc).__name__)
            return None
        if prepared.changed or prepared.refuse:
            reasons = (["prompt_injection"] if prepared.injection_removed else []) + (
                ["plain_nonlegal_clause"] if prepared.dropped_clauses else [])
            events.emit("router", "query_prepared", "refused" if prepared.refuse else "ok", reason="+".join(reasons),
                        dropped_count=len(prepared.dropped_clauses), policy_version=prepared.trace()["version"])
        return prepared

    def run(self, request: AskRequest, *, query_id: str | None = None, sink: EventSink | None = None,
            skip_answer_cache: bool = False, session_context: SessionContext | None = None) -> AskOutcome:
        """``query_id`` from the caller (API) wins, then ``request.query_id``, then a new one."""
        started = time.perf_counter()
        query_id = query_id or request.query_id or new_query_id()
        collector = ListEventSink()
        events = StageEmitter(query_id, FanOutSink([self.sink, sink, collector]),
                              context={"session_hash": session_context.session_hash} if session_context else
                                      {"session_id": request.session_id})
        pending = session_context.pending if session_context else None
        effective_query = None
        compose_skipped = False
        as_of_date, as_of_date_source = self._resolve_date(request)

        try:
            route = self.router.route(query=request.query, query_id=query_id, as_of_date=as_of_date)
            action = next_action(route)
            if pending and action == "rag":
                skip_answer_cache = True
                combined = f"{pending.base_query}\nThông tin bổ sung: {request.query}"
                if len(combined) > session_context.max_query_chars:
                    compose_skipped = True
                else:
                    effective_query = combined
                    as_of_date, as_of_date_source = self._clarification_date(request, pending)
                    request = request.model_copy(update={"query": combined})
                    route = self.router.route(query=combined, query_id=query_id, as_of_date=as_of_date)
                    action = next_action(route)
        except Exception as exc:  # noqa: BLE001 - typed for the caller, details only in the log
            reason = getattr(getattr(exc, "reason_code", None), "value", getattr(exc, "reason_code", None))
            if reason in INVALID_INPUT_REASONS:
                events.emit("router", "route_rejected", "error", error_code="INVALID_REQUEST", reason_code=reason)
                raise InvalidAskRequest(reason) from None
            events.emit("router", "route_failed", "error", error_code="INTERNAL_ERROR",
                        error_type=type(exc).__name__)
            raise RoutingFailed("router failed") from None
        events.emit("router", "route_decided", "ok", route=route.route, reason_code=route.reason_code,
                    action=route.action, fast_path=route.fast_path, matched_rule_id=route.matched_rule_id,
                    policy_version=route.policy_version, as_of_date=as_of_date,
                    as_of_date_source=as_of_date_source)

        rag: RAGRunResult | None = None
        versions = cached = lookup_ms = None
        trace = {}
        answer_key = None
        prepared = None
        if action == "rag" and self.query_preparation:
            prepared = self._prepare(request.query, query_id, as_of_date, events)
        question = prepared.query if prepared is not None else request.query
        if action == "general_chat":
            fields = general_chat_fields(request.query)
        elif action == "policy_abstention":
            fields = policy_abstention_fields(route)
        elif prepared is not None and prepared.refuse:
            fields = prompt_injection_fields()
        else:
            try:
                run_kwargs: dict[str, Any] = {}
                extractor = self.metadata_extractor
                if extractor is not None and getattr(getattr(extractor, "config", None), "enabled", True):
                    extracted = _extract_or_skip(extractor, question, events)
                    metadata_filters = extracted.metadata_filters
                    extraction_trace = extracted.trace
                    fallback_on_empty = getattr(getattr(extractor, "config", None), "fallback_on_empty", True)
                    dumped_filters = metadata_filters.model_dump(exclude_none=True) if metadata_filters else {}
                    doc_count = (
                        len(metadata_filters.document_ids)
                        if metadata_filters and metadata_filters.document_ids is not None
                        else (1 if metadata_filters and metadata_filters.document_id else 0)
                    )
                    events.emit(
                        "router",
                        "metadata_filters_extracted",
                        "ok",
                        filter_fields=sorted(dumped_filters.keys()),
                        document_count=doc_count,
                        fallback=None,
                    )
                    run_kwargs["metadata_filters"] = metadata_filters
                    run_kwargs["extraction_trace"] = extraction_trace
                    run_kwargs["fallback_on_empty"] = fallback_on_empty
                if self.answer_cache is not None and not skip_answer_cache and route.route in ("LEGAL_IN_SCOPE", "MIXED_REVIEW"):
                    filters = run_kwargs.get("metadata_filters")
                    key_fields = dict(normalized_query=request.query, as_of_date=as_of_date,
                                      metadata_filters=filters.model_dump(exclude_none=True) if filters else None)
                    versions = self.pipeline.answer_versions()
                    answer_key = answer_cache_key(**key_fields, **versions)
                    cached, lookup_ms = self.answer_cache.lookup(answer_key, events)
                if cached is not None:
                    versions = cached["versions"]
                    trace = cached["trace"]
                    if isinstance(trace.get("llm"), dict) and "cost_usd" in trace["llm"]:
                        trace["llm"] = {**trace["llm"], "cost_usd": 0.0}  # no model call on a hit (NFR8.1)
                    trace["cache"] = dict(answer="hit", retrieval="disabled", prompt="disabled",
                                          served_from_query_id=cached["served_from_query_id"])
                else:
                    rag = self.pipeline.run(query_id=query_id, query=question, as_of_date=as_of_date,
                                            as_of_date_source=as_of_date_source, events=events, **run_kwargs)
                    if prepared is not None and prepared.changed:
                        # The record holds its own copy of the trace (pydantic), so both get the entry.
                        rag.trace["query_preparation"] = prepared.trace()
                        rag.record.retrieval_trace["query_preparation"] = prepared.trace()
                    retry_plan = None
                    if self.low_confidence_retry and _refused_by_confidence(rag):
                        rag, retry_plan = self._retry(rag, question, query_id, as_of_date,
                                                      as_of_date_source, events, run_kwargs)
                    clarification = None
                    if rag.record.grounding_status == "NEEDS_CLARIFICATION":
                        missing_facts = rag.llm_response.missing_facts if rag.llm_response is not None else []
                        gateway_dropped_count = (
                            rag.llm_response.dropped_missing_facts_count if rag.llm_response is not None else 0
                        )
                        clarification = build_clarification(missing_facts, self.clarification_catalog)
                        events.emit("response", "clarification_built", "NEEDS_CLARIFICATION",
                                    missing_facts=list(clarification.kept), kept_count=len(clarification.kept),
                                    dropped_count=clarification.dropped_count + gateway_dropped_count,
                                    catalog_version=clarification.catalog_version,
                                    generic_clarification=clarification.generic)
                    fields = rag_fields(rag, as_of_date, clarification=clarification,
                                        router_uncertain=getattr(route, "router_route", None)
                                        == "LEGAL_SCOPE_UNCERTAIN")
                    if fields.get("status") == "SUCCESS":
                        notes = prepared.notes() if prepared is not None else []
                        if retry_plan is not None and retry_plan.dropped_clauses:
                            notes.append(partial_answer_note(retry_plan))
                        if notes:
                            fields["answer"] = "\n\n".join([fields["answer"], *notes])
            except Exception as exc:  # noqa: BLE001 - mapped to a typed error, details only in the log
                fields, code = pipeline_error_fields(exc)
                events.emit("response", "pipeline_failed", "error", error_code=code, error_type=type(exc).__name__,
                            retryable=code in RETRYABLE_ERROR_CODES)

        total_ms = round((time.perf_counter() - started) * 1000.0, 2)
        if cached is not None:
            response = AskResponse.model_validate(dict(
                cached["display"], query_id=query_id, request_id=request.request_id, session_id=request.session_id,
                as_of_date=as_of_date, as_of_date_source=as_of_date_source, route=route.route,
                timings=dict(total_ms=total_ms, cache_lookup_ms=lookup_ms),
            ))
        else:
            response = build_ask_response(query_id=query_id, request=request, as_of_date=as_of_date,
                                          as_of_date_source=as_of_date_source, route=route, fields=fields,
                                          rag=rag, total_ms=total_ms)
            if rag is not None:
                trace = rag.trace
            if answer_key is not None:
                response.timings.cache_lookup_ms = lookup_ms
                if rag is not None:
                    trace["cache"]["answer"] = "miss"
                    rag.record.retrieval_trace["cache"] = trace["cache"]
                    self.answer_cache.store(answer_key, response, versions=versions,
                                            fallback_status=rag.record.fallback_status, query=request.query, trace=trace)
        if rag is not None:
            # The completed run is authoritative (e.g. a fallback model), not the cache-lookup identity.
            completed = rag.record.model_dump(include=set(VERSION_FIELDS))
            versions = {**(versions or {}), **{k: v for k, v in completed.items() if v is not None}}
        if compose_skipped:
            trace = {**trace, "clarification": {"compose_skipped": "too_long"}}
        clarification_round = 0
        clarification_root = None
        if session_context and response.status == "NEEDS_CLARIFICATION":
            # A reply too long to compose still continues the pending chain (FR3.5-AC4).
            continues = pending is not None and (effective_query is not None or compose_skipped)
            clarification_round = pending.round + 1 if continues else 1
            clarification_root = pending.root if continues else session_context.next_index
            if clarification_round > session_context.max_clarification_rounds:
                response = AskResponse.model_validate({
                    **response.model_dump(), "status": "ABSTAIN", "clarification": None,
                    "grounding_status": "NOT_RUN", "error_code": "CLARIFICATION_LIMIT",
                    "abstention_reason": "CLARIFICATION_ROUNDS_EXCEEDED",
                    "abstention_message": clarification_limit_message(session_context.max_clarification_rounds),
                })
                clarification_round, clarification_root = 0, None
        if lookup_ms is not None:
            total_ms = round((time.perf_counter() - started) * 1000.0, 2)
            response.timings.total_ms = total_ms
        events.emit("response", "response_built", response.status, duration_ms=total_ms,
                    error_code=response.error_code, total_ms=total_ms, route=response.route,
                    grounding_status=response.grounding_status, citation_count=len(response.citations),
                    evidence_count=len(response.evidence), llm_calls=sum(e.event_type == "generation_started" for e in collector.events))
        return AskOutcome(response=response, route=route, rag=rag, total_ms=total_ms, events=collector.events,
                          versions=versions, retrieval_trace=trace, effective_query=effective_query,
                          clarification_round=clarification_round, clarification_root=clarification_root)


__all__ = [
    "AskOutcome", "AskService", "GENERAL_CHAT_MESSAGE", "InvalidAskRequest", "MIXED_SCOPE_MESSAGE",
    "OUT_OF_SCOPE_MESSAGE", "Router", "RoutingFailed", "RuleRouterAdapter", "gate_fail_error_code", "new_query_id",
    "next_action",
]
