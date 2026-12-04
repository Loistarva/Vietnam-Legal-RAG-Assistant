"""Live service probes on disposable synthetic resources, never on an active index.

DEV4_LIVE_ES_URL / DEV4_LIVE_QDRANT_URL explicitly opt in. These probes do not
claim ranking parity or application API+batch acceptance (see the runbook).
"""
from concurrent.futures import ThreadPoolExecutor
import os
from uuid import uuid4

import pytest

from embedding.vector_store import LegalVectorStore, normalize_chunk_record
from retrieval.hybrid_retriever import ElasticsearchBM25Retriever

pytestmark = [pytest.mark.live, pytest.mark.req("FR2.4-AC4")]


def rows():
    return [normalize_chunk_record({
        "chunk_id": cid, "chunk_text": "synthetic", "embed_text": "synthetic",
        "document_id": doc, "article_id": "article", "clause_id": "clause",
        "parent_clause_id": "clause", "parent_id": "parent",
        "effective_from": start, "effective_to": end, "validity_status": "Còn hiệu lực",
        "metadata": {"document_type": "law", "document_number": "SYNTHETIC"},
    }) for cid, doc, start, end in (
        ("old", "A", "2000-01-01", "2020-01-01"),
        ("current", "A", "2020-01-01", None),
        ("future", "A", "2030-01-01", None),
        ("other", "B", "2000-01-01", None))]


@pytest.mark.req("FR2.4-AC4")
def test_live_es_temporal_and_metadata_before_top_k():
    url = os.getenv("DEV4_LIVE_ES_URL")
    if not url:
        pytest.skip("Set DEV4_LIVE_ES_URL to run the real Elasticsearch probe")
    from elasticsearch import Elasticsearch
    from retrieval.settings import load_settings
    settings = load_settings()
    client = Elasticsearch(url)
    name = "dev4-temporal-" + uuid4().hex
    retriever = ElasticsearchBM25Retriever(client, name, settings=settings)
    created = False
    try:
        client.indices.create(index=name, mappings={
            "_meta": {"bm25_tokenizer": retriever.tokenizer,
                      "bm25_tokenizer_version": retriever.tokenizer_version,
                      "bm25_text_field": retriever.text_field},
            "properties": {"effective_from": {"type": "date"}, "effective_to": {"type": "date"},
                           "document_id": {"type": "keyword"}}})
        created = True
        for row in rows():
            client.index(index=name, id=row["chunk_id"], document={
                **row, "content": "synthetic", retriever.text_field: "synthetic"})
        client.indices.refresh(index=name)
        for day, expected in (("2019-12-31", {"old"}), ("2020-01-01", {"current"}),
                              ("2029-12-31", {"current"}), ("2030-01-01", {"current", "future"})):
            hits = retriever.search("synthetic", 20, as_of_date=day, metadata_filters={"document_ids": ["A"]})
            assert {r["chunk_id"] for r in hits} == expected
        assert retriever.search("synthetic", 1, as_of_date="2020-01-01", metadata_filters={"document_ids": ["missing"]}) == []
        assert [r["chunk_id"] for r in retriever.search("synthetic", 1, as_of_date="2020-01-01", metadata_filters={"document_ids": ["A"]})] == ["current"]
    finally:
        if created:
            client.indices.delete(index=name)
        client.close()


@pytest.mark.req("NFR5.2")
def test_live_qdrant_two_independent_clients_concurrently():
    url = os.getenv("DEV4_LIVE_QDRANT_URL")
    if not url:
        pytest.skip("Set DEV4_LIVE_QDRANT_URL to run the real Qdrant server probe")
    name = "dev4_concurrency_" + uuid4().hex
    first = LegalVectorStore(collection_name=name, dimension=2, url=url, create_if_missing=True)
    second = None
    try:
        first.upsert_chunks(rows(), [[1.0, 0.0]] * 4)
        second = LegalVectorStore(collection_name=name, dimension=2, url=url)

        def search(store):
            for _ in range(10):
                found = store.search([1.0, 0.0], 10, as_of_date="2020-01-01", filters={"document_ids": ["A"]})
                assert {r["chunk_id"] for r in found} == {"current"}
            return 10

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(search, store) for store in (first, second)]
            assert [f.result() for f in futures] == [10, 10]
    finally:
        if second:
            second.client.close()
        first.client.delete_collection(name)
        first.client.close()
