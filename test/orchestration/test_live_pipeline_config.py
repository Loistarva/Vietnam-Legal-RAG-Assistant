"""FR2.8-AC2: the live pipeline refuses to start without the cross-encoder reranker."""
from __future__ import annotations

from pathlib import Path

import pytest

import reranking.pipeline as reranking_pipeline
import reranking.reranker as reranking_reranker
from orchestration.fakes import ScriptedGenerator
from orchestration.rag_pipeline import DEFAULT_RERANK_CONFIG, RAGPipeline, build_pipeline


def rerank_config_copy(tmp_path: Path, old: str, new: str) -> Path:
    text = Path(DEFAULT_RERANK_CONFIG).read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "reranker.yaml"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return path


@pytest.fixture
def no_services(monkeypatch):
    """Record whether retrieval or the scorer would be built; never touches ES, Qdrant or a model."""
    calls: list[str] = []

    class FakeRetriever:
        def search(self, query, top_k, *, as_of_date):
            return []

    class FakeReranker:
        def rerank(self, query, candidates):
            return []

    def fake_retriever(settings, **kwargs):
        calls.append("retriever")
        return FakeRetriever()

    def fake_reranker(config, **kwargs):
        calls.append(f"reranker:{config.backend}")
        return FakeReranker()

    monkeypatch.setattr(reranking_pipeline, "build_hybrid_retriever", fake_retriever)
    monkeypatch.setattr(reranking_reranker, "build_reranker", fake_reranker)
    return calls


@pytest.mark.req("FR2.8-AC2")
@pytest.mark.parametrize(("old", "new"), [
    ("backend: cross_encoder", "backend: mock"),
    ("enabled: true", "enabled: false"),
], ids=["mock-backend", "reranker-disabled"])
def test_live_pipeline_without_cross_encoder_is_a_config_error(tmp_path, no_services, old, new):
    config = rerank_config_copy(tmp_path, old, new)
    with pytest.raises(ValueError, match="cần reranker cross_encoder"):
        build_pipeline(rerank_config=config, generator=ScriptedGenerator())
    assert no_services == []  # stops before any retrieval is built


@pytest.mark.req("FR2.8-AC2")
def test_live_pipeline_with_cross_encoder_builds(tmp_path, no_services):
    config = rerank_config_copy(tmp_path, "backend: cross_encoder", "backend: cross_encoder")
    pipeline = build_pipeline(rerank_config=config, generator=ScriptedGenerator())
    assert isinstance(pipeline, RAGPipeline)
    assert no_services == ["retriever", "reranker:cross_encoder"]
