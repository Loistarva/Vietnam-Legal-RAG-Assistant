"""Audit Dev 4's sheet against current drafts without filling independent human verdicts."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path

try:
    from scripts.check_dev4_corpus_v3 import ROOT, jsonl, sha256
except ModuleNotFoundError:
    from check_dev4_corpus_v3 import ROOT, jsonl, sha256


def expected_summary(item: dict, manifest: dict) -> str:
    if not item.get("gold_citations"):
        policies = {"policy_abstention": "Từ chối vì ngoài phạm vi HNGĐ & Hành chính tư pháp",
                    "clarification": "Hỏi lại người dùng để làm rõ thông tin còn thiếu",
                    "insufficient_evidence_abstention": "Từ chối vì không có căn cứ hợp lệ / luật hết hiệu lực / giả định sai"}
        policy = item.get("expected_policy", "")
        return f"Xử lý đúng: {policies.get(policy, policy)}\nLý do: {(item.get('rationale') or '').strip()}"
    citations = []
    for citation in item["gold_citations"]:
        key = citation["doc_key"]
        row = manifest.get(key, {})
        code = row.get("so_ky_hieu") or key
        if code == "Khongso":
            code = row.get("title", key)[:55]
        article = str(citation.get("article") or "")
        loc = f"Điều {article}" if article and article.casefold() not in {"nội dung án lệ", "toàn văn", "trạng thái hiệu lực"} else article
        for field, label in (("clause", "Khoản"), ("point", "Điểm")):
            if citation.get(field):
                loc += f", {label} {citation[field]}"
        citations.append(f"[{code}] {loc}".strip())
    return f"Căn cứ: {' + '.join(citations)}\nĐáp án gợi ý: {(item.get('reference_answer') or '').strip()}"


def audit(sheet: list[dict], items: dict, manifest: dict) -> list[dict]:
    seen = set()
    out = []
    for row in sheet:
        qid = row["Ma_ID_Khong_Sua"]
        item = items.get(qid)
        problems = []
        if qid in seen:
            problems.append("DUPLICATE_ID")
        seen.add(qid)
        if item is None:
            problems.append("UNKNOWN_ID")
        else:
            for column, key in (("Câu hỏi", "question"), ("Ngày áp dụng", "as_of_date")):
                if row.get(column) != item.get(key):
                    problems.append(f"STALE_{key.upper()}")
            actual_summary = (row.get("Điều luật trích dẫn & Ý chính gợi ý") or "").replace("\r\n", "\n")
            if actual_summary != expected_summary(item, manifest):
                problems.append("STALE_CITATIONS_OR_REFERENCE")
            ann = item.get("annotation") or {}
            expected_owner = ann.get("annotator_a" if row.get("Nhiệm vụ", "").startswith("1") else "annotator_b")
            if expected_owner != "Dev4":
                problems.append("WRONG_ASSIGNEE")
        out.append({"query_id": qid, "role": row.get("Nhiệm vụ"),
                    "technical_status": "REEXPORT_REQUIRED" if problems else "CONSISTENT_WITH_DRAFT",
                    "issues": ";".join(problems), "human_legal_review": "PENDING",
                    "review_kind": "AUTOMATED_TECHNICAL_ONLY"})
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.output_dir
    if output.exists():
        raise FileExistsError("Refusing to overwrite review audit")
    benchmark = args.source_root / "data/staging/benchmark_v2_20261201"
    sheet_path = benchmark / "review_sheets/phan_cong_Dev4.csv"
    manifest_path = args.source_root / "data/staging/corpus_v3_20261130/corpus_final_manifest.csv"
    with manifest_path.open(encoding="utf-8-sig", newline="") as stream:
        manifest = {r["doc_key"]: r for r in csv.DictReader(stream)}
    with sheet_path.open(encoding="utf-8-sig", newline="") as stream:
        sheet = list(csv.DictReader(stream))
    paths = [benchmark / "drafts" / name for name in ("dev_positive.jsonl", "test_positive.jsonl", "dev_negative.jsonl", "test_negative.jsonl")]
    items = {r["id"]: r for p in paths for r in jsonl(p)}
    rows = audit(sheet, items, manifest)
    summary = {"review_kind": "AUTOMATED_TECHNICAL_ONLY", "human_signoff": False,
               "total_rows": len(rows), "roles": dict(Counter(r["role"] for r in rows)),
               "statuses": dict(Counter(r["technical_status"] for r in rows)),
               "input_sha256_lf": {str(p.relative_to(args.source_root)): sha256(p) for p in [sheet_path, manifest_path, *paths]},
               "original_sheet_modified": False, "gold_verified_modified": False,
               "instruction": "Re-export stale sheets from current drafts before independent human review. Do not import this audit as annotator votes."}
    output.mkdir(parents=True)
    with (output / "technical_review.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("total_rows", "statuses", "human_signoff")}))
    return 1 if any(r["issues"] for r in rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
