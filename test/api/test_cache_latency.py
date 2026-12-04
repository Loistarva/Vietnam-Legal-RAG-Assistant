from statistics import quantiles

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.settings import ApiSettings
from orchestration.wiring import ServiceSettings, build_ask_service


@pytest.mark.req("NFR2.2-AC1")
def test_p95_for_200_verified_answer_hits():
    service = build_ask_service(ServiceSettings(mode="mock", cache_enabled=True))
    key = "local cache latency test"
    app = create_app(settings=ApiSettings(api_keys=key, rate_limit_enabled=False), service=service)
    with TestClient(app, headers={"X-API-Key": key}) as client:
        query = {"query": "Nam phải đủ bao nhiêu tuổi để kết hôn?"}
        assert client.post("/api/v1/ask", json=query).json()["status"] == "SUCCESS"
        times = []
        for _ in range(200):
            result = client.post("/api/v1/ask", json=query)
            assert result.status_code == 200
            body = result.json()
            assert body["status"] == "SUCCESS" and body["timings"]["cache_lookup_ms"] is not None
            times.append(body["timings"]["total_ms"])
    assert service.answer_cache.backend.stats()["hits"] == 200
    assert quantiles(times, n=100)[94] < 200
