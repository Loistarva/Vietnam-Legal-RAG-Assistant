"""Read-only Test30 producer/consumer acceptance. Never print answers or generate scores."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from model_gateway.run_metadata import sha256_file, validate_run_manifest  # noqa: E402

RUN_B = "evaluation/results/test/20261128_controlled_rag_qwen25_test30"
RUN_A = "evaluation/results/test/20261128_zero_shot_qwen25_test30"
FILES = {f"{RUN_B}/results.jsonl", f"{RUN_B}/errors.jsonl", f"{RUN_B}/run_manifest.json",
         f"{RUN_A}/20261128_zero_shot_qwen25_test30.jsonl",
         f"{RUN_A}/20261128_zero_shot_qwen25_test30_manifest.json"}
INPUTS = ("data/benchmark/queries_test.json", "docs/test_gold_freeze.json", "docs/test_questions_freeze.json",
          "docs/test_run_config_freeze.json", "data/chunking_output/chunks.jsonl", "retrieval/config.yaml",
          "reranking/config.yaml", "model_gateway/config/local_qwen.yaml", "reranking/confidence.yaml")


def require(condition, code):
    if not condition:
        raise ValueError(code)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify_checksums(root):
    rows = (root / "reports/week12/test30/checksums.sha256").read_text(encoding="utf-8").splitlines()
    found = {}
    for row in rows:
        if not row.strip():
            continue
        digest, relative = row.split(maxsplit=1)
        relative = "evaluation/results/test/" + relative.lstrip("*")
        require(relative in FILES and relative not in found and re.fullmatch(r"[0-9a-f]{64}", digest), "CHECKSUM_FILE_SET_INVALID")
        # Exact bytes only. Do not hide an incorrect checkout with normalization.
        require(hashlib.sha256((root / relative).read_bytes()).hexdigest() == digest, "CHECKSUM_MISMATCH_CHECK_EOL_ATTRIBUTES")
        found[relative] = digest
    require(set(found) == FILES, "CHECKSUM_FILE_SET_INCOMPLETE")
    return found


def verify_rows(rows, queries, *, controlled):
    ids = [r.get("query_id") for r in rows]
    require(ids == [q["id"] for q in queries] and len(set(ids)) == len(ids), "QUERY_IDS_MISMATCH")
    results = []
    for row, query in zip(rows, queries):
        if controlled:
            require(row.get("status") == "SUCCESS", "RUN_B_TECHNICAL_ERROR")
        result = row.get("result", {}) if controlled else row
        require(result.get("query_id") == query["id"], "NESTED_QUERY_ID_MISMATCH")
        require(row.get("as_of_date") == result.get("as_of_date") == query["as_of_date"], "QUERY_DATE_MISMATCH")
        require(result.get("query" if controlled else "question") == query["question"], "QUERY_TEXT_MISMATCH")
        require(not result.get("truncated") and not result.get("context_truncated"), "TRUNCATED_OUTPUT")
        require(result.get("model") == "qwen2.5:7b", "MODEL_MISMATCH")
        require(result.get("prompt_version") == ("v1.2_controlled_rag" if controlled else "v1.2_zero_shot"), "PROMPT_MISMATCH")
        require(isinstance(result.get("answer"), str) and bool(result["answer"].strip()), "ANSWER_MISSING")
        require(not result.get("mock") and result.get("run_mode") != "mock", "MOCK_OUTPUT")
        if controlled:
            require(result.get("grounding_status") in {"PASS", "FAIL", "ABSTAIN", "NEEDS_CLARIFICATION"}, "GATE_STATUS_INVALID")
            trace = result.get("retrieval_trace")
            require(isinstance(trace, dict) and trace.get("rerank_top_k") == 5
                    and isinstance(trace.get("candidates"), list) and len(trace["candidates"]) == 5
                    and all(isinstance(c, dict) for c in trace["candidates"]),
                    "TOP5_TRACE_MISMATCH")
        results.append(result)
    report = {"records": len(results), "query_ids_dates_text_verified": True, "truncated": 0,
              "model": "qwen2.5:7b", "prompt_version": results[0]["prompt_version"]}
    if controlled:
        report["gate"] = dict(Counter(r["grounding_status"] for r in results))
        report["trace_field_gaps"] = {
            field: sum(field not in r["retrieval_trace"] for r in results)
            for field in ("corpus_version", "retrieval_config_version", "filters")}
        candidate_fields = {"chunk_id", "document_id", "article_id", "clause_id", "rank", "score", "reranker_score"}
        report["candidate_trace_rows_missing_contract_fields"] = sum(
            not candidate_fields <= set(c) for r in results for c in r["retrieval_trace"]["candidates"])
        report["parent_context_records"] = sum(bool(r["retrieval_trace"].get("parent_context")) for r in results)
    return report


def verify(root):
    checksums = verify_checksums(root)
    queries = read_json(root / "data/benchmark/queries_test.json")
    ids = [q["id"] for q in queries]
    require(len(ids) == len(set(ids)) == 30, "TEST30_COUNT_INVALID")
    for name in ("test_gold_freeze.json", "test_questions_freeze.json"):
        require(read_json(root / "docs" / name)["test_ids"] == ids, "FREEZE_IDS_MISMATCH")
    require((root / "evaluation/rubrics/test30_ids_v1.txt").read_text(encoding="utf-8").splitlines() == ids, "RUN_IDS_MISMATCH")
    rows_b = [json.loads(line) for line in (root / RUN_B / "results.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    rows_a = [json.loads(line) for line in (root / RUN_A / "20261128_zero_shot_qwen25_test30.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    require(not (root / RUN_B / "errors.jsonl").read_text(encoding="utf-8").strip(), "RUN_B_ERRORS_NOT_EMPTY")
    manifests = {}
    for name in ("a", "b"):
        manifest = read_json(root / f"reports/week12/test30/test30_run_{name}_nfr42_manifest.json")
        errors = validate_run_manifest(manifest, official=True, model_config_path=root / "model_gateway/config/local_qwen.yaml")
        require(not errors, "OFFICIAL_MANIFEST_INVALID")
        source_path = f"{RUN_B}/run_manifest.json" if name == "b" else f"{RUN_A}/20261128_zero_shot_qwen25_test30_manifest.json"
        source = read_json(root / source_path)
        require(manifest["git_sha"] == source["git_sha"] and source.get("working_tree_dirty") is False,
                "DERIVED_MANIFEST_GIT_MISMATCH")
        for key in ("model", "model_digest", "ollama_version", "temperature", "repeat_penalty", "num_predict",
                    "num_ctx", "cache_enabled", "fallback_locked"):
            require(manifest["runtime"][key] == source["runtime"][key], "DERIVED_MANIFEST_RUNTIME_MISMATCH")
        require(manifest["benchmark_sha256"] == sha256_file(root / INPUTS[0]), "BENCHMARK_HASH_MISMATCH")
        ids_bytes = (json.dumps(ids, ensure_ascii=False) + "\n").encode("utf-8")
        require(manifest["dataset_ids_hash"] == hashlib.sha256(ids_bytes).hexdigest(), "DATASET_IDS_HASH_MISMATCH")
        require(manifest["corpus_hash"] == sha256_file(root / "data/chunking_output/chunks.jsonl"), "CORPUS_HASH_MISMATCH")
        for key, path in (("retrieval", "retrieval/config.yaml"), ("rerank", "reranking/config.yaml"),
                          ("model", "model_gateway/config/local_qwen.yaml"), ("threshold", "reranking/confidence.yaml")):
            require(manifest["config_hashes"][key] == sha256_file(root / path), "CONFIG_HASH_MISMATCH")
        for path in INPUTS:
            original = historical_input(root, manifest["git_sha"], path)
            require(original.replace(b"\r\n", b"\n") == (root / path).read_bytes().replace(b"\r\n", b"\n"), "INPUT_CHANGED_SINCE_RUN")
        manifests[name] = {"official_validation_errors": [], "run_git_sha": manifest["git_sha"], "inputs_unchanged": True}
    artifact = root / "evaluation/results/precompute/test30_s12_001/reranked.json"
    receipt = read_json(root / "evaluation/results/precompute/test30_s12_001/run_receipt.json")
    runner_b = read_json(root / RUN_B / "run_manifest.json")
    require(hashlib.sha256(artifact.read_bytes()).hexdigest() == receipt["reranked_artifact_sha256"]
            == runner_b["precomputed_artifact"]["sha256"], "PRECOMPUTED_RAW_HASH_MISMATCH")
    manifest_b = read_json(root / "reports/week12/test30/test30_run_b_nfr42_manifest.json")
    require(manifest_b["precomputed_artifact"]["sha256"] == sha256_file(artifact), "PRECOMPUTED_NORMALIZED_HASH_MISMATCH")
    return {"status": "ARTIFACTS_VERIFIED_NOT_QUALITY_SIGNOFF", "checked_at": datetime.now(timezone.utc).isoformat(),
            "checker_sha256_lf": sha256_file(Path(__file__)),
            "git_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
            "checksums": checksums, "manifests": manifests,
            "run_a": verify_rows(rows_a, queries, controlled=False), "run_b": verify_rows(rows_b, queries, controlled=True),
            "precomputed_raw_sha256": receipt["reranked_artifact_sha256"],
            "pending_external": ["independent_router_similarity_review", "blinded_test30_packet_and_dev2_dev4_scores",
                                 "dev3_contract_acceptance", "tech_lead_acceptance_of_historical_trace_gaps"],
            "answers_printed": False, "model_calls": 0}


def historical_input(root, sha, path):
    # Never fetch automatically or skip the comparison in shallow CI clones.
    require(isinstance(sha, str) and bool(re.fullmatch(r"[0-9a-f]{40}", sha)), "RUN_GIT_SHA_INVALID")
    try:
        return subprocess.check_output(["git", "show", f"{sha}:{path}"], cwd=root, stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        raise ValueError("RUN_HISTORY_UNAVAILABLE_FETCH_FULL_HISTORY") from None


ERROR_CODES = frozenset({
    "CHECKSUM_FILE_SET_INVALID", "CHECKSUM_MISMATCH_CHECK_EOL_ATTRIBUTES", "CHECKSUM_FILE_SET_INCOMPLETE",
    "QUERY_IDS_MISMATCH", "RUN_B_TECHNICAL_ERROR", "NESTED_QUERY_ID_MISMATCH", "QUERY_DATE_MISMATCH",
    "QUERY_TEXT_MISMATCH", "TRUNCATED_OUTPUT", "MODEL_MISMATCH", "PROMPT_MISMATCH", "ANSWER_MISSING",
    "MOCK_OUTPUT", "GATE_STATUS_INVALID", "TOP5_TRACE_MISMATCH", "TEST30_COUNT_INVALID",
    "FREEZE_IDS_MISMATCH", "RUN_IDS_MISMATCH", "RUN_B_ERRORS_NOT_EMPTY", "OFFICIAL_MANIFEST_INVALID",
    "DERIVED_MANIFEST_GIT_MISMATCH", "DERIVED_MANIFEST_RUNTIME_MISMATCH", "BENCHMARK_HASH_MISMATCH",
    "DATASET_IDS_HASH_MISMATCH", "CORPUS_HASH_MISMATCH", "CONFIG_HASH_MISMATCH", "INPUT_CHANGED_SINCE_RUN",
    "PRECOMPUTED_RAW_HASH_MISMATCH", "PRECOMPUTED_NORMALIZED_HASH_MISMATCH", "RUN_GIT_SHA_INVALID",
    "RUN_HISTORY_UNAVAILABLE_FETCH_FULL_HISTORY",
})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--report", type=Path, help="Create a new metadata-only report; refuse overwrite")
    args = parser.parse_args(argv)
    try:
        result = verify(args.repo_root.resolve())
        rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.report:
            with args.report.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(rendered)
        print(rendered, end="")
        return 0
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        # No question, answer, source text or provider exception in console output.
        code = str(exc) if isinstance(exc, ValueError) and str(exc) in ERROR_CODES else "HANDOFF_CHECK_FAILED"
        if isinstance(exc, FileExistsError):
            code = "REPORT_ALREADY_EXISTS"
        print(f"HANDOFF CHECK FAILED: {code}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
