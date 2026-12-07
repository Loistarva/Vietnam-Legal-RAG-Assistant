"""Unit tests for OpenAICompatibleGateway, LiteLLM config, PII masking, errors, and cost tracking."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import requests
import yaml
from pydantic import ValidationError

from generation.prompt_builder import PROMPT_B_VERSION
from model_gateway.llm_gateway import GatewayExecutionError
from model_gateway.openai_compatible import (
    OpenAICompatibleConfig,
    OpenAICompatibleGateway,
    TokenPrices,
    load_litellm_client_config,
)
from orchestration.events import ListEventSink, StageEmitter
from orchestration.fakes import build_mock_pipeline
from orchestration.interfaces import ModelGateway
from schemas.models import SCHEMA_VERSION, StructuredRAGOutput

ROOT = Path(__file__).resolve().parents[2]


def _make_response(
    *,
    status_code: int = 200,
    body: dict[str, Any] | str | None = None,
    headers: dict[str, str] | None = None,
) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    if headers:
        resp.headers.update(headers)
    if isinstance(body, str):
        resp._content = body.encode("utf-8")
    elif body is not None:
        resp._content = json.dumps(body, ensure_ascii=False).encode("utf-8")
    else:
        resp._content = b""
    return resp


def _completion_envelope(
    content: str,
    *,
    model: str = "qwen2.5:7b",
    finish_reason: str = "stop",
    prompt_tokens: int | None = 180,
    completion_tokens: int | None = 42,
) -> dict[str, Any]:
    usage: dict[str, Any] = {}
    if prompt_tokens is not None:
        usage["prompt_tokens"] = prompt_tokens
    if completion_tokens is not None:
        usage["completion_tokens"] = completion_tokens
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
        "usage": usage,
    }


@pytest.mark.req("FR6.1-AC2")
@pytest.mark.req("FR6.6-AC2")
def test_openai_compatible_structured_json_schema_and_none_ollama_durations(monkeypatch):
    captured: list[dict[str, Any]] = []
    answer_payload = json.dumps(
        {
            "answer": "Theo [1], nam từ đủ 20 tuổi trở lên mới đủ điều kiện kết hôn.",
            "evidence_indices": [1],
            "abstained": False,
        },
        ensure_ascii=False,
    )

    def fake_post(url: str, *, json: dict[str, Any], headers: dict[str, str], timeout: float, allow_redirects: bool):
        captured.append(
            {
                "url": url,
                "json": json,
                "headers": headers,
                "timeout": timeout,
                "allow_redirects": allow_redirects,
            }
        )
        return _make_response(body=_completion_envelope(answer_payload, model="ollama/qwen2.5:7b"))

    monkeypatch.setattr(requests, "post", fake_post)
    cfg = load_litellm_client_config()
    gateway = OpenAICompatibleGateway("http://127.0.0.1:4000/", cfg, api_key="sk-test-litellm-12345678")
    assert isinstance(gateway, ModelGateway)

    resp = gateway.generate(
        prompt="Prompt pháp lý kiểm thử",
        query_id="q_fr61_ac2",
        run_mode="C_production_rag",
        prompt_version=PROMPT_B_VERSION,
        structured_output=True,
        max_evidence_index=3,
    )

    assert len(captured) == 1
    req = captured[0]
    assert req["url"] == "http://127.0.0.1:4000/v1/chat/completions"
    assert req["headers"] == {"Authorization": "Bearer sk-test-litellm-12345678"}
    assert req["timeout"] == cfg.timeout_seconds
    assert req["allow_redirects"] is False
    assert req["json"]["model"] == "legal-rag-primary"
    assert req["json"]["temperature"] == cfg.temperature
    assert req["json"]["max_tokens"] == cfg.max_tokens
    assert req["json"]["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "StructuredRAGOutput",
            "strict": True,
            "schema": StructuredRAGOutput.model_json_schema(),
        },
    }

    assert resp.schema_version == SCHEMA_VERSION
    assert resp.answer == "Theo [1], nam từ đủ 20 tuổi trở lên mới đủ điều kiện kết hôn."
    assert resp.evidence_indices == [1]
    assert resp.token_usage.input == 180
    assert resp.token_usage.output == 42
    assert resp.model == "ollama/qwen2.5:7b"
    assert resp.done_reason == "stop"
    assert resp.parse_status == "ok"
    assert resp.fallback_status == "none"
    # FR6.6-AC2: Ollama-specific durations and metadata stay None for OpenAI-compatible proxy calls
    assert resp.load_duration_ms is None
    assert resp.prompt_eval_duration_ms is None
    assert resp.eval_duration_ms is None
    assert resp.total_duration_ms is None
    assert resp.ttft_model_ms is None
    assert resp.ollama_version is None
    assert resp.model_digest is None
    assert gateway.last_call_metadata == {
        "provider": "litellm",
        "cost_usd": 0.0,
        "pii_masked": False,
        "fallback_status": "none",
    }


@pytest.mark.req("FR6.1-AC2")
def test_openai_compatible_json_object_mode_and_unstructured_mode(monkeypatch):
    captured_payloads: list[dict[str, Any]] = []
    captured_headers: list[dict[str, str]] = []

    def fake_post(url: str, *, json: dict[str, Any], headers: dict[str, str], timeout: float, allow_redirects: bool):
        captured_payloads.append(json)
        captured_headers.append(headers)
        if "response_format" in json:
            content = '{"answer": "Theo [1], hợp lệ.", "evidence_indices": [1], "abstained": false}'
        else:
            content = "  Câu trả lời văn bản thuần.  "
        return _make_response(body=_completion_envelope(content, model="qwen2.5:7b"))

    monkeypatch.setattr(requests, "post", fake_post)
    cfg = OpenAICompatibleConfig(structured_output_mode="json_object")
    gateway = OpenAICompatibleGateway("http://127.0.0.1:4000", cfg, api_key="   ")

    structured = gateway.generate("P", "q_json_obj", "C_production_rag", PROMPT_B_VERSION, structured_output=True)
    assert captured_headers[0] == {}
    assert captured_payloads[0]["response_format"] == {"type": "json_object"}
    assert structured.parse_status == "ok"
    assert structured.evidence_indices == [1]

    raw = gateway.generate("P", "q_raw", "A_zero_shot", "v1.2_zero_shot", structured_output=False)
    assert "response_format" not in captured_payloads[1]
    assert raw.parse_status == "raw_text"
    assert raw.answer == "Câu trả lời văn bản thuần."


@pytest.mark.req("FR6.1-AC2")
@pytest.mark.req("FR6.3-AC6")
def test_litellm_yaml_configs_and_docker_compose_service():
    client_cfg = load_litellm_client_config()
    assert client_cfg.model_alias == "legal-rag-primary"
    assert client_cfg.primary_model_name == "qwen2.5:7b"
    assert client_cfg.timeout_seconds == OpenAICompatibleConfig().timeout_seconds == 260
    assert client_cfg.structured_output_mode == "json_schema"
    assert client_cfg.external_fallback_enabled is False
    assert client_cfg.max_retries == 0

    proxy_cfg = yaml.safe_load((ROOT / "configs" / "litellm_config.yaml").read_text(encoding="utf-8"))
    local = yaml.safe_load((ROOT / "model_gateway/config/local_qwen.yaml").read_text(encoding="utf-8"))
    assert client_cfg.temperature == local["temperature"]
    assert client_cfg.max_tokens == local["num_predict"]
    local_tiers = 0
    for entry in proxy_cfg["model_list"]:
        params = entry["litellm_params"]
        if params["model"].startswith(("ollama/", "ollama_chat/")):
            # ollama/ prepends "### User:" to the prompt; ollama_chat/ yields the same tokens as QwenGateway.
            assert params["model"].startswith("ollama_chat/"), entry["model_name"]
            local_tiers += 1
            for key in ("num_ctx", "num_predict", "temperature", "repeat_penalty"):
                assert params[key] == local[key], (entry["model_name"], key)
    assert local_tiers >= 2
    model_names = [entry["model_name"] for entry in proxy_cfg["model_list"]]
    assert "legal-rag-primary" in model_names
    assert "legal-rag-fallback" in model_names
    router = proxy_cfg["router_settings"]
    assert router["num_retries"] == 0
    assert "timeout" not in router
    assert router["allowed_fails"] == 2
    assert router["cooldown_time"] == 60
    assert {"legal-rag-primary": ["legal-rag-fallback"]} in router["fallbacks"]

    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    litellm_svc = compose["services"]["litellm"]
    assert litellm_svc["image"] == "ghcr.io/berriai/litellm:v1.111.1"
    assert not litellm_svc["image"].endswith((":latest", ":main-latest"))
    assert "litellm" in litellm_svc["profiles"]
    assert "127.0.0.1:4000:4000" in litellm_svc["ports"]
    assert "OLLAMA_BASE_URL" in litellm_svc["environment"]

    with pytest.raises(ValidationError):
        OpenAICompatibleConfig(max_retries=1)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        OpenAICompatibleGateway("not-a-url")


def _assert_timeout_budget(client: dict[str, Any], proxy: dict[str, Any]) -> None:
    tier_seconds = sum(entry["litellm_params"]["timeout"] for entry in proxy["model_list"])
    attempts = 1 + proxy["router_settings"]["num_retries"]
    assert client["timeout_seconds"] >= tier_seconds * attempts + 15


@pytest.mark.req("FR6.3-AC7")
def test_client_timeout_covers_tiers_retries_and_margin():
    client = yaml.safe_load((ROOT / "configs/litellm_client.yaml").read_text(encoding="utf-8"))
    proxy = yaml.safe_load((ROOT / "configs/litellm_config.yaml").read_text(encoding="utf-8"))
    _assert_timeout_budget(client, proxy)

    proxy["router_settings"]["num_retries"] += 1
    with pytest.raises(AssertionError):
        _assert_timeout_budget(client, proxy)


@pytest.mark.req("FR6.3-AC7")
def test_cloud_demo_configs_chain_cloud_then_local_tiers_with_pii_masking():
    client_cfg = load_litellm_client_config(ROOT / "configs/litellm_client_cloud.yaml")
    proxy = yaml.safe_load((ROOT / "configs/litellm_config_cloud.yaml").read_text(encoding="utf-8"))
    local = yaml.safe_load((ROOT / "model_gateway/config/local_qwen.yaml").read_text(encoding="utf-8"))
    tiers = {entry["model_name"]: entry["litellm_params"] for entry in proxy["model_list"]}
    assert client_cfg.model_alias == "legal-rag-cloud"
    assert client_cfg.primary_model_name == tiers["legal-rag-cloud"]["model"]
    assert client_cfg.external_fallback_enabled is True
    assert tiers["legal-rag-cloud"]["api_key"].startswith("os.environ/")
    for name in ("legal-rag-primary", "legal-rag-fallback"):
        assert tiers[name]["model"].startswith("ollama_chat/")
        for key in ("num_ctx", "num_predict", "temperature", "repeat_penalty"):
            assert tiers[name][key] == local[key], (name, key)
    assert proxy["router_settings"]["num_retries"] == 0
    assert proxy["router_settings"]["fallbacks"][0] == {
        "legal-rag-cloud": ["legal-rag-primary", "legal-rag-fallback"]}
    _assert_timeout_budget(yaml.safe_load((ROOT / "configs/litellm_client_cloud.yaml").read_text(encoding="utf-8")), proxy)


@pytest.mark.req("FR6.3-AC1")
@pytest.mark.parametrize(("model_field", "proxy_headers", "expected_model", "expected_status"), [
    ({"model": "qwen2.5:7b"}, None, "qwen2.5:7b", "none"),
    ({"model": "ollama/qwen2.5:7b"}, None, "ollama/qwen2.5:7b", "none"),
    ({"model": "qwen2.5:3b"}, None, "qwen2.5:3b", "fallback"),
    ({"model": "ollama/qwen2.5:3b"}, None, "ollama/qwen2.5:3b", "fallback"),
    ({}, None, "legal-rag-primary", "unknown"),
    ({"model": None}, None, "legal-rag-primary", "unknown"),
    ({"model": ""}, None, "legal-rag-primary", "unknown"),
    ({"model": "  "}, None, "legal-rag-primary", "unknown"),
    # LiteLLM 1.111.1 answers with the alias in the body and names the served deployment in headers.
    ({"model": "legal-rag-primary"}, None, "legal-rag-primary", "unknown"),
    ({"model": "legal-rag-primary"},
     {"x-litellm-model-name": "ollama/qwen2.5:7b", "x-litellm-attempted-fallbacks": "0"},
     "ollama/qwen2.5:7b", "none"),
    ({"model": "legal-rag-primary"},
     {"x-litellm-model-name": "ollama/qwen2.5:3b", "x-litellm-attempted-fallbacks": "1"},
     "ollama/qwen2.5:3b", "fallback"),
    ({"model": "legal-rag-primary"},
     {"x-litellm-model-name": "ollama/qwen2.5:7b", "x-litellm-attempted-fallbacks": "1"},
     "ollama/qwen2.5:7b", "fallback"),
])
def test_fallback_model_sets_fallback_status_and_passes_through_grounding_gate(
    monkeypatch, model_field, proxy_headers, expected_model, expected_status,
):
    valid_json = json.dumps(
        {
            "answer": "Theo [1], nam từ đủ 20 tuổi trở lên mới đủ điều kiện kết hôn.",
            "evidence_indices": [1],
            "abstained": False,
        },
        ensure_ascii=False,
    )

    envelope = _completion_envelope(valid_json)
    del envelope["model"]
    envelope.update(model_field)

    def fake_post(url: str, *, json: dict[str, Any], headers: dict[str, str], timeout: float, allow_redirects: bool):
        return _make_response(body=envelope, headers=proxy_headers)

    monkeypatch.setattr(requests, "post", fake_post)
    gateway = OpenAICompatibleGateway("http://127.0.0.1:4000", load_litellm_client_config())

    resp = gateway.generate("Prompt", "q_fb", "C_production_rag", PROMPT_B_VERSION, structured_output=True)
    assert resp.model == expected_model
    assert resp.fallback_status == expected_status
    assert gateway.last_call_metadata["fallback_status"] == expected_status

    # Verify fallback response goes through Grounding Gate and marks fallback_status in trace + events
    sink = ListEventSink()
    pipeline = build_mock_pipeline(generator=gateway, run_mode="C_production_rag")
    result = pipeline.run(
        query_id="q_fb_gate",
        query="Nam phải đủ bao nhiêu tuổi để kết hôn?",
        as_of_date="2026-10-15",
        as_of_date_source="user_input",
        events=StageEmitter("q_fb_gate", sink),
    )
    assert result.grounding.grounding_status == "PASS"
    assert result.record.model == expected_model
    assert result.record.fallback_status == expected_status
    assert result.record.retrieval_trace["llm"]["fallback_status"] == expected_status
    assert result.record.retrieval_trace["llm"]["provider"] == "litellm"
    finished = [e for e in sink.events if e.event_type == "generation_finished"]
    assert len(finished) == 1
    assert finished[0].masked_metadata["fallback_status"] == expected_status


@pytest.mark.req("FR6.3-AC2")
def test_invalid_json_http_200_does_not_retry_and_fails_grounding_gate(monkeypatch):
    calls = 0

    def fake_post(url: str, *, json: dict[str, Any], headers: dict[str, str], timeout: float, allow_redirects: bool):
        nonlocal calls
        calls += 1
        return _make_response(body=_completion_envelope("Đây không phải JSON hợp lệ.", model="qwen2.5:7b"))

    monkeypatch.setattr(requests, "post", fake_post)
    gateway = OpenAICompatibleGateway("http://127.0.0.1:4000", load_litellm_client_config())

    pipeline = build_mock_pipeline(generator=gateway, run_mode="C_production_rag", regeneration=None)
    result = pipeline.run(
        query_id="q_bad_json_ac2",
        query="Nam phải đủ bao nhiêu tuổi để kết hôn?",
        as_of_date="2026-10-15",
        as_of_date_source="user_input",
    )

    assert calls == 1
    assert result.llm_response is not None
    assert result.llm_response.parse_status == "invalid_json"
    assert result.llm_response.error_code == "JSON_INVALID"
    assert result.llm_response.answer == ""
    assert result.grounding.grounding_status == "FAIL"
    assert result.grounding.reason == "LLM_OUTPUT_INVALID_JSON"


@pytest.mark.req("FR6.3-AC3")
@pytest.mark.parametrize(
    ("outcome", "expected_code", "expected_retryable"),
    [
        (_make_response(status_code=400, body="bad request at http://secret-host:4000"), "INTERNAL_ERROR", False),
        (_make_response(status_code=401, body="unauthorized sk-secret-key-99999999"), "INTERNAL_ERROR", False),
        (_make_response(status_code=429, body="rate limited"), "LLM_UNAVAILABLE", True),
        (_make_response(status_code=502, body="bad gateway"), "LLM_UNAVAILABLE", True),
        (_make_response(status_code=503, body="service unavailable"), "LLM_UNAVAILABLE", True),
        (_make_response(status_code=504, body="gateway timeout"), "LLM_TIMEOUT", True),
        (_make_response(status_code=408, body="litellm.Timeout: all fallbacks failed"), "LLM_TIMEOUT", True),
        (_make_response(status_code=500, body="litellm.APIConnectionError: OllamaException"), "LLM_UNAVAILABLE", True),
        (requests.ConnectionError("refused http://internal-litellm.local:4000"), "LLM_UNAVAILABLE", True),
        (requests.ReadTimeout("timed out contacting http://internal-litellm.local:4000"), "LLM_TIMEOUT", True),
        (_make_response(status_code=200, body={"unexpected": "shape"}), "INTERNAL_ERROR", False),
    ],
    ids=[
        "http-400",
        "http-401",
        "http-429",
        "http-502",
        "http-503",
        "http-504",
        "http-408-litellm-timeout",
        "http-500-litellm-connection",
        "connection-error",
        "timeout-error",
        "malformed-envelope",
    ],
)
def test_http_and_transport_error_mapping_and_sanitization(
    monkeypatch,
    outcome: requests.Response | Exception,
    expected_code: str,
    expected_retryable: bool,
):
    calls = 0

    def fake_post(url: str, *, json: dict[str, Any], headers: dict[str, str], timeout: float, allow_redirects: bool):
        nonlocal calls
        calls += 1
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(requests, "post", fake_post)
    secret_key = "sk-secret-key-99999999"
    gateway = OpenAICompatibleGateway(
        "http://internal-litellm.local:4000",
        load_litellm_client_config(),
        api_key=secret_key,
    )

    with pytest.raises(GatewayExecutionError) as exc_info:
        gateway.generate("Prompt", "q_err", "C_production_rag", PROMPT_B_VERSION, structured_output=True)

    assert calls == 1
    assert exc_info.value.error_code == expected_code
    assert exc_info.value.retryable is expected_retryable
    msg = str(exc_info.value)
    assert "internal-litellm.local" not in msg
    assert secret_key not in msg
    assert "secret-host" not in msg
    assert gateway.last_call_metadata == {}


@pytest.mark.req("FR6.7-AC2")
def test_pii_masking_when_external_fallback_enabled_vs_disabled(monkeypatch):
    sent_prompts: list[str] = []
    ok_json = '{"answer": "Theo [1], hợp lệ.", "evidence_indices": [1], "abstained": false}'

    def fake_post(url: str, *, json: dict[str, Any], headers: dict[str, str], timeout: float, allow_redirects: bool):
        sent_prompts.append(json["messages"][0]["content"])
        return _make_response(body=_completion_envelope(ok_json, model="qwen2.5:7b"))

    monkeypatch.setattr(requests, "post", fake_post)
    raw_prompt = (
        "Người hỏi: nguyen.van.a@example.com, SĐT 0912345678, CCCD 012345678901, "
        "khóa nội bộ my-custom-secret-token hỏi về tuổi kết hôn."
    )

    # external_fallback_enabled = True -> mask email, phone, ID, and secrets
    masked_gw = OpenAICompatibleGateway(
        "http://127.0.0.1:4000",
        OpenAICompatibleConfig(external_fallback_enabled=True),
        api_key="sk-litellm-secret-abcdef",
        secret_values=("my-custom-secret-token",),
    )
    masked_gw.generate(raw_prompt, "q_pii_on", "C_production_rag", PROMPT_B_VERSION, structured_output=True)
    masked_prompt = sent_prompts[0]
    assert "[REDACTED_EMAIL]" in masked_prompt
    assert "[REDACTED_PHONE]" in masked_prompt
    assert "[REDACTED_ID]" in masked_prompt
    assert "[SECRET]" in masked_prompt
    assert "nguyen.van.a@example.com" not in masked_prompt
    assert "0912345678" not in masked_prompt
    assert "012345678901" not in masked_prompt
    assert "my-custom-secret-token" not in masked_prompt
    assert masked_gw.last_pii_masked is True
    assert masked_gw.last_call_metadata["pii_masked"] is True

    # external_fallback_enabled = False -> prompt sent verbatim
    unmasked_gw = OpenAICompatibleGateway(
        "http://127.0.0.1:4000",
        OpenAICompatibleConfig(external_fallback_enabled=False),
    )
    unmasked_gw.generate(raw_prompt, "q_pii_off", "C_production_rag", PROMPT_B_VERSION, structured_output=True)
    assert sent_prompts[1] == raw_prompt
    assert unmasked_gw.last_pii_masked is False
    assert unmasked_gw.last_call_metadata["pii_masked"] is False


@pytest.mark.req("NFR8.1-AC1")
def test_cost_usd_from_header_local_default_and_pricing_fallback(monkeypatch):
    ok_json = '{"answer": "Theo [1], nam đủ 20 tuổi.", "evidence_indices": [1], "abstained": false}'
    responses = iter(
        [
            _make_response(
                body=_completion_envelope(ok_json, model="gemini/gemini-2.5-flash", prompt_tokens=500, completion_tokens=200),
                headers={"x-litellm-response-cost": "0.00175"},
            ),
            _make_response(
                body=_completion_envelope(ok_json, model="qwen2.5:7b", prompt_tokens=500, completion_tokens=200),
            ),
            _make_response(
                body=_completion_envelope(ok_json, model="gemini/gemini-2.5-flash", prompt_tokens=1000, completion_tokens=500),
                headers={"x-litellm-response-cost": "not-a-number"},
            ),
        ]
    )

    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: next(responses))
    cfg = OpenAICompatibleConfig(
        pricing_per_1k_tokens={
            "qwen2.5:7b": TokenPrices(input=0.0, output=0.0),
            "gemini/gemini-2.5-flash": TokenPrices(input=0.0003, output=0.0025),
        }
    )
    gateway = OpenAICompatibleGateway("http://127.0.0.1:4000", cfg)
    sink = ListEventSink()
    pipeline = build_mock_pipeline(generator=gateway, run_mode="C_production_rag")

    # 1. Cost from x-litellm-response-cost header flows into trace and generation_finished event
    res_header = pipeline.run(
        query_id="q_cost_hdr",
        query="Nam phải đủ bao nhiêu tuổi để kết hôn?",
        as_of_date="2026-10-15",
        as_of_date_source="user_input",
        events=StageEmitter("q_cost_hdr", sink),
    )
    assert res_header.record.retrieval_trace["llm"]["cost_usd"] == pytest.approx(0.00175)
    finished = [e for e in sink.events if e.event_type == "generation_finished"]
    assert finished[-1].masked_metadata["cost_usd"] == pytest.approx(0.00175)

    # 2. Local tier without cost header defaults to 0.0
    res_local = pipeline.run(
        query_id="q_cost_local",
        query="Nam phải đủ bao nhiêu tuổi để kết hôn?",
        as_of_date="2026-10-15",
        as_of_date_source="user_input",
    )
    assert res_local.record.retrieval_trace["llm"]["cost_usd"] == 0.0

    # 3. Invalid header falls back to configured pricing_per_1k_tokens
    gateway.generate("Prompt", "q_cost_cfg", "C_production_rag", PROMPT_B_VERSION, structured_output=True)
    expected_fallback_cost = (1000 * 0.0003 + 500 * 0.0025) / 1000
    assert gateway.last_call_metadata["cost_usd"] == pytest.approx(expected_fallback_cost)
