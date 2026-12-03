import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest

from evaluation import test_run_freeze as freeze
from scripts.run_final_test import (
    ALL_METHODS,
    CHUNKS_PATH,
    GROUND_TRUTH_PATH,
    QUERIES_TEST_PATH,
    main,
)

FROZEN_INPUTS = (
    QUERIES_TEST_PATH,
    GROUND_TRUTH_PATH,
    CHUNKS_PATH,
    freeze.ROOT / "retrieval" / "config.yaml",
    freeze.ROOT / "reranking" / "config.yaml",
    10,
    ALL_METHODS,
)


class RunFinalTestOrchestrationTest(unittest.TestCase):
    def test_defaults_elasticsearch_url_for_retrieval_commands(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with patch("sys.argv", [
                "run_final_test.py",
                "--results", str(root / "results" / "hybrid_reranker_test.json"),
                "--metrics", str(root / "metrics" / "hybrid_reranker_test_metrics.json"),
            ]), patch.dict("os.environ", {}, clear=True), patch(
                "scripts.run_final_test.subprocess.run"
            ) as run, patch(
                "scripts.run_final_test.verify_test_run", return_value="locked-commit"
            ):
                main()

        calls = [call.args[0] for call in run.call_args_list]
        for command in calls[:2]:
            self.assertEqual(
                command[command.index("--elasticsearch-url") + 1],
                "http://localhost:9200",
            )

    def test_baseline_and_final_test_help_work_when_run_as_scripts(self):
        root = Path(__file__).resolve().parents[1]
        scripts = (
            "run_baselines.py",
            "run_final_test.py",
            "run_final_test_metrics.py",
        )

        with tempfile.TemporaryDirectory() as working_directory:
            for script in scripts:
                with self.subTest(script=script):
                    result = subprocess.run(
                        [sys.executable, str(root / "scripts" / script), "--help"],
                        cwd=working_directory,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        check=False,
                    )

                    self.assertEqual(result.returncode, 0, result.stderr)
                    expected_description = (
                        "Chấm" if script == "run_final_test_metrics.py" else "Chạy"
                    )
                    self.assertIn(expected_description, result.stdout)

    def test_runs_three_retrieval_baselines_reranker_and_all_metrics(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            results_path = root / "results" / "hybrid_reranker_test.json"
            metrics_path = root / "metrics" / "hybrid_reranker_test_metrics.json"
            with patch("sys.argv", [
                "run_final_test.py",
                "--results", str(results_path),
                "--metrics", str(metrics_path),
            ]), patch("scripts.run_final_test.subprocess.run") as run:
                with patch("scripts.run_final_test.verify_test_run", return_value="locked-commit"):
                    main()

        calls = [call.args[0] for call in run.call_args_list]
        self.assertEqual(len(calls), 2 + len(ALL_METHODS))
        baseline = calls[0]
        self.assertIn("retrieval.run_dev_retrieval", baseline)
        self.assertEqual(baseline[baseline.index("--output-prefix") + 1], "test")

        reranker = calls[1]
        self.assertIn("run_retrieval.py", reranker[1])
        self.assertEqual(reranker[reranker.index("--retriever") + 1], "hybrid")
        self.assertEqual(reranker[reranker.index("--reranker") + 1], "cross_encoder")

        scored_methods = [
            call[call.index("--method") + 1] for call in calls[2:]
        ]
        self.assertEqual(scored_methods, list(ALL_METHODS))


class TestRunFreezeTest(unittest.TestCase):
    def test_file_hash_is_independent_of_windows_line_endings(self):
        from evaluation.test_run_freeze import _file_sha256

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "config.txt"
            path.write_bytes(b"first line\r\nsecond line\r\n")
            windows_hash = _file_sha256(path)
            path.write_bytes(b"first line\nsecond line\n")
            linux_hash = _file_sha256(path)

        self.assertEqual(windows_hash, linux_hash)

    @pytest.mark.req("NFR4.1")
    def test_committed_freeze_manifests_match_current_test_inputs(self):
        manifest = json.loads(freeze.QUESTIONS_MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(freeze.check_test_freeze_hashes(*FROZEN_INPUTS), manifest["sha256"])

    def test_preflight_rejects_empty_gold_before_retrieval(self):
        from evaluation.test_run_freeze import verify_test_run

        queries = json.loads(QUERIES_TEST_PATH.read_text(encoding="utf-8"))
        ground_truth = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
        test_ids = {query["id"] for query in queries}
        test_gold = next(row for row in ground_truth if row["id"] in test_ids)
        test_gold["gold_context_ids"] = []
        test_gold["gold_context_ids_confirmed"] = False

        with tempfile.TemporaryDirectory() as temp_dir:
            ground_truth_path = Path(temp_dir) / "ground_truth.json"
            ground_truth_path.write_text(json.dumps(ground_truth), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "gold_context_ids thiếu"):
                verify_test_run(
                    QUERIES_TEST_PATH,
                    ground_truth_path,
                    CHUNKS_PATH,
                    Path(__file__).resolve().parents[1] / "retrieval" / "config.yaml",
                    Path(__file__).resolve().parents[1] / "reranking" / "config.yaml",
                    10,
                    ALL_METHODS,
                )


@pytest.mark.req("FR3.2-AC11")
def test_verify_test_run_refuses_official_test30_before_git():
    with patch.object(freeze, "_require_committed") as git_check:
        with pytest.raises(ValueError, match="D-12") as exc:
            freeze.verify_test_run(*FROZEN_INPUTS)
        assert "test30_v1" in str(exc.value)
        git_check.assert_not_called()


@pytest.fixture
def registry_path(tmp_path, monkeypatch):
    path = tmp_path / "consumed_test_sets.json"
    monkeypatch.setattr(freeze, "CONSUMED_TEST_SETS", path)
    return path


@pytest.fixture
def consumed_set(registry_path):
    entry = {
        "test_set": "fixture_v1",
        "questions_sha256": "a" * 64,
        "test_ids": [f"fixture_{i}" for i in range(6)],
        "consumed_by": ["fixture_run"],
        "decision": "D-12",
        "consumed_at": "2026-11-28",
    }
    registry_path.write_text(
        json.dumps({"schema": "consumed_test_sets_v1", "note": "Fixture", "sets": [entry]}),
        encoding="utf-8",
    )
    return entry


@pytest.mark.req("FR3.2-AC11")
def test_missing_registry_is_refused(registry_path):
    with pytest.raises(ValueError, match="Không đọc được"):
        freeze.require_test_set_not_consumed("b" * 64)


@pytest.mark.req("FR3.2-AC11")
@pytest.mark.parametrize("registry", [
    [],
    {"schema": "other", "sets": []},
    {"schema": "consumed_test_sets_v1", "sets": {}},
    {"schema": "consumed_test_sets_v1", "sets": [{}]},
])
def test_malformed_registry_is_refused(registry_path, registry):
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    with pytest.raises(ValueError, match="không đúng định dạng"):
        freeze.load_consumed_test_sets()


@pytest.mark.req("FR3.2-AC11")
def test_consumed_hash_is_refused(consumed_set):
    with pytest.raises(ValueError, match="D-12") as exc:
        freeze.require_test_set_not_consumed(consumed_set["questions_sha256"])
    assert "fixture_v1 đã dùng cho lượt official" in str(exc.value)


@pytest.mark.req("FR3.2-AC11")
def test_overlapping_ids_are_refused(consumed_set):
    with pytest.raises(ValueError, match="D-12") as exc:
        freeze.require_test_set_not_consumed("b" * 64, iter(consumed_set["test_ids"]))
    message = str(exc.value)
    assert "fixture_v1 đã dùng cho lượt official" in message
    assert all(qid in message for qid in consumed_set["test_ids"][:5])
    assert consumed_set["test_ids"][5] not in message


@pytest.mark.req("FR3.2-AC11")
def test_verify_returns_commit_when_registry_lists_only_unrelated_set(consumed_set):
    with patch.object(freeze, "_require_committed", return_value="locked-commit"):
        assert freeze.verify_test_run(*FROZEN_INPUTS) == "locked-commit"


if __name__ == "__main__":
    unittest.main()
