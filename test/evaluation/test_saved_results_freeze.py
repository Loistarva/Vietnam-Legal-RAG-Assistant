"""Read-only scoring checks saved Test results against the freeze that produced them.

From FR3.2 (Top-10 + MMR) on, ``docs/test_run_config_freeze.json`` locks a new reranking
config, while the saved Test30 results were made under freeze v1 (rerank Top-5). The config
hashes must come from the commit that saved the results, not from the working tree.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from evaluation import test_run_freeze as freeze

CONSUMED_ID = freeze.load_consumed_test_sets()[0]["test_ids"][0]
METHODS = ("bm25", "dense", "hybrid", "hybrid_reranker")


def _write(path: Path, value) -> Path:
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def inputs(tmp_path: Path) -> dict:
    queries = [{"id": CONSUMED_ID, "question": "Điều kiện kết hôn là gì?", "split": "test"}]
    gold = [{"id": CONSUMED_ID, "split": "test", "gold_context_ids": ["c1"],
             "gold_context_ids_confirmed": True}]
    chunks = tmp_path / "chunks.jsonl"
    chunks.write_text('{"chunk_id": "c1"}\n', encoding="utf-8")
    paths = {
        "queries": _write(tmp_path / "queries_test.json", queries),
        "gold": _write(tmp_path / "ground_truth.json", gold),
        "chunks": chunks,
        "results": _write(tmp_path / "hybrid_reranker_test.json", []),
    }
    for name, reranking_sha in (("v1", "rerank-top5"), ("current", "rerank-top10")):
        folder = tmp_path / name
        folder.mkdir()
        _write(folder / "test_questions_freeze.json", {
            "sha256": freeze._canonical_sha256(queries),
            "test_ids": [CONSUMED_ID], "question_count": 1,
        })
        _write(folder / "test_gold_freeze.json", {
            "sha256": freeze._canonical_sha256({"questions": queries, "test_ground_truth": gold}),
            "test_ids": [CONSUMED_ID], "test_question_count": 1,
        })
        _write(folder / "test_run_config_freeze.json", {
            "methods": list(METHODS), "top_k": 10,
            "sha256": {"corpus": freeze._file_sha256(chunks), "retrieval_config": "retrieval",
                       "reranking_config": reranking_sha},
        })
        paths[name] = folder
    return paths


@pytest.fixture
def git(monkeypatch) -> dict:
    """Results saved at commit ``results-commit`` with the v1 (Top-5) reranking config."""
    calls: dict = {}
    blobs = {"retrieval/config.yaml": "retrieval", "reranking/config.yaml": "rerank-top5"}
    monkeypatch.setattr(freeze, "_last_commit", lambda path: "results-commit")

    def blob(commit, relative_path):
        assert commit == "results-commit"
        return blobs[relative_path]

    def committed(paths):
        calls["committed"] = list(paths)
        return "head-commit"

    monkeypatch.setattr(freeze, "_git_blob_sha256", blob)
    monkeypatch.setattr(freeze, "_require_committed", committed)
    return calls


def _verify(inputs, freeze_dir):
    return freeze.verify_saved_test_results(
        inputs["queries"], inputs["gold"], inputs["chunks"], inputs["results"], 10, METHODS,
        freeze_dir=freeze_dir,
    )


@pytest.mark.req("FR3.2-AC11")
def test_saved_results_match_the_freeze_that_produced_them(inputs, git):
    # A consumed Test set passes: scoring saved results reruns nothing, so D-12 does not apply.
    assert _verify(inputs, inputs["v1"]) == "results-commit"
    assert inputs["results"] in git["committed"]
    assert inputs["v1"] / "test_run_config_freeze.json" in git["committed"]


@pytest.mark.req("FR3.2-AC11")
def test_saved_v1_results_do_not_match_the_current_freeze(inputs, git, monkeypatch):
    # The working tree already holds the Top-10 config; it must not be what gets hashed.
    monkeypatch.setattr(freeze, "_file_sha256", _hash_working_tree_as_current(freeze._file_sha256))
    with pytest.raises(ValueError, match="reranking_config"):
        _verify(inputs, inputs["current"])
    assert _verify(inputs, inputs["v1"]) == "results-commit"


def _hash_working_tree_as_current(original):
    def file_sha256(path: Path) -> str:
        if path.name == "config.yaml":
            return "rerank-top10"
        return original(path)
    return file_sha256


def test_v1_freeze_archive_is_the_default():
    assert freeze.V1_FREEZE_DIR == freeze.ROOT / "docs" / "freezes" / "v1_28docs"
    for name in ("test_questions_freeze.json", "test_gold_freeze.json", "test_run_config_freeze.json"):
        assert (freeze.V1_FREEZE_DIR / name).is_file()
