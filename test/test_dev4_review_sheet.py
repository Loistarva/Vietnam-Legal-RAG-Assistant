import pytest

from scripts.audit_dev4_review_sheet import audit, expected_summary

pytestmark = pytest.mark.req("FR9.6")


def test_stale_gold_sheet_requires_reexport_without_signing_for_reviewer():
    item = {"question": "Synthetic", "as_of_date": "2026-12-01", "reference_answer": "Current",
            "gold_citations": [{"doc_key": "law", "article": "8"}], "annotation": {"annotator_a": "Dev4"}}
    sheet = {"Ma_ID_Khong_Sua": "Q", "Nhiệm vụ": "1 - Duyệt chính", "Câu hỏi": "Synthetic",
             "Ngày áp dụng": "2026-12-01", "Điều luật trích dẫn & Ý chính gợi ý": "Old reference"}
    report = audit([sheet], {"Q": item}, {})
    assert report[0]["technical_status"] == "REEXPORT_REQUIRED"
    assert report[0]["human_legal_review"] == "PENDING"
    sheet["Điều luật trích dẫn & Ý chính gợi ý"] = expected_summary(item, {})
    assert audit([sheet], {"Q": item}, {})[0]["technical_status"] == "CONSISTENT_WITH_DRAFT"
