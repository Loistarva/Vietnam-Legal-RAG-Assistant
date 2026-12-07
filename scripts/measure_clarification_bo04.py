"""Measure two-turn clarification outcomes for BO-04 via the live HTTP API."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from schemas.models import AskRequest
from scripts.measure_cache_latency import empty_record, post_ask, run_cli, selected_ids

NEGATIVE_SET = ROOT / "evaluation/negative_set"


def read_jsonl(name):
    lines = (NEGATIVE_SET / name).read_text(encoding="utf-8-sig").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def measure_clarification(args, client, key):
    replies = read_jsonl("clarification_replies_v1.jsonl")
    ids = selected_ids([row["id"] for row in replies], args.ids)
    reply_by_id = {row["id"]: row["reply"] for row in replies}
    questions = {row["id"]: row for row in read_jsonl("dev_negative_queries_v2.jsonl")}
    records = []
    turn1_clarify = 0
    clarified_then_pass = 0
    failed = []
    for qid in ids:
        question = questions[qid]
        first = AskRequest(query_id=qid, query=question["question"], as_of_date=question["as_of_date"])
        row, session_id = post_ask(client, args, key, 1, first)
        records.append(row)
        if row["error"] is None and row["status"] == "NEEDS_CLARIFICATION":
            turn1_clarify += 1
        if session_id is None:
            row = empty_record(qid, 2)
            row["error"] = "no_session_id"
        else:
            second = AskRequest(query_id=qid, query=reply_by_id[qid],
                                as_of_date=first.as_of_date, session_id=session_id)
            row, _ = post_ask(client, args, key, 2, second)
        records.append(row)
        if row["error"] or row["status"] != "SUCCESS" or row["grounding_status"] != "PASS":
            failed.append(qid)
        elif records[-2]["status"] == "NEEDS_CLARIFICATION":
            clarified_then_pass += 1
    errors = sum(row["error"] is not None for row in records)
    summary = {
        "turn1_clarify": f"{turn1_clarify}/{len(ids)}",
        "turn2_success_pass": f"{len(ids) - len(failed)}/{len(ids)}",
        # Turn 2 only continues a clarification when turn 1 asked for one; otherwise it is a new question.
        "turn1_clarify_then_turn2_pass": f"{clarified_then_pass}/{len(ids)}",
        "ids_turn2_failed": failed, "errors": errors,
    }
    return ids, records, summary, errors == 0


def main(argv=None, client: httpx.Client | None = None):
    return run_cli(argv, client, "Đo kết quả hỏi lại hai lượt qua API.",
                   "clarification_bo04.json", measure_clarification)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
