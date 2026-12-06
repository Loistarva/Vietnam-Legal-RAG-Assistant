"""Synthetic HTTP completions only; never contacts a cloud provider."""
import json

import pytest
import requests

from model_gateway.llm_gateway import GatewayExecutionError
from model_gateway.summary_cloud import SummaryCloudConfig, SummaryCloudGateway
from schemas.models import FactLedger
from summarization.config import SummaryConfig
from summarization.errors import SummaryError
from summarization.runtime import Budget, ModelCaller

pytestmark = pytest.mark.req("FR10.7")


def completion(content='{"facts": []}', *, status=200, reason="stop", usage=None):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps({"model": "served-model", "choices": [{
        "message": {"content": content}, "finish_reason": reason,
    }], "usage": usage or {}}).encode()
    response._content_consumed = True
    return response


def gateway(**options):
    return SummaryCloudGateway("https://provider.invalid/v1", SummaryCloudConfig(
        model_alias="chosen-model", primary_model_name="chosen-model", num_ctx=32768,
        max_tokens=4096, structured_output_mode="json_object", **options,
    ), api_key="synthetic-provider-secret")


@pytest.mark.parametrize("base,url", [
    ("https://generativelanguage.googleapis.com/v1beta/openai/",
     "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"),
    ("https://openrouter.ai/api/v1", "https://openrouter.ai/api/v1/chat/completions"),
    ("http://127.0.0.1:4000", "http://127.0.0.1:4000/v1/chat/completions"),
])
def test_versioned_api_roots_and_json_contract(monkeypatch, base, url):
    captured = []
    monkeypatch.setattr(requests, "post", lambda address, **kw: captured.append((address, kw)) or completion())
    cloud = SummaryCloudGateway(base, gateway().config, api_key="synthetic-provider-secret")
    cfg = SummaryConfig()
    budget = Budget(cfg)
    assert ModelCaller(cloud, cfg, budget).call("extract", {"sources": []}, FactLedger).facts == []
    address, kwargs = captured[0]
    assert address == url
    assert kwargs["headers"] == {"Authorization": "Bearer synthetic-provider-secret"}
    assert kwargs["allow_redirects"] is False
    payload = kwargs["json"]
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["model"] == "chosen-model"
    assert "JSON schema:" in payload["messages"][0]["content"]
    assert budget.attempts == 1
    call = budget.calls[0]
    assert call["provider"] == "openai_compatible" and call["model"] == "served-model"
    assert call["model_digest"] is None and call["ollama_version"] is None
    assert call["total_duration_ms"] is None
    assert "synthetic-provider-secret" not in json.dumps(call)


def test_json_schema_mode_is_explicit(monkeypatch):
    seen = []
    monkeypatch.setattr(requests, "post", lambda url, **kw: seen.append(kw["json"]) or completion())
    cloud = gateway()
    cloud.config = cloud.config.model_copy(update={"structured_output_mode": "json_schema"})
    schema = FactLedger.model_json_schema()
    cloud.generate_json("fixture", schema, before_attempt=lambda: 10)
    assert seen[0]["response_format"]["json_schema"]["schema"] == schema


@pytest.mark.parametrize("status", [429, 503])
def test_retry_charges_physical_attempts_and_respects_deadline(monkeypatch, status):
    replies = iter([completion(status=status), completion()])
    timeouts, sleeps = [], []
    def post(url, **kw):
        timeouts.append(kw["timeout"])
        return next(replies)
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr("model_gateway.summary_cloud.time.sleep", sleeps.append)
    attempts = []
    def charge():
        attempts.append(1)
        return 10.0
    result = gateway().generate_json("fixture", {}, before_attempt=charge)
    assert len(attempts) == result["attempts"] == 2
    assert result["retry_attempts"] == 1 and sleeps == [2]
    assert timeouts == [10.0, 10.0]


def test_budget_failure_before_retry_is_not_reclassified(monkeypatch):
    posts = []
    monkeypatch.setattr(requests, "post", lambda *a, **kw: posts.append(1) or completion(status=503))
    monkeypatch.setattr("model_gateway.summary_cloud.time.sleep", lambda seconds: None)
    count = 0
    def charge():
        nonlocal count
        count += 1
        if count == 2:
            raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
        return 10
    with pytest.raises(SummaryError, match="DOCUMENT_LIMIT_EXCEEDED"):
        gateway().generate_json("fixture", {}, before_attempt=charge)
    assert len(posts) == 1


def test_insufficient_time_does_not_sleep_or_retry(monkeypatch):
    monkeypatch.setattr(requests, "post", lambda *a, **kw: completion(status=429))
    monkeypatch.setattr("model_gateway.summary_cloud.time.sleep", lambda seconds: pytest.fail("no time to sleep"))
    with pytest.raises(GatewayExecutionError) as error:
        gateway().generate_json("fixture", {}, before_attempt=lambda: 1)
    assert error.value.error_code == "LLM_TIMEOUT"


@pytest.mark.parametrize("response,code", [
    (completion(status=401), "SUMMARY_GENERATION_FAILED"),
    (completion(status=400), "SUMMARY_GENERATION_FAILED"),
    (completion(status=503), "LLM_UNAVAILABLE"),
    (completion(status=504), "LLM_TIMEOUT"),
    (completion(reason="length"), "SUMMARY_GENERATION_FAILED"),
    (completion(content="PRIVATE RAW NOT JSON"), "SUMMARY_GENERATION_FAILED"),
    (completion(content="[]"), "SUMMARY_GENERATION_FAILED"),
    (completion(usage={"prompt_tokens": True}), "SUMMARY_GENERATION_FAILED"),
])
def test_fail_closed_without_echoing_provider_payload(monkeypatch, response, code):
    monkeypatch.setattr(requests, "post", lambda *a, **kw: response)
    with pytest.raises(GatewayExecutionError) as error:
        gateway(max_retries=0).generate_json("private source", {}, before_attempt=lambda: 10)
    assert error.value.error_code == code
    assert "PRIVATE" not in str(error.value) and "synthetic-provider-secret" not in str(error.value)


@pytest.mark.parametrize("error,code", [
    (requests.Timeout("private key"), "LLM_TIMEOUT"),
    (requests.ConnectionError("private key"), "LLM_UNAVAILABLE"),
])
def test_transport_error_is_sanitized(monkeypatch, error, code):
    def fail(*a, **kw):
        raise error
    monkeypatch.setattr(requests, "post", fail)
    with pytest.raises(GatewayExecutionError) as caught:
        gateway().generate_json("source", {}, before_attempt=lambda: 10)
    assert caught.value.error_code == code and "private key" not in str(caught.value)


@pytest.mark.parametrize("url", ["https://user:secret@provider.invalid/v1", "https://provider.invalid/v1?key=secret"])
def test_credentials_are_not_allowed_inside_base_url(url):
    with pytest.raises(ValueError, match="must not contain"):
        SummaryCloudGateway(url, gateway().config, api_key="synthetic")
