"""HTTP API + cloud-wire stub: exercises the real summary orchestration and QA."""
import json

import pytest
import requests
from fastapi.testclient import TestClient

from api.main import create_app
from api.settings import ApiSettings
from orchestration.wiring import ServiceSettings, build_ask_service
from test.model_gateway.test_summary_cloud import completion
from test.summarization.fakes import FakeJsonGateway
from test.summarization.test_cloud_wiring import ENV
from test.summarization.test_pipeline import FIXTURE

pytestmark = pytest.mark.req("FR10.8")
KEY = "synthetic-internal-api-key-for-tests"


@pytest.mark.parametrize("defect,status", [(None, "PASS"), ("incomplete", "QA_FAILED")])
def test_upload_uses_cloud_json_transport_and_preserves_gate(monkeypatch, defect, status):
    monkeypatch.setattr("summarization.config.summary_environment", lambda: ENV)
    fake = FakeJsonGateway(defect=defect)
    calls = []
    def post(url, **kw):
        calls.append(url)
        assert kw["headers"]["Authorization"] == "Bearer synthetic-secret"
        messages = kw["json"]["messages"]
        schema = json.loads(messages[0]["content"].split("JSON schema:\n", 1)[1])
        data = fake.generate_json(messages[1]["content"], schema, before_attempt=lambda: 10)["data"]
        return completion(content=json.dumps(data, ensure_ascii=False))
    monkeypatch.setattr(requests, "post", post)
    with TestClient(create_app(settings=ApiSettings(api_keys=KEY),
                              service=build_ask_service(ServiceSettings(mode="mock")))) as client:
        result = client.post("/api/v1/summarize", headers={"X-API-Key": KEY},
                             files={"file": ("synthetic.txt", FIXTURE.read_bytes(), "text/plain")})
    assert result.status_code == 200
    payload = result.json()
    assert payload["status"] == status and payload["schema_version"] == "week12_v1.0"
    assert bool(payload["summary"]) == (status == "PASS")
    assert len(calls) >= 4 and set(calls) == {"https://provider.invalid/v1/chat/completions"}
    assert "synthetic-secret" not in result.text


@pytest.mark.parametrize("provider_status,http_status,code", [
    (401, 502, "SUMMARY_GENERATION_FAILED"), (503, 503, "LLM_UNAVAILABLE"), (504, 504, "LLM_TIMEOUT"),
])
def test_provider_errors_keep_existing_api_contract_and_no_local_failover(monkeypatch, provider_status, http_status, code):
    monkeypatch.setattr("summarization.config.summary_environment", lambda: {**ENV, "CLOUD_LLM_MAX_RETRIES": "0"})
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: completion(status=provider_status))
    with TestClient(create_app(settings=ApiSettings(api_keys=KEY),
                              service=build_ask_service(ServiceSettings(mode="mock")))) as client:
        response = client.post("/api/v1/summarize", headers={"X-API-Key": KEY},
                               files={"file": ("synthetic.txt", FIXTURE.read_bytes(), "text/plain")})
    assert response.status_code == http_status and response.json()["error_code"] == code
    assert "synthetic-secret" not in response.text
