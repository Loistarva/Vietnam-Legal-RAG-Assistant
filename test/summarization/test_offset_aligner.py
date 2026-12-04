"""Unit and end-to-end tests for deterministic canonical quote-to-offset alignment."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from orchestration.summarization_service import SummarizationService
from schemas.models import JudgmentParagraph, ParsedDocument, SourceRef
from summarization.checklist_qa import check_ledger
from summarization.config import SummaryConfig
from summarization.errors import SummaryError
from summarization.offset_aligner import (
    RawFactLedger,
    RawInventoryResult,
    RawJudgmentFact,
    RawSourceRef,
    align_fact_ledger_offsets,
    extract_json_schema,
)
from test.summarization.fakes import FakeJsonGateway

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/summarization/short_judgment.txt"


def _doc(paragraphs: list[tuple[str, str]], doc_id: str = "doc_align") -> ParsedDocument:
    cursor = 0
    objs = []
    full = []
    for pid, text in paragraphs:
        objs.append(
            JudgmentParagraph(
                paragraph_id=pid,
                page=1,
                char_start=cursor,
                char_end=cursor + len(text),
                text=text,
            )
        )
        full.append(text)
        cursor += len(text) + 1
    normalized = "\n".join(full)
    return ParsedDocument(
        document_id=doc_id,
        document_sha256="a" * 64,
        normalized_text=normalized,
        normalized_text_sha256="b" * 64,
        parser_version="judgment_parser_v1",
        paragraphs=objs,
    )


@pytest.mark.req("FR10.4")
def test_exact_match_omitted_or_wrong_offsets_aligned_and_canonical_quote_restored():
    text = "Nguyên đơn yêu cầu chia đôi khoản tiền gửi tiết kiệm 200000000 đồng."
    doc = _doc([("P001_001", text)])
    raw_ledger = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F1",
                text="Yêu cầu chia 200000000 đồng.",
                assertion_type="PLAINTIFF_STATEMENT",
                importance="IMPORTANT",
                source_refs=[
                    # Simulated Qwen offset omission (None) and off-by-N drift (start=0, end=61)
                    RawSourceRef(document_id=doc.document_id, paragraph_id="P001_001", quote=text),
                    RawSourceRef(document_id=doc.document_id, paragraph_id="P001_001", quote=text, start=0, end=61),
                ],
            )
        ]
    )
    ledger, stats = align_fact_ledger_offsets(raw_ledger, doc)
    assert stats.aligned_offset_count == 2
    assert stats.unaligned_quote_count == 0
    for ref in ledger.facts[0].source_refs:
        assert ref.start == 0
        assert ref.end == len(text)
        assert ref.quote == text
    assert check_ledger(ledger, doc) == []


@pytest.mark.req("FR10.4")
def test_whitespace_newline_and_light_punct_mismatch_maps_to_raw_offsets():
    raw_para = "Mở đầu:  “Buộc Ông A\n  cấp dưỡng   3000000 đồng” ."
    doc = _doc([("P001_002", raw_para)])
    # LLM collapses \n and multiple spaces, uses straight quotes, drops pre-period space
    ws_quote = "Buộc Ông A cấp dưỡng 3000000 đồng"
    punct_quote = '"Buộc Ông A cấp dưỡng 3000000 đồng".'
    raw_ledger = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_WS",
                text="Cấp dưỡng 3000000 đồng.",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[RawSourceRef(document_id=doc.document_id, paragraph_id="P001_002", quote=ws_quote)],
            ),
            RawJudgmentFact(
                fact_id="F_PUNCT",
                text="Cấp dưỡng 3000000 đồng.",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[RawSourceRef(document_id=doc.document_id, paragraph_id="P001_002", quote=punct_quote)],
            ),
        ]
    )
    ledger, stats = align_fact_ledger_offsets(raw_ledger, doc)
    assert stats.aligned_offset_count == 2
    assert stats.unaligned_quote_count == 0
    ref_ws = ledger.facts[0].source_refs[0]
    ref_punct = ledger.facts[1].source_refs[0]
    assert raw_para[ref_ws.start : ref_ws.end] == "Buộc Ông A\n  cấp dưỡng   3000000 đồng"
    assert ref_ws.quote == raw_para[ref_ws.start : ref_ws.end]
    assert raw_para[ref_punct.start : ref_punct.end] == "“Buộc Ông A\n  cấp dưỡng   3000000 đồng” ."
    assert ref_punct.quote == raw_para[ref_punct.start : ref_punct.end]
    assert check_ledger(ledger, doc) == []


@pytest.mark.req("FR10.4")
def test_multiple_occurrences_use_sequential_or_hint_and_respect_allowed_batch_spans():
    repeated = "Buộc Ông A cấp dưỡng. Ngoài ra: Buộc Ông A cấp dưỡng."
    doc = _doc([("P001_003", repeated)])
    first_pos = repeated.index("Buộc Ông A cấp dưỡng.")
    second_pos = repeated.rindex("Buộc Ông A cấp dưỡng.")

    # Sequential occurrences without hint
    raw_seq = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_1",
                text="T1",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[RawSourceRef(document_id=doc.document_id, paragraph_id="P001_003", quote="Buộc Ông A cấp dưỡng.")],
            ),
            RawJudgmentFact(
                fact_id="F_2",
                text="T2",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[RawSourceRef(document_id=doc.document_id, paragraph_id="P001_003", quote="Buộc Ông A cấp dưỡng.")],
            ),
        ]
    )
    ledger_seq, _ = align_fact_ledger_offsets(raw_seq, doc)
    assert ledger_seq.facts[0].source_refs[0].start == first_pos
    assert ledger_seq.facts[1].source_refs[0].start == second_pos

    # Near hint selection + batch boundary constraint
    allowed_second_only = [
        SourceRef(
            document_id=doc.document_id,
            paragraph_id="P001_003",
            start=second_pos,
            end=len(repeated),
            quote=repeated[second_pos:],
        )
    ]
    raw_hint = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_HINT",
                text="T_HINT",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_003",
                        quote="Buộc Ông A cấp dưỡng.",
                        start=0,
                        end=5,
                    )
                ],
            )
        ]
    )
    ledger_allowed, _ = align_fact_ledger_offsets(raw_hint, doc, allowed=allowed_second_only)
    assert ledger_allowed.facts[0].source_refs[0].start == second_pos
    assert check_ledger(ledger_allowed, doc, allowed_second_only) == []


@pytest.mark.req("FR10.6")
def test_fabricated_quote_fails_closed_with_source_invalid():
    doc = _doc([("P001_001", "Chấp nhận yêu cầu ly hôn của Ông A và Bà B.")])
    raw_bad = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_BAD",
                text="Bịa đặt",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_001",
                        quote="Bịa đặt hoàn toàn không có trong bản án",
                    )
                ],
            )
        ]
    )
    ledger, stats = align_fact_ledger_offsets(raw_bad, doc)
    assert stats.aligned_offset_count == 0
    assert stats.unaligned_quote_count == 1
    issues = check_ledger(ledger, doc)
    assert len(issues) == 1
    assert issues[0].issue_type == "SOURCE_INVALID"
    assert issues[0].target_id == "F_BAD"


@pytest.mark.req("FR10.6")
def test_pipeline_quote_only_extract_and_inventory_pass_end_to_end():
    captured_schemas: dict[str, dict] = {}

    class QuoteOnlyExtractorGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            task = prompt.rsplit("\nTASK ", 1)[1].split("\nDATA\n", 1)[0]
            if task in {"extract", "inventory"}:
                captured_schemas[task] = schema
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if task in {"extract", "inventory"}:
                for fact in result["data"]["facts"]:
                    for ref in fact["source_refs"]:
                        ref.pop("start", None)
                        ref.pop("end", None)
            return result

    resp = SummarizationService(QuoteOnlyExtractorGateway(), SummaryConfig()).run(FIXTURE.read_bytes(), "text/plain")
    assert resp.status == "PASS"
    assert resp.provenance["aligned_offset_count"] >= 4
    assert resp.provenance["unaligned_quote_count"] == 0
    for task_name, model_cls in (("extract", RawFactLedger), ("inventory", RawInventoryResult)):
        ref_props = captured_schemas[task_name]["$defs"]["RawSourceRef"]["properties"]
        assert "start" not in ref_props and "end" not in ref_props
        # Extractor helper preserves valid schema structure
        assert extract_json_schema(model_cls) == captured_schemas[task_name]

    class FabricatingExtractorGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if self.tasks[-1] == "extract":
                result["data"]["facts"][0]["source_refs"] = [
                    {
                        "document_id": result["data"]["facts"][0]["source_refs"][0]["document_id"],
                        "paragraph_id": result["data"]["facts"][0]["source_refs"][0]["paragraph_id"],
                        "quote": "Nội dung bịa không tồn tại",
                    }
                ]
            return result

    with pytest.raises(SummaryError, match="SUMMARY_GENERATION_FAILED"):
        SummarizationService(FabricatingExtractorGateway(), SummaryConfig()).run(FIXTURE.read_bytes(), "text/plain")
    assert json.dumps(captured_schemas["extract"])  # sanity


# A relaxed match must never end or start inside a number or word: a prefix of a
# longer amount/article/date would pass the quote-based numeric checks in checklist_qa.
@pytest.mark.req("FR10.6")
@pytest.mark.parametrize(
    ("source", "quote"),
    [
        ("Buộc ông A cấp dưỡng 30000000 đồng cho cháu C.", "Buộc ông A cấp dưỡng 3000000."),
        ("Buộc ông A cấp dưỡng 30000000 đồng cho cháu C.", "Buộc ông A cấp dưỡng 3000000"),
        ("Buộc ông A trả 30.000.000 đồng cho bà B.", "Buộc ông A trả 30.000"),
        ("Áp dụng Điều 1234 của Bộ luật X.", "Áp dụng Điều 123."),
        ("Kể từ ngày 12/10/2024 bị đơn phải trả.", "Kể từ ngày 12/10"),
        ("Bà B được nhận 5000000 đồng.", "000000 đồng"),
        ("Chấp nhận yêu cầu ly hôn của Ông A.", "Chấp nhận yêu cầu ly hô"),
    ],
)
def test_quote_cutting_a_number_or_word_fails_closed(source, quote):
    doc = _doc([("P001_001", source)])
    raw = RawFactLedger(facts=[RawJudgmentFact(
        fact_id="F_CUT", text=quote, assertion_type="COURT_DECISION", importance="CRITICAL",
        source_refs=[RawSourceRef(document_id=doc.document_id, paragraph_id="P001_001", quote=quote)])])
    ledger, stats = align_fact_ledger_offsets(raw, doc)
    assert (stats.aligned_offset_count, stats.unaligned_quote_count) == (0, 1)
    assert [i.issue_type for i in check_ledger(ledger, doc)] == ["SOURCE_INVALID"]


@pytest.mark.req("FR10.6")
def test_supplied_offsets_cutting_a_number_are_not_accepted_by_fast_path():
    source = "Buộc ông A cấp dưỡng 30000000 đồng cho cháu C."
    doc = _doc([("P001_001", source)])
    quote = "Buộc ông A cấp dưỡng 3000000"
    raw = RawFactLedger(facts=[RawJudgmentFact(
        fact_id="F_CUT", text=quote, assertion_type="COURT_DECISION", importance="CRITICAL",
        source_refs=[RawSourceRef(document_id=doc.document_id, paragraph_id="P001_001",
                                  quote=quote, start=0, end=len(quote))])])
    ledger, stats = align_fact_ledger_offsets(raw, doc)
    assert stats.unaligned_quote_count == 1
    assert check_ledger(ledger, doc)


@pytest.mark.req("FR10.4")
@pytest.mark.parametrize(
    ("source", "quote", "expected"),
    [
        ("Buộc ông A cấp dưỡng 30000000 đồng cho cháu C.", "Buộc ông A cấp dưỡng 30000000 đồng.",
         "Buộc ông A cấp dưỡng 30000000 đồng"),
        ("Kể từ ngày 12/10/2024. Bị đơn phải trả.", "Kể từ ngày 12/10/2024.", "Kể từ ngày 12/10/2024."),
        ("Áp dụng Điều 5, khoản 2 Điều 7.", "Áp dụng Điều 5", "Áp dụng Điều 5"),
        ("Buộc ông A trả 30.000.000 đồng.", "trả 30.000.000 đồng", "trả 30.000.000 đồng"),
    ],
)
def test_quotes_ending_on_token_boundaries_still_align(source, quote, expected):
    doc = _doc([("P001_001", source)])
    raw = RawFactLedger(facts=[RawJudgmentFact(
        fact_id="F_OK", text=quote, assertion_type="COURT_DECISION", importance="CRITICAL",
        source_refs=[RawSourceRef(document_id=doc.document_id, paragraph_id="P001_001", quote=quote)])])
    ledger, stats = align_fact_ledger_offsets(raw, doc)
    assert stats.unaligned_quote_count == 0
    assert ledger.facts[0].source_refs[0].quote == expected
    assert check_ledger(ledger, doc) == []


@pytest.mark.req("FR10.6")
def test_rejected_extract_reports_alignment_counters_without_text_in_error_event():
    class TruncatingExtractorGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if self.tasks[-1] == "extract":
                for fact in result["data"]["facts"]:
                    for ref in fact["source_refs"]:
                        ref.pop("start", None)
                        ref.pop("end", None)
                        # Cut the amount 3000000 down to 300000.
                        ref["quote"] = ref["quote"].replace("3000000 đồng mỗi tháng.", "300000")
            return result

    events: list[dict] = []
    with pytest.raises(SummaryError, match="SUMMARY_GENERATION_FAILED") as exc_info:
        SummarizationService(TruncatingExtractorGateway(), SummaryConfig()).run(
            FIXTURE.read_bytes(), "text/plain", sink=events.append)
    error = events[-1]
    assert error["status"] == "error" and error["error_code"] == "SUMMARY_GENERATION_FAILED"
    assert error["failed_task"] == "extract" and error["failed_batch_id"].startswith("B")
    assert error["unaligned_quote_count"] >= 1
    assert error["ledger_issue_types"] == ["SOURCE_INVALID"]
    assert exc_info.value.diagnostics == {k: error[k] for k in exc_info.value.diagnostics}
    assert "cấp dưỡng" not in json.dumps(error, ensure_ascii=False)


@pytest.mark.req("FR10.6")
def test_summary_diagnostic_keys_pass_the_log_metadata_allow_list():
    from api.routes.summarize import SUMMARY_DIAGNOSTIC_KEYS
    from orchestration.events import mask_metadata

    payload = {key: 1 for key in SUMMARY_DIAGNOSTIC_KEYS}
    assert mask_metadata(payload) == payload
