"""Paired Dev v2 Negative comparison: neg_qwen vs neg_cloud (same code, same retrieval stack)."""
import json
import sys
from collections import Counter
from pathlib import Path

d = Path(sys.argv[1])


def load(name):
    rows = [json.loads(line) for line in (d / name / "results.jsonl").read_text(encoding="utf-8").splitlines() if line]
    return {r["query_id"]: r for r in rows}


q, c = load("neg_qwen"), load("neg_cloud")
for label, rows in (("qwen", q), ("cloud", c)):
    s = json.loads((d / f"neg_{label}" / "summary.json").read_text(encoding="utf-8"))
    print(label, {k: f'{v["correct"]}/{v["count"]}' for k, v in s["bo_04"].items()},
          "total", s["negative"]["total"]["correct"], "sources", s["negative"]["total"]["refusal_sources"],
          "lat p50/p95", round(s["latency_ms"]["p50"] / 1000, 1), round(s["latency_ms"]["p95"] / 1000, 1))
pairs = Counter()
for qid in sorted(q.keys() & c.keys()):
    a, b = q[qid], c[qid]
    pairs[(a["correct"], b["correct"])] += 1
    if a["correct"] != b["correct"] or a["status"] != b["status"]:
        print(f'  {qid} {a["negative_category"]:<38} qwen={a["status"]}/{a["refusal_source"]}/{a["correct"]} '
              f'cloud={b["status"]}/{b["refusal_source"]}/{b["correct"]}')
print("(qwen correct, cloud correct):", dict(pairs))
