"""FR9.4-AC1, NFR1.2-AC1, NFR1.3-AC1 for the official Test 30 runs, read-only on saved files.

Usage: python -I scripts/test30_ops_metrics.py <repo_root> <run_b_results.jsonl> <run_a_results.jsonl|-> <out.json>
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT))

from orchestration.rag_pipeline import count_cjk_chars  # noqa: E402  (same function as the Gate)
from retrieval.temporal import effective_period, is_effective_at  # noqa: E402


def pct(values, q):
    v = sorted(values)
    if not v:
        return None
    k = (len(v) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 1)


def summary(values):
    values = [x for x in values if isinstance(x, (int, float))]
    return {"n": len(values), "p50": pct(values, 0.5), "p95": pct(values, 0.95),
            "mean": round(sum(values) / len(values), 1) if values else None}


chunks = {}
for line in (ROOT / "data/chunking_output/chunks.jsonl").open(encoding="utf-8"):
    if line.strip():
        c = json.loads(line)
        chunks[c["chunk_id"]] = c


def temporal(items, as_of):
    out = {"checked": 0, "violations": 0, "missing_date_metadata": 0, "violating": []}
    for cid in items:
        chunk = chunks[cid]
        if effective_period(chunk) == (None, None):
            out["missing_date_metadata"] += 1
            continue
        out["checked"] += 1
        if not is_effective_at(chunk, as_of):
            out["violations"] += 1
            out["violating"].append(cid)
    return out


report = {}
recs = [json.loads(x)["result"] for x in Path(sys.argv[2]).read_text(encoding="utf-8").splitlines() if x.strip()]
called = [r for r in recs if (r.get("llm_calls") or 0) > 0]
status = {}
for r in recs:
    status[r["grounding_status"]] = status.get(r["grounding_status"], 0) + 1
stage_keys = sorted({k for r in called for k, v in (r.get("latency_breakdown") or {}).items()
                     if isinstance(v, (int, float))})
used = {"checked": 0, "violations": 0, "missing_date_metadata": 0, "violating": []}
cited = {"checked": 0, "violations": 0, "missing_date_metadata": 0, "violating": []}
for r in recs:
    top = [c["chunk_id"] for c in (r.get("retrieval_trace") or {}).get("candidates", [])
           [: (r.get("retrieval_trace") or {}).get("rerank_top_k", 5)]]
    if (r.get("llm_calls") or 0) > 0:
        for agg, part in ((used, temporal(top, r["as_of_date"])),
                          (cited, temporal([c["chunk_id"] for c in r.get("citations") or []], r["as_of_date"]))):
            for k in ("checked", "violations", "missing_date_metadata"):
                agg[k] += part[k]
            agg["violating"] += [f"{r['query_id']}:{c}" for c in part["violating"]]
for agg in (used, cited):
    agg["temporal_violation_rate"] = agg["violations"] / agg["checked"] if agg["checked"] else None
emitted = [r for r in recs if r["grounding_status"] == "PASS"]
report["run_b"] = {
    "records": len(recs), "grounding_status": status, "model_called": len(called),
    "latency_total_ms": summary([r["latency_ms"] for r in called]),
    "latency_total_ms_excluding_first": summary([r["latency_ms"] for r in called[1:]]),
    "latency_stage_ms": {k: summary([(r["latency_breakdown"] or {}).get(k) for r in called]) for k in stage_keys},
    "tokens_mean": {"input": summary([r["token_usage"]["input"] for r in called])["mean"],
                    "output": summary([r["token_usage"]["output"] for r in called])["mean"]},
    "cost_per_query_usd": 0.0,
    "cost_note": "Qwen2.5 7B chạy local qua Ollama, không có phí API; chi phí là thời gian máy (latency ở trên).",
    "temporal_used_evidence_top5": used,
    "temporal_cited_evidence": cited,
    "cjk": {"answers_checked": len(recs),
            "answers_with_cjk": [r["query_id"] for r in recs if count_cjk_chars(r.get("answer") or "")],
            "emitted_pass_answers": len(emitted),
            "total_cjk_chars": sum(count_cjk_chars(r.get("answer") or "") for r in recs)},
    "first_query_note": f"{recs[0]['query_id']} latency_ms={recs[0]['latency_ms']}",
}
if sys.argv[3] != "-":
    a = [json.loads(x) for x in Path(sys.argv[3]).read_text(encoding="utf-8").splitlines() if x.strip()]
    report["run_a"] = {
        "records": len(a),
        "answers_none": [x.get("query_id") for x in a if x.get("answer") is None],
        "latency_ms": summary([x.get("latency_ms") for x in a]),
        "keys": sorted(a[0]) if a else [],
        "answers_with_cjk": [x.get("query_id") for x in a if count_cjk_chars(x.get("answer") or "")],
        "truncated": [x.get("query_id") for x in a if x.get("truncated")],
    }
Path(sys.argv[4]).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(report, ensure_ascii=True, indent=1))
