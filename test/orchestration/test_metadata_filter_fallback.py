"""Orchestration tests for FR2.2 metadata filter extraction, post-filtering, and fallback."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from agent.router.adapter import RuleRouterAdapter
from agent.router.metadata_extraction import (
    MetadataFilterExtractor,
    load_metadata_extraction_config,
)
from orchestration.ask_service import AskService
from orchestration.events import ListEventSink
from orchestration.fakes import ScriptedGenerator
from orchestration.rag_pipeline import (
    LivePipelineSource,
    PrecomputedRerankedSource,
    RAGPipeline,
    RunVersions,
)
from orchestration.wiring import ServiceSettings, build_ask_service
from reranking.confidence import load_confidence_config
from reranking.pipeline import RetrievalPipeline
from reranking.reranker import Reranker, RerankerConfig
from retrieval.metadata_filters import metadata_matches, normalize_metadata_filters
from retrieval.temporal import is_effective_at
from schemas.models import AskRequest, MetadataFilters
from scripts.run_rag_batch import main as batch_main

V1_METADATA_CONFIG = Path(__file__).resolve().parents[1] / "fixtures" / "metadata_extraction_v1.yaml"


def _chunk(
    chunk_id: str,
    *,
    doc_id: str,
    art_id: str,
    clause_id: str,
    effective_from: str | None,
    effective_to: str | None,
    validity_status: str,
    score: float = 0.92,
    rank: int = 1,
    text: str = "Nam từ đủ 20 tuổi trở lên, nữ từ đủ 18 tuổi trở lên mới được kết hôn.",
) -> dict[str, Any]:
    return {
        "chunk_id": chunk_id,
        "document_id": doc_id,
        "article_id": art_id,
        "clause_id": clause_id,
        "parent_clause_id": clause_id,
        "parent_id": art_id,
        "rank": rank,
        "score": score,
        "reranker_score": score,
        "chunk_text": text,
        "parent_text": text,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "metadata": {
            "validity_status": validity_status,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "document_title": f"Văn bản {doc_id}",
            "document_number": doc_id,
            "breadcrumb": f"{art_id} > {clause_id}",
            "article_number": art_id.rsplit("_", 1)[-1],
            "clause_number": clause_id.rsplit("_", 1)[-1],
        },
    }


class _FilteringRetriever:
    """In-memory live retriever that enforces temporal + metadata pre-filters."""

    def __init__(self, rows: list[dict[str, Any]]):
        self.rows = rows
        self.calls: list[dict[str, Any]] = []

    def search(
        self,
        query: str,
        top_k: int,
        *,
        as_of_date: str,
        metadata_filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        normalized = normalize_metadata_filters(metadata_filters)
        self.calls.append({"query": query, "as_of_date": as_of_date, "metadata_filters": normalized})
        hits = [
            dict(row)
            for row in self.rows
            if is_effective_at(row, as_of_date) and metadata_matches(row, normalized)
        ]
        for rank, row in enumerate(hits, 1):
            row["rank"] = rank
        return hits[:top_k]


class _IdentityReranker(Reranker):
    def __init__(self):
        super().__init__(
            RerankerConfig(enabled=True, backend="mock", model="identity", rerank_output_k=10, max_evidence=5, max_candidates=50)
        )

    def rerank(self, query: str, candidates: list[dict[str, Any]], top_k: int | None = None) -> list[dict[str, Any]]:
        limit = top_k or self.rerank_top_k
        ordered = sorted((dict(c) for c in candidates), key=lambda row: row["score"], reverse=True)[:limit]
        for rank, row in enumerate(ordered, 1):
            row["rank"] = rank
            row["reranker_score"] = row["score"]
        self.last_stats = {"reranked": len(ordered)}
        return ordered


@pytest.fixture(scope="module")
def enabled_extractor() -> MetadataFilterExtractor:
    # Fixture rows use Corpus v1 document IDs, so the extractor uses the v1 FR2.2 config.
    cfg = load_metadata_extraction_config(V1_METADATA_CONFIG).model_copy(update={"enabled": True})
    return MetadataFilterExtractor(cfg)


def _live_pipeline(rows: list[dict[str, Any]]) -> tuple[RAGPipeline, _FilteringRetriever]:
    retriever = _FilteringRetriever(rows)
    retrieval_pipe = RetrievalPipeline(retriever, _IdentityReranker(), retrieval_top_k=10, retriever_name="hybrid")
    source = LivePipelineSource(retrieval_pipe)
    confidence = load_confidence_config()
    versions = RunVersions(
        corpus_version="sha256:testcorpus",
        retrieval_config_version="sha256:testretrieval",
        threshold_config_version=confidence.threshold_config_version,
    )
    pipeline = RAGPipeline(
        source,
        ScriptedGenerator(),
        versions=versions,
        confidence=confidence,
        rerank_top_k=5,
        max_context_chars=6000,
        run_mode="C_production_rag",
    )
    return pipeline, retriever


@pytest.mark.req("FR2.2-AC1")
@pytest.mark.req("FR2.2-AC11")
def test_ask_service_live_prefilter_trace_and_no_raw_query_in_logs(enabled_extractor):
    rows = [
        _chunk(
            "c_art8",
            doc_id="l_52_2014_qh13",
            art_id="l_52_2014_qh13_art_8",
            clause_id="l_52_2014_qh13_art_8_clause_1",
            effective_from="2015-01-01",
            effective_to=None,
            validity_status="Còn hiệu lực",
            score=0.88,
        ),
        _chunk(
            "c_art9",
            doc_id="l_52_2014_qh13",
            art_id="l_52_2014_qh13_art_9",
            clause_id="l_52_2014_qh13_art_9_clause_1",
            effective_from="2015-01-01",
            effective_to=None,
            validity_status="Còn hiệu lực",
            score=0.99,
        ),
        _chunk(
            "c_other",
            doc_id="nd_123_2015_nd_cp",
            art_id="nd_123_2015_nd_cp_art_8",
            clause_id="nd_123_2015_nd_cp_art_8_clause_1",
            effective_from="2016-01-01",
            effective_to=None,
            validity_status="Còn hiệu lực",
            score=0.99,
        ),
    ]
    pipeline, retriever = _live_pipeline(rows)
    sink = ListEventSink()
    service = AskService(
        RuleRouterAdapter(),
        pipeline,
        sink=sink,
        today=lambda: date(2026, 11, 30),
        metadata_extractor=enabled_extractor,
    )
    secret_phrase = "tình huống nhạy cảm riêng tư 987654"
    query = f"Theo Điều 8 Luật Hôn nhân và gia đình 2014, nữ bao nhiêu tuổi được kết hôn trong {secret_phrase}?"
    outcome = service.run(AskRequest(query=query))

    assert outcome.rag is not None
    candidates = outcome.rag.record.retrieval_trace["candidates"]
    assert len(candidates) == 1
    assert all(c["document_id"] == "l_52_2014_qh13" and c["article_id"] == "l_52_2014_qh13_art_8" for c in candidates)
    assert len(retriever.calls) == 1

    filters_trace = outcome.rag.record.retrieval_trace["filters"]
    assert filters_trace["metadata_filters"] == {
        "document_ids": ["l_52_2014_qh13"],
        "article_ids": ["l_52_2014_qh13_art_8"],
    }
    assert filters_trace["filter_mode"] == "prefilter"
    assert filters_trace["metadata_filter_fallback"] is None
    assert filters_trace["extraction"]["version"] == "metadata_extraction_v1"
    assert filters_trace["extraction"]["rules"] == [1]
    assert filters_trace["extraction"]["skipped"] is None
    assert filters_trace["extraction"]["document_mentions"] == 1
    assert filters_trace["extraction"]["text_versions_added"] == 0
    assert filters_trace["extraction"]["corpus_sha256"]

    extracted_events = [e for e in outcome.events if e.event_type == "metadata_filters_extracted"]
    assert len(extracted_events) == 1
    assert extracted_events[0].stage == "router"
    assert extracted_events[0].status == "ok"
    assert extracted_events[0].masked_metadata["filter_fields"] == ["article_ids", "document_ids"]
    assert extracted_events[0].masked_metadata["document_count"] == 1

    # NFR7.2: raw query text must never appear in retrieval_trace.filters or any LogEvent.
    assert secret_phrase not in json.dumps(filters_trace, ensure_ascii=False)
    for event in outcome.events:
        assert secret_phrase not in json.dumps(event.model_dump(mode="json"), ensure_ascii=False)


@pytest.mark.req("FR2.2-AC2")
def test_ambiguous_family_law_selects_effective_version_by_as_of_date(enabled_extractor):
    rows = [
        _chunk(
            "c_1986",
            doc_id="l_21_lct_hdnn7",
            art_id="l_21_lct_hdnn7_art_5",
            clause_id="l_21_lct_hdnn7_art_5_clause_1",
            effective_from="1987-01-03",
            effective_to="2001-01-01",
            validity_status="Hết hiệu lực",
            score=0.95,
        ),
        _chunk(
            "c_2000",
            doc_id="l_22_2000_qh10",
            art_id="l_22_2000_qh10_art_9",
            clause_id="l_22_2000_qh10_art_9_clause_1",
            effective_from="2001-01-01",
            effective_to="2015-01-01",
            validity_status="Hết hiệu lực",
            score=0.95,
        ),
        _chunk(
            "c_2014",
            doc_id="l_52_2014_qh13",
            art_id="l_52_2014_qh13_art_8",
            clause_id="l_52_2014_qh13_art_8_clause_1",
            effective_from="2015-01-01",
            effective_to=None,
            validity_status="Còn hiệu lực",
            score=0.95,
        ),
        _chunk(
            "c_nd",
            doc_id="nd_123_2015_nd_cp",
            art_id="nd_123_2015_nd_cp_art_1",
            clause_id="nd_123_2015_nd_cp_art_1_clause_1",
            effective_from="2016-01-01",
            effective_to=None,
            validity_status="Còn hiệu lực",
            score=0.99,
        ),
    ]
    pipeline, _ = _live_pipeline(rows)
    service = AskService(
        RuleRouterAdapter(),
        pipeline,
        today=lambda: date(2026, 11, 30),
        metadata_extractor=enabled_extractor,
    )
    current = service.run(
        AskRequest(query="Luật hôn nhân và gia đình quy định tuổi kết hôn thế nào?", as_of_date="2026-11-30")
    )
    assert current.rag is not None
    assert [c["document_id"] for c in current.rag.record.retrieval_trace["candidates"]] == ["l_52_2014_qh13"]

    historical = service.run(
        AskRequest(query="Luật hôn nhân và gia đình quy định tuổi kết hôn thế nào?", as_of_date="1995-06-01")
    )
    assert historical.rag is not None
    assert [c["document_id"] for c in historical.rag.record.retrieval_trace["candidates"]] == ["l_21_lct_hdnn7"]


@pytest.mark.req("FR2.2-AC4")
def test_fallback_drops_metadata_filter_but_keeps_temporal_filter_on_empty_result(enabled_extractor):
    rows = [
        _chunk(
            "c_2000_expired",
            doc_id="l_22_2000_qh10",
            art_id="l_22_2000_qh10_art_9",
            clause_id="l_22_2000_qh10_art_9_clause_1",
            effective_from="2001-01-01",
            effective_to="2015-01-01",
            validity_status="Hết hiệu lực",
            score=0.98,
        ),
        _chunk(
            "c_2014_active",
            doc_id="l_52_2014_qh13",
            art_id="l_52_2014_qh13_art_8",
            clause_id="l_52_2014_qh13_art_8_clause_1",
            effective_from="2015-01-01",
            effective_to=None,
            validity_status="Còn hiệu lực",
            score=0.90,
        ),
    ]
    pipeline, retriever = _live_pipeline(rows)
    service = AskService(
        RuleRouterAdapter(),
        pipeline,
        today=lambda: date(2026, 11, 30),
        metadata_extractor=enabled_extractor,
    )
    outcome = service.run(
        AskRequest(query="Theo Luật Hôn nhân và gia đình 2000, tuổi kết hôn là bao nhiêu?", as_of_date="2026-11-30")
    )
    assert outcome.rag is not None
    assert len(retriever.calls) == 2
    assert retriever.calls[0]["as_of_date"] == "2026-11-30"
    assert retriever.calls[0]["metadata_filters"] == {"document_ids": ("l_22_2000_qh10",)}
    assert retriever.calls[1]["as_of_date"] == "2026-11-30"
    assert retriever.calls[1]["metadata_filters"] == {}

    # Temporal filter stays enforced: expired Law 2000 is never returned.
    candidates = outcome.rag.record.retrieval_trace["candidates"]
    assert [c["document_id"] for c in candidates] == ["l_52_2014_qh13"]

    filters_trace = outcome.rag.record.retrieval_trace["filters"]
    assert filters_trace["metadata_filter_fallback"] == "no_match"
    assert filters_trace["metadata_filters"] is None
    assert filters_trace["filter_mode"] == "prefilter"

    dropped = [e for e in outcome.events if e.event_type == "metadata_filter_dropped"]
    assert len(dropped) == 1
    assert dropped[0].stage == "retrieval"
    assert dropped[0].status == "fallback"
    assert dropped[0].masked_metadata["reason"] == "no_match"


@pytest.mark.req("FR2.2-AC4")
def test_no_fallback_on_low_confidence_or_when_disabled():
    low_row = _chunk(
        "c_low",
        doc_id="l_52_2014_qh13",
        art_id="l_52_2014_qh13_art_8",
        clause_id="l_52_2014_qh13_art_8_clause_1",
        effective_from="2015-01-01",
        effective_to=None,
        validity_status="Còn hiệu lực",
        score=0.10,
    )
    other_high = _chunk(
        "c_other",
        doc_id="nd_123_2015_nd_cp",
        art_id="nd_123_2015_nd_cp_art_1",
        clause_id="nd_123_2015_nd_cp_art_1_clause_1",
        effective_from="2016-01-01",
        effective_to=None,
        validity_status="Còn hiệu lực",
        score=0.95,
    )
    pipeline, retriever = _live_pipeline([low_row, other_high])
    result = pipeline.run(
        query_id="Q_LOW",
        query="Theo Luật Hôn nhân và gia đình 2014",
        as_of_date="2026-11-30",
        as_of_date_source="user_input",
        metadata_filters=MetadataFilters(document_ids=["l_52_2014_qh13"]),
    )
    assert len(retriever.calls) == 1
    assert result.record.abstention_reason == "LOW_CONFIDENCE"
    assert result.record.retrieval_trace["filters"]["metadata_filter_fallback"] is None

    # Fallback explicitly disabled: stays EMPTY_RETRIEVAL with one fetch.
    pipeline_no_fb, retriever_no_fb = _live_pipeline([other_high])
    empty_res = pipeline_no_fb.run(
        query_id="Q_NOFB",
        query="Theo Luật Hôn nhân và gia đình 2014",
        as_of_date="2026-11-30",
        as_of_date_source="user_input",
        metadata_filters=MetadataFilters(document_ids=["l_52_2014_qh13"]),
        fallback_on_empty=False,
    )
    assert len(retriever_no_fb.calls) == 1
    assert empty_res.record.abstention_reason == "EMPTY_RETRIEVAL"
    assert empty_res.record.retrieval_trace["filters"]["metadata_filter_fallback"] is None


@pytest.mark.req("FR2.2-AC10")
def test_extractor_never_runs_for_general_chat_or_out_of_scope(enabled_extractor):
    class _SpyExtractor:
        def __init__(self, inner: MetadataFilterExtractor):
            self.inner = inner
            self.config = inner.config
            self.calls = 0

        def extract(self, query: str):
            self.calls += 1
            return self.inner.extract(query)

    spy = _SpyExtractor(enabled_extractor)
    pipeline, retriever = _live_pipeline([])
    service = AskService(
        RuleRouterAdapter(),
        pipeline,
        today=lambda: date(2026, 11, 30),
        metadata_extractor=spy,
    )
    chat = service.run(AskRequest(query="Xin chào"))
    assert chat.response.route == "NON_LEGAL"
    assert not any(e.event_type == "metadata_filters_extracted" for e in chat.events)

    oos = service.run(AskRequest(query="Tội trộm cắp tài sản bị xử phạt thế nào theo Bộ luật Hình sự?"))
    assert oos.response.route == "LEGAL_OUT_OF_SCOPE"
    assert not any(e.event_type == "metadata_filters_extracted" for e in oos.events)

    assert spy.calls == 0
    assert len(retriever.calls) == 0


@pytest.mark.req("FR2.2-AC4")
@pytest.mark.req("FR2.2-AC11")
def test_precomputed_post_filter_reranks_and_falls_back_cleanly():
    rows = [
        _chunk(f"c_{i}", doc_id="doc_other", art_id="a1", clause_id="cl1",
               effective_from="2015-01-01", effective_to=None, validity_status="Còn hiệu lực",
               score=0.99 - i * 0.01, rank=i)
        for i in range(1, 4)
    ] + [
        _chunk("c_target_1", doc_id="doc_target", art_id="a8", clause_id="cl1",
               effective_from="2015-01-01", effective_to=None, validity_status="Còn hiệu lực",
               score=0.90, rank=4),
        _chunk("c_other_5", doc_id="doc_other", art_id="a2", clause_id="cl1",
               effective_from="2015-01-01", effective_to=None, validity_status="Còn hiệu lực",
               score=0.88, rank=5),
        _chunk("c_target_2", doc_id="doc_target", art_id="a8", clause_id="cl2",
               effective_from="2015-01-01", effective_to=None, validity_status="Còn hiệu lực",
               score=0.85, rank=6),
    ]
    envelope = {
        "query_id": "HN_PRE",
        "query": "Câu hỏi precomputed",
        "retriever": "hybrid_reranker",
        "as_of_date": "2026-11-30",
        "config": {
            "as_of_date": "2026-11-30",
            "temporal_filter": "retriever",
            "retriever": {"corpus_sha256": "abc123"},
            "reranker": {"backend": "cross_encoder", "candidate_text": "doc_chunk"},
        },
        "results": rows,
    }
    source = PrecomputedRerankedSource(
        [envelope], expected_corpus_sha256="abc123", expected_candidate_text="doc_chunk",
    )
    confidence = load_confidence_config()
    versions = RunVersions(
        corpus_version="sha256:abc123",
        retrieval_config_version="sha256:ret",
        threshold_config_version=confidence.threshold_config_version,
    )
    pipeline = RAGPipeline(
        source,
        ScriptedGenerator(),
        versions=versions,
        confidence=confidence,
        rerank_top_k=2,
        max_context_chars=6000,
        run_mode="C_production_rag",
    )
    matched = pipeline.run(
        query_id="HN_PRE",
        query="Câu hỏi precomputed",
        as_of_date="2026-11-30",
        as_of_date_source="benchmark",
        metadata_filters=MetadataFilters(document_ids=["doc_target"]),
    )
    candidates = matched.record.retrieval_trace["candidates"]
    assert [c["chunk_id"] for c in candidates] == ["c_target_1", "c_target_2"]
    assert [c["rank"] for c in candidates] == [1, 2]
    assert matched.record.retrieval_trace["filters"]["filter_mode"] == "post_filter_precomputed"
    assert matched.record.retrieval_trace["filters"]["metadata_filter_fallback"] is None
    assert matched.record.retrieval_trace["filters"]["metadata_filters"] == {"document_ids": ["doc_target"]}
    # Stored envelope remains unmutated.
    assert len(source.envelopes["HN_PRE"]["results"]) == 6

    fallback = pipeline.run(
        query_id="HN_PRE",
        query="Câu hỏi precomputed",
        as_of_date="2026-11-30",
        as_of_date_source="benchmark",
        metadata_filters=MetadataFilters(document_ids=["doc_missing"]),
    )
    assert [c["chunk_id"] for c in fallback.record.retrieval_trace["candidates"]] == ["c_1", "c_2"]
    assert fallback.record.retrieval_trace["filters"]["filter_mode"] == "post_filter_precomputed"
    assert fallback.record.retrieval_trace["filters"]["metadata_filter_fallback"] == "no_match"
    assert fallback.record.retrieval_trace["filters"]["metadata_filters"] is None


@pytest.mark.req("FR2.2-AC11")
def test_wiring_respects_config_enabled_and_batch_forbids_official_metadata_flag(tmp_path, capsys):
    default_service = build_ask_service(ServiceSettings(mode="mock"))
    assert isinstance(default_service.metadata_extractor, MetadataFilterExtractor)
    assert default_service.metadata_extractor.config.enabled is True

    cfg_dict = load_metadata_extraction_config().model_dump()
    cfg_dict["enabled"] = False
    disabled_cfg_path = tmp_path / "metadata_disabled.yaml"
    disabled_cfg_path.write_text(yaml.safe_dump(cfg_dict, allow_unicode=True), encoding="utf-8")
    disabled_service = build_ask_service(
        ServiceSettings(mode="mock", metadata_extraction_config=str(disabled_cfg_path))
    )
    assert disabled_service.metadata_extractor is None

    ids_file = tmp_path / "ids.txt"
    ids_file.write_text("HN_001\n", encoding="utf-8")
    bench_file = tmp_path / "bench.json"
    bench_file.write_text(
        json.dumps([{"id": "HN_001", "question": "Q?", "as_of_date": "2026-11-30"}]),
        encoding="utf-8",
    )
    for official_flag in ("--allow-test-split", "--require-clean-checkout"):
        rc = batch_main([
            "--input", str(ids_file),
            "--benchmark", str(bench_file),
            "--output-dir", str(tmp_path / "out"),
            "--metadata-extraction",
            official_flag,
        ])
        assert rc == 2
        assert "--metadata-extraction" in capsys.readouterr().err


def _retrieval_config_with_corpus(tmp_path, corpus_path) -> str:
    from retrieval.settings import ROOT as REPO_ROOT

    config = yaml.safe_load((REPO_ROOT / "retrieval" / "config.yaml").read_text(encoding="utf-8"))
    config["retrieval"]["corpus_path"] = str(corpus_path)
    path = tmp_path / "retrieval_config.yaml"
    path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    return str(path)


@pytest.mark.req("FR2.2")
def test_extractor_reads_the_configured_corpus_and_checks_pipeline_hash(tmp_path, monkeypatch):
    from embedding.vector_store import chunk_file_sha256
    from orchestration import rag_pipeline

    chunk = {"chunk_id": "new_doc_art_99_clause_1_chunk_1", "document_id": "new_doc",
             "article_id": "new_doc_art_99", "article_number": 99, "clause_id": "new_doc_art_99_clause_1",
             "clause_ref": "Khoản 1", "text": "Điều bổ sung."}
    corpus = tmp_path / "release" / "chunks.jsonl"
    corpus.parent.mkdir()
    corpus.write_text(json.dumps(chunk, ensure_ascii=False) + "\n", encoding="utf-8")
    retrieval_config = _retrieval_config_with_corpus(tmp_path, corpus)
    config = load_metadata_extraction_config().model_copy(update={"enabled": True})
    expected = f"sha256:{chunk_file_sha256(corpus)}"

    extractor = rag_pipeline.build_metadata_extractor(config, retrieval_config=retrieval_config,
                                                      expected_corpus_version=expected)
    assert extractor.corpus_sha256 == chunk_file_sha256(corpus)
    assert extractor.articles[("new_doc", "99")] == "new_doc_art_99"
    assert extractor.clauses[("new_doc_art_99", "1")] == "new_doc_art_99_clause_1"
    with pytest.raises(ValueError, match="pipeline dùng sha256:stale"):
        rag_pipeline.build_metadata_extractor(config, retrieval_config=retrieval_config,
                                              expected_corpus_version="sha256:stale")

    # Live wiring passes the pipeline's corpus hash, so a stale extractor corpus fails at startup.
    class _Pipeline:
        versions = RunVersions(corpus_version="sha256:stale", retrieval_config_version="r",
                               threshold_config_version="t")

    monkeypatch.setattr(rag_pipeline, "build_pipeline", lambda **_: _Pipeline())
    with pytest.raises(ValueError, match="pipeline dùng sha256:stale"):
        build_ask_service(ServiceSettings(mode="live"))
