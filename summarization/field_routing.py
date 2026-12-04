"""Deterministic field routing for structured judgment summaries based on FactLedger assertions."""
from schemas.models import FactLedger, JudgmentFact, ParsedDocument, StructuredSummary, SummaryField, SummaryItem
from summarization.checklist_qa import valid_ref


def classify_fact_field(fact: JudgmentFact, section_map: dict[str, str], protected_paragraphs: set[str]) -> str:
    """Map a FactLedger entry to its canonical StructuredSummary field."""
    if fact.assertion_type == "COURT_DECISION" and any(
        r.paragraph_id in protected_paragraphs for r in fact.source_refs
    ):
        return "decision"
    if fact.assertion_type in {"PLAINTIFF_STATEMENT", "DEFENDANT_STATEMENT"}:
        return "arguments"
    if fact.assertion_type == "COURT_FINDING" and any(
        section_map.get(r.paragraph_id) == "COURT_REASONING" for r in fact.source_refs
    ):
        return "court_reasoning"
    return "facts"


def group_facts_by_field(ledger: FactLedger, doc: ParsedDocument) -> dict[str, list[str]]:
    """Group FactLedger fact IDs into canonical StructuredSummary buckets for generation."""
    section_map = {p.paragraph_id: p.section for p in doc.paragraphs}
    protected_paragraphs = {p.paragraph_id for p in doc.paragraphs if p.protected}
    assignments: dict[str, list[str]] = {
        "facts": [],
        "legal_issues": [],
        "arguments": [],
        "court_reasoning": [],
        "decision": [],
    }
    for fact in ledger.facts:
        assignments[classify_fact_field(fact, section_map, protected_paragraphs)].append(fact.fact_id)
    return assignments


def _item_signature(item: SummaryItem) -> tuple:
    return (
        item.item_id,
        item.text,
        tuple(item.fact_ids),
        tuple((r.document_id, r.paragraph_id, r.start, r.end, r.quote) for r in item.source_refs),
    )


def route_summary_items_by_ledger(
    summary: StructuredSummary,
    ledger: FactLedger,
    doc: ParsedDocument,
) -> tuple[StructuredSummary, int]:
    """Deterministically route misplaced summary items to canonical fields without altering item content."""
    if not ledger.facts:
        return summary, 0

    fact_by_id = {f.fact_id: f for f in ledger.facts}
    section_map = {p.paragraph_id: p.section for p in doc.paragraphs}
    protected_paragraphs = {p.paragraph_id for p in doc.paragraphs if p.protected}
    placements: list[tuple[str, str, SummaryItem]] = []

    for current_field in StructuredSummary.model_fields:
        for item in getattr(summary, current_field).items:
            matched_facts = [fact_by_id[fid] for fid in item.fact_ids if fid in fact_by_id]
            # Preserve defects (unknown/missing fact_ids, invalid refs, or items already in decision) for QA.
            if (
                not matched_facts
                or len(matched_facts) != len(item.fact_ids)
                or any(not valid_ref(r, doc) for r in item.source_refs)
                or current_field == "decision"
            ):
                target = current_field
            else:
                fact_targets = [classify_fact_field(f, section_map, protected_paragraphs) for f in matched_facts]
                if "decision" in fact_targets and any(
                    r.paragraph_id in protected_paragraphs for r in item.source_refs
                ):
                    target = "decision"
                elif current_field == "legal_issues":
                    target = "legal_issues"
                elif len(set(fact_targets)) == 1 and fact_targets[0] in {"facts", "arguments", "court_reasoning"}:
                    target = fact_targets[0]
                else:
                    target = current_field
            placements.append((current_field, target, item))

    buckets: dict[str, list[SummaryItem]] = {name: [] for name in StructuredSummary.model_fields}
    seen_sources: dict[tuple[str, tuple], set[str]] = {}
    suppressed_echoes: set[tuple[str, str, tuple]] = set()
    reassigned = 0

    # Pass 1: keep all non-moved items intact (intra-field duplicates remain caught by ID_DUPLICATE).
    for current_field, target, item in placements:
        if target == current_field:
            buckets[target].append(item)
            seen_sources.setdefault((target, _item_signature(item)), set()).add(current_field)

    # Pass 2: route moved items, suppressing at most one exact cross-field echo per origin field.
    for current_field, target, item in placements:
        if target != current_field:
            reassigned += 1
            sig = _item_signature(item)
            echo_key = (current_field, target, sig)
            sources = seen_sources.setdefault((target, sig), set())
            if any(src != current_field for src in sources) and echo_key not in suppressed_echoes:
                suppressed_echoes.add(echo_key)
                continue
            buckets[target].append(item)
            sources.add(current_field)

    rebuilt = {}
    for name in StructuredSummary.model_fields:
        original_field = getattr(summary, name)
        if buckets[name]:
            rebuilt[name] = SummaryField(status="PRESENT", items=buckets[name])
        elif original_field.items:
            rebuilt[name] = SummaryField(status="UNRESOLVED" if name == "decision" else "NOT_STATED", items=[])
        else:
            rebuilt[name] = original_field

    return StructuredSummary.model_validate(rebuilt), reassigned
