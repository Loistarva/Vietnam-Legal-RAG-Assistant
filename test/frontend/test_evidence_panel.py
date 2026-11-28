from unittest.mock import MagicMock, patch

import pytest

# Use the real package when installed. Only stub the optional import in a scoped
# context on lightweight environments; never replace Streamlit process-wide.
try:
    from frontend.components import evidence_panel
except ModuleNotFoundError as exc:
    if exc.name != "streamlit":
        raise
    with patch.dict("sys.modules", {"streamlit": MagicMock()}):
        from frontend.components import evidence_panel
from generation.prompt_builder import format_effectivity_at_as_of_date  # noqa: E402
from schemas.models import EvidenceItem  # noqa: E402


@pytest.mark.req("FR4.3-AC2")
@pytest.mark.parametrize(
    ("as_of_date", "expected"),
    [
        ("1987-01-02", "Chưa có hiệu lực"),
        ("1987-01-03", "Còn hiệu lực"),
        ("1995-06-01", "Còn hiệu lực"),
        ("2001-01-01", "Hết hiệu lực"),
    ],
)
def test_evidence_panel_labels_historical_effectivity(monkeypatch, as_of_date, expected):
    streamlit = MagicMock()
    monkeypatch.setattr(evidence_panel, "st", streamlit)

    evidence_panel.render_evidence_panel({
        "as_of_date": as_of_date,
        "citations": [{"evidence_index": 1}],
        "evidence": [{
            "evidence_index": 1,
            "document_title": "Luật Hôn nhân và Gia đình 1986",
            "effective_from": "1987-01-03",
            "effective_to": "2001-01-01",
            "validity_status": "Hết hiệu lực",
        }],
    })

    streamlit.caption.assert_any_call(f"Hiệu lực tại {as_of_date}: {expected}")
    streamlit.caption.assert_any_call("Hiệu lực: 1987-01-03 → 2001-01-01")
    streamlit.caption.assert_any_call("Tình trạng hiện nay: Hết hiệu lực")


@pytest.mark.req("FR4.3-AC2")
@pytest.mark.parametrize(
    ("effective_from", "effective_to", "as_of_date", "expected_status", "expected_prompt_prefix"),
    [
        ("2015-01-01", None, "2010-06-01", "Chưa có hiệu lực", "Chưa có hiệu lực tại 2010-06-01"),
        ("2015-01-01", None, "2015-01-01", "Còn hiệu lực", "Còn hiệu lực tại 2015-01-01"),
        (None, "2020-01-01", "2015-01-01", "Còn hiệu lực", "Còn hiệu lực tại 2015-01-01"),
        (None, "2020-01-01", "2020-01-01", "Hết hiệu lực", "Hết hiệu lực tại 2020-01-01"),
        (None, None, "2015-01-01", "Chưa đủ dữ liệu", "Chưa đủ mốc ngày hiệu lực tại 2015-01-01"),
    ],
)
def test_evidence_panel_and_prompt_builder_effectivity_parity(
    monkeypatch,
    effective_from,
    effective_to,
    as_of_date,
    expected_status,
    expected_prompt_prefix,
):
    item_dict = {
        "evidence_index": 1,
        "document_title": "Văn bản mẫu",
        "effective_from": effective_from,
        "effective_to": effective_to,
        "validity_status": "Còn hiệu lực",
    }
    assert evidence_panel._effectivity_at(item_dict, as_of_date) == expected_status

    ev_item = EvidenceItem(
        evidence_index=1,
        chunk_id="doc_art_1_clause_1_chunk_1",
        parent_clause_id="doc_art_1_clause_1",
        document_id="doc",
        document_title="Văn bản mẫu",
        article_id="doc_art_1",
        clause_id="doc_art_1_clause_1",
        content="Nội dung quy định.",
        validity_status="Còn hiệu lực",
        effective_from=effective_from,
        effective_to=effective_to,
    )
    assert format_effectivity_at_as_of_date(ev_item, as_of_date).startswith(expected_prompt_prefix)

    if effective_from or effective_to:
        streamlit = MagicMock()
        monkeypatch.setattr(evidence_panel, "st", streamlit)
        evidence_panel.render_evidence_panel({
            "as_of_date": as_of_date,
            "citations": [{"evidence_index": 1}],
            "evidence": [item_dict],
        })
        expected_range = f"{effective_from or '...'} → {effective_to or 'chưa hết hiệu lực'}"
        streamlit.caption.assert_any_call(f"Hiệu lực tại {as_of_date}: {expected_status}")
        streamlit.caption.assert_any_call(f"Hiệu lực: {expected_range}")
