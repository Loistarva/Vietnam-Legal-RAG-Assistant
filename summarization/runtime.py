"""Per-request budget and typed model invocation through the existing Gateway."""
import json
import time
from typing import Protocol

from pydantic import BaseModel, ValidationError

from summarization.config import ROOT, SummaryConfig, load_profile
from summarization.context_planner import token_upper_bound
from summarization.errors import SummaryError
from summarization.parser import sha256

PROMPT_VERSION = "judgment_summary_v3"
PROMPT_PATH = ROOT / "generation/prompts/summarization/judgment_summary_v3.md"
PROFILE_PATH = ROOT / "configs/profiles/family_judgment_v1.yaml"
KNOWN_TASKS = ("extract", "inventory", "generate", "combined", "verify", "sections", "repair")


def extract_task_instructions(bundle: str, task: str) -> str:
    """Return shared preamble plus only the active task section when present."""
    preamble: list[str] = []
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in bundle.splitlines():
        matched = next((name for name in KNOWN_TASKS if line.startswith(f"{name}:")), None)
        if matched is not None:
            current = matched
            sections[current] = [line]
        elif current is None:
            preamble.append(line)
        else:
            sections[current].append(line)
    if task not in sections:
        return bundle
    return "\n".join([*preamble, "", *sections[task]])


class JsonGateway(Protocol):
    config: object

    def generate_json(self, prompt: str, schema: dict, *, before_attempt) -> dict: ...


class Budget:
    def __init__(self, cfg: SummaryConfig):
        self.cfg = cfg
        self.started = time.monotonic()
        self.attempts = 0
        self.reserved_tokens = 0
        self.logical_calls = 0
        self.calls: list[dict] = []

    def remaining(self) -> float:
        left = self.cfg.deadline_seconds - (time.monotonic() - self.started)
        if left <= 0:
            raise SummaryError("LLM_TIMEOUT")
        return left

    def charge(self, tokens: int) -> float:
        remaining = self.remaining()
        if self.attempts >= self.cfg.max_llm_calls or self.reserved_tokens + tokens > self.cfg.max_total_tokens:
            raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
        self.attempts += 1
        self.reserved_tokens += tokens
        return remaining


class ModelCaller:
    def __init__(self, gateway: JsonGateway, cfg: SummaryConfig, budget: Budget):
        self.gateway, self.cfg, self.budget = gateway, cfg, budget
        self.instructions = PROMPT_PATH.read_text(encoding="utf-8")
        self.profile = PROFILE_PATH.read_text(encoding="utf-8")
        self.domain_profile = load_profile(PROFILE_PATH)
        if gateway.config.num_predict != cfg.output_tokens or gateway.config.num_ctx < cfg.context_tokens:
            raise ValueError("SUMMARIZATION_MODEL_CONFIG_MISMATCH")

    def planning_overhead(self) -> int:
        from schemas.models import FactLedger, InventoryResult, SemanticVerdict, StructuredSummary, SummaryPatch
        # Use the real instruction/profile/schema costs. Reserve two bounded model
        # outputs for verification (summary + independent inventory). Every concrete
        # prompt is checked again; this estimate is not measured tokenizer usage.
        overhead = max(token_upper_bound(json.dumps(m.model_json_schema(), ensure_ascii=False, separators=(",", ":")))
                       for m in (FactLedger, InventoryResult, SemanticVerdict, StructuredSummary, SummaryPatch))
        max_inst = max(
            token_upper_bound(extract_task_instructions(self.instructions, t) + self.profile)
            for t in ("extract", "inventory", "generate", "verify", "repair")
        )
        return max_inst + overhead + 512 + 2 * self.cfg.output_tokens + getattr(self.gateway, "input_overhead_tokens", 0)

    def call(self, task: str, payload: dict, model: type[BaseModel], *, schema: dict | None = None):
        schema = model.model_json_schema() if schema is None else schema
        task_instructions = extract_task_instructions(self.instructions, task)
        prompt = task_instructions + "\nDOMAIN PROFILE\n" + self.profile + "\nTASK " + task + "\nDATA\n" + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        # Reserve schema bytes as well: Ollama's grammar implementation may add
        # schema instructions. Conservative accounting may reject early, never trim.
        cost = (token_upper_bound(prompt) + token_upper_bound(json.dumps(schema, ensure_ascii=False, separators=(",", ":")))
                + getattr(self.gateway, "input_overhead_tokens", 0))
        limit = min(self.cfg.context_tokens, self.gateway.config.num_ctx)
        if cost + self.cfg.output_tokens + self.cfg.safety_tokens > limit:
            raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
        started = time.monotonic()
        self.budget.logical_calls += 1
        try:
            raw = self.gateway.generate_json(prompt, schema, before_attempt=lambda: self.budget.charge(cost + self.cfg.output_tokens))
            result = model.model_validate(raw["data"])
        except SummaryError:
            raise
        except (ValueError, KeyError, TypeError, ValidationError):
            raise SummaryError("SUMMARY_GENERATION_FAILED") from None
        except Exception as exc:
            code = getattr(exc, "error_code", "SUMMARY_GENERATION_FAILED")
            raise SummaryError(code if code in {"LLM_TIMEOUT", "LLM_UNAVAILABLE"} else "SUMMARY_GENERATION_FAILED") from None
        self.budget.remaining()
        for name in ("input_tokens", "output_tokens"):
            value = raw.get(name)
            if value is not None and (type(value) is not int or value < 0):
                raise SummaryError("SUMMARY_GENERATION_FAILED")
        if raw.get("input_tokens") is not None and raw["input_tokens"] > cost:
            # The tokenizer assumption did not hold. Never bless a potentially
            # truncated input; require Dev 2 to correct calibration/config first.
            raise SummaryError("SUMMARY_GENERATION_FAILED")
        if raw.get("output_tokens") is not None and raw["output_tokens"] > self.cfg.output_tokens:
            raise SummaryError("SUMMARY_GENERATION_FAILED")
        self.budget.calls.append({
            "logical_call_id": f"call_{self.budget.logical_calls:03d}",
            "task": task,
            "provider": raw.get("provider", "ollama"),
            "requested_model": raw.get("requested_model"),
            "response_format": raw.get("response_format"),
            "duration_ms": round((time.monotonic() - started) * 1000, 2),
            "gateway_duration_ms": raw.get("duration_ms"),
            "prompt_sha256": sha256(prompt.encode()),
            "schema_sha256": sha256(json.dumps(schema, sort_keys=True, ensure_ascii=False).encode()),
            "input_token_upper_bound": cost,
            "input_tokens": raw.get("input_tokens"),
            "output_tokens": raw.get("output_tokens"),
            "model": raw.get("model") or getattr(self.gateway.config, "model", None),
            "model_digest": raw.get("model_digest") or getattr(self.gateway, "model_digest", None),
            "ollama_version": raw.get("ollama_version") or getattr(self.gateway, "ollama_version", None),
            "load_duration_ms": raw.get("load_duration_ms"),
            "prompt_eval_duration_ms": raw.get("prompt_eval_duration_ms"),
            "eval_duration_ms": raw.get("eval_duration_ms"),
            "total_duration_ms": raw.get("total_duration_ms"),
            "ttft_model_ms": raw.get("ttft_model_ms"),
            "done_reason": raw.get("done_reason"),
            "truncated": bool(raw.get("truncated", False)),
            "retry_attempts": raw.get("retry_attempts", 0),
            "num_ctx": raw.get("num_ctx") or getattr(self.gateway.config, "num_ctx", None),
            "num_predict": raw.get("num_predict") or getattr(self.gateway.config, "num_predict", None),
        })
        return result
