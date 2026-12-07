#!/usr/bin/env python3
"""Measure one native Ollama model on the precomputed Dev Run B pipeline (FR6.3)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.metrics import evaluate_answer_run
from model_gateway.llm_gateway import DEFAULT_CONFIG_PATH, QwenGateway
from orchestration.rag_pipeline import RAGPipeline, build_pipeline
from scripts import run_rag_batch as batch

DEV45_SELECTION = ROOT / "reports/sprint14/mmr_dev_selection.json"
GOLD = ROOT / "data/benchmark/ground_truth.json"
DEFAULT_PRECOMPUTED = ROOT / "retrieval/results/dev_hybrid_reranker.json"
RUNNER = "scripts.run_fallback_tier_dev:run_rag_with_model"
_model: str | None = None
_precomputed = DEFAULT_PRECOMPUTED


@lru_cache(maxsize=1)
def _pipeline(model: str, precomputed: Path) -> RAGPipeline:
    config = QwenGateway.load_config(DEFAULT_CONFIG_PATH).model_copy(update={"model": model})
    return build_pipeline(precomputed=precomputed, generator=QwenGateway(config))


def run_rag_with_model(query: Mapping[str, Any]) -> dict[str, Any]:
    if _model is None:
        raise ValueError("Cần chỉ định model Ollama bằng --model.")
    result = _pipeline(_model, _precomputed).run(
        query_id=query["query_id"], query=query["query"],
        as_of_date=query["as_of_date"], as_of_date_source="benchmark",
    )
    return result.record.model_dump(mode="json")


def _default_input(output_dir: Path) -> Path:
    ids = json.loads(DEV45_SELECTION.read_text(encoding="utf-8"))["query_ids"]
    if len(ids) != 45 or len(set(ids)) != 45:
        raise ValueError(f"Danh sách Dev-45 trong {DEV45_SELECTION} phải có đúng 45 ID khác nhau.")
    path = output_dir / "dev45_ids.txt"
    contents = "\n".join(ids) + "\n"
    output_dir.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_text(encoding="utf-8") != contents:
            raise ValueError(f"Danh sách ID đã thay đổi tại {path}. Hãy dùng thư mục kết quả mới.")
    else:
        path.write_text(contents, encoding="utf-8", newline="\n")
    return path


def _summary(results_path: Path, model: str, digest: str | None, failed: int) -> dict[str, Any]:
    with results_path.open(encoding="utf-8") as stream:
        records = [json.loads(line) for line in stream if line.strip()]
    gold = [row for row in batch.load_benchmark(GOLD) if row["split"] == "dev"]
    metrics = evaluate_answer_run(records, gold, run="B")
    evaluated = metrics["num_questions"]
    passes = sum(row["result"]["grounding_status"] == "PASS" for row in records)
    return {
        "model": model,
        "model_digest": digest,
        "num_questions": evaluated + failed,
        "evaluated_questions": evaluated,
        "error_count": failed,
        "gate_pass_rate": passes / evaluated if evaluated else None,
        "non_vietnamese_answer_rate": metrics["non_vietnamese_answer_rate"],
        "citation_precision": metrics.get("citation_precision"),
        "citation_recall": metrics.get("citation_recall"),
        "latency_ms": {key: metrics["latency_ms"][key] for key in ("p50", "p95")},
    }


def main(argv: Sequence[str] | None = None) -> int:
    global _model, _precomputed
    parser = argparse.ArgumentParser(description="Đo chất lượng một model Ollama trên Dev-45 qua Run B.")
    parser.add_argument("--model", required=True, type=str.strip)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--precomputed", type=Path, default=DEFAULT_PRECOMPUTED)
    parser.add_argument("--input", type=Path, help="File ID Dev dạng .txt hoặc .jsonl.")
    args = parser.parse_args(argv)
    if not args.model:
        parser.error("--model phải có tên model Ollama.")
    output_dir = args.output_dir.resolve()
    results_path = output_dir / "results.jsonl"
    manifest_path = output_dir / "run_manifest.json"
    try:
        input_path = args.input.resolve() if args.input else _default_input(output_dir)
        queries, errors, _ = batch.prepare_batch(input_path, batch.DEFAULT_BENCHMARK)
        if errors:
            for error in errors:
                print(error.message, file=sys.stderr)
            return 1

        _model, _precomputed = args.model, args.precomputed.resolve()
        _pipeline.cache_clear()
        pipeline = _pipeline(_model, _precomputed)
        # QwenGateway probes /api/tags at construction and leaves the digest null on failure.
        digest = pipeline.generator.model_digest
        runtime = {**pipeline.generator.config.model_dump(), "model_digest": digest}
        # The shared manifest builder reads the artifact path from RAG_PRECOMPUTED.
        previous = os.environ.get("RAG_PRECOMPUTED")
        os.environ["RAG_PRECOMPUTED"] = str(_precomputed)
        try:
            expected = batch.build_run_manifest(input_path, batch.DEFAULT_BENCHMARK, RUNNER, results_path, runtime)
        finally:
            if previous is None:
                del os.environ["RAG_PRECOMPUTED"]
            else:
                os.environ["RAG_PRECOMPUTED"] = previous
        manifest = batch.prepare_run_manifest(manifest_path, expected, results_path)
        writer = batch.JsonlWriter(results_path, output_dir / "errors.jsonl")
        counts = batch.execute_batch(queries, run_rag_with_model, writer)
        failed = counts["failed"]
        manifest.update(counts, valid_queries=len(queries), invalid_records=0,
                        status="FAILED" if failed else "SUCCESS",
                        finished_at_utc=datetime.now(timezone.utc).isoformat())
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary = _summary(results_path, _model, digest, failed)
        (output_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        if failed:
            print(f"Model {_model} gặp lỗi ở {failed} câu. Xem {writer.errors_path}.", file=sys.stderr)
        return int(bool(failed))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
