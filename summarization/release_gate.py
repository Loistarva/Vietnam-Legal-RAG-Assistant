"""Pure release policy; model output never determines whether a response is released."""
from schemas.models import GateDecision, StructuredSummary, SummaryPatch, VerificationReport
from summarization.errors import SummaryError


def decide(summary: StructuredSummary, report: VerificationReport, *, attempts: int, max_attempts: int) -> GateDecision:
    blocking = [i for i in report.issues if i.severity in {"CRITICAL", "MAJOR"}]
    if not report.verification_complete or summary.decision.status != "PRESENT":
        return GateDecision(status="QA_FAILED")
    if not blocking:
        return GateDecision(status="PASS_WITH_WARNINGS" if report.issues else "PASS")
    ids = {i.item_id for i in summary.all_items()}
    if attempts < max_attempts and all(i.repairable and i.target_id in ids for i in blocking):
        return GateDecision(status="REPAIR_REQUIRED", repair_targets=sorted({i.target_id for i in blocking}))
    return GateDecision(status="QA_FAILED")


def apply_patch(summary: StructuredSummary, patch: SummaryPatch, targets: list[str]) -> StructuredSummary:
    replacements = {r.target_id: r.replacement for r in patch.replacements}
    if len(replacements) != len(patch.replacements) or set(replacements) != set(targets):
        raise SummaryError("SUMMARY_GENERATION_FAILED")
    if any(key != value.item_id for key, value in replacements.items()):
        raise SummaryError("SUMMARY_GENERATION_FAILED")
    result = summary.model_copy(deep=True)
    for name in type(result).model_fields:
        field = getattr(result, name)
        field.items = [replacements.get(i.item_id, i) for i in field.items]
    return StructuredSummary.model_validate(result.model_dump())
