"""Unit tests for scripts/precompute_dev30_retrieval.py (copy beside repo tests)."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pytest

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = Path(__file__).resolve().parents[1]
for directory in (REPO_ROOT, REPO_ROOT / "scripts", SCRIPT_DIR):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

import precompute_dev30_retrieval as pipeline
from orchestration.rag_pipeline import PrecomputedRerankedSource
from reranking.reranker import RerankerConfig, candidate_text


class NewlineHashTests(unittest.TestCase):
    def test_normalized_hash_is_stable_for_lf_crlf_and_bare_cr(self):
        lf = b"line 1\nline 2\n"
        crlf = b"line 1\r\nline 2\r\n"
        bare_cr = b"line 1\rline 2\r"
        expected = pipeline.normalized_bytes_sha256(lf)
        self.assertEqual(pipeline.normalized_bytes_sha256(crlf), expected)
        self.assertEqual(pipeline.normalized_bytes_sha256(bare_cr), expected)
        self.assertNotEqual(pipeline.sha256_bytes(lf), pipeline.sha256_bytes(crlf))

    def test_normalized_file_hash_matches_across_newline_styles(self):
        with tempfile.TemporaryDirectory() as directory:
            lf_path = Path(directory) / "lf.txt"
            crlf_path = Path(directory) / "crlf.txt"
            lf_path.write_bytes(b"line 1\nline 2\n")
            crlf_path.write_bytes(b"line 1\r\nline 2\r\n")
            self.assertEqual(
                pipeline.normalized_file_sha256(lf_path),
                pipeline.normalized_file_sha256(crlf_path),
            )
            self.assertNotEqual(pipeline.sha256_file(lf_path), pipeline.sha256_file(crlf_path))


class ReadOfficialIdsTests(unittest.TestCase):
    def test_requires_exactly_30_unique_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ids.txt"
            path.write_text("\n".join(f"Q{i:02d}" for i in range(30)), encoding="utf-8")
            self.assertEqual(len(pipeline.read_official_ids(path)), 30)

    def test_rejects_duplicate_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ids.txt"
            path.write_text("\n".join(["Q00"] * 30), encoding="utf-8")
            with self.assertRaises(pipeline.PrecomputeError):
                pipeline.read_official_ids(path)


class BenchmarkTests(unittest.TestCase):
    def test_reads_as_of_date_by_query_id(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queries.json"
            path.write_text(
                '[{"id":"Q00","question":"Question?","as_of_date":"2010-01-01"}]',
                encoding="utf-8",
            )
            rows = pipeline.read_benchmark(path, ["Q00"])
            self.assertEqual(rows["Q00"]["as_of_date"], "2010-01-01")

    def test_missing_as_of_date_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queries.json"
            path.write_text('[{"id":"Q00","question":"Question?"}]', encoding="utf-8")
            with self.assertRaises(pipeline.PrecomputeError):
                pipeline.read_benchmark(path, ["Q00"])


class BuildPrecomputeTests(unittest.TestCase):
    def setUp(self):
        self.ids = [f"Q{i:02d}" for i in range(30)]
        self.corpus_sha = "7105c484061399010b0f087c6c0d457cd688030b8184b0071f1291a036b6b023"
        self.benchmark = {
            query_id: {
                "query_id": query_id,
                "query": f"Question {query_id}?",
                "as_of_date": "2010-01-01",
            }
            for query_id in self.ids
        }
        self.config = {
            "retrieval_top_k": 50,
            "result_top_k": 10,
            "rrf_k": 60,
            "rerank_output_k": 10,
            "max_evidence": 5,
            "max_candidates": 50,
            "candidate_text": pipeline.EXPECTED_CANDIDATE_TEXT,
            "reranker_backend": "cross_encoder",
            "reranker_model": "BAAI/bge-reranker-v2-m3",
        }
        self.source = [
            {
                "query_id": query_id,
                "query": f"Question {query_id}?",
                "retriever": "hybrid_reranker",
                "config": {
                    "retriever": {
                        "retrieval_top_k": 50,
                        "rrf_k": 60,
                        "corpus_sha256": self.corpus_sha,
                    },
                    "as_of_date": "2010-01-01",
                    "reranker": {
                        "backend": "cross_encoder",
                        "model": "BAAI/bge-reranker-v2-m3",
                        "rerank_top_k": 5,
                        "max_candidates": 50,
                        "candidate_text": pipeline.EXPECTED_CANDIDATE_TEXT,
                    },
                },
                "results": [{
                    "chunk_id": f"{query_id}_CHUNK_{rank}",
                    "chunk_text": "Nội dung khoản pháp luật.",
                    "rank": rank,
                    "score": 0.95 - rank / 100,
                    "retrieval_rank": rank + 2,
                    "retrieval_score": 0.02,
                    "metadata": {
                        "title": "Luật Hôn nhân và gia đình 2014",
                        "breadcrumb": "Chương II > Điều 8 > Khoản 1",
                    },
                } for rank in range(1, 11)],
            }
            for query_id in self.ids
        ]

    @pytest.mark.req("FR2.8")
    def test_builds_30_records_with_ten_rows_and_split_reranker_config(self):
        output = pipeline.build_precompute_records(
            self.source, self.benchmark, self.ids, candidate_text, self.config
        )
        self.assertEqual(len(output), 30)
        self.assertTrue(all(row["precomputed"] is True for row in output))
        self.assertTrue(all(row["as_of_date"] == "2010-01-01" for row in output))
        self.assertTrue(all(row["reranked_result_count"] == 10 for row in output))
        self.assertTrue(all(row["source_result_count"] == 10 for row in output))
        self.assertTrue(all(len(row["results"]) == 10 for row in output))
        for row in output:
            self.assertEqual(row["reranker_config"]["rerank_output_k"], 10)
            self.assertEqual(row["reranker_config"]["max_evidence"], 5)
            self.assertNotIn("rerank_top_k", row["reranker_config"])
        self.assertEqual(
            output[0]["results"][0]["candidate_text"],
            "Luật Hôn nhân và gia đình 2014\nChương II > Điều 8 > Khoản 1\nNội dung khoản pháp luật.",
        )

    @pytest.mark.req("FR2.8")
    def test_producer_envelopes_accepted_by_precomputed_reranked_source(self):
        envelopes = pipeline.build_precompute_records(
            self.source,
            self.benchmark,
            self.ids,
            candidate_text,
            self.config,
            expected_corpus_sha256=self.corpus_sha,
        )
        consumer = PrecomputedRerankedSource(
            envelopes,
            expected_corpus_sha256=self.corpus_sha,
            expected_candidate_text=pipeline.EXPECTED_CANDIDATE_TEXT,
            rerank_output_k=10,
        )
        fetched = consumer.fetch(
            query_id="Q00",
            query="Question Q00?",
            as_of_date="2010-01-01",
        )
        self.assertEqual(len(fetched["results"]), 10)

        strict_consumer = PrecomputedRerankedSource(
            envelopes,
            expected_corpus_sha256=self.corpus_sha,
            expected_candidate_text=pipeline.EXPECTED_CANDIDATE_TEXT,
            rerank_output_k=10,
            expected_settings={
                "retriever": {"retrieval_top_k": 50, "rrf_k": 60},
                "reranker": {"model": "BAAI/bge-reranker-v2-m3", "max_candidates": 50},
            },
        )
        self.assertEqual(len(strict_consumer.envelopes), 30)

    @pytest.mark.req("FR2.8")
    def test_rejects_source_with_only_five_rows(self):
        five_row_source = copy.deepcopy(self.source)
        five_row_source[0]["results"] = five_row_source[0]["results"][:5]
        with self.assertRaisesRegex(pipeline.PrecomputeError, "rerank_output_k=10"):
            pipeline.build_precompute_records(
                five_row_source, self.benchmark, self.ids, candidate_text, self.config
            )

        explicit_short_cfg = copy.deepcopy(self.source)
        explicit_short_cfg[0]["config"]["reranker"]["rerank_output_k"] = 5
        with self.assertRaisesRegex(pipeline.PrecomputeError, "rerank_output_k=5"):
            pipeline.build_precompute_records(
                explicit_short_cfg, self.benchmark, self.ids, candidate_text, self.config
            )

    def test_retrieval_rank_falls_back_to_source_ranks_retrieval(self):
        source = copy.deepcopy(self.source)
        for record in source:
            for hit in record["results"]:
                hit.pop("retrieval_rank", None)
                hit.pop("source_rank", None)
                hit["source_ranks"] = {"bm25": 3, "dense": 1, "retrieval": 1}
        output = pipeline.build_precompute_records(
            source, self.benchmark, self.ids, candidate_text, self.config
        )
        self.assertEqual(
            [hit["retrieval_rank"] for hit in output[0]["results"]],
            [1] * 10,
        )

    def test_source_run_config_redacts_absolute_machine_paths(self):
        sanitized = pipeline.sanitize_source_config({
            "retriever": {
                "qdrant_path": r"D:\\AI_PRJ\\wt-leftover\\data\\indexes\\qdrant_storage",
                "scratch": r"C:\\Users\\ADMIN\\AppData\\Local\\Temp\\claude\\scratchpad\\cand_dev_top50.json",
                "retrieval_top_k": 50,
            }
        })
        serialized = str(sanitized)
        self.assertNotIn("AI_PRJ", serialized)
        self.assertNotIn("Users", serialized)
        self.assertIn("qdrant_storage", serialized)
        self.assertIn("cand_dev_top50.json", serialized)
        self.assertEqual(sanitized["retriever"]["retrieval_top_k"], 50)

    @pytest.mark.req("FR2.8")
    def test_cuts_to_rerank_output_k_and_never_by_max_evidence(self):
        def source_with(count):
            rows = []
            for row in self.source:
                clone = copy.deepcopy(row)
                # The real G3 artifact records the old evidence cut; it must not cut the pool.
                clone["config"]["reranker"].pop("rerank_output_k", None)
                clone["config"]["reranker"]["rerank_top_k"] = 5
                clone["results"] = [
                    {
                        "chunk_id": f"{row['query_id']}_TOP_{rank}",
                        "chunk_text": "Nội dung pháp luật.",
                        "rank": rank,
                        "score": 1.0 - rank / 100,
                        "source_ranks": {"bm25": rank, "dense": rank, "retrieval": rank},
                        "metadata": {"title": "Luật Hôn nhân và gia đình", "breadcrumb": "Điều 1"},
                    }
                    for rank in range(count, 0, -1)
                ]
                rows.append(clone)
            return rows

        output = pipeline.build_precompute_records(
            source_with(10), self.benchmark, self.ids, candidate_text, self.config,
            expected_corpus_sha256=self.corpus_sha,
        )
        self.assertTrue(all([hit["rank"] for hit in row["results"]] == list(range(1, 11))
                            for row in output))
        with self.assertRaisesRegex(pipeline.PrecomputeError, "result_top_k=10"):
            pipeline.build_precompute_records(
                source_with(11), self.benchmark, self.ids, candidate_text, self.config,
                expected_corpus_sha256=self.corpus_sha,
            )

    @pytest.mark.req("FR2.8")
    def test_legacy_top5_flag_with_legacy_config(self):
        with tempfile.TemporaryDirectory() as directory:
            temp_root = Path(directory)
            ids_path = temp_root / "ids.txt"
            ids_path.write_text("\n".join(self.ids) + "\n", encoding="utf-8")
            benchmark_path = temp_root / "queries_dev.json"
            benchmark_path.write_text(
                json.dumps(
                    [
                        {
                            "id": qid,
                            "question": f"Question {qid}?",
                            "as_of_date": "2010-01-01",
                        }
                        for qid in self.ids
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            retrieval_yaml = temp_root / "retrieval.yaml"
            retrieval_yaml.write_text(
                "retrieval:\n  retrieval_top_k: 50\nhybrid:\n  top_k: 10\n  rrf_k: 60\n",
                encoding="utf-8",
            )
            legacy_rerank_yaml = temp_root / "rerank_legacy.yaml"
            legacy_rerank_yaml.write_text(
                "reranker:\n"
                "  backend: cross_encoder\n"
                "  model: BAAI/bge-reranker-v2-m3\n"
                "  rerank_top_k: 5\n"
                "  max_candidates: 50\n"
                f"  candidate_text: {pipeline.EXPECTED_CANDIDATE_TEXT}\n",
                encoding="utf-8",
            )
            corpus_path = temp_root / "chunks.jsonl"
            corpus_path.write_text('{"chunk_id":"c1"}\n', encoding="utf-8")
            corpus_sha = pipeline.normalized_corpus_sha256(corpus_path)

            source_records = copy.deepcopy(self.source)
            for row in source_records:
                row["config"]["retriever"]["corpus_sha256"] = corpus_sha
            source_path = temp_root / "dev_hybrid_reranker.json"
            source_path.write_text(json.dumps(source_records, ensure_ascii=False), encoding="utf-8")

            out_dir = temp_root / "out"
            manifest_path = temp_root / "manifest.json"
            base_argv = [
                "--source-artifact", str(source_path),
                "--ids", str(ids_path),
                "--benchmark", str(benchmark_path),
                "--retrieval-config", str(retrieval_yaml),
                "--rerank-config", str(legacy_rerank_yaml),
                "--corpus", str(corpus_path),
                "--run-date", "20261204",
                "--output-dir", str(out_dir),
                "--manifest-output", str(manifest_path),
            ]

            def fake_git(args, *, check=True):
                if args[:2] == ["rev-parse", "HEAD"]:
                    return subprocess.CompletedProcess(args, 0, b"a" * 40 + b"\n", b"")
                if args[:2] == ["branch", "--show-current"]:
                    return subprocess.CompletedProcess(args, 0, b"feature/test\n", b"")
                return subprocess.CompletedProcess(args, 0, b"", b"")

            fake_remote = {
                "source_ref": "refs/heads/testing",
                "source_commit": "b" * 40,
                "remote_ref_head": "b" * 40,
                "source_artifact_path": "dev_hybrid_reranker.json",
                "source_artifact_sha256": pipeline.sha256_file(source_path),
            }

            with (
                mock.patch.object(pipeline, "ROOT", temp_root),
                mock.patch.object(pipeline, "verify_remote_source", return_value=fake_remote),
                mock.patch.object(pipeline, "_git", side_effect=fake_git),
            ):
                self.assertEqual(pipeline.main(base_argv), 2)
                self.assertFalse(manifest_path.exists())

                self.assertEqual(pipeline.main([*base_argv, "--legacy-top5"]), 0)

            written = [
                json.loads(line)
                for line in (out_dir / "20261204_dev30_retrieval.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(written), 30)
            for row in written:
                self.assertEqual([hit["rank"] for hit in row["results"]], [1, 2, 3, 4, 5])
                self.assertEqual(row["reranker_config"]["rerank_output_k"], 5)
                self.assertEqual(row["reranker_config"]["max_evidence"], 5)
                self.assertEqual(row["reranker_config"]["rerank_top_k"], 5)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["config_values"]["rerank_output_k"], 5)
            self.assertEqual(manifest["config_values"]["max_evidence"], 5)
            self.assertNotIn("rerank_top_k", manifest["config_values"])

    def test_rejects_g3_from_different_corpus(self):
        broken = copy.deepcopy(self.source)
        broken[0]["config"]["retriever"]["corpus_sha256"] = "c" * 64
        with self.assertRaisesRegex(pipeline.PrecomputeError, "khác corpus hiện tại"):
            pipeline.build_precompute_records(
                broken, self.benchmark, self.ids, candidate_text, self.config,
                expected_corpus_sha256="7105c484061399010b0f087c6c0d457cd688030b8184b0071f1291a036b6b023",
            )

    def test_rejects_g3_as_of_date_different_from_benchmark(self):
        broken = copy.deepcopy(self.source)
        broken[0]["config"]["as_of_date"] = "2011-01-01"
        with self.assertRaisesRegex(pipeline.PrecomputeError, "không khớp benchmark"):
            pipeline.build_precompute_records(
                broken, self.benchmark, self.ids, candidate_text, self.config,
                expected_corpus_sha256="7105c484061399010b0f087c6c0d457cd688030b8184b0071f1291a036b6b023",
            )

    def test_rejects_wrong_candidate_text_mode(self):
        broken = [dict(self.source[0])]
        broken[0]["config"] = {
            "retriever": {"retrieval_top_k": 50, "rrf_k": 60},
            "reranker": {
                "backend": "cross_encoder",
                "model": "BAAI/bge-reranker-v2-m3",
                "rerank_top_k": 5,
                "max_candidates": 50,
                "candidate_text": "chunk_text",
            },
        }
        with self.assertRaises(pipeline.PrecomputeError):
            pipeline.build_precompute_records(
                broken, self.benchmark, self.ids, candidate_text, self.config
            )

    def test_rejects_missing_official_query(self):
        with self.assertRaises(pipeline.PrecomputeError):
            pipeline.build_precompute_records(
                self.source[:-1], self.benchmark, self.ids, candidate_text, self.config
            )


class ConfigTests(unittest.TestCase):
    @pytest.mark.req("FR2.8")
    def test_reads_result_top_k_and_split_reranker_fields(self):
        retrieval_cfg = {
            "retrieval": {"retrieval_top_k": 50},
            "hybrid": {"top_k": 10, "rrf_k": 60},
        }
        rerank_cfg = {
            "reranker": {
                "rerank_output_k": 10,
                "max_evidence": 5,
                "max_candidates": 50,
                "candidate_text": pipeline.EXPECTED_CANDIDATE_TEXT,
                "backend": "cross_encoder",
                "model": "BAAI/bge-reranker-v2-m3",
            }
        }
        values = pipeline._config_values(retrieval_cfg, rerank_cfg)
        self.assertEqual(values["result_top_k"], 10)
        self.assertEqual(values["retrieval_top_k"], 50)
        self.assertEqual(values["rrf_k"], 60)
        self.assertEqual(values["rerank_output_k"], 10)
        self.assertEqual(values["max_evidence"], 5)
        self.assertNotIn("rerank_top_k", values)

        dataclass_cfg = RerankerConfig(
            backend="cross_encoder",
            model="BAAI/bge-reranker-v2-m3",
            rerank_output_k=10,
            max_evidence=5,
            max_candidates=50,
            candidate_text=pipeline.EXPECTED_CANDIDATE_TEXT,
        )
        dc_values = pipeline._config_values(retrieval_cfg, dataclass_cfg)
        self.assertEqual(dc_values, values)

    @pytest.mark.req("FR2.8")
    def test_legacy_dict_requires_legacy_top5_flag(self):
        retrieval_cfg = {
            "retrieval": {"retrieval_top_k": 50},
            "hybrid": {"top_k": 10, "rrf_k": 60},
        }
        legacy_cfg = {
            "reranker": {
                "rerank_top_k": 5,
                "max_candidates": 50,
                "candidate_text": pipeline.EXPECTED_CANDIDATE_TEXT,
                "backend": "cross_encoder",
                "model": "BAAI/bge-reranker-v2-m3",
            }
        }
        with self.assertRaisesRegex(pipeline.PrecomputeError, "rerank_output_k=5"):
            pipeline._config_values(retrieval_cfg, legacy_cfg)

        values = pipeline._config_values(retrieval_cfg, legacy_cfg, legacy_top5=True)
        self.assertEqual(values["rerank_output_k"], 5)
        self.assertEqual(values["max_evidence"], 5)
        self.assertNotIn("rerank_top_k", values)

    def test_rejects_non_cross_encoder_backend(self):
        retrieval_cfg = {
            "retrieval": {"retrieval_top_k": 50},
            "hybrid": {"top_k": 10, "rrf_k": 60},
        }
        rerank_cfg = {
            "reranker": {
                "rerank_output_k": 10,
                "max_evidence": 5,
                "max_candidates": 50,
                "candidate_text": pipeline.EXPECTED_CANDIDATE_TEXT,
                "backend": "mock",
                "model": "BAAI/bge-reranker-v2-m3",
            }
        }
        with self.assertRaises(pipeline.PrecomputeError):
            pipeline._config_values(retrieval_cfg, rerank_cfg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
