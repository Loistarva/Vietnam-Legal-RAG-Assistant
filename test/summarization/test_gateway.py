import json

import pytest

from model_gateway.llm_gateway import GatewayExecutionError, QwenGateway
from summarization.errors import SummaryError

pytestmark = pytest.mark.req("FR10.5")


def test_generic_json_does_not_require_qa_answer_or_indices():
    payloads = []
    def transport(url, body, timeout):
        payloads.append(body)
        return {
            "response": json.dumps({"facts": []}),
            "done": True,
            "done_reason": "stop",
            "load_duration": 10_000_000,
            "prompt_eval_duration": 25_000_000,
            "eval_duration": 40_000_000,
            "total_duration": 75_000_000,
        }
    gateway = QwenGateway({"max_retries": 0}, transport=transport)
    gateway.model_digest = "sha256:testdigest"
    gateway.ollama_version = "0.5.0"
    result = gateway.generate_json("synthetic", {"type": "object"}, before_attempt=lambda: 1.0)
    assert result["data"] == {"facts": []}
    assert result["input_tokens"] is None and result["output_tokens"] is None
    assert result["model"] == "qwen2.5:7b"
    assert result["model_digest"] == "sha256:testdigest"
    assert result["ollama_version"] == "0.5.0"
    assert result["num_ctx"] == gateway.config.num_ctx
    assert result["num_predict"] == gateway.config.num_predict
    assert result["done_reason"] == "stop"
    assert result["truncated"] is False
    assert result["attempts"] == 1
    assert result["retry_attempts"] == 0
    assert isinstance(result["duration_ms"], float) and result["duration_ms"] >= 0.0
    assert result["ttft_model_ms"] == 35.0
    assert payloads[0]["format"] == {"type": "object"}


@pytest.mark.parametrize("result", [{"response": "{}", "done": True, "done_reason": "length"},
    {"response": "{broken", "done": True, "done_reason": "stop"},
    {"response": "{}", "done": True, "done_reason": "stop", "context_truncated": True}])
def test_generic_json_rejects_malformed_or_truncated_output(result):
    gateway = QwenGateway({"max_retries": 0}, transport=lambda *args: result)
    with pytest.raises(GatewayExecutionError):
        gateway.generate_json("synthetic", {}, before_attempt=lambda: 1.0)


@pytest.mark.req("FR6.1")
@pytest.mark.parametrize("override", [{"model": "unexpected:latest"}, {"model": ""}, {"model": 42},
    {"error": "PRIVATE_PROVIDER_TEXT"}, {"response": None}])
def test_json_gateway_rejects_bad_provider_envelope_without_leaking_details(override):
    result = {"model": "qwen2.5:7b", "response": "{}", "done": True, "done_reason": "stop", **override}
    gateway = QwenGateway({"max_retries": 0}, transport=lambda *args: result)
    with pytest.raises(GatewayExecutionError) as error:
        gateway.generate_json("synthetic", {}, before_attempt=lambda: 1.0)
    assert error.value.error_code == "SUMMARY_GENERATION_FAILED"
    assert "PRIVATE_PROVIDER_TEXT" not in str(error.value) and "unexpected" not in str(error.value)


def test_json_gateway_accepts_normalized_equivalent_model_name():
    gateway = QwenGateway({"max_retries": 0}, transport=lambda *args: {
        "model": "QWEN2.5:7B", "response": "{}", "done": True, "done_reason": "stop"})
    assert gateway.generate_json("synthetic", {}, before_attempt=lambda: 1.0)["model"] == "qwen2.5:7b"


def test_retry_charges_attempts_and_budget_error_not_retried():
    attempts = []
    def charge():
        attempts.append(1)
        if len(attempts) == 2:
            raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
        return 1.0
    def unavailable(*args):
        raise ConnectionError("private detail")
    gateway = QwenGateway({"max_retries": 1}, transport=unavailable)
    with pytest.raises(SummaryError, match="DOCUMENT_LIMIT_EXCEEDED"):
        gateway.generate_json("synthetic", {}, before_attempt=charge)
    assert len(attempts) == 2


def test_retry_then_succeed_and_model_caller_records_full_provenance():
    from schemas.models import FactLedger
    from summarization.config import load_config
    from summarization.runtime import Budget, ModelCaller

    calls = 0

    def flaky_transport(url, body, timeout):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError("transient error")
        return {
            "response": json.dumps({"facts": []}),
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 120,
            "eval_count": 24,
            "load_duration": 10_000_000,
            "prompt_eval_duration": 25_000_000,
            "eval_duration": 40_000_000,
            "total_duration": 75_000_000,
        }

    cfg = load_config().model_copy(update={"context_tokens": 8192, "output_tokens": 1024})
    gateway = QwenGateway({"max_retries": 1}, transport=flaky_transport)
    gateway.model_digest = "sha256:liveqwen"
    gateway.ollama_version = "0.5.1"

    budget = Budget(cfg)
    caller = ModelCaller(gateway, cfg, budget)
    ledger = caller.call("extract", {"sources": []}, FactLedger)
    assert ledger.facts == []
    assert len(budget.calls) == 1
    call_meta = budget.calls[0]
    assert call_meta["logical_call_id"] == "call_001"
    assert call_meta["model"] == gateway.config.model
    assert call_meta["model_digest"] == "sha256:liveqwen"
    assert call_meta["done_reason"] == "stop"
    assert call_meta["truncated"] is False
    assert call_meta["retry_attempts"] == 1
    assert call_meta["input_tokens"] == 120
    assert call_meta["output_tokens"] == 24
    assert isinstance(call_meta["gateway_duration_ms"], float)
    assert len(call_meta["schema_sha256"]) == 64
    assert call_meta["ollama_version"] == "0.5.1"
    assert {key: call_meta[key] for key in ("load_duration_ms", "prompt_eval_duration_ms", "eval_duration_ms",
            "total_duration_ms", "ttft_model_ms")} == {
                "load_duration_ms": 10.0, "prompt_eval_duration_ms": 25.0, "eval_duration_ms": 40.0,
                "total_duration_ms": 75.0, "ttft_model_ms": 35.0}


def test_pipeline_serializes_unknown_provider_durations_as_null():
    from orchestration.summarization_service import SummarizationService
    from test.summarization.fakes import FakeJsonGateway
    from test.summarization.test_pipeline import FIXTURE

    response = SummarizationService(FakeJsonGateway()).run(FIXTURE.read_bytes(), "text/plain").model_dump(mode="json")
    assert response["provenance"]["calls"]
    for call in response["provenance"]["calls"]:
        for key in ("load_duration_ms", "prompt_eval_duration_ms", "eval_duration_ms", "total_duration_ms", "ttft_model_ms"):
            assert key in call and call[key] is None
