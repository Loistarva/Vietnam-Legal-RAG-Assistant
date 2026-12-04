"""Deterministic source checks plus fail-closed semantic/coverage aggregation."""
import re
from decimal import Decimal

from schemas.models import (
    FactLedger, ParsedDocument, SourceRef, StructuredSummary, VerificationIssue, VerificationReport,
)

def valid_ref(ref: SourceRef, doc: ParsedDocument, allowed: list[SourceRef] | None = None) -> bool:
    paragraphs = {p.paragraph_id: p for p in doc.paragraphs}
    p = paragraphs.get(ref.paragraph_id)
    if ref.document_id != doc.document_id or p is None or ref.end > len(p.text):
        return False
    if p.text[ref.start:ref.end] != ref.quote:
        return False
    if allowed is None:
        return True
    # A model may cite a sentence-spanning interval. Adjacent planner spans form
    # one allowed interval; a gap or a span from another document never does.
    cursor = ref.start
    for a in sorted(allowed, key=lambda r: (r.start, r.end)):
        if a.document_id != ref.document_id or a.paragraph_id != ref.paragraph_id:
            continue
        if not valid_ref(a, doc) or a.end <= cursor:
            continue
        if a.start > cursor:
            return False
        cursor = max(cursor, a.end)
        if cursor >= ref.end:
            return True
    return False


_NUMBER_JOINERS = frozenset(".,/")


def _continues_token(left: str, right: str) -> bool:
    return (left.isdigit() and right.isdigit()) or (left.isalpha() and right.isalpha())


def cuts_token(text: str, start: int, end: int) -> bool:
    """True when ``text[start:end]`` starts or ends inside a word or number.

    The numeric/citation checks below compare an item with its quotes, so a
    quote holding a prefix of a longer number (``3000000`` of ``30000000``,
    ``Điều 123`` of ``Điều 1234``, ``12/10`` of ``12/10/2024``) must be invalid.
    """
    if start > 0:
        if _continues_token(text[start - 1], text[start]):
            return True
        if text[start].isdigit() and text[start - 1] in _NUMBER_JOINERS and start > 1 and text[start - 2].isdigit():
            return True
    if end < len(text):
        if _continues_token(text[end - 1], text[end]):
            return True
        if (text[end - 1].isdigit() and text[end] in _NUMBER_JOINERS
                and end + 1 < len(text) and text[end + 1].isdigit()):
            return True
    return False


def _whole_token_ref(ref: SourceRef, doc: ParsedDocument, allowed=None) -> bool:
    if not valid_ref(ref, doc, allowed):
        return False
    paragraph = next(p for p in doc.paragraphs if p.paragraph_id == ref.paragraph_id)
    return not cuts_token(paragraph.text, ref.start, ref.end)


def issue(kind: str, target: str, severity: str = "MAJOR") -> VerificationIssue:
    from summarization.config import load_profile
    return VerificationIssue(issue_type=kind, severity=severity, target_id=target,
                             repairable=kind in load_profile().repairable_issue_types)


def check_ledger(ledger: FactLedger, doc: ParsedDocument, allowed=None) -> list[VerificationIssue]:
    issues = []
    ids = [f.fact_id for f in ledger.facts]
    if len(ids) != len(set(ids)):
        issues.append(issue("ID_DUPLICATE", "ledger"))
    for fact in ledger.facts:
        if any(not _whole_token_ref(r, doc, allowed) for r in fact.source_refs):
            issues.append(issue("SOURCE_INVALID", fact.fact_id))
    return issues


def numeric_values(text: str) -> set[str]:
    """Normalize explicit date and money notation, never infer unstated values."""
    def date(match):
        day, month, year = match.groups()
        return f" DATE_{int(year):04}_{int(month):02}_{int(day):02} "

    text = re.sub(r"\b(\d{1,2})(?:/|\s+tháng\s+)(\d{1,2})(?:/|\s+năm\s+)(\d{4})\b", date, text, flags=re.I)
    dates = set(re.findall(r"DATE_\d{4}_\d{2}_\d{2}", text))
    text = re.sub(r"DATE_\d{4}_\d{2}_\d{2}", "", text)
    values = set(dates)
    for match in re.finditer(r"\d+(?:[.,]\d+)*(?:\s*(?:triệu|nghìn|ngàn|tỷ)\b)?", text, re.I):
        raw = match.group().lower()
        number = re.match(r"[\d.,]+", raw).group()
        if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", number):
            number = number.replace(".", "").replace(",", "")
        else:
            number = number.replace(",", ".")
        try:
            factor = next((v for k, v in {"triệu": 10**6, "nghìn": 1000, "ngàn": 1000, "tỷ": 10**9}.items() if k in raw), 1)
            values.add(str((Decimal(number) * factor).normalize()))
        except ArithmeticError:
            values.add(raw)
    return values


def legal_citations(text: str) -> set[tuple[str, str]]:
    return {(kind.lower(), str(int(number))) for kind, number in
            re.findall(r"\b(điều|khoản)\s+(\d+)\b", text, re.I)}


def party_roles(text: str) -> set[tuple[str, str]]:
    # Deliberately narrow: explicit role + titled party names ending at a verb
    # or punctuation. Ambiguous prose is left to mandatory semantic verification.
    return {(role.casefold(), name.casefold().strip()) for role, name in re.findall(
        r"\b(nguyên đơn|bị đơn)\s+((?:Ông|Bà)\s+[^,.;\n]+?)(?=\s+(?:yêu cầu|đề nghị|trình bày|phải|được|là)\b|[,.;\n]|$)", text, re.I)}


def deterministic_qa(summary: StructuredSummary, ledger: FactLedger, doc: ParsedDocument) -> list[VerificationIssue]:
    issues = check_ledger(ledger, doc)
    items = summary.all_items()
    ids = [i.item_id for i in items]
    if len(ids) != len(set(ids)):
        issues.append(issue("ID_DUPLICATE", "summary"))
    facts = {f.fact_id for f in ledger.facts}
    for item in items:
        if any(not _whole_token_ref(r, doc) for r in item.source_refs):
            issues.append(issue("SOURCE_INVALID", item.item_id))
        if not item.fact_ids or any(f not in facts for f in item.fact_ids):
            issues.append(issue("FACT_INVALID", item.item_id))
        # This catches invented numeric spans, not semantic equivalence/attribution.
        # Those remain mandatory independent semantic checks.
        source = " ".join(r.quote for r in item.source_refs)
        if not numeric_values(item.text) <= numeric_values(source):
            issues.append(issue("NUMBER_MISMATCH", item.item_id))
        if not legal_citations(item.text) <= legal_citations(source):
            issues.append(issue("SEMANTIC_ERROR", item.item_id))
        if not party_roles(item.text) <= party_roles(source):
            issues.append(issue("SEMANTIC_ERROR", item.item_id))
    decision_facts = {f.fact_id for f in ledger.facts if f.assertion_type == "COURT_DECISION"}
    for field_name in ("facts", "legal_issues", "arguments", "court_reasoning"):
        for item in getattr(summary, field_name).items:
            if any(f in decision_facts for f in item.fact_ids):
                issues.append(issue("SEMANTIC_ERROR", item.item_id))
    if summary.decision.status != "PRESENT":
        issues.append(issue("DECISION_MISSING", "decision", "CRITICAL"))
    else:
        decision_paragraphs = {p.paragraph_id for p in doc.paragraphs if p.protected}
        for item in summary.decision.items:
            if not any(r.paragraph_id in decision_paragraphs for r in item.source_refs):
                issues.append(issue("SOURCE_INVALID", item.item_id, "CRITICAL"))
            if not any(f in decision_facts for f in item.fact_ids):
                issues.append(issue("FACT_INVALID", item.item_id, "CRITICAL"))
    return issues


def report(issues, completed, expected) -> VerificationReport:
    complete = len(completed) == len(expected) and set(completed) == set(expected)
    if not complete:
        issues = [*issues, issue("VERIFICATION_INCOMPLETE", "document", "CRITICAL")]
    return VerificationReport(verification_complete=complete, issues=issues, verified_batch_ids=completed)
