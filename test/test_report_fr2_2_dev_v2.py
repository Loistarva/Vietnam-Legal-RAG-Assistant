"""Offline checks for scripts/report_fr2_2_dev_v2.py; the full run needs chunks_v3.jsonl (not in git)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from scripts.report_fr2_2_dev_v2 import measure, read_rows


class _Extractor:
    def __init__(self, outputs):
        self.outputs = outputs

    def extract(self, question):
        ids, rule, skipped = self.outputs[question]
        filters = SimpleNamespace(document_ids=ids) if ids else None
        return SimpleNamespace(metadata_filters=filters, trace={
            "rules": [rule] if rule else [], "skipped": skipped, "text_versions_added": 0})


@pytest.mark.req("FR2.2-AC13")
def test_measure_counts_filters_that_keep_or_drop_gold():
    rows = [
        {"id": "A", "question": "a", "gold_citations": [{"doc_key": "k1"}]},
        {"id": "B", "question": "b", "gold_citations": [{"doc_key": "k2"}]},
        {"id": "C", "question": "c", "gold_citations": [{"doc_key": "k1"}]},
    ]
    extractor = _Extractor({"a": (["d1"], 1, None), "b": (["d1"], 2, None), "c": ([], 2, "ambiguous_document")})
    result = measure(extractor, rows, {"k1": "d1", "k2": "d2"})
    assert [row[0] for row in result["kept"]] == ["A"]
    assert [row[0] for row in result["dropped"]] == ["B"]
    assert result["counts"]["no_document_filter"] == 1
    assert result["counts"]["skipped:ambiguous_document"] == 1


def test_refuses_test_files_and_non_dev_rows(tmp_path):
    with pytest.raises(ValueError, match="Test file"):
        read_rows(tmp_path / "test_positive.jsonl")
    path = tmp_path / "dev_positive.jsonl"
    path.write_text(json.dumps({"id": "X", "split": "test"}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="split = dev"):
        read_rows(path)
