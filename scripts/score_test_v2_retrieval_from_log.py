"""Score retrieval (BRD BO-01) on the Test v2 official run from its logged candidates.

The official runner (``run_test_v2_official.py``) did not score retrieval. Each result row
keeps the reranked Top-10 (``retrieval_trace.candidates``, before the Confidence Filter) and
the five evidence rows chosen by the Confidence Filter and MMR (``mmr.selected_chunk_ids``),
so Recall@5 and MRR@5 can be computed without running the consumed Test set again (D-12).
Matching uses the Dev v2 regression scorer (document + Article), so the numbers are
comparable with the Dev v2 Cit-Recall@5 reports. Test v2 Gold has no chunk IDs, so this is
an Article-level reading of BO-01, not the chunk-level definition of the BRD.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
import hashlib
import json
from pathlib import Path
import random
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.metrics import _bootstrap_mean_confidence_interval  # noqa: E402
from scripts.run_corpus_v3_dev_regression import _citation_matches_hit, _load_manifest  # noqa: E402

RUN_DIR = ROOT / "reports/benchmark_v2/test_v2_official/run_20261206T160204Z"
GOLD = ROOT / "data/benchmark/test_v2/test_positive.jsonl"
CHUNKS = ROOT / "data/chunking_output_v3/chunks_v3.jsonl"
STAGING = ROOT / "data/staging/corpus_v3_20261130"
OUTPUT = ROOT / "reports/benchmark_v2/test_v2_official/retrieval_from_log.json"
SEED = 20261207
K = 5
METRICS = ("cit_recall@5", "mrr@5", "cit_hit@5", "doc_recall@5")
STAGES = ("rerank", "selected")


def _sha256_lf(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block.replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def _jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8-sig") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _trace(row: Mapping[str, Any]) -> Mapping[str, Any]:
    return ((row.get("rag_record") or {}).get("retrieval_trace")) or {}


def stage_chunk_ids(row: Mapping[str, Any]) -> dict[str, list[str]]:
    """Return the reranked Top-10 order and the evidence chosen after the Confidence Filter and MMR."""
    trace = _trace(row)
    candidates = sorted(trace.get("candidates") or [], key=lambda item: item["rank"])
    return {
        "rerank": [item["chunk_id"] for item in candidates],
        "selected": list((trace.get("mmr") or {}).get("selected_chunk_ids") or []),
    }


def load_chunk_fields(chunks_path: Path, needed: set[str]) -> dict[str, dict[str, Any]]:
    """Keep only the fields the Dev v2 citation matcher reads, for the chunks the run returned."""
    found: dict[str, dict[str, Any]] = {}
    with chunks_path.open(encoding="utf-8") as stream:
        for line in stream:
            chunk = json.loads(line)
            chunk_id = chunk.get("chunk_id")
            if chunk_id not in needed:
                continue
            meta = chunk.get("metadata") or {}
            doc_key = chunk.get("doc_key") or meta.get("doc_key")
            if not doc_key:
                raise ValueError(f"{chunk_id}: chunk has no doc_key")
            found[chunk_id] = {
                "chunk_id": chunk_id,
                "doc_key": doc_key,
                "article_number": chunk.get("article_number") or meta.get("article_number"),
                "metadata": {key: meta[key] for key in ("doc_key", "article_number", "quoted_articles") if key in meta},
            }
    missing = needed - found.keys()
    if missing:
        raise ValueError(f"{len(missing)} logged chunk IDs are not in {chunks_path}: {sorted(missing)[:5]}")
    return found


def score_hits(
    hits: Sequence[Mapping[str, Any]],
    gold_citations: Sequence[Mapping[str, Any]],
    manifest: Mapping[str, Mapping[str, str]],
    k: int = K,
) -> dict[str, float]:
    """Recall@k, MRR@k and Hit@k over Gold citations, with the Dev v2 regression matcher."""
    if not gold_citations:
        raise ValueError("gold_citations must not be empty")
    top = list(hits[:k])
    matched = sum(1 for cit in gold_citations if any(_citation_matches_hit(cit, hit, manifest) for hit in top))
    reciprocal_rank = 0.0
    for rank, hit in enumerate(top, start=1):
        if any(_citation_matches_hit(cit, hit, manifest) for cit in gold_citations):
            reciprocal_rank = 1.0 / rank
            break
    gold_docs = {str(cit["doc_key"]).strip() for cit in gold_citations if cit.get("doc_key")}
    matched_docs = sum(1 for doc in gold_docs if any(str(hit.get("doc_key") or "") == doc for hit in top))
    return {
        "cit_recall@5": matched / len(gold_citations),
        "mrr@5": reciprocal_rank,
        "cit_hit@5": 1.0 if matched else 0.0,
        "doc_recall@5": matched_docs / len(gold_docs) if gold_docs else 0.0,
    }


def _summarize(rows: Iterable[Mapping[str, Any]], stage: str, seed: int) -> dict[str, Any]:
    rows = list(rows)
    out: dict[str, Any] = {"num_questions": len(rows)}
    for metric in METRICS:
        values = [row[stage][metric] for row in rows]
        out[metric] = sum(values) / len(values) if values else None
        if metric in ("cit_recall@5", "mrr@5"):
            ci = _bootstrap_mean_confidence_interval(values, random.Random(seed))
            out[f"{metric}_ci95"] = [ci["lower"], ci["upper"]]
    return out


def score_run(
    results: Sequence[Mapping[str, Any]],
    gold: Mapping[str, Mapping[str, Any]],
    chunk_fields: Mapping[str, Mapping[str, Any]],
    manifest: Mapping[str, Mapping[str, str]],
    seed: int = SEED,
) -> dict[str, Any]:
    """Score every Positive result; questions that never reached retrieval score 0 in the `all` view."""
    zero = dict.fromkeys(METRICS, 0.0)
    rows = []
    for result in results:
        query_id = result["query_id"]
        if query_id not in gold:
            continue
        gold_row = gold[query_id]
        stages = stage_chunk_ids(result)
        reached = bool(stages["rerank"])
        row: dict[str, Any] = {
            "query_id": query_id,
            "domain_group": gold_row.get("domain_group"),
            "status": result.get("status"),
            "refusal_source": result.get("refusal_source"),
            "reached_retrieval": reached,
        }
        for stage in STAGES:
            hits = [chunk_fields[chunk_id] for chunk_id in stages[stage]]
            row[stage] = score_hits(hits, gold_row["gold_citations"], manifest) if reached else dict(zero)
        rows.append(row)
    missing = set(gold) - {row["query_id"] for row in rows}
    if missing:
        raise ValueError(f"Gold questions without a result row: {sorted(missing)[:5]}")

    reached_rows = [row for row in rows if row["reached_retrieval"]]
    summary = {
        stage: {
            "all": _summarize(rows, stage, seed),
            "reached_retrieval": _summarize(reached_rows, stage, seed),
        }
        for stage in STAGES
    }
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_group[str(row["domain_group"])].append(row)
    return {
        "summary": summary,
        "by_domain_group_rerank_all": {
            group: _summarize(group_rows, "rerank", seed) for group, group_rows in sorted(by_group.items())
        },
        "not_reached_retrieval": [
            {"query_id": row["query_id"], "status": row["status"], "refusal_source": row["refusal_source"]}
            for row in rows if not row["reached_retrieval"]
        ],
        "questions": rows,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=RUN_DIR / "results.jsonl")
    parser.add_argument("--gold", type=Path, default=GOLD)
    parser.add_argument("--chunks", type=Path, default=CHUNKS)
    parser.add_argument("--staging-dir", type=Path, default=STAGING)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)

    results = _jsonl(args.results)
    gold = {row["id"]: row for row in _jsonl(args.gold)}
    needed = {chunk_id for row in results for ids in stage_chunk_ids(row).values() for chunk_id in ids}
    chunk_fields = load_chunk_fields(args.chunks, needed)
    manifest = _load_manifest(args.staging_dir)
    report = score_run(results, gold, chunk_fields, manifest)

    def rel(path: Path) -> str:
        try:
            return path.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            return path.as_posix()

    manifest_path = args.staging_dir / "corpus_final_manifest.csv"
    payload = {
        "description": (
            "BO-01 on Test v2 official, scored after the run from logged candidates; "
            "Article-level match (Dev v2 regression scorer), not chunk-level."
        ),
        "definitions": {
            "rerank": "reranked Top-10 in rerank order, before the Confidence Filter; first 5 scored",
            "selected": "evidence chosen by the Confidence Filter and MMR (what the prompt received)",
            "all": "all Positive questions; questions that never reached retrieval score 0",
            "reached_retrieval": "questions with logged candidates",
            "cit_recall@5": "share of Gold citations whose document and Article appear in the top 5",
            "mrr@5": "1 / rank of the first top-5 row matching any Gold citation",
            "cit_hit@5": "1 if any Gold citation matches the top 5",
            "doc_recall@5": "share of Gold documents present in the top 5",
            "ci95": "percentile bootstrap over questions, 10,000 resamples, seed 20261207",
        },
        "inputs": {
            rel(path): _sha256_lf(path)
            for path in (args.results, args.gold, args.chunks, manifest_path)
        },
        **report,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for stage in STAGES:
        for population, values in payload["summary"][stage].items():
            print(
                f"{stage:8s} {population:17s} n={values['num_questions']:3d} "
                + " ".join(f"{metric}={values[metric]:.4f}" for metric in METRICS)
            )
    print(f"wrote {rel(args.output)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
