"""Run 4 retrieval baselines (BM25, Dense, Hybrid RRF, Hybrid + Reranker + MMR) on Corpus v3 / Dev v2.

Strictly restricted to Dev v2 Positive (300 queries) to honor D-12 (Test v2 is consumed and never re-run).
Writes all outputs to a new directory without modifying any historical/official results.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import time
from typing import Any, Sequence

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from embedding.dense_retriever import DenseRetriever
from embedding.vector_store import LegalVectorStore, chunk_file_sha256
from evaluation.metrics import (
    BOOTSTRAP_CONFIDENCE_LEVEL,
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    _bootstrap_mean_confidence_interval,
    _percentile,
)
from reranking.confidence import apply_confidence_threshold, load_confidence_config, load_mmr_config
from reranking.mmr import select_evidence
from reranking.reranker import build_reranker, load_reranker_config
from retrieval.hybrid_retriever import (
    ElasticsearchBM25Retriever,
    HybridRetriever,
    HybridSearchConfig,
)
from retrieval.settings import load_settings
from retrieval.temporal import effective_period, is_effective_at
from scripts.run_corpus_v3_dev_regression import (
    _ExactQdrantMatrixDense,
    _check_dev_path,
    _citation_matches_hit,
    _hit_doc_key,
    _load_manifest,
    _percentile as _latency_percentile,
    _read_jsonl,
)

METHODS = ("bm25", "dense", "hybrid", "hybrid_reranker", "hybrid_reranker_mmr")
MAIN_METRICS_AT_5 = (
    "cit_recall@5",
    "doc_recall@5",
    "cit_hit@5",
    "cit_mrr@5",
    "cit_ndcg@5",
)
MAIN_METRICS_AT_10 = (
    "cit_recall@10",
    "doc_recall@10",
    "cit_hit@10",
    "cit_mrr@10",
    "doc_mrr@10",
    "cit_ndcg@10",
    "cit_precision@10",
)


def _check_dev_pos_rows(rows: list[dict[str, Any]]) -> None:
    seen: set[str] = set()
    for line, row in enumerate(rows, start=1):
        qid, split = row.get("id"), row.get("split")
        if split != "dev":
            raise ValueError(f"Row {line} ({qid!r}): split {split!r}, expected 'dev'")
        if not isinstance(qid, str) or not qid.startswith("V2_DEV_POS_"):
            raise ValueError(f"Row {line}: expected a V2_DEV_POS_ query ID, got {qid!r}")
        if qid in seen:
            raise ValueError(f"Duplicate query ID: {qid}")
        seen.add(qid)


def _eval_full_ranking(
    hits: Sequence[dict[str, Any]],
    gold_citations: list[dict[str, Any]],
    manifest: dict[str, dict[str, str]],
    ks: tuple[int, ...] = (5, 10, 50),
) -> dict[str, float]:
    gold_docs = {str(c["doc_key"]).strip() for c in gold_citations if c.get("doc_key")}
    out: dict[str, float] = {}

    for k in ks:
        top = hits[:k]
        matched_cits = sum(
            1 for c in gold_citations if any(_citation_matches_hit(c, h, manifest) for h in top)
        )
        matched_docs = sum(1 for dk in gold_docs if any(_hit_doc_key(h) == dk for h in top))
        out[f"cit_recall@{k}"] = matched_cits / len(gold_citations) if gold_citations else 0.0
        out[f"cit_hit@{k}"] = 1.0 if matched_cits > 0 else 0.0
        out[f"doc_recall@{k}"] = matched_docs / len(gold_docs) if gold_docs else 0.0
        out[f"doc_hit@{k}"] = 1.0 if matched_docs > 0 else 0.0

        # Citation-level MRR@k and Doc-level MRR@k
        cit_rr = 0.0
        doc_rr = 0.0
        for rank, h in enumerate(top, start=1):
            if cit_rr == 0.0 and any(_citation_matches_hit(c, h, manifest) for c in gold_citations):
                cit_rr = 1.0 / rank
            if doc_rr == 0.0 and _hit_doc_key(h) in gold_docs:
                doc_rr = 1.0 / rank
        out[f"cit_mrr@{k}"] = cit_rr
        out[f"doc_mrr@{k}"] = doc_rr

        # Citation-level nDCG@k: credit each distinct gold citation at its first matching rank
        # so repeated chunks from the same article never push nDCG above 1.0.
        seen_gold_idx: set[int] = set()
        dcg = 0.0
        for rank, h in enumerate(top, start=1):
            newly_matched = [
                gi
                for gi, c in enumerate(gold_citations)
                if gi not in seen_gold_idx and _citation_matches_hit(c, h, manifest)
            ]
            if newly_matched:
                seen_gold_idx.update(newly_matched)
                dcg += len(newly_matched) / math.log2(rank + 1)
        ideal_slots = min(len(gold_citations), k)
        idcg = sum(1.0 / math.log2(r + 1) for r in range(1, ideal_slots + 1)) if ideal_slots else 0.0
        out[f"cit_ndcg@{k}"] = min(1.0, dcg / idcg) if idcg > 0.0 else 0.0

        # Relevant-chunk Precision@k
        rel_chunks = sum(
            1 for h in top if any(_citation_matches_hit(c, h, manifest) for c in gold_citations)
        )
        out[f"cit_precision@{k}"] = rel_chunks / float(k)

    return out


def _temporal_stats(
    hits: Sequence[dict[str, Any]], as_of_date: str, top_k: int = 10
) -> tuple[int, int, int]:
    """Return (violations, checked, missing_date_metadata) over top_k hits."""
    violations = checked = missing = 0
    for h in hits[:top_k]:
        meta = h.get("metadata") or h
        if effective_period(meta) == (None, None):
            missing += 1
            continue
        checked += 1
        if not is_effective_at(meta, as_of_date):
            violations += 1
    return violations, checked, missing


def _summarize_method(
    per_question: list[dict[str, Any]],
    metric_keys: Sequence[str],
    seed: int = BOOTSTRAP_SEED,
) -> tuple[dict[str, float], dict[str, dict[str, Any]]]:
    averages: dict[str, float] = {}
    cis: dict[str, dict[str, Any]] = {}
    rng = random.Random(seed)
    for key in metric_keys:
        vals = [row["metrics"][key] for row in per_question]
        averages[key] = round(sum(vals) / len(vals), 4) if vals else 0.0
        ci = _bootstrap_mean_confidence_interval(vals, rng)
        cis[key] = {
            "lower": round(float(ci["lower"]), 4) if ci["lower"] is not None else None,
            "upper": round(float(ci["upper"]), 4) if ci["upper"] is not None else None,
            "num_questions": ci["num_questions"],
        }
    return averages, cis


def _paired_bootstrap(
    rows_a: Sequence[dict[str, Any]],
    rows_b: Sequence[dict[str, Any]],
    metric: str,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    map_a = {r["id"]: r["metrics"][metric] for r in rows_a}
    map_b = {r["id"]: r["metrics"][metric] for r in rows_b}
    if map_a.keys() != map_b.keys():
        raise ValueError("Paired comparison requires identical query ID sets.")
    diffs = [map_b[qid] - map_a[qid] for qid in sorted(map_a)]
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(rng.choices(diffs, k=n)) / n for _ in range(resamples))
    alpha = (1.0 - BOOTSTRAP_CONFIDENCE_LEVEL) / 2.0
    return {
        "mean_difference": round(sum(diffs) / n, 4),
        "lower": round(_percentile(means, alpha), 4),
        "upper": round(_percentile(means, 1.0 - alpha), 4),
        "better": sum(d > 0 for d in diffs),
        "worse": sum(d < 0 for d in diffs),
        "tied": sum(d == 0 for d in diffs),
        "num_questions": n,
    }


def _git_sha() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO, check=True, capture_output=True, text=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Corpus v3 Dev v2 4-method retrieval baseline")
    ap.add_argument("--chunks", type=Path, default=None)
    ap.add_argument("--es-url", type=str, default=os.getenv("ELASTICSEARCH_URL", "http://127.0.0.1:9200"))
    ap.add_argument("--es-index", type=str, default=None)
    ap.add_argument("--qdrant-url", type=str, default=os.getenv("QDRANT_URL", "http://127.0.0.1:6333"))
    ap.add_argument("--qdrant-collection", type=str, default=None)
    ap.add_argument("--staging-dir", type=Path, default=REPO / "data/staging/corpus_v3_20261130")
    ap.add_argument("--dev-pos", type=Path, default=REPO / "data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()

    _check_dev_path(args.dev_pos)
    if "test" in args.dev_pos.name.lower():
        raise ValueError(f"Refusing Test split input: {args.dev_pos}")
    dev_pos = _read_jsonl(args.dev_pos)
    _check_dev_pos_rows(dev_pos)
    if args.limit:
        dev_pos = dev_pos[: args.limit]

    settings = load_settings()
    chunks_path = args.chunks or (REPO / settings["retrieval"]["corpus_path"])
    es_index = args.es_index or settings["bm25"]["index"]
    qdrant_collection = args.qdrant_collection or settings["dense"]["collection"]
    corpus_sha = chunk_file_sha256(chunks_path)
    manifest = _load_manifest(args.staging_dir)

    print(f"[1/4] Initializing BM25 ({es_index}) & Dense ({qdrant_collection})...", flush=True)
    from elasticsearch import Elasticsearch
    import gc
    import torch

    es_client = Elasticsearch(args.es_url, request_timeout=60)
    if not es_client.ping():
        raise ConnectionError(f"Cannot reach Elasticsearch at {args.es_url}")

    bm25 = ElasticsearchBM25Retriever(
        es_client,
        es_index,
        settings=settings,
        expected_corpus_sha256=corpus_sha,
    )
    dense_cfg = settings["dense"]
    model_name = dense_cfg["model"]
    dim = dense_cfg["supported_models"][model_name]["dimension"]
    store = LegalVectorStore(
        collection_name=qdrant_collection,
        dimension=dim,
        storage_path=str(REPO / dense_cfg["index_dir"] / "qdrant_storage"),
        url=args.qdrant_url,
        use_qdrant=True,
        create_if_missing=False,
    )
    qdrant_points = store.count()
    dense = DenseRetriever(
        vector_store=store,
        model_name=model_name,
        use_mock=False,
        corpus_path=chunks_path,
        settings=settings,
    )
    print(f"      Loading {qdrant_points:,} Qdrant vectors from {args.qdrant_url} into exact cosine matrix...", flush=True)
    fast_dense = _ExactQdrantMatrixDense(dense)
    hybrid = HybridRetriever(
        bm25,
        fast_dense,
        HybridSearchConfig(
            top_k=int(settings["retrieval"]["retrieval_top_k"]),
            candidate_k=int(settings["retrieval"]["retrieval_top_k"]),
            rrf_k=int(settings["hybrid"]["rrf_k"]),
        ),
    )

    # Warm up retrieval once
    _ = hybrid.retrieve("điều kiện kết hôn", top_k=5, as_of_date="2026-12-01")["fused"]
    print(f"      Stage A ready! Corpus SHA={corpus_sha[:12]}, Queries={len(dev_pos)}", flush=True)

    per_method: dict[str, list[dict[str, Any]]] = {m: [] for m in METHODS}
    temporal: dict[str, dict[str, int]] = {
        m: {"violations": 0, "checked": 0, "missing_date_metadata": 0} for m in METHODS
    }
    latencies: dict[str, list[float]] = {
        "bm25_ms": [],
        "dense_ms": [],
        "hybrid_ms": [],
        "rerank_ms": [],
    }
    conf_pass_count = 0
    fused_by_qid: dict[str, list[dict[str, Any]]] = {}

    t_ret = time.perf_counter()
    print(f"[2/4] Stage A: Running BM25, Dense, and Hybrid RRF on {len(dev_pos)} Dev v2 Positive queries...", flush=True)
    for idx, item in enumerate(dev_pos, start=1):
        qid = item["id"]
        q = item["question"]
        as_of = item["as_of_date"]
        gold_cits = item["gold_citations"]

        trace: dict[str, float] = {}
        t0 = time.perf_counter()
        res = hybrid.retrieve(q, top_k=50, as_of_date=as_of, latency_trace=trace)
        hyb_ms = (time.perf_counter() - t0) * 1000.0

        bm25_hits = res["bm25"]
        dense_hits = res["dense"]
        hyb_hits = res["fused"]
        fused_by_qid[qid] = hyb_hits

        latencies["bm25_ms"].append(float(trace.get("bm25", 0.0)))
        latencies["dense_ms"].append(float(trace.get("dense", 0.0)))
        latencies["hybrid_ms"].append(hyb_ms)

        for m, hits in (("bm25", bm25_hits), ("dense", dense_hits), ("hybrid", hyb_hits)):
            metrics = _eval_full_ranking(hits, gold_cits, manifest, ks=(5, 10, 50))
            v, c, miss = _temporal_stats(hits, as_of, top_k=10)
            temporal[m]["violations"] += v
            temporal[m]["checked"] += c
            temporal[m]["missing_date_metadata"] += miss
            per_method[m].append(
                {
                    "id": qid,
                    "domain_group": item["domain_group"],
                    "reasoning_type": item["reasoning_type"],
                    "difficulty": item["difficulty"],
                    "as_of_date": as_of,
                    "metrics": metrics,
                }
            )

        if idx % 50 == 0 or idx == len(dev_pos):
            elapsed = time.perf_counter() - t_ret
            r5_b = sum(r["metrics"]["cit_recall@5"] for r in per_method["bm25"]) / idx
            r5_d = sum(r["metrics"]["cit_recall@5"] for r in per_method["dense"]) / idx
            r5_h = sum(r["metrics"]["cit_recall@5"] for r in per_method["hybrid"]) / idx
            print(
                f"      [Stage A {idx}/{len(dev_pos)}] Cit-R@5: BM25={r5_b:.4f} Dense={r5_d:.4f} "
                f"Hybrid={r5_h:.4f} ({elapsed:.1f}s)",
                flush=True,
            )

    # Free BGE-M3 + Qdrant matrix from GPU/RAM before loading Cross-Encoder Reranker
    del hybrid, fast_dense, dense, store, bm25
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    print(f"[3/4] Stage B: Loading Cross-Encoder Reranker & running {len(dev_pos)} queries...", flush=True)
    rerank_cfg = load_reranker_config(backend="cross_encoder", rerank_output_k=10)
    reranker = build_reranker(rerank_cfg)
    assert reranker is not None
    conf_cfg = load_confidence_config()
    mmr_cfg = load_mmr_config()

    first_q = dev_pos[0]["question"]
    first_hits = fused_by_qid[dev_pos[0]["id"]]
    if first_hits:
        _ = reranker.rerank(first_q, first_hits[:5], top_k=5)

    t_rr = time.perf_counter()
    for idx, item in enumerate(dev_pos, start=1):
        qid = item["id"]
        q = item["question"]
        as_of = item["as_of_date"]
        gold_cits = item["gold_citations"]
        hyb_hits = fused_by_qid[qid]

        t1 = time.perf_counter()
        rr_hits = reranker.rerank(q, hyb_hits, top_k=10) if hyb_hits else []
        for r_idx, h in enumerate(rr_hits, start=1):
            h["reranker_score"] = float(h["score"])
            h["rank"] = r_idx
            if not h.get("chunk_text"):
                h["chunk_text"] = str(h.get("text") or h.get("content") or "")
        rr_ms = (time.perf_counter() - t1) * 1000.0
        latencies["rerank_ms"].append(rr_ms)

        conf_res = apply_confidence_threshold(rr_hits, conf_cfg)
        if conf_res.status == "ok":
            conf_pass_count += 1
            mmr_hits = select_evidence(conf_res.kept, mmr_cfg, max_evidence=5).selected
        else:
            mmr_hits = []

        for m, hits, ks, tvr_k in (
            ("hybrid_reranker", rr_hits, (5, 10), 10),
            ("hybrid_reranker_mmr", mmr_hits, (5,), 5),
        ):
            metrics = _eval_full_ranking(hits, gold_cits, manifest, ks=ks)
            v, c, miss = _temporal_stats(hits, as_of, top_k=tvr_k)
            temporal[m]["violations"] += v
            temporal[m]["checked"] += c
            temporal[m]["missing_date_metadata"] += miss
            per_method[m].append(
                {
                    "id": qid,
                    "domain_group": item["domain_group"],
                    "reasoning_type": item["reasoning_type"],
                    "difficulty": item["difficulty"],
                    "as_of_date": as_of,
                    "metrics": metrics,
                }
            )

        if idx % 25 == 0 or idx == len(dev_pos):
            elapsed = time.perf_counter() - t_rr
            r5_r = sum(r["metrics"]["cit_recall@5"] for r in per_method["hybrid_reranker"]) / idx
            r5_m = sum(r["metrics"]["cit_recall@5"] for r in per_method["hybrid_reranker_mmr"]) / idx
            print(
                f"      [Stage B {idx}/{len(dev_pos)}] Cit-R@5: +Rerank={r5_r:.4f} +MMR={r5_m:.4f} ({elapsed:.1f}s)",
                flush=True,
            )

    print("[4/4] Computing bootstrap 95% CIs and paired comparisons...", flush=True)
    summary_methods: dict[str, Any] = {}
    for m in METHODS:
        if m == "hybrid_reranker_mmr":
            keys = list(MAIN_METRICS_AT_5)
        elif m == "hybrid_reranker":
            keys = [*MAIN_METRICS_AT_5, *MAIN_METRICS_AT_10]
        else:
            keys = [*MAIN_METRICS_AT_5, *MAIN_METRICS_AT_10, "cit_recall@50", "doc_recall@50"]
        avg, cis = _summarize_method(per_method[m], keys)

        # Group and reasoning breakdowns
        by_group: dict[str, dict[str, float]] = {}
        grp_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        reason_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in per_method[m]:
            grp_buckets[row["domain_group"]].append(row)
            reason_buckets[row["reasoning_type"]].append(row)
        brk_keys = ["cit_recall@5", "doc_recall@5", "cit_mrr@5"]
        if m != "hybrid_reranker_mmr":
            brk_keys += ["cit_recall@10", "doc_recall@10", "cit_mrr@10", "cit_ndcg@10"]
        for g, rows in sorted(grp_buckets.items()):
            by_group[g] = {k: round(sum(r["metrics"][k] for r in rows) / len(rows), 4) for k in brk_keys}
        by_reason: dict[str, dict[str, float]] = {}
        for rt, rows in sorted(reason_buckets.items()):
            by_reason[rt] = {k: round(sum(r["metrics"][k] for r in rows) / len(rows), 4) for k in brk_keys}

        t_info = temporal[m]
        checked = t_info["checked"]
        summary_methods[m] = {
            "average": avg,
            "ci95": cis,
            "temporal": {
                **t_info,
                "temporal_violation_rate": round(t_info["violations"] / checked, 6) if checked else None,
            },
            "by_domain_group": by_group,
            "by_reasoning_type": by_reason,
        }

    paired_pairs = [
        ("dense_minus_bm25", "bm25", "dense", ("cit_recall@5", "cit_recall@10", "cit_mrr@10", "cit_ndcg@10")),
        ("hybrid_minus_bm25", "bm25", "hybrid", ("cit_recall@5", "cit_recall@10", "cit_mrr@10", "cit_ndcg@10")),
        ("hybrid_minus_dense", "dense", "hybrid", ("cit_recall@5", "cit_recall@10", "cit_mrr@10", "cit_ndcg@10")),
        (
            "hybrid_reranker_minus_hybrid",
            "hybrid",
            "hybrid_reranker",
            ("cit_recall@5", "cit_recall@10", "cit_mrr@5", "cit_mrr@10", "cit_ndcg@5", "cit_ndcg@10"),
        ),
        (
            "hybrid_reranker_mmr_minus_hybrid_reranker",
            "hybrid_reranker",
            "hybrid_reranker_mmr",
            ("cit_recall@5", "doc_recall@5", "cit_mrr@5", "cit_ndcg@5"),
        ),
    ]
    paired: dict[str, Any] = {}
    for label, ma, mb, metrics in paired_pairs:
        paired[label] = {
            metric: _paired_bootstrap(per_method[ma], per_method[mb], metric)
            for metric in metrics
        }

    out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_sha": _git_sha(),
        "split": "dev_v2_positive",
        "num_queries": len(dev_pos),
        "dev_pos_path": str(args.dev_pos.relative_to(REPO).as_posix()),
        "corpus_path": str(chunks_path.relative_to(REPO).as_posix()),
        "corpus_sha256": corpus_sha,
        "es_index": es_index,
        "qdrant_collection": qdrant_collection,
        "qdrant_points": qdrant_points,
        "dense_model": model_name,
        "rrf_k": int(settings["hybrid"]["rrf_k"]),
        "retrieval_top_k": int(settings["retrieval"]["retrieval_top_k"]),
        "reranker_model": rerank_cfg.model,
        "reranker_candidate_text": rerank_cfg.candidate_text,
        "confidence_config_version": conf_cfg.threshold_config_version,
        "confidence_min_top1": conf_cfg.min_top1_score,
        "mmr_enabled": mmr_cfg.enabled,
        "mmr_lambda": mmr_cfg.lambda_,
        "confidence_pass_count": conf_pass_count,
        "confidence_pass_rate": round(conf_pass_count / len(dev_pos), 4),
        "bootstrap": {
            "confidence_level": BOOTSTRAP_CONFIDENCE_LEVEL,
            "resamples": BOOTSTRAP_RESAMPLES,
            "seed": BOOTSTRAP_SEED,
        },
        "latency_ms": {
            k: {
                "p50": _latency_percentile(v, 50),
                "p95": _latency_percentile(v, 95),
                "mean": round(sum(v) / len(v), 2) if v else 0.0,
            }
            for k, v in latencies.items()
        },
        "methods": summary_methods,
        "paired_bootstrap": paired,
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = args.out_dir / "retrieval_baselines_summary.json"
    summary_path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    per_q_path = args.out_dir / "retrieval_baselines_per_question.json"
    per_q_path.write_text(json.dumps(per_method, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Done! Wrote {summary_path} and {per_q_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
