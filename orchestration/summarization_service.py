"""Request-scoped summary orchestration, no retrieval dependency and no disk uploads."""
import time
from uuid import uuid4

from schemas.models import (
    FactLedger, ParsedDocument, SemanticVerdict, StructuredSummary, SummaryPatch,
    SummarizationResponse, SummarySource,
)
from summarization.checklist_qa import check_ledger, deterministic_qa, issue, report, valid_ref
from summarization.config import SummaryConfig
from summarization.context_planner import plan_context, source_payload
from summarization.errors import SummaryError
from summarization.field_routing import group_facts_by_field, route_summary_items_by_ledger
from summarization.offset_aligner import (
    RawFactLedger,
    RawInventoryResult,
    align_fact_ledger_offsets,
    align_inventory_offsets,
    extract_json_schema,
)
from summarization.parser import parse_document, sha256
from summarization.release_gate import apply_patch, decide
from summarization.runtime import Budget, ModelCaller, PROFILE_PATH, PROMPT_PATH, PROMPT_VERSION
from summarization.section_identifier import SectionLabels, identify_sections


def _require_summary_item_fact_ids(schema: dict) -> dict:
    item_def = schema["$defs"]["SummaryItem"]
    required = list(item_def.get("required", []))
    if "fact_ids" not in required:
        required.append("fact_ids")
    item_def["required"] = required
    item_def["properties"]["fact_ids"]["minItems"] = 1
    return schema


def _ledger_summary_schema() -> dict:
    return _require_summary_item_fact_ids(StructuredSummary.model_json_schema())


def _ledger_repair_schema() -> dict:
    return _require_summary_item_fact_ids(SummaryPatch.model_json_schema())


def _alignment_diagnostics(task, batch_id, aligned, unaligned, issues) -> dict:
    """Trace fields for a rejected ledger/inventory: counters and codes, no text."""
    return {"failed_task": task, "failed_batch_id": batch_id,
            "aligned_offset_count": aligned, "unaligned_quote_count": unaligned,
            "ledger_issue_types": sorted({i.issue_type for i in issues})}


class SummarizationService:
    def __init__(self, gateway, config: SummaryConfig | None = None):
        self.gateway = gateway
        self.config = config or SummaryConfig()
        if gateway.config.num_predict != self.config.output_tokens or gateway.config.num_ctx < self.config.context_tokens:
            raise ValueError("SUMMARIZATION_MODEL_CONFIG_MISMATCH")

    def run(self, data: bytes, media_type: str, *, include_sources: bool = True,
            request_id: str | None = None, experiment: str = "C", evaluation_only: bool = False,
            sink=None) -> SummarizationResponse:
        request_id = request_id or f"sum_{uuid4().hex}"
        current_stage, stage_started = "summarization_parse", time.monotonic()

        def begin(stage):
            nonlocal current_stage, stage_started
            current_stage, stage_started = stage, time.monotonic()
            return stage_started

        try:
            return self._run(data, media_type, include_sources=include_sources, request_id=request_id,
                             experiment=experiment, evaluation_only=evaluation_only, sink=sink, begin=begin)
        except SummaryError as exc:
            if sink is not None:
                try:
                    sink({**exc.diagnostics, "stage": current_stage, "request_id": request_id, "status": "error",
                          "error_code": exc.code, "duration_ms": round((time.monotonic() - stage_started) * 1000, 2)})
                except Exception:
                    pass
            raise

    def _run(self, data, media_type, *, include_sources, request_id, experiment, evaluation_only, sink, begin):
        if experiment not in {"A", "B", "C"} or (experiment != "C" and not evaluation_only):
            raise ValueError("A/B are evaluation-only")
        request_id = request_id or f"sum_{uuid4().hex}"
        budget = Budget(self.config)
        caller = ModelCaller(self.gateway, self.config, budget)
        # Stage callbacks receive counters/hashes only, never source or generated text.
        events = []

        def event(stage, started):
            value = {"stage": stage, "request_id": request_id, "duration_ms": round((time.monotonic() - started) * 1000, 2)}
            events.append(value)
            if sink is not None:
                try:
                    sink(value)
                except Exception:
                    pass  # Observability must not alter release behavior.

        started = begin("summarization_parse")
        doc = parse_document(data, media_type, self.config)
        budget.remaining()
        event("summarization_parse", started)
        started = begin("summarization_section")

        def fallback(document: ParsedDocument):
            return caller.call("sections", {"paragraphs": [{"paragraph_id": p.paragraph_id, "text": p.text}
                                                           for p in document.paragraphs]}, SectionLabels)

        doc = identify_sections(doc, fallback)
        section_map = {p.paragraph_id: p.section for p in doc.paragraphs}
        event("summarization_section", started)
        started = begin("summarization_plan")
        plan = plan_context(doc, self.config, fixed_prompt_bytes=caller.planning_overhead())
        event("summarization_plan", started)
        completed_inventories = True
        inventories = []
        ledger_facts = []
        reassigned_item_count = 0
        contradictory_verdict_count = 0
        aligned_offset_count = 0
        unaligned_quote_count = 0
        batch_retry_count = 0
        max_batch_retries = 1 if plan.path == "LONG_PATH" else 0
        retry_reminder = (
            "Lần trước batch này bị lỗi định dạng JSON, trùng mã fact hoặc trích dẫn không nguyên văn. "
            "Mỗi source_refs[].quote chỉ copy-paste nguyên văn 1 câu ngắn hoặc 1 vế câu liền mạch (~40-180 ký tự) "
            "có thật trong sources[].quote (giữ nguyên cả lỗi mất chữ/dấu nếu nguồn có; KHÔNG tự thêm hay sửa số thứ tự 1./2./6./7./8. ở đầu câu, không thêm chủ ngữ, không đổi tên đương sự) và không trùng fact_id."
        )

        def call_batch_with_retry(task: str, batch, raw_model, aligner):
            nonlocal aligned_offset_count, unaligned_quote_count, batch_retry_count
            base_payload = source_payload(batch.sources, section_map)
            schema = extract_json_schema(raw_model)
            failed_pids: list[str] = []
            last_issues = []
            last_exc_diagnostics: dict | None = None
            for attempt in range(max_batch_retries + 1):
                if attempt == 0:
                    payload = base_payload
                else:
                    msg = retry_reminder
                    if failed_pids:
                        msg += f" Đặc biệt tại các đoạn {', '.join(failed_pids)}, chép nguyên văn đúng sources[].quote, không đảo vế câu và không dùng '...'."
                    payload = {**base_payload, "retry_reminder": msg}
                try:
                    raw_result = caller.call(task, payload, raw_model, schema=schema)
                    aligned_obj, align_stats = aligner(raw_result, doc, allowed=batch.sources)
                    aligned_offset_count += align_stats.aligned_offset_count
                    unaligned_quote_count += align_stats.unaligned_quote_count
                    facts_for_check = aligned_obj if isinstance(aligned_obj, FactLedger) else FactLedger(facts=aligned_obj.facts)
                    issues = check_ledger(facts_for_check, doc, batch.sources)
                    if not issues:
                        return aligned_obj
                    last_issues = issues
                    last_exc_diagnostics = None
                    bad_ids = {iss.target_id for iss in issues}
                    failed_pids = list(dict.fromkeys(
                        r.paragraph_id
                        for fact in facts_for_check.facts
                        if fact.fact_id in bad_ids
                        for r in fact.source_refs
                    ))
                except SummaryError as exc:
                    if exc.code != "SUMMARY_GENERATION_FAILED":
                        raise
                    failed_pids = []
                    last_issues = []
                    last_exc_diagnostics = exc.diagnostics or None
                if attempt < max_batch_retries and budget.attempts < self.config.max_llm_calls:
                    batch_retry_count += 1
                    continue
                if last_issues:
                    raise SummaryError("SUMMARY_GENERATION_FAILED", diagnostics=_alignment_diagnostics(
                        task, batch.batch_id, aligned_offset_count, unaligned_quote_count, last_issues))
                raise SummaryError("SUMMARY_GENERATION_FAILED", diagnostics=last_exc_diagnostics)

        started = begin("summarization_generate")
        if experiment == "A":
            summary = caller.call("generate", {"sources": [s.model_dump() for b in plan.batches for s in b.sources]}, StructuredSummary)
            ledger = FactLedger(facts=[])
        else:
            for batch in plan.batches:
                ledger_part = call_batch_with_retry("extract", batch, RawFactLedger, align_fact_ledger_offsets)
                # Re-key per batch instead of deduplicating contradictory assertions.
                for i, fact in enumerate(ledger_part.facts):
                    fact.fact_id = f"{batch.batch_id}_F{i:04}"
                ledger_facts.extend(ledger_part.facts)
            ledger = FactLedger(facts=ledger_facts)
            field_assignments = group_facts_by_field(ledger, doc)
            summary = caller.call("generate", {"ledger": ledger.model_dump(),
                                  "sections": section_map,
                                  "field_assignments": field_assignments,
                                  "protected_sources": [r.model_dump()
                                  for b in plan.batches for r in b.sources
                                  if any(p.paragraph_id == r.paragraph_id and p.protected for p in doc.paragraphs)]},
                                  StructuredSummary, schema=_ledger_summary_schema())
            summary, reassigned_item_count = route_summary_items_by_ledger(summary, ledger, doc)
        event("summarization_generate", started)
        # A/B are returned only to evaluator, not as falsely verified API responses.
        if experiment != "C":
            from summarization.evaluation import EvaluationDraft
            return EvaluationDraft(document_id=doc.document_id, summary=summary,
                                   provenance=self._provenance(doc, caller, budget, plan, events, 0,
                                                               reassigned_item_count=reassigned_item_count,
                                                               contradictory_verdict_count=contradictory_verdict_count,
                                                               aligned_offset_count=aligned_offset_count,
                                                               unaligned_quote_count=unaligned_quote_count,
                                                               batch_retry_count=batch_retry_count))

        started = begin("summarization_verify")
        # Inventory never sees the generated ledger or summary.
        for batch in plan.batches:
            inv = call_batch_with_retry("inventory", batch, RawInventoryResult, align_inventory_offsets)
            for i, fact in enumerate(inv.facts):
                fact.fact_id = f"{batch.batch_id}_I{i:04}"
            completed_inventories &= inv.complete
            inventories.append(inv)
        # An empty inventory for decision-bearing text must not certify completeness.
        decision_inventory = [f for inv in inventories for f in inv.facts if f.assertion_type == "COURT_DECISION"]
        if not decision_inventory:
            completed_inventories = False

        def verify(candidate):
            nonlocal contradictory_verdict_count
            begin("summarization_verify")
            contradictions = 0
            issues = deterministic_qa(candidate, ledger, doc)
            completed = []
            supported = set()
            item_ids = {i.item_id for i in candidate.all_items()}
            for batch, inv in zip(plan.batches, inventories):
                # Supply complete evidence for every claim touching this batch.
                # Partial evidence can never certify a multi-batch claim. Coverage
                # still evaluates this batch's independent inventory against the
                # complete summary, and runtime checks the expanded prompt budget.
                relevant = [item for item in candidate.all_items() if any(
                    r.document_id == s.document_id and r.paragraph_id == s.paragraph_id
                    and r.start < s.end and s.start < r.end
                    for r in item.source_refs for s in batch.sources)]
                relevant_ids = {i.item_id for i in relevant}
                evidence = list(batch.sources)
                for item in relevant:
                    evidence.extend(r for r in item.source_refs if valid_ref(r, doc) and r not in evidence)
                result = caller.call("verify", {"summary": candidate.model_dump(), "inventory": inv.model_dump(),
                                     "support_candidate_ids": [i.item_id for i in relevant],
                                     "sources": [s.model_dump() for s in evidence]}, SemanticVerdict)
                inv_ids = {f.fact_id for f in inv.facts}
                if not set(result.supported_item_ids) <= item_ids or not set(result.covered_fact_ids) <= inv_ids:
                    raise SummaryError("SUMMARY_GENERATION_FAILED")
                unsupported_issue_ids = {
                    p.target_id
                    for p in result.issues
                    if p.issue_type == "CLAIM_UNSUPPORTED" and p.target_id in relevant_ids
                }
                contradictory_ids = set(result.supported_item_ids) & unsupported_issue_ids
                contradictions += len(contradictory_ids)
                # Only claims with valid refs inside this batch and without contradictory verdicts may be supported here.
                for item in candidate.all_items():
                    if (
                        result.complete
                        and item in relevant
                        and item.item_id in result.supported_item_ids
                        and item.item_id not in contradictory_ids
                        and all(valid_ref(r, doc, evidence) for r in item.source_refs)
                    ):
                        supported.add(item.item_id)
                for fact in inv.facts:
                    if (fact.importance in {"CRITICAL", "IMPORTANT"} or fact.assertion_type == "COURT_DECISION") and fact.fact_id not in result.covered_fact_ids:
                        issues.append(issue("CRITICAL_OMISSION", fact.fact_id, "CRITICAL"))
                for problem in result.issues:
                    if problem.target_id not in item_ids | inv_ids | {"document"}:
                        raise SummaryError("SUMMARY_GENERATION_FAILED")
                    # Out-of-batch items have no sources in this batch; ignore cross-batch CLAIM_UNSUPPORTED noise.
                    if problem.issue_type == "CLAIM_UNSUPPORTED" and problem.target_id not in relevant_ids:
                        continue
                    # Safety-critical issue types cannot be downgraded by model output.
                    if problem.issue_type in {"DECISION_MISSING", "CRITICAL_OMISSION", "VERIFICATION_INCOMPLETE"}:
                        problem.severity = "CRITICAL"
                    elif problem.issue_type in {"SOURCE_INVALID", "NUMBER_MISMATCH", "FACT_INVALID", "ID_DUPLICATE", "CLAIM_UNSUPPORTED", "SEMANTIC_ERROR"}:
                        problem.severity = "MAJOR"
                    problem.repairable = problem.issue_type in caller.domain_profile.repairable_issue_types and problem.target_id in item_ids
                    issues.append(problem)
                if result.complete and inv.complete and completed_inventories:
                    completed.append(batch.batch_id)
            contradictory_verdict_count = contradictions
            existing_unsupported = {p.target_id for p in issues if p.issue_type == "CLAIM_UNSUPPORTED"}
            issues.extend(issue("CLAIM_UNSUPPORTED", item_id) for item_id in sorted(item_ids - supported - existing_unsupported))
            # Apply the single profile policy to all issue origins, including
            # deterministic checks and missing-support aggregation.
            for problem in issues:
                problem.repairable = (problem.issue_type in caller.domain_profile.repairable_issue_types
                                      and problem.target_id in item_ids)
            return report(issues, completed, [b.batch_id for b in plan.batches])

        verification = verify(summary)
        event("summarization_verify", started)
        gate = decide(summary, verification, attempts=0, max_attempts=self.config.max_repair_attempts)
        attempts = 0
        if gate.status == "REPAIR_REQUIRED":
            attempts = 1
            started = begin("summarization_repair")
            try:
                patch = caller.call(
                    "repair",
                    {"summary": summary.model_dump(), "repair_targets": gate.repair_targets,
                     "issues": [i.model_dump() for i in verification.issues], "ledger": ledger.model_dump()},
                    SummaryPatch,
                    schema=_ledger_repair_schema() if experiment != "A" else None,
                )
                summary = apply_patch(summary, patch, gate.repair_targets)
            except SummaryError as exc:
                if exc.code != "SUMMARY_GENERATION_FAILED":
                    raise
                # A failed repair never exposes the first draft.
                verification = report([issue("VERIFICATION_INCOMPLETE", "repair", "CRITICAL")], [], [b.batch_id for b in plan.batches])
                gate = decide(summary, verification, attempts=1, max_attempts=1)
            else:
                # Reverification schema/transport failures are technical failures,
                # distinct from a valid verification report rejecting the draft.
                verification = verify(summary)
                gate = decide(summary, verification, attempts=1, max_attempts=self.config.max_repair_attempts)
            event("summarization_repair", started)
        budget.remaining()
        released = gate.status in {"PASS", "PASS_WITH_WARNINGS"}
        event("summarization_gate", time.monotonic())
        sources = []
        if include_sources and released:
            referenced = {r.paragraph_id for item in summary.all_items() for r in item.source_refs}
            sources = [SummarySource(paragraph_id=p.paragraph_id, page=p.page, text=p.text)
                       for p in doc.paragraphs if p.paragraph_id in referenced]
        provenance = self._provenance(
            doc, caller, budget, plan, events, attempts,
            reassigned_item_count=reassigned_item_count,
            contradictory_verdict_count=contradictory_verdict_count,
            aligned_offset_count=aligned_offset_count,
            unaligned_quote_count=unaligned_quote_count,
            batch_retry_count=batch_retry_count,
        )
        event("summarization_response", time.monotonic())
        return SummarizationResponse(request_id=request_id, document_id=doc.document_id,
                                     status=gate.status, summary=summary if released else None,
                                     verification_report=verification, sources=sources,
                                     error_code=None if released else "SUMMARY_QA_FAILED", provenance=provenance)

    def _provenance(self, doc, caller, budget, plan, events, attempts, *,
                    reassigned_item_count: int = 0, contradictory_verdict_count: int = 0,
                    aligned_offset_count: int = 0, unaligned_quote_count: int = 0,
                    batch_retry_count: int = 0):
        return {"document_sha256": doc.document_sha256, "normalized_text_sha256": doc.normalized_text_sha256,
                "parser_version": doc.parser_version, "path": plan.path,
                "planned_batch_ids": [b.batch_id for b in plan.batches], "source_coverage_status": plan.source_coverage_status,
                "logical_calls": budget.logical_calls, "physical_attempts": budget.attempts,
                "reserved_token_upper_bound": budget.reserved_tokens, "calls": budget.calls,
                "repair_attempts": attempts, "reassigned_item_count": reassigned_item_count,
                "contradictory_verdict_count": contradictory_verdict_count,
                "aligned_offset_count": aligned_offset_count,
                "unaligned_quote_count": unaligned_quote_count,
                "batch_retry_count": batch_retry_count, "stages": events,
                "prompt_version": PROMPT_VERSION,
                "prompt_bundle_sha256": sha256(PROMPT_PATH.read_bytes().replace(b"\r\n", b"\n")),
                "profile_sha256": sha256(PROFILE_PATH.read_bytes().replace(b"\r\n", b"\n")),
                "model": self.gateway.config.model, "model_digest": getattr(self.gateway, "model_digest", None),
                "ollama_version": getattr(self.gateway, "ollama_version", None),
                "mock": bool(getattr(self.gateway, "is_mock", False))}


def build_summarization_service(config=None):
    from model_gateway.llm_gateway import QwenGateway
    from model_gateway.summary_cloud import build_summary_cloud_gateway
    from summarization.config import load_config, summary_environment

    env = summary_environment()
    cfg = config or load_config(env=env)
    cloud = build_summary_cloud_gateway(env, cfg)
    if cloud is not None:
        return SummarizationService(cloud, cfg)
    gateway = QwenGateway(env.get("LEGAL_RAG_SUMMARIZATION_MODEL_CONFIG") or None)
    gateway.config = gateway.config.model_copy(update={"num_ctx": cfg.context_tokens, "num_predict": cfg.output_tokens})
    return SummarizationService(gateway, cfg)
