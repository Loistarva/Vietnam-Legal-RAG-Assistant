from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from caching.backend import MemoryCacheBackend
from caching.layers import CacheLayer, CachingGenerator
from orchestration.ask_service import AskService, RuleRouterAdapter
from orchestration.fakes import ScriptedGenerator, build_mock_pipeline
from schemas.models import AskRequest, GroundingResult

REQUEST = AskRequest(query="Nam phải đủ bao nhiêu tuổi để kết hôn?")


@pytest.mark.req("FR2.9-AC5")
def test_retrieval_hit_runs_downstream_stages():
    pipeline = build_mock_pipeline()
    pipeline.configure_caches(retrieval_cache=CacheLayer(MemoryCacheBackend()))
    resolve = Mock(side_effect=lambda rows: rows)
    pipeline.parent_resolver = SimpleNamespace(resolve=resolve)
    app = AskService(RuleRouterAdapter(), pipeline)
    app.run(REQUEST)
    hit = app.run(REQUEST)
    assert hit.response.grounding_status == "PASS"
    assert pipeline.source.calls == 1
    assert resolve.call_count == pipeline.generator.calls == 2
    assert hit.rag.trace["cache"]["retrieval"] == "hit"
    assert {"confidence_checked", "evidence_selected", "gate_decided"} <= {e.event_type for e in hit.events}


@pytest.mark.req("FR6.5-AC1")
def test_gate_can_reject_a_prompt_hit():
    pipeline = build_mock_pipeline()
    pipeline.configure_caches(prompt_cache=CacheLayer(MemoryCacheBackend()))
    app = AskService(RuleRouterAdapter(), pipeline)
    first = app.run(REQUEST)
    assert first.response.grounding_status == "PASS"
    pipeline.gate = lambda *args: GroundingResult(status="FAIL", is_grounded=False, reason="CITATION_INVALID")
    hit = app.run(REQUEST)
    assert hit.rag.trace["cache"]["prompt"] == "hit"
    assert hit.rag.trace["llm"]["cache_hit"]
    assert hit.response.status == "ABSTAIN" and hit.response.answer is None
    assert hit.rag.llm_response.query_id == hit.response.query_id
    assert hit.rag.llm_response.token_usage == first.rag.llm_response.token_usage
    assert pipeline.generator.calls == 1


@pytest.mark.req("FR6.5-AC2")
@pytest.mark.parametrize("field", ["prompt", "model", "temperature", "model_digest", "schema"])
def test_changed_prompt_or_runtime_misses(field, monkeypatch):
    source = ScriptedGenerator()
    generator = CachingGenerator(source, CacheLayer(MemoryCacheBackend()), corpus_version="test")
    args = dict(prompt="Luật", run_mode="C_production_rag", query_id="q", prompt_version="test")
    generator.generate(**args)
    if field == "prompt":
        args["prompt"] += " "
    elif field == "schema":
        args["schema"] = {"type": "object"}
    elif field == "model_digest":
        monkeypatch.setattr(source, field, "changed", raising=False)
    else:
        monkeypatch.setattr(source.config, field, 1 if field == "temperature" else "changed", raising=False)
    generator.generate(**args)
    assert source.calls == 2
    assert generator.last_call_metadata["cache_hit"] is False


@pytest.mark.req("FR6.5-AC2")
def test_fallback_response_is_not_cached_under_primary_key(monkeypatch):
    source = ScriptedGenerator()
    original = source.generate
    statuses = iter(["fallback", "none"])

    def scripted(*args, **kwargs):
        return original(*args, **kwargs).model_copy(update={"fallback_status": next(statuses)})

    monkeypatch.setattr(source, "generate", scripted)
    backend = MemoryCacheBackend()
    generator = CachingGenerator(source, CacheLayer(backend), corpus_version="test")
    args = dict(prompt="Luật", run_mode="C_production_rag", query_id="q", prompt_version="test")

    first = generator.generate(**args)
    assert first.fallback_status == "fallback"
    assert backend.stats()["entries"] == 0

    second = generator.generate(**args)
    assert second.fallback_status == "none"
    assert source.calls == 2
    assert backend.stats()["entries"] == 1

    third = generator.generate(**args)
    assert third.fallback_status == "none"
    assert source.calls == 2
    assert generator.last_call_metadata["cache_hit"] is True


@pytest.mark.req("FR6.5")
@pytest.mark.req("NFR8.1")
def test_prompt_hit_reports_no_model_cost_or_model_timings(monkeypatch):
    source = ScriptedGenerator()
    scripted = source.generate

    def paid(*args, **kwargs):
        source.last_call_metadata = {"provider": "litellm", "cost_usd": 0.004, "fallback_status": "none",
                                     "pii_masked": False}
        return scripted(*args, **kwargs).model_copy(update={"latency_ms": 8000.0, "ttft_model_ms": 900.0,
                                                            "eval_duration_ms": 7000.0})

    monkeypatch.setattr(source, "generate", paid)
    generator = CachingGenerator(source, CacheLayer(MemoryCacheBackend()), corpus_version="test")
    args = dict(prompt="Luật", run_mode="C_production_rag", query_id="q", prompt_version="test")
    miss = generator.generate(**args)
    assert generator.last_call_metadata["cost_usd"] == 0.004 and miss.latency_ms == 8000.0
    hit = generator.generate(**args)
    assert source.calls == 1
    assert generator.last_call_metadata["cache_hit"] is True
    assert generator.last_call_metadata["cost_usd"] == 0.0
    assert hit.latency_ms < 8000.0
    assert hit.ttft_model_ms is None and hit.eval_duration_ms is None
    assert hit.answer == miss.answer and hit.token_usage == miss.token_usage
