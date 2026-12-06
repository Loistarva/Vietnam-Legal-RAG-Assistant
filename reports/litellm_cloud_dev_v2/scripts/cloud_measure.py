"""Paired Dev v2 measurement for the LiteLLM cloud tier (FR6.3 demo path).

Same precomputed Top-10 evidence (Run B Dev v2 artifact, Corpus v3), same pipeline configs as the
demo API; only the generator changes: Qwen 2.5 7B called directly, or the LiteLLM proxy chain
(cloud -> Qwen 7B -> Qwen 3B). Run with cwd = the repo worktree. Dev only (D-12), never Test.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path
from statistics import mean, median

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))

from evaluation.metrics import evaluate_answer_run  # noqa: E402
from orchestration.rag_pipeline import build_pipeline  # noqa: E402
from reranking.pipeline import load_retrieval_settings  # noqa: E402
from orchestration.rag_pipeline import DEFAULT_RETRIEVAL_CONFIG  # noqa: E402
from scripts.evaluate_mmr_dev_v2 import DEFAULT_DEV_POS  # noqa: E402
from scripts.run_mmr_dev_v2_run_b import clause_gold, index_rows, jsonl  # noqa: E402


def pick_ids(path: Path, n: int, seed: int) -> list[str]:
    ids = [line.strip() for line in path.read_text(encoding="utf-8").split() if line.strip()]
    return sorted(random.Random(seed).sample(ids, n)) if n < len(ids) else ids


def make_generator(kind: str, client_config: str | None):
    if kind == "qwen":
        return None  # build_pipeline default: QwenGateway straight to Ollama
    from model_gateway.openai_compatible import OpenAICompatibleGateway, load_litellm_client_config
    return OpenAICompatibleGateway(os.environ["LEGAL_RAG_LITELLM_URL"], load_litellm_client_config(client_config),
                                   api_key=os.environ.get("LEGAL_RAG_LITELLM_API_KEY"))


def run_one(pipeline, item, truth):
    qid = item["id"]
    started = time.perf_counter()
    try:
        run = pipeline.run(query_id=qid, query=item["question"], as_of_date=item["as_of_date"],
                           as_of_date_source="benchmark")
    except Exception as exc:  # recorded, not hidden
        return {"query_id": qid, "status": "ERROR", "error_type": type(exc).__name__, "error": str(exc)[:300],
                "latency_ms": (time.perf_counter() - started) * 1000}
    rec = run.record.model_dump(mode="json")
    [score] = evaluate_answer_run([rec], [truth], run="B")["per_question"]
    return {"query_id": qid, "status": "SUCCESS", "grounding_status": rec["grounding_status"],
            "abstained": rec["abstained"], "abstention_reason": rec["abstention_reason"],
            "model": rec["model"], "fallback_status": rec["fallback_status"], "llm_calls": rec["llm_calls"],
            "latency_ms": rec["latency_ms"], "latency_breakdown": rec["latency_breakdown"],
            "token_usage": rec["token_usage"], "done_reason": rec["done_reason"],
            "citations": rec["citations"], "answer": rec["answer"],
            "citation_scores": score if "citation_recall" in score else None}


def summary(rows):
    ok = [r for r in rows if r["status"] == "SUCCESS"]
    scored = [r["citation_scores"] for r in ok if r["citation_scores"]]
    lat = [r["latency_ms"] for r in ok]
    models = {}
    for r in ok:
        models[f'{r["model"]}|{r["fallback_status"]}'] = models.get(f'{r["model"]}|{r["fallback_status"]}', 0) + 1
    return {"n": len(rows), "errors": len(rows) - len(ok),
            "gate_pass": sum(r["grounding_status"] == "PASS" for r in ok),
            "abstained": sum(bool(r["abstained"]) for r in ok),
            "citation_scored": len(scored),
            "citation_recall": mean(s["citation_recall"] for s in scored) if scored else None,
            "citation_precision": mean(s["citation_precision"] for s in scored) if scored else None,
            "latency_ms_median": median(lat) if lat else None, "latency_ms_mean": mean(lat) if lat else None,
            "served_models": models}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--generator", choices=("qwen", "litellm"), required=True)
    p.add_argument("--client-config")
    p.add_argument("--artifact", type=Path, required=True)
    p.add_argument("--ids-file", type=Path, required=True)
    p.add_argument("--n", type=int, default=50)
    p.add_argument("--seed", type=int, default=20261207)
    p.add_argument("--sleep", type=float, default=0.0, help="Pause between questions (free-tier RPM)")
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()

    gold = index_rows(jsonl(DEFAULT_DEV_POS), "id")
    ids = pick_ids(args.ids_file, args.n, args.seed)
    settings = load_retrieval_settings(DEFAULT_RETRIEVAL_CONFIG)
    truth = clause_gold(ROOT / settings["corpus_path"], gold, ids)
    pipeline = build_pipeline(precomputed=args.artifact, generator=make_generator(args.generator, args.client_config))
    done = {}
    if args.output.exists():
        done = {r["query_id"]: r for r in map(json.loads, args.output.read_text(encoding="utf-8").splitlines()) if r}
    with args.output.open("a", encoding="utf-8") as out:
        for i, qid in enumerate(ids):
            if qid in done and done[qid]["status"] == "SUCCESS":
                continue
            row = run_one(pipeline, gold[qid], truth[qid])
            done[qid] = row
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            print(f'{i + 1}/{len(ids)} {qid} {row["status"]} {row.get("grounding_status")} '
                  f'{row.get("model")} {row.get("fallback_status")} {row["latency_ms"] / 1000:.1f}s', flush=True)
            if args.sleep:
                time.sleep(args.sleep)
    rows = [done[q] for q in ids if q in done]
    result = {"generator": args.generator, "client_config": args.client_config, "ids": ids, "summary": summary(rows)}
    args.output.with_suffix(".summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=1),
                                                        encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
