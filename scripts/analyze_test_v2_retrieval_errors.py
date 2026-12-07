"""Error analysis of retrieval (BO-01) misses on the Test v2 official run, from its log.

Reads the same logged reranked Top-10 as ``score_test_v2_retrieval_from_log.py`` and explains
the Gold citations missed in the top 5: Article found at ranks 6-10, right document but another
Article, or document not in the top 5. It also reports Recall@5/@10 by Gold document type,
how many distinct Articles fill the top 5, and the questions that never reached retrieval.
Analysis only: nothing here feeds back into any parameter (D-12).

With ``--dev-rerank`` (the git-ignored Dev v2 rerank dump of 04/12), it also simulates one
candidate fix on Dev v2 only: collapse chunks of the same document and Article in the reranked
Top-10 before taking the top 5.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_corpus_v3_dev_regression import (  # noqa: E402
    _citation_matches_hit,
    _eval_ranking,
    _hit_doc_key,
    _load_manifest,
)
from scripts.score_test_v2_retrieval_from_log import (  # noqa: E402
    CHUNKS,
    GOLD,
    RUN_DIR,
    STAGING,
    _jsonl,
    _sha256_lf,
    load_chunk_fields,
    stage_chunk_ids,
)

DOCUMENTS = ROOT / "data/chunking_output_v3/document_versions_v3.json"
DEV_GOLD = ROOT / "data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl"
DEV_RERANK = ROOT / "reports/retrieval/mmr_dev_v2/dev_v2_rerank_top10.jsonl"
OUTPUT = ROOT / "reports/benchmark_v2/test_v2_official/retrieval_error_analysis.json"
CATEGORIES = ("article_rank_6_10", "same_doc_other_article", "doc_rank_6_10_only", "doc_absent_top10")
TREATY_TYPES = {"Điều ước quốc tế", "Công ước", "Nghị định thư", "Hiệp định"}


def document_type(doc_key: str, documents: Mapping[str, Mapping[str, Any]]) -> str:
    """Document type of the Gold document; treaty types share one bucket."""
    value = str((documents.get(doc_key) or {}).get("document_type") or "unknown")
    return "Điều ước quốc tế" if value in TREATY_TYPES else value


def classify_miss(
    citation: Mapping[str, Any],
    hits: Sequence[Mapping[str, Any]],
    manifest: Mapping[str, Mapping[str, str]],
) -> str | None:
    """None when the citation matches the top 5, otherwise the reason it was missed."""
    if any(_citation_matches_hit(citation, hit, manifest) for hit in hits[:5]):
        return None
    if any(_citation_matches_hit(citation, hit, manifest) for hit in hits[5:10]):
        return "article_rank_6_10"
    doc_key = str(citation.get("doc_key") or "").strip()
    if any(_hit_doc_key(hit) == doc_key for hit in hits[:5]):
        return "same_doc_other_article"
    if any(_hit_doc_key(hit) == doc_key for hit in hits[5:10]):
        return "doc_rank_6_10_only"
    return "doc_absent_top10"


def _article_key(hit: Mapping[str, Any]) -> tuple[str, str]:
    meta = hit.get("metadata") or {}
    return _hit_doc_key(hit), str(hit.get("article_number") or meta.get("article_number") or "").strip().lower()


def analyze_test(
    results: Sequence[Mapping[str, Any]],
    gold: Mapping[str, Mapping[str, Any]],
    chunk_fields: Mapping[str, Mapping[str, Any]],
    documents: Mapping[str, Mapping[str, Any]],
    manifest: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    by_type: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    categories: Counter[str] = Counter()
    by_group: dict[str, Counter[str]] = defaultdict(Counter)
    distinct: list[int] = []
    named = [0, 0]
    misses: list[dict[str, Any]] = []
    not_reached: list[dict[str, Any]] = []
    total_citations = 0
    for result in results:
        query_id = result["query_id"]
        if query_id not in gold:
            continue
        gold_row = gold[query_id]
        chunk_ids = stage_chunk_ids(result)["rerank"]
        if not chunk_ids:
            response = result.get("response") or {}
            not_reached.append({
                "query_id": query_id,
                "domain_group": gold_row.get("domain_group"),
                "status": result.get("status"),
                "route": result.get("route"),
                "refusal_source": result.get("refusal_source"),
                "abstention_reason": response.get("abstention_reason"),
                "error_code": response.get("error_code"),
            })
            continue
        hits = [chunk_fields[chunk_id] for chunk_id in chunk_ids]
        distinct.append(len({_article_key(hit) for hit in hits[:5]}))
        question = str(gold_row.get("question") or "").lower()
        for citation in gold_row["gold_citations"]:
            total_citations += 1
            doc_key = str(citation["doc_key"]).strip()
            kind = document_type(doc_key, documents)
            found5 = any(_citation_matches_hit(citation, hit, manifest) for hit in hits[:5])
            found10 = found5 or any(_citation_matches_hit(citation, hit, manifest) for hit in hits[5:10])
            by_type[kind][0] += 1
            by_type[kind][1] += found5
            by_type[kind][2] += found10
            number = str((documents.get(doc_key) or {}).get("document_number") or "").strip().lower()
            if number and number in question:
                named[0] += 1
                named[1] += found5
            category = classify_miss(citation, hits, manifest)
            if category is None:
                continue
            categories[category] += 1
            by_group[str(gold_row.get("domain_group"))][category] += 1
            misses.append({
                "query_id": query_id,
                "domain_group": gold_row.get("domain_group"),
                "category": category,
                "gold_document": doc_key,
                "gold_article": citation.get("article"),
                "gold_document_type": kind,
                "status": result.get("status"),
                "top5": [f"{key}:{article}" for key, article in (_article_key(hit) for hit in hits[:5])],
            })
    return {
        "questions_with_retrieval": len(distinct),
        "gold_citations": total_citations,
        "missed_at_5": {
            "citations": len(misses),
            "questions": len({miss["query_id"] for miss in misses}),
            "by_category": {category: categories.get(category, 0) for category in CATEGORIES},
            "by_domain_group": {
                group: {category: counts.get(category, 0) for category in CATEGORIES}
                for group, counts in sorted(by_group.items())
            },
        },
        "recall_by_gold_document_type": {
            kind: {"gold_citations": n, "recall@5": round(at5 / n, 4), "recall@10": round(at10 / n, 4)}
            for kind, (n, at5, at10) in sorted(by_type.items(), key=lambda item: (-item[1][0], item[0]))
        },
        "top5_distinct_articles": {
            "mean": round(sum(distinct) / len(distinct), 4) if distinct else None,
            "questions_with_at_most_2": sum(1 for count in distinct if count <= 2),
        },
        "gold_document_number_in_question": {"citations": named[0], "found@5": named[1]},
        "not_reached_retrieval": not_reached,
        "misses": misses,
    }


def collapse_articles(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Keep the first row of each (document, Article), in rank order."""
    seen: set[tuple[str, str]] = set()
    kept = []
    for row in rows:
        key = _article_key(row)
        if key in seen:
            continue
        seen.add(key)
        kept.append(row)
    return kept


def simulate_dev_collapse(
    envelopes: Sequence[Mapping[str, Any]],
    gold: Mapping[str, Mapping[str, Any]],
    manifest: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    base, collapsed = [], []
    for envelope in envelopes:
        gold_row = gold.get(envelope["query_id"])
        if not gold_row or not envelope.get("rows"):
            continue
        rows = sorted(envelope["rows"], key=lambda row: row["rank"])
        base.append(_eval_ranking(rows, gold_row["gold_citations"], manifest, ks=(5, 10)))
        collapsed.append(_eval_ranking(collapse_articles(rows), gold_row["gold_citations"], manifest, ks=(5, 10)))
    if not base:
        raise ValueError("no Dev v2 question with Gold and reranked rows")

    def mean(rows: list[dict[str, float]], key: str) -> float:
        return round(sum(row[key] for row in rows) / len(rows), 4)

    return {
        "num_questions": len(base),
        "baseline": {"cit_recall@5": mean(base, "cit_recall@5"), "cit_recall@10": mean(base, "cit_recall@10")},
        "article_collapsed": {"cit_recall@5": mean(collapsed, "cit_recall@5")},
        "questions_up": sum(1 for b, c in zip(base, collapsed) if c["cit_recall@5"] > b["cit_recall@5"]),
        "questions_down": sum(1 for b, c in zip(base, collapsed) if c["cit_recall@5"] < b["cit_recall@5"]),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=RUN_DIR / "results.jsonl")
    parser.add_argument("--gold", type=Path, default=GOLD)
    parser.add_argument("--chunks", type=Path, default=CHUNKS)
    parser.add_argument("--documents", type=Path, default=DOCUMENTS)
    parser.add_argument("--staging-dir", type=Path, default=STAGING)
    parser.add_argument("--dev-gold", type=Path, default=DEV_GOLD)
    parser.add_argument("--dev-rerank", type=Path, default=None,
                        help=f"Dev v2 rerank dump for the collapse simulation (e.g. {DEV_RERANK.relative_to(ROOT).as_posix()})")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)

    results = _jsonl(args.results)
    gold = {row["id"]: row for row in _jsonl(args.gold)}
    needed = {chunk_id for row in results for chunk_id in stage_chunk_ids(row)["rerank"]}
    chunk_fields = load_chunk_fields(args.chunks, needed)
    documents = {doc["doc_key"]: doc for doc in json.loads(args.documents.read_text(encoding="utf-8"))}
    manifest = _load_manifest(args.staging_dir)

    def rel(path: Path) -> str:
        try:
            return path.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            return path.as_posix()

    inputs = [args.results, args.gold, args.chunks, args.documents, args.staging_dir / "corpus_final_manifest.csv"]
    payload: dict[str, Any] = {
        "description": (
            "Retrieval error analysis on Test v2 official (reranked Top-10 from the log, Dev v2 matcher: "
            "document + Article). Analysis only; no parameter is tuned on Test v2 (D-12)."
        ),
        "definitions": {
            "article_rank_6_10": "Gold document and Article matched at ranks 6-10",
            "same_doc_other_article": "Gold document in the top 5, Gold Article not in the top 10",
            "doc_rank_6_10_only": "Gold document only at ranks 6-10, Gold Article not in the top 10",
            "doc_absent_top10": "Gold document not in the top 10",
            "top5_distinct_articles": "distinct (document, Article) pairs among the top 5 chunks",
            "gold_document_number_in_question": "Gold citations whose document number appears in the question",
        },
        "test_v2": analyze_test(results, gold, chunk_fields, documents, manifest),
    }
    if args.dev_rerank is not None:
        inputs += [args.dev_gold, args.dev_rerank]
        dev_gold = {row["id"]: row for row in _jsonl(args.dev_gold)}
        payload["dev_v2_article_collapse_simulation"] = {
            "note": "Dev v2 only; candidate fix for after the demo, not applied",
            **simulate_dev_collapse(_jsonl(args.dev_rerank), dev_gold, manifest),
        }
    payload = {"description": payload.pop("description"), "inputs": {rel(p): _sha256_lf(p) for p in inputs}, **payload}

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    test = payload["test_v2"]
    print(f"missed@5: {test['missed_at_5']['citations']} citations in {test['missed_at_5']['questions']} questions",
          test["missed_at_5"]["by_category"])
    print("not reached retrieval:", [row["query_id"] for row in test["not_reached_retrieval"]])
    if "dev_v2_article_collapse_simulation" in payload:
        print("dev collapse:", {k: v for k, v in payload["dev_v2_article_collapse_simulation"].items() if k != "note"})
    print(f"wrote {rel(args.output)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
