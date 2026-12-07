"""Single-call OpenAI-compatible client. LiteLLM owns provider routing and retries."""
from __future__ import annotations

import math
import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from threading import local
from typing import Any, Literal
from urllib.parse import urlsplit

import requests
import yaml
from pydantic import BaseModel, ConfigDict, Field

from generation.prompt_builder import missing_facts_taxonomy_for
from model_gateway.llm_gateway import (
    GatewayExecutionError,
    _optional_non_negative_int,
    normalize_model_name,
    parse_structured_rag_output,
)
from monitoring.pii_masker import PIIMasker
from schemas.models import LLMResponse, StructuredRAGOutput, TokenUsage

DEFAULT_CLIENT_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "litellm_client.yaml"


class TokenPrices(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    input: float = Field(ge=0)
    output: float = Field(ge=0)


class OpenAICompatibleConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)
    model_alias: str = Field(default="legal-rag-primary", min_length=1)
    primary_model_name: str = Field(default="qwen2.5:7b", min_length=1)
    timeout_seconds: float = Field(default=260, gt=0)
    structured_output_mode: Literal["json_schema", "json_object"] = "json_schema"
    external_fallback_enabled: bool = False
    temperature: float = Field(default=0.0, ge=0, le=2)
    max_tokens: int = Field(default=1024, gt=0)
    max_retries: Literal[0] = 0
    pricing_per_1k_tokens: dict[str, TokenPrices] = Field(default_factory=dict)

    # The pipeline also reads these fields when retrieval abstains before generation.
    num_ctx: int = Field(default=8192, gt=0)

    @property
    def model(self) -> str:
        return self.primary_model_name

    @property
    def num_predict(self) -> int:
        return self.max_tokens


def load_litellm_client_config(path: str | Path | None = None) -> OpenAICompatibleConfig:
    config_path = Path(path) if path is not None else DEFAULT_CLIENT_CONFIG
    return OpenAICompatibleConfig.model_validate(yaml.safe_load(config_path.read_text(encoding="utf-8")))


def _model_key(name: str) -> str:
    name = name.strip().lower().removeprefix("ollama/").removeprefix("ollama_chat/")
    return normalize_model_name(name)


def _header_value(headers: Any, name: str) -> str | None:
    if not isinstance(headers, Mapping):
        return None
    target = name.lower()
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == target and value is not None:
            return str(value)
    return None


def _validate_base_url(base_url: str) -> str:
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("base_url must be a non-empty http:// or https:// URL")
    cleaned = base_url.strip().rstrip("/")
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("base_url must be a valid http:// or https:// URL with host")
    return cleaned


class OpenAICompatibleGateway:
    def __init__(self, base_url: str, config: OpenAICompatibleConfig | None = None, *,
                 api_key: str | None = None, secret_values: Iterable[str] = ()):
        self.config = config if config is not None else load_litellm_client_config()
        clean_base = _validate_base_url(base_url)
        clean_key = api_key.strip() if isinstance(api_key, str) and api_key.strip() else None
        self._url = f"{clean_base}/v1/chat/completions"
        self._headers = {"Authorization": f"Bearer {clean_key}"} if clean_key else {}
        self._masker = PIIMasker(secret_values=(*secret_values, clean_key) if clean_key else secret_values)
        # A production gateway is shared by concurrent synchronous requests.
        self._call = local()

    @property
    def last_pii_masked(self) -> bool:
        return getattr(self._call, "pii_masked", False)

    @property
    def last_call_metadata(self) -> dict[str, Any]:
        return dict(getattr(self._call, "metadata", {}))

    def _post(self, payload: dict[str, Any]) -> requests.Response:
        try:
            response = requests.post(self._url, json=payload, headers=self._headers,
                                     timeout=self.config.timeout_seconds, allow_redirects=False)
        except (requests.Timeout, TimeoutError):
            raise GatewayExecutionError("Model gateway timed out", "LLM_TIMEOUT") from None
        except (requests.ConnectionError, ConnectionError):
            raise GatewayExecutionError("Model gateway unavailable", "LLM_UNAVAILABLE") from None
        except requests.RequestException:
            raise GatewayExecutionError("Model gateway request failed") from None
        # LiteLLM Proxy answers 408 when every tier timed out (litellm.Timeout) and 500 when the
        # provider is unreachable (APIConnectionError); both are retryable for FR6.3-AC4/FR6.4.
        if response.status_code in (408, 504):
            raise GatewayExecutionError("Model gateway timed out", "LLM_TIMEOUT")
        if response.status_code in (429, 500, 502, 503):
            raise GatewayExecutionError("Model gateway unavailable", "LLM_UNAVAILABLE")
        if not 200 <= response.status_code < 300:
            raise GatewayExecutionError("Model gateway rejected the request")
        return response

    def _cost(self, header: str | None, model: str, usage: TokenUsage) -> float:
        if header is not None:
            try:
                cost = float(header)
                if math.isfinite(cost) and cost >= 0:
                    return cost
            except ValueError:
                pass
        for name, prices in self.config.pricing_per_1k_tokens.items():
            if _model_key(name) == _model_key(model):
                return ((usage.input or 0) * prices.input + (usage.output or 0) * prices.output) / 1000
        return 0.0

    def generate(self, prompt: str, query_id: str, run_mode: str, prompt_version: str,
                 structured_output: bool = False, schema: dict[str, Any] | None = None,
                 max_evidence_index: int | None = None,
                 allowed_missing_facts: Sequence[str] | None = None) -> LLMResponse:
        cfg = self.config
        self._call.metadata = {}
        self._call.pii_masked = cfg.external_fallback_enabled
        if cfg.external_fallback_enabled:
            prompt = self._masker.mask_text(prompt)
            for label in ("EMAIL", "PHONE", "ID"):
                prompt = prompt.replace(f"[{label}]", f"[REDACTED_{label}]")
        payload = {"model": cfg.model_alias, "messages": [{"role": "user", "content": prompt}],
                   "temperature": cfg.temperature, "max_tokens": cfg.max_tokens}
        if structured_output:
            response_format = {"type": cfg.structured_output_mode}
            if cfg.structured_output_mode == "json_schema":
                response_format["json_schema"] = {
                    "name": "StructuredRAGOutput", "strict": True,
                    "schema": StructuredRAGOutput.model_json_schema() if schema is None else schema,
                }
            payload["response_format"] = response_format
        start = time.perf_counter()
        response = self._post(payload)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        try:
            envelope = response.json()
            model = envelope.get("model")
            choice = envelope["choices"][0]
            raw = choice["message"]["content"]
            reason = choice.get("finish_reason") or "unknown"
            counts = envelope.get("usage") or {}
            if not ((model is None or isinstance(model, str)) and isinstance(raw, str)
                    and isinstance(reason, str) and isinstance(counts, dict)):
                raise ValueError
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise GatewayExecutionError("Invalid completion envelope from model gateway") from None

        raw = raw.encode("utf-8", errors="replace").decode("utf-8")
        usage = TokenUsage(input=_optional_non_negative_int(counts.get("prompt_tokens")),
                           output=_optional_non_negative_int(counts.get("completion_tokens")))
        context_truncated = bool(usage.input is not None and usage.input >= cfg.num_ctx)
        # LiteLLM returns the requested alias in the body; the served deployment is in its headers.
        headers = getattr(response, "headers", None)
        served = _header_value(headers, "x-litellm-model-name")
        if served is not None and served.strip():
            model = served.strip()
        attempted = (_header_value(headers, "x-litellm-attempted-fallbacks") or "0").strip()
        if model is None or not model.strip():
            model = cfg.model_alias
            fallback = "unknown"
        elif attempted not in ("0", ""):
            fallback = "fallback"
        elif _model_key(model) == _model_key(cfg.primary_model_name):
            fallback = "none"
        elif _model_key(model) == _model_key(cfg.model_alias):
            fallback = "unknown"
        else:
            fallback = "fallback"
        if structured_output:
            if allowed_missing_facts is None:
                allowed_missing_facts = missing_facts_taxonomy_for(prompt_version)
            parsed = parse_structured_rag_output(raw, reason, max_evidence_index=max_evidence_index,
                                                 allowed_missing_facts=allowed_missing_facts)
        else:
            parsed = {"answer": raw.strip(), "parse_status": "raw_text", "truncated": reason == "length"}
        result = LLMResponse(query_id=query_id, run_mode=run_mode, prompt_version=prompt_version,
                             model=model, num_predict=cfg.max_tokens, num_ctx=cfg.num_ctx,
                             temperature=cfg.temperature, done_reason=reason,
                             context_truncated=context_truncated, token_usage=usage,
                             latency_ms=latency_ms, fallback_status=fallback, raw_response=raw, **parsed)
        cost_header = _header_value(headers, "x-litellm-response-cost")
        self._call.metadata = {
            "provider": "litellm", "cost_usd": self._cost(cost_header, model, usage),
            "pii_masked": self.last_pii_masked, "fallback_status": fallback,
        }
        return result
