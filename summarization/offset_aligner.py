"""Deterministic quote-to-offset alignment for LLM fact extraction and inventory."""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
import difflib
import re
from typing import Any, Literal

from pydantic import Field

from schemas.models import FactLedger, InventoryResult, JudgmentFact, ParsedDocument, SourceRef, SummaryBase
from summarization.checklist_qa import cuts_token, valid_ref

_CURLY_TRANSLATION = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})
_PUNCT_NO_PRE_SPACE = frozenset(",.;:?!")
_LEADING_LIST_PREFIX_RE = re.compile(r"^\s*(?:(?:\d{1,3}|[a-zA-ZđĐ])[\.\)\-:]|[-+•*])\s+")


def _strip_leading_list_prefix(quote: str) -> str | None:
    """Strip a single leading list/numbering prefix at index 0 when enough body text remains."""
    stripped = _LEADING_LIST_PREFIX_RE.sub("", quote, count=1)
    if stripped != quote and len(stripped) >= 8:
        return stripped
    return None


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


_VIET_TONE_PLACEMENT_PAIRS = (
    ("oà", "òa"),
    ("oá", "óa"),
    ("oả", "ỏa"),
    ("oã", "õa"),
    ("oạ", "ọa"),
    ("uỳ", "ùy"),
    ("uý", "úy"),
    ("uỷ", "ủy"),
    ("uỹ", "ũy"),
    ("uỵ", "ụy"),
)


def _normalize_case_punct_with_map(text: str) -> tuple[str, list[int]]:
    """Fold case and old/new Vietnamese tone placement while keeping ``norm_idx -> raw_idx``."""
    punct_norm, punct_map = _normalize_light_punct_with_map(text)
    chars: list[str] = []
    idx_map: list[int] = []
    for raw_idx, ch in zip(punct_map, punct_norm):
        for folded in ch.casefold():
            chars.append(folded)
            idx_map.append(raw_idx)
    normalized = "".join(chars)
    for old_pair, new_pair in _VIET_TONE_PLACEMENT_PAIRS:
        if old_pair in normalized:
            normalized = normalized.replace(old_pair, new_pair)
    return normalized, idx_map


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


def _align_single_paragraph_quote(
    quote_text: str,
    para_text: str,
    doc: ParsedDocument,
    paragraph_id: str,
    hint_start: int | None,
    allowed: Sequence[SourceRef] | None,
    used_spans: set[tuple[str, int, int]] | None,
) -> tuple[int, int] | None:
    """Run Tier 1 -> 2a -> 2b -> 2c single-paragraph matching for ``quote_text``."""
    # Tier 1: Exact substring match inside paragraph (and allowed batch spans).
    exact_spans = [(s, s + len(quote_text)) for s in _find_all_exact(para_text, quote_text)]
    valid_exact = _valid_candidate_spans(exact_spans, para_text, doc, paragraph_id, allowed)
    if valid_exact:
        return _pick_span(valid_exact, paragraph_id, hint_start, used_spans)

    # Tier 2a: Collapsed whitespace / newline normalization with raw index mapping.
    norm_para, norm_to_raw = _normalize_whitespace_with_map(para_text)
    norm_quote, _ = _normalize_whitespace_with_map(quote_text)
    if norm_quote:
        ws_spans = [
            (norm_to_raw[s], norm_to_raw[s + len(norm_quote) - 1] + 1)
            for s in _find_all_exact(norm_para, norm_quote)
        ]
        valid_ws = _valid_candidate_spans(ws_spans, para_text, doc, paragraph_id, allowed)
        if valid_ws:
            return _pick_span(valid_ws, paragraph_id, hint_start, used_spans)

    # Tier 2b: Light punctuation / curly quote normalization with raw index mapping.
    punct_para, punct_to_raw = _normalize_light_punct_with_map(para_text)
    punct_quote, _ = _normalize_light_punct_with_map(quote_text)
    punct_candidates = [punct_quote] if punct_quote else []
    trimmed_quote = punct_quote.rstrip(".,;:")
    if trimmed_quote and trimmed_quote != punct_quote and len(trimmed_quote) >= 8:
        punct_candidates.append(trimmed_quote)
    for needle in punct_candidates:
        p_spans = [
            (punct_to_raw[s], punct_to_raw[s + len(needle) - 1] + 1)
            for s in _find_all_exact(punct_para, needle)
        ]
        valid_punct = _valid_candidate_spans(p_spans, para_text, doc, paragraph_id, allowed)
        if valid_punct:
            return _pick_span(valid_punct, paragraph_id, hint_start, used_spans)

    # Tier 2c: Case-insensitive normalized punct match (e.g., capitalized first word after clause trim).
    case_para, case_to_raw = _normalize_case_punct_with_map(para_text)
    case_quote, _ = _normalize_case_punct_with_map(quote_text)
    case_candidates = [case_quote] if case_quote else []
    trimmed_case_quote = case_quote.rstrip(".,;:")
    if trimmed_case_quote and trimmed_case_quote != case_quote and len(trimmed_case_quote) >= 8:
        case_candidates.append(trimmed_case_quote)
    for needle in case_candidates:
        c_spans = [
            (case_to_raw[s], case_to_raw[s + len(needle) - 1] + 1)
            for s in _find_all_exact(case_para, needle)
        ]
        valid_case = _valid_candidate_spans(c_spans, para_text, doc, paragraph_id, allowed)
        if valid_case:
            return _pick_span(valid_case, paragraph_id, hint_start, used_spans)

    return None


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

    candidates = [ref.quote]
    stripped = _strip_leading_list_prefix(ref.quote)
    if stripped is not None:
        candidates.append(stripped)

    for quote_text in candidates:
        matched = _align_single_paragraph_quote(
            quote_text,
            para_text,
            doc,
            ref.paragraph_id,
            ref.start,
            allowed,
            used_spans,
        )
        if matched is not None:
            start, end = matched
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


def _slice_doc_span_to_refs(
    doc: ParsedDocument,
    doc_start: int,
    doc_end: int,
    allowed: Sequence[SourceRef] | None,
) -> list[SourceRef] | None:
    """Slice a half-open ``doc.normalized_text`` span into paragraph ``SourceRef``s within ``allowed``."""
    if not (0 <= doc_start < doc_end <= len(doc.normalized_text)):
        return None
    allowed_list = list(allowed) if allowed is not None else None
    refs: list[SourceRef] = []
    for paragraph in doc.paragraphs:
        if paragraph.char_start < doc_end and paragraph.char_end > doc_start:
            local_s = max(0, doc_start - paragraph.char_start)
            local_e = min(len(paragraph.text), doc_end - paragraph.char_start)
            if local_s < local_e:
                cand = SourceRef(
                    document_id=doc.document_id,
                    paragraph_id=paragraph.paragraph_id,
                    start=local_s,
                    end=local_e,
                    quote=paragraph.text[local_s:local_e],
                )
                if not valid_ref(cand, doc, allowed_list) or cuts_token(paragraph.text, local_s, local_e):
                    return None
                refs.append(cand)
    return refs or None


def _pick_doc_span_refs(
    candidates: list[list[SourceRef]],
    doc: ParsedDocument,
    ref_paragraph_id: str,
    used_spans: set[tuple[str, int, int]] | None,
) -> list[SourceRef]:
    paragraphs = {p.paragraph_id: p for p in doc.paragraphs}
    anchor_para = paragraphs.get(ref_paragraph_id)

    def _is_unused(cand: list[SourceRef]) -> bool:
        if used_spans is None:
            return True
        return all((r.paragraph_id, r.start, r.end) not in used_spans for r in cand)

    if anchor_para is not None:
        return min(
            candidates,
            key=lambda cand: (
                0 if _is_unused(cand) else 1,
                abs((paragraphs[cand[0].paragraph_id].char_start + cand[0].start) - anchor_para.char_start),
            ),
        )
    for cand in candidates:
        if _is_unused(cand):
            return cand
    return candidates[0]


_NEGATION_RE = re.compile(r"\b(?:không|chưa|miễn|cấm|từ chối|bác)\b")
_CAP_TOKEN_RE = re.compile(r"\b[A-ZÀ-Ỹ][A-Za-zÀ-ỹ0-9_]*\b")


def _pdf_glyph_invariants_hold(quote: str, src_slice: str, case_quote: str, matched_case: str) -> bool:
    """Reject party-name substitutions, numeric changes, or negation flips."""
    if re.findall(r"\d+", quote) != re.findall(r"\d+", src_slice):
        return False
    if Counter(_NEGATION_RE.findall(quote.lower())) != Counter(_NEGATION_RE.findall(src_slice.lower())):
        return False
    if difflib.SequenceMatcher(None, case_quote, matched_case).ratio() < 0.96:
        return False
    src_casefold = src_slice.casefold()
    src_words = set(re.findall(r"[A-Za-zÀ-ỹ0-9_]+", src_casefold))
    cap_tokens = [tok for tok in _CAP_TOKEN_RE.findall(quote) if len(tok) >= 2]
    for tok in cap_tokens:
        tok_cf = tok.casefold()
        if tok_cf in src_casefold:
            continue
        # Allow a single dropped trailing glyph at PDF right margin (e.g., "Vă" for "Văn"),
        # while still strictly rejecting different words or initials.
        if any(len(w) >= 2 and tok_cf.startswith(w) and len(tok_cf) - len(w) == 1 for w in src_words):
            continue
        return False
    return True


def _align_multi_paragraph_quote(
    quote_text: str,
    doc: ParsedDocument,
    ref_paragraph_id: str,
    allowed: Sequence[SourceRef] | None,
    used_spans: set[tuple[str, int, int]] | None,
) -> list[SourceRef] | None:
    """Run Tier 3a cross-paragraph and Tier 3b strict PDF-glyph matching for ``quote_text``."""
    full_text = doc.normalized_text

    def _collect_and_pick(spans: Sequence[tuple[int, int]]) -> list[SourceRef] | None:
        valid_cands: list[list[SourceRef]] = []
        for ds, de in spans:
            sliced = _slice_doc_span_to_refs(doc, ds, de, allowed)
            if sliced:
                valid_cands.append(sliced)
        if not valid_cands:
            return None
        chosen = _pick_doc_span_refs(valid_cands, doc, ref_paragraph_id, used_spans)
        if used_spans is not None:
            for item in chosen:
                used_spans.add((item.paragraph_id, item.start, item.end))
        return chosen

    # Tier 3a: Cross-paragraph contiguous match across normalized_text (exact -> ws -> punct -> case).
    doc_exact_spans = [(s, s + len(quote_text)) for s in _find_all_exact(full_text, quote_text)]
    chosen = _collect_and_pick(doc_exact_spans)
    if chosen is not None:
        return chosen

    ws_doc, ws_map = _normalize_whitespace_with_map(full_text)
    ws_quote, _ = _normalize_whitespace_with_map(quote_text)
    if ws_quote:
        ws_spans = [
            (ws_map[s], ws_map[s + len(ws_quote) - 1] + 1)
            for s in _find_all_exact(ws_doc, ws_quote)
        ]
        chosen = _collect_and_pick(ws_spans)
        if chosen is not None:
            return chosen

    punct_doc, punct_map = _normalize_light_punct_with_map(full_text)
    punct_quote, _ = _normalize_light_punct_with_map(quote_text)
    punct_cands = [punct_quote] if punct_quote else []
    trimmed_punct = punct_quote.rstrip(".,;:")
    if trimmed_punct and trimmed_punct != punct_quote and len(trimmed_punct) >= 8:
        punct_cands.append(trimmed_punct)
    for needle in punct_cands:
        p_spans = [
            (punct_map[s], punct_map[s + len(needle) - 1] + 1)
            for s in _find_all_exact(punct_doc, needle)
        ]
        chosen = _collect_and_pick(p_spans)
        if chosen is not None:
            return chosen

    case_doc, case_map = _normalize_case_punct_with_map(full_text)
    case_quote, _ = _normalize_case_punct_with_map(quote_text)
    case_cands = [case_quote] if case_quote else []
    trimmed_case = case_quote.rstrip(".,;:")
    if trimmed_case and trimmed_case != case_quote and len(trimmed_case) >= 8:
        case_cands.append(trimmed_case)
    for needle in case_cands:
        c_spans = [
            (case_map[s], case_map[s + len(needle) - 1] + 1)
            for s in _find_all_exact(case_doc, needle)
        ]
        chosen = _collect_and_pick(c_spans)
        if chosen is not None:
            return chosen

    # Tier 3b: Strict PDF-glyph repair anchor for long quotes (>= 50 normalized chars).
    cq_variants = [case_quote] if len(case_quote) >= 50 else []
    trimmed_cq = case_quote.rstrip(".,;:")
    if trimmed_cq and trimmed_cq != case_quote and len(trimmed_cq) >= 50:
        cq_variants.append(trimmed_cq)
    for cq_var in cq_variants:
        if len(case_doc) < 18:
            break
        prefix = cq_var[:18]
        suffix = cq_var[-18:]
        min_len = int(0.92 * len(cq_var))
        max_len = int(1.08 * len(cq_var)) + 1
        p_starts = _find_all_exact(case_doc, prefix)
        s_starts = _find_all_exact(case_doc, suffix)
        glyph_spans: list[tuple[int, int]] = []
        for ps in p_starts:
            for ss in s_starts:
                span_len = ss + 18 - ps
                if span_len < min_len:
                    continue
                if span_len > max_len:
                    break
                raw_s = case_map[ps]
                raw_e = case_map[ss + 17] + 1
                src_slice = full_text[raw_s:raw_e]
                matched_case = case_doc[ps : ss + 18]
                if _pdf_glyph_invariants_hold(quote_text, src_slice, cq_var, matched_case):
                    glyph_spans.append((raw_s, raw_e))
        chosen = _collect_and_pick(glyph_spans)
        if chosen is not None:
            return chosen

        # Fallback when a 1-char PDF drop falls inside the last 18 chars (prefix matches cleanly).
        single_anchor_scored: list[tuple[float, tuple[int, int]]] = []
        for ps in p_starts:
            end_lo = ps + min_len
            end_hi = min(len(case_doc), ps + max_len)
            best_for_ps: tuple[float, tuple[int, int]] | None = None
            for end_idx in range(end_lo, end_hi + 1):
                if end_idx != len(case_doc) and case_doc[end_idx - 1] != cq_var[-1]:
                    continue
                matched_case = case_doc[ps:end_idx]
                ratio = difflib.SequenceMatcher(None, cq_var, matched_case).ratio()
                if ratio < 0.96:
                    continue
                raw_s = case_map[ps]
                raw_e = case_map[end_idx - 1] + 1
                src_slice = full_text[raw_s:raw_e]
                if _pdf_glyph_invariants_hold(quote_text, src_slice, cq_var, matched_case):
                    if best_for_ps is None or ratio > best_for_ps[0]:
                        best_for_ps = (ratio, (raw_s, raw_e))
            if best_for_ps is not None:
                single_anchor_scored.append(best_for_ps)

        # Fallback when a 1-char PDF drop falls inside the first 18 chars (suffix matches cleanly).
        if not single_anchor_scored:
            for ss in s_starts:
                end_idx = ss + 18
                start_lo = max(0, end_idx - max_len)
                start_hi = max(0, end_idx - min_len)
                best_for_ss: tuple[float, tuple[int, int]] | None = None
                for start_idx in range(start_lo, start_hi + 1):
                    if case_doc[start_idx] != cq_var[0]:
                        continue
                    matched_case = case_doc[start_idx:end_idx]
                    ratio = difflib.SequenceMatcher(None, cq_var, matched_case).ratio()
                    if ratio < 0.96:
                        continue
                    raw_s = case_map[start_idx]
                    raw_e = case_map[end_idx - 1] + 1
                    src_slice = full_text[raw_s:raw_e]
                    if _pdf_glyph_invariants_hold(quote_text, src_slice, cq_var, matched_case):
                        if best_for_ss is None or ratio > best_for_ss[0]:
                            best_for_ss = (ratio, (raw_s, raw_e))
                if best_for_ss is not None:
                    single_anchor_scored.append(best_for_ss)

        if single_anchor_scored:
            single_anchor_scored.sort(key=lambda item: item[0], reverse=True)
            chosen = _collect_and_pick([span for _, span in single_anchor_scored])
            if chosen is not None:
                return chosen

    return None


def align_source_ref_multi(
    ref: RawSourceRef,
    doc: ParsedDocument,
    *,
    allowed: Sequence[SourceRef] | None = None,
    used_spans: set[tuple[str, int, int]] | None = None,
) -> tuple[list[SourceRef], bool, bool]:
    """Align single- or cross-paragraph ``RawSourceRef`` deterministically onto ``doc``."""
    canonical, aligned, unaligned = align_source_ref(
        ref,
        doc,
        allowed=allowed,
        used_spans=used_spans,
    )
    if not unaligned:
        return [canonical], aligned, False
    if ref.document_id != doc.document_id or not doc.normalized_text:
        return [canonical], False, True

    candidates = [ref.quote]
    stripped = _strip_leading_list_prefix(ref.quote)
    if stripped is not None:
        candidates.append(stripped)

    for quote_text in candidates:
        chosen = _align_multi_paragraph_quote(
            quote_text,
            doc,
            ref.paragraph_id,
            allowed,
            used_spans,
        )
        if chosen is not None:
            return chosen, True, False

    return [canonical], False, True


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
        valid_refs: list[SourceRef] = []
        all_refs: list[SourceRef] = []
        for raw_ref in fact.source_refs:
            returned_refs, aligned, unaligned = align_source_ref_multi(
                raw_ref,
                doc,
                allowed=allowed,
                used_spans=used_spans,
            )
            all_refs.extend(returned_refs)
            if not unaligned:
                valid_refs.extend(returned_refs)
            if aligned:
                aligned_count += len(returned_refs)
            if unaligned:
                unaligned_count += 1
        # Prune unaligned outlier refs only when >= 1 valid aligned ref remains;
        # keep invalid refs when 0 valid refs exist so check_ledger() fails closed.
        refs = valid_refs if valid_refs else all_refs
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
    "align_source_ref_multi",
    "extract_json_schema",
]
