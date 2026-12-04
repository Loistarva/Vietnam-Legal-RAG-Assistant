"""D-12 on every entry point that can run retrieval or a model on Test rows.

The fixture rows reuse a consumed Test ID under a Dev-looking file name and ``split`` label,
so the guard must work from the ID registry, not from naming.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from evaluation import test_run_freeze as freeze
from evaluation import zero_shot
from retrieval import run_dev_retrieval
from scripts import precompute_test30_retrieval as precompute
from scripts import run_retrieval

CONSUMED_ID = freeze.load_consumed_test_sets()[0]["test_ids"][0]


def _rows(qid: str) -> list[dict]:
    return [{"id": qid, "question": "Điều kiện kết hôn là gì?", "as_of_date": "2026-01-01", "split": "dev"}]


@pytest.fixture
def disguised_file(tmp_path: Path) -> Path:
    path = tmp_path / "queries_dev_extra.json"
    path.write_text(json.dumps(_rows(CONSUMED_ID), ensure_ascii=False), encoding="utf-8")
    return path


@pytest.mark.req("FR3.2-AC11")
def test_helper_refuses_consumed_id_and_allows_fresh_id():
    with pytest.raises(ValueError, match="D-12"):
        freeze.require_queries_not_consumed(_rows(CONSUMED_ID))
    freeze.require_queries_not_consumed(_rows("DEV_FRESH_001"))
    freeze.require_queries_not_consumed([{"query_id": "DEV_FRESH_002"}, "plain text row"])


@pytest.mark.req("FR3.2-AC11")
def test_helper_refuses_whole_frozen_test_file():
    queries = json.loads((freeze.ROOT / "data/benchmark/queries_test.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="D-12"):
        freeze.require_queries_not_consumed(queries)


@pytest.mark.req("FR3.2-AC11")
def test_run_retrieval_refuses_consumed_ids_even_with_allow_flag(disguised_file):
    with pytest.raises(run_retrieval.InputError, match="D-12"):
        run_retrieval.read_queries(disguised_file, allow_test_split=True)


@pytest.mark.req("FR3.2-AC11")
def test_dev_retrieval_refuses_consumed_ids(disguised_file):
    with pytest.raises(ValueError, match="D-12"):
        run_dev_retrieval.read_queries(disguised_file)


@pytest.mark.req("FR3.2-AC11")
def test_zero_shot_refuses_consumed_ids_before_gateway(disguised_file, tmp_path, monkeypatch):
    def no_gateway(*args, **kwargs):
        raise AssertionError("gateway must not be built for a consumed Test set")

    monkeypatch.setattr(zero_shot, "QwenGateway", no_gateway)
    with pytest.raises(ValueError, match="D-12"):
        zero_shot.run_benchmark(disguised_file, tmp_path / "out.jsonl", split="test")
    assert not (tmp_path / "out.jsonl").exists()


@pytest.mark.req("FR3.2-AC11")
def test_test30_precompute_run_phase_refuses_consumed_set(tmp_path, monkeypatch):
    monkeypatch.setattr(precompute, "check_inputs", lambda paths: (_rows(CONSUMED_ID), {}))

    def no_git(*args, **kwargs):
        raise AssertionError("D-12 must stop the phase before approval or git checks")

    monkeypatch.setattr(precompute, "git_state", no_git)
    with pytest.raises(precompute.PrecomputeError, match="D-12"):
        precompute.run_phase(precompute.Inputs(), tmp_path / "out", tmp_path / "approval.json",
                             None, reranked=False)


@pytest.mark.req("FR3.2-AC11")
def test_read_only_scoring_skips_d12_but_rerun_path_keeps_it(monkeypatch):
    monkeypatch.setattr(freeze, "check_test_freeze_hashes", lambda *args: freeze.load_consumed_test_sets()[0]["questions_sha256"])
    monkeypatch.setattr(freeze, "_require_committed", lambda paths: "abc123")
    args = (Path("q"), Path("g"), Path("c"), Path("r"), Path("k"), 10, ("bm25",))
    assert freeze.verify_test_run(*args, require_unconsumed=False) == "abc123"
    with pytest.raises(ValueError, match="D-12"):
        freeze.verify_test_run(*args)
