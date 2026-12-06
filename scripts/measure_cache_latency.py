"""Measure two consecutive Dev30 passes against the live HTTP API (NFR2.2)."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter, sleep
from typing import get_args

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from schemas.models import AskRequest, AskResponse, ErrorCode

MANIFEST = ROOT / "evaluation/manifests/dev_gold_30_manifest.json"


def selected_ids(ordered_ids, ids_arg):
    if not ordered_ids or len(set(ordered_ids)) != len(ordered_ids):
        raise ValueError("Danh sách ID nguồn rỗng hoặc có ID trùng.")
    if ids_arg is None:
        return ordered_ids
    requested = {item.strip() for item in ids_arg.split(",")}
    if not requested.issubset(ordered_ids):
        raise ValueError("ID được chọn chưa có trong tập đo.")
    return [qid for qid in ordered_ids if qid in requested]


def empty_record(qid, turn):
    return {
        "id": qid, "turn": turn, "http_status": None, "status": None,
        "grounding_status": None, "error_code": None, "route": None,
        "server_total_ms": None, "client_ms": None, "session_present": False, "error": None,
    }


def post_ask(client, args, key, turn, request):
    """Time the HTTP exchange only. Return the session separately from the report."""
    row = empty_record(request.query_id, turn)
    body = request.model_dump(exclude_none=True, exclude_unset=True)
    url = f"{args.base_url}/ask"
    if args.interval:
        # Stay under the per-IP rate limit (configs/api_limits.yaml); the wait is not timed.
        sleep(args.interval)
    started = perf_counter()
    try:
        response = client.post(url, json=body, headers={"X-API-Key": key},
                               timeout=args.timeout, follow_redirects=False)
    except httpx.RequestError as exc:
        row["error"] = type(exc).__name__
        return row, None
    finally:
        row["client_ms"] = (perf_counter() - started) * 1000

    row["http_status"] = response.status_code
    if response.status_code != 200:
        row["error"] = f"http_{response.status_code}"
    try:
        data = response.json()
        # HTTP errors may use a shorter envelope. Keep only a known error code.
        if isinstance(data, dict) and data.get("error_code") in get_args(ErrorCode):
            row["error_code"] = data["error_code"]
        result = AskResponse.model_validate(data)
    except ValueError:
        row["error"] = row["error"] or "invalid_response"
        return row, None
    row.update(status=result.status, grounding_status=result.grounding_status,
               route=result.route, error_code=result.error_code, server_total_ms=result.timings.total_ms,
               session_present=bool(result.session_id))
    if result.status == "ERROR" and row["error"] is None:
        row["error"] = "api_error"
    return row, result.session_id if row["error"] is None else None


def git_commit():
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def run_cli(argv, client, description, filename, measure):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("--ids", help="Danh sách ID cách nhau bằng dấu phẩy.")
    parser.add_argument("--interval", type=float, default=0.0,
                        help="Số giây chờ trước mỗi request (không tính vào thời gian đo), để không chạm rate limit.")
    args = parser.parse_args(argv)
    key = os.getenv("LEGAL_RAG_API_KEY", "").strip()
    if not key:
        print("Chưa đặt biến môi trường LEGAL_RAG_API_KEY.", file=sys.stderr)
        return 2
    if not 0 < args.timeout < math.inf or not 0 <= args.interval < math.inf:
        print("Thời gian chờ phải là số dương hữu hạn và --interval không âm.", file=sys.stderr)
        return 2
    try:
        url = httpx.URL(args.base_url)
        if url.scheme not in ("http", "https") or not url.host or url.userinfo or url.query or url.fragment:
            raise ValueError
    except (ValueError, httpx.InvalidURL):
        print("URL gốc phải là địa chỉ HTTP(S) chỉ gồm máy chủ và đường dẫn.", file=sys.stderr)
        return 2
    args.base_url = str(url).rstrip("/")
    try:
        args.out.mkdir(parents=True, exist_ok=True)
        with (httpx.Client() if client is None else nullcontext(client)) as session:
            ids, records, summary, ok = measure(args, session, key)
    except (KeyError, ValueError, OSError) as exc:
        print(f"Không thể chuẩn bị phép đo ({type(exc).__name__}: {exc}). Hãy kiểm tra dữ liệu, ID và thư mục đầu ra.",
              file=sys.stderr)
        return 2
    ids_bytes = json.dumps(ids, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    report = {
        "created_at_utc": datetime.now(UTC).isoformat(), "git_commit": git_commit(),
        "base_url": args.base_url, "ids": ids, "ids_sha256": hashlib.sha256(ids_bytes).hexdigest(),
        "records": records, "summary": summary,
    }
    try:
        (args.out / filename).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                         encoding="utf-8")
    except OSError:
        print("Không thể ghi tệp kết quả.", file=sys.stderr)
        return 2
    print(json.dumps(summary))
    return 0 if ok else 1


def percentile(values, percent):
    """Nearest rank, i.e. the ceil(n * percent / 100)th observation (one-based)."""
    if not 0 < percent <= 100:
        raise ValueError("Percentile must be in (0, 100].")
    ordered = sorted(values)
    return ordered[math.ceil(len(ordered) * percent / 100) - 1] if ordered else None


def summarize_pass(rows):
    # Client latency includes every attempted request, even if it failed.
    times = [row["client_ms"] for row in rows]
    server = [row["server_total_ms"] for row in rows if row["server_total_ms"] is not None]
    return {
        "count": len(rows), "errors": sum(row["error"] is not None for row in rows),
        "p50_ms": percentile(times, 50), "p95_ms": percentile(times, 95),
        "max_ms": max(times, default=None), "server_total_ms_p95": percentile(server, 95),
    }


def measure_cache(args, client, key):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8-sig"))
    ids = selected_ids(manifest["question_ids"], args.ids)
    queries = json.loads((ROOT / manifest["query_file"]).read_text(encoding="utf-8-sig"))
    by_id = {q["id"]: q for q in queries}
    requests = [AskRequest(query_id=qid, query=by_id[qid]["question"], as_of_date=by_id[qid]["as_of_date"])
                for qid in ids]
    records = []
    summary = {}
    for turn in (1, 2):
        rows = [post_ask(client, args, key, turn, request)[0] for request in requests]
        summary[f"pass{turn}"] = summarize_pass(rows)
        records.extend(rows)
    second = summary["pass2"]
    summary["nfr22_pass"] = second["errors"] == 0 and second["p95_ms"] < 200
    return ids, records, summary, summary["nfr22_pass"]


def main(argv=None, client: httpx.Client | None = None):
    return run_cli(argv, client, "Đo độ trễ qua API trên Dev30.", "cache_latency.json", measure_cache)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
