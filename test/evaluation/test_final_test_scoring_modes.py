"""run_final_test.py scores the artifacts it just wrote; historical rescoring stays separate.

Only git is stubbed (files under tmp_path cannot be committed). Freeze manifests, config and
corpus hashes, the D-12 registry and the result provenance checks run for real.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from embedding.vector_store import chunk_file_sha256
from evaluation import test_run_freeze as freeze
from scripts import run_final_test, run_final_test_metrics

NEW_TEST_ID = "TV2_FRESH_001"  # not in docs/freezes/consumed_test_sets.json
AS_OF = "2026-01-01"


def _write(path: Path, value) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def frozen_v2(tmp_path, monkeypatch) -> dict:
    """A Test set that is frozen in the active manifests but not consumed yet."""
    queries = [{"id": NEW_TEST_ID, "question": "Điều kiện kết hôn là gì?", "split": "test",
                "as_of_date": AS_OF}]
    gold = [{"id": NEW_TEST_ID, "split": "test", "gold_context_ids": ["c1"],
             "gold_context_ids_confirmed": True}]
    paths = {
        "queries": _write(tmp_path / "queries_test.json", queries),
        "gold": _write(tmp_path / "ground_truth.json", gold),
        "chunks": tmp_path / "chunks.jsonl",
        "retrieval_config": tmp_path / "retrieval.yaml",
        "reranking_config": tmp_path / "reranking.yaml",
    }
    paths["chunks"].write_text('{"chunk_id": "c1", "parent_clause_id": "p1"}\n', encoding="utf-8")
    paths["retrieval_config"].write_text("retrieval_top_k: 50\n", encoding="utf-8")
    paths["reranking_config"].write_text("rerank_output_k: 10\n", encoding="utf-8")
    manifests = tmp_path / "docs"
    monkeypatch.setattr(freeze, "QUESTIONS_MANIFEST", _write(manifests / "test_questions_freeze.json", {
        "sha256": freeze._canonical_sha256(queries), "test_ids": [NEW_TEST_ID], "question_count": 1,
    }))
    monkeypatch.setattr(freeze, "GOLD_MANIFEST", _write(manifests / "test_gold_freeze.json", {
        "sha256": freeze._canonical_sha256({"questions": queries, "test_ground_truth": gold}),
        "test_ids": [NEW_TEST_ID], "test_question_count": 1,
    }))
    monkeypatch.setattr(freeze, "RUN_CONFIG_MANIFEST", _write(manifests / "test_run_config_freeze.json", {
        "methods": list(run_final_test.ALL_METHODS), "top_k": 10,
        "sha256": {name: freeze._file_sha256(paths[name])
                   for name in ("retrieval_config", "reranking_config")}
        | {"corpus": freeze._file_sha256(paths["chunks"])},
    }))
    monkeypatch.setattr(freeze, "_require_committed", lambda paths_: "head-commit")
    return paths


def _envelopes(method: str, chunks: Path) -> list[dict]:
    return [{
        "query_id": NEW_TEST_ID,
        "query": "Điều kiện kết hôn là gì?",
        "retriever": method,
        "top_k": 10,
        "config": {"top_k": 10, "as_of_date": AS_OF,
                   "retriever": {"backend": method, "corpus_sha256": chunk_file_sha256(chunks)}},
        "results": [{"chunk_id": "c1", "parent_clause_id": "p1", "rank": 1}],
    }]


def _fake_subprocess(chunks: Path):
    """Write retrieval artifacts like the real commands; run the real metrics script in-process."""
    def run(command, cwd=None, check=False):
        if "retrieval.run_dev_retrieval" in command:
            output_dir = Path(command[command.index("--output-dir") + 1])
            for method in ("bm25", "dense", "hybrid"):
                _write(output_dir / f"test_{method}.json", _envelopes(method, chunks))
        elif str(command[1]).endswith("run_retrieval.py"):
            _write(Path(command[command.index("--output") + 1]), _envelopes("hybrid_reranker", chunks))
        elif str(command[1]).endswith("run_final_test_metrics.py"):
            with patch("sys.argv", ["run_final_test_metrics.py", *command[2:]]):
                run_final_test_metrics.main()
        else:
            raise AssertionError(f"unexpected command: {command}")
    return run


@pytest.mark.req("FR3.2-AC11")
def test_final_test_run_scores_the_artifacts_it_just_wrote(frozen_v2, tmp_path):
    results = tmp_path / "results" / "hybrid_reranker_test.json"
    metrics = tmp_path / "metrics" / "hybrid_reranker_test_metrics.json"
    argv = [
        "run_final_test.py",
        "--queries", str(frozen_v2["queries"]),
        "--ground-truth", str(frozen_v2["gold"]),
        "--chunks", str(frozen_v2["chunks"]),
        "--results", str(results),
        "--metrics", str(metrics),
        "--retrieval-config", str(frozen_v2["retrieval_config"]),
        "--reranking-config", str(frozen_v2["reranking_config"]),
    ]
    with patch("sys.argv", argv), patch.object(run_final_test.subprocess, "run",
                                               side_effect=_fake_subprocess(frozen_v2["chunks"])):
        run_final_test.main()

    for method in run_final_test.ALL_METHODS:
        path = metrics if method == "hybrid_reranker" else metrics.with_name(f"{method}_test_metrics.json")
        report = json.loads(path.read_text(encoding="utf-8"))
        assert report["scoring_mode"] == "fresh_run"
        assert report["test_freeze_dir"] == "docs"
        assert report["test_run_commit"] == "head-commit"
        assert report["evaluation_config"]["method"] == method


@pytest.mark.req("FR3.2-AC11")
def test_fresh_run_mode_refuses_a_consumed_test_set(tmp_path):
    # Fresh-run scoring is for a run that just passed preflight; Test 30 v1 is consumed (D-12),
    # so its saved results can only be rescored against the freeze that produced them.
    metrics = tmp_path / "metrics.json"
    argv = ["run_final_test_metrics.py", "--fresh-run", "--metrics", str(metrics)]
    with patch("sys.argv", argv), patch.object(freeze, "_require_committed", return_value="head"):
        with pytest.raises(ValueError, match="D-12"):
            run_final_test_metrics.main()
    assert not metrics.exists()


def test_config_overrides_are_only_for_fresh_runs(tmp_path, capsys):
    argv = ["run_final_test_metrics.py", "--retrieval-config", str(tmp_path / "r.yaml")]
    with patch("sys.argv", argv), pytest.raises(SystemExit) as exc:
        run_final_test_metrics.main()
    assert exc.value.code == 2
    assert "--fresh-run" in capsys.readouterr().err
