"""Offline checks for scripts/report_fr1_4_ac3.py (SRS 2.4.0 FR1.4-AC3); the live run needs ES and Qdrant."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.report_fr1_4_ac3 import abstention_source, read_out_of_scope_rows, refusal_source, run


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
    rows = [_row(i) for i in range(1, 20)]
    with pytest.raises(ValueError, match="Expected 20"):
        run(_args(_write(tmp_path / "dev_negative.jsonl", rows)))


def _row(number: int, route: str = "legal_out_of_scope") -> dict:
    return {"id": f"V2_DEV_NEG_{number:03d}", "split": "dev", "expected_route": route, "question": "q"}


@pytest.fixture
def no_backend(monkeypatch):
    """The population checks must fail before the release is loaded or any backend starts."""
    def fail(*_args, **_kwargs):
        raise AssertionError("backend started before the population check")
    monkeypatch.setattr("scripts.report_fr1_4_ac3.load_release", fail)
    monkeypatch.setattr("scripts.report_fr1_4_ac3.build_pipeline", fail)


@pytest.mark.req("FR1.4-AC3")
@pytest.mark.parametrize("ids", [[1] * 20, list(range(1, 20)) + [1]], ids=["one_id_20_times", "19_distinct_ids"])
def test_twenty_rows_with_a_repeated_id_are_refused(tmp_path, no_backend, ids):
    rows = [_row(i) for i in ids]
    with pytest.raises(ValueError, match="Duplicate query IDs: \\['V2_DEV_NEG_001'\\]"):
        run(_args(_write(tmp_path / "dev_negative.jsonl", rows)))


def test_an_id_repeated_outside_the_out_of_scope_rows_is_refused(tmp_path, no_backend):
    rows = [_row(i) for i in range(1, 21)] + [_row(1, route="legal_in_scope")]
    with pytest.raises(ValueError, match="Duplicate query IDs"):
        run(_args(_write(tmp_path / "dev_negative.jsonl", rows)))


@pytest.mark.parametrize("foreign", ["V2_DEV_POS_001", "NEG_DEV_001", None])
def test_ids_outside_dev_v2_negative_are_refused(tmp_path, no_backend, foreign):
    rows = [_row(i) for i in range(1, 20)] + [{**_row(20), "id": foreign}]
    with pytest.raises(ValueError, match="Expected V2_DEV_NEG_ query IDs"):
        run(_args(_write(tmp_path / "dev_negative.jsonl", rows)))


def test_twenty_distinct_dev_ids_pass_the_population_check(tmp_path):
    rows = [_row(i) for i in range(1, 21)] + [_row(21, route="legal_in_scope")]
    picked = read_out_of_scope_rows(_write(tmp_path / "dev_negative.jsonl", rows))
    assert [row["id"] for row in picked] == [f"V2_DEV_NEG_{i:03d}" for i in range(1, 21)]
