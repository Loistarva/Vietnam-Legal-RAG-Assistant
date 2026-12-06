"""Evaluate the MMR lambda grid offline on a Dev v2 Positive rerank dump."""
from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import mean
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reranking.confidence import (
    DEFAULT_CONFIDENCE_CONFIG, ConfidenceDecision, apply_confidence_threshold, load_confidence_config,
    load_mmr_config,
)
from reranking.mmr import MMRConfig, select_evidence
from reranking.reranker import DEFAULT_CONFIG_PATH, load_reranker_config
from scripts.evaluate_mmr_dev import (
    DEFAULT_LAMBDAS, _canonical_sha256, _git_commit, _normalized_file_sha256, _parse_lambdas,
    _repo_path, reject_test_path, select_best_lambda,
)
from scripts.run_corpus_v3_dev_regression import (
    _check_dev_id, _check_dev_path, _eval_ranking, _load_manifest, _read_jsonl,
)

DEFAULT_DEV_POS = ROOT / "data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl"
DEFAULT_STAGING_DIR = ROOT / "data/staging/corpus_v3_20261130"


def _index_dev_rows(path: Path, id_field: str) -> dict[str, dict[str, Any]]:
    indexed = {}
    for row in _read_jsonl(path):
        qid = row.get(id_field)
        _check_dev_id(qid)
        if qid in indexed:
            raise ValueError(f"Duplicate {qid!r} in {path}")
        indexed[qid] = row
    return indexed


def _mmr_row(row: dict[str, Any]) -> dict[str, Any]:
    # Prefix IDs so MMR's tokenizer retains short numbers. Punctuation represents
    # a nonblank original chunk whose normalized token set was empty.
    token_text = " ".join(f"t{token}" for token in row["mmr_token_ids"])
    return {**row, "chunk_text": token_text or "."}


def _evaluate_lambda(
    cases: Sequence[tuple[str, str, list[dict[str, Any]], ConfidenceDecision]],
    manifest: dict[str, dict[str, str]], config: MMRConfig, max_evidence: int,
) -> dict[str, Any]:
    citation_recalls = defaultdict(list)
    doc_recalls = []
    parent_counts = []
    changed_ids = []
    abstained = dropped = 0
    for qid, group, gold, decision in cases:
        dropped += len(decision.dropped)
        selected = []
        if decision.status == "ok":
            selected = select_evidence(decision.kept, config, max_evidence=max_evidence).selected
            if [row["chunk_id"] for row in selected] != [row["chunk_id"] for row in decision.kept[:max_evidence]]:
                changed_ids.append(qid)
        else:
            abstained += 1
        metrics = _eval_ranking(selected, gold, manifest, ks=(5,))
        citation_recalls[group].append(metrics["cit_recall@5"])
        doc_recalls.append(metrics["doc_recall@5"])
        parent_counts.append(len({row["parent_id"] for row in selected if (row.get("parent_id") or "").strip()}))

    return {
        "lambda": config.lambda_,
        "cit_recall@5": mean(value for values in citation_recalls.values() for value in values),
        "doc_recall@5": mean(doc_recalls),
        "avg_distinct_parents": mean(parent_counts),
        "changed_queries": len(changed_ids),
        "changed_query_ids": changed_ids,
        "abstained_queries": abstained,
        "dropped_before_mmr_total": dropped,
        "by_domain_group": {group: mean(values) for group, values in sorted(citation_recalls.items())},
    }


def run_evaluation(
    *, dump: Path, dev_pos: Path = DEFAULT_DEV_POS, staging_dir: Path = DEFAULT_STAGING_DIR,
    confidence_config: Path = DEFAULT_CONFIDENCE_CONFIG, rerank_config: Path = DEFAULT_CONFIG_PATH,
    lambdas: Sequence[float] = DEFAULT_LAMBDAS,
) -> dict[str, Any]:
    for path in (dump, dev_pos, staging_dir / "corpus_final_manifest.csv", confidence_config, rerank_config):
        _check_dev_path(path)
        reject_test_path(path)
    records = _index_dev_rows(dump, "query_id")
    gold_rows = _index_dev_rows(dev_pos, "id")
    if not records:
        raise ValueError("Empty Dev v2 rerank dump")
    missing = records.keys() - gold_rows.keys()
    if missing:
        raise ValueError(f"Missing Dev v2 gold for {sorted(missing)}")

    manifest = _load_manifest(staging_dir)
    reranker = load_reranker_config(rerank_config)
    confidence = load_confidence_config(confidence_config)
    mmr = load_mmr_config(confidence_config)
    cases = []
    query_ids = sorted(records)
    for qid in query_ids:
        record = records[qid]
        rows = [_mmr_row(row) for row in record["rows"][:reranker.rerank_output_k]]
        decision = apply_confidence_threshold(rows, confidence)
        cases.append((qid, record["domain_group"], gold_rows[qid]["gold_citations"], decision))

    grid = [
        _evaluate_lambda(cases, manifest, replace(mmr, enabled=True, lambda_=lam), reranker.max_evidence)
        for lam in lambdas
    ]
    # The v2 gold is citation-based. Section 6 compares its recall and parent diversity.
    selection = select_best_lambda([
        {**row, "strict_match_recall_at_5": row["cit_recall@5"], "parent_match_recall_at_5": None}
        for row in grid
    ])
    return {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": _git_commit(),
        "dump_path": _repo_path(dump),
        "dump_sha256": _normalized_file_sha256(dump),
        "query_ids_sha256": _canonical_sha256(query_ids),
        "query_count": len(query_ids),
        "query_ids": query_ids,
        "rerank_output_k": reranker.rerank_output_k,
        "max_evidence": reranker.max_evidence,
        "threshold_config_version": confidence.threshold_config_version,
        "confidence": confidence.describe(),
        "mmr_base": mmr.describe(),
        "grid": grid,
        "selection": selection,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Đánh giá lưới λ cho MMR trên Dev v2 Positive (FR3.2)", "",
        f"- Thời điểm (UTC) `{report['created_at_utc']}`",
        f"- Commit `{report['git_commit']}`",
        f"- Số câu Dev v2 được đánh giá: {report['query_count']} (SHA-256 danh sách ID: `{report['query_ids_sha256']}`)",
        f"- Tệp nguồn `{report['dump_path']}` (SHA-256: `{report['dump_sha256']}`)",
        f"- Cấu hình `rerank_output_k={report['rerank_output_k']}`, `max_evidence={report['max_evidence']}`, "
        f"`threshold_config_version={report['threshold_config_version']}`", "",
        "| λ | Recall@5 trích dẫn | Recall@5 văn bản | Số đoạn cha khác nhau trung bình "
        "| Số câu đổi bằng chứng | Số câu từ chối | Số kết quả bị loại trước MMR |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in report["grid"]:
        lines.append(
            f"| {row['lambda']} | {row['cit_recall@5']:.4f} | {row['doc_recall@5']:.4f} | "
            f"{row['avg_distinct_parents']:.4f} | {row['changed_queries']} | {row['abstained_queries']} | "
            f"{row['dropped_before_mmr_total']} |"
        )
    lines.extend(["", "## Recall@5 trích dẫn theo nhóm lĩnh vực", "",
                  "| λ | Nhóm lĩnh vực | Recall@5 trích dẫn |", "| --- | --- | ---: |"])
    for row in report["grid"]:
        for group, recall in row["by_domain_group"].items():
            lines.append(f"| {row['lambda']} | {group} | {recall:.4f} |")
    chosen = report["selection"]["selected_lambda"]
    lines.extend(["", "## Kết luận chọn λ", ""])
    if chosen is None:
        lines.append("Giữ `mmr.enabled=false`. Không có λ < 1 nào vừa giữ được Recall@5 trích dẫn "
                     "của λ = 1 vừa tăng số đoạn cha khác nhau trung bình.")
    else:
        lines.append(f"Khuyến nghị `mmr.enabled=true` với λ = {chosen}. Giá trị này đạt Recall@5 trích dẫn "
                     "cao nhất trong các phương án đạt ngưỡng. Khi bằng điểm, chọn λ lớn hơn.")
    return "\n".join([*lines, ""])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dump", type=Path, required=True)
    parser.add_argument("--dev-pos", type=Path, default=DEFAULT_DEV_POS)
    parser.add_argument("--staging-dir", type=Path, default=DEFAULT_STAGING_DIR)
    parser.add_argument("--confidence-config", type=Path, default=DEFAULT_CONFIDENCE_CONFIG)
    parser.add_argument("--rerank-config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--lambdas", type=_parse_lambdas, default=DEFAULT_LAMBDAS)
    parser.add_argument("--output-json", type=Path, default=ROOT / "reports/sprint14/mmr_dev_v2_selection.json")
    parser.add_argument("--output-md", type=Path, default=ROOT / "reports/sprint14/mmr_dev_v2_selection.md")
    args = parser.parse_args(argv)
    report = run_evaluation(dump=args.dump, dev_pos=args.dev_pos, staging_dir=args.staging_dir,
                            confidence_config=args.confidence_config, rerank_config=args.rerank_config,
                            lambdas=args.lambdas)
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_md.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.output_md.write_text(render_markdown(report), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
