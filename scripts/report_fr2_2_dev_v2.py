"""FR2.2 on Corpus v3: the document filters the extractor sets on Dev v2 Positive, checked against Gold.

Runs the real MetadataFilterExtractor on a Corpus release (chunks from ``--data-root``, since
chunks_v3.jsonl is not in git) with rule 2 on and off (feature spec FR2.2, section 3.2). A filter
"keeps Gold" when every Gold document of the question is in ``document_ids``. Never reads Test v2.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.router.metadata_extraction import MetadataFilterExtractor, load_metadata_extraction_config  # noqa: E402
from embedding.vector_store import chunk_file_sha256  # noqa: E402

RELEASES = ROOT / "data/reference/corpus_releases.json"
DEFAULT_RELEASE = "corpus_20261204_4ae872b21b54"
DEFAULT_REGISTRY = ROOT / "data/chunking_output_v3/document_versions_v3.json"
DEFAULT_ALIASES = ROOT / "data/reference/document_aliases_v3.json"
DEFAULT_DEV_POSITIVE = ROOT / "data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl"
DEFAULT_OUTPUT = ROOT / "reports/fr2_2/fr2_2_corpus_v3_dev_v2.md"


def load_release(release_id: str) -> dict:
    data = json.loads(RELEASES.read_text(encoding="utf-8"))
    records = data if isinstance(data, list) else data.get("releases", data)
    for record in records if isinstance(records, list) else records.values():
        if record.get("release_id") == release_id:
            return record
    raise ValueError(f"{release_id} not in {RELEASES.name}")


def read_rows(path: Path) -> list[dict]:
    if "test" in path.name.lower():
        raise ValueError(f"Refusing to read a Test file: {path}")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if not rows or any(row.get("split") != "dev" for row in rows):
        raise ValueError("Every row must have split = dev")
    return rows


def measure(extractor: MetadataFilterExtractor, rows: list[dict], by_key: dict[str, str]) -> dict:
    counts, dropped, kept = collections.Counter(), [], []
    for row in rows:
        gold = {by_key.get(c["doc_key"], c["doc_key"]) for c in row.get("gold_citations") or []}
        result = extractor.extract(row["question"])
        ids = set(result.metadata_filters.document_ids or []) if result.metadata_filters else set()
        rule = result.trace["rules"][0] if result.trace["rules"] else None
        if result.trace["skipped"]:
            counts[f"skipped:{result.trace['skipped']}"] += 1
        if not ids:
            counts["no_document_filter"] += 1
            continue
        counts["filtered"] += 1
        (kept if gold <= ids else dropped).append((row["id"], rule, sorted(ids), sorted(gold),
                                                   result.trace["text_versions_added"]))
    return {"counts": counts, "kept": kept, "dropped": dropped}


def render(release: dict, args: argparse.Namespace, total: int, results: dict[bool, dict]) -> str:
    def cell(ids: list[str]) -> str:
        return ", ".join(f"`{i}`" for i in ids[:6]) + (" …" if len(ids) > 6 else "")

    lines = [
        "# FR2.2 trên Corpus v3: bộ lọc văn bản trên Dev v2 Positive",
        "",
        "Yêu cầu: SRS 2.4.0 `FR2.2`; feature spec FR2.2 mục 3.2 (quy tắc 2, phiên bản văn bản), `FR2.2-AC13`, "
        "`FR2.2-AC14`. Sinh bằng `python scripts/report_fr2_2_dev_v2.py`; không đọc Test v2.",
        "",
        f"- Thời điểm UTC: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"- Corpus: `{args.release}` (`sha256:{release['corpus_sha256']}`); danh mục "
        f"`{args.registry.relative_to(ROOT).as_posix()}`; bảng bí danh `{args.aliases.relative_to(ROOT).as_posix()}`",
        f"- {total} câu Dev v2 Positive. Bộ lọc giữ Gold khi mọi văn bản Gold của câu nằm trong `document_ids`.",
        "- Chỉ đo bộ trích, không chạy truy xuất: bộ lọc loại mất Gold thì truy xuất có lọc không thể tìm thấy Gold.",
        "",
        "| `ambiguous_document_filter` | Câu có bộ lọc văn bản | Giữ Gold | Loại mất Gold | Không lọc | Lý do bỏ lọc |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for setting, result in results.items():
        counts = result["counts"]
        skipped = ", ".join(f"`{k.split(':', 1)[1]}` {v}" for k, v in sorted(counts.items()) if k.startswith("skipped:"))
        lines.append(f"| `{str(setting).lower()}` | {counts['filtered']} | {len(result['kept'])} | "
                     f"{len(result['dropped'])} | {counts['no_document_filter']} | {skipped or 'không có'} |")
    for setting, result in results.items():
        rows = result["dropped"] + result["kept"]
        if not rows:
            continue
        lines += ["", f"## Câu có bộ lọc, `ambiguous_document_filter = {str(setting).lower()}`", "",
                  "| ID | Quy tắc | `document_ids` | Gold | Phiên bản thêm | Giữ Gold |", "|---|---:|---|---|---:|---|"]
        lines += [f"| {row_id} | {rule} | {cell(ids)} | {cell(gold)} | {added} | "
                  f"{'có' if (row_id, rule, ids, gold, added) in result['kept'] else '**không**'} |"
                  for row_id, rule, ids, gold, added in rows]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", default=DEFAULT_RELEASE)
    parser.add_argument("--data-root", type=Path, default=ROOT,
                        help="Repository checkout holding the release chunks")
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--aliases", type=Path, default=DEFAULT_ALIASES)
    parser.add_argument("--dev-positive", type=Path, default=DEFAULT_DEV_POSITIVE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--force", action="store_true", help="overwrite an existing report")
    args = parser.parse_args()
    args.registry, args.aliases = (p if p.is_absolute() else ROOT / p for p in (args.registry, args.aliases))
    output = args.output if args.output.is_absolute() else ROOT / args.output
    if output.exists() and not args.force:
        raise FileExistsError(f"Refusing to overwrite {output}; pass --force")
    rows = read_rows(args.dev_positive)
    release = load_release(args.release)
    if chunk_file_sha256(args.registry) != release["source"]["document_versions_sha256"]:
        raise ValueError(f"{args.registry} is not the registry of {args.release}")
    registry = json.loads(args.registry.read_text(encoding="utf-8-sig"))
    by_key = {doc["doc_key"]: doc["document_id"] for doc in registry}
    config = load_metadata_extraction_config()
    extractor = MetadataFilterExtractor(config, registry_path=args.registry, alias_map_path=args.aliases,
                                        corpus_path=args.data_root.resolve() / release["chunks_path"])
    if extractor.corpus_sha256 != release["corpus_sha256"]:
        raise ValueError(f"Chunks are not the corpus of {args.release}")
    results = {}
    for setting in (True, False):
        extractor.config = config.model_copy(update={"ambiguous_document_filter": setting})
        results[setting] = measure(extractor, rows, by_key)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(release, args, len(rows), results), encoding="utf-8", newline="\n")
    dropped = len(results[False]["dropped"])
    print(f"{output.as_posix()}: rule 2 off drops Gold in {dropped} question(s)")
    return 0 if dropped == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
