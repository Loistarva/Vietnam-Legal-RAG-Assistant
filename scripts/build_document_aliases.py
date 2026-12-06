"""Build or check a document alias map from a document registry (FR2.2, alias rules v2 for Corpus v3).

The v1 map (data/reference/document_aliases.json) keeps its own generator,
scripts/audit_document_metadata.py --write. This script builds any rule version from a registry
without the chunk audit, so the Corpus v3 map can be built without chunks_v3.jsonl.

    python scripts/build_document_aliases.py \
        --registry data/chunking_output_v3/document_versions_v3.json \
        --output data/reference/document_aliases_v3.json [--check | --force]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.document_aliases import VERSION_TYPES, VERSION_V2, build_alias_map  # noqa: E402


def render(artifact: dict) -> str:
    return json.dumps(artifact, ensure_ascii=False, indent=2) + "\n"


def summary(artifact: dict) -> str:
    aliases = artifact["aliases"].values()
    flags = {did: doc["source_review"] for did, doc in artifact["documents"].items() if doc.get("source_review")}
    return (f"{artifact['version']}: {len(artifact['documents'])} documents, {len(artifact['aliases'])} aliases, "
            f"{sum(entry['ambiguous'] for entry in aliases)} ambiguous; source review: {flags or 'none'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rules", choices=sorted(VERSION_TYPES), default=VERSION_V2)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="fail if --output differs from a fresh build")
    mode.add_argument("--force", action="store_true", help="overwrite an existing --output")
    args = parser.parse_args(argv)
    registry_path = args.registry if args.registry.is_absolute() else ROOT / args.registry
    output = args.output if args.output.is_absolute() else ROOT / args.output
    artifact = build_alias_map(json.loads(registry_path.read_text(encoding="utf-8-sig")), args.rules)
    if args.check:
        if not output.exists() or json.loads(output.read_text(encoding="utf-8-sig")) != artifact:
            print(f"{output.as_posix()}: stale or missing; rebuild with --force and review the diff")
            return 1
        print(f"{output.as_posix()}: up to date ({summary(artifact)})")
        return 0
    if output.exists() and not args.force:
        print(f"Refusing to overwrite {output.as_posix()}; pass --force")
        return 2
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(artifact), encoding="utf-8", newline="\n")
    print(f"{output.as_posix()}: {summary(artifact)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
