"""EMBEDDING_DEVICE: deployment choice of the torch device for the Dense query encoder."""
import sys
from types import SimpleNamespace

import pytest

import elasticsearch
import embedding.dense_retriever as dense_module
import embedding.vector_store as vector_store_module
import retrieval.hybrid_retriever as hybrid_module
from embedding.dense_retriever import DenseRetriever
from embedding.vector_store import LegalVectorStore
from reranking.pipeline import build_hybrid_retriever, load_retrieval_settings


@pytest.mark.parametrize("device", [None, "cpu"])
def test_dense_retriever_passes_device_to_sentence_transformer(monkeypatch, device):
    calls = []
    fake = SimpleNamespace(SentenceTransformer=lambda name, **kwargs: calls.append((name, kwargs)) or object())
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake)
    retriever = DenseRetriever(LegalVectorStore(use_qdrant=False), model_name="BAAI/bge-m3", device=device)
    retriever._load_st_model()
    assert calls == [("BAAI/bge-m3", {"device": device})]


@pytest.fixture
def stubbed_services(monkeypatch, tmp_path):
    built = {}

    class FakeClient:
        def __init__(self, url):
            self.indices = SimpleNamespace(exists=lambda index: True)

        def ping(self):
            return True

    class FakeStore:
        def __init__(self, **kwargs):
            pass

        def count(self):
            return 1

    def fake_dense(**kwargs):
        built["dense"] = kwargs
        return "dense"

    monkeypatch.setattr(elasticsearch, "Elasticsearch", FakeClient)
    monkeypatch.setattr(vector_store_module, "LegalVectorStore", FakeStore)
    monkeypatch.setattr(vector_store_module, "chunk_file_sha256", lambda path: "0" * 64)
    monkeypatch.setattr(dense_module, "DenseRetriever", fake_dense)
    monkeypatch.setattr(hybrid_module, "ElasticsearchBM25Retriever", lambda *a, **k: "sparse")
    monkeypatch.setattr(hybrid_module, "HybridRetriever", lambda sparse, dense, config: (sparse, dense))
    corpus = tmp_path / "chunks.jsonl"
    corpus.write_text("{}\n", encoding="utf-8")
    settings = {**load_retrieval_settings(), "corpus_path": str(corpus)}
    return built, settings, tmp_path


@pytest.mark.parametrize("value, expected", [(None, None), ("cpu", "cpu"), (" cuda:0 ", "cuda:0"), ("  ", None)])
def test_build_hybrid_retriever_reads_embedding_device(monkeypatch, stubbed_services, value, expected):
    built, settings, tmp_path = stubbed_services
    if value is None:
        monkeypatch.delenv("EMBEDDING_DEVICE", raising=False)
    else:
        monkeypatch.setenv("EMBEDDING_DEVICE", value)
    assert build_hybrid_retriever(settings, elasticsearch_url="http://es", qdrant_path=str(tmp_path / "q")) == (
        "sparse", "dense")
    assert built["dense"]["device"] == expected
