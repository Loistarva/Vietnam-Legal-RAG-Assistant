"""Evaluation-only drafts and metrics from independently reviewed atomic-claim counts."""
from pydantic import Field

from schemas.models import StrictBaseModel, StructuredSummary


class EvaluationDraft(StrictBaseModel):
    document_id: str
    status: str = "UNVERIFIED_EVALUATION_ONLY"
    summary: StructuredSummary
    provenance: dict = Field(default_factory=dict)


def evaluate(records: list[dict], reviews: list[dict], *, experiment="C") -> dict:
    """Reviews are human annotations, never inferred from the model's own verdicts."""
    if experiment not in {"A", "B", "C"}:
        raise ValueError("Unknown experiment")
    if experiment != "C":
        # Baselines have no release Gate. Measure their generated drafts separately,
        # never label them accepted/verified or eligible for production release.
        comparable = [{**r, "response": {**r.get("response", {}), "status": "PASS"}}
                      if r.get("response", {}).get("status") == "UNVERIFIED_EVALUATION_ONLY" else r for r in records]
        metrics = evaluate(comparable, reviews)
        generated = metrics.pop("accepted_documents")
        metrics.pop("acceptance_rate")
        metrics["generated_documents"] = generated
        metrics["generation_rate"] = 100 * generated / len(records) if records else None
        metrics["quality_target_met"] = False
        metrics["evaluation_only"] = True
        metrics["denominator_policy"] = "generated_baseline_outputs; not released/accepted"
        return metrics
    ids = [r["id"] for r in records]
    review_ids = [r["id"] for r in reviews]
    if not ids or len(set(ids)) != len(ids) or len(set(review_ids)) != len(review_ids) or set(ids) != set(review_ids):
        raise ValueError("Review and result IDs must match exactly")
    by_id = {r["id"]: r for r in reviews}
    accepted = [r for r in records if r.get("response", {}).get("status") in {"PASS", "PASS_WITH_WARNINGS"}]
    for r in reviews:
        fields = ("total_claims", "supported_claims", "gold_critical", "omitted_critical", "gold_decisions", "covered_decisions")
        if any(type(r.get(k)) is not int or r[k] < 0 for k in fields):
            raise ValueError("Review counts must be nonnegative integers")
        if any(r[a] > r[b] for a, b in (("supported_claims", "total_claims"), ("omitted_critical", "gold_critical"), ("covered_decisions", "gold_decisions"))):
            raise ValueError("Invalid review numerator")
        if type(r.get("all_decisions_exact")) is not bool:
            raise ValueError("all_decisions_exact must be boolean")
        scores = r.get("expert_scores")
        if not isinstance(scores, list) or len(scores) != 5 or any(type(x) not in (int, float) or not 1 <= x <= 5 for x in scores):
            raise ValueError("Five expert scores in [1,5] required")
    def percent(num, den):
        return 100 * num / den if den else None
    accepted_reviews = [by_id[r["id"]] for r in accepted]
    claims = sum(r["total_claims"] for r in accepted_reviews)
    fa = percent(sum(r["supported_claims"] for r in accepted_reviews), claims)
    macro = [percent(r["supported_claims"], r["total_claims"]) for r in accepted_reviews]
    # Failed documents deliver no facts/decisions: all count as omitted/uncovered.
    accepted_ids = {r["id"] for r in accepted}
    omitted = sum(r["omitted_critical"] if r["id"] in accepted_ids else r["gold_critical"] for r in reviews)
    cfo = percent(omitted, sum(r["gold_critical"] for r in reviews))
    dc = percent(sum(r["covered_decisions"] for r in accepted_reviews), sum(r["gold_decisions"] for r in reviews))
    da = percent(sum(r["all_decisions_exact"] for r in accepted_reviews), len(accepted_reviews))
    expert = []
    for r in accepted_reviews:
        value = sum(s * w for s, w in zip(r["expert_scores"], (.30, .25, .25, .10, .10)))
        expert.append(value if r["all_decisions_exact"] else min(value, 2.0))
    quality = sum(expert) / len(expert) if expert else None
    hard_gate = all(r["all_decisions_exact"] for r in accepted_reviews)
    passed = bool(accepted and fa is not None and fa >= 90 and cfo is not None and cfo < 10
                  and dc == 100 and da == 100 and quality is not None and quality >= 4 and hard_gate)
    return {"total_documents": len(records), "accepted_documents": len(accepted),
            "acceptance_rate": percent(len(accepted), len(records)), "factual_accuracy_micro": fa,
            "factual_accuracy_macro": sum(macro) / len(macro) if macro and all(x is not None for x in macro) else None,
            "critical_omission_all_test": cfo,
            "critical_omission_accepted": percent(sum(r["omitted_critical"] for r in accepted_reviews), sum(r["gold_critical"] for r in accepted_reviews)),
            "decision_coverage_all_test": dc, "decision_accuracy_accepted": da,
            "expert_quality": quality, "quality_target_met": passed,
            "measurement_source": "independent_human_reviews"}
