"""Parent-Context Resolver, as_of_date plumbing, reranker text mode and mock warnings (Dev 5)."""
import contextlib
from datetime import date
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import jsonschema
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reranking.parent_context import ParentContextResolver, load_parent_context_config  # noqa: E402
from reranking.pipeline import FixtureRetriever, RetrievalPipeline  # noqa: E402
from reranking.reranker import MockScorer, RerankerConfig, candidate_text  # noqa: E402
from scripts import run_retrieval  # noqa: E402
from retrieval.temporal import resolve_interactive_as_of_date as resolve_date_with_source  # noqa: E402

SCHEMA = json.loads((ROOT / "schemas" / "retrieval_schema.json").read_text(encoding="utf-8"))
QUERY = "Điều kiện kết hôn là gì?"


def candidate(chunk_id, score, *, parent_id=None):
    row = {"chunk_id": chunk_id, "document_id": "l_52_2014_qh13", "article_id": "l_52_2014_qh13_art_8",
           "clause_id": "l_52_2014_qh13_art_8_clause_1", "parent_clause_id": "l_52_2014_qh13_art_8_clause_1",
           "chunk_text": f"Nội dung {chunk_id}", "score": score,
           "metadata": {"validity_status": "Còn hiệu lực", "article_number": "8",
                        "breadcrumb": "Chương II > Điều 8 > Khoản 1"}}
    if parent_id:
        row["parent_id"] = parent_id
    return row


PARENTS = [
    {"parent_id": "p8", "text": "Điều 8 " + "x" * 40, "child_ids": ["c1", "c2"]},
    {"parent_id": "p9", "text": "Điều 9 " + "y" * 40, "child_ids": ["c3"]},
]


class ParentContextResolverTest(unittest.TestCase):
    def test_best_ranked_child_carries_parent_and_budget_is_respected(self):
        resolver = ParentContextResolver(PARENTS, max_context_chars=60)
        rows = resolver.resolve([candidate("c1", 3), candidate("c2", 2), candidate("c3", 1), candidate("cx", 0)])
        self.assertEqual([r["parent_id"] for r in rows], ["p8", "p8", "p9", None])
        self.assertEqual(rows[0]["parent_text"], PARENTS[0]["text"])
        self.assertIsNone(rows[1]["parent_text"], "second child of p8 shares the parent")
        self.assertIsNone(rows[2]["parent_text"], "p9 would exceed max_context_chars")
        self.assertEqual(resolver.last_stats, {"parents_attached": 1, "parents_shared": 1, "parents_missing": 1,
                                               "parents_over_budget": 1, "upstream_parent_id_replaced": 0,
                                               "context_chars": len(PARENTS[0]["text"])})
        self.assertEqual([r["chunk_id"] for r in rows], ["c1", "c2", "c3", "cx"])

    def test_parents_file_wins_over_a_clause_id_in_upstream_parent_id(self):
        resolver = ParentContextResolver(PARENTS)
        rows = resolver.resolve([candidate("c1", 1, parent_id="l_52_2014_qh13_art_8_clause_1")])
        self.assertEqual(rows[0]["parent_id"], "p8")
        self.assertEqual(rows[0]["parent_text"], PARENTS[0]["text"])
        self.assertEqual(resolver.last_stats["upstream_parent_id_replaced"], 1)

    @pytest.mark.req("FR4.1-AC2")
    def test_pipeline_output_with_parent_context_matches_schema(self):
        resolver = ParentContextResolver(PARENTS)
        pipeline = RetrievalPipeline(FixtureRetriever([
            candidate("c1", 3), candidate("c3", 2), candidate("cx", 1, parent_id="missing"),
        ]),
                                     retrieval_top_k=5, parent_resolver=resolver)
        output = pipeline.run(QUERY, 3, query_id="HN_001")
        jsonschema.validate(output, SCHEMA)
        self.assertEqual([r["parent_id"] for r in output["results"]], ["p8", "p9", "missing"])
        self.assertEqual(output["stats"]["parent_context"]["parents_attached"], 2)
        self.assertEqual(output["stats"]["parent_context"]["parents_missing"], 1)
        self.assertEqual(output["stats"]["parent_context"]["missing_chunk_ids"], ["cx"])
        self.assertEqual(output["config"]["parent_context"]["max_context_chars"], resolver.max_context_chars)
        self.assertEqual(output["stats"]["latency_breakdown"]["total_retrieval_ms"],
                         output["stats"]["total_latency_ms"])
        self.assertGreaterEqual(output["stats"]["latency_breakdown"]["parent_context_ms"], 0)
        self.assertIsNone(output["stats"]["latency_breakdown"]["bm25_ms"])
        self.assertIsNone(output["stats"]["latency_breakdown"]["dense_ms"])

    def test_repo_parents_cover_every_corpus_chunk(self):
        resolver = ParentContextResolver.from_config(load_parent_context_config(ROOT / "reranking" / "config.yaml"))
        config = yaml.safe_load((ROOT / "retrieval/config.yaml").read_text(encoding="utf-8"))
        with (ROOT / config["retrieval"]["corpus_path"]).open(encoding="utf-8") as stream:
            chunk_ids = (json.loads(line)["chunk_id"] for line in stream if line.strip())
            self.assertEqual([c for c in chunk_ids if c not in resolver.child_to_parent], [])

    def test_unknown_config_key_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("parent_context:\n  max_chars: 10\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "max_chars"):
                load_parent_context_config(path)


class AsOfDateTest(unittest.TestCase):
    def test_as_of_date_reaches_a_retriever_that_accepts_it(self):
        class TemporalRetriever:
            def search(self, query, top_k, *, as_of_date=None):
                self.as_of_date = as_of_date
                return [candidate("c1", 1)]

        retriever = TemporalRetriever()
        output = RetrievalPipeline(retriever, retrieval_top_k=5).run(QUERY, 1, as_of_date="2016-01-01")
        self.assertEqual(retriever.as_of_date, "2016-01-01")
        self.assertEqual(output["config"]["as_of_date"], "2016-01-01")
        self.assertEqual(output["config"]["temporal_filter"], "retriever")

    def test_retriever_without_temporal_filter_fails_closed(self):
        class LegacyRetriever:
            def search(self, query, top_k):
                return [candidate("c1", 1)]

        pipeline = RetrievalPipeline(LegacyRetriever(), retrieval_top_k=5)
        with self.assertRaisesRegex(ValueError, "không hỗ trợ lọc theo as_of_date"):
            pipeline.run(QUERY, 1, as_of_date="2016-01-01")
        output = RetrievalPipeline(FixtureRetriever([candidate("c1", 1)]), retrieval_top_k=5).run(QUERY, 1)
        self.assertEqual(output["config"]["as_of_date"], date.today().isoformat())
        self.assertEqual(output["config"]["temporal_filter"], "retriever")
        with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
            pipeline.run(QUERY, 1, as_of_date="01/01/2016")

    def test_benchmark_requires_each_query_date_and_does_not_use_cli_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            queries = Path(tmp) / "queries_dev.json"
            queries.write_text(json.dumps([{"id": "HN_001", "question": QUERY, "as_of_date": "2014-06-01"},
                                           {"id": "HN_002", "question": QUERY}], ensure_ascii=False),
                               encoding="utf-8")
            destination = Path(tmp) / "out.json"
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = run_retrieval.main(["--queries", str(queries), "--retriever", "fixture", "--reranker", "mock",
                                           "--as-of-date", "2026-10-25", "--no-parent-context",
                                           "--output", str(destination), "--log-level", "ERROR"])
            self.assertEqual(code, 2)
            self.assertIn("HN_002", stderr.getvalue())
            self.assertIn("thiếu as_of_date", stderr.getvalue())

    def test_benchmark_uses_dates_by_query_id_without_cli_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            queries = Path(tmp) / "queries_dev.json"
            queries.write_text(json.dumps([{"id": "HN_002", "question": QUERY, "as_of_date": "2016-02-03"},
                                           {"id": "HN_001", "question": QUERY, "as_of_date": "2014-06-01"}],
                                          ensure_ascii=False), encoding="utf-8")
            rows = run_retrieval.read_queries(queries, allow_test_split=False)
        self.assertEqual(rows, [("HN_002", QUERY, "2016-02-03"), ("HN_001", QUERY, "2014-06-01")])

    def test_interactive_date_priority_question_then_ui_then_today(self):
        resolve = run_retrieval.resolve_interactive_as_of_date
        self.assertEqual(resolve("Năm 2010, Luật Hôn nhân và gia đình 2000 có cấm không?", "2026-10-25"),
                         "2010-12-31")
        self.assertEqual(resolve("Điều kiện kết hôn là gì?", "2026-10-25"), "2026-10-25")
        self.assertEqual(resolve("Điều kiện kết hôn là gì?", None), date.today().isoformat())
        self.assertEqual(resolve("Vào ngày 15/03/2010, văn bản có hiệu lực không?", None), "2010-03-15")

    def test_law_title_year_is_not_mistaken_for_query_date(self):
        question = "Theo Luật Hôn nhân và gia đình 2014, nam phải đủ bao nhiêu tuổi để kết hôn?"
        self.assertIsNone(run_retrieval.extract_question_as_of_date(question))
        self.assertEqual(run_retrieval.resolve_interactive_as_of_date(question, "2026-10-25"), "2026-10-25")

    def test_explicit_year_contexts_dates_and_multiple_time_references(self):
        extract = run_retrieval.extract_question_as_of_date
        for question, expected in (
            ("Vào năm 2012, quy định này thế nào?", "2012-12-31"),
            ("Trong năm 2024, quy định có hiệu lực không?", "2024-12-31"),
            ("Tại thời điểm năm 2015, luật nào áp dụng?", "2015-12-31"),
            ("Luật 2014 được hỏi tại thời điểm năm 2020?", "2020-12-31"),
            ("Tra cứu tại ngày 15 tháng 3 năm 2010.", "2010-03-15"),
            ("Tra cứu tại 2010-03-15.", "2010-03-15"),
        ):
            with self.subTest(question=question):
                self.assertEqual(extract(question), expected)
        self.assertIsNone(extract("Tại thời điểm ngày 31/02/2010, tra cứu quy định."))
        self.assertIsNone(extract("Luật Hôn nhân và gia đình ngày 19/06/2014 quy định gì?"))
        self.assertIsNone(extract("Theo Luật Hôn nhân và gia đình 2014, điều kiện kết hôn là gì?"))

    def test_interactive_date_resolution_reports_source_and_ignores_invalid_question_date(self):
        today = date(2026, 11, 9)
        self.assertEqual(
            resolve_date_with_source("Năm 2026, quy định nào áp dụng?", "2026-10-15", today=today),
            ("2026-11-09", "question"),
        )
        self.assertEqual(
            resolve_date_with_source("Tại thời điểm ngày 31/02/2010, tra cứu.", "2026-10-15", today=today),
            ("2026-10-15", "ui"),
        )
        self.assertEqual(
            resolve_date_with_source("Không nêu ngày.", None, today=today),
            ("2026-11-09", "today"),
        )

    def test_past_current_and_future_year_conventions_are_explicit(self):
        extract = run_retrieval.extract_question_as_of_date
        today = date(2026, 11, 9)
        self.assertEqual(extract("Năm 2010, quy định thế nào?", today=today), "2010-12-31")
        self.assertEqual(extract("Năm 2026, quy định thế nào?", today=today), "2026-11-09")
        self.assertEqual(extract("Năm 2030, quy định thế nào?", today=today), "2030-01-01")

    def test_law_issuance_date_is_not_query_date_even_with_day_month_year(self):
        extract = run_retrieval.extract_question_as_of_date
        question = "Luật Hôn nhân và gia đình ngày 19/06/2014 quy định tuổi kết hôn thế nào?"
        self.assertIsNone(extract(question))
        self.assertEqual(
            resolve_date_with_source(question, "2026-10-15", today=date(2026, 11, 9)),
            ("2026-10-15", "ui"),
        )


class RerankerTextModeAndMockWarningTest(unittest.TestCase):
    def test_breadcrumb_mode_prefixes_breadcrumb(self):
        hit = candidate("c1", 1)
        self.assertEqual(candidate_text(hit), "Nội dung c1")
        self.assertEqual(candidate_text(hit, "breadcrumb_chunk_text"), "Chương II > Điều 8 > Khoản 1\nNội dung c1")
        self.assertEqual(MockScorer(text_mode="breadcrumb_chunk_text").score("Điều 8", [hit]), [1.0])
        with self.assertRaisesRegex(ValueError, "candidate_text"):
            RerankerConfig(candidate_text="title")

    def test_document_breadcrumb_mode_prefixes_document_label_and_breadcrumb(self):
        hit = candidate("c1", 1)
        hit["metadata"].update({
            "document_type": "Luật",
            "title": "Luật Hôn nhân và gia đình 2014",
            "document_number": "52/2014/QH13",
        })
        expected = (
            "Luật Hôn nhân và gia đình 2014 (52/2014/QH13)\n"
            "Chương II > Điều 8 > Khoản 1\n"
            "Nội dung c1"
        )
        self.assertEqual(candidate_text(hit, "document_breadcrumb_chunk_text"), expected)
        self.assertEqual(
            MockScorer(text_mode="document_breadcrumb_chunk_text").score("52/2014/QH13", [hit]),
            [1.0],
        )
        self.assertEqual(
            candidate_text({"chunk_text": "text"}, "document_breadcrumb_chunk_text"),
            "text",
        )

    def test_cli_warns_when_running_on_mock_components(self):
        with self.assertLogs("run_retrieval", "WARNING") as logs:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = run_retrieval.main(["--query", QUERY, "--retriever", "fixture", "--reranker", "mock",
                                           "--log-level", "ERROR"])
        self.assertEqual(code, 0)
        self.assertTrue(any("fixture" in line for line in logs.output))
        self.assertTrue(any("mock" in line for line in logs.output))


class LegacyParentResolverPipelineTest(unittest.TestCase):
    def test_rag_pipeline_supports_legacy_parent_resolver_without_resolve_with_stats(self):
        from orchestration.fakes import FixtureSource, ScriptedGenerator, mock_row
        from orchestration.rag_pipeline import RAGPipeline, RunVersions
        from reranking.confidence import load_confidence_config

        class UnresolvedSource(FixtureSource):
            def fetch(self, *, query_id: str, query: str, as_of_date: str):
                envelope = super().fetch(query_id=query_id, query=query, as_of_date=as_of_date)
                rows = [dict(r) for r in envelope["results"]]
                for row in rows:
                    row.pop("parent_text", None)
                return {**envelope, "results": rows}

        class LegacyResolverWithStats:
            def __init__(self):
                self.last_stats = {}

            def resolve(self, results):
                self.last_stats = {"parents_attached": len(results), "parents_missing": 0}
                return [{**dict(r), "parent_text": f"[LEGACY_PARENT] {r['chunk_id']}"} for r in results]

        class MinimalLegacyResolver:
            def resolve(self, results):
                return [{**dict(r), "parent_text": f"[MINIMAL_PARENT] {r['chunk_id']}"} for r in results]

        confidence = load_confidence_config()
        versions = RunVersions(corpus_version="mock:corpus", retrieval_config_version="mock:retrieval",
                               threshold_config_version=confidence.threshold_config_version)
        for resolver, prefix, expected_stats in (
            (LegacyResolverWithStats(), "[LEGACY_PARENT]", {"parents_attached": 5, "parents_missing": 0}),
            (MinimalLegacyResolver(), "[MINIMAL_PARENT]", None),
        ):
            with self.subTest(resolver=type(resolver).__name__):
                assert not hasattr(resolver, "resolve_with_stats")
                pipeline = RAGPipeline(
                    UnresolvedSource(), ScriptedGenerator(), versions=versions,
                    confidence=confidence, rerank_top_k=5, max_context_chars=6000,
                    parent_resolver=resolver,
                )
                result = pipeline.run(
                    query_id="legacy_parent_1",
                    query="Nam phải đủ bao nhiêu tuổi để kết hôn?",
                    as_of_date="2025-01-01",
                    as_of_date_source="user_input",
                )
                expected_id = mock_row(1, score=0.95)["chunk_id"]
                self.assertEqual(result.payload.evidence_items[0].content, f"{prefix} {expected_id}")
                self.assertEqual(result.trace.get("parent_context"), expected_stats)


if __name__ == "__main__":
    unittest.main()
