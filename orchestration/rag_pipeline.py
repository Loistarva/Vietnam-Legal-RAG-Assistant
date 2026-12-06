"""RAG orchestrator, evidence mapper and Grounding Gate (Sprint 9 plan V3, D5.3 + D5.5).

One question goes through::

    candidates (live Hybrid + Cross-Encoder, or a precomputed reranked artifact)
      -> Top rerank_output_k -> Confidence Threshold Filter -> MMR -> Parent-Context Resolver
      -> ContextPayload [1]..[n] -> Prompt B -> Qwen Gateway (structured JSON)
      -> evidence_index -> citation mapping -> Grounding Gate -> RAGOutputRecord

Rules kept here, not left to callers:

* no candidate, or a top-1 score below the threshold, means no LLM call and an
  ABSTAIN record;
* the model only returns evidence indices; they are mapped back to the child chunk
  through the payload's ``source_map`` and checked by Dev 1's deterministic validator
  against the exact payload rendered into the prompt;
* only a PASS returns the model answer. FAIL, ABSTAIN and NEEDS_CLARIFICATION return
  fixed policy messages; the model text stays in ``retrieval_trace`` for evaluation;
* ``query_id`` is the same in the candidates, the payload, the gateway call and the record.

Gateway, retrieval and artifact errors propagate; the batch runner records them as
errors instead of turning them into abstentions.
"""
from __future__ import annotations

import functools
import hashlib
import inspect
import json
import os
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from caching.layers import CacheLayer, CachedCandidateSource, CachingGenerator, model_identity
from generation.prompt_builder import (
    PROMPT_B_VERSION,
    STANDARD_DISCLAIMER,
    build_controlled_rag_prompt,
    get_prompt_hash,
    map_evidence_indices_to_citations,
)
from grounding.citation_validator import validate_citations
from orchestration.events import SAFE_METADATA_KEYS, StageEmitter
from orchestration.interfaces import (
    ContextAggregator,
    GroundingGate,
    ModelGateway,
    PromptBuilder,
    RetrievalSource,
)
from orchestration.regeneration import RegenerationPolicy
from reranking.confidence import (
    DEFAULT_CONFIDENCE_CONFIG,
    ConfidenceConfig,
    apply_confidence_threshold,
    load_confidence_config,
    load_mmr_config,
)
from reranking.context_builder import MAX_EVIDENCE_ITEMS, build_context_payload
from reranking.mmr import MMRConfig, select_evidence
from reranking.parent_context import ParentContextResolver, load_parent_context_config
from retrieval.metadata_filters import metadata_matches, normalize_metadata_filters
from retrieval.temporal import normalize_as_of_date
from schemas.models import (
    ContextPayload,
    GroundingResult,
    LatencyBreakdown,
    LLMResponse,
    MetadataFilters,
    RAGOutputRecord,
    TokenUsage,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RETRIEVAL_CONFIG = ROOT / "retrieval" / "config.yaml"
DEFAULT_RERANK_CONFIG = ROOT / "reranking" / "config.yaml"
GATE_VERSION = "gate_v1"
RUN_MODE = "B_controlled_rag"
RAG_RUN_MODES = frozenset({"B_controlled_rag", "C_production_rag"})
NOT_GENERATED = "not_generated"

ABSTAIN_MESSAGE = ("Không tìm thấy đủ căn cứ trong cơ sở dữ liệu pháp luật hiện có của hệ thống "
                   "để trả lời câu hỏi này tại thời điểm {as_of_date}.")
FAIL_MESSAGE = ("Hệ thống không xác minh được căn cứ trích dẫn cho câu trả lời, nên không đưa ra "
                "kết luận pháp lý cho câu hỏi này.")
CLARIFY_MESSAGE = ("Câu hỏi cần thêm thông tin để xác định quy định áp dụng. Vui lòng bổ sung "
                   "tình huống cụ thể (thời điểm, quan hệ giữa các bên, sự kiện pháp lý).")
INLINE_MARKER = re.compile(r"\[(\d{1,2})\]")
# Chữ Hán, kana Nhật, Hangul và dấu câu CJK (《》、。). Tiếng Việt không dùng ký tự nào trong
# các dải này; Qwen trượt sang tiếng Trung khi bị phạt lặp token (Run B 10/11: HN_025, HN_062).
CJK_CHARS = re.compile("[\u3000-\u303f\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uac00-\ud7af"
                       "\U00020000-\U0002fa1f]")


def count_cjk_chars(text: str) -> int:
    return len(CJK_CHARS.findall(text or ""))


# Transport errors the client may retry (SRS 5.3.4, FR6.4-AC1)
RETRYABLE_ERROR_CODES: frozenset[str] = frozenset({"LLM_TIMEOUT", "LLM_UNAVAILABLE"})
_EXTRACTION_TRACE_KEYS = ("version", "rules", "skipped", "document_mentions", "corpus_sha256")


def _accepts_keyword(function: Any, name: str) -> bool:
    try:
        parameters = inspect.signature(function).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == name or p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters)


def _to_metadata_filters(filters: MetadataFilters | Mapping[str, Any] | None) -> MetadataFilters | None:
    if filters is None:
        return None
    if isinstance(filters, MetadataFilters):
        return filters if filters.model_dump(exclude_none=True) else None
    normalized = normalize_metadata_filters(filters)
    return MetadataFilters.model_validate(normalized) if normalized else None


class CandidateSource(RetrievalSource, Protocol):
    """``interfaces.RetrievalSource`` plus the ``name`` written to the trace."""

    name: str


class Generator(ModelGateway, Protocol):
    """``interfaces.ModelGateway`` plus ``config`` and the optional ``max_evidence_index`` bound of
    Dev 3's ``QwenGateway.generate`` (production mode only)."""

    config: Any

    def generate(self, prompt: str, query_id: str, run_mode: str, prompt_version: str,
                 structured_output: bool = False, schema: dict[str, Any] | None = None,
                 max_evidence_index: int | None = None) -> LLMResponse: ...


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RunVersions:
    corpus_version: str
    retrieval_config_version: str
    threshold_config_version: str


def _canonical_hash(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_run_versions(*, corpus_path: str | Path, retrieval_config: str | Path = DEFAULT_RETRIEVAL_CONFIG,
                         rerank_config: str | Path = DEFAULT_RERANK_CONFIG,
                         confidence: ConfidenceConfig | None = None) -> RunVersions:
    """corpus = SHA-256 of the chunk file (LF); retrieval config = hash of the retrieval and
    reranking YAML; the threshold has its own ``threshold_config_version``."""
    import yaml

    from embedding.vector_store import chunk_file_sha256

    retrieval = yaml.safe_load(Path(retrieval_config).read_text(encoding="utf-8")) or {}
    rerank = yaml.safe_load(Path(rerank_config).read_text(encoding="utf-8")) or {}
    if confidence is None:
        confidence = load_confidence_config()
    return RunVersions(
        corpus_version=f"sha256:{chunk_file_sha256(corpus_path)}",
        retrieval_config_version=f"sha256:{_canonical_hash({'retrieval': retrieval, 'reranking': rerank})[:16]}",
        threshold_config_version=confidence.threshold_config_version,
    )


# ---------------------------------------------------------------------------
# Candidate sources
# ---------------------------------------------------------------------------
def _envelope_facts(envelope: Mapping[str, Any]) -> dict[str, Any]:
    """Read date, reranker settings and corpus hash from a G3 envelope or a D4.4 record."""
    config = envelope.get("config") or {}
    source_config = envelope.get("source_run_config") or {}
    reranker = envelope.get("reranker_config") or config.get("reranker") or source_config.get("reranker")
    retriever = config.get("retriever") or source_config.get("retriever") or {}
    parent = config.get("parent_context") if "parent_context" in config else source_config.get("parent_context")
    return {
        "as_of_date": envelope.get("as_of_date") or config.get("as_of_date"),
        "reranker": reranker if isinstance(reranker, Mapping) else None,
        "corpus_sha256": retriever.get("corpus_sha256") if isinstance(retriever, Mapping) else None,
        "retriever": retriever if isinstance(retriever, Mapping) else {},
        "parent_context": parent,
    }


class PrecomputedRerankedSource:
    """Reranked envelopes saved by an earlier run (G3 ``retrieval/results/dev_hybrid_reranker.json``
    or Dev 4's D4.4 JSONL). Refuses an artifact made on another corpus, another candidate text,
    a mock scorer, other retrieval/reranker settings (``expected_settings``), another question
    text or another date, so the record's config versions describe the run that made it."""

    name = "precomputed"
    # Retrieval and rerank ran in an earlier process: their time is unknown, so
    # latency_breakdown.retrieval_ms stays null instead of the near-zero lookup time.
    measures_retrieval = False

    def __init__(self, envelopes: Sequence[Mapping[str, Any]], *, expected_corpus_sha256: str,
                 expected_candidate_text: str,
                 expected_settings: Mapping[str, Mapping[str, Any]] | None = None,
                 rerank_output_k: int | None = None,
                 source_path: str = "in-memory"):
        if not envelopes:
            raise ValueError("Artifact precomputed không có câu hỏi nào")
        self.source_path = source_path
        self.envelopes: dict[str, Mapping[str, Any]] = {}
        for envelope in envelopes:
            query_id = envelope.get("query_id") if isinstance(envelope, Mapping) else None
            if not isinstance(query_id, str) or not query_id or not isinstance(envelope.get("results"), list):
                raise ValueError("Mỗi bản ghi precomputed cần query_id và results")
            if query_id in self.envelopes:
                raise ValueError(f"query_id bị trùng trong artifact precomputed: {query_id}")
            facts = _envelope_facts(envelope)
            reranker = facts["reranker"]
            if reranker is None:
                raise ValueError(f"{query_id}: artifact chưa qua reranker")
            if reranker.get("backend") != "cross_encoder":
                raise ValueError(f"{query_id}: reranker backend {reranker.get('backend')!r}, cần cross_encoder")
            if reranker.get("candidate_text") != expected_candidate_text:
                raise ValueError(f"{query_id}: candidate_text {reranker.get('candidate_text')!r} khác cấu hình "
                                 f"{expected_candidate_text!r}")
            if facts["corpus_sha256"] != expected_corpus_sha256:
                raise ValueError(f"{query_id}: artifact làm trên corpus {facts['corpus_sha256']!r}, "
                                 f"corpus hiện tại {expected_corpus_sha256!r}; hãy chạy lại retrieval/rerank")
            sections = {"retriever": facts["retriever"], "reranker": reranker}
            for section, expected in (expected_settings or {}).items():
                for key, value in expected.items():
                    if section == "reranker" and key == "rerank_output_k":
                        continue
                    saved = sections[section].get(key)
                    if saved != value:
                        raise ValueError(f"{query_id}: artifact có {section}.{key}={saved!r}, cấu hình hiện tại "
                                         f"{value!r}; hãy chạy lại retrieval/rerank")
            output_k = rerank_output_k
            if output_k is None:
                output_k = (expected_settings or {}).get("reranker", {}).get("rerank_output_k")
            if output_k is not None:
                stats = envelope.get("stats") or {}
                pool_size = next(
                    (v for v in (stats.get("scored_candidates"), stats.get("retrieved_candidates"),
                                 envelope.get("retrieval_candidate_pool"))
                     if type(v) is int and v >= 0),
                    None,
                )
                required = output_k if pool_size is None else min(output_k, pool_size)
                if len(envelope["results"]) < required:
                    raise ValueError(f"{query_id}: insufficient results for rerank_output_k={output_k}")
            self.envelopes[query_id] = envelope

    @classmethod
    def from_file(cls, path: str | Path, **kwargs: Any) -> "PrecomputedRerankedSource":
        source = Path(path)
        text = source.read_text(encoding="utf-8-sig")
        if source.suffix == ".jsonl":
            data = [json.loads(line) for line in text.splitlines() if line.strip()]
        else:
            loaded = json.loads(text)
            data = loaded if isinstance(loaded, list) else [loaded]
        return cls(data, source_path=str(source), **kwargs)

    def fetch(self, *, query_id: str, query: str, as_of_date: str,
              metadata_filters: MetadataFilters | Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        envelope = self.envelopes.get(query_id)
        if envelope is None:
            raise ValueError(f"Artifact precomputed không có query_id {query_id}")
        if str(envelope.get("query", "")).strip() != query.strip():
            raise ValueError(f"Câu hỏi của {query_id} khác câu hỏi trong artifact precomputed")
        saved = _envelope_facts(envelope)["as_of_date"]
        if saved != as_of_date:
            raise ValueError(f"{query_id}: artifact dùng as_of_date {saved!r}, lần chạy này {as_of_date!r}")
        normalized = normalize_metadata_filters(metadata_filters)
        if not normalized:
            return envelope
        filtered_rows = []
        for row in envelope.get("results") or []:
            if metadata_matches(row, normalized):
                copied = dict(row)
                copied["rank"] = len(filtered_rows) + 1
                filtered_rows.append(copied)
        applied_json = MetadataFilters.model_validate(normalized).model_dump(mode="json", exclude_none=True)
        existing_cfg = envelope.get("config")
        updated_cfg = dict(existing_cfg) if isinstance(existing_cfg, Mapping) else {}
        updated_cfg["filter_mode"] = "post_filter_precomputed"
        updated_cfg["metadata_filters"] = applied_json
        return {**envelope, "results": filtered_rows, "config": updated_cfg}


class LivePipelineSource:
    """Fetch ranked candidates from the live Hybrid + Cross-Encoder pipeline."""

    name = "live"
    measures_retrieval = True

    def __init__(self, pipeline: Any, *, expand_family_queries: bool = False):
        if getattr(pipeline, "reranker", None) is None:
            raise ValueError("Live retrieval requires a reranker")
        self.pipeline = pipeline
        self.expand_family_queries = expand_family_queries

    def fetch(self, *, query_id: str, query: str, as_of_date: str,
              metadata_filters: MetadataFilters | Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        applied = _to_metadata_filters(metadata_filters)
        options = {"metadata_filters": applied.model_dump(exclude_none=True)} if applied is not None else {}
        plan = None
        if self.expand_family_queries:
            from agent.query_understanding import understand_family_query

            plan = understand_family_query(query)
            if plan.terms:
                options["retrieval_query"] = plan.retrieval_query
        envelope = self.pipeline.run(query, query_id=query_id, as_of_date=as_of_date, **options)
        if plan is not None:
            envelope = {**envelope, "stats": {**envelope.get("stats", {}), "query_understanding": plan.trace()}}
        return envelope


# ---------------------------------------------------------------------------
# Grounding Gate (D5.5)
# ---------------------------------------------------------------------------
def _gate_result(status: str, reason: str, invalid: Sequence[int] = ()) -> GroundingResult:
    return GroundingResult(grounding_status=status, is_grounded=False,
                           invalid_indices=sorted({i for i in invalid if type(i) is int}), reason=reason)


def apply_grounding_gate(payload: ContextPayload, llm: LLMResponse, *,
                         validator: Callable[..., GroundingResult] = validate_citations,
                         recover_inline_citations: bool = False) -> GroundingResult:
    """Deterministic Gate. PASS only when the output parsed cleanly, was not truncated,
    did not abstain, has no CJK characters (``ANSWER_NOT_VIETNAMESE``), and every cited
    index (structured and inline ``[n]``) maps to the payload rendered into the prompt.

    ``validator`` is Dev 1's ``validate_citations``; tests pass a fake with the same call.

    No check on words such as "nước ngoài": a correct answer may say "công dân Việt Nam
    với người nước ngoài" (HN_062)."""
    if llm.query_id != payload.query_id:
        return _gate_result("FAIL", "QUERY_ID_MISMATCH")
    if llm.parse_status != "ok":
        return _gate_result("FAIL", f"LLM_OUTPUT_{llm.parse_status.upper()}")
    if llm.truncated or llm.done_reason == "length":
        return _gate_result("FAIL", "LLM_OUTPUT_TRUNCATED")
    if llm.context_truncated:
        return _gate_result("FAIL", "PROMPT_CONTEXT_TRUNCATED")
    if llm.rejected_evidence_values:
        # The gateway also rejects integers outside [1, max_evidence_index] (week 10, PR #49).
        outside = [int(v) for v in llm.rejected_evidence_values if re.fullmatch(r"-?\d+", v)]
        if len(outside) == len(llm.rejected_evidence_values):
            return _gate_result("FAIL", "EVIDENCE_INDEX_OUTSIDE_CONTEXT", outside)
        return _gate_result("FAIL", "NON_INTEGER_EVIDENCE_INDEX")
    if llm.abstained:
        return _gate_result("ABSTAIN", "MODEL_ABSTAINED")
    if llm.needs_clarification:
        return _gate_result("NEEDS_CLARIFICATION", "MODEL_NEEDS_CLARIFICATION")
    if not llm.answer.strip():
        return _gate_result("FAIL", "EMPTY_ANSWER")
    if count_cjk_chars(llm.answer):
        return _gate_result("FAIL", "ANSWER_NOT_VIETNAMESE")
    inline = {int(n) for n in INLINE_MARKER.findall(llm.answer)}
    indices = list(llm.evidence_indices)
    # Recover only references the model already wrote and which exist in this
    # exact context. Invalid/duplicate structured indices are never discarded.
    if recover_inline_citations and not (inline - set(payload.source_map)):
        indices += sorted(inline - set(indices))
    citations, invalid = map_evidence_indices_to_citations(indices, payload)
    result = validator(payload, citations, evidence_indices=indices, invalid_indices=invalid)
    if result.grounding_status != "PASS":
        return result
    if any(item.chunk_id in llm.answer for item in payload.evidence_items):
        return _gate_result("FAIL", "ANSWER_CONTAINS_CHUNK_ID")
    outside = sorted(inline - set(payload.source_map))
    if outside:
        return _gate_result("FAIL", "ANSWER_MARKER_OUTSIDE_CONTEXT", outside)
    uncited = sorted(inline - set(indices))
    if uncited:
        return _gate_result("FAIL", "ANSWER_MARKER_NOT_IN_EVIDENCE_INDICES", uncited)
    return result


def with_disclaimer(answer: str) -> str:
    answer = answer.strip()
    return answer if STANDARD_DISCLAIMER in answer else f"{answer}\n\n{STANDARD_DISCLAIMER}"


def abstention_fields(grounding: GroundingResult, *, llm_called: bool) -> dict[str, Any]:
    """Top-level abstention fields of a record (P45-4), filled on every path.

    ``abstention_reason`` is a fixed code the evaluator can count; the model's own wording
    stays in ``retrieval_trace.llm.abstention_reason``. A Gate FAIL counts as an abstention
    because the user only gets the no-conclusion message."""
    status = grounding.grounding_status
    if status == "PASS":
        return {"abstained": False, "abstention_reason": None, "abstention_source": None,
                "needs_clarification": False}
    if status == "NEEDS_CLARIFICATION":
        return {"abstained": False, "abstention_reason": None, "abstention_source": "model",
                "needs_clarification": True}
    if status == "ABSTAIN":
        source = "model" if llm_called else "confidence_filter"
    else:
        source = "grounding_gate"
    return {"abstained": True, "abstention_reason": grounding.reason or f"{status}_WITHOUT_REASON",
            "abstention_source": source, "needs_clarification": False}


def _abstention_reason_detail(
    grounding: GroundingResult, trace: Mapping[str, Any], llm: LLMResponse | None
) -> str:
    """Chi tiết lý do Gate/Confidence cho ``retrieval_trace.gate.reason_detail``."""
    code = grounding.reason or f"{grounding.grounding_status}_WITHOUT_REASON"
    if code == "LOW_CONFIDENCE":
        conf = trace.get("confidence") or {}
        top1, threshold = conf.get("top1_score"), conf.get("min_top1_score")
        if isinstance(top1, (int, float)) and isinstance(threshold, (int, float)):
            return f"LOW_CONFIDENCE: top1_score={float(top1):.3f} < {float(threshold):.2f}"
    if code == "EMPTY_RETRIEVAL":
        return "EMPTY_RETRIEVAL: no candidates retrieved"
    if code == "MODEL_ABSTAINED" and llm is not None and llm.abstention_reason:
        return f"MODEL_ABSTAINED: {llm.abstention_reason}"
    if grounding.invalid_indices:
        return f"{code}: invalid_indices={grounding.invalid_indices}"
    return code


def _ms(value: Any) -> float | None:
    return None if value is None else round(float(value), 2)


def _sum_measured(first, second):
    return None if first is None or second is None else first + second


def latency_breakdown(llm: LLMResponse | None, *, retrieval_ms: float | None,
                      previous: LLMResponse | None = None) -> LatencyBreakdown:
    """Per-step times (P45-6). The Ollama durations come from the gateway (P45-3) and stay
    null when Ollama did not return them; nothing is set to 0."""
    if llm is None:
        return LatencyBreakdown(retrieval_ms=retrieval_ms)
    first = previous or llm
    total, prompt_eval, eval_ms = llm.latency_ms, llm.prompt_eval_duration_ms, llm.eval_duration_ms
    if previous is not None:
        total = _sum_measured(previous.latency_ms, total)
        prompt_eval = _sum_measured(previous.prompt_eval_duration_ms, prompt_eval)
        eval_ms = _sum_measured(previous.eval_duration_ms, eval_ms)
    return LatencyBreakdown(
        retrieval_ms=retrieval_ms,
        llm_total_ms=_ms(total),
        ttft_model_ms=_ms(first.ttft_model_ms),
        load_ms=_ms(first.load_duration_ms),
        prompt_eval_ms=_ms(prompt_eval),
        eval_ms=_ms(eval_ms),
    )


def policy_message(status: str, as_of_date: str) -> str:
    if status == "ABSTAIN":
        text = ABSTAIN_MESSAGE.format(as_of_date=as_of_date)
    elif status == "NEEDS_CLARIFICATION":
        text = CLARIFY_MESSAGE
    else:
        text = FAIL_MESSAGE
    return with_disclaimer(text)


# ---------------------------------------------------------------------------
# Orchestrator (D5.3)
# ---------------------------------------------------------------------------
@dataclass
class RAGRunResult:
    record: RAGOutputRecord
    payload: ContextPayload | None = None
    llm_response: LLMResponse | None = None
    grounding: GroundingResult | None = None
    prompt: str | None = None
    trace: dict[str, Any] = field(default_factory=dict)


class RAGPipeline:
    """The one RAG pipeline. Batch (``run_rag``), CLI and API all go through ``run``.

    ``run_mode`` is ``B_controlled_rag`` for the official A/B run (default, unchanged) and
    ``C_production_rag`` for the CLI/API; prompt, threshold and Gate are the same."""

    def __init__(self, source: CandidateSource, generator: Generator, *, versions: RunVersions,
                 confidence: ConfidenceConfig, max_context_chars: int, rerank_output_k: int = 10,
                 max_evidence: int = 5, mmr: MMRConfig | None = None, rerank_top_k: int | None = None,
                 parent_resolver: ParentContextResolver | None = None, run_mode: str = RUN_MODE,
                 context_aggregator: ContextAggregator = build_context_payload,
                 prompt_builder: PromptBuilder = build_controlled_rag_prompt,
                 gate: GroundingGate = apply_grounding_gate,
                 validator: Callable[..., GroundingResult] | None = None,
                 regeneration: RegenerationPolicy | None = None,
                 prompt_version: str = PROMPT_B_VERSION, recover_inline_citations: bool = False):
        if rerank_top_k is not None:
            rerank_output_k = max_evidence = rerank_top_k
        if type(max_evidence) is not int or not 1 <= max_evidence <= MAX_EVIDENCE_ITEMS:
            raise ValueError(f"max_evidence must be in [1, {MAX_EVIDENCE_ITEMS}]")
        if type(rerank_output_k) is not int or rerank_output_k < max_evidence:
            raise ValueError("rerank_output_k must be an integer >= max_evidence")
        if run_mode not in RAG_RUN_MODES:
            raise ValueError(f"run_mode {run_mode!r} không hợp lệ, cần một trong {sorted(RAG_RUN_MODES)}")
        self.run_mode = run_mode
        if run_mode != "C_production_rag" and (recover_inline_citations or prompt_version != PROMPT_B_VERSION):
            raise ValueError("Interactive quality policy is not allowed in official Run B")
        self.prompt_version = prompt_version
        self.recover_inline_citations = recover_inline_citations
        if regeneration is not None and run_mode != "C_production_rag":
            raise ValueError("Sinh lại (FR5.6) chỉ dùng với run_mode C_production_rag; đánh giá official luôn tắt")
        self.regeneration = regeneration
        self.source = source
        self.generator = generator
        self.versions = versions
        self.confidence = confidence
        self.rerank_output_k = rerank_output_k
        self.max_evidence = max_evidence
        self.mmr = mmr or MMRConfig()
        self.max_context_chars = max_context_chars
        self.parent_resolver = parent_resolver
        # SRS 5.5 seams; the defaults are the real modules, tests inject fakes (IR4.1-AC1).
        self.context_aggregator = context_aggregator
        self.prompt_builder = prompt_builder
        if validator is not None or recover_inline_citations:
            if gate is not apply_grounding_gate:
                raise ValueError("validator chỉ dùng với Gate mặc định apply_grounding_gate")
            gate = functools.partial(apply_grounding_gate, validator=validator or validate_citations,
                                     recover_inline_citations=recover_inline_citations)
        self.gate = gate
        if versions.threshold_config_version != confidence.threshold_config_version:
            raise ValueError("threshold_config_version của versions khác cấu hình confidence")

    @property
    def rerank_top_k(self) -> int:
        return self.max_evidence

    def configure_caches(self, retrieval_cache=None, prompt_cache=None, rerank_config=DEFAULT_RERANK_CONFIG):
        from model_gateway.run_metadata import sha256_file

        self.rerank_config_sha256 = sha256_file(rerank_config)
        if retrieval_cache is not None and not isinstance(self.source, PrecomputedRerankedSource):
            self.source = CachedCandidateSource(
                self.source, retrieval_cache, corpus_version=self.versions.corpus_version,
                retrieval_config_version=self.versions.retrieval_config_version,
                rerank_config_sha256=self.rerank_config_sha256, rerank_output_k=self.rerank_output_k,
            )
        if prompt_cache is not None:
            self.generator = CachingGenerator(self.generator, prompt_cache, corpus_version=self.versions.corpus_version)

    def answer_versions(self):
        return {**vars(self.versions), **model_identity(self.generator), "prompt_version": self.prompt_version,
                "rerank_config_sha256": self.rerank_config_sha256, "gate_version": GATE_VERSION}

    def _model_meta(self) -> dict[str, Any]:
        config = self.generator.config
        return {"model": config.model, "num_ctx": config.num_ctx, "num_predict": config.num_predict}

    def _rows(self, envelope: Mapping[str, Any], query_id: str) -> list[dict[str, Any]]:
        if envelope.get("query_id") != query_id:
            raise ValueError(f"Candidate source trả query_id {envelope.get('query_id')!r}, cần {query_id!r}")
        rows = [dict(row) for row in envelope.get("results") or []]
        ranks = [row.get("rank") for row in rows]
        if any(type(r) is not int for r in ranks) or any(b <= a for a, b in zip(ranks, ranks[1:])):
            raise ValueError(f"{query_id}: results phải có rank nguyên tăng dần")
        return rows[:self.rerank_output_k]

    def _fetch(self, *, query_id: str, query: str, as_of_date: str,
               metadata_filters: MetadataFilters | None, events, cache_trace) -> Mapping[str, Any]:
        if isinstance(self.source, CachedCandidateSource):
            return self.source.fetch(query_id=query_id, query=query, as_of_date=as_of_date,
                                     metadata_filters=metadata_filters, events=events, cache_trace=cache_trace)
        if _accepts_keyword(self.source.fetch, "metadata_filters"):
            return self.source.fetch(query_id=query_id, query=query, as_of_date=as_of_date,
                                     metadata_filters=metadata_filters)
        if metadata_filters is not None:
            raise TypeError(f"Candidate source {self.source.name!r} không hỗ trợ metadata_filters")
        return self.source.fetch(query_id=query_id, query=query, as_of_date=as_of_date)

    def run(self, *, query_id: str, query: str, as_of_date: str, as_of_date_source: str,
            events: StageEmitter | None = None,
            metadata_filters: MetadataFilters | Mapping[str, Any] | None = None,
            extraction_trace: Mapping[str, Any] | None = None,
            fallback_on_empty: bool = True) -> RAGRunResult:
        """``events`` receives one LogEvent per stage (retrieval, rerank, confidence, context,
        llm, citation, gate) with the same ``query_id``; it never gets query, prompt or answer text."""
        if not isinstance(query_id, str) or not query_id.strip():
            raise ValueError("query_id không được rỗng")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query không được rỗng")
        query_id, query = query_id.strip(), query.strip()
        as_of_date = normalize_as_of_date(as_of_date)
        applied_filters = _to_metadata_filters(metadata_filters)
        track_metadata_trace = applied_filters is not None or extraction_trace is not None
        cache_trace = dict(answer="disabled", retrieval="disabled", prompt="disabled")
        events = events or StageEmitter(query_id)
        if events.query_id != query_id:
            raise ValueError(f"StageEmitter của {events.query_id!r} không dùng được cho {query_id!r}")
        started = time.perf_counter()

        events.emit("retrieval", "retrieval_started", "started", candidate_source=self.source.name,
                    as_of_date=as_of_date, as_of_date_source=as_of_date_source)
        envelope = self._fetch(query_id=query_id, query=query, as_of_date=as_of_date,
                               metadata_filters=applied_filters, events=events, cache_trace=cache_trace)
        rows = self._rows(envelope, query_id)
        metadata_filter_fallback: str | None = None
        effective_filters = applied_filters
        if applied_filters is not None and fallback_on_empty and not rows:
            metadata_filter_fallback = "no_match"
            effective_filters = None
            events.emit("retrieval", "metadata_filter_dropped", "fallback", reason="no_match")
            envelope = self._fetch(query_id=query_id, query=query, as_of_date=as_of_date,
                                   metadata_filters=None, events=events, cache_trace=cache_trace)
            rows = self._rows(envelope, query_id)
        retrieval_ms = (round((time.perf_counter() - started) * 1000.0, 2)
                        if getattr(self.source, "measures_retrieval", False) else None)
        events.emit("retrieval", "retrieval_finished", "ok", duration_ms=retrieval_ms,
                    candidate_source=self.source.name, candidate_count=len(rows),
                    corpus_version=self.versions.corpus_version, corpus_hash=self.versions.corpus_version,
                    retrieval_config_version=self.versions.retrieval_config_version)
        events.emit("rerank", "rerank_selected", "ok", candidate_count=len(rows),
                    rerank_top_k=self.max_evidence, rerank_output_k=self.rerank_output_k)
        decision = apply_confidence_threshold(rows, self.confidence)
        described = decision.describe()
        events.emit("confidence", "confidence_checked", decision.status, kept_count=len(decision.kept),
                    top1_score=described.get("top1_score"), min_top1_score=self.confidence.min_top1_score,
                    min_evidence_score=self.confidence.min_evidence_score,
                    threshold_config_version=self.versions.threshold_config_version)
        trace: dict[str, Any] = {
            "cache": cache_trace,
            "candidate_source": self.source.name,
            "retriever": envelope.get("retriever"),
            "corpus_version": self.versions.corpus_version,
            "retrieval_config_version": self.versions.retrieval_config_version,
            "as_of_date_source": as_of_date_source,
            "rerank_top_k": self.max_evidence,
            "rerank_output_k": self.rerank_output_k,
            "max_evidence": self.max_evidence,
            "threshold_config_version": self.versions.threshold_config_version,
            "mmr": {**self.mmr.describe(), "config_version": self.versions.threshold_config_version,
                    "applied": False},
            "candidates": [
                {field: row.get(field) for field in (
                    "chunk_id", "document_id", "article_id", "clause_id", "rank", "score", "reranker_score",
                )}
                for row in rows
            ],
            "confidence": {**described, **self.confidence.describe()},
        }
        retrieval_config = envelope.get("config")
        cfg = retrieval_config if isinstance(retrieval_config, Mapping) else {}
        understanding = (envelope.get("stats") or {}).get("query_understanding")
        if isinstance(understanding, Mapping):
            trace["query_understanding"] = dict(understanding)
        if track_metadata_trace:
            filter_mode = (
                "post_filter_precomputed"
                if isinstance(self.source, PrecomputedRerankedSource)
                or cfg.get("filter_mode") == "post_filter_precomputed"
                or self.source.name == "precomputed"
                else "prefilter"
            )
            safe_extraction = (
                {key: extraction_trace[key] for key in _EXTRACTION_TRACE_KEYS if key in extraction_trace}
                if extraction_trace is not None else None
            )
            trace["filters"] = {
                "as_of_date": as_of_date,
                "temporal_filter": cfg.get("temporal_filter"),
                "metadata_filters": (
                    effective_filters.model_dump(mode="json", exclude_none=True)
                    if effective_filters is not None else None
                ),
                "filter_mode": filter_mode,
                "metadata_filter_fallback": metadata_filter_fallback,
                "extraction": safe_extraction,
            }
        else:
            trace["filters"] = {
                "as_of_date": as_of_date,
                "temporal_filter": cfg.get("temporal_filter"),
                "metadata_filters": cfg.get("metadata_filters"),
            }
        parent_summary = (envelope.get("stats") or {}).get("parent_context")
        if isinstance(parent_summary, Mapping):
            trace["parent_context"] = dict(parent_summary)
        if self.regeneration is not None:
            trace["regeneration"] = {"attempted": False}
        if decision.status != "ok":
            reason = "EMPTY_RETRIEVAL" if decision.status == "empty" else "LOW_CONFIDENCE"
            grounding = _gate_result("ABSTAIN", reason)
            return self._finish(query_id, query, as_of_date, as_of_date_source, started, trace,
                                grounding=grounding, payload=None, llm=None, prompt=None, llm_calls=0,
                                retrieval_ms=retrieval_ms, events=events)

        selection = select_evidence(decision.kept, self.mmr, max_evidence=self.max_evidence)
        kept = selection.selected
        prefix = decision.kept[:self.max_evidence]
        prefix_ids = {row["chunk_id"] for row in prefix}
        dropped = [row for row in prefix if row["chunk_id"] not in selection.order]
        added = [row for row in kept if row["chunk_id"] not in prefix_ids]
        replaced = [{"dropped_chunk_id": old["chunk_id"], "dropped_rank": old["rank"],
                     "added_chunk_id": new["chunk_id"], "added_rank": new["rank"]}
                    for old, new in zip(dropped, added, strict=True)]
        trace["mmr"].update(applied=selection.applied, selected_chunk_ids=selection.order, replaced=replaced)
        events.emit("confidence", "evidence_selected", "ok", mmr_applied=selection.applied,
                    mmr_lambda=self.mmr.lambda_, mmr_selected_count=len(kept),
                    mmr_replaced_count=len(replaced), max_evidence=self.max_evidence)
        if self.parent_resolver is not None:
            if hasattr(self.parent_resolver, "resolve_with_stats"):
                kept, parent_summary = self.parent_resolver.resolve_with_stats(kept)
            else:
                kept = self.parent_resolver.resolve(kept)
                parent_summary = getattr(self.parent_resolver, "last_stats", None)
            if isinstance(parent_summary, Mapping):
                trace["parent_context"] = dict(parent_summary)
        payload, context_trace = self.context_aggregator(
            kept, query_id=query_id, query=query, as_of_date=as_of_date, as_of_date_source=as_of_date_source,
            max_context_chars=self.max_context_chars, max_items=self.max_evidence)
        trace["context"] = context_trace
        events.emit("context", "context_built", "ok", evidence_count=len(payload.evidence_items),
                    total_chars=payload.total_chars)

        prompt = self.prompt_builder(payload)
        trace["prompt_sha256"] = get_prompt_hash(prompt)
        # Production mode lets the gateway reject indices outside [1, n] (CITATION_INVALID).
        # Run B keeps every integer the model returned in evidence_indices: Dev 2's Citation
        # Validity metric counts out-of-context attempts from that list (evaluation/metrics.py).
        bounds = {"max_evidence_index": len(payload.evidence_items)} if self.run_mode == "C_production_rag" else {}
        llm = self._generate(prompt, query_id, events, bounds, trace, query=query, attempt=1)
        grounding = self.gate(payload, llm)
        previous = None
        reason = grounding.reason
        policy = self.regeneration
        if policy and grounding.grounding_status == "FAIL" and reason and policy.note_for(reason):
            previous = llm
            prompt = policy.repair_prompt(prompt, reason)
            trace["regeneration"] = {
                "attempted": True, "first_reason": reason, "repair_notes_version": policy.version,
                "first_prompt_sha256": trace["prompt_sha256"], "prompt_sha256": get_prompt_hash(prompt),
                # Raw unverified draft text strictly for internal audit in RAGOutputRecord.retrieval_trace;
                # never serialize this field into AskResponse or production logs.
                "first_answer_before_gate": previous.answer,
            }
            llm = self._generate(prompt, query_id, events, bounds, trace, query=query, attempt=2, regeneration_reason=reason,
                                 repair_notes_version=policy.version)
            # FR5.6-AC1: the second Gate decides (PASS -> SUCCESS, anything else is not answered).
            grounding = self.gate(payload, llm)
        return self._finish(query_id, query, as_of_date, as_of_date_source, started, trace,
                            grounding=grounding, payload=payload, llm=llm, prompt=prompt,
                            retrieval_ms=retrieval_ms, events=events, previous=previous,
                            llm_calls=2 if previous is not None else 1)

    def _generate(self, prompt: str, query_id: str, events: StageEmitter, bounds: dict[str, int],
                  trace: dict[str, Any], *, query: str, attempt: int = 1, **metadata: Any) -> LLMResponse:
        options = dict(bounds)
        if isinstance(self.generator, CachingGenerator):
            options.update(events=events, cache_trace=trace["cache"], query=query)
        events.emit("llm", "generation_started", "started", run_mode=self.run_mode,
                    prompt_version=self.prompt_version, attempt=attempt, **metadata)
        try:
            llm = self.generator.generate(prompt, query_id, self.run_mode, self.prompt_version, structured_output=True,
                                          **options)
        except Exception as exc:
            code = getattr(exc, "error_code", None)
            code = code if code in RETRYABLE_ERROR_CODES else "INTERNAL_ERROR"
            events.emit("llm", "generation_failed", "error", error_code=code, attempt=attempt)
            raise
        call = getattr(self.generator, "last_call_metadata", None)
        earlier = trace.get("llm") if attempt > 1 else None
        trace["llm"] = {key: call[key] for key in ("provider", "cost_usd", "pii_masked", "fallback_status", "cache_hit")
                        if key in call} if isinstance(call, Mapping) else {}
        event_metadata = {key: value for key, value in trace["llm"].items() if key in SAFE_METADATA_KEYS}
        if isinstance(earlier, Mapping) and earlier:
            # FR5.6 regeneration: the per-attempt events keep each call; the record keeps the
            # final call's provider/fallback_status, the first call under first_attempt, and the
            # question's total cost (NFR8.1).
            trace["llm"]["first_attempt"] = dict(earlier)
            costs = [c for c in (earlier.get("cost_usd"), trace["llm"].get("cost_usd"))
                     if isinstance(c, (int, float)) and not isinstance(c, bool)]
            if costs:
                trace["llm"]["cost_usd"] = round(sum(costs), 10)
        events.emit("llm", "generation_finished", llm.parse_status, duration_ms=llm.latency_ms,
                    error_code=llm.error_code, model=llm.model, model_digest=llm.model_digest,
                    prompt_version=llm.prompt_version, done_reason=llm.done_reason, truncated=llm.truncated,
                    parse_status=llm.parse_status, token_input=llm.token_usage.input,
                    token_output=llm.token_usage.output, ttft_model_ms=llm.ttft_model_ms, attempt=attempt,
                    **event_metadata)
        return llm

    def _finish(self, query_id: str, query: str, as_of_date: str, as_of_date_source: str, started: float,
                trace: dict[str, Any], *, grounding: GroundingResult, payload: ContextPayload | None,
                llm: LLMResponse | None, prompt: str | None, retrieval_ms: float | None,
                events: StageEmitter, llm_calls: int, previous: LLMResponse | None = None) -> RAGRunResult:
        status = grounding.grounding_status
        abs_fields = abstention_fields(grounding, llm_called=llm is not None)
        if llm is not None:
            events.emit("citation", "citations_checked", "ok" if status == "PASS" else status,
                        citation_count=len(grounding.valid_citations) if status == "PASS" else 0,
                        invalid_indices=list(grounding.invalid_indices) or None)
            events.emit("gate", "gate_decided", status, grounding_status=status, reason=grounding.reason,
                        violation_codes=[] if status == "PASS" else [grounding.reason], llm_calls=llm_calls)
        trace["gate"] = {
            "status": status,
            "reason": grounding.reason,
            "reason_detail": _abstention_reason_detail(grounding, trace, llm),
            "invalid_indices": grounding.invalid_indices,
            "abstained": abs_fields["abstained"],
            "abstention_source": abs_fields["abstention_source"],
        }
        if llm is not None:
            trace["llm"] = {
                **trace.get("llm", {}),
                "answer_before_gate": llm.answer,
                "cjk_chars_before_gate": count_cjk_chars(llm.answer),
                "evidence_indices": llm.evidence_indices,
                "rejected_evidence_values": llm.rejected_evidence_values,
                "abstained": llm.abstained,
                "abstention_reason": llm.abstention_reason,
                "needs_clarification": llm.needs_clarification,
                "parse_status": llm.parse_status,
                "context_truncated": llm.context_truncated,
                "temperature": llm.temperature,
                "repeat_penalty": llm.repeat_penalty,
                "ollama_version": llm.ollama_version,
                "model_digest": llm.model_digest,
                "latency_ms": llm.latency_ms,
            }
        final_indices = list(llm.evidence_indices) if llm is not None else []
        if self.recover_inline_citations:
            if status == "PASS":
                final_indices = [citation.evidence_index for citation in grounding.valid_citations]
            trace["gate"].update(policy_version="inline_citations_v1",
                                 recovered_inline_indices=sorted(set(final_indices) - set(llm.evidence_indices if llm else [])))
        answer = with_disclaimer(llm.answer) if status == "PASS" and llm is not None else policy_message(status, as_of_date)
        meta = self._model_meta()
        usage = llm.token_usage if llm is not None else TokenUsage()
        if previous is not None:
            usage = TokenUsage(input=_sum_measured(previous.token_usage.input, usage.input),
                               output=_sum_measured(previous.token_usage.output, usage.output))
        record = RAGOutputRecord(
            query_id=query_id,
            query=query,
            as_of_date=as_of_date,
            as_of_date_source=as_of_date_source,
            answer=answer,
            evidence_indices=final_indices,
            citations=list(grounding.valid_citations) if status == "PASS" else [],
            grounding_status=status,
            **abs_fields,
            retrieval_trace=trace,
            model=llm.model if llm is not None else meta["model"],
            prompt_version=self.prompt_version,
            num_ctx=llm.num_ctx if llm is not None else meta["num_ctx"],
            num_predict=llm.num_predict if llm is not None else meta["num_predict"],
            done_reason=llm.done_reason if llm is not None else NOT_GENERATED,
            truncated=llm.truncated if llm is not None else False,
            corpus_version=self.versions.corpus_version,
            retrieval_config_version=self.versions.retrieval_config_version,
            threshold_config_version=self.versions.threshold_config_version,
            latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
            llm_calls=llm_calls,
            latency_breakdown=latency_breakdown(llm, retrieval_ms=retrieval_ms, previous=previous),
            token_usage=usage,
            fallback_status=llm.fallback_status if llm is not None else "none",
        )
        return RAGRunResult(record=record, payload=payload, llm_response=llm, grounding=grounding,
                            prompt=prompt, trace=trace)


# ---------------------------------------------------------------------------
# Factory and the shared ``run_rag`` adapter for scripts/run_rag_batch.py (Dev 4)
# ---------------------------------------------------------------------------
def build_pipeline(*, precomputed: str | Path | None = None, generator: Generator | None = None,
                   rerank_config: str | Path = DEFAULT_RERANK_CONFIG,
                   retrieval_config: str | Path = DEFAULT_RETRIEVAL_CONFIG,
                   confidence_config: str | Path = DEFAULT_CONFIDENCE_CONFIG,
                   elasticsearch_url: str | None = None, qdrant_path: str | None = None,
                   qdrant_url: str | None = None, run_mode: str = RUN_MODE,
                   regeneration: RegenerationPolicy | None = None,
                   retrieval_cache: CacheLayer | None = None, prompt_cache: CacheLayer | None = None) -> RAGPipeline:
    """Precomputed artifact when given (official Run B), else live Hybrid + Cross-Encoder.

    ``qdrant_url`` (Qdrant server) lets the API and a batch run share the index; an embedded
    ``qdrant_path`` must not be opened by two processes at once."""
    from reranking.pipeline import RetrievalPipeline, build_hybrid_retriever, load_retrieval_settings
    from reranking.reranker import build_reranker, load_reranker_config

    settings = load_retrieval_settings(retrieval_config)
    from agent.query_understanding import VERSION as query_version, chat_quality_enabled
    from generation.family_quality import VERSION as quality_prompt_version, build_family_quality_prompt, prompt_digest

    use_quality = run_mode == "C_production_rag" and precomputed is None and chat_quality_enabled()
    reranker_config = load_reranker_config(rerank_config)
    parent_config = load_parent_context_config(rerank_config)
    confidence = load_confidence_config(confidence_config)
    versions = compute_run_versions(corpus_path=settings["corpus_path"], retrieval_config=retrieval_config,
                                    rerank_config=rerank_config, confidence=confidence)
    if use_quality:
        # Different retrieval/prompt/Gate semantics must not reuse old cache entries.
        rules_path = Path(__file__).resolve().parents[1] / "agent/query_understanding.py"
        versions = replace(versions, retrieval_config_version="sha256:" + _canonical_hash({
            "base": versions.retrieval_config_version, "query_version": query_version,
            "rules_sha256": hashlib.sha256(rules_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
            "prompt_sha256": prompt_digest(), "gate_policy": "inline_citations_v1",
        })[:16])
    resolver = ParentContextResolver.from_config(parent_config) if parent_config.enabled else None
    if precomputed is not None:
        source: CandidateSource = PrecomputedRerankedSource.from_file(
            precomputed, expected_corpus_sha256=versions.corpus_version.removeprefix("sha256:"),
            expected_candidate_text=reranker_config.candidate_text,
            rerank_output_k=reranker_config.rerank_output_k,
            expected_settings={
                "retriever": {"retrieval_top_k": settings["retrieval_top_k"], "rrf_k": settings["rrf_k"],
                              "dense_model": settings["dense_model"]},
                "reranker": {"model": reranker_config.model, "max_candidates": reranker_config.max_candidates},
            })
    else:
        # FR2.8-AC2: live mode never runs without the cross-encoder (no silent mock or skipped reranker).
        if not reranker_config.enabled or reranker_config.backend != "cross_encoder":
            raise ValueError(f"Pipeline live cần reranker cross_encoder đang bật; {rerank_config} đặt "
                             f"enabled={reranker_config.enabled}, backend={reranker_config.backend!r}. "
                             "Dùng LEGAL_RAG_PIPELINE_MODE=mock cho chế độ giả lập.")
        retriever = build_hybrid_retriever(settings, elasticsearch_url=elasticsearch_url, qdrant_path=qdrant_path,
                                           qdrant_url=qdrant_url)
        live = RetrievalPipeline(retriever, build_reranker(reranker_config),
                                 retrieval_top_k=settings["retrieval_top_k"])
        source = LivePipelineSource(live, expand_family_queries=use_quality)
    if generator is None:
        from model_gateway.llm_gateway import QwenGateway

        generator = QwenGateway()
    pipeline = RAGPipeline(source, generator, versions=versions, confidence=confidence,
                       rerank_output_k=reranker_config.rerank_output_k, max_evidence=reranker_config.max_evidence,
                       mmr=load_mmr_config(confidence_config),
                       max_context_chars=parent_config.max_context_chars, parent_resolver=resolver,
                       run_mode=run_mode, regeneration=regeneration,
                       prompt_builder=build_family_quality_prompt if use_quality else build_controlled_rag_prompt,
                       prompt_version=quality_prompt_version if use_quality else PROMPT_B_VERSION,
                       recover_inline_citations=use_quality)
    if retrieval_cache or prompt_cache:
        pipeline.configure_caches(retrieval_cache, prompt_cache, rerank_config)
    return pipeline


def build_metadata_extractor(config: Any, *, retrieval_config: str | Path = DEFAULT_RETRIEVAL_CONFIG,
                             expected_corpus_version: str | None = None) -> Any:
    """FR2.2 extractor over the corpus the pipeline retrieves from (``retrieval.corpus_path``).

    ``expected_corpus_version`` is the pipeline's ``sha256:<hex>``; a mismatch fails at startup
    instead of extracting article/clause filters from another corpus."""
    from agent.router.metadata_extraction import MetadataFilterExtractor
    from reranking.pipeline import load_retrieval_settings

    corpus_path = Path(load_retrieval_settings(retrieval_config)["corpus_path"])
    extractor = MetadataFilterExtractor(config, corpus_path=corpus_path)
    actual = f"sha256:{extractor.corpus_sha256}"
    if expected_corpus_version is not None and actual != expected_corpus_version:
        raise ValueError(f"Metadata extractor đọc corpus {actual} ({corpus_path}), "
                         f"pipeline dùng {expected_corpus_version}")
    return extractor


_DEFAULT_PIPELINE: RAGPipeline | None = None
_DEFAULT_METADATA_EXTRACTOR: Any | None = None


def run_rag(query: Mapping[str, Any]) -> dict[str, Any]:
    """Batch adapter: ``{"query_id", "query", "as_of_date"}`` from the benchmark -> record dict.

    Built once per process from ``RAG_PRECOMPUTED`` (artifact path) or, when unset, live
    retrieval from ``ELASTICSEARCH_URL``/``QDRANT_PATH``. The date always comes from the
    benchmark row (``as_of_date_source="benchmark"``). Metadata filter extraction (FR2.2)
    is OFF by default and enabled only for Dev experiments via ``RAG_METADATA_EXTRACTION=1``.
    """
    global _DEFAULT_PIPELINE, _DEFAULT_METADATA_EXTRACTOR
    if _DEFAULT_PIPELINE is None:
        _DEFAULT_PIPELINE = build_pipeline(precomputed=os.getenv("RAG_PRECOMPUTED") or None,
                                           elasticsearch_url=os.getenv("ELASTICSEARCH_URL"),
                                           qdrant_path=os.getenv("QDRANT_PATH"))
    run_kwargs: dict[str, Any] = {}
    if os.getenv("RAG_METADATA_EXTRACTION") == "1":
        if _DEFAULT_METADATA_EXTRACTOR is None:
            from agent.router.metadata_extraction import load_metadata_extraction_config

            config = load_metadata_extraction_config()
            _DEFAULT_METADATA_EXTRACTOR = build_metadata_extractor(
                config.model_copy(update={"enabled": True}),
                expected_corpus_version=_DEFAULT_PIPELINE.versions.corpus_version)
        extracted = _DEFAULT_METADATA_EXTRACTOR.extract(query["query"])
        run_kwargs["metadata_filters"] = extracted.metadata_filters
        run_kwargs["extraction_trace"] = extracted.trace
        run_kwargs["fallback_on_empty"] = _DEFAULT_METADATA_EXTRACTOR.config.fallback_on_empty
    result = _DEFAULT_PIPELINE.run(query_id=query["query_id"], query=query["query"],
                                   as_of_date=query["as_of_date"], as_of_date_source="benchmark",
                                   **run_kwargs)
    return result.record.model_dump(mode="json")


__all__ = [
    "LivePipelineSource", "PrecomputedRerankedSource", "RAGPipeline", "RAGRunResult", "RunVersions",
    "abstention_fields", "apply_grounding_gate", "build_metadata_extractor", "build_pipeline", "compute_run_versions", "count_cjk_chars",
    "latency_breakdown", "policy_message", "run_rag", "with_disclaimer",
]
