"""Deterministic quote-to-offset alignment for LLM fact extraction and inventory."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import Field

from schemas.models import FactLedger, InventoryResult, JudgmentFact, ParsedDocument, SourceRef, SummaryBase
from summarization.checklist_qa import cuts_token, valid_ref

_CURLY_TRANSLATION = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})
_PUNCT_NO_PRE_SPACE = frozenset(",.;:?!")


class RawSourceRef(SummaryBase):
    """Internal extractor reference allowing optional offsets computed post-hoc by Python."""

    document_id: str = Field(min_length=1)
    paragraph_id: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)


class RawJudgmentFact(SummaryBase):
    """Internal extractor fact using ``RawSourceRef`` prior to canonical alignment."""

    fact_id: str = Field(pattern=r"^[A-Za-z0-9_:-]{1,80}$")
    text: str = Field(min_length=1)
    assertion_type: Literal["PLAINTIFF_STATEMENT", "DEFENDANT_STATEMENT", "COURT_FINDING", "COURT_DECISION"]
    importance: Literal["CRITICAL", "IMPORTANT", "SUPPORTING"]
    source_refs: list[RawSourceRef] = Field(min_length=1)


class RawFactLedger(SummaryBase):
    facts: list[RawJudgmentFact]


class RawInventoryResult(SummaryBase):
    complete: bool
    facts: list[RawJudgmentFact]


def extract_json_schema(model: type[RawFactLedger] | type[RawInventoryResult]) -> dict[str, Any]:
    """Return extractor JSON schema without numeric ``start``/``end`` fields for LLM grammar."""
    schema = model.model_json_schema()
    ref_def = schema.get("$defs", {}).get("RawSourceRef")
    if isinstance(ref_def, dict):
        props = dict(ref_def.get("properties", {}))
        props.pop("start", None)
        props.pop("end", None)
        ref_def["properties"] = props
        ref_def["required"] = [name for name in ref_def.get("required", []) if name not in {"start", "end"}]
    return schema


@dataclass(frozen=True)
class AlignmentStats:
    aligned_offset_count: int = 0
    unaligned_quote_count: int = 0


def _find_all_exact(haystack: str, needle: str) -> list[int]:
    if not needle:
        return []
    starts: list[int] = []
    pos = 0
    while True:
        idx = haystack.find(needle, pos)
        if idx == -1:
            break
        starts.append(idx)
        pos = idx + 1
    return starts


def _normalize_whitespace_with_map(text: str) -> tuple[str, list[int]]:
    """Collapse whitespace runs into single spaces while keeping ``norm_idx -> raw_idx``."""
    chars: list[str] = []
    idx_map: list[int] = []
    in_space = False
    for raw_idx, ch in enumerate(text):
        if ch.isspace():
            if chars and not in_space:
                chars.append(" ")
                idx_map.append(raw_idx)
                in_space = True
        else:
            chars.append(ch)
            idx_map.append(raw_idx)
            in_space = False
    if chars and chars[-1] == " ":
        chars.pop()
        idx_map.pop()
    return "".join(chars), idx_map


def _normalize_light_punct_with_map(text: str) -> tuple[str, list[int]]:
    """Collapse whitespace, unify curly quotes, and drop space before sentence punctuation."""
    ws_norm, ws_map = _normalize_whitespace_with_map(text)
    chars: list[str] = []
    idx_map: list[int] = []
    translated = ws_norm.translate(_CURLY_TRANSLATION)
    for idx, ch in enumerate(translated):
        if ch == " " and idx + 1 < len(translated) and translated[idx + 1] in _PUNCT_NO_PRE_SPACE:
            continue
        chars.append(ch)
        idx_map.append(ws_map[idx])
    return "".join(chars), idx_map


def _pick_span(
    spans: list[tuple[int, int]],
    paragraph_id: str,
    hint_start: int | None,
    used_spans: set[tuple[str, int, int]] | None,
) -> tuple[int, int]:
    if hint_start is not None:
        return min(spans, key=lambda span: (abs(span[0] - hint_start), span[0], span[1]))
    if used_spans is not None:
        for span in spans:
            if (paragraph_id, span[0], span[1]) not in used_spans:
                return span
    return spans[0]


def _valid_candidate_spans(
    raw_spans: Sequence[tuple[int, int]],
    para_text: str,
    doc: ParsedDocument,
    paragraph_id: str,
    allowed: Sequence[SourceRef] | None,
) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for start, end in raw_spans:
        if 0 <= start < end <= len(para_text) and not cuts_token(para_text, start, end):
            cand = SourceRef(
                document_id=doc.document_id,
                paragraph_id=paragraph_id,
                start=start,
                end=end,
                quote=para_text[start:end],
            )
            if valid_ref(cand, doc, list(allowed) if allowed is not None else None):
                out.append((start, end))
    return out


def align_source_ref(
    ref: RawSourceRef,
    doc: ParsedDocument,
    *,
    allowed: Sequence[SourceRef] | None = None,
    used_spans: set[tuple[str, int, int]] | None = None,
) -> tuple[SourceRef, bool, bool]:
    """Align ``RawSourceRef`` deterministically onto ``doc`` returning ``(canonical, aligned, unaligned)``."""
    paragraphs = {p.paragraph_id: p for p in doc.paragraphs}
    paragraph = paragraphs.get(ref.paragraph_id)
    allowed_list = list(allowed) if allowed is not None else None

    def _fail_closed() -> SourceRef:
        start = ref.start if ref.start is not None else 0
        end = ref.end if (ref.end is not None and ref.end > start) else start + max(1, len(ref.quote))
        return SourceRef(
            document_id=ref.document_id,
            paragraph_id=ref.paragraph_id,
            start=start,
            end=end,
            quote=ref.quote,
        )

    if ref.document_id != doc.document_id or paragraph is None:
        return _fail_closed(), False, True

    para_text = paragraph.text
    # Fast-path: caller already provided valid canonical offsets matching quote.
    if (
        ref.start is not None
        and ref.end is not None
        and 0 <= ref.start < ref.end <= len(para_text)
        and para_text[ref.start : ref.end] == ref.quote
        and not cuts_token(para_text, ref.start, ref.end)
    ):
        exact = SourceRef(
            document_id=doc.document_id,
            paragraph_id=ref.paragraph_id,
            start=ref.start,
            end=ref.end,
            quote=ref.quote,
        )
        if valid_ref(exact, doc, allowed_list):
            if used_spans is not None:
                used_spans.add((ref.paragraph_id, ref.start, ref.end))
            return exact, False, False

    # Tier 1: Exact substring match inside paragraph (and allowed batch spans).
    exact_spans = [(s, s + len(ref.quote)) for s in _find_all_exact(para_text, ref.quote)]
    valid_exact = _valid_candidate_spans(exact_spans, para_text, doc, ref.paragraph_id, allowed)
    if valid_exact:
        start, end = _pick_span(valid_exact, ref.paragraph_id, ref.start, used_spans)
        if used_spans is not None:
            used_spans.add((ref.paragraph_id, start, end))
        return (
            SourceRef(
                document_id=doc.document_id,
                paragraph_id=ref.paragraph_id,
                start=start,
                end=end,
                quote=para_text[start:end],
            ),
            True,
            False,
        )

    # Tier 2a: Collapsed whitespace / newline normalization with raw index mapping.
    norm_para, norm_to_raw = _normalize_whitespace_with_map(para_text)
    norm_quote, _ = _normalize_whitespace_with_map(ref.quote)
    if norm_quote:
        ws_spans = [
            (norm_to_raw[s], norm_to_raw[s + len(norm_quote) - 1] + 1)
            for s in _find_all_exact(norm_para, norm_quote)
        ]
        valid_ws = _valid_candidate_spans(ws_spans, para_text, doc, ref.paragraph_id, allowed)
        if valid_ws:
            start, end = _pick_span(valid_ws, ref.paragraph_id, ref.start, used_spans)
            if used_spans is not None:
                used_spans.add((ref.paragraph_id, start, end))
            return (
                SourceRef(
                    document_id=doc.document_id,
                    paragraph_id=ref.paragraph_id,
                    start=start,
                    end=end,
                    quote=para_text[start:end],
                ),
                True,
                False,
            )

    # Tier 2b: Light punctuation / curly quote normalization with raw index mapping.
    punct_para, punct_to_raw = _normalize_light_punct_with_map(para_text)
    punct_quote, _ = _normalize_light_punct_with_map(ref.quote)
    punct_candidates = [punct_quote] if punct_quote else []
    trimmed_quote = punct_quote.rstrip(".,;:")
    if trimmed_quote and trimmed_quote != punct_quote and len(trimmed_quote) >= 8:
        punct_candidates.append(trimmed_quote)
    for needle in punct_candidates:
        p_spans = [
            (punct_to_raw[s], punct_to_raw[s + len(needle) - 1] + 1)
            for s in _find_all_exact(punct_para, needle)
        ]
        valid_punct = _valid_candidate_spans(p_spans, para_text, doc, ref.paragraph_id, allowed)
        if valid_punct:
            start, end = _pick_span(valid_punct, ref.paragraph_id, ref.start, used_spans)
            if used_spans is not None:
                used_spans.add((ref.paragraph_id, start, end))
            return (
                SourceRef(
                    document_id=doc.document_id,
                    paragraph_id=ref.paragraph_id,
                    start=start,
                    end=end,
                    quote=para_text[start:end],
                ),
                True,
                False,
            )

    return _fail_closed(), False, True


def _align_facts(
    facts: Sequence[RawJudgmentFact],
    doc: ParsedDocument,
    *,
    allowed: Sequence[SourceRef] | None = None,
) -> tuple[list[JudgmentFact], AlignmentStats]:
    used_spans: set[tuple[str, int, int]] = set()
    aligned_facts: list[JudgmentFact] = []
    aligned_count = 0
    unaligned_count = 0
    for fact in facts:
        refs: list[SourceRef] = []
        for raw_ref in fact.source_refs:
            canonical_ref, aligned, unaligned = align_source_ref(
                raw_ref,
                doc,
                allowed=allowed,
                used_spans=used_spans,
            )
            refs.append(canonical_ref)
            if aligned:
                aligned_count += 1
            if unaligned:
                unaligned_count += 1
        aligned_facts.append(
            JudgmentFact(
                fact_id=fact.fact_id,
                text=fact.text,
                assertion_type=fact.assertion_type,
                importance=fact.importance,
                source_refs=refs,
            )
        )
    return aligned_facts, AlignmentStats(
        aligned_offset_count=aligned_count,
        unaligned_quote_count=unaligned_count,
    )


def align_fact_ledger_offsets(
    raw_ledger: RawFactLedger,
    doc: ParsedDocument,
    *,
    allowed: Sequence[SourceRef] | None = None,
) -> tuple[FactLedger, AlignmentStats]:
    facts, stats = _align_facts(raw_ledger.facts, doc, allowed=allowed)
    return FactLedger(facts=facts), stats


def align_inventory_offsets(
    raw_inventory: RawInventoryResult,
    doc: ParsedDocument,
    *,
    allowed: Sequence[SourceRef] | None = None,
) -> tuple[InventoryResult, AlignmentStats]:
    facts, stats = _align_facts(raw_inventory.facts, doc, allowed=allowed)
    return InventoryResult(complete=raw_inventory.complete, facts=facts), stats


__all__ = [
    "AlignmentStats",
    "RawFactLedger",
    "RawInventoryResult",
    "RawJudgmentFact",
    "RawSourceRef",
    "align_fact_ledger_offsets",
    "align_inventory_offsets",
    "align_source_ref",
    "extract_json_schema",
]
