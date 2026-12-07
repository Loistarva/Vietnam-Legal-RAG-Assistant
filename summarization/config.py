"""Strict task config; defaults are development limits, not benchmark approval."""
from pathlib import Path
import os
from functools import lru_cache
from typing import Literal
from collections.abc import Mapping

import yaml
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[1]


class SummaryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    config_version: str = "judgment_config_v1"
    max_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    max_pages: int = Field(default=50, gt=0)
    max_chars: int = Field(default=200_000, gt=0)
    context_tokens: int = Field(default=32768, ge=1024)
    output_tokens: int = Field(default=4096, ge=256)
    safety_tokens: int = Field(default=256, ge=64)
    batch_bytes: int = Field(default=3500, ge=128)
    max_image_area_fraction: float = Field(default=0.10, gt=0, le=1)
    max_llm_calls: int = Field(default=64, ge=1)
    max_total_tokens: int = Field(default=600_000, gt=0)
    deadline_seconds: float = Field(default=900.0, gt=0)
    max_repair_attempts: Literal[0, 1] = 1
    allow_model_fallback: Literal[False] = False
    profile_version: Literal["family_judgment_v1"] = "family_judgment_v1"


def summary_environment(env: Mapping[str, str] | None = None, *, env_file: Path | None = None) -> dict[str, str]:
    """Read summary settings without exporting .env values into the Q&A environment."""
    target = env_file if env_file is not None else ROOT / ".env"
    values: dict[str, str] = {}
    if target.is_file():
        from dotenv import dotenv_values

        # No interpolation: keys containing '$' stay literal, and file values cannot
        # interpolate unrelated process secrets. Process settings always win.
        values.update({k: v for k, v in dotenv_values(target, interpolate=False).items() if v is not None})
    values.update(os.environ if env is None else env)
    return values


def load_config(path: str | Path | None = None, *, env: Mapping[str, str] | None = None) -> SummaryConfig:
    env = summary_environment() if env is None else env
    path = path or env.get("LEGAL_RAG_SUMMARIZATION_CONFIG") or ROOT / "configs/summarization.yaml"
    values = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for variable, field in (("SUMMARIZATION_MAX_BATCH_TOKENS", "batch_bytes"),
                            ("SUMMARIZATION_CONTEXT_TOKENS", "context_tokens")):
        if env.get(variable, "").strip():
            try:
                values[field] = int(env[variable])
            except ValueError:
                raise ValueError(f"Invalid {variable}: expected an integer") from None
    return SummaryConfig.model_validate(values)


class DomainProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    profile_version: Literal["family_judgment_v1"]
    critical: list[str]
    important: list[str]
    assertion_types: list[str]
    repairable_issue_types: list[Literal["NUMBER_MISMATCH", "CLAIM_UNSUPPORTED", "SEMANTIC_ERROR"]]


@lru_cache(maxsize=8)
def _cached_profile(path: Path, mtime_ns: int, size: int) -> DomainProfile:
    return DomainProfile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_profile(path: str | Path | None = None) -> DomainProfile:
    target = Path(path or ROOT / "configs/profiles/family_judgment_v1.yaml").resolve()
    stat = target.stat()
    # Re-read after edits, and never let a caller mutate the cached policy.
    return _cached_profile(target, stat.st_mtime_ns, stat.st_size).model_copy(deep=True)
