import json

import pytest

from model_gateway.llm_gateway import GatewayExecutionError, QwenGateway
from summarization.errors import SummaryError

pytestmark = pytest.mark.req("FR10.5")


def test_generic_json_does_not_require_qa_answer_or_indices():
    payloads = []
    def transport(url, body, timeout):
        payloads.append(body)
        return {"response": json.dumps({"facts": []}), "done": True, "done_reason": "stop"}
    gateway = QwenGateway({"max_retries": 0}, transport=transport)
    result = gateway.generate_json("synthetic", {"type": "object"}, before_attempt=lambda: 1.0)
    assert result["data"] == {"facts": []}
    assert result["input_tokens"] is None and result["output_tokens"] is None
    assert payloads[0]["format"] == {"type": "object"}


@pytest.mark.parametrize("result", [{"response": "{}", "done": True, "done_reason": "length"},
    {"response": "{broken", "done": True, "done_reason": "stop"},
    {"response": "{}", "done": True, "done_reason": "stop", "context_truncated": True}])
def test_generic_json_rejects_malformed_or_truncated_output(result):
    gateway = QwenGateway({"max_retries": 0}, transport=lambda *args: result)
    with pytest.raises(GatewayExecutionError):
        gateway.generate_json("synthetic", {}, before_attempt=lambda: 1.0)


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
