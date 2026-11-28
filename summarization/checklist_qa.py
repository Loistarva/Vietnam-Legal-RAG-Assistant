"""Deterministic source checks plus fail-closed semantic/coverage aggregation."""
import re

from schemas.models import (
    FactLedger, ParsedDocument, SourceRef, StructuredSummary, VerificationIssue, VerificationReport,
)

REPAIRABLE = {"NUMBER_MISMATCH", "CLAIM_UNSUPPORTED", "SEMANTIC_ERROR"}


def valid_ref(ref: SourceRef, doc: ParsedDocument, allowed: list[SourceRef] | None = None) -> bool:
    paragraphs = {p.paragraph_id: p for p in doc.paragraphs}
    p = paragraphs.get(ref.paragraph_id)
    if ref.document_id != doc.document_id or p is None or ref.end > len(p.text):
        return False
    if p.text[ref.start:ref.end] != ref.quote:
        return False
    return allowed is None or any(a.paragraph_id == ref.paragraph_id and a.start <= ref.start
                                  and ref.end <= a.end for a in allowed)


def issue(kind: str, target: str, severity: str = "MAJOR") -> VerificationIssue:
    return VerificationIssue(issue_type=kind, severity=severity, target_id=target, repairable=kind in REPAIRABLE)


def check_ledger(ledger: FactLedger, doc: ParsedDocument, allowed=None) -> list[VerificationIssue]:
    issues = []
    ids = [f.fact_id for f in ledger.facts]
    if len(ids) != len(set(ids)):
        issues.append(issue("ID_DUPLICATE", "ledger"))
    for fact in ledger.facts:
        if any(not valid_ref(r, doc, allowed) for r in fact.source_refs):
            issues.append(issue("SOURCE_INVALID", fact.fact_id))
    return issues


def deterministic_qa(summary: StructuredSummary, ledger: FactLedger, doc: ParsedDocument) -> list[VerificationIssue]:
    issues = check_ledger(ledger, doc)
    items = summary.all_items()
    ids = [i.item_id for i in items]
    if len(ids) != len(set(ids)):
        issues.append(issue("ID_DUPLICATE", "summary"))
    facts = {f.fact_id for f in ledger.facts}
    for item in items:
        if any(not valid_ref(r, doc) for r in item.source_refs):
            issues.append(issue("SOURCE_INVALID", item.item_id))
        if not item.fact_ids or any(f not in facts for f in item.fact_ids):
            issues.append(issue("FACT_INVALID", item.item_id))
        # This catches invented numeric spans, not semantic equivalence/attribution.
        # Those remain mandatory independent semantic checks.
        numbers = re.findall(r"\d+(?:[.,/]\d+)*", item.text)
        source = " ".join(r.quote for r in item.source_refs)
        source_numbers = set(re.findall(r"\d+(?:[.,/]\d+)*", source))
        if any(n not in source_numbers for n in numbers):
            issues.append(issue("NUMBER_MISMATCH", item.item_id))
    if summary.decision.status != "PRESENT":
        issues.append(issue("DECISION_MISSING", "decision", "CRITICAL"))
    else:
        decision_paragraphs = {p.paragraph_id for p in doc.paragraphs if p.protected}
        for item in summary.decision.items:
            if not any(r.paragraph_id in decision_paragraphs for r in item.source_refs):
                issues.append(issue("SOURCE_INVALID", item.item_id, "CRITICAL"))
            decision_facts = {f.fact_id for f in ledger.facts if f.assertion_type == "COURT_DECISION"}
            if not any(f in decision_facts for f in item.fact_ids):
                issues.append(issue("FACT_INVALID", item.item_id, "CRITICAL"))
    return issues


def report(issues, completed, expected) -> VerificationReport:
    complete = len(completed) == len(expected) and set(completed) == set(expected)
    if not complete:
        issues = [*issues, issue("VERIFICATION_INCOMPLETE", "document", "CRITICAL")]
    return VerificationReport(verification_complete=complete, issues=issues, verified_batch_ids=completed)
