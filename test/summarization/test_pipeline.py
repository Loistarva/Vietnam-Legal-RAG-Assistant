import copy
import json
from pathlib import Path

import pytest

from orchestration.summarization_service import SummarizationService
from schemas.models import SummarizationResponse
from summarization.config import SummaryConfig
from summarization.context_planner import plan_context
from summarization.errors import SummaryError
from summarization.parser import parse_document
from summarization.runtime import Budget
from summarization.section_identifier import identify_sections
from test.summarization.fakes import FakeJsonGateway

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/summarization/short_judgment.txt"
pytestmark = pytest.mark.req("FR10.7")


def run(defect=None, **config):
    gateway = FakeJsonGateway(defect=defect)
    return SummarizationService(gateway, SummaryConfig(**config)).run(FIXTURE.read_bytes(), "text/plain"), gateway


@pytest.mark.req("FR10.1")
def test_source_mapping_nfc_bom_and_hash_stable():
    raw = "To\u0300a a\u0301n\r\nkhông bỏ 3000000 đồng".encode()
    cfg = SummaryConfig()
    a = parse_document(raw, "text/plain", cfg)
    b = parse_document(raw, "text/plain", cfg)
    assert a == b
    assert "Tòa án" in a.normalized_text
    assert "không" in a.normalized_text
    for p in a.paragraphs:
        assert a.normalized_text[p.char_start:p.char_end] == p.text
    bom = parse_document(b"\xef\xbb\xbf" + raw, "text/plain", cfg)
    assert bom.normalized_text_sha256 == a.normalized_text_sha256
    assert bom.document_sha256 != a.document_sha256
    spaced = parse_document(b"  leading and trailing  \n next ", "text/plain", cfg)
    assert spaced.paragraphs[0].text == "  leading and trailing  "
    assert spaced.paragraphs[1].text == " next "


@pytest.mark.req("FR10.1")
@pytest.mark.parametrize("raw,media,code", [(b"", "text/plain", "EMPTY_DOCUMENT"),
    (b"  \n", "text/plain", "EMPTY_DOCUMENT"), (b"bad", "application/pdf", "UNSUPPORTED_FILE_TYPE"),
    (b"a\x00b", "text/plain", "UNSUPPORTED_FILE_TYPE"), (b"\xff", "text/plain", "UNSUPPORTED_FILE_TYPE"),
    (b"abc", "image/png", "UNSUPPORTED_FILE_TYPE"),
    (b"\x01\x02\x03binary", "text/plain", "UNSUPPORTED_FILE_TYPE")])
def test_parser_rejections(raw, media, code):
    with pytest.raises(SummaryError, match=code):
        parse_document(raw, media, SummaryConfig())


@pytest.mark.req("FR10.1")
def test_parser_normalizes_pdf_export_control_chars_in_utf8_txt():
    raw = "TÒA ÁN NHÂN DÂN\x0cNỘI DUNG VỤ ÁN\x0bQUYẾT ĐỊNH chấp nhận ly hôn.\x1a".encode("utf-8")
    doc = parse_document(raw, "text/plain", SummaryConfig())
    assert [p.text for p in doc.paragraphs] == [
        "TÒA ÁN NHÂN DÂN",
        "NỘI DUNG VỤ ÁN",
        "QUYẾT ĐỊNH chấp nhận ly hôn.",
    ]


@pytest.mark.req("FR10.1")
def test_parser_rejoins_pdf_hard_wraps_removes_page_numbers_and_keeps_headings():
    raw = (
        "TÒA ÁN NHÂN DÂN HUYỆN X\n"
        "NHẬN THẤY\n"
        "Nguyên đơn trình bày hai vợ chồng chung sống hạnh phúc được một thời gian ngắn\n"
        "thì phát sinh mâu thuẫn do bất đồng quan điểm sống và không còn quan tâm đến\n"
        "2\n"
        "\x0c"
        "cuộc sống chung của nhau nữa nên yêu cầu giải quyết ly hôn.\n"
        "XÉT THẤY\n"
        "Hội đồng xét xử xét thấy yêu cầu khởi kiện của nguyên đơn có căn cứ chấp nhận.\n"
        "QUYẾT ĐỊNH\n"
        "1. Chấp nhận yêu cầu ly hôn.\n"
        "2. Buộc Ông A cấp dưỡng nuôi con 3000000 đồng mỗi tháng.\n"
    ).encode("utf-8")
    doc = parse_document(raw, "text/plain", SummaryConfig())
    texts = [p.text for p in doc.paragraphs]
    assert texts == [
        "TÒA ÁN NHÂN DÂN HUYỆN X",
        "NHẬN THẤY",
        "Nguyên đơn trình bày hai vợ chồng chung sống hạnh phúc được một thời gian ngắn thì phát sinh mâu thuẫn do bất đồng quan điểm sống và không còn quan tâm đến cuộc sống chung của nhau nữa nên yêu cầu giải quyết ly hôn.",
        "XÉT THẤY",
        "Hội đồng xét xử xét thấy yêu cầu khởi kiện của nguyên đơn có căn cứ chấp nhận.",
        "QUYẾT ĐỊNH",
        "1. Chấp nhận yêu cầu ly hôn.",
        "2. Buộc Ông A cấp dưỡng nuôi con 3000000 đồng mỗi tháng.",
    ]
    for p in doc.paragraphs:
        assert doc.normalized_text[p.char_start : p.char_end] == p.text


@pytest.mark.req("NFR10.3")
def test_release_live_interface_without_network_and_no_raw_logs():
    response, gateway = run()
    assert response.status == "PASS"
    assert response.provenance["mock"] is True
    assert response.provenance["physical_attempts"] == len(gateway.tasks)
    assert "inventory" in gateway.tasks and "verify" in gateway.tasks
    assert all("Nguyên đơn" not in str(e) for e in response.provenance["stages"])
    assert SummarizationResponse.model_validate(response.model_dump()) == response


@pytest.mark.req("FR10.6")
@pytest.mark.parametrize("defect", ["source", "incomplete", "omission"])
def test_blocking_issues_never_expose_summary(defect):
    response, _ = run(defect)
    assert response.status == "QA_FAILED"
    assert response.summary is None and response.sources == []


@pytest.mark.req("FR10.7-AC2")
def test_number_mutation_gets_exactly_one_scoped_repair_and_full_reverification():
    response, gateway = run("number")
    assert response.status == "PASS"
    assert gateway.tasks.count("repair") == 1
    assert gateway.tasks.count("verify") == 2
    assert "9999999" not in str(response.summary)


def test_repair_disabled_blocks_instead_of_returning_draft():
    response, gateway = run("number", max_repair_attempts=0)
    assert response.status == "QA_FAILED"
    assert "repair" not in gateway.tasks


@pytest.mark.req("FR10.3")
def test_long_plan_preserves_every_character_and_ids():
    cfg = SummaryConfig(batch_bytes=128)
    doc = identify_sections(parse_document(FIXTURE.read_bytes(), "text/plain", cfg))
    # The context allowance includes source IDs/offsets and sections, not just 128 text bytes.
    plan = plan_context(doc, cfg, fixed_prompt_bytes=cfg.context_tokens - cfg.output_tokens - cfg.safety_tokens - 512)
    assert plan.path == "LONG_PATH"
    for p in doc.paragraphs:
        refs = [r for b in plan.batches for r in b.sources if r.paragraph_id == p.paragraph_id]
        assert "".join(r.quote for r in refs) == p.text
        assert refs[0].start == 0 and refs[-1].end == len(p.text)
    response, _ = run(batch_bytes=128)
    assert response.status == "PASS"
    assert response.provenance["path"] == "FAST_PATH"


@pytest.mark.req("NFR10.2")
@pytest.mark.req("FR10.3-AC3")
def test_call_context_and_deadline_caps_fail_closed():
    with pytest.raises(SummaryError, match="DOCUMENT_LIMIT_EXCEEDED"):
        run(max_llm_calls=1)
    with pytest.raises(SummaryError, match="DOCUMENT_LIMIT_EXCEEDED"):
        run(context_tokens=1024)
    with pytest.raises(SummaryError, match="LLM_TIMEOUT"):
        Budget(SummaryConfig(deadline_seconds=0.000000001)).remaining()


def test_response_contract_cannot_bypass_gate():
    response, _ = run()
    value = response.model_dump()
    value["verification_report"]["verification_complete"] = False
    with pytest.raises(ValueError):
        SummarizationResponse.model_validate(value)
    value = copy.deepcopy(response.model_dump())
    value["status"] = "QA_FAILED"
    with pytest.raises(ValueError):
        SummarizationResponse.model_validate(value)


@pytest.mark.parametrize("name,status", [("response_pass.json", "PASS"), ("response_qa_failed.json", "QA_FAILED")])
def test_handoff_fixtures_match_canonical_response(name, status):
    value = json.loads((FIXTURE.parent / name).read_text(encoding="utf-8"))
    response = SummarizationResponse.model_validate(value)
    assert response.status == status and response.provenance["mock"] is True


def test_evaluation_bypass_cannot_be_used_by_production():
    with pytest.raises(ValueError, match="evaluation-only"):
        SummarizationService(FakeJsonGateway()).run(FIXTURE.read_bytes(), "text/plain", experiment="B")


@pytest.mark.req("FR10.1")
def test_text_pdf_and_scan_rejection_with_real_parser():
    fitz = pytest.importorskip("fitz")
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 50), "Court judgment text 3000000")
        raw = pdf.tobytes()
    parsed = parse_document(raw, "application/pdf", SummaryConfig())
    assert "3000000" in parsed.normalized_text
    with fitz.open() as pdf:
        page = pdf.new_page()
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 10, 10), False)
        page.insert_image(page.rect, pixmap=pix)
        with pytest.raises(SummaryError, match="OCR_REQUIRED"):
            parse_document(pdf.tobytes(), "application/pdf", SummaryConfig())
