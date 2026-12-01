"""Register Corpus v3 release record (PR #83 / FR8.9-AC2 schema) with SHA-256 and Dev v2 regression."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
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

from embedding.vector_store import chunk_file_sha256  # noqa: E402
from retrieval.settings import load_settings  # noqa: E402


def _git_sha() -> str:
    return subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"]).decode("utf-8").strip()


def _rel(path: Path) -> str:
    p = path.resolve()
    r = REPO.resolve()
    return p.relative_to(r).as_posix() if p.is_relative_to(r) else str(p)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def compute_diff(previous: list[dict[str, Any]], current: list[dict[str, Any]]) -> dict[str, Any]:
    old = {r["chunk_id"]: r for r in previous}
    new = {r["chunk_id"]: r for r in current}
    old_docs = {r["document_id"] for r in previous}
    new_docs = {r["document_id"] for r in current}
    added = new.keys() - old.keys()
    removed = old.keys() - new.keys()
    changed = [cid for cid in new.keys() & old.keys() if new[cid] != old[cid]]
    affected = {new[c]["document_id"] for c in [*added, *changed]} | {
        old[c]["document_id"] for c in [*removed, *changed]
    }
    counts: dict[str, int] = {}
    docs_changed: dict[str, list[str]] = {}
    for field in ("validity_status", "effective_to"):
        def _val(row: dict[str, Any]) -> Any:
            return row.get(field, (row.get("metadata") or {}).get(field))
        edits = [c for c in changed if _val(old[c]) != _val(new[c])]
        counts[field] = len(edits)
        docs_changed[field] = sorted({new[c]["document_id"] for c in edits})
    return {
        "documents_added": sorted(new_docs - old_docs),
        "documents_removed": sorted(old_docs - new_docs),
        "documents_changed": sorted(affected & old_docs & new_docs),
        "children_added": len(added),
        "children_removed": len(removed),
        "children_changed": len(changed),
        "metadata_changed_fields": counts,
        "metadata_changed_documents": docs_changed,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Create FR8.9 Corpus v3 release record and report")
    ap.add_argument("--chunks", type=Path, default=REPO / "data/chunking_output_v3/chunks_v3.jsonl")
    ap.add_argument("--parents", type=Path, default=REPO / "data/chunking_output_v3/parents.json")
    ap.add_argument("--report", type=Path, default=REPO / "data/chunking_output_v3/chunking_report.json")
    ap.add_argument("--versions", type=Path, default=REPO / "data/chunking_output_v3/document_versions_v3.json")
    ap.add_argument("--manifest", type=Path, default=REPO / "data/staging/corpus_v3_20261130/corpus_final_manifest.csv")
    ap.add_argument("--baseline-chunks", type=Path, default=REPO / "data/chunking_output/chunks.jsonl")
    ap.add_argument("--regression-summary", type=Path, default=REPO / "reports/corpus_v3_dev_regression_20261202/summary.json")
    ap.add_argument("--es-index", type=str, default="bm25-legal-chunks-v3")
    ap.add_argument("--qdrant-collection", type=str, default="legal_chunks_v3")
    ap.add_argument("--index-dir", type=str, default="data/indexes_v3")
    ap.add_argument("--out-json", type=Path, default=REPO / "data/chunking_output_v3/corpus_v3_release.json")
    ap.add_argument("--out-report-dir", type=Path, default=REPO / "reports/corpus_releases")
    args = ap.parse_args()

    settings = load_settings()
    dense = settings["dense"]
    now_iso = datetime.now(timezone.utc).isoformat()
    today = now_iso[:10].replace("-", "")

    corpus_sha = chunk_file_sha256(args.chunks)
    parents_sha = chunk_file_sha256(args.parents)
    manifest_sha = chunk_file_sha256(args.manifest)
    versions_sha = chunk_file_sha256(args.versions)
    chunking_report_sha = chunk_file_sha256(args.report)
    baseline_sha = chunk_file_sha256(args.baseline_chunks)

    prev_rows = _read_jsonl(args.baseline_chunks)
    curr_rows = _read_jsonl(args.chunks)
    parent_rows = json.loads(args.parents.read_text(encoding="utf-8-sig"))
    chunking_report = json.loads(args.report.read_text(encoding="utf-8-sig"))
    reg_summary = json.loads(args.regression_summary.read_text(encoding="utf-8-sig")) if args.regression_summary.is_file() else {}

    release_id = f"corpus_{today}_{corpus_sha[:12]}"
    md_report_path = args.out_report_dir / f"{release_id}.md"

    titles = {
        r["document_id"]: f"{r.get('document_number', '')} {r.get('title', '')}".strip()
        for r in [*prev_rows, *curr_rows]
    }
    diff = compute_diff(prev_rows, curr_rows)

    record = {
        "release_id": release_id,
        "corpus_version": "v3",
        "corpus_sha256": corpus_sha,
        "parents_sha256": parents_sha,
        "chunks_path": _rel(args.chunks),
        "parents_path": _rel(args.parents),
        "source": {
            "git_sha": _git_sha(),
            "staging_manifest_path": _rel(args.manifest),
            "staging_manifest_sha256": manifest_sha,
            "document_versions_sha256": versions_sha,
            "chunking_report_sha256": chunking_report_sha,
            "core_git_ref": chunking_report.get("core_git_ref"),
        },
        "documents": len({r["document_id"] for r in curr_rows}),
        "parents": len(parent_rows),
        "children": len(curr_rows),
        "previous_release_id": f"corpus_20261201_{baseline_sha[:12]}",
        "diff": diff,
        "titles": titles,
        "index": {
            "es_index": args.es_index,
            "qdrant_collection": args.qdrant_collection,
            "dense_model": dense["model"],
            "dimension": dense["supported_models"][dense["model"]]["dimension"],
            "index_dir": args.index_dir,
        },
        "benchmark_v2_coverage": chunking_report.get("benchmark_v2_coverage"),
        "regression": {
            "dev_v2_summary_path": _rel(args.regression_summary) if args.regression_summary.is_file() else None,
            "overall_tvr": reg_summary.get("overall_tvr"),
            "dev_positive_count": reg_summary.get("dev_positive_count"),
            "dev_negative_count": reg_summary.get("dev_negative_count"),
            "post_rerank": (reg_summary.get("dev_positive") or {}).get("post_rerank"),
            "hybrid_rrf": (reg_summary.get("dev_positive") or {}).get("hybrid_rrf"),
            "confidence_pass_rate": (reg_summary.get("dev_positive") or {}).get("confidence_pass_rate"),
            "dev_negative_reject_rate": (reg_summary.get("dev_negative") or {}).get("combined_reject_rate"),
            "dev_negative_conf_abstain_rate": (reg_summary.get("dev_negative") or {}).get("conf_abstain_rate"),
        },
        "review": {"status": "pending"},
        "history": [
            {
                "step": "stage_and_verify_v3",
                "at": now_iso,
                "command": ["scripts/register_corpus_v3_release.py"],
                "result": "ok",
            }
        ],
        "status": "staged",
        "report": _rel(md_report_path),
    }

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Release Markdown report
    args.out_report_dir.mkdir(parents=True, exist_ok=True)
    cov = record.get("benchmark_v2_coverage") or {}
    rp = (record["regression"].get("post_rerank") or {})
    hp = (record["regression"].get("hybrid_rrf") or {})
    md_lines = [
        f"# Corpus Release `{release_id}` (Corpus v3)",
        "",
        f"- **Status:** `{record['status']}` (review pending; frozen v1 untouched)",
        f"- **Documents:** {record['documents']} (added {len(diff['documents_added'])}, changed {len(diff['documents_changed'])}, removed {len(diff['documents_removed'])} vs v1 28-doc baseline)",
        f"- **Parents / Children:** {record['parents']:,} / {record['children']:,}",
        f"- **`chunks_v3.jsonl` SHA-256:** `{corpus_sha}`",
        f"- **`parents.json` SHA-256:** `{parents_sha}`",
        f"- **`corpus_final_manifest.csv` SHA-256:** `{manifest_sha}`",
        f"- **Indexes:** ES `{args.es_index}`, Qdrant `{args.qdrant_collection}` (`{dense['model']}`)",
        f"- **Benchmark v2 Citation Coverage (450 Pos):** {cov.get('matched_citations')}/{cov.get('total_gold_citations')} ({(cov.get('coverage_rate') or 0) * 100:.2f}%), temporal mismatches = {cov.get('temporal_mismatch_count')}",
        "",
        "## Dev v2 Regression Summary (360 queries: 300 Pos + 60 Neg)",
        "",
        f"- **Overall TVR:** {(record['regression'].get('overall_tvr') or 0) * 100:.2f}%",
        f"- **Hybrid RRF (300 Pos):** Cit-Recall@50 = {hp.get('cit_recall@50', 0):.4f}, Doc-Recall@50 = {hp.get('doc_recall@50', 0):.4f}",
        f"- **Post-Rerank (300 Pos):** Cit-Recall@5 = {rp.get('cit_recall@5', 0):.4f}, Cit-Recall@10 = {rp.get('cit_recall@10', 0):.4f}, Doc-Recall@5 = {rp.get('doc_recall@5', 0):.4f}, Cit-MRR@10 = {rp.get('cit_mrr@10', 0):.4f}, Doc-MRR@10 = {rp.get('doc_mrr@10', 0):.4f}",
        f"- **Confidence Pass Rate (300 Pos):** {(record['regression'].get('confidence_pass_rate') or 0) * 100:.2f}%",
        f"- **Dev Negative Rejection Rate (60 Neg):** Combined = {(record['regression'].get('dev_negative_reject_rate') or 0) * 100:.2f}%, Confidence Gate alone = {(record['regression'].get('dev_negative_conf_abstain_rate') or 0) * 100:.2f}%",
        "",
        f"Full regression details: `{record['regression'].get('dev_v2_summary_path')}`",
    ]
    md_report_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"Registered Corpus v3 release: {release_id}")
    print(f"  JSON   : {args.out_json}")
    print(f"  Report : {md_report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
