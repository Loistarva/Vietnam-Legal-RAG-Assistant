"""Summary-only OpenAI-compatible JSON transport; never selects the Q&A gateway."""
from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

import requests
from pydantic import Field

from model_gateway.llm_gateway import GatewayExecutionError, _strip_markdown_fences
from model_gateway.openai_compatible import OpenAICompatibleConfig, OpenAICompatibleGateway, _validate_base_url


JSON_INSTRUCTIONS = "Return only one JSON object matching this schema. No markdown or commentary. JSON schema:\n"


class SummaryCloudConfig(OpenAICompatibleConfig):
    max_retries: int = Field(default=1, ge=0, le=2)


class SummaryCloudGateway(OpenAICompatibleGateway):
    """Provider errors fail closed; no provider/model switch and no local failover."""

    provider = "openai_compatible"
    input_overhead_tokens = len(JSON_INSTRUCTIONS.encode("utf-8"))

    def __init__(self, base_url: str, config: SummaryCloudConfig, *, api_key: str):
        base = _validate_base_url(base_url)
        parsed = urlsplit(base)
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Cloud base URL must not contain credentials, query or fragment")
        super().__init__(base, config, api_key=api_key)
        # API roots already include /v1 (OpenRouter) or /v1beta/openai (Gemini).
        # The shared LiteLLM client appends /v1; do not change its Q&A behavior.
        self._url = base + ("/v1" if not parsed.path else "") + "/chat/completions"

    def generate_json(self, prompt: str, schema: dict[str, Any], *,
                      before_attempt: Callable[[], float]) -> dict[str, Any]:
        cfg = self.config
        payload = {
            "model": cfg.model_alias,
            "messages": [
                {"role": "system", "content": (JSON_INSTRUCTIONS + json.dumps(schema, ensure_ascii=False)
                                               if cfg.structured_output_mode == "json_object" else
                                               "Return one JSON object matching the supplied response schema.")},
                {"role": "user", "content": prompt},
            ],
            "temperature": cfg.temperature,
            "max_tokens": cfg.max_tokens,
            "response_format": {"type": cfg.structured_output_mode},
        }
        if cfg.structured_output_mode == "json_schema":
            payload["response_format"]["json_schema"] = {
                "name": "SummaryTask", "strict": True, "schema": schema,
            }
        started = time.monotonic()
        response = None
        attempts = 0
        for attempt in range(cfg.max_retries + 1):
            # Budget errors propagate unchanged; every physical attempt is charged.
            remaining = before_attempt()
            if remaining <= 0:
                raise GatewayExecutionError("Model gateway timed out", "LLM_TIMEOUT")
            attempts += 1
            attempt_started = time.monotonic()
            try:
                response = requests.post(self._url, json=payload, headers=self._headers,
                                         timeout=min(cfg.timeout_seconds, remaining), allow_redirects=False)
            except (requests.Timeout, TimeoutError):
                raise GatewayExecutionError("Model gateway timed out", "LLM_TIMEOUT") from None
            except (requests.ConnectionError, ConnectionError):
                raise GatewayExecutionError("Model gateway unavailable", "LLM_UNAVAILABLE") from None
            except requests.RequestException:
                raise GatewayExecutionError("Model gateway request failed", "SUMMARY_GENERATION_FAILED") from None
            if response.status_code in (429, 503) and attempt < cfg.max_retries:
                delay = (2, 5)[attempt]
                left = remaining - (time.monotonic() - attempt_started)
                response.close()
                if left <= delay:
                    raise GatewayExecutionError("Model gateway timed out", "LLM_TIMEOUT")
                time.sleep(delay)
                continue
            break
        try:
            if response.status_code in (408, 504):
                raise GatewayExecutionError("Model gateway timed out", "LLM_TIMEOUT")
            if response.status_code in (429, 500, 502, 503):
                raise GatewayExecutionError("Model gateway unavailable", "LLM_UNAVAILABLE")
            if not 200 <= response.status_code < 300:
                raise GatewayExecutionError("Model gateway rejected the request", "SUMMARY_GENERATION_FAILED")
            try:
                envelope = response.json()
                choice = envelope["choices"][0]
                raw = choice["message"]["content"]
                model = envelope.get("model", cfg.model_alias)
                usage = envelope.get("usage")
                if usage is None:
                    usage = {}
                if (choice.get("finish_reason") != "stop" or choice["message"].get("refusal")
                        or not isinstance(raw, str) or not isinstance(model, str) or not model.strip()
                        or not isinstance(usage, dict)):
                    raise ValueError
                data = json.loads(_strip_markdown_fences(raw))
                if not isinstance(data, dict):
                    raise ValueError
                tokens = {"input_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens")}
                if any(v is not None and (type(v) is not int or v < 0) for v in tokens.values()):
                    raise ValueError
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                raise GatewayExecutionError("Invalid structured completion", "SUMMARY_GENERATION_FAILED") from None
        finally:
            response.close()
        return {
            "data": data, **tokens, "model": model, "model_digest": None, "ollama_version": None,
            "provider": self.provider, "requested_model": cfg.model_alias,
            "response_format": cfg.structured_output_mode,
            "num_ctx": cfg.num_ctx, "num_predict": cfg.num_predict,
            "done_reason": "stop", "truncated": False, "attempts": attempts,
            "retry_attempts": attempts - 1,
            "duration_ms": round((time.monotonic() - started) * 1000, 2),
        }


def build_summary_cloud_gateway(env: Mapping[str, str], cfg) -> SummaryCloudGateway | None:
    names = ("CLOUD_LLM_API_KEY", "CLOUD_LLM_BASE_URL", "CLOUD_LLM_MODEL")
    values = {name: env.get(name, "").strip() for name in names}
    provider = env.get("CLOUD_LLM_PROVIDER", "").strip()
    if not any(values.values()) and not provider:
        return None
    if not all(values.values()):
        raise ValueError("Summary cloud requires CLOUD_LLM_API_KEY, CLOUD_LLM_BASE_URL and CLOUD_LLM_MODEL")
    if provider not in ("", "openai_compatible"):
        raise ValueError("Invalid CLOUD_LLM_PROVIDER for summarization")
    try:
        config = SummaryCloudConfig(
            model_alias=values["CLOUD_LLM_MODEL"], primary_model_name=values["CLOUD_LLM_MODEL"],
            num_ctx=cfg.context_tokens, max_tokens=cfg.output_tokens, temperature=0.0,
            structured_output_mode=env.get("CLOUD_LLM_JSON_MODE", "json_object"),
            timeout_seconds=float(env.get("CLOUD_LLM_TIMEOUT_SECONDS", "120")),
            max_retries=int(env.get("CLOUD_LLM_MAX_RETRIES", "1")),
        )
    except (ValueError, TypeError):
        raise ValueError("Invalid summary cloud JSON mode, timeout or retry configuration") from None
    return SummaryCloudGateway(values["CLOUD_LLM_BASE_URL"], config, api_key=values["CLOUD_LLM_API_KEY"])
