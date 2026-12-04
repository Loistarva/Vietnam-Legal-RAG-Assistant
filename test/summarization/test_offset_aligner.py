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


def test_tier2c_case_insensitive_alignment_restores_canonical_case():
    para_text = "Về tài sản chung, nguyên đơn Bà T.T.B yêu cầu chia đôi khoản tiền gửi tiết kiệm 200000000 đồng."
    doc = _doc([("P001_006", para_text)])
    raw_ledger = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F1",
                text="Bà T.T.B yêu cầu chia đôi tiền gửi tiết kiệm.",
                assertion_type="PLAINTIFF_STATEMENT",
                importance="IMPORTANT",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_006",
                        quote="Nguyên đơn Bà T.T.B yêu cầu chia đôi khoản tiền gửi tiết kiệm 200000000 đồng.",
                    )
                ],
            )
        ]
    )
    ledger, stats = align_fact_ledger_offsets(raw_ledger, doc)
    assert stats.aligned_offset_count == 1
    assert stats.unaligned_quote_count == 0
    ref = ledger.facts[0].source_refs[0]
    assert ref.quote == "nguyên đơn Bà T.T.B yêu cầu chia đôi khoản tiền gửi tiết kiệm 200000000 đồng."
    assert para_text[ref.start : ref.end] == ref.quote
    assert check_ledger(ledger, doc) == []


def test_outlier_ref_pruning_keeps_valid_refs_and_still_rejects_zero_valid_refs():
    para_text = "Buộc Ông A cấp dưỡng cho Cháu C 3000000 đồng mỗi tháng."
    doc = _doc([("P001_008", para_text)])

    # Fact with 1 valid ref + 1 fabricated outlier ref -> prunes outlier, passes check_ledger
    mixed_ledger = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F1",
                text="Buộc Ông A cấp dưỡng 3000000 đồng.",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_008",
                        quote="Buộc Ông A cấp dưỡng cho Cháu C 3000000 đồng mỗi tháng.",
                    ),
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_008",
                        quote="Nội dung hoàn toàn bịa đặt",
                    ),
                ],
            )
        ]
    )
    aligned, stats = align_fact_ledger_offsets(mixed_ledger, doc)
    assert stats.aligned_offset_count == 1
    assert stats.unaligned_quote_count == 1
    assert len(aligned.facts[0].source_refs) == 1
    assert check_ledger(aligned, doc) == []

    # Fact with 0 valid refs -> fail-closed still rejects SOURCE_INVALID
    all_bad = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F2",
                text="Thông tin bịa đặt.",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[
                    RawSourceRef(document_id=doc.document_id, paragraph_id="P001_008", quote="Bịa thứ nhất"),
                    RawSourceRef(document_id=doc.document_id, paragraph_id="P001_008", quote="Bịa thứ hai"),
                ],
            )
        ]
    )
    bad_aligned, bad_stats = align_fact_ledger_offsets(all_bad, doc)
    assert bad_stats.unaligned_quote_count == 2
    issues = check_ledger(bad_aligned, doc)
    assert any(issue.issue_type == "SOURCE_INVALID" for issue in issues)


def test_tier3a_cross_paragraph_wrapped_quote_splits_and_respects_allowed_bounds():
    doc = _doc(
        [
            ("P001_001", "- Nguyên đơn: Bà X, sinh năm 1990."),
            ("P001_002", "Địa chỉ: xã M, huyện N."),
            ("P001_003", "(Vắng mặt có đơn xin xét xử vắng mặt)"),
            ("P001_004", "Phần ngoài batch không thuộc allowed."),
        ]
    )
    allowed_in = [
        SourceRef(document_id=doc.document_id, paragraph_id=p.paragraph_id, start=0, end=len(p.text), quote=p.text)
        for p in doc.paragraphs[:3]
    ]
    raw_ledger = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_WRAP",
                text="Nguyên đơn Bà X vắng mặt có đơn.",
                assertion_type="PLAINTIFF_STATEMENT",
                importance="IMPORTANT",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_001",
                        quote="- Nguyên đơn: Bà X, sinh năm 1990.\nĐịa chỉ: xã M, huyện N.\n(Vắng mặt có đơn xin xét xử vắng mặt)",
                    )
                ],
            )
        ]
    )
    aligned, stats = align_fact_ledger_offsets(raw_ledger, doc, allowed=allowed_in)
    assert stats.unaligned_quote_count == 0
    assert stats.aligned_offset_count == 3
    assert [r.paragraph_id for r in aligned.facts[0].source_refs] == ["P001_001", "P001_002", "P001_003"]
    assert check_ledger(aligned, doc, allowed_in) == []

    # Reject cross-paragraph match that crosses outside `allowed`
    cross_out = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_OUT",
                text="Ngoài batch.",
                assertion_type="PLAINTIFF_STATEMENT",
                importance="IMPORTANT",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_003",
                        quote="(Vắng mặt có đơn xin xét xử vắng mặt)\nPhần ngoài batch không thuộc allowed.",
                    )
                ],
            )
        ]
    )
    bad, bad_stats = align_fact_ledger_offsets(cross_out, doc, allowed=allowed_in)
    assert bad_stats.unaligned_quote_count == 1
    assert any(i.issue_type == "SOURCE_INVALID" for i in check_ledger(bad, doc, allowed_in))


def test_tier3b_pdf_glyph_anchor_aligns_dropped_glyphs_and_blocks_adversarial_mutations():
    doc = _doc(
        [
            ("P001_010", "Ngày 09 tháng 01 năm 2025 tại trụ sở Tòa án nhân dân Thành ph"),
            ("P001_011", "Hồ Chí Minh xét xử sơ thẩm công khai vụ án thụ lý s 588/2024 ngày 28 tháng 11 năm 2024."),
            ("P001_012", "Hội đồng xét xử sơ thẩm không chấp nhận yêu cầu của Ông N.V.A đòi 3000000 đồng tiền cấp dưỡng hàng tháng."),
        ]
    )
    ok_ledger = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_GLYPH",
                text="Tòa án thụ lý vụ án số 588/2024 ngày 28/11/2024.",
                assertion_type="COURT_FINDING",
                importance="IMPORTANT",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_010",
                        quote="Ngày 09 tháng 01 năm 2025 tại trụ sở Tòa án nhân dân Thành phố Hồ Chí Minh xét xử sơ thẩm công khai vụ án thụ lý số 588/2024 ngày 28 tháng 11 năm 2024.",
                    )
                ],
            )
        ]
    )
    aligned, stats = align_fact_ledger_offsets(ok_ledger, doc)
    assert stats.unaligned_quote_count == 0
    assert stats.aligned_offset_count == 2
    assert check_ledger(aligned, doc) == []

    # 1-char PDF drop inside the last 18 chars (prefix-only anchor + ratio >= 0.96)
    doc2 = _doc(
        [
            ("P001_013", "Ngày 09 tháng 01 năm 2025 tại trụ sở Tòa án nhân dân Thành phố Hồ Chí Minh xét xử sơ thẩm công khai vụ án thụ lý s 588/2024."),
        ]
    )
    tail_drop_ledger = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_TAIL_DROP",
                text="Tòa án thụ lý vụ án số 588/2024.",
                assertion_type="COURT_FINDING",
                importance="IMPORTANT",
                source_refs=[
                    RawSourceRef(
                        document_id=doc2.document_id,
                        paragraph_id="P001_013",
                        quote="Ngày 09 tháng 01 năm 2025 tại trụ sở Tòa án nhân dân Thành phố Hồ Chí Minh xét xử sơ thẩm công khai vụ án thụ lý số 588/2024.",
                    )
                ],
            )
        ]
    )
    td_aligned, td_stats = align_fact_ledger_offsets(tail_drop_ledger, doc2)
    assert td_stats.unaligned_quote_count == 0
    assert td_stats.aligned_offset_count == 1
    assert check_ledger(td_aligned, doc2) == []

    # 1-char PDF drop near end + LLM added trailing '.' where source continues without '.'
    doc3 = _doc(
        [
            ("P001_014", "Hai bên tự tìm hiểu rồi chung sống với nhau vào năm 2001 nhưng không đăng ký kết hôn theo quy định.")
        ]
    )
    trailing_period_ledger = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_TRAILING_DOT",
                text="Hai bên chung sống năm 2001 không đăng ký kết hôn.",
                assertion_type="COURT_FINDING",
                importance="IMPORTANT",
                source_refs=[
                    RawSourceRef(
                        document_id=doc3.document_id,
                        paragraph_id="P001_014",
                        quote="Hai bên tự tìm hiểu rồi chung sống với nhau vào năm 2001 nhưng không đăng ky kết hôn.",
                    )
                ],
            )
        ]
    )
    tp_aligned, tp_stats = align_fact_ledger_offsets(trailing_period_ledger, doc3)
    assert tp_stats.unaligned_quote_count == 0
    assert tp_stats.aligned_offset_count == 1
    assert check_ledger(tp_aligned, doc3) == []

    # Identical prefix (>=18) & suffix (>=18), only party / number / negation mutated -> must FAIL CLOSED
    for mut_quote in (
        "Hội đồng xét xử sơ thẩm không chấp nhận yêu cầu của Bà T.T.B đòi 3000000 đồng tiền cấp dưỡng hàng tháng.",
        "Hội đồng xét xử sơ thẩm không chấp nhận yêu cầu của Ông N.V.A đòi 1500000 đồng tiền cấp dưỡng hàng tháng.",
        "Hội đồng xét xử sơ thẩm chấp nhận yêu cầu của Ông N.V.A đòi 3000000 đồng tiền cấp dưỡng hàng tháng.",
    ):
        adv = RawFactLedger(
            facts=[
                RawJudgmentFact(
                    fact_id="F_ADV",
                    text="Test đối kháng.",
                    assertion_type="COURT_DECISION",
                    importance="CRITICAL",
                    source_refs=[RawSourceRef(document_id=doc.document_id, paragraph_id="P001_012", quote=mut_quote)],
                )
            ]
        )
        res, res_stats = align_fact_ledger_offsets(adv, doc)
        assert res_stats.unaligned_quote_count == 1
        assert any(i.issue_type == "SOURCE_INVALID" for i in check_ledger(res, doc))


def test_old_and_modern_vietnamese_tone_placement_aligns_canonically():
    para_text = "TOÀ ÁN NHÂN DÂN HUYỆN X tại phiên hoà giải ngày 09/01/2025."
    doc = _doc([("P001_001", para_text)])
    raw_ledger = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_TONE",
                text="Tòa án mở phiên hòa giải ngày 09/01/2025.",
                assertion_type="COURT_FINDING",
                importance="IMPORTANT",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_001",
                        quote="TÒA ÁN NHÂN DÂN HUYỆN X tại phiên hòa giải ngày 09/01/2025.",
                    )
                ],
            )
        ]
    )
    aligned, stats = align_fact_ledger_offsets(raw_ledger, doc)
    assert stats.unaligned_quote_count == 0
    assert stats.aligned_offset_count == 1
    ref = aligned.facts[0].source_refs[0]
    assert ref.quote == para_text
    assert para_text[ref.start : ref.end] == ref.quote
    assert check_ledger(aligned, doc) == []


def test_tier3b_allows_single_char_right_margin_drop_in_cap_word_and_rejects_party_swap():
    para_text = "1. Về quan hệ hôn nhân: Không công nhận bà Phạm T.X và ông Trần Vă K là vợ chồng theo quy định."
    doc = _doc([("P001_060", para_text)])
    ok = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_CAP_DROP",
                text="Không công nhận bà Phạm T.X và ông Trần Văn K là vợ chồng.",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_060",
                        quote="1. Về quan hệ hôn nhân: Không công nhận bà Phạm T.X và ông Trần Văn K là vợ chồng theo quy định.",
                    )
                ],
            )
        ]
    )
    aligned, stats = align_fact_ledger_offsets(ok, doc)
    assert stats.unaligned_quote_count == 0
    assert aligned.facts[0].source_refs[0].quote == para_text
    assert check_ledger(aligned, doc) == []

    # Swapping surname ("Trần" -> "Nguyễn") is strictly rejected
    bad = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_CAP_SWAP",
                text="Đổi họ đương sự.",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_060",
                        quote="1. Về quan hệ hôn nhân: Không công nhận bà Phạm T.X và ông Nguyễn Vă K là vợ chồng theo quy định.",
                    )
                ],
            )
        ]
    )
    bad_aligned, bad_stats = align_fact_ledger_offsets(bad, doc)
    assert bad_stats.unaligned_quote_count == 1
    assert any(i.issue_type == "SOURCE_INVALID" for i in check_ledger(bad_aligned, doc))


def test_leading_list_item_prefix_normalization_aligns_and_preserves_internal_numbers():
    doc = _doc(
        [
            ("P001_064", "Buộc bị đơn phải trả 50.000.000 đồng theo Điều 56 Luật HNGĐ."),
            ("P001_065", "6. Về án phí: Nguyên đơn phải chịu 300.000 đồng án phí dân sự sơ thẩm."),
            ("P001_066", "Đình chỉ xét xử đối với yêu cầu chia tài sản"),
            ("P001_067", "chung của vợ chồng theo quy định pháp luật."),
        ]
    )

    # Situation 1: LLM invents a leading "6. " when source paragraph has no prefix
    # Situation 2: LLM renumbers "6. " -> "2. " on an already numbered source paragraph
    # Situation 2b: Source has "6. " prefix and LLM omits it, or LLM adds "a) " across wrapped paragraphs
    ok_ledger = RawFactLedger(
        facts=[
            RawJudgmentFact(
                fact_id="F_ADDED_PREFIX",
                text="Bị đơn phải trả 50 triệu đồng.",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_064",
                        quote="6. Buộc bị đơn phải trả 50.000.000 đồng theo Điều 56 Luật HNGĐ.",
                    )
                ],
            ),
            RawJudgmentFact(
                fact_id="F_RENUMBERED_PREFIX",
                text="Nguyên đơn chịu 300.000 đồng án phí.",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_065",
                        quote="2. Về án phí: Nguyên đơn phải chịu 300.000 đồng án phí dân sự sơ thẩm.",
                    )
                ],
            ),
            RawJudgmentFact(
                fact_id="F_SOURCE_PREFIX_OMITTED",
                text="Nguyên đơn chịu 300.000 đồng án phí sơ thẩm.",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_065",
                        quote="Về án phí: Nguyên đơn phải chịu 300.000 đồng án phí dân sự sơ thẩm.",
                    )
                ],
            ),
            RawJudgmentFact(
                fact_id="F_BULLET_CROSS_PARA",
                text="Đình chỉ xét xử yêu cầu chia tài sản chung.",
                assertion_type="COURT_DECISION",
                importance="CRITICAL",
                source_refs=[
                    RawSourceRef(
                        document_id=doc.document_id,
                        paragraph_id="P001_066",
                        quote="a) Đình chỉ xét xử đối với yêu cầu chia tài sản chung của vợ chồng theo quy định pháp luật.",
                    )
                ],
            ),
        ]
    )
    aligned, stats = align_fact_ledger_offsets(ok_ledger, doc)
    assert stats.unaligned_quote_count == 0
    assert stats.aligned_offset_count == 5
    assert aligned.facts[0].source_refs[0].quote == "Buộc bị đơn phải trả 50.000.000 đồng theo Điều 56 Luật HNGĐ."
    assert aligned.facts[1].source_refs[0].quote == "Về án phí: Nguyên đơn phải chịu 300.000 đồng án phí dân sự sơ thẩm."
    assert aligned.facts[2].source_refs[0].quote == "Về án phí: Nguyên đơn phải chịu 300.000 đồng án phí dân sự sơ thẩm."
    assert [r.paragraph_id for r in aligned.facts[3].source_refs] == ["P001_066", "P001_067"]
    assert check_ledger(aligned, doc) == []

    # Situation 3: Mutating money or law article inside the sentence must STILL FAIL CLOSED
    for mut_quote in (
        "6. Buộc bị đơn phải trả 60.000.000 đồng theo Điều 56 Luật HNGĐ.",
        "6. Buộc bị đơn phải trả 50.000.000 đồng theo Điều 58 Luật HNGĐ.",
        "2. Về án phí: Nguyên đơn phải chịu 500.000 đồng án phí dân sự sơ thẩm.",
    ):
        bad = RawFactLedger(
            facts=[
                RawJudgmentFact(
                    fact_id="F_MUT_INNER_NUM",
                    text="Thay đổi số tiền hoặc điều luật.",
                    assertion_type="COURT_DECISION",
                    importance="CRITICAL",
                    source_refs=[
                        RawSourceRef(
                            document_id=doc.document_id,
                            paragraph_id="P001_064" if "50.000.000" in mut_quote or "60.000.000" in mut_quote else "P001_065",
                            quote=mut_quote,
                        )
                    ],
                )
            ]
        )
        bad_aligned, bad_stats = align_fact_ledger_offsets(bad, doc)
        assert bad_stats.unaligned_quote_count == 1
        assert any(i.issue_type == "SOURCE_INVALID" for i in check_ledger(bad_aligned, doc))
