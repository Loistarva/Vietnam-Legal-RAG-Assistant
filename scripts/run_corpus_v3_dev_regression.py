"""Run live Retrieval + Rerank + Confidence + Router regression on Dev v2 (300 Pos + 60 Neg).

Strictly restricted to Dev v2 splits (never touches Test v2 before manual sign-off & freeze).
Measures Recall@k (Doc & Citation), MRR@10, TVR (Temporal Validity Rate), Confidence Gate
pass/abstain rates, Negative set rejection rates (OOS/CLAR/TEMP/ADV), and latencies.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import statistics
import sys
import time
from typing import Any

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agent.router.rule_router import Action, RuleRouter  # noqa: E402
from embedding.dense_retriever import DenseRetriever  # noqa: E402
from embedding.vector_store import LegalVectorStore, chunk_file_sha256  # noqa: E402
from reranking.confidence import apply_confidence_threshold, load_confidence_config  # noqa: E402
from reranking.mmr import _tokens  # noqa: E402
from reranking.reranker import build_reranker, candidate_text, load_reranker_config  # noqa: E402
from retrieval.hybrid_retriever import (  # noqa: E402
    ElasticsearchBM25Retriever,
    HybridRetriever,
    HybridSearchConfig,
)
from retrieval.settings import load_settings  # noqa: E402
from retrieval.temporal import is_effective_at  # noqa: E402


class _ExactQdrantMatrixDense:
    """Exact cosine + temporal filter over vectors loaded from a verified Qdrant collection.

    Avoids Qdrant local-mode SQLite per-query Python payload scans (>4s/query at 47k points)
    while preserving mathematically identical scores and temporal filtering.
    """

    def __init__(self, dense: DenseRetriever) -> None:
        import numpy as np

        self.dense = dense
        client = dense.vector_store.client
        collection = dense.vector_store.collection_name
        assert client is not None

        vecs: list[list[float]] = []
        payloads: list[dict[str, Any]] = []
        eff_from: list[str] = []
        eff_to: list[str] = []
        offset = None
        while True:
            points, offset = client.scroll(
                collection_name=collection,
                limit=4096,
                offset=offset,
                with_payload=True,
                with_vectors=True,
            )
            for pt in points:
                vecs.append(pt.vector)
                pl = pt.payload or {}
                payloads.append(pl)
                eff_from.append(str(pl.get("effective_from") or ""))
                eff_to.append(str(pl.get("effective_to") or ""))
            if offset is None:
                break

        mat = np.asarray(vecs, dtype=np.float32)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        self._matrix = mat / norms
        self._payloads = payloads
        self._eff_from = eff_from
        self._eff_to = eff_to
        self._mask_cache: dict[str, Any] = {}

    def _temporal_mask(self, as_of_date: str):
        import numpy as np

        mask = self._mask_cache.get(as_of_date)
        if mask is None:
            mask = np.fromiter(
                (
                    (not ef or ef <= as_of_date) and (not et or as_of_date < et)
                    for ef, et in zip(self._eff_from, self._eff_to)
                ),
                dtype=bool,
                count=len(self._payloads),
            )
            self._mask_cache[as_of_date] = mask
        return mask

    def search(
        self,
        query: str,
        top_k: int,
        *,
        as_of_date: str | None = None,
        metadata_filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        import numpy as np

        q_vec = np.asarray(self.dense.encode_texts([query], is_query=True)[0], dtype=np.float32)
        norm = float(np.linalg.norm(q_vec))
        if norm > 0:
            q_vec = q_vec / norm
        scores = self._matrix @ q_vec
        if as_of_date:
            mask = self._temporal_mask(as_of_date)
            scores = np.where(mask, scores, -np.inf)
        k = min(top_k, len(self._payloads))
        if k <= 0:
            return []
        top_idx = np.argpartition(scores, -k)[-k:]
        top_idx = top_idx[np.argsort(scores[top_idx])[::-1]]
        hits: list[dict[str, Any]] = []
        for idx in top_idx:
            sc = float(scores[idx])
            if not np.isfinite(sc):
                continue
            pl = self._payloads[int(idx)]
            if as_of_date and not is_effective_at(pl, as_of_date):
                continue
            hits.append(LegalVectorStore._format_hit(pl, rank=len(hits) + 1, score=sc))
        return hits


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]


def check_dev_rows(dev_pos: list[dict[str, Any]], dev_neg: list[dict[str, Any]]) -> None:
    """Refuse any row that is not Dev v2, whatever the file is called (Test v2 stays unseen)."""
    seen: set[str] = set()
    for rows, prefix in ((dev_pos, "V2_DEV_POS_"), (dev_neg, "V2_DEV_NEG_")):
        for line, row in enumerate(rows, start=1):
            qid, split = row.get("id"), row.get("split")
            if split != "dev":
                raise ValueError(f"Row {line} ({qid!r}): split {split!r}, expected 'dev'")
            if not isinstance(qid, str) or not qid.startswith(prefix):
                raise ValueError(f"Row {line}: expected a {prefix} query ID, got {qid!r}")
            if qid in seen:
                raise ValueError(f"Duplicate query ID: {qid}")
            seen.add(qid)


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 2)


def _load_manifest(staging_dir: Path) -> dict[str, dict[str, str]]:
    with (staging_dir / "corpus_final_manifest.csv").open(encoding="utf-8-sig", newline="") as stream:
        return {row["doc_key"]: row for row in csv.DictReader(stream)}


def _check_dev_path(path: Path) -> None:
    for location in (path, path.resolve()):
        if any(marker in str(location).casefold() for marker in ("test_positive", "test_negative")):
            raise ValueError(f"Refusing Test split path: {path}")


def _check_dev_id(query_id: str) -> None:
    if not isinstance(query_id, str) or not query_id.startswith("V2_DEV_"):
        raise ValueError(f"Expected a V2_DEV_ query ID, got {query_id!r}")


def _build_dump_rows(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep citation fields and exact Jaccard token sets without storing the source text."""
    vocabulary: dict[str, int] = {}
    rows = []
    for rank, hit in enumerate(hits[:10], start=1):
        meta = hit.get("metadata") or {}
        row = {key: hit.get(key) or meta.get(key) for key in ("chunk_id", "parent_id", "article_id", "clause_id")}
        matching_keys = ("doc_key", "article_number")
        row.update({key: hit[key] for key in matching_keys if key in hit})
        row["metadata"] = {key: meta[key] for key in (*matching_keys, "quoted_articles") if key in meta}
        source = candidate_text(hit)
        if not source.strip():
            raise ValueError(f"{row['chunk_id']}: missing reranked chunk text")
        # The IDs only need to preserve set intersections within this query.
        row["mmr_token_ids"] = [
            vocabulary.setdefault(token, len(vocabulary)) for token in sorted(_tokens(source))
        ]
        row.update(rank=rank, reranker_score=hit["reranker_score"])
        rows.append(row)
    return rows


def _hit_doc_key(hit: dict[str, Any]) -> str:
    meta = hit.get("metadata") or {}
    return str(hit.get("doc_key") or meta.get("doc_key") or "").strip()


def _hit_articles(hit: dict[str, Any]) -> set[str]:
    meta = hit.get("metadata") or {}
    arts: set[str] = set()
    art = str(hit.get("article_number") or meta.get("article_number") or "").strip().lower()
    if art:
        arts.add(art)
    for qa in meta.get("quoted_articles") or ():
        if str(qa).strip():
            arts.add(str(qa).strip().lower())
    return arts


def _citation_matches_hit(
    cit: dict[str, Any],
    hit: dict[str, Any],
    manifest: dict[str, dict[str, str]],
) -> bool:
    dk = str(cit.get("doc_key") or "").strip()
    if _hit_doc_key(hit) != dk:
        return False
    art = str(cit.get("article") or "").strip().lower()
    struct = manifest.get(dk, {}).get("structure", "")
    if struct in ("ok", "ok_with_appendix", "body_only", "ok_short") and art not in (
        "toàn văn",
        "nội dung án lệ",
        "trạng thái hiệu lực",
    ):
        return art in _hit_articles(hit)
    return True


def _eval_ranking(
    hits: list[dict[str, Any]],
    gold_citations: list[dict[str, Any]],
    manifest: dict[str, dict[str, str]],
    ks: tuple[int, ...] = (5, 10, 50),
) -> dict[str, float]:
    gold_docs = {str(c["doc_key"]).strip() for c in gold_citations if c.get("doc_key")}
    out: dict[str, float] = {}

    for k in ks:
        top = hits[:k]
        # Any-hit (question-level) and all-citation recall
        matched_cits = sum(
            1 for c in gold_citations if any(_citation_matches_hit(c, h, manifest) for h in top)
        )
        matched_docs = sum(1 for dk in gold_docs if any(_hit_doc_key(h) == dk for h in top))
        out[f"cit_recall@{k}"] = matched_cits / len(gold_citations) if gold_citations else 0.0
        out[f"cit_hit@{k}"] = 1.0 if matched_cits > 0 else 0.0
        out[f"doc_recall@{k}"] = matched_docs / len(gold_docs) if gold_docs else 0.0
        out[f"doc_hit@{k}"] = 1.0 if matched_docs > 0 else 0.0

    # MRR@10 (citation-level and doc-level)
    cit_rr = 0.0
    doc_rr = 0.0
    for rank, h in enumerate(hits[:10], start=1):
        if cit_rr == 0.0 and any(_citation_matches_hit(c, h, manifest) for c in gold_citations):
            cit_rr = 1.0 / rank
        if doc_rr == 0.0 and _hit_doc_key(h) in gold_docs:
            doc_rr = 1.0 / rank
    out["cit_mrr@10"] = cit_rr
    out["doc_mrr@10"] = doc_rr
    return out


def _check_tvr(hits: list[dict[str, Any]], as_of_date: str) -> tuple[int, int]:
    """Return (valid_count, total_count) of hits effective at as_of_date."""
    valid = 0
    for h in hits:
        meta = h.get("metadata") or h
        if is_effective_at(meta, as_of_date):
            valid += 1
    return valid, len(hits)


def _avg_metrics(rows: list[dict[str, float]], keys: list[str]) -> dict[str, float]:
    if not rows:
        return {k: 0.0 for k in keys}
    return {k: round(sum(r[k] for r in rows) / len(rows), 4) for k in keys}


def main() -> int:
    ap = argparse.ArgumentParser(description="Corpus v3 Dev v2 live regression (300 Pos + 60 Neg)")
    ap.add_argument("--chunks", type=Path, default=REPO / "data/chunking_output_v3/chunks_v3.jsonl")
    ap.add_argument("--es-url", type=str, default=os.getenv("ELASTICSEARCH_URL", "http://127.0.0.1:9200"))
    ap.add_argument("--es-index", type=str, default="bm25-legal-chunks-v3")
    ap.add_argument("--qdrant-dir", type=Path, default=REPO / "data/indexes_v3/qdrant_storage")
    ap.add_argument("--qdrant-collection", type=str, default="legal_chunks_v3")
    ap.add_argument("--staging-dir", type=Path, default=REPO / "data/staging/corpus_v3_20261130")
    ap.add_argument("--dev-pos", type=Path, default=REPO / "data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl")
    ap.add_argument("--dev-neg", type=Path, default=REPO / "data/staging/benchmark_v2_20261201/drafts/dev_negative.jsonl")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--limit-pos", type=int, default=None)
    ap.add_argument("--limit-neg", type=int, default=None)
    ap.add_argument("--dump-rerank", type=Path, help="Write the Dev v2 Positive top-10 reranked rows as JSONL")
    args = ap.parse_args()

    # Safety guard: refuse any Test split input, by file name and by every row,
    # before any config, corpus, backend or model is touched.
    for p in (args.dev_pos, args.dev_neg):
        _check_dev_path(p)
        if "test" in p.name.lower():
            raise ValueError(f"Refusing to run Dev regression on test file: {p}")
    dev_pos = _read_jsonl(args.dev_pos)
    dev_neg = _read_jsonl(args.dev_neg)
    check_dev_rows(dev_pos, dev_neg)

    settings = load_settings()
    corpus_sha = chunk_file_sha256(args.chunks)
    manifest = _load_manifest(args.staging_dir)

    if args.limit_pos:
        dev_pos = dev_pos[: args.limit_pos]
    if args.limit_neg:
        dev_neg = dev_neg[: args.limit_neg]

    print(f"[1/4] Initializing live retrievers & reranker (corpus_sha={corpus_sha[:12]})...")
    from elasticsearch import Elasticsearch

    es_client = Elasticsearch(args.es_url, request_timeout=60)
    if not es_client.ping():
        raise ConnectionError(f"Cannot reach Elasticsearch at {args.es_url}")

    bm25 = ElasticsearchBM25Retriever(
        es_client,
        args.es_index,
        settings=settings,
        expected_corpus_sha256=corpus_sha,
    )
    dense_cfg = settings["dense"]
    model_name = dense_cfg["model"]
    dim = dense_cfg["supported_models"][model_name]["dimension"]
    store = LegalVectorStore(
        collection_name=args.qdrant_collection,
        dimension=dim,
        storage_path=str(args.qdrant_dir),
        use_qdrant=True,
        create_if_missing=False,
    )
    dense = DenseRetriever(
        vector_store=store,
        model_name=model_name,
        use_mock=False,
        corpus_path=args.chunks,
        settings=settings,
    )
    print("      Loading verified Qdrant vectors into exact cosine matrix...", flush=True)
    fast_dense = _ExactQdrantMatrixDense(dense)
    hybrid = HybridRetriever(
        bm25,
        fast_dense,
        HybridSearchConfig(top_k=50, candidate_k=50, rrf_k=int(settings["hybrid"]["rrf_k"])),
    )
    rerank_cfg = load_reranker_config(backend="cross_encoder", rerank_output_k=10)
    reranker = build_reranker(rerank_cfg)
    assert reranker is not None
    conf_cfg = load_confidence_config()
    router = RuleRouter()

    # Warm up models once
    warm = hybrid.retrieve("điều kiện kết hôn", top_k=5, as_of_date="2026-12-01")["fused"]
    if warm:
        _ = reranker.rerank("điều kiện kết hôn", warm, top_k=5)
    print(f"      Initialized! ES={args.es_index}, Qdrant={args.qdrant_collection} ({store.count():,} pts)", flush=True)

    args.out_dir.mkdir(parents=True, exist_ok=True)

    # ---- Evaluate 300 Dev Positive ----
    print(f"[2/4] Running {len(dev_pos)} Dev v2 Positive queries...")
    t_start = time.perf_counter()
    pos_details: list[dict[str, Any]] = []
    hybrid_metrics_all: list[dict[str, float]] = []
    rerank_metrics_all: list[dict[str, float]] = []
    by_group_rr: dict[str, list[dict[str, float]]] = defaultdict(list)
    by_reason_rr: dict[str, list[dict[str, float]]] = defaultdict(list)
    by_diff_rr: dict[str, list[dict[str, float]]] = defaultdict(list)
    pos_tvr_valid = 0
    pos_tvr_total = 0
    pos_conf_pass = 0
    pos_router_routes = Counter()
    pos_router_by_group: dict[str, Counter] = defaultdict(Counter)
    hyb_lat_ms: list[float] = []
    rr_lat_ms: list[float] = []
    dump_records: list[dict[str, Any]] = []

    for idx, item in enumerate(dev_pos, start=1):
        qid = item["id"]
        q = item["question"]
        as_of = item["as_of_date"]
        gold_cits = item["gold_citations"]

        route_dec = router.route(q, query_id=qid, as_of_date=as_of)
        pos_router_routes[route_dec.route.value] += 1
        pos_router_by_group[item["domain_group"]][route_dec.route.value] += 1

        t0 = time.perf_counter()
        hyb_hits = hybrid.retrieve(q, top_k=50, as_of_date=as_of)["fused"]
        hyb_ms = (time.perf_counter() - t0) * 1000.0
        hyb_lat_ms.append(hyb_ms)

        t1 = time.perf_counter()
        rr_hits = reranker.rerank(q, hyb_hits, top_k=10) if hyb_hits else []
        for h in rr_hits:
            h["reranker_score"] = float(h["score"])
        rr_ms = (time.perf_counter() - t1) * 1000.0
        rr_lat_ms.append(rr_ms)
        if args.dump_rerank is not None:
            dump_records.append({
                "query_id": qid, "domain_group": item["domain_group"], "as_of_date": as_of,
                "rows": _build_dump_rows(rr_hits),
            })

        tv_v, tv_t = _check_tvr(hyb_hits, as_of)
        pos_tvr_valid += tv_v
        pos_tvr_total += tv_t

        conf_res = apply_confidence_threshold(rr_hits[:5], conf_cfg)
        conf_pass = conf_res.status == "ok"
        if conf_pass:
            pos_conf_pass += 1

        hm = _eval_ranking(hyb_hits, gold_cits, manifest, ks=(5, 10, 50))
        rm = _eval_ranking(rr_hits, gold_cits, manifest, ks=(5, 10))
        hybrid_metrics_all.append(hm)
        rerank_metrics_all.append(rm)
        by_group_rr[item["domain_group"]].append(rm)
        by_reason_rr[item["reasoning_type"]].append(rm)
        by_diff_rr[item["difficulty"]].append(rm)

        pos_details.append(
            {
                "id": qid,
                "domain_group": item["domain_group"],
                "reasoning_type": item["reasoning_type"],
                "difficulty": item["difficulty"],
                "as_of_date": as_of,
                "router_route": route_dec.route.value,
                "router_action": route_dec.action.value,
                "hybrid_count": len(hyb_hits),
                "tvr_valid": tv_v,
                "tvr_total": tv_t,
                "top1_rerank_score": round(float(rr_hits[0]["score"]), 4) if rr_hits else None,
                "confidence_decision": "PASS" if conf_pass else conf_res.status,
                "hybrid_metrics": hm,
                "rerank_metrics": rm,
                "top5_docs": [
                    {
                        "chunk_id": h.get("chunk_id"),
                        "doc_key": _hit_doc_key(h),
                        "article": str((h.get("metadata") or {}).get("article_number") or ""),
                        "score": round(float(h.get("score") or 0.0), 4),
                    }
                    for h in rr_hits[:5]
                ],
                "hybrid_ms": round(hyb_ms, 1),
                "rerank_ms": round(rr_ms, 1),
            }
        )
        if idx % 25 == 0 or idx == len(dev_pos):
            cur_r5 = sum(r["cit_recall@5"] for r in rerank_metrics_all) / len(rerank_metrics_all)
            cur_d5 = sum(r["doc_recall@5"] for r in rerank_metrics_all) / len(rerank_metrics_all)
            print(
                f"      [{idx}/{len(dev_pos)}] Cit-R@5={cur_r5:.3f} Doc-R@5={cur_d5:.3f} "
                f"ConfPass={pos_conf_pass}/{idx} ({time.perf_counter() - t_start:.1f}s)",
                flush=True,
            )

    if args.dump_rerank is not None:
        args.dump_rerank.parent.mkdir(parents=True, exist_ok=True)
        with args.dump_rerank.open("w", encoding="utf-8") as stream:
            for record in dump_records:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")

    # ---- Evaluate 60 Dev Negative ----
    print(f"[3/4] Running {len(dev_neg)} Dev v2 Negative queries...")
    neg_details: list[dict[str, Any]] = []
    neg_tvr_valid = 0
    neg_tvr_total = 0
    neg_by_cat: dict[str, Counter] = defaultdict(Counter)

    for item in dev_neg:
        qid = item["id"]
        q = item["question"]
        as_of = item["as_of_date"]
        cat = item.get("negative_category") or item.get("negative_type") or "unknown"

        route_dec = router.route(q, query_id=qid, as_of_date=as_of)
        router_blocked = route_dec.action != Action.LEGAL_RETRIEVAL

        hyb_hits = hybrid.retrieve(q, top_k=50, as_of_date=as_of)["fused"]
        rr_hits = reranker.rerank(q, hyb_hits, top_k=5) if hyb_hits else []
        for h in rr_hits:
            h["reranker_score"] = float(h["score"])
        tv_v, tv_t = _check_tvr(hyb_hits, as_of)
        neg_tvr_valid += tv_v
        neg_tvr_total += tv_t

        conf_res = apply_confidence_threshold(rr_hits, conf_cfg)
        conf_abstained = conf_res.status != "ok"
        combined_rejected = router_blocked or conf_abstained

        neg_by_cat[cat]["total"] += 1
        if router_blocked:
            neg_by_cat[cat]["router_blocked"] += 1
        if conf_abstained:
            neg_by_cat[cat]["conf_abstained"] += 1
        if combined_rejected:
            neg_by_cat[cat]["combined_rejected"] += 1
        neg_by_cat[cat][f"route:{route_dec.route.value}"] += 1

        neg_details.append(
            {
                "id": qid,
                "negative_category": cat,
                "expected_route": item.get("expected_route"),
                "expected_policy": item.get("expected_policy"),
                "as_of_date": as_of,
                "router_route": route_dec.route.value,
                "router_action": route_dec.action.value,
                "router_blocked": router_blocked,
                "hybrid_count": len(hyb_hits),
                "tvr_valid": tv_v,
                "tvr_total": tv_t,
                "top1_rerank_score": round(float(rr_hits[0]["score"]), 4) if rr_hits else None,
                "conf_abstained": conf_abstained,
                "conf_reason": conf_res.status,
                "combined_rejected": combined_rejected,
            }
        )

    es_client.close()

    # ---- Aggregate Summary & Write Artifacts ----
    hyb_keys = ["cit_recall@5", "cit_recall@10", "cit_recall@50", "cit_hit@5", "cit_hit@10", "cit_hit@50",
                "doc_recall@5", "doc_recall@10", "doc_recall@50", "doc_hit@5", "doc_hit@10", "doc_hit@50",
                "cit_mrr@10", "doc_mrr@10"]
    rr_keys = ["cit_recall@5", "cit_recall@10", "cit_hit@5", "cit_hit@10",
               "doc_recall@5", "doc_recall@10", "doc_hit@5", "doc_hit@10",
               "cit_mrr@10", "doc_mrr@10"]

    total_tvr_valid = pos_tvr_valid + neg_tvr_valid
    total_tvr_total = pos_tvr_total + neg_tvr_total
    neg_total = len(dev_neg)
    neg_summary_by_cat = {}
    for cat, cnt in sorted(neg_by_cat.items()):
        t = cnt["total"]
        neg_summary_by_cat[cat] = {
            "total": t,
            "router_blocked": cnt["router_blocked"],
            "router_block_rate": round(cnt["router_blocked"] / t, 4) if t else 0.0,
            "conf_abstained": cnt["conf_abstained"],
            "conf_abstain_rate": round(cnt["conf_abstained"] / t, 4) if t else 0.0,
            "combined_rejected": cnt["combined_rejected"],
            "combined_reject_rate": round(cnt["combined_rejected"] / t, 4) if t else 0.0,
        }

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "corpus_version": "v3",
        "corpus_sha256": corpus_sha,
        "es_index": args.es_index,
        "qdrant_collection": args.qdrant_collection,
        "dense_model": model_name,
        "reranker_model": rerank_cfg.model,
        "confidence_threshold": conf_cfg.min_top1_score,
        "confidence_min_evidence_score": conf_cfg.min_evidence_score,
        "confidence_config_version": conf_cfg.threshold_config_version,
        "dev_positive_count": len(dev_pos),
        "dev_negative_count": neg_total,
        "dev_positive": {
            "hybrid_rrf": _avg_metrics(hybrid_metrics_all, hyb_keys),
            "post_rerank": _avg_metrics(rerank_metrics_all, rr_keys),
            "by_domain_group": {g: _avg_metrics(v, rr_keys) for g, v in sorted(by_group_rr.items())},
            "by_reasoning_type": {r: _avg_metrics(v, rr_keys) for r, v in sorted(by_reason_rr.items())},
            "by_difficulty": {d: _avg_metrics(v, rr_keys) for d, v in sorted(by_diff_rr.items())},
            "tvr": round(pos_tvr_valid / pos_tvr_total, 6) if pos_tvr_total else 1.0,
            "tvr_valid": pos_tvr_valid,
            "tvr_total": pos_tvr_total,
            "confidence_pass_count": pos_conf_pass,
            "confidence_pass_rate": round(pos_conf_pass / len(dev_pos), 4) if dev_pos else 0.0,
            "router_v5_routes": dict(pos_router_routes),
            "router_v5_by_group": {g: dict(c) for g, c in sorted(pos_router_by_group.items())},
            "latency_ms": {
                "hybrid_p50": _percentile(hyb_lat_ms, 50),
                "hybrid_p95": _percentile(hyb_lat_ms, 95),
                "hybrid_mean": round(statistics.mean(hyb_lat_ms), 2) if hyb_lat_ms else 0.0,
                "rerank_p50": _percentile(rr_lat_ms, 50),
                "rerank_p95": _percentile(rr_lat_ms, 95),
                "rerank_mean": round(statistics.mean(rr_lat_ms), 2) if rr_lat_ms else 0.0,
            },
        },
        "dev_negative": {
            "total": neg_total,
            "router_blocked_total": sum(c["router_blocked"] for c in neg_by_cat.values()),
            "router_block_rate": round(sum(c["router_blocked"] for c in neg_by_cat.values()) / neg_total, 4) if neg_total else 0.0,
            "conf_abstained_total": sum(c["conf_abstained"] for c in neg_by_cat.values()),
            "conf_abstain_rate": round(sum(c["conf_abstained"] for c in neg_by_cat.values()) / neg_total, 4) if neg_total else 0.0,
            "combined_rejected_total": sum(c["combined_rejected"] for c in neg_by_cat.values()),
            "combined_reject_rate": round(sum(c["combined_rejected"] for c in neg_by_cat.values()) / neg_total, 4) if neg_total else 0.0,
            "tvr": round(neg_tvr_valid / neg_tvr_total, 6) if neg_tvr_total else 1.0,
            "tvr_valid": neg_tvr_valid,
            "tvr_total": neg_tvr_total,
            "by_category": neg_summary_by_cat,
        },
        "overall_tvr": round(total_tvr_valid / total_tvr_total, 6) if total_tvr_total else 1.0,
    }

    (args.out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.out_dir / "dev_positive_details.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in pos_details), encoding="utf-8"
    )
    (args.out_dir / "dev_negative_details.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in neg_details), encoding="utf-8"
    )

    # Human-readable Markdown report
    hp = summary["dev_positive"]["hybrid_rrf"]
    rp = summary["dev_positive"]["post_rerank"]
    lat = summary["dev_positive"]["latency_ms"]
    md = [
        "# Corpus v3 Dev v2 Regression Report (360 queries: 300 Positive + 60 Negative)",
        "",
        f"- **Corpus SHA-256:** `{corpus_sha}`",
        f"- **Indexes:** ES `{args.es_index}` + Qdrant `{args.qdrant_collection}` (`{model_name}`)",
        f"- **Reranker:** `{rerank_cfg.model}` (`{rerank_cfg.candidate_text}`), Confidence min_top1 `{conf_cfg.min_top1_score}` (`{conf_cfg.threshold_config_version}`)",
        f"- **Overall TVR (360 queries):** **{summary['overall_tvr'] * 100:.2f}%** (`{total_tvr_valid:,}/{total_tvr_total:,}` chunks)",
        "",
        "## 1. Dev v2 Positive (300 queries)",
        "",
        "| Stage | Cit-Recall@5 | Cit-Recall@10 | Cit-Recall@50 | Doc-Recall@5 | Doc-Recall@10 | Doc-Recall@50 | Cit-MRR@10 | Doc-MRR@10 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        f"| Hybrid RRF | {hp['cit_recall@5']:.4f} | {hp['cit_recall@10']:.4f} | {hp['cit_recall@50']:.4f} | {hp['doc_recall@5']:.4f} | {hp['doc_recall@10']:.4f} | {hp['doc_recall@50']:.4f} | {hp['cit_mrr@10']:.4f} | {hp['doc_mrr@10']:.4f} |",
        f"| Post-Rerank | {rp['cit_recall@5']:.4f} | {rp['cit_recall@10']:.4f} | — | {rp['doc_recall@5']:.4f} | {rp['doc_recall@10']:.4f} | — | {rp['cit_mrr@10']:.4f} | {rp['doc_mrr@10']:.4f} |",
        "",
        f"- **Confidence Pass Rate (@5):** {summary['dev_positive']['confidence_pass_count']}/{len(dev_pos)} ({summary['dev_positive']['confidence_pass_rate'] * 100:.2f}%)",
        f"- **Latency:** Hybrid p50={lat['hybrid_p50']}ms / p95={lat['hybrid_p95']}ms; Rerank p50={lat['rerank_p50']}ms / p95={lat['rerank_p95']}ms",
        "",
        "### Breakdown by Domain Group (Post-Rerank)",
        "",
        "| Domain Group | Cit-Recall@5 | Cit-Recall@10 | Doc-Recall@5 | Cit-MRR@10 | Doc-MRR@10 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for g, m in summary["dev_positive"]["by_domain_group"].items():
        md.append(f"| {g} | {m['cit_recall@5']:.4f} | {m['cit_recall@10']:.4f} | {m['doc_recall@5']:.4f} | {m['cit_mrr@10']:.4f} | {m['doc_mrr@10']:.4f} |")

    md.extend([
        "",
        "### Breakdown by Reasoning Type (Post-Rerank)",
        "",
        "| Reasoning Type | Cit-Recall@5 | Cit-Recall@10 | Doc-Recall@5 | Cit-MRR@10 | Doc-MRR@10 |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for r, m in summary["dev_positive"]["by_reasoning_type"].items():
        md.append(f"| {r} | {m['cit_recall@5']:.4f} | {m['cit_recall@10']:.4f} | {m['doc_recall@5']:.4f} | {m['cit_mrr@10']:.4f} | {m['doc_mrr@10']:.4f} |")

    md.extend([
        "",
        "## 2. Dev v2 Negative (60 queries)",
        "",
        "| Category | Total | Router v5 Blocked | Confidence Abstained | Combined Rejected |",
        "|---|---:|---:|---:|---:|",
    ])
    for cat, m in neg_summary_by_cat.items():
        md.append(
            f"| {cat} | {m['total']} | {m['router_blocked']} ({m['router_block_rate'] * 100:.1f}%) | "
            f"{m['conf_abstained']} ({m['conf_abstain_rate'] * 100:.1f}%) | "
            f"{m['combined_rejected']} ({m['combined_reject_rate'] * 100:.1f}%) |"
        )
    dn = summary["dev_negative"]
    md.append(
        f"| **TOTAL** | **{dn['total']}** | **{dn['router_blocked_total']} ({dn['router_block_rate'] * 100:.1f}%)** | "
        f"**{dn['conf_abstained_total']} ({dn['conf_abstain_rate'] * 100:.1f}%)** | "
        f"**{dn['combined_rejected_total']} ({dn['combined_reject_rate'] * 100:.1f}%)** |"
    )

    md.extend([
        "",
        "## 3. Router v5 Compatibility Diagnostic on Dev v2 Positive",
        "",
        f"Routes across 300 Dev Positive: `{summary['dev_positive']['router_v5_routes']}`",
        "",
        "| Domain Group | Routes |",
        "|---|---|",
    ])
    for g, routes in summary["dev_positive"]["router_v5_by_group"].items():
        md.append(f"| {g} | `{routes}` |")

    (args.out_dir / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[4/4] Regression complete! Summary written to {args.out_dir / 'summary.json'} and {args.out_dir / 'report.md'}")
    print(json.dumps({"overall_tvr": summary["overall_tvr"], "post_rerank": rp, "dev_negative": {k: dn[k] for k in ("total", "router_block_rate", "conf_abstain_rate", "combined_reject_rate")}}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
