import copy
import json

import pytest

from model_gateway.llm_gateway import QwenGatewayConfig
from model_gateway.run_metadata import CONFIG_TO_RUNTIME_FIELD_MAP, _canonical_json_sha256, validate_run_manifest
from summarization.evaluation import evaluate
from summarization.manifest import canonical_hash, load_dataset

pytestmark = pytest.mark.req("NFR10.4")


def manifest():
    cfg = QwenGatewayConfig().model_dump(mode="json")
    runtime = {v: cfg[k] for k, v in CONFIG_TO_RUNTIME_FIELD_MAP.items()}
    runtime.update(model_digest="real-test-fixture-digest", ollama_version="fixture", prompt_version="judgment_summary_v1",
                   max_repair_attempts=1, allow_model_fallback=False)
    return {"manifest_version": "summarization.run.v1", "git_branch": "feature/test", "git_sha": "a" * 40,
            "working_tree_clean": True, "schema_version": "week12_v1.0", "task_type": "legal_judgment_summarization",
            "official": True, "dataset_version": "v1", "profile_version": "family_judgment_v1",
            "dataset_sha256": "b" * 64, "dataset_ids_hash": "c" * 64, "profile_sha256": "d" * 64,
            "prompt_bundle_sha256": "e" * 64, "schema_sha256": "f" * 64,
            "config_hashes": {"model": "1" * 64, "summarization": "2" * 64, "profile": "d" * 64},
            "base_model_config": cfg, "base_model_config_hash": _canonical_json_sha256(cfg),
            "effective_model_config_hash": _canonical_json_sha256(cfg), "runtime_overrides": {}, "runtime": runtime,
            "hardware": {k: "fixture" for k in ("os", "cpu", "gpu", "vram")},
            "started_at": "2026-11-28T00:00:00+00:00", "finished_at": "2026-11-28T00:00:01+00:00", "mock": False}


def test_task_dispatch_does_not_require_fake_retrieval_fields():
    value = manifest()
    assert "corpus_hash" not in value
    assert validate_run_manifest(value, official=True) == []


@pytest.mark.parametrize("field,value", [("temperature", .1), ("temperature", False), ("temperature", float("nan")),
    ("max_retries", 2), ("max_retries", True), ("max_repair_attempts", 2), ("max_repair_attempts", True),
    ("allow_model_fallback", True), ("cache_enabled", True), ("fallback_locked", False), ("num_ctx", 1234)])
def test_official_policy_rejects_runtime_drift(field, value):
    data = manifest()
    data["runtime"][field] = value
    assert validate_run_manifest(data, official=True)


@pytest.mark.parametrize("bad_base_overrides", [
    {"max_retries": 2},
    {"temperature": 0.3},
    {"cache_enabled": True},
    {"fallback_locked": False},
])
def test_official_policy_rejects_unapproved_base_model_config_even_with_overrides(bad_base_overrides):
    data = manifest()
    base_cfg = copy.deepcopy(data["base_model_config"])
    for key, bad_val in bad_base_overrides.items():
        base_cfg[key] = bad_val
        rt_key = CONFIG_TO_RUNTIME_FIELD_MAP[key]
        orig_rt_val = data["runtime"][rt_key]
        cfg_val = bool(bad_val) if key in ("cache_enabled", "fallback_locked") else bad_val
        rt_val = bool(orig_rt_val) if key in ("cache_enabled", "fallback_locked") else orig_rt_val
        data["runtime_overrides"] = {rt_key: {"config": cfg_val, "runtime": rt_val}}
    data["base_model_config"] = base_cfg
    data["base_model_config_hash"] = _canonical_json_sha256(base_cfg)
    assert validate_run_manifest(data, official=True)


def test_official_manifest_validates_optional_output_checksums():
    data = manifest()
    data["output_checksums"] = {"results.jsonl": "a" * 64}
    assert validate_run_manifest(data, official=True) == []

    for bad_checksums in ({}, {"results.jsonl": "not-sha256"}, {"": "a" * 64}):
        invalid = copy.deepcopy(data)
        invalid["output_checksums"] = bad_checksums
        assert validate_run_manifest(invalid, official=True)


@pytest.mark.parametrize("field,value", [("mock", True), ("dataset_sha256", "wrong"),
    ("profile_sha256", "f" * 64), ("base_model_config_hash", "f" * 64),
    ("effective_model_config_hash", "f" * 64), ("finished_at", "2026-11-27T00:00:00Z"),
    ("working_tree_clean", False), ("schema_version", "week10_v1.1")])
def test_manifest_rejects_hash_date_mock_or_schema_mismatch(field, value):
    data = manifest()
    data[field] = value
    assert validate_run_manifest(data, official=True)


def test_standalone_checker_does_not_fill_missing_base_config_defaults():
    data = manifest()
    data["base_model_config"].pop("num_ctx")
    assert validate_run_manifest(data, official=True)


def test_dataset_paths_hashes_duplicates_and_splits(tmp_path):
    from summarization.parser import sha256
    source = tmp_path / "a.txt"
    source.write_text("synthetic", encoding="utf-8")
    data = {"dataset_version": "v1", "documents": [{"id": "D1", "path": "a.txt", "split": "Dev",
             "media_type": "text/plain", "sha256": sha256(source.read_bytes())}]}
    target = tmp_path / "dataset.json"
    target.write_text(json.dumps(data), encoding="utf-8")
    assert len(load_dataset(target, split="Dev")[1]) == 1
    broken = copy.deepcopy(data)
    broken["documents"][0]["sha256"] = "0" * 64
    target.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(ValueError, match="hash"):
        load_dataset(target, split="Dev")
    broken = copy.deepcopy(data)
    broken["documents"][0]["path"] = "../a.txt"
    target.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(ValueError, match="path"):
        load_dataset(target, split="Dev")


@pytest.mark.req("NFR10.1")
def test_evaluation_denominators_zero_acceptance_and_hard_gate():
    def review(key):
        return {"id": key, "total_claims": 10, "supported_claims": 10, "gold_critical": 10, "omitted_critical": 0,
                "gold_decisions": 2, "covered_decisions": 2, "all_decisions_exact": True, "expert_scores": [5] * 5}
    records = [{"id": "A", "response": {"status": "PASS"}}, {"id": "B", "error_code": "LLM_TIMEOUT"}]
    reviews = [review("A"), review("B")]
    result = evaluate(records, reviews)
    assert result["acceptance_rate"] == 50
    assert result["critical_omission_all_test"] == 50
    assert result["decision_coverage_all_test"] == 50
    assert result["quality_target_met"] is False
    records[0]["response"]["status"] = "QA_FAILED"
    result = evaluate(records, reviews)
    assert result["factual_accuracy_micro"] is None and result["quality_target_met"] is False
    records = [{"id": "A", "response": {"status": "PASS"}}]
    reviews = [review("A")]
    reviews[0]["all_decisions_exact"] = False
    assert evaluate(records, reviews)["expert_quality"] == 2


def test_canonical_hash_is_key_order_independent_but_value_sensitive():
    assert canonical_hash({"a": 1, "b": 2}) == canonical_hash({"b": 2, "a": 1})
    assert canonical_hash({"a": 1}) != canonical_hash({"a": 2})


def test_baseline_drafts_are_not_reported_as_gate_accepted():
    records = [{"id": "A", "response": {"status": "UNVERIFIED_EVALUATION_ONLY"}}]
    reviews = [{"id": "A", "total_claims": 1, "supported_claims": 1, "gold_critical": 1,
                "omitted_critical": 0, "gold_decisions": 1, "covered_decisions": 1,
                "all_decisions_exact": True, "expert_scores": [5] * 5}]
    result = evaluate(records, reviews, experiment="A")
    assert result["generation_rate"] == 100
    assert "acceptance_rate" not in result
    assert result["quality_target_met"] is False
