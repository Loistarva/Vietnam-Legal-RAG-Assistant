import pytest

from orchestration.wiring import ServiceSettings, build_ask_service
from schemas.models import AskRequest


@pytest.mark.req("FR2.9-AC11")
def test_restart_empties_serving_caches(tmp_path):
    config = tmp_path / "cache.yaml"
    config.write_text(
        "answer: {enabled: true}\nretrieval: {enabled: true}\nprompt: {enabled: true}\n",
        encoding="utf-8",
    )
    settings = ServiceSettings(mode="mock", cache_enabled=True, cache_config=str(config))
    request = AskRequest(query="Nam phải đủ bao nhiêu tuổi để kết hôn?", as_of_date="2025-01-01")

    service = build_ask_service(settings)
    assert service.run(request).response.status == "SUCCESS"
    for layer in (service.answer_cache, service.pipeline.source.layer, service.pipeline.generator.layer):
        assert layer.backend.stats()["entries"] > 0

    restarted = build_ask_service(settings)
    for layer in (restarted.answer_cache, restarted.pipeline.source.layer, restarted.pipeline.generator.layer):
        assert layer.backend.stats()["entries"] == 0
    result = restarted.run(request)
    assert result.response.status == "SUCCESS"
    assert result.rag.trace["cache"] == dict(answer="miss", retrieval="miss", prompt="miss")
    assert restarted.pipeline.generator.calls == 1
