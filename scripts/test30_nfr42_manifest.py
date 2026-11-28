"""Build d3.4 NFR4.2 manifests for the two official Test 30 runs from what each run recorded.

Git state is taken from the run's own manifest (recorded at run start, clean), not from the
current checkout; hardware is the machine both runs used. Validates with official=True.
Usage: python -I scripts/test30_nfr42_manifest.py <repo_root> <out_dir>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
sys.path.insert(0, str(ROOT))

from model_gateway.run_metadata import build_model_run_manifest, validate_run_manifest  # noqa: E402

ids = json.loads((ROOT / "docs/test_gold_freeze.json").read_text(encoding="utf-8"))["test_ids"]
B_DIR = ROOT / "evaluation/results/test/20261128_controlled_rag_qwen25_test30"
A_DIR = ROOT / "evaluation/results/test/20261128_zero_shot_qwen25_test30"
b = json.loads((B_DIR / "run_manifest.json").read_text(encoding="utf-8"))
a = json.loads((A_DIR / "20261128_zero_shot_qwen25_test30_manifest.json").read_text(encoding="utf-8"))

common = dict(
    benchmark_path=ROOT / "data/benchmark/queries_test.json",
    dataset_ids=ids,
    corpus_path=ROOT / "data/chunking_output/chunks.jsonl",
    retrieval_config_path=ROOT / "retrieval/config.yaml",
    rerank_config_path=ROOT / "reranking/config.yaml",
    model_config_path=ROOT / "model_gateway/config/local_qwen.yaml",
    threshold_config_path=ROOT / "reranking/confidence.yaml",
    repo_root=ROOT,
)
result = {}
for name, src, prompt, precomputed, started, finished in (
    ("run_b", b, b["runtime"]["prompt_version"], ROOT / b["precomputed_artifact"]["path"],
     b["started_at_utc"], b["finished_at_utc"]),
    ("run_a", a, a["prompt_version"], None, a["started_at_utc"], a["finished_at_utc"]),
):
    rt = src["runtime"]
    manifest = build_model_run_manifest(
        prompt_version=prompt, model_digest=rt["model_digest"], ollama_version=rt["ollama_version"],
        started_at=started, finished_at=finished, precomputed_artifact_path=precomputed, **common)
    manifest.update({"git_branch": src["git_branch"], "git_sha": src["git_sha"],
                     "working_tree_clean": src["working_tree_dirty"] is False})
    manifest["derived_from"] = {
        "run_manifest": (B_DIR / "run_manifest.json" if name == "run_b"
                         else A_DIR / "20261128_zero_shot_qwen25_test30_manifest.json").relative_to(ROOT).as_posix(),
        "note": "git_branch/git_sha/working_tree_clean lấy từ manifest của lượt chạy (ghi lúc bắt đầu); "
                "hash input tính lại trên commit kết quả, input không đổi so với commit chạy.",
    }
    if name == "run_a":
        manifest["retrieval_used"] = False
    errors = validate_run_manifest(manifest, official=True, model_config_path=common["model_config_path"])
    result[name] = errors
    (OUT / f"test30_{name}_nfr42_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
(OUT / "test30_nfr42_validation.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print({k: len(v) for k, v in result.items()})
