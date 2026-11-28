"""Request-scoped summary orchestration, no retrieval dependency and no disk uploads."""
import time
from uuid import uuid4

from schemas.models import (
    FactLedger, InventoryResult, ParsedDocument, SemanticVerdict, StructuredSummary, SummaryPatch,
    SummarizationResponse, SummarySource,
)
from summarization.checklist_qa import REPAIRABLE, check_ledger, deterministic_qa, issue, report, valid_ref
from summarization.config import SummaryConfig
from summarization.context_planner import plan_context
from summarization.errors import SummaryError
from summarization.parser import parse_document, sha256
from summarization.release_gate import apply_patch, decide
from summarization.runtime import Budget, ModelCaller, PROFILE_PATH, PROMPT_PATH
from summarization.section_identifier import SectionLabels, identify_sections


class SummarizationService:
    def __init__(self, gateway, config: SummaryConfig | None = None):
        self.gateway = gateway
        self.config = config or SummaryConfig()

    def run(self, data: bytes, media_type: str, *, include_sources: bool = True,
            request_id: str | None = None, experiment: str = "C", evaluation_only: bool = False,
            sink=None) -> SummarizationResponse:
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

        started = time.monotonic()
        doc = parse_document(data, media_type, self.config)
        budget.remaining()
        event("summarization_parse", started)
        started = time.monotonic()

        def fallback(document: ParsedDocument):
            return caller.call("sections", {"paragraphs": [{"paragraph_id": p.paragraph_id, "text": p.text}
                                                           for p in document.paragraphs]}, SectionLabels)

        doc = identify_sections(doc, fallback)
        section_map = {p.paragraph_id: p.section for p in doc.paragraphs}
        event("summarization_section", started)
        started = time.monotonic()
        plan = plan_context(doc, self.config)
        event("summarization_plan", started)
        completed_inventories = True
        inventories = []
        ledger_facts = []
        started = time.monotonic()
        if experiment == "A":
            summary = caller.call("generate", {"sources": [s.model_dump() for b in plan.batches for s in b.sources]}, StructuredSummary)
            ledger = FactLedger(facts=[])
        else:
            for batch in plan.batches:
                payload = {"sources": [r.model_dump() for r in batch.sources],
                           "sections": {r.paragraph_id: section_map[r.paragraph_id] for r in batch.sources}}
                ledger_part = caller.call("extract", payload, FactLedger)
                if check_ledger(ledger_part, doc, batch.sources):
                    raise SummaryError("SUMMARY_GENERATION_FAILED")
                # Re-key per batch instead of deduplicating contradictory assertions.
                for i, fact in enumerate(ledger_part.facts):
                    fact.fact_id = f"{batch.batch_id}_F{i:04}"
                ledger_facts.extend(ledger_part.facts)
            ledger = FactLedger(facts=ledger_facts)
            summary = caller.call("generate", {"ledger": ledger.model_dump(), "protected_sources": [r.model_dump()
                                  for b in plan.batches for r in b.sources
                                  if any(p.paragraph_id == r.paragraph_id and p.protected for p in doc.paragraphs)]}, StructuredSummary)
        event("summarization_generate", started)
        # A/B are returned only to evaluator, not as falsely verified API responses.
        if experiment != "C":
            from summarization.evaluation import EvaluationDraft
            return EvaluationDraft(document_id=doc.document_id, summary=summary,
                                   provenance=self._provenance(doc, caller, budget, plan, events, 0))

        started = time.monotonic()
        # Inventory never sees the generated ledger or summary.
        for batch in plan.batches:
            inv = caller.call("inventory", {"sources": [s.model_dump() for s in batch.sources],
                              "sections": {r.paragraph_id: section_map[r.paragraph_id] for r in batch.sources}}, InventoryResult)
            if check_ledger(FactLedger(facts=inv.facts), doc, batch.sources):
                raise SummaryError("SUMMARY_GENERATION_FAILED")
            for i, fact in enumerate(inv.facts):
                fact.fact_id = f"{batch.batch_id}_I{i:04}"
            completed_inventories &= inv.complete
            inventories.append(inv)
        # An empty inventory for decision-bearing text must not certify completeness.
        decision_inventory = [f for inv in inventories for f in inv.facts if f.assertion_type == "COURT_DECISION"]
        if not decision_inventory:
            completed_inventories = False

        def verify(candidate):
            issues = deterministic_qa(candidate, ledger, doc)
            completed = []
            supported = set()
            item_ids = {i.item_id for i in candidate.all_items()}
            for batch, inv in zip(plan.batches, inventories):
                result = caller.call("verify", {"summary": candidate.model_dump(), "inventory": inv.model_dump(),
                                     "sources": [s.model_dump() for s in batch.sources]}, SemanticVerdict)
                inv_ids = {f.fact_id for f in inv.facts}
                if not set(result.supported_item_ids) <= item_ids or not set(result.covered_fact_ids) <= inv_ids:
                    raise SummaryError("SUMMARY_GENERATION_FAILED")
                # Only claims with valid refs inside this batch may be supported here.
                for item in candidate.all_items():
                    if item.item_id in result.supported_item_ids and all(valid_ref(r, doc, batch.sources) for r in item.source_refs):
                        supported.add(item.item_id)
                for fact in inv.facts:
                    if (fact.importance in {"CRITICAL", "IMPORTANT"} or fact.assertion_type == "COURT_DECISION") and fact.fact_id not in result.covered_fact_ids:
                        issues.append(issue("CRITICAL_OMISSION", fact.fact_id, "CRITICAL"))
                for problem in result.issues:
                    if problem.target_id not in item_ids | inv_ids | {"document"}:
                        raise SummaryError("SUMMARY_GENERATION_FAILED")
                    # Safety-critical issue types cannot be downgraded by model output.
                    if problem.issue_type in {"DECISION_MISSING", "CRITICAL_OMISSION", "VERIFICATION_INCOMPLETE"}:
                        problem.severity = "CRITICAL"
                    elif problem.issue_type in {"SOURCE_INVALID", "NUMBER_MISMATCH", "FACT_INVALID", "ID_DUPLICATE", "CLAIM_UNSUPPORTED", "SEMANTIC_ERROR"}:
                        problem.severity = "MAJOR"
                    problem.repairable = problem.issue_type in REPAIRABLE and problem.target_id in item_ids
                    issues.append(problem)
                if result.complete and inv.complete and completed_inventories:
                    completed.append(batch.batch_id)
            issues.extend(issue("CLAIM_UNSUPPORTED", item_id) for item_id in sorted(item_ids - supported))
            return report(issues, completed, [b.batch_id for b in plan.batches])

        verification = verify(summary)
        event("summarization_verify", started)
        gate = decide(summary, verification, attempts=0, max_attempts=self.config.max_repair_attempts)
        attempts = 0
        if gate.status == "REPAIR_REQUIRED":
            attempts = 1
            started = time.monotonic()
            try:
                patch = caller.call("repair", {"summary": summary.model_dump(), "repair_targets": gate.repair_targets,
                                    "issues": [i.model_dump() for i in verification.issues], "ledger": ledger.model_dump()}, SummaryPatch)
                summary = apply_patch(summary, patch, gate.repair_targets)
                verification = verify(summary)
                gate = decide(summary, verification, attempts=1, max_attempts=self.config.max_repair_attempts)
            except SummaryError:
                # A failed repair never exposes the first draft.
                verification = report([issue("VERIFICATION_INCOMPLETE", "repair", "CRITICAL")], [], [b.batch_id for b in plan.batches])
                gate = decide(summary, verification, attempts=1, max_attempts=1)
            event("summarization_repair", started)
        budget.remaining()
        released = gate.status in {"PASS", "PASS_WITH_WARNINGS"}
        event("summarization_gate", time.monotonic())
        sources = []
        if include_sources and released:
            referenced = {r.paragraph_id for item in summary.all_items() for r in item.source_refs}
            sources = [SummarySource(paragraph_id=p.paragraph_id, page=p.page, text=p.text)
                       for p in doc.paragraphs if p.paragraph_id in referenced]
        provenance = self._provenance(doc, caller, budget, plan, events, attempts)
        event("summarization_response", time.monotonic())
        return SummarizationResponse(request_id=request_id, document_id=doc.document_id,
                                     status=gate.status, summary=summary if released else None,
                                     verification_report=verification, sources=sources,
                                     error_code=None if released else "SUMMARY_QA_FAILED", provenance=provenance)

    def _provenance(self, doc, caller, budget, plan, events, attempts):
        return {"document_sha256": doc.document_sha256, "normalized_text_sha256": doc.normalized_text_sha256,
                "parser_version": doc.parser_version, "path": plan.path,
                "planned_batch_ids": [b.batch_id for b in plan.batches], "source_coverage_status": plan.source_coverage_status,
                "logical_calls": budget.logical_calls, "physical_attempts": budget.attempts,
                "reserved_token_upper_bound": budget.reserved_tokens, "calls": budget.calls,
                "repair_attempts": attempts, "stages": events,
                "prompt_bundle_sha256": sha256(PROMPT_PATH.read_bytes().replace(b"\r\n", b"\n")),
                "profile_sha256": sha256(PROFILE_PATH.read_bytes().replace(b"\r\n", b"\n")),
                "model": self.gateway.config.model, "model_digest": getattr(self.gateway, "model_digest", None),
                "ollama_version": getattr(self.gateway, "ollama_version", None),
                "mock": bool(getattr(self.gateway, "is_mock", False))}


def build_summarization_service(config=None):
    import os
    from model_gateway.llm_gateway import QwenGateway
    from summarization.config import load_config

    cfg = config or load_config()
    gateway = QwenGateway(os.getenv("LEGAL_RAG_SUMMARIZATION_MODEL_CONFIG") or None)
    gateway.config = gateway.config.model_copy(update={"num_ctx": cfg.context_tokens, "num_predict": cfg.output_tokens})
    return SummarizationService(gateway, cfg)
