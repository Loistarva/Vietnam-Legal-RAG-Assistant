#!/usr/bin/env python3
"""Sweep the Confidence Threshold Filter on Dev v2 (Corpus v3, SRS 2.4.0 D-22).

Reads the per-query details written by ``scripts/run_corpus_v3_dev_regression.py`` for a corpus
release (Hybrid Top-50 -> ``bge-reranker-v2-m3``) and the Dev v2 Positive gold. Only Dev v2 IDs
(``V2_DEV_``) are accepted; Test v2 is never read.

For each ``min_top1_score`` the script reports:

* positives rejected although a gold citation is in the reranked Top-5 (a real loss), and
  positives rejected after retrieval already missed (rejection is harmless there), per group;
* negatives rejected by the filter alone, per ``negative_category``; ``insufficient_facts``
  questions should be asked back (BO-04), so rejecting them is a loss;
* for each ``min_evidence_score``, positives whose gold rows (same ``doc_key`` and Article) in
  the Top-5 are all dropped by the evidence floor.

Usage::

    python scripts/calibrate_confidence_dev_v2.py \
        --details-dir reports/corpus_releases/corpus_20261204_4ae872b21b54_dev_v2 \
        --output reports/retrieval/confidence_calibration_dev_v2/sweep.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GOLD = ROOT / "data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl"
TOP1_GRID = (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.7)
EVIDENCE_GRID = (0.05, 0.1, 0.15, 0.2, 0.3)
CLARIFY_CATEGORY = "insufficient_facts"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def ids_sha256(rows: list[dict[str, Any]]) -> str:
    return hashlib.sha256("\n".join(sorted(row["id"] for row in rows)).encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def repo_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def require_dev(rows: list[dict[str, Any]], label: str) -> None:
    bad = [row["id"] for row in rows if not str(row.get("id", "")).startswith("V2_DEV_")]
    if bad:
        raise SystemExit(f"{label}: chỉ nhận ID Dev v2 (V2_DEV_), gặp {bad[:5]}")


def gold_hit_at_5(row: dict[str, Any]) -> bool:
    return row["rerank_metrics"]["cit_hit@5"] > 0


def sweep_top1(positives: list[dict[str, Any]], negatives: list[dict[str, Any]], threshold: float) -> dict[str, Any]:
    rejected = [row for row in positives if (row["top1_rerank_score"] or 0.0) < threshold]
    lost = [row for row in rejected if gold_hit_at_5(row)]
    negatives_rejected = Counter(row["negative_category"] for row in negatives
                                 if (row["top1_rerank_score"] or 0.0) < threshold)
    return {
        "min_top1_score": threshold,
        "positive_rejected_gold_in_top5": len(lost),
        "positive_rejected_gold_in_top5_ids": [row["id"] for row in lost],
        "positive_rejected_retrieval_missed": len(rejected) - len(lost),
        "positive_rejected_gold_in_top5_by_group": dict(Counter(row["domain_group"] for row in lost)),
        "negative_rejected_by_category": dict(negatives_rejected),
        "clarification_lost": negatives_rejected.get(CLARIFY_CATEGORY, 0),
    }


def sweep_evidence(positives: list[dict[str, Any]], gold: dict[str, set[tuple[str, str]]],
                   min_top1: float, floor: float) -> dict[str, Any]:
    dropped = []
    for row in positives:
        if (row["top1_rerank_score"] or 0.0) < min_top1:
            continue
        hits = [doc for doc in row["top5_docs"] if (doc["doc_key"], doc["article"]) in gold[row["id"]]]
        if hits and all(doc["score"] < floor for doc in hits):
            dropped.append(row["id"])
    return {"min_top1_score": min_top1, "min_evidence_score": floor, "gold_dropped": len(dropped),
            "gold_dropped_ids": dropped}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--details-dir", type=Path, required=True)
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--selected-top1", type=float, default=0.3)
    args = parser.parse_args(argv)

    pos_path = args.details_dir / "dev_positive_details.jsonl"
    neg_path = args.details_dir / "dev_negative_details.jsonl"
    positives, negatives, gold_rows = read_jsonl(pos_path), read_jsonl(neg_path), read_jsonl(args.gold)
    for rows, label in ((positives, "positive"), (negatives, "negative"), (gold_rows, "gold")):
        require_dev(rows, label)
    gold = {row["id"]: {(c["doc_key"], str(c.get("article", ""))) for c in row["gold_citations"]}
            for row in gold_rows}
    missing = sorted({row["id"] for row in positives} - set(gold))
    if missing:
        raise SystemExit(f"Thiếu gold cho {missing[:5]}")

    report = {
        "inputs": {
            "positive_details": {"path": repo_path(pos_path), "sha256": file_sha256(pos_path),
                                 "count": len(positives), "ids_sha256": ids_sha256(positives)},
            "negative_details": {"path": repo_path(neg_path), "sha256": file_sha256(neg_path),
                                 "count": len(negatives), "ids_sha256": ids_sha256(negatives)},
            "gold": {"path": repo_path(args.gold), "sha256": file_sha256(args.gold)},
        },
        "positive_gold_in_top5": sum(gold_hit_at_5(row) for row in positives),
        "negative_by_category": dict(Counter(row["negative_category"] for row in negatives)),
        "top1_sweep": [sweep_top1(positives, negatives, t) for t in TOP1_GRID],
        "evidence_sweep": [sweep_evidence(positives, gold, args.selected_top1, f) for f in EVIDENCE_GRID],
        "scores": {
            "positive_gold_in_top5_lowest": sorted(
                (row["top1_rerank_score"], row["id"]) for row in positives if gold_hit_at_5(row))[:8],
            "negative": {cat: sorted((row["top1_rerank_score"], row["id"]) for row in negatives
                                     if row["negative_category"] == cat)
                         for cat in sorted({row["negative_category"] for row in negatives})},
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for row in report["top1_sweep"]:
        print(row["min_top1_score"], row["positive_rejected_gold_in_top5"],
              row["positive_rejected_retrieval_missed"], row["negative_rejected_by_category"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
