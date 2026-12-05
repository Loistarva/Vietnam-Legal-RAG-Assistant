"""Offline checks for scripts/report_fr1_4_ac3.py (SRS 2.4.0 FR1.4-AC3); the live run needs ES and Qdrant."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.report_fr1_4_ac3 import abstention_source, refusal_source, run


@pytest.mark.req("FR1.4-AC3")
@pytest.mark.parametrize(
    "error_code,source,expected",
    [
        ("ROUTE_POLICY", None, "router"),
        ("LOW_CONFIDENCE", "confidence_filter", "confidence_filter"),
        ("RETRIEVAL_EMPTY", "confidence_filter", "confidence_filter"),
        # A model or Grounding Gate abstention happens after Generation: not a refusal before it.
        ("LOW_CONFIDENCE", "model", "not_refused"),
        (None, "grounding_gate", "not_refused"),
        (None, None, "not_refused"),
    ],
)
def test_refusal_source_counts_only_router_and_confidence_filter(error_code, source, expected):
    assert refusal_source(SimpleNamespace(error_code=error_code), source) == expected


def test_abstention_source_is_read_from_the_pipeline_record():
    assert abstention_source(SimpleNamespace(rag=None)) is None
    record = SimpleNamespace(abstention_source="confidence_filter")
    assert abstention_source(SimpleNamespace(rag=SimpleNamespace(record=record))) == "confidence_filter"


def _args(path: Path) -> argparse.Namespace:
    return argparse.Namespace(dev_negative=path)


def _write(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    return path


def test_refuses_a_test_split_file_before_reading_it(tmp_path):
    with pytest.raises(ValueError, match="Test file"):
        run(_args(tmp_path / "test_negative.jsonl"))


def test_rejects_rows_outside_the_dev_split(tmp_path):
    rows = [{"id": "X", "split": "test", "expected_route": "legal_out_of_scope", "question": "q"}]
    with pytest.raises(ValueError, match="split = dev"):
        run(_args(_write(tmp_path / "dev_negative.jsonl", rows)))


def test_requires_exactly_twenty_out_of_scope_rows(tmp_path):
    rows = [{"id": f"X{i}", "split": "dev", "expected_route": "legal_out_of_scope", "question": "q"}
            for i in range(19)]
    with pytest.raises(ValueError, match="Expected 20"):
        run(_args(_write(tmp_path / "dev_negative.jsonl", rows)))
