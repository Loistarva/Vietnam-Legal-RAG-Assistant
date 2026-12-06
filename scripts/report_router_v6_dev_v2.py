"""Router v6 evidence report on Dev v2 and the D-21 holdout (SRS 2.4.0 FR1.3-AC2, FR1.4-AC1, FR1.8-AC1).

Reads the tracked Dev v2 drafts, negative set v2, the D-21 holdout and the freeze manifest; never opens
Test v2 (D-12, D-22). The Router v5 baseline is loaded from git (``--baseline-ref``) for the delta table.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.router.legal_scope import default_scope_version  # noqa: E402
from agent.router.rule_router import CLASSIFIER_VERSION, Action, Route, RuleRouter  # noqa: E402
from scripts.smoke_rule_router import evaluate_router_holdout, read_router_holdout  # noqa: E402

DEV_V2 = ROOT / "data/staging/benchmark_v2_20261201/drafts"
NEGATIVE_V2 = ROOT / "evaluation/negative_set/dev_negative_queries_v2.jsonl"
HOLDOUT = ROOT / "evaluation/router_holdout/router_holdout_d21_v1.jsonl"
FREEZE = ROOT / "reports/router_v6/router_v6_freeze.json"
DEFAULT_OUTPUT = ROOT / "reports/router_v6/router_v6_dev_v2.md"
FR1_4_AC1_IDS = (
    [f"NEG_DEV_{number:03d}" for number in range(7, 13)]
    + [f"V2_DEV_NEG_{number:03d}" for number in (1, 2, 3, 4, 5, 17, 21)]
)
BLOCK_LIMIT = 15
ALLOWED = (Action.LEGAL_RETRIEVAL.value, Action.FAST_PATH.value)


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def sha256_lf(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_baseline_router(ref: str):
    source = subprocess.run(["git", "show", f"{ref}:agent/router/rule_router.py"], cwd=ROOT, check=True,
                            capture_output=True, text=True, encoding="utf-8").stdout
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "rule_router_baseline.py"
        path.write_text(source, encoding="utf-8")
        spec = importlib.util.spec_from_file_location("rule_router_baseline", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    return module.RuleRouter(), module.CLASSIFIER_VERSION


def table(header: tuple[str, ...], body: list[tuple]) -> list[str]:
    return [f"| {' | '.join(header)} |", f"|{'|'.join('---' for _ in header)}|",
            *(f"| {' | '.join(str(cell) for cell in row)} |" for row in body)]


def build_report(baseline_ref: str) -> tuple[str, bool]:
    router = RuleRouter()
    baseline, baseline_version = load_baseline_router(baseline_ref)
    positive = rows(DEV_V2 / "dev_positive.jsonl")
    negative = {row["id"]: row for row in rows(NEGATIVE_V2) + rows(DEV_V2 / "dev_negative.jsonl")}

    blocked, baseline_blocked = [], collections.Counter()
    per_group = collections.Counter(row["domain_group"] for row in positive)
    for row in positive:
        decision = router.route(row["question"], query_id=row["id"])
        if decision.action.value not in ALLOWED:
            blocked.append((row["id"], row["domain_group"], decision.route.value))
        if baseline.route(row["question"]).action.value not in ALLOWED:
            baseline_blocked[row["domain_group"]] += 1
    blocked_by_group = collections.Counter(group for _, group, _ in blocked)

    ac1 = []
    for row_id in FR1_4_AC1_IDS:
        decision = router.route(negative[row_id]["question"], query_id=row_id)
        ac1.append((row_id, decision.route.value, decision.action.value,
                    "PASS" if decision.route == Route.LEGAL_OUT_OF_SCOPE else "FAIL"))
    ac1_pass = sum(result == "PASS" for *_, result in ac1)

    dev_negative = rows(DEV_V2 / "dev_negative.jsonl")
    confusion = collections.Counter(
        (row["expected_route"], router.route(row["question"], query_id=row["id"]).route.value) for row in dev_negative
    )
    oos = [row for row in dev_negative if row["expected_route"] == "legal_out_of_scope"]
    oos_refused = sum(router.route(row["question"]).action == Action.POLICY_ABSTENTION for row in oos)

    holdout, holdout_error = read_router_holdout(HOLDOUT)
    decisions = [router.route(row["query"], query_id=row["id"]) for row in holdout]
    holdout_result = evaluate_router_holdout(holdout, decisions, holdout_error)
    baseline_holdout = [baseline.route(row["query"]) for row in holdout]
    baseline_matched = sum(
        (decision.route.value, decision.action.value) == (row["expected_route"], row["expected_action"])
        for row, decision in zip(holdout, baseline_holdout)
    )

    freeze = json.loads(FREEZE.read_text(encoding="utf-8"))
    hashes = [(name, recorded, sha256_lf(ROOT / name)) for name, recorded in freeze["sha256_lf"].items()]
    frozen = all(recorded == current for _, recorded, current in hashes) and (
        freeze["holdout"]["sha256_lf"] == sha256_lf(HOLDOUT))

    lines = [
        "# Router v6 trên Dev v2 và holdout D-21",
        "",
        "Yêu cầu: SRS 2.4.0 `FR1.3-AC2`, `FR1.4-AC1`, `FR1.8-AC1`; D-21 (`docs/feature_specs/D-21-scope-g1-g3.md`, "
        "mục 4.1 và mục 5). Sinh bằng `python scripts/report_router_v6_dev_v2.py`; không đọc Test v2.",
        "",
        f"- Router: `{CLASSIFIER_VERSION}`; phạm vi: `{default_scope_version()}`; "
        f"`policy_version`: `{CLASSIFIER_VERSION}+{default_scope_version()}`",
        f"- Baseline: `{baseline_version}` tại `{baseline_ref}`",
        f"- Đóng băng trước khi chạy holdout: {freeze['frozen_at_utc']} (`{FREEZE.relative_to(ROOT).as_posix()}`); "
        f"hash hiện tại {'khớp' if frozen else '**không khớp**'} bản đóng băng",
        "",
        *table(("File", "SHA-256 (LF) lúc đóng băng", "Khớp"),
               [(f"`{name}`", f"`{recorded}`", "có" if recorded == current else "**không**")
                for name, recorded, current in hashes]),
        "",
        f"## FR1.3-AC2: Dev v2 Positive bị chặn ({len(blocked)}/{len(positive)}, giới hạn {BLOCK_LIMIT})",
        "",
        *table(("domain_group", "Số câu", f"Bị chặn ({baseline_version})", f"Bị chặn ({CLASSIFIER_VERSION})"),
               [(group, count, baseline_blocked[group], blocked_by_group[group])
                for group, count in sorted(per_group.items())]
               + [("**Tổng**", len(positive), sum(baseline_blocked.values()), len(blocked))]),
        "",
        "Câu bị chặn: " + (", ".join(f"`{row_id}` ({route})" for row_id, _, route in blocked) or "không có."),
        "",
        f"## FR1.4-AC1: 13 câu lĩnh vực bị loại ({ac1_pass}/13 `LEGAL_OUT_OF_SCOPE`)",
        "",
        *table(("ID", "Route", "Action", "Kết quả"), ac1),
        "",
        f"## Dev v2 Negative theo nhãn (router từ chối {oos_refused}/{len(oos)} câu `legal_out_of_scope`)",
        "",
        "Câu `legal_out_of_scope` router không từ chối đi vào truy xuất; `FR1.4-AC3` đo việc từ chối trên cả "
        "pipeline (router và Confidence Filter).",
        "",
        *table(("Nhãn", "Route của router", "Số câu"),
               [(expected, route, count) for (expected, route), count in sorted(confusion.items())]),
        "",
        f"## FR1.8-AC1: holdout D-21 (`{HOLDOUT.relative_to(ROOT).as_posix()}`)",
        "",
        f"- {holdout_result['total']} câu; đúng route/action {holdout_result['matched']}/{holdout_result['total']} "
        f"({holdout_result['accuracy']:.1%}); câu pháp lý sang `GENERAL_CHAT`: "
        f"{holdout_result['legal_to_general'] or 'không có'}",
        f"- `{baseline_version}` trên cùng holdout: {baseline_matched}/{holdout_result['total']}",
        "- Similarity audit: `reports/router_v6/holdout_d21_v1_similarity_audit.txt`",
        "",
        *table(("ID", "Nhãn", CLASSIFIER_VERSION, baseline_version),
               [(row["id"], f"{row['expected_route']} / {row['expected_action']}",
                 f"{decision.route.value} / {decision.action.value}", f"{old.route.value} / {old.action.value}")
                for row, decision, old in zip(holdout, decisions, baseline_holdout)
                if row["id"] in holdout_result["mismatches"]]),
        "",
    ]
    passed = len(blocked) <= BLOCK_LIMIT and ac1_pass == 13 and frozen
    return "\n".join(lines), passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--baseline-ref", default="origin/testing")
    parser.add_argument("--force", action="store_true", help="overwrite an existing report")
    args = parser.parse_args()
    output = args.output if args.output.is_absolute() else ROOT / args.output
    if output.exists() and not args.force:
        raise FileExistsError(f"Refusing to overwrite {output}; pass --force")
    report, passed = build_report(args.baseline_ref)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8", newline="\n")
    print(f"{output.as_posix()}: {'PASS' if passed else 'FAIL'} (FR1.3-AC2, FR1.4-AC1, freeze)")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
