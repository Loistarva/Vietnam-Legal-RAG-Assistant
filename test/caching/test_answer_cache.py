import json
from unittest.mock import Mock

import pytest

from caching.backend import MemoryCacheBackend
from caching.layers import AnswerCache, CacheLayer
from orchestration.ask_service import AskService, RuleRouterAdapter
from orchestration.fakes import build_mock_pipeline
from orchestration.wiring import ServiceSettings, build_ask_service
from schemas.models import AskRequest

LEGAL = "Nam phải đủ bao nhiêu tuổi để kết hôn?"


def service():
    return AskService(RuleRouterAdapter(), build_mock_pipeline(), answer_cache=AnswerCache(MemoryCacheBackend()))


@pytest.mark.req("FR2.9-AC1")
def test_hit_reuses_verified_display_only():
    app = service()
    first = app.run(AskRequest(query=LEGAL, request_id="first", session_id="old"))
    hit = app.run(AskRequest(query=LEGAL.lower().replace(" ", "  ").rstrip("?"), request_id="next", session_id="new"))
    assert first.response.status == hit.response.status == "SUCCESS"
    assert (app.pipeline.source.calls, app.pipeline.generator.calls) == (1, 1)
    assert hit.response.query_id != first.response.query_id
    assert (hit.response.request_id, hit.response.session_id) == ("next", "new")
    assert hit.versions == first.versions and hit.versions["gate_version"]
    assert hit.retrieval_trace["cache"]["served_from_query_id"] == first.response.query_id
    for name in ("answer", "citations", "evidence", "grounding_status"):
        assert getattr(hit.response, name) == getattr(first.response, name)
    event, = [e for e in hit.events if e.stage == "cache"]
    assert (event.event_type, event.status) == ("answer_cache_lookup", "hit")
    assert len(event.masked_metadata["cache_key_prefix"]) == 12
    assert hit.response.timings.cache_lookup_ms is not None


@pytest.mark.req("FR2.9-AC1")
@pytest.mark.req("NFR8.1")
def test_hit_does_not_replay_the_original_model_cost():
    app = service()
    generator = app.pipeline.generator
    scripted = generator.generate

    def paid(*args, **kwargs):
        generator.last_call_metadata = {"provider": "litellm", "cost_usd": 0.004, "fallback_status": "none"}
        return scripted(*args, **kwargs)

    generator.generate = paid
    first = app.run(AskRequest(query=LEGAL))
    hit = app.run(AskRequest(query=LEGAL))
    assert first.retrieval_trace["llm"]["cost_usd"] == 0.004
    assert hit.retrieval_trace["cache"]["answer"] == "hit"
    assert hit.retrieval_trace["llm"]["cost_usd"] == 0.0
    assert generator.calls == 1


@pytest.mark.req("FR2.9-AC2")
def test_different_effective_date_reaches_retrieval_and_gate():
    app = build_ask_service(ServiceSettings(mode="mock"))
    for date in ("2024-01-01", "2025-01-01"):
        outcome = app.run(AskRequest(query=LEGAL, as_of_date=date))
        assert outcome.response.as_of_date == date
        assert outcome.response.grounding_status == "PASS"
        assert outcome.rag.trace["cache"] == dict(answer="miss", retrieval="miss", prompt="miss")
    assert app.pipeline.source.calls == app.pipeline.generator.calls == 2


@pytest.mark.req("FR2.9-AC4")
@pytest.mark.parametrize("marker", ["empty", "low", "clarify", "timeout", "gate_fail", "fallback"])
def test_ineligible_results_are_never_written(marker, monkeypatch):
    app = service()
    if marker == "fallback":
        generate = app.pipeline.generator.generate

        def fallback(*args, **kwargs):
            return generate(*args, **kwargs).model_copy(update={"fallback_status": "fallback"})

        monkeypatch.setattr(app.pipeline.generator, "generate", fallback)
    request = AskRequest(query=f"{LEGAL} [mock:{marker}]")
    app.run(request)
    app.run(request)
    assert app.answer_cache.backend.stats()["entries"] == 0
    assert app.pipeline.source.calls == 2


@pytest.mark.req("FR2.9-AC7")
def test_followup_skips_lookup_and_write():
    app = service()
    request = AskRequest(query=LEGAL)
    app.run(request, skip_answer_cache=True)
    assert app.answer_cache.backend.stats() == dict(entries=0, hits=0, misses=0)
    app.run(request)
    stats = app.answer_cache.backend.stats()
    followup = app.run(request, skip_answer_cache=True)
    assert app.answer_cache.backend.stats() == stats
    assert followup.rag.trace["cache"]["answer"] == "disabled"
    assert app.pipeline.source.calls == 3


@pytest.mark.req("FR2.9-AC8")
def test_values_exclude_raw_questions_and_mask_external_pii():
    app = build_ask_service(ServiceSettings(mode="mock"))
    app.answer_cache.external_backend = True
    queries = [f"{LEGAL} Trường hợp số {i}?" for i in range(10)]
    for query in queries:
        result = app.run(AskRequest(query=query))
        assert result.response.status == "SUCCESS"
    for layer in (app.answer_cache, app.pipeline.source.layer, app.pipeline.generator.layer):
        assert layer.backend.stats()["entries"] == 10
        for key, (_, data) in layer.backend._entries.items():
            assert all(q not in key and q not in data.decode() for q in queries)
    display = result.response.model_copy(update={"answer": "Liên hệ person@example.com hoặc 0901234567."})
    app.answer_cache.store("masked", display, query=query, versions=result.versions, fallback_status="none", trace={})
    answer = json.loads(app.answer_cache.backend.get("masked"))["display"]["answer"]
    assert answer == "Liên hệ [EMAIL] hoặc [PHONE]."


@pytest.mark.req("FR2.9-AC8")
def test_external_answer_and_prompt_entries_mask_contact_details(monkeypatch):
    backend = Mock(wraps=MemoryCacheBackend())
    pipeline = build_mock_pipeline()
    generate = pipeline.generator.generate
    email, phone = "person@example.com", "0901234567"
    contact = f"Liên hệ {email} hoặc {phone}."

    def generate_with_contact(*args, **kwargs):
        response = generate(*args, **kwargs)
        answer = f"{response.answer} {contact}"
        return response.model_copy(update={"answer": answer, "raw_response": json.dumps({"answer": answer},
                                                                                       ensure_ascii=False)})

    monkeypatch.setattr(pipeline.generator, "generate", generate_with_contact)
    pipeline.configure_caches(prompt_cache=CacheLayer(backend, external_backend=True))
    app = AskService(RuleRouterAdapter(), pipeline, answer_cache=AnswerCache(backend, external_backend=True))
    result = app.run(AskRequest(query=LEGAL))
    assert result.response.status == "SUCCESS"
    assert contact in result.response.answer
    entries = {key: value for call in backend.set.call_args_list for key, value, _ in [call.args]}
    assert {key.split(":")[1] for key in entries} == {"answer", "prompt"}
    for key, value in entries.items():
        for private in (email, phone, LEGAL):
            assert private.encode() not in key.encode() + value
        assert b"[EMAIL]" in value and b"[PHONE]" in value


@pytest.mark.req("FR2.9")
@pytest.mark.parametrize("mode", ["cache_off", "skip_cache", "fallback_model"])
def test_outcome_versions_come_from_the_completed_run(mode, monkeypatch):
    app = AskService(RuleRouterAdapter(), build_mock_pipeline(),
                     answer_cache=None if mode == "cache_off" else AnswerCache(MemoryCacheBackend()))
    if mode == "fallback_model":
        generate = app.pipeline.generator.generate

        def fallback(*args, **kwargs):
            return generate(*args, **kwargs).model_copy(update={"fallback_status": "fallback", "model": "qwen2.5:3b"})

        monkeypatch.setattr(app.pipeline.generator, "generate", fallback)
    outcome = app.run(AskRequest(query=LEGAL), skip_answer_cache=mode == "skip_cache")
    assert outcome.response.status == "SUCCESS"
    record = outcome.rag.record
    for name in ("prompt_version", "corpus_version", "retrieval_config_version", "threshold_config_version"):
        assert outcome.versions[name] == getattr(record, name)
    assert outcome.versions["model"] == record.model
    if mode == "fallback_model":
        assert record.model == "qwen2.5:3b"


@pytest.mark.req("FR2.9-AC1")
def test_cache_hit_keeps_versions_of_the_original_run():
    app = service()
    first = app.run(AskRequest(query=LEGAL))
    hit = app.run(AskRequest(query=LEGAL))
    assert hit.rag is None and hit.versions == first.versions
    assert hit.versions["model"] == first.rag.record.model
