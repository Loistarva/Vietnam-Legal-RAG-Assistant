"""Measure BO-04 on Dev v2 Negative questions with the production AskService."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import platform
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.router.rule_router import CLASSIFIER_VERSION
from evaluation.test_run_freeze import _file_sha256, require_queries_not_consumed
from generation.prompt_builder import OFFICIAL_PROMPT_B_VERSION
from scripts.report_fr1_4_ac3 import DEFAULT_DEV_NEGATIVE, ID_PREFIX
from scripts.run_mmr_dev_v2_run_b import write_json
from scripts.run_test_v2_official import (
    BENCHMARK, CATALOG, ask_request, build_service, git_state, lock_results,
    read_frozen, require_equal, run_question, summarize,
)

ID_PATTERN = re.compile(rf"{ID_PREFIX}[0-9]{{3}}")
GROUPS = {
    "out_of_scope": (0.90, ("legal_out_of_scope",)),
    "no_evidence": (0.80, ("false_premise_or_missing_evidence", "temporal_gap_or_repealed_trap")),
    "insufficient_facts": (0.70, ("insufficient_facts",)),
}


def preflight(args):
    dest = args.output_dir.resolve()
    if ROOT.is_relative_to(dest):
        raise ValueError("Output directory cannot contain the repository")
    if dest.exists() and not args.resume:
        raise ValueError(f"Output directory already exists: {dest}")

    raw, digest = read_frozen(args.dev_negative)
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    require_equal("input_sha256", _file_sha256(args.dev_negative), digest)
    require_queries_not_consumed(rows)
    policies = json.loads(BENCHMARK.read_text(encoding="utf-8"))["negative_policies"]
    items = {}
    for row in rows:
        qid = row.get("id")
        if not isinstance(qid, str) or not ID_PATTERN.fullmatch(qid) or qid in items:
            raise ValueError(f"Invalid or duplicate Dev Negative id: {qid!r}")
        if not row.get("as_of_date"):
            raise ValueError(f"{qid}: missing as_of_date")
        ask_request(row)
        policy = policies[row["negative_category"]]["expected_policy"]
        require_equal(f"{qid} expected_policy", row.get("expected_policy"), policy)
        items[qid] = row

    selected = list(items)
    if args.ids is not None:
        ids = [qid.strip() for qid in args.ids.split(",")]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate id in --ids")
        unknown = set(ids).difference(items)
        if unknown:
            raise ValueError(f"Unknown --ids: {', '.join(sorted(unknown))}")
        selected = ids

    # Dev tuning permits a dirty worktree. Record it with the official Git helper.
    commit, dirty = git_state(dest, mock=True)
    manifest = dict(
        mock=args.mock, git_commit=commit, git_dirty_paths=dirty,
        input_path=str(args.dev_negative.resolve()), input_sha256=digest,
        router_version=CLASSIFIER_VERSION, prompt_version=OFFICIAL_PROMPT_B_VERSION,
        clarification_catalog=str(args.clarification_catalog.resolve()),
        clarification_catalog_sha256=_file_sha256(args.clarification_catalog),
        metadata_extraction=args.metadata_extraction,
        services=dict(elasticsearch_url=args.elasticsearch_url, qdrant_url=args.qdrant_url,
                      qdrant_path=args.qdrant_path),
        host=dict(platform=platform.platform(), python=platform.python_version(), cpu_count=os.cpu_count()),
    )
    if args.resume:
        previous = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
        for key in ("input_sha256", "mock", "git_commit"):
            require_equal(f"resume {key}", previous[key], manifest[key])
        manifest = previous
    return items, selected, manifest


def completed_rows(stream, items):
    """Keep complete checkpoints and discard a torn last append after a crash."""
    done = {}
    for line in stream:
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            if line.endswith(b"\n"):
                raise
            stream.truncate(stream.tell() - len(line))
            stream.seek(0, os.SEEK_END)
            break
        qid = row["query_id"]
        if qid not in items or qid in done:
            raise ValueError(f"Unknown or duplicate result id: {qid}")
        done[qid] = row
        if not line.endswith(b"\n"):
            stream.write(b"\n")
    return done


def dev_summary(rows):
    official = summarize(rows)
    summary = {key: official[key] for key in ("negative", "bo_06", "latency_ms", "counts")}
    by_category = summary["negative"]["by_category"]
    bo_04 = {}
    for group, (target, categories) in GROUPS.items():
        scores = [by_category[c] for c in categories if c in by_category]
        count = sum(score["count"] for score in scores)
        correct = sum(score["correct"] for score in scores)
        rate = correct / count if count else None
        bo_04[group] = dict(count=count, correct=correct, rate=rate, target=target,
                            meets_target=rate is not None and rate >= target)
    summary["bo_04"] = bo_04
    summary["wrong_ids"] = sorted(row["query_id"] for row in rows if not row["correct"])
    return summary


def run(args):
    items, selected, manifest = preflight(args)
    dest = args.output_dir
    with ExitStack() as stack:
        if not args.resume:
            dest.mkdir(parents=True)
        stream = stack.enter_context((dest / "results.jsonl").open("a+b"))
        lock_results(stream)
        manifest_path = dest / "manifest.json"
        if not args.resume:
            manifest["started_at"] = datetime.now(UTC).isoformat()
        done = completed_rows(stream, items)
        pending = [qid for qid in selected if qid not in done]
        if pending:
            manifest["finished_at"] = None
            write_json(manifest_path, manifest)
            service_args = argparse.Namespace(mock=manifest["mock"], **manifest["services"],
                                              clarification_catalog=manifest["clarification_catalog"])
            service = build_service(service_args, manifest, stack)
            for qid in pending:
                started = time.perf_counter()
                row = run_question(service, items[qid], None, None)
                stream.write((json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
                stream.flush()
                done[qid] = row
                print(f"{qid} {row['status']} {time.perf_counter() - started:.2f}s", flush=True)
        summary = dev_summary(list(done.values()))
        write_json(dest / "summary.json", summary)
        manifest["finished_at"] = datetime.now(UTC).isoformat()
        write_json(manifest_path, manifest)
    print(json.dumps(summary["bo_04"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev-negative", type=Path, default=DEFAULT_DEV_NEGATIVE)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--ids", help="Comma-separated Dev Negative IDs")
    parser.add_argument("--clarification-catalog", type=Path, default=ROOT / CATALOG)
    parser.add_argument("--metadata-extraction", choices=("config", "off"), default="config")
    for name in ("elasticsearch_url", "qdrant_url", "qdrant_path"):
        parser.add_argument("--" + name.replace("_", "-"), default=os.environ.get(name.upper()))
    args = parser.parse_args(argv)
    try:
        run(args)
    except Exception as exc:
        print(f"Dev v2 Negative runner: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
