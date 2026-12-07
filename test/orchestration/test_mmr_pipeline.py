"""Orchestration pipeline tests for Top-10 reranker output and MMR evidence selection (FR2.8, FR3.2)."""
from __future__ import annotations

import pytest

from orchestration.events import ListEventSink, StageEmitter
from orchestration.fakes import FixtureSource, ScriptedGenerator, build_mock_pipeline
from orchestration.rag_pipeline import (
    LivePipelineSource,
    PrecomputedRerankedSource,
    RAGPipeline,
    RunVersions,
    build_pipeline,
)
from reranking.confidence import ConfidenceConfig, load_confidence_config, load_mmr_config
from reranking.mmr import MMRConfig
from reranking.parent_context import ParentContextResolver
from reranking.pipeline import FixtureRetriever, RetrievalPipeline
from reranking.reranker import MockScorer, Reranker
from scripts.run_rag_batch import build_run_manifest


def make_mmr_rows(rag, *, with_parent_text: bool = False) -> list[dict]:
    """Ten monotonically scored rows where rank 2 shares parent_id with rank 1 and rank 6 is distinct."""
    specs = [
        (1, 0.95, "p1", "art1", "Điều kiện kết hôn độ tuổi nam nữ tự nguyện"),
        (2, 0.85, "p1", "art1", "Chi tiết đăng ký tại cơ quan hộ tịch"),
        (3, 0.84, "p3", "art3", "Thẩm quyền tòa án nhân dân giải quyết"),
        (4, 0.83, "p4", "art4", "Nguyên tắc chia tài sản chung riêng"),
        (5, 0.82, "p5", "art5", "Nghĩa vụ cấp dưỡng nuôi con chưa thành niên"),
        (6, 0.80, "p6", "art6", "Hủy giao dịch trái pháp luật xử lý"),
        (7, 0.65, "p7", "art7", "Quan hệ nhân thân gia đình bình đẳng"),
        (8, 0.60, "p8", "art8", "Xác định cha mẹ thủ tục hành chính"),
        (9, 0.55, "p9", "art9", "Quyền thăm nom chăm sóc giáo dục"),
        (10, 0.50, "p10", "art10", "Tranh chấp quyền sử dụng đất đai"),
    ]
    rows = []
    for rank, score, parent_id, article_id, text in specs:
        row = rag.make_row(
            rank,
            score=score,
            parent_id=parent_id,
            article_id=article_id,
            chunk_text=text,
            parent_text=(f"[Parent {parent_id}] {text}" if with_parent_text else None),
        )
        rows.append(row)
    return rows


def _make_versions(confidence: ConfidenceConfig) -> RunVersions:
    return RunVersions(
        corpus_version="sha256:c0",
        retrieval_config_version="sha256:r0",
        threshold_config_version=confidence.threshold_config_version,
    )


@pytest.mark.req("FR2.8-AC3")
@pytest.mark.req("FR3.2-AC1")
@pytest.mark.req("FR3.2-AC2")
def test_pipeline_top10_candidates_and_mmr_evidence_sorted_by_rank(rag):
    confidence = ConfidenceConfig(enabled=True, min_top1_score=0.5, min_evidence_score=0.1,
                                  threshold_config_version="conf_v2_20261201")
    rows = make_mmr_rows(rag, with_parent_text=True)
    pipeline = RAGPipeline(
        rag.StaticSource(rows),
        rag.FakeGenerator(),
        versions=_make_versions(confidence),
        confidence=confidence,
        rerank_output_k=10,
        max_evidence=5,
        mmr=MMRConfig(enabled=True, lambda_=0.7),
        max_context_chars=6000,
    )
    sink = ListEventSink()
    result = pipeline.run(
        query_id="HN_001", query="Điều kiện kết hôn?", as_of_date="2026-10-15",
        as_of_date_source="benchmark", events=StageEmitter("HN_001", sink),
    )

    assert len(result.trace["candidates"]) == 10
    assert len(result.payload.evidence_items) == 5
    # Evidence [1] must be rank 1 and items follow ascending original rank order (rank 2 replaced by rank 6)
    selected_ids = [item.chunk_id for item in result.payload.evidence_items]
    assert selected_ids == [rows[0]["chunk_id"], rows[2]["chunk_id"], rows[3]["chunk_id"],
                            rows[4]["chunk_id"], rows[5]["chunk_id"]]
    assert [item.evidence_index for item in result.payload.evidence_items] == [1, 2, 3, 4, 5]

    mmr_trace = result.trace["mmr"]
    assert mmr_trace["applied"] is True
    assert mmr_trace["selected_chunk_ids"] == [
        rows[0]["chunk_id"], rows[2]["chunk_id"], rows[3]["chunk_id"],
        rows[4]["chunk_id"], rows[5]["chunk_id"],
    ]
    assert mmr_trace["replaced"] == [{
        "dropped_chunk_id": rows[1]["chunk_id"],
        "dropped_rank": 2,
        "added_chunk_id": rows[5]["chunk_id"],
        "added_rank": 6,
    }]

    selected_event, = (e for e in sink.events if e.event_type == "evidence_selected")
    assert selected_event.stage == "confidence"
    assert selected_event.masked_metadata == {
        "mmr_applied": True,
        "mmr_lambda": 0.7,
        "mmr_selected_count": 5,
        "mmr_replaced_count": 1,
        "max_evidence": 5,
    }


@pytest.mark.req("FR3.2-AC4")
@pytest.mark.parametrize(("rows_kind", "expected_reason"), [
    ("empty", "EMPTY_RETRIEVAL"),
    ("low", "LOW_CONFIDENCE"),
])
def test_low_confidence_or_empty_skips_mmr_and_omits_selected_chunk_ids(rag, rows_kind, expected_reason):
    confidence = ConfidenceConfig(enabled=True, min_top1_score=0.5, min_evidence_score=0.1,
                                  threshold_config_version="conf_v2_20261201")
    rows = [] if rows_kind == "empty" else [rag.make_row(1, score=0.2), rag.make_row(2, score=0.1)]
    gen = rag.FakeGenerator()
    pipeline = RAGPipeline(
        rag.StaticSource(rows),
        gen,
        versions=_make_versions(confidence),
        confidence=confidence,
        rerank_output_k=10,
        max_evidence=5,
        mmr=MMRConfig(enabled=True, lambda_=0.7),
        max_context_chars=6000,
    )
    sink = ListEventSink()
    result = pipeline.run(
        query_id="HN_001", query="Câu hỏi?", as_of_date="2026-10-15",
        as_of_date_source="benchmark", events=StageEmitter("HN_001", sink),
    )

    assert result.record.grounding_status == "ABSTAIN"
    assert result.record.llm_calls == 0
    assert result.record.abstention_reason == expected_reason
    assert gen.prompts == []
    assert result.trace["mmr"]["applied"] is False
    assert "selected_chunk_ids" not in result.trace["mmr"]
    assert not any(e.event_type == "evidence_selected" for e in sink.events)


@pytest.mark.req("FR3.2-AC5")
@pytest.mark.req("FR2.8-AC4")
def test_mmr_disabled_and_lambda_one_match_legacy_top5_context_payload_byte_for_byte(rag):
    confidence = ConfidenceConfig(enabled=True, min_top1_score=0.5, min_evidence_score=0.1,
                                  threshold_config_version="conf_v2_20261201")
    rows = make_mmr_rows(rag, with_parent_text=True)

    legacy = RAGPipeline(
        rag.StaticSource(rows), rag.FakeGenerator(),
        versions=_make_versions(confidence), confidence=confidence,
        rerank_top_k=5, max_context_chars=6000,
    )
    top10_disabled = RAGPipeline(
        rag.StaticSource(rows), rag.FakeGenerator(),
        versions=_make_versions(confidence), confidence=confidence,
        rerank_output_k=10, max_evidence=5, mmr=MMRConfig(enabled=False, lambda_=0.7),
        max_context_chars=6000,
    )
    top10_lambda_one = RAGPipeline(
        rag.StaticSource(rows), rag.FakeGenerator(),
        versions=_make_versions(confidence), confidence=confidence,
        rerank_output_k=10, max_evidence=5, mmr=MMRConfig(enabled=True, lambda_=1.0),
        max_context_chars=6000,
    )

    legacy_payload = rag.run(legacy).payload.model_dump_json()
    assert rag.run(top10_disabled).payload.model_dump_json() == legacy_payload
    assert rag.run(top10_lambda_one).payload.model_dump_json() == legacy_payload


@pytest.mark.req("FR3.2-AC7")
@pytest.mark.req("FR2.8-AC3")
def test_live_pipeline_runs_parent_resolver_once_after_mmr_and_matches_precomputed(rag):
    confidence = ConfidenceConfig(enabled=True, min_top1_score=0.5, min_evidence_score=0.1,
                                  threshold_config_version="conf_v2_20261201")
    rows = make_mmr_rows(rag, with_parent_text=False)
    scores = {row["chunk_id"]: row["reranker_score"] for row in rows}
    grouped: dict[str, dict] = {}
    for row in rows:
        pid = row["parent_id"]
        if pid not in grouped:
            grouped[pid] = {"parent_id": pid, "text": f"[Parent {pid}] {row['chunk_text']}", "child_ids": []}
        grouped[pid]["child_ids"].append(row["chunk_id"])
    parents = list(grouped.values())

    class CountingResolver(ParentContextResolver):
        def __init__(self, records):
            super().__init__(records, max_context_chars=6000)
            self.calls: list[list[str]] = []

        def resolve_with_stats(self, results):
            self.calls.append([row["chunk_id"] for row in results])
            return super().resolve_with_stats(results)

    # Live path: RetrievalPipeline has NO parent_resolver; RAGPipeline runs resolver AFTER MMR.
    live_retrieval = RetrievalPipeline(
        FixtureRetriever(rows),
        Reranker(MockScorer(scores), rerank_output_k=10, max_evidence=5, max_candidates=50, backend="mock"),
        retrieval_top_k=50,
    )
    assert live_retrieval.default_top_k == 10
    assert live_retrieval.parent_resolver is None

    live_resolver = CountingResolver(parents)
    live_pipeline = RAGPipeline(
        LivePipelineSource(live_retrieval),
        rag.FakeGenerator(),
        versions=_make_versions(confidence),
        confidence=confidence,
        rerank_output_k=10,
        max_evidence=5,
        mmr=MMRConfig(enabled=True, lambda_=0.7),
        max_context_chars=6000,
        parent_resolver=live_resolver,
    )
    live_result = rag.run(live_pipeline)

    expected_selected = [rows[0]["chunk_id"], rows[2]["chunk_id"], rows[3]["chunk_id"],
                         rows[4]["chunk_id"], rows[5]["chunk_id"]]
    assert live_resolver.calls == [expected_selected]
    assert len(live_result.trace["candidates"]) == 10
    assert all(item.content.startswith("[Parent ") for item in live_result.payload.evidence_items)
    # Rank 2 (dropped by MMR) was never passed to parent_resolver
    assert rows[1]["chunk_id"] not in live_resolver.calls[0]

    # Precomputed path produces identical ContextPayload
    precomputed_resolver = CountingResolver(parents)
    precomputed_pipeline = RAGPipeline(
        rag.StaticSource(rows),
        rag.FakeGenerator(),
        versions=_make_versions(confidence),
        confidence=confidence,
        rerank_output_k=10,
        max_evidence=5,
        mmr=MMRConfig(enabled=True, lambda_=0.7),
        max_context_chars=6000,
        parent_resolver=precomputed_resolver,
    )
    precomputed_result = rag.run(precomputed_pipeline)
    assert precomputed_resolver.calls == [expected_selected]
    assert live_result.payload.model_dump_json() == precomputed_result.payload.model_dump_json()


@pytest.mark.req("FR3.2-AC7")
def test_build_pipeline_attaches_parent_resolver_to_rag_not_retrieval_pipeline(monkeypatch):
    import reranking.pipeline as reranking_pipeline
    import reranking.reranker as reranking_reranker

    class FakeRetriever:
        def search(self, query, top_k, *, as_of_date):
            return []

    class FakeReranker:
        rerank_output_k = 10
        max_candidates = 50
        backend = "cross_encoder"

        def rerank(self, query, candidates, top_k=None):
            return []

    monkeypatch.setattr(reranking_pipeline, "build_hybrid_retriever", lambda *a, **kw: FakeRetriever())
    monkeypatch.setattr(reranking_reranker, "build_reranker", lambda *a, **kw: FakeReranker())

    pipeline = build_pipeline(generator=ScriptedGenerator())
    assert pipeline.parent_resolver is not None
    assert isinstance(pipeline.source, LivePipelineSource)
    assert pipeline.source.pipeline.parent_resolver is None


@pytest.mark.req("FR3.2-AC9")
def test_precomputed_source_checks_actual_row_count_not_metadata_rerank_output_k(rag):
    def make_envelope(rows, *, pool_size=None):
        env = {
            "query_id": "HN_001",
            "query": "Câu hỏi?",
            "retriever": "hybrid_reranker",
            "results": rows,
            "config": {
                "as_of_date": "2026-10-15",
                "retriever": {"corpus_sha256": "abc123", "retrieval_top_k": 50, "rrf_k": 60},
                "reranker": {
                    "backend": "cross_encoder",
                    "model": "BAAI/bge-reranker-v2-m3",
                    "rerank_top_k": 5,  # historical metadata without rerank_output_k
                    "max_candidates": 50,
                    "candidate_text": "document_breadcrumb_chunk_text",
                },
            },
        }
        if pool_size is not None:
            env["stats"] = {"scored_candidates": pool_size, "retrieved_candidates": pool_size}
        return env

    five_rows = [rag.make_row(i) for i in range(1, 6)]
    ten_rows = [rag.make_row(i) for i in range(1, 11)]

    # Top-5 artifact rejected when rerank_output_k=10 (mentions query_id and rerank_output_k)
    with pytest.raises(ValueError, match=r"HN_001.*rerank_output_k=10"):
        PrecomputedRerankedSource(
            [make_envelope(five_rows, pool_size=50)],
            expected_corpus_sha256="abc123",
            expected_candidate_text="document_breadcrumb_chunk_text",
            rerank_output_k=10,
        )

    # Historical artifact with 10 rows and only rerank_top_k=5 metadata succeeds
    source_ok = PrecomputedRerankedSource(
        [make_envelope(ten_rows, pool_size=50)],
        expected_corpus_sha256="abc123",
        expected_candidate_text="document_breadcrumb_chunk_text",
        expected_settings={"reranker": {"model": "BAAI/bge-reranker-v2-m3", "rerank_output_k": 10}},
        rerank_output_k=10,
    )
    assert len(source_ok.fetch(query_id="HN_001", query="Câu hỏi?", as_of_date="2026-10-15")["results"]) == 10

    # Short original pool (< rerank_output_k) is allowed when all retrieved rows are present
    source_short = PrecomputedRerankedSource(
        [make_envelope(five_rows[:4], pool_size=4)],
        expected_corpus_sha256="abc123",
        expected_candidate_text="document_breadcrumb_chunk_text",
        rerank_output_k=10,
    )
    assert len(source_short.fetch(query_id="HN_001", query="Câu hỏi?", as_of_date="2026-10-15")["results"]) == 4


@pytest.mark.req("FR3.2-AC10")
def test_run_rag_batch_manifest_and_retrieval_trace_record_top10_and_mmr_fields(tmp_path):
    # Retrieval trace via build_mock_pipeline (which has >= 7 fixture rows)
    source = FixtureSource()
    assert len(source.fetch(query_id="q0", query="test", as_of_date="2026-01-01")["results"]) >= 7

    pipeline = build_mock_pipeline(source=source)
    result = pipeline.run(
        query_id="HN_100", query="Nam bao nhiêu tuổi được kết hôn?",
        as_of_date="2026-10-15", as_of_date_source="user_input",
    )
    trace = result.record.retrieval_trace
    assert trace["rerank_output_k"] == 10
    assert trace["max_evidence"] == 5
    assert trace["rerank_top_k"] == 5
    assert trace["threshold_config_version"] == load_confidence_config().threshold_config_version
    assert trace["mmr"]["enabled"] is load_mmr_config().enabled
    assert trace["mmr"]["lambda"] == load_mmr_config().lambda_
    assert trace["mmr"]["similarity"] == "struct_jaccard_v1"
    assert trace["mmr"]["config_version"] == trace["threshold_config_version"]

    # Manifest of scripts/run_rag_batch.py
    ids_file = tmp_path / "ids.txt"
    ids_file.write_text("HN_001\n", encoding="utf-8")
    bench_file = tmp_path / "queries_dev.json"
    bench_file.write_text('[{"id":"HN_001","question":"Q?","as_of_date":"2026-01-01"}]', encoding="utf-8")
    manifest = build_run_manifest(ids_file, bench_file, "dummy:runner", tmp_path / "results.jsonl")
    assert manifest["rerank_output_k"] == 10
    assert manifest["max_evidence"] == 5
    assert manifest["threshold_config_version"] == load_confidence_config().threshold_config_version
    assert manifest["mmr"]["enabled"] is load_mmr_config().enabled
    assert manifest["mmr"]["lambda"] == load_mmr_config().lambda_
    assert manifest["mmr"]["similarity"] == "struct_jaccard_v1"
    assert manifest["mmr"]["same_parent_weight"] == 1.0
    assert manifest["mmr"]["same_article_weight"] == 0.6
