"""Read-only Dev 4 corpus/Gold acceptance; never changes frozen data or labels."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from retrieval.temporal import is_effective_at  # noqa: E402


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def inspect_corpus(chunks: list[dict], manifest: dict[str, dict], items: list[dict]) -> dict:
    errors = []
    by_document = defaultdict(list)
    chunk_ids = set()
    groups = Counter()
    for chunk in chunks:
        cid = chunk.get("chunk_id")
        if not isinstance(cid, str) or not cid.strip() or cid in chunk_ids:
            errors.append({"code": "INVALID_OR_DUPLICATE_CHUNK_ID", "chunk_id": cid})
        chunk_ids.add(cid)
        metadata = chunk.get("metadata") or {}
        key = chunk.get("doc_key") or metadata.get("doc_key")
        if not key:
            errors.append({"code": "MISSING_DOC_KEY", "chunk_id": cid})
        by_document[key].append(chunk)
        groups[chunk.get("domain_group") or metadata.get("domain_group") or "MISSING"] += 1
        for field in ("document_id", "article_id", "clause_id", "parent_id", "parent_clause_id", "chunk_text", "embed_text"):
            if not (chunk.get(field) or metadata.get(field)):
                errors.append({"code": "MISSING_CONTRACT_FIELD", "chunk_id": cid, "field": field})
        if key in manifest:
            row = manifest[key]
            if row.get("readiness") != "ready" or row.get("status_provenance") == "vbhn_superseded_by_newer":
                errors.append({"code": "EXCLUDED_DOCUMENT_INDEXED", "document_slug": key})
    ids = set()
    details = []
    for item in items:
        qid = item.get("id")
        if not qid or qid in ids:
            errors.append({"code": "INVALID_OR_DUPLICATE_QUERY_ID", "query_id": qid})
        ids.add(qid)
        citations = item.get("gold_citations")
        if not isinstance(citations, list) or not citations:
            errors.append({"code": "EMPTY_GOLD", "query_id": qid})
            continue
        for citation in citations:
            key = citation["doc_key"]
            article = str(citation.get("article") or "").strip().casefold()
            if not article:
                errors.append({"code": "EMPTY_ARTICLE", "query_id": qid, "document_slug": key})
            structure = manifest.get(key, {}).get("structure")
            document_level = article in {"toàn văn", "nội dung án lệ", "trạng thái hiệu lực"}
            candidates = by_document.get(key, [])
            if not document_level and structure in {"ok", "ok_short", "ok_with_appendix", "body_only"}:
                candidates = [c for c in candidates if article == str(
                    c.get("article_number") or (c.get("metadata") or {}).get("article_number") or ""
                ).casefold() or article in (c.get("metadata") or {}).get("quoted_articles", [])]
            # A status-only citation explicitly refers to a repealed document.
            eligible = candidates if article == "trạng thái hiệu lực" else [
                c for c in candidates if is_effective_at(c.get("metadata") or c, item["as_of_date"])
            ]
            state = "MATCH" if eligible else "TEMPORAL_MISMATCH" if candidates else "MISSING"
            if state != "MATCH":
                errors.append({"code": state, "query_id": qid, "document_slug": key, "article": article})
            details.append({"query_id": qid, "document_slug": key, "article": article,
                            "as_of_date": item["as_of_date"], "status": state,
                            "matching_chunk_ids": [c["chunk_id"] for c in eligible],
                            "granularity": "document" if document_level else "article",
                            "clause_point_semantics": "REQUIRES_REVIEW" if citation.get("clause") or citation.get("point") else "NOT_REQUESTED"})
    return {"status": "PASS" if not errors else "FAIL", "chunk_count": len(chunks),
            "document_count": len(by_document), "group_chunk_counts": dict(groups),
            "positive_queries": len(items), "gold_citations": len(details),
            "matched_citations": sum(d["status"] == "MATCH" for d in details),
            "error_count": len(errors), "errors": errors, "citation_mapping": details,
            "scope": "Structural document/article mapping and temporal eligibility, not legal Gold sign-off"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--chunks", type=Path, required=True)
    parser.add_argument("--parents", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        raise FileExistsError("Refusing to overwrite acceptance output")
    source = args.source_root.resolve()
    staging = source / "data/staging/corpus_v3_20261130"
    benchmark = source / "data/staging/benchmark_v2_20261201/drafts"
    manifest_path = staging / "corpus_final_manifest.csv"
    with manifest_path.open(encoding="utf-8-sig", newline="") as stream:
        manifest = {r["doc_key"]: r for r in csv.DictReader(stream)}
    split_paths = [benchmark / f"{split}_positive.jsonl" for split in ("dev", "test")]
    release_path = source / "data/chunking_output_v3/chunking_report.json"
    release = json.loads(release_path.read_text(encoding="utf-8-sig"))
    splits = [jsonl(p) for p in split_paths]
    report = inspect_corpus(jsonl(args.chunks), manifest, splits[0] + splits[1])
    for field, actual, expected in (
        ("chunks_sha256", sha256(args.chunks), release["chunks_sha256"]),
        ("manifest_sha256", sha256(manifest_path), release["staging_manifest_sha256"]),
        ("chunk_count", report["chunk_count"], release["num_children"]),
        ("document_count", report["document_count"], release["num_documents"]),
    ):
        if actual != expected:
            report["errors"].append({"code": "RELEASE_MISMATCH", "field": field, "expected": expected, "actual": actual})
    if args.parents:
        if sha256(args.parents) != release["parents_sha256"]:
            report["errors"].append({"code": "PARENTS_HASH_MISMATCH"})
    report["release_reference"] = {"chunks_sha256": release["chunks_sha256"], "parents_sha256": release["parents_sha256"]}
    if [len(rows) for rows in splits] != [300, 150]:
        report["errors"].append({"code": "WRONG_SPLIT_COUNTS", "actual": [len(rows) for rows in splits]})
        report["error_count"] = len(report["errors"])
        report["status"] = "FAIL"
    report["error_count"] = len(report["errors"])
    report["status"] = "PASS" if not report["errors"] else "FAIL"
    report["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
    report["checker_git_sha"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    report["checker_source_sha256"] = sha256(Path(__file__))
    report["input_sha256_lf"] = {p.relative_to(source).as_posix() if p.is_relative_to(source) else "artifact/" + p.name: sha256(p)
                                 for p in [args.chunks.resolve(), manifest_path, release_path, *split_paths,
                                           *([args.parents.resolve()] if args.parents else [])]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({k: v for k, v in report.items() if k in {"status", "chunk_count", "document_count", "positive_queries", "gold_citations", "matched_citations", "error_count"}}))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
