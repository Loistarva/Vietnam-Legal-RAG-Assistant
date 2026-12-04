"""Rule-first physical sections. Fallback may only label original paragraph IDs."""
import re

from pydantic import Field

from schemas.models import ParsedDocument, StrictBaseModel
from summarization.errors import SummaryError

HEADINGS = (
    (r"^(?:PHẦN\s+)?QUYẾT\s+ĐỊNH\s*[:.]?$", "DECISION"),
    (r"^(?:NHẬN ĐỊNH CỦA T(?:[ÒO]A|OÀ)\s+[ÁA]N|XÉT THẤY)\s*[:.]?$", "COURT_REASONING"),
    (r"^(?:NỘI DUNG VỤ ÁN|NỘI DUNG VỤ VIỆC)\s*[:.]?$", "CASE_CONTENT"),
)


class SectionLabel(StrictBaseModel):
    paragraph_id: str
    section: str


class SectionLabels(StrictBaseModel):
    labels: list[SectionLabel] = Field(min_length=1)


def identify_sections(document: ParsedDocument, fallback=None) -> ParsedDocument:
    doc = document.model_copy(deep=True)
    # Reject an unsupported domain before spending a model call on fallback.
    if not re.search(r"(?:bản án|tòa án|toà án)", doc.normalized_text, re.I) or not re.search(
            r"(?:hôn nhân|ly hôn|kết hôn|nuôi con|cấp dưỡng|vợ chồng|nhận cha|nhận mẹ)", doc.normalized_text, re.I):
        raise SummaryError("UNSUPPORTED_DOCUMENT_TYPE")
    current = "HEADER"
    seen = set()
    for p in doc.paragraphs:
        for pattern, label in HEADINGS:
            if re.fullmatch(pattern, p.text.strip(), flags=re.IGNORECASE):
                current = label
                seen.add(label)
                break
        p.section = current
        p.protected = current == "DECISION"
    # Missing standard headings triggers bounded fallback rather than discarding text.
    if "DECISION" not in seen or "COURT_REASONING" not in seen:
        if fallback is not None:
            result = fallback(document)
            mapping = {v.paragraph_id: v.section for v in result.labels}
            valid = {"HEADER", "CASE_CONTENT", "COURT_REASONING", "DECISION", "UNKNOWN"}
            if len(mapping) != len(result.labels) or set(mapping) != {p.paragraph_id for p in doc.paragraphs}:
                raise SummaryError("SUMMARY_GENERATION_FAILED")
            if any(v not in valid for v in mapping.values()):
                raise SummaryError("SUMMARY_GENERATION_FAILED")
            for p in doc.paragraphs:
                # Heading propagation is provisional when headings are missing.
                # Preserve rule-protected decisions, but let fallback recover
                # reasoning/decision regions provisionally labelled CASE_CONTENT.
                if p.section == "DECISION":
                    continue
                p.section = mapping[p.paragraph_id]
                p.protected = p.section == "DECISION"
        elif "DECISION" not in seen:
            raise SummaryError("DECISION_NOT_FOUND")
    decision = [p for p in doc.paragraphs if p.section == "DECISION"]
    if not decision or not any(not re.fullmatch(HEADINGS[0][0], p.text.strip(), re.I) for p in decision):
        raise SummaryError("DECISION_NOT_FOUND")
    return doc
