"""Paired comparison of measure_qwen.jsonl vs measure_cloud.jsonl (same IDs, same evidence)."""
import json
import sys
from pathlib import Path
from statistics import mean, median

d = Path(sys.argv[1])


def load(name):
    rows = {}
    for line in (d / name).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            rows[r["query_id"]] = r
    return rows


q, c = load("measure_qwen.jsonl"), load("measure_cloud.jsonl")
ids = sorted(q.keys() & c.keys())
print("paired:", len(ids), "| qwen only:", len(q.keys() - c.keys()), "| cloud only:", len(c.keys() - q.keys()))


def stats(rows, label):
    ok = [r for r in rows if r["status"] == "SUCCESS"]
    sc = [r["citation_scores"] for r in ok if r.get("citation_scores")]
    lat = [r["latency_ms"] / 1000 for r in ok]
    print(f"{label:<28} n={len(rows)} err={len(rows) - len(ok)} pass={sum(r['grounding_status'] == 'PASS' for r in ok)} "
          f"abst={sum(bool(r['abstained']) for r in ok)} R={mean(s['citation_recall'] for s in sc):.3f} "
          f"P={mean(s['citation_precision'] for s in sc):.3f} lat_med={median(lat):.1f}s lat_mean={mean(lat):.1f}s "
          f"lat_max={max(lat):.1f}s")


stats([q[i] for i in ids], "Qwen 7B direct")
stats([c[i] for i in ids], "Cloud chain (all)")
gem = [i for i in ids if c[i].get("fallback_status") == "none"]
stats([q[i] for i in gem], f"Qwen 7B direct ({len(gem)} Gemini-served)")
stats([c[i] for i in gem], f"Gemini only ({len(gem)})")

up = down = same = 0
diffs = []
for i in ids:
    a, b = q[i].get("citation_scores"), c[i].get("citation_scores")
    if not a or not b:
        continue
    delta = b["citation_recall"] - a["citation_recall"]
    if delta > 1e-9:
        up += 1
    elif delta < -1e-9:
        down += 1
    else:
        same += 1
    if abs(delta) > 1e-9:
        diffs.append((i, round(a["citation_recall"], 3), round(b["citation_recall"], 3), c[i]["model"]))
print(f"recall cloud vs qwen: up {up} / down {down} / same {same}")
for row in diffs:
    print("  ", *row)
