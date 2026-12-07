"""Offline filter parity: production ES adapter, local Qdrant and saved candidates.

ES uses an independent minimal DSL evaluator, not the shared Python predicate.
These tests verify eligible chunks, not ranking equality or a live ES cluster.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from embedding.vector_store import LegalVectorStore, normalize_chunk_record
from reranking.pipeline import PrecomputedRetriever, RetrievalPipeline
from retrieval.adapter import RetrievalAdapter
from retrieval.hybrid_retriever import ElasticsearchBM25Retriever


def _value(record, dotted_key):
    value = record
    for key in dotted_key.split("."):
        value = value.get(key) if isinstance(value, dict) else None
    return value


def _es_matches(record, condition):
    if "term" in condition:
        return all(_value(record, key) == value for key, value in condition["term"].items())
    if "terms" in condition:
        return all(_value(record, key) in values for key, values in condition["terms"].items())
    if "exists" in condition:
        return _value(record, condition["exists"]["field"]) is not None
    if "range" in condition:
        for key, bounds in condition["range"].items():
            actual = _value(record, key)
            if actual is None:
                return False
            if "lte" in bounds and actual > bounds["lte"]:
                return False
            if "gt" in bounds and actual <= bounds["gt"]:
                return False
        return True
    if "bool" in condition:
        clauses = condition["bool"]
        return (
            not any(_es_matches(record, c) for c in clauses.get("must_not", []))
            and sum(_es_matches(record, c) for c in clauses.get("should", []))
            >= clauses.get("minimum_should_match", 0)
        )
    raise AssertionError(f"Unexpected Elasticsearch filter: {condition}")


@pytest.fixture()
def branches(monkeypatch):
    specs = [
        ("old", "law-A", "2000-01-01", "2020-01-01", "Hết hiệu lực"),
        ("future", "law-A", "2030-01-01", None, "Còn hiệu lực"),
        ("other", "law-B", "2000-01-01", None, "Còn hiệu lực"),
        ("current", "law-A", "2020-01-01", None, "Còn hiệu lực"),
        ("open", "law-A", None, None, "Không xác định"),
    ]
    records = []
    for index, (chunk_id, doc, start, end, status) in enumerate(specs, 1):
        row = normalize_chunk_record({
            "chunk_id": chunk_id, "chunk_text": "Synthetic legal text",
            "embed_text": "Synthetic legal text",
            "parent_id": "parent", "parent_clause_id": "clause",
            "document_id": doc, "article_id": "article", "clause_id": "clause",
            "effective_from": start, "effective_to": end, "validity_status": status,
            "metadata": {"document_type": "law", "document_number": "SYNTHETIC"},
        })
        row.update(rank=index, score=1.0 / index)
        records.append(row)

    class ElasticsearchFixture:
        def search(self, *, index, size, query):
            # Interpret the actual filter built by ElasticsearchBM25Retriever.
            eligible = [r for r in records if all(
                _es_matches(r, condition) for condition in query["bool"]["filter"]
            )]
            return {"hits": {"hits": [
                {"_id": r["chunk_id"], "_source": r, "_score": r["score"]}
                for r in eligible[:size]
            ]}}

    client = ElasticsearchFixture()
    es = ElasticsearchBM25Retriever(client, "synthetic-index")
    client.indices = SimpleNamespace(get_mapping=lambda index: {index: {"mappings": {"_meta": {
        "bm25_tokenizer": es.tokenizer, "bm25_tokenizer_version": es.tokenizer_version,
        "bm25_text_field": es.text_field,
    }}}})
    monkeypatch.setattr("retrieval.hybrid_retriever._segment_bm25_query", lambda query, **kw: query)
    store = LegalVectorStore(
        collection_name="dev4-filter-conformance", dimension=2,
        storage_path=":memory:", use_qdrant=True,
    )
    # Require the real local Qdrant filter engine; never silently use memory fallback.
    assert store.use_qdrant and store.client is not None
    store.upsert_chunks(records, [[1.0, index / 10] for index in range(len(records))])
    try:
        yield es, store, records
    finally:
        store.client.close()


@pytest.mark.req("FR2.4-AC4")
@pytest.mark.parametrize("as_of_date,filters,expected", [
    ("1999-12-31", {"document_id": "law-A"}, {"open"}),
    ("2000-01-01", {"document_id": "law-A"}, {"old", "open"}),
    ("2019-12-31", {"document_id": "law-A"}, {"old", "open"}),
    ("2020-01-01", {"document_id": "law-A"}, {"current", "open"}),
    ("2020-01-02", {"document_id": "law-A"}, {"current", "open"}),
    ("2029-12-31", {"document_id": "law-A"}, {"current", "open"}),
    ("2030-01-01", {"document_id": "law-A"}, {"future", "current", "open"}),
    ("2020-01-01", {"document_id": "law-B"}, {"other"}),
    ("2020-01-01", {"document_id": "missing"}, set()),
    ("2020-01-01", {"document_number": "SYNTHETIC", "document_type": "law",
                    "article_id": "article", "clause_id": "clause",
                    "validity_status": "Còn hiệu lực"}, {"other", "current"}),
    ("2020-01-01", {}, {"other", "current", "open"}),
])
def test_same_eligible_chunks_across_three_branches(branches, as_of_date, filters, expected):
    es, store, records = branches
    saved = PrecomputedRetriever([{
        "query_id": "Q", "query": "query", "top_k": len(records),
        "config": {"as_of_date": as_of_date}, "results": records,
    }])
    sparse = es.search("query", len(records), as_of_date=as_of_date, metadata_filters=filters)
    dense = store.search([1.0, 0.0], len(records), as_of_date=as_of_date, filters=filters)
    precomputed = saved.search("query", len(records), query_id="Q", as_of_date=as_of_date,
                               metadata_filters=filters)
    assert {r["chunk_id"] for r in sparse} == expected
    assert {r["chunk_id"] for r in dense} == expected
    assert {r["chunk_id"] for r in precomputed} == expected


@pytest.mark.req("FR2.4-AC4")
def test_filters_before_top_k_and_saved_pool_reaches_canonical_adapter(branches):
    es, store, records = branches
    saved = PrecomputedRetriever([{
        "query_id": "Q", "query": "query", "top_k": len(records),
        "config": {"as_of_date": "2020-01-01"}, "results": records,
    }])
    filters = {"document_id": "law-A", "validity_status": "Còn hiệu lực"}
    assert [r["chunk_id"] for r in es.search(
        "query", 1, as_of_date="2020-01-01", metadata_filters=filters,
    )] == ["current"]
    assert [r["chunk_id"] for r in store.search(
        [1.0, 0.0], 1, as_of_date="2020-01-01", filters=filters,
    )] == ["current"]
    pipeline = RetrievalPipeline(saved, None, retrieval_top_k=len(records), retriever_name="precomputed")
    adapter = RetrievalAdapter(pipeline, corpus_hash="a" * 64, retrieval_config_version="fixture-v1")
    bundle, trace = adapter.retrieve_with_trace(
        "query", "2020-01-01", {"query_id": "Q", "top_k": 1}, filters=filters,
        corpus_version="synthetic-v1", as_of_date_source="benchmark",
    )
    assert [r.chunk_id for r in bundle.candidates] == ["current"]
    assert trace["returned_candidate_count"] == 1


@pytest.mark.req("FR2.4-AC4")
def test_precomputed_rejects_wrong_date_and_unknown_filters(branches):
    _, _, records = branches
    saved = PrecomputedRetriever([{
        "query_id": "Q", "query": "query", "top_k": len(records),
        "config": {"as_of_date": "2020-01-01"}, "results": records,
    }])
    with pytest.raises(ValueError, match="as_of_date"):
        saved.search("query", 5, query_id="Q", as_of_date="2020-01-02")
    with pytest.raises(ValueError, match="không hỗ trợ"):
        saved.search("query", 5, query_id="Q", as_of_date="2020-01-01",
                     metadata_filters={"unsupported": "value"})


@pytest.mark.req("FR2.2-AC8")
@pytest.mark.parametrize("as_of_date,filters,expected", [
    ("2020-01-01", {"document_ids": ["law-A", "law-B"]}, {"other", "current", "open"}),
    ("2019-12-31", {"document_ids": ["law-A"]}, {"old", "open"}),
    ("2020-01-01", {"document_ids": ["law-A"], "article_ids": ["article"]}, {"current", "open"}),
    ("2020-01-01", {"document_ids": ["law-B"], "clause_ids": ["clause"]}, {"other"}),
    ("2020-01-01", {"document_ids": ["missing-1", "missing-2"]}, set()),
])
def test_multi_id_filters_match_across_es_qdrant_memory_and_precomputed(branches, as_of_date, filters, expected):
    es, store, records = branches
    memory_store = LegalVectorStore(collection_name="dev4-memory-parity", dimension=2, use_qdrant=False)
    memory_store.upsert_chunks(records, [[1.0, index / 10] for index in range(len(records))])
    saved = PrecomputedRetriever([{
        "query_id": "Q", "query": "query", "top_k": len(records),
        "config": {"as_of_date": as_of_date}, "results": records,
    }])
    sparse = es.search("query", len(records), as_of_date=as_of_date, metadata_filters=filters)
    dense = store.search([1.0, 0.0], len(records), as_of_date=as_of_date, filters=filters)
    memory = memory_store.search([1.0, 0.0], len(records), as_of_date=as_of_date, filters=filters)
    precomputed = saved.search("query", len(records), query_id="Q", as_of_date=as_of_date,
                               metadata_filters=filters)
    assert {r["chunk_id"] for r in sparse} == expected
    assert {r["chunk_id"] for r in dense} == expected
    assert {r["chunk_id"] for r in memory} == expected
    assert {r["chunk_id"] for r in precomputed} == expected


@pytest.mark.req("FR2.2-AC2")
@pytest.mark.req("FR2.2-AC8")
def test_multi_version_family_law_temporal_plus_document_ids_parity(monkeypatch):
    specs = [
        ("c1986", "l_21_lct_hdnn7", "1987-01-03", "2001-01-01", "Hết hiệu lực"),
        ("c2000", "l_22_2000_qh10", "2001-01-01", "2015-01-01", "Hết hiệu lực"),
        ("c2014", "l_52_2014_qh13", "2015-01-01", None, "Còn hiệu lực"),
        ("cother", "nd_123_2015_nd_cp", "2016-01-01", None, "Còn hiệu lực"),
    ]
    records = []
    for index, (chunk_id, doc, start, end, status) in enumerate(specs, 1):
        row = normalize_chunk_record({
            "chunk_id": chunk_id, "chunk_text": "Tuổi kết hôn",
            "embed_text": "Tuổi kết hôn",
            "parent_id": f"{doc}_art_8", "parent_clause_id": f"{doc}_art_8_clause_1",
            "document_id": doc, "article_id": f"{doc}_art_8", "clause_id": f"{doc}_art_8_clause_1",
            "effective_from": start, "effective_to": end, "validity_status": status,
            "metadata": {"document_type": "Luật", "document_number": doc},
        })
        row.update(rank=index, score=1.0 / index)
        records.append(row)

    class ElasticsearchFixture:
        def search(self, *, index, size, query):
            eligible = [r for r in records if all(
                _es_matches(r, condition) for condition in query["bool"]["filter"]
            )]
            return {"hits": {"hits": [
                {"_id": r["chunk_id"], "_source": r, "_score": r["score"]}
                for r in eligible[:size]
            ]}}

    client = ElasticsearchFixture()
    es = ElasticsearchBM25Retriever(client, "family-law-index")
    client.indices = SimpleNamespace(get_mapping=lambda index: {index: {"mappings": {"_meta": {
        "bm25_tokenizer": es.tokenizer, "bm25_tokenizer_version": es.tokenizer_version,
        "bm25_text_field": es.text_field,
    }}}})
    monkeypatch.setattr("retrieval.hybrid_retriever._segment_bm25_query", lambda query, **kw: query)
    store = LegalVectorStore(
        collection_name="dev4-family-law-parity", dimension=2,
        storage_path=":memory:", use_qdrant=True,
    )
    assert store.use_qdrant and store.client is not None
    store.upsert_chunks(records, [[1.0, index / 10] for index in range(len(records))])
    try:
        filters = {"document_ids": ["l_21_lct_hdnn7", "l_22_2000_qh10", "l_52_2014_qh13"]}
        for as_of_date, expected in (("2026-11-30", {"c2014"}), ("1995-06-01", {"c1986"})):
            saved = PrecomputedRetriever([{
                "query_id": "Q", "query": "query", "top_k": len(records),
                "config": {"as_of_date": as_of_date}, "results": records,
            }])
            assert {r["chunk_id"] for r in es.search("query", len(records), as_of_date=as_of_date, metadata_filters=filters)} == expected
            assert {r["chunk_id"] for r in store.search([1.0, 0.0], len(records), as_of_date=as_of_date, filters=filters)} == expected
            assert {r["chunk_id"] for r in saved.search("query", len(records), query_id="Q", as_of_date=as_of_date, metadata_filters=filters)} == expected
    finally:
        store.client.close()


@pytest.mark.req("FR2.2-AC9")
def test_retrieval_branches_reject_conflicting_and_oversized_list_filters(branches):
    es, store, records = branches
    saved = PrecomputedRetriever([{
        "query_id": "Q", "query": "query", "top_k": len(records),
        "config": {"as_of_date": "2020-01-01"}, "results": records,
    }])
    for invalid in (
        {"document_id": "law-A", "document_ids": ["law-B"]},
        {"document_ids": [f"doc-{i}" for i in range(31)]},
    ):
        with pytest.raises(ValueError, match="document_ids"):
            es.search("query", 5, as_of_date="2020-01-01", metadata_filters=invalid)
        with pytest.raises(ValueError, match="document_ids"):
            store.search([1.0, 0.0], 5, as_of_date="2020-01-01", filters=invalid)
        with pytest.raises(ValueError, match="document_ids"):
            saved.search("query", 5, query_id="Q", as_of_date="2020-01-01", metadata_filters=invalid)
