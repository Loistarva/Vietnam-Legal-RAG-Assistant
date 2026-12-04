"""Run the PR #77 builder safely from its source checkout without modifying its code."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

try:
    from scripts.check_dev4_corpus_v3 import main as check_main, sha256
except ModuleNotFoundError:
    from check_dev4_corpus_v3 import main as check_main, sha256


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--core-sha", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args(argv)
    source, output = args.source_root.resolve(), args.output_dir.resolve()
    if not re.fullmatch(r"[0-9a-f]{40}", args.core_sha):
        raise ValueError("Pin --core-sha to a full immutable commit SHA")
    if output.exists():
        raise FileExistsError("Refusing to overwrite corpus output")
    if not 1 <= args.workers <= 8:
        raise ValueError("workers must be in [1, 8]")
    frozen = source / "data/chunking_output"
    if output == frozen or output.is_relative_to(frozen):
        raise ValueError("Frozen v1 output directory is forbidden")
    builder = source / "scripts/build_corpus_v3_chunks.py"
    if not builder.is_file():
        raise FileNotFoundError("Checkout PR #77 (or its merged code) as --source-root")
    baseline = source / "data/chunking_output/chunks.jsonl"
    before = sha256(baseline)
    subprocess.run([sys.executable, "-u", str(builder), "--output-dir", str(output),
                    "--core-ref", args.core_sha, "--workers", str(args.workers)], cwd=source, check=True)
    if sha256(baseline) != before:
        raise RuntimeError("FROZEN_CORPUS_CHANGED")
    code_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    provenance = {"source_git_sha": code_sha, "builder_sha256_lf": sha256(builder), "core_sha": args.core_sha,
                  "frozen_v1_sha256_lf": before, "frozen_v1_unchanged": True,
                  "gpu_embedding_or_llm_calls": 0, "source_root": str(source), "output_dir": str(output)}
    with (output / "dev4_build_provenance.json").open("x", encoding="utf-8") as stream:
        json.dump(provenance, stream, ensure_ascii=False, indent=2)
    return check_main(["--source-root", str(source), "--chunks", str(output / "chunks_v3.jsonl"),
                       "--parents", str(output / "parents.json"),
                       "--output", str(output / "dev4_acceptance.json")])


if __name__ == "__main__":
    raise SystemExit(main())
