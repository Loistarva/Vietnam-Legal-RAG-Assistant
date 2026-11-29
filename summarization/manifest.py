"""Task-aware provenance validation using shared model-config hash conventions."""
import json
import math
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from summarization.parser import sha256


def canonical_hash(data) -> str:
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode())


def validate_summary_manifest(data, *, official=False, model_config_path=None):
    from model_gateway.llm_gateway import QwenGatewayConfig
    from model_gateway.run_metadata import (
        CONFIG_TO_RUNTIME_FIELD_MAP, _build_effective_model_config, _canonical_json_sha256,
        _compare_runtime_with_model_config, _validate_runtime_overrides_entries, sha256_file,
        validate_runtime_config,
    )
    errors = []
    for name in ("manifest_version", "git_branch", "dataset_version", "profile_version"):
        if not isinstance(data.get(name), str) or not data[name].strip():
            errors.append(name + " required")
    if not re.fullmatch(r"[0-9a-f]{40}", str(data.get("git_sha", ""))):
        errors.append("git_sha invalid")
    if type(data.get("working_tree_clean")) is not bool or (official and data["working_tree_clean"] is not True):
        errors.append("working_tree_clean invalid")
    if data.get("schema_version") != "week12_v1.0" or data.get("task_type") != "legal_judgment_summarization":
        errors.append("task/schema invalid")
    if type(data.get("official")) is not bool or data.get("official") != official:
        errors.append("official flag mismatch")
    hashes = data.get("config_hashes")
    if not isinstance(hashes, Mapping):
        hashes = {}
    for name, value in [(k, data.get(k)) for k in ("dataset_sha256", "dataset_ids_hash", "profile_sha256",
                                                "base_model_config_hash", "effective_model_config_hash",
                                                "prompt_bundle_sha256", "schema_sha256")] + [("config_hashes." + k, hashes.get(k))
                                                for k in ("model", "summarization", "profile")]:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            errors.append(name + " invalid hash")
    if hashes.get("profile") != data.get("profile_sha256"):
        errors.append("profile hash mismatch")
    try:
        starts, ends = [datetime.fromisoformat(data[k].replace("Z", "+00:00")) for k in ("started_at", "finished_at")]
        if starts.tzinfo is None or ends.tzinfo is None or ends < starts or starts.utcoffset().total_seconds() or ends.utcoffset().total_seconds():
            errors.append("timestamps require ordered UTC")
    except (ValueError, KeyError, TypeError, AttributeError):
        errors.append("timestamps invalid")
    hardware = data.get("hardware")
    if not isinstance(hardware, Mapping) or any(not isinstance(hardware.get(k), str) or not hardware[k].strip() for k in ("os", "cpu", "gpu", "vram")):
        errors.append("hardware incomplete")
    base, runtime = data.get("base_model_config"), data.get("runtime")
    if not isinstance(base, Mapping) or set(base) != set(QwenGatewayConfig.model_fields):
        errors.append("base_model_config requires complete canonical snapshot")
        return errors
    if not isinstance(runtime, Mapping):
        return [*errors, "runtime required"]
    try:
        parsed = QwenGatewayConfig(**base).model_dump(mode="json")
        if _canonical_json_sha256(parsed) != data.get("base_model_config_hash"):
            errors.append("base_model_config_hash mismatch")
        if model_config_path is not None and sha256_file(model_config_path) != hashes.get("model"):
            errors.append("config_hashes.model mismatch")
        for key in CONFIG_TO_RUNTIME_FIELD_MAP.values():
            if key not in runtime:
                errors.append("runtime." + key + " required")
        effective, err = _build_effective_model_config(parsed, runtime)
        if err or effective is None:
            errors.append("effective model config invalid")
        else:
            if _canonical_json_sha256(effective) != data.get("effective_model_config_hash"):
                errors.append("effective_model_config_hash mismatch")
            for rt_err in validate_runtime_config(effective, official=official):
                errors.append(f"effective_model_config: {rt_err}")
        for base_err in validate_runtime_config(parsed, official=official):
            errors.append(f"base_model_config: {base_err}")
        mismatches = _compare_runtime_with_model_config(runtime, parsed)
        overrides = data.get("runtime_overrides")
        if not isinstance(overrides, Mapping):
            errors.append("runtime_overrides required")
        else:
            errors.extend(_validate_runtime_overrides_entries(overrides, mismatches))
    except (ValueError, TypeError, OverflowError):
        errors.append("model config invalid")
    for key in ("model_digest", "ollama_version", "prompt_version"):
        if not isinstance(runtime.get(key), str) or not runtime[key].strip():
            errors.append("runtime." + key + " required")
    repair = runtime.get("max_repair_attempts")
    if type(repair) is not int or repair not in (0, 1):
        errors.append("runtime.max_repair_attempts invalid")
    if runtime.get("allow_model_fallback") is not False:
        errors.append("runtime.allow_model_fallback must be false")
    if "output_checksums" in data:
        checksums = data["output_checksums"]
        if not isinstance(checksums, Mapping) or not checksums:
            errors.append("output_checksums invalid")
        else:
            for file_name, digest in checksums.items():
                if (
                    not isinstance(file_name, str)
                    or not file_name.strip()
                    or not isinstance(digest, str)
                    or not re.fullmatch(r"[0-9a-f]{64}", digest)
                ):
                    errors.append(f"output_checksums.{file_name} invalid hash")
    if official:
        temp = runtime.get("temperature")
        if (
            isinstance(temp, bool)
            or not isinstance(temp, (int, float))
            or not math.isfinite(temp)
            or float(temp) != 0.0
        ):
            errors.append("runtime.temperature violates official policy")
        for key, expected in (("cache_enabled", False), ("fallback_locked", True)):
            if type(runtime.get(key)) is not bool or runtime.get(key) is not expected:
                errors.append("runtime." + key + " violates official policy")
        retry = runtime.get("max_retries")
        if type(retry) is not int or retry not in (0, 1):
            errors.append("runtime.max_retries invalid")
        if data.get("mock") is not False:
            errors.append("mock official artifact forbidden")
    return errors


def load_dataset(path: Path, *, split: str):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("dataset_version"), str):
        raise ValueError("Invalid dataset manifest")
    entries = data.get("documents")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Dataset documents required")
    ids = [r["id"] for r in entries]
    if any(not isinstance(x, str) or not re.fullmatch(r"[A-Za-z0-9_:-]{1,80}", x) for x in ids) or len(ids) != len(set(ids)):
        raise ValueError("Duplicate/invalid dataset IDs")
    selected = []
    hashes = set()
    for row in entries:
        if row.get("split") not in {"Dev", "Test"}:
            raise ValueError("Invalid split")
        file = (path.parent / row["path"]).resolve()
        if not file.is_relative_to(path.parent.resolve()) or not file.is_file():
            raise ValueError("Dataset path outside manifest directory or missing")
        if row.get("media_type") not in {"text/plain", "application/pdf"}:
            raise ValueError("Invalid media type")
        digest = sha256(file.read_bytes())
        if digest != row.get("sha256") or digest in hashes:
            raise ValueError("Source hash mismatch/duplicate source across splits")
        hashes.add(digest)
        if row["split"] == split:
            selected.append((row, file))
    if not selected:
        raise ValueError("Empty selected split")
    return data, selected
