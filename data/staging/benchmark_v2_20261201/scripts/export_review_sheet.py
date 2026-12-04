"""Export Benchmark v2 JSONL drafts into a UTF-8-SIG Excel-ready review_sheet.csv."""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRAFTS = ROOT / "drafts"


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def format_citations(cits: list[dict] | None) -> str:
    if not cits:
        return ""
    parts = []
    for c in cits:
        s = f"{c.get('doc_key', '')}: Điều {c.get('article', '')}"
        if c.get("clause"):
            s += f" Khoản {c['clause']}"
        if c.get("point"):
            s += f" Điểm {c['point']}"
        parts.append(s)
    return " ; ".join(parts)


def main() -> int:
    rows = []
    for fname, kind in (
        ("dev_positive.jsonl", "positive"),
        ("test_positive.jsonl", "positive"),
        ("dev_negative.jsonl", "negative"),
        ("test_negative.jsonl", "negative"),
    ):
        for r in read_jsonl(DRAFTS / fname):
            ann = r.get("annotation") or {}
            rows.append({
                "id": r.get("id", ""),
                "split": r.get("split", ""),
                "kind": kind,
                "cluster_id": r.get("cluster_id", ""),
                "domain_or_neg_category": r.get("domain_group") or r.get("negative_category", ""),
                "reasoning_or_policy": r.get("reasoning_type") or r.get("expected_policy", ""),
                "difficulty": r.get("difficulty", ""),
                "as_of_date": r.get("as_of_date", ""),
                "question": r.get("question", ""),
                "gold_citations": format_citations(r.get("gold_citations")),
                "reference_answer_or_rationale": r.get("reference_answer") or r.get("rationale", ""),
                "annotator_a": ann.get("annotator_a", ""),
                "annotator_b": ann.get("annotator_b", ""),
                "gold_verified": r.get("gold_verified", False),
                "reviewer_notes": "",
            })

    out = DRAFTS / "review_sheet.csv"
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"Exported {len(rows)} rows -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
