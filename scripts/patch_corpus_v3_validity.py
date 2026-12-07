"""Apply document-level validity overrides to a Corpus v3 release without rebuilding it (FR8.9).

The source release files are never modified. The patched chunks, parents, document registry and
chunking report (tokenizer provenance for the BM25 builder) go to a new directory; only the temporal fields of the overridden documents change, every other record
keeps its exact serialization. The staging manifest row is updated in place so that a later rebuild
with scripts/build_corpus_v3_chunks.py gives the same values.

    python scripts/patch_corpus_v3_validity.py \
        --source-dir data/chunking_output_v3 \
        --out-dir data/chunking_output_v3/release_20261207 \
        --overrides data/reference/corpus_v3_validity_overrides.json

Then rebuild the alias map from the new registry (scripts/build_document_aliases.py) and stage the new
chunks with scripts/corpus_release.py.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from embedding.vector_store import chunk_file_sha256  # noqa: E402

CHUNKS, PARENTS, REGISTRY = "chunks_v3.jsonl", "parents.json", "document_versions_v3.json"
# Tokenizer provenance for the BM25 builder: seg_text is not touched, so the source report carries over.
REPORT = "chunking_report.json"
DEFAULT_MANIFEST = ROOT / "data/staging/corpus_v3_20261130/corpus_final_manifest.csv"
# Same mapping as scripts/build_corpus_v3_chunks.py map_validity_status for the statuses allowed here.
VALIDITY = {"Hết hiệu lực toàn bộ": "Hết hiệu lực"}


def load_overrides(path: Path) -> dict[str, dict[str, Any]]:
    entries = json.loads(path.read_text(encoding="utf-8"))["overrides"]
    result = {}
    for entry in entries:
        key = entry["doc_key"]
        if key in result:
            raise ValueError(f"Trùng doc_key trong overrides: {key}")
        if entry["source_status"] not in VALIDITY:
            raise ValueError(f"{key}: source_status chưa hỗ trợ: {entry['source_status']}")
        date.fromisoformat(entry["effective_to"])
        result[key] = entry
    return result


def text_lf(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def check_roundtrip(original: str, rendered: str, label: str) -> None:
    if original != rendered:
        raise ValueError(f"{label}: ghi lại JSON không giữ nguyên byte, dừng để không đổi bản ghi khác")


def set_temporal(metadata: dict[str, Any], entry: dict[str, Any], expiry_key: str) -> None:
    start = metadata.get("effective_from") or metadata.get("effective_date")
    if start and entry["effective_to"] <= start:
        raise ValueError(f"{entry['doc_key']}: effective_to {entry['effective_to']} không sau ngày hiệu lực {start}")
    metadata[expiry_key] = entry["effective_to"]
    metadata["validity_status"] = VALIDITY[entry["source_status"]]
    metadata["source_status"] = entry["source_status"]


def patch_chunks(source: Path, overrides: dict[str, dict[str, Any]]) -> tuple[str, dict[str, int]]:
    out, counts = [], {key: 0 for key in overrides}
    for line in text_lf(source).split("\n"):
        if not line:
            out.append(line)
            continue
        row = json.loads(line)
        key = row.get("doc_key") or row.get("metadata", {}).get("doc_key")
        if key in overrides:
            check_roundtrip(line, json.dumps(row, ensure_ascii=False), row["chunk_id"])
            entry = overrides[key]
            row["validity_status"] = VALIDITY[entry["source_status"]]
            row["source_status"] = entry["source_status"]
            set_temporal(row["metadata"], entry, "effective_to")
            line = json.dumps(row, ensure_ascii=False)
            counts[key] += 1
        out.append(line)
    return "\n".join(out), counts


def patch_json_list(source: Path, overrides: dict[str, dict[str, Any]], id_key: str,
                    apply) -> tuple[str, dict[str, int]]:
    original = text_lf(source)
    rows = json.loads(original)
    check_roundtrip(original, json.dumps(rows, ensure_ascii=False, indent=2) + "\n", source.name)
    counts = {key: 0 for key in overrides}
    for row in rows:
        key = row.get(id_key)
        if key in overrides:
            apply(row, overrides[key])
            counts[key] += 1
    return json.dumps(rows, ensure_ascii=False, indent=2) + "\n", counts


def patch_parent(row: dict[str, Any], entry: dict[str, Any]) -> None:
    set_temporal(row["metadata"], entry, "effective_to")


def patch_registry(row: dict[str, Any], entry: dict[str, Any]) -> None:
    set_temporal(row, entry, "expiry_date")


def patch_chunking_report(source: Path, overrides: dict[str, dict[str, Any]]) -> dict[str, Any]:
    original = text_lf(source)
    report = json.loads(original)
    check_roundtrip(original, json.dumps(report, ensure_ascii=False, indent=2) + "\n", source.name)
    counts = report["validity_status_counts"]
    for doc in report["documents"]:
        if doc["doc_key"] in overrides:
            counts[doc["validity_status"]] -= 1
            patch_registry(doc, overrides[doc["doc_key"]])
            counts[doc["validity_status"]] = counts.get(doc["validity_status"], 0) + 1
    return report


def repo_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def csv_line(values: list[str]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerow(values)
    return buffer.getvalue()[:-1]


def patch_manifest(path: Path, overrides: dict[str, dict[str, Any]]) -> tuple[bytes, dict[str, int]]:
    raw = path.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    bom = "﻿" if raw.startswith(b"\xef\xbb\xbf") else ""
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").split("\n")
    header = next(csv.reader([lines[0]]))
    counts = {key: 0 for key in overrides}
    for index, line in enumerate(lines[1:], start=1):
        if not line:
            continue
        values = next(csv.reader([line]))
        row = dict(zip(header, values))
        if row["doc_key"] not in overrides:
            continue
        if csv_line(values) != line:
            raise ValueError(f"manifest {row['doc_key']}: ghi lại CSV không giữ nguyên dòng")
        entry = overrides[row["doc_key"]]
        row.update(het_hieu_luc=date.fromisoformat(entry["effective_to"]).strftime("%d/%m/%Y"),
                   tinh_trang=entry["source_status"], status_provenance=entry["status_provenance"],
                   status_evidence=entry["status_evidence"])
        lines[index] = csv_line([row[name] for name in header])
        counts[row["doc_key"]] += 1
    return (bom + newline.join(lines)).encode("utf-8"), counts


def changed_fields(old: Any, new: Any, prefix: str = "") -> set[str]:
    if isinstance(old, dict) and isinstance(new, dict):
        fields = set()
        for key in old.keys() | new.keys():
            fields |= changed_fields(old.get(key), new.get(key), f"{prefix}{key}.")
        return fields
    return set() if old == new else {prefix.rstrip(".")}


def verify(source: Path, patched: str, overrides: dict[str, dict[str, Any]], allowed: set[str]) -> None:
    """Only the allowed fields of the overridden documents may differ from the source chunks."""
    old_lines = text_lf(source).split("\n")
    new_lines = patched.split("\n")
    if len(old_lines) != len(new_lines):
        raise ValueError("Số dòng chunks thay đổi")
    for old, new in zip(old_lines, new_lines):
        if old == new:
            continue
        before, after = json.loads(old), json.loads(new)
        key = before.get("doc_key") or before.get("metadata", {}).get("doc_key")
        fields = changed_fields(before, after)
        if key not in overrides or not fields <= allowed:
            raise ValueError(f"{before['chunk_id']}: đổi ngoài phạm vi cho phép: {sorted(fields)}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source-dir", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--overrides", type=Path, required=True)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = ap.parse_args(argv)
    if args.out_dir.resolve() == args.source_dir.resolve():
        raise SystemExit("--out-dir phải khác --source-dir: không ghi đè bản đã phát hành")

    overrides = load_overrides(args.overrides)
    chunks, chunk_counts = patch_chunks(args.source_dir / CHUNKS, overrides)
    verify(args.source_dir / CHUNKS, chunks, overrides,
           {"validity_status", "source_status", "metadata.effective_to", "metadata.validity_status",
            "metadata.source_status"})
    parents, parent_counts = patch_json_list(args.source_dir / PARENTS, overrides, "doc_id", patch_parent)
    registry, registry_counts = patch_json_list(args.source_dir / REGISTRY, overrides, "document_id", patch_registry)
    chunking = patch_chunking_report(args.source_dir / REPORT, overrides)
    manifest, manifest_counts = patch_manifest(args.manifest, overrides)
    for key in overrides:
        counts = (chunk_counts[key], parent_counts[key], registry_counts[key], manifest_counts[key])
        if not all(counts) or registry_counts[key] != 1 or manifest_counts[key] != 1:
            raise ValueError(f"{key}: không tìm thấy đủ bản ghi (chunks, parents, registry, manifest) = {counts}")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, content in ((CHUNKS, chunks), (PARENTS, parents), (REGISTRY, registry)):
        (args.out_dir / name).write_text(content, encoding="utf-8", newline="\n")
    args.manifest.write_bytes(manifest)
    chunking.update(chunks_path=repo_path(args.out_dir / CHUNKS),
                    chunks_sha256=chunk_file_sha256(args.out_dir / CHUNKS),
                    parents_sha256=chunk_file_sha256(args.out_dir / PARENTS),
                    staging_manifest_sha256=chunk_file_sha256(args.manifest),
                    validity_patch={"script": "scripts/patch_corpus_v3_validity.py",
                                    "source_chunks_sha256": chunk_file_sha256(args.source_dir / CHUNKS),
                                    "overrides_sha256": chunk_file_sha256(args.overrides)})
    (args.out_dir / REPORT).write_text(json.dumps(chunking, ensure_ascii=False, indent=2) + "\n",
                                       encoding="utf-8", newline="\n")
    report = {
        "source_dir": args.source_dir.as_posix(),
        "source_chunks_sha256": chunk_file_sha256(args.source_dir / CHUNKS),
        "source_parents_sha256": chunk_file_sha256(args.source_dir / PARENTS),
        "overrides_path": args.overrides.as_posix(),
        "overrides_sha256": chunk_file_sha256(args.overrides),
        "chunks_sha256": chunk_file_sha256(args.out_dir / CHUNKS),
        "parents_sha256": chunk_file_sha256(args.out_dir / PARENTS),
        "document_versions_sha256": chunk_file_sha256(args.out_dir / REGISTRY),
        "manifest_sha256": chunk_file_sha256(args.manifest),
        "patched": {key: {"chunks": chunk_counts[key], "parents": parent_counts[key]} for key in overrides},
    }
    (args.out_dir / "validity_patch_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
