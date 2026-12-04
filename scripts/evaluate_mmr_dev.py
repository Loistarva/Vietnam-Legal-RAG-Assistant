#!/usr/bin/env python3
"""Offline Dev-45 MMR lambda grid evaluator (FR3.2, spec section 6).

Evaluates MMR over the committed Dev Top-10 reranked artifact on source-checked
Dev queries outside the 30 official Dev IDs. Performs no retrieval, reranking,
or LLM calls. Strictly refuses any path or split targeting Test data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.metrics import load_gold, parent_match_recall_at_k, strict_match_recall_at_k  # noqa: E402
from evaluation.test_run_freeze import require_queries_not_consumed  # noqa: E402
from reranking.confidence import (  # noqa: E402
    DEFAULT_CONFIDENCE_CONFIG,
    ConfidenceConfig,
    apply_confidence_threshold,
    load_confidence_config,
    load_mmr_config,
)
from reranking.mmr import MMRConfig, select_evidence  # noqa: E402
from reranking.reranker import DEFAULT_CONFIG_PATH, load_reranker_config  # noqa: E402

DEFAULT_ARTIFACT = ROOT / "retrieval" / "results" / "dev_hybrid_reranker.json"
DEFAULT_QUERIES = ROOT / "data" / "benchmark" / "queries_dev.json"
DEFAULT_GROUND_TRUTH = ROOT / "data" / "benchmark" / "ground_truth.json"
DEFAULT_OFFICIAL_IDS = ROOT / "evaluation" / "rubrics" / "dev_gold_30_ids_v1.txt"
DEFAULT_CORPUS = ROOT / "data" / "chunking_output" / "chunks.jsonl"
DEFAULT_OUTPUT_JSON = ROOT / "reports" / "sprint14" / "mmr_dev_selection.json"
DEFAULT_OUTPUT_MD = ROOT / "reports" / "sprint14" / "mmr_dev_selection.md"
DEFAULT_LAMBDAS: tuple[float, ...] = (1.0, 0.9, 0.8, 0.7, 0.6, 0.5)


# Repo folders holding benchmark data and run artifacts. A Test word in one of their sub-folders
# (retrieval/results/test/, evaluation/results/precompute/test30_s12_001/) marks a Test location.
DATA_ROOTS = ("data", "evaluation", "retrieval", "reports")
_TEST_WORD = re.compile(r"test(?:set|split|\d*)")


def _has_test_word(name: str) -> bool:
    return any(_TEST_WORD.fullmatch(word) for word in re.split(r"[^0-9a-z]+", name.casefold()))


def reject_test_path(path: Path, label: str = "path") -> None:
    """Refuse a path that names Test data.

    Checks whole words, so ``queries_test.json`` and ``test30_s12_001/`` are refused while
    ``dev_latest.json`` passes. Folders are read only under the repo's data/result roots: where the
    checkout or a pytest temp dir lives says nothing about the split. The row checks in
    ``load_dev_eval_cases`` (split label, consumed Test IDs) are the main guard.
    """
    names = [path.name]
    try:
        rel = path.resolve().relative_to(ROOT.resolve())
    except ValueError:
        rel = None
    if rel is not None and rel.parts and rel.parts[0] in DATA_ROOTS:
        names.extend(rel.parts[:-1])
    if any(_has_test_word(name) for name in names):
        raise ValueError(f"{label} must not reference Test data or artifacts: {path}")


def _normalized_file_sha256(path: Path) -> str:
    raw = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(raw).hexdigest()


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _repo_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _load_parent_clause_map(corpus_path: Path | None, envelopes: Sequence[dict[str, Any]]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    if corpus_path is not None and corpus_path.is_file():
        for line in corpus_path.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            cid = row.get("chunk_id")
            parent = row.get("parent_clause_id") or row.get("clause_id")
            if isinstance(cid, str) and cid and isinstance(parent, str) and parent.strip():
                mapping[cid] = parent
    for env in envelopes:
        for row in env.get("results") or []:
            cid = row.get("chunk_id")
            parent = row.get("parent_clause_id") or row.get("clause_id")
            if isinstance(cid, str) and cid and isinstance(parent, str) and parent.strip():
                mapping.setdefault(cid, parent)
    return mapping


def load_dev_eval_cases(
    *,
    artifact_path: Path,
    queries_path: Path,
    ground_truth_path: Path,
    official_ids_path: Path,
    corpus_path: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Load source-checked Dev queries outside official 30 IDs and their reranked envelopes."""
    reject_test_path(artifact_path, "artifact")
    reject_test_path(queries_path, "queries")
    reject_test_path(ground_truth_path, "ground_truth")
    reject_test_path(official_ids_path, "official_ids")
    if corpus_path is not None:
        reject_test_path(corpus_path, "corpus")

    queries = _read_json(queries_path)
    if not isinstance(queries, list):
        raise ValueError(f"Queries file must be a JSON array: {queries_path}")
    for row in queries:
        if isinstance(row, dict) and str(row.get("split", "")).casefold() == "test":
            raise ValueError(f"Refusing Test split query {row.get('id')!r} in {queries_path}")
    require_queries_not_consumed(queries)  # D-12: a consumed Test ID relabelled as Dev

    official_ids = {
        line.strip()
        for line in official_ids_path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    gold_by_id = load_gold(ground_truth_path)
    gt_rows = {row["id"]: row for row in _read_json(ground_truth_path) if isinstance(row, dict) and row.get("id")}
    envelopes = _read_json(artifact_path)
    if not isinstance(envelopes, list):
        raise ValueError(f"Artifact must be a JSON list of envelopes: {artifact_path}")
    env_by_id = {row["query_id"]: row for row in envelopes if isinstance(row, dict) and row.get("query_id")}

    selected_ids = sorted(
        row["id"]
        for row in queries
        if isinstance(row, dict)
        and isinstance(row.get("id"), str)
        and row.get("split") == "dev"
        and row["id"] not in official_ids
        and gt_rows.get(row["id"], {}).get("review_status") == "source_checked"
        and bool(gold_by_id.get(row["id"]))
    )
    if not selected_ids:
        raise ValueError("No eligible source-checked Dev queries found outside official IDs.")
    test_labels = [qid for qid in selected_ids if str(gt_rows[qid].get("split", "")).casefold() == "test"]
    if test_labels:
        raise ValueError(f"Ground truth labels these queries as Test: {test_labels[:10]}")

    missing = [qid for qid in selected_ids if qid not in env_by_id]
    if missing:
        raise ValueError(f"Artifact missing Dev query IDs: {missing[:10]}")

    parent_by_chunk = _load_parent_clause_map(corpus_path, envelopes)
    cases = [
        {"query_id": qid, "rows": env_by_id[qid]["results"], "gold_ids": gold_by_id[qid]}
        for qid in selected_ids
    ]
    return cases, parent_by_chunk


def evaluate_lambda(
    cases: Sequence[dict[str, Any]],
    parent_by_chunk: dict[str, str],
    *,
    lam: float,
    confidence: ConfidenceConfig,
    base_mmr: MMRConfig,
    rerank_output_k: int,
    max_evidence: int,
) -> dict[str, Any]:
    """Compute Dev-45 offline MMR metrics for one lambda value."""
    mmr_cfg = MMRConfig(
        enabled=True,
        lambda_=lam,
        same_parent_weight=base_mmr.same_parent_weight,
        same_article_weight=base_mmr.same_article_weight,
        similarity=base_mmr.similarity,
    )
    strict_recalls: list[float] = []
    parent_recalls: list[float] = []
    distinct_parent_counts: list[int] = []
    changed_ids: list[str] = []
    abstained_ids: list[str] = []
    dropped_before_mmr_total = 0

    for case in cases:
        qid = case["query_id"]
        gold_ids: set[str] = case["gold_ids"]
        top_rows = list(case["rows"])[:rerank_output_k]
        decision = apply_confidence_threshold(top_rows, confidence)
        dropped_before_mmr_total += len(decision.dropped)
        if decision.status != "ok":
            abstained_ids.append(qid)
            strict_recalls.append(0.0)
            distinct_parent_counts.append(0)
            gold_parents = {parent_by_chunk[cid] for cid in gold_ids if cid in parent_by_chunk}
            if len(gold_parents) == len({parent_by_chunk.get(cid) for cid in gold_ids}) and gold_parents:
                parent_recalls.append(0.0)
            continue

        selection = select_evidence(decision.kept, mmr_cfg, max_evidence=max_evidence)
        selected = selection.selected
        selected_ids = [row["chunk_id"] for row in selected]
        prefix_ids = [row["chunk_id"] for row in decision.kept[:max_evidence]]
        if set(selected_ids) != set(prefix_ids):
            changed_ids.append(qid)

        strict_recalls.append(strict_match_recall_at_k(selected_ids, gold_ids, max_evidence))
        distinct_parents = {
            row.get("parent_id") for row in selected
            if isinstance(row.get("parent_id"), str) and row["parent_id"].strip()
        }
        distinct_parent_counts.append(len(distinct_parents))

        gold_parents = {parent_by_chunk[cid] for cid in gold_ids if cid in parent_by_chunk}
        selected_parents = [
            row.get("parent_clause_id") or parent_by_chunk.get(row["chunk_id"])
            for row in selected
        ]
        if (
            len(gold_ids) > 0
            and all(cid in parent_by_chunk for cid in gold_ids)
            and all(isinstance(pid, str) and pid.strip() for pid in selected_parents)
        ):
            parent_recalls.append(parent_match_recall_at_k(selected_parents, gold_parents))

    n = len(cases)
    return {
        "lambda": float(lam),
        "strict_match_recall_at_5": round(sum(strict_recalls) / n, 6),
        "parent_match_recall_at_5": (
            round(sum(parent_recalls) / len(parent_recalls), 6) if parent_recalls else None
        ),
        "avg_distinct_parents": round(sum(distinct_parent_counts) / n, 6),
        "changed_queries": len(changed_ids),
        "changed_query_ids": changed_ids,
        "abstained_queries": len(abstained_ids),
        "dropped_before_mmr_total": dropped_before_mmr_total,
        "dropped_before_mmr_avg": round(dropped_before_mmr_total / n, 6),
    }


def select_best_lambda(grid_results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Select lambda per spec section 6: highest Recall@5 >= baseline with distinct parents > baseline."""
    baseline = next((row for row in grid_results if row["lambda"] == 1.0), None)
    if baseline is None:
        raise ValueError("Lambda grid must include baseline lambda=1.0")

    eligible: list[dict[str, Any]] = []
    for row in grid_results:
        if row["lambda"] >= 1.0:
            continue
        strict_ok = row["strict_match_recall_at_5"] >= baseline["strict_match_recall_at_5"]
        parent_ok = (
            baseline["parent_match_recall_at_5"] is None
            or row["parent_match_recall_at_5"] is None
            or row["parent_match_recall_at_5"] >= baseline["parent_match_recall_at_5"]
        )
        diversity_ok = row["avg_distinct_parents"] > baseline["avg_distinct_parents"]
        if strict_ok and parent_ok and diversity_ok:
            eligible.append(row)

    if not eligible:
        return {
            "recommend_enable": False,
            "selected_lambda": None,
            "reason": "No lambda < 1.0 matched baseline Recall@5 while increasing distinct parents.",
        }

    best = max(
        eligible,
        key=lambda row: (
            row["strict_match_recall_at_5"],
            row["parent_match_recall_at_5"] if row["parent_match_recall_at_5"] is not None else -1.0,
            row["lambda"],
        ),
    )
    return {
        "recommend_enable": True,
        "selected_lambda": best["lambda"],
        "reason": (
            f"lambda={best['lambda']} achieved strict_match_recall@5={best['strict_match_recall_at_5']} "
            f"(baseline {baseline['strict_match_recall_at_5']}) and avg_distinct_parents="
            f"{best['avg_distinct_parents']} (baseline {baseline['avg_distinct_parents']})."
        ),
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Đánh giá lưới λ cho MMR trên Dev-45 (FR3.2)",
        "",
        f"- Thời điểm (UTC): `{report['created_at_utc']}`",
        f"- Commit: `{report['git_commit']}`",
        f"- Số câu Dev đánh giá: `{report['query_count']}` (SHA-256 danh sách ID: `{report['query_ids_sha256']}`)",
        f"- Artifact nguồn: `{report['artifact_path']}` (SHA-256: `{report['artifact_sha256']}`)",
        f"- Cấu hình: `rerank_output_k={report['rerank_output_k']}`, `max_evidence={report['max_evidence']}`, "
        f"`threshold_config_version={report['confidence']['threshold_config_version']}`",
        "",
        "| λ | Strict Recall@5 | Parent Recall@5 | Avg Distinct Parents | Changed Queries | Abstained | Dropped Before MMR |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in report["grid"]:
        parent_val = "N/A" if row["parent_match_recall_at_5"] is None else f"{row['parent_match_recall_at_5']:.4f}"
        lines.append(
            f"| {row['lambda']:.1f} | {row['strict_match_recall_at_5']:.4f} | {parent_val} | "
            f"{row['avg_distinct_parents']:.4f} | {row['changed_queries']} | {row['abstained_queries']} | "
            f"{row['dropped_before_mmr_total']} |"
        )
    decision = report["selection"]
    lines.extend([
        "",
        "## Kết luận chọn λ",
        "",
        f"- Khuyến nghị bật `mmr.enabled`: `{decision['recommend_enable']}`",
        f"- Giá trị `lambda` chọn: `{decision['selected_lambda']}`",
        f"- Lý do: {decision['reason']}",
        "",
    ])
    return "\n".join(lines)


def run_evaluation(
    *,
    artifact_path: Path = DEFAULT_ARTIFACT,
    queries_path: Path = DEFAULT_QUERIES,
    ground_truth_path: Path = DEFAULT_GROUND_TRUTH,
    official_ids_path: Path = DEFAULT_OFFICIAL_IDS,
    corpus_path: Path | None = DEFAULT_CORPUS,
    rerank_config_path: Path = DEFAULT_CONFIG_PATH,
    confidence_config_path: Path = DEFAULT_CONFIDENCE_CONFIG,
    lambdas: Sequence[float] = DEFAULT_LAMBDAS,
) -> dict[str, Any]:
    cases, parent_by_chunk = load_dev_eval_cases(
        artifact_path=artifact_path,
        queries_path=queries_path,
        ground_truth_path=ground_truth_path,
        official_ids_path=official_ids_path,
        corpus_path=corpus_path,
    )
    rerank_cfg = load_reranker_config(rerank_config_path)
    confidence_cfg = load_confidence_config(confidence_config_path)
    mmr_cfg = load_mmr_config(confidence_config_path)

    grid = [
        evaluate_lambda(
            cases,
            parent_by_chunk,
            lam=lam,
            confidence=confidence_cfg,
            base_mmr=mmr_cfg,
            rerank_output_k=rerank_cfg.rerank_output_k,
            max_evidence=rerank_cfg.max_evidence,
        )
        for lam in lambdas
    ]
    selection = select_best_lambda(grid)
    query_ids = [case["query_id"] for case in cases]
    return {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": _git_commit(),
        "artifact_path": _repo_path(artifact_path),
        "artifact_sha256": _normalized_file_sha256(artifact_path),
        "query_count": len(query_ids),
        "query_ids": query_ids,
        "query_ids_sha256": _canonical_sha256(query_ids),
        "rerank_output_k": rerank_cfg.rerank_output_k,
        "max_evidence": rerank_cfg.max_evidence,
        "confidence": confidence_cfg.describe(),
        "mmr_base": mmr_cfg.describe(),
        "grid": grid,
        "selection": selection,
    }


def _parse_lambdas(raw: str) -> tuple[float, ...]:
    values = tuple(float(part.strip()) for part in raw.split(",") if part.strip())
    if not values or any(not 0.0 <= v <= 1.0 for v in values):
        raise ValueError("--lambdas must be comma-separated numbers in [0, 1]")
    if 1.0 not in values:
        raise ValueError("--lambdas must include baseline 1.0")
    return values


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, default=DEFAULT_ARTIFACT)
    parser.add_argument("--queries", type=Path, default=DEFAULT_QUERIES)
    parser.add_argument("--ground-truth", type=Path, default=DEFAULT_GROUND_TRUTH)
    parser.add_argument("--official-ids", type=Path, default=DEFAULT_OFFICIAL_IDS)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--rerank-config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--confidence-config", type=Path, default=DEFAULT_CONFIDENCE_CONFIG)
    parser.add_argument("--lambdas", default=",".join(str(v) for v in DEFAULT_LAMBDAS))
    parser.add_argument("--output-json", type=Path, default=DEFAULT_OUTPUT_JSON)
    parser.add_argument("--output-md", type=Path, default=DEFAULT_OUTPUT_MD)
    args = parser.parse_args(argv)

    try:
        lambdas = _parse_lambdas(args.lambdas)
        report = run_evaluation(
            artifact_path=args.artifact,
            queries_path=args.queries,
            ground_truth_path=args.ground_truth,
            official_ids_path=args.official_ids,
            corpus_path=args.corpus,
            rerank_config_path=args.rerank_config,
            confidence_config_path=args.confidence_config,
            lambdas=lambdas,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"MMR Dev evaluation failed: {exc}", file=sys.stderr)
        return 1

    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_md.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.output_md.write_text(render_markdown(report), encoding="utf-8")
    print(f"Evaluated {report['query_count']} Dev queries across {len(report['grid'])} lambdas.")
    print(f"Recommendation: enable={report['selection']['recommend_enable']} lambda={report['selection']['selected_lambda']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
