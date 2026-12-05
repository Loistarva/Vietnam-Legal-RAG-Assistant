"""Import reviewed per-member Vietnamese CSV sheets back into Benchmark v2 JSONL splits."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_benchmark_v2 import compute_cohen_kappa, read_jsonl  # noqa: E402


def _agree_class(row: dict) -> str:
    """Return the multi-class semantic label for an agreed item (avoids binary prevalence paradox in Cohen's kappa)."""
    if row.get("expected_policy"):
        return str(row["expected_policy"])
    return "in_scope_answer"


def _parse_verdict(raw: str) -> str:
    norm = (raw or "").strip().lower()
    if not norm:
        return ""
    if norm in ("đúng", "dung", "ok", "agree", "pass", "yes", "1", "x"):
        return "agree"
    if norm in ("sửa", "sua", "sai", "fix", "edit", "needs_edit", "disagree", "no", "0"):
        return "needs_edit"
    raise ValueError(f"Unrecognized review verdict '{raw}' (expected 'Đúng' or 'Sửa')")


def import_member_sheets(
    sheets_dir: Path,
    data_dir: Path,
    out_dir: Path,
    adjudicator: str = "",
) -> dict:
    # Read all member CSVs
    verdicts_a: dict[str, tuple[str, str]] = {}
    verdicts_b: dict[str, tuple[str, str]] = {}
    sheet_files = sorted(sheets_dir.glob("phan_cong_*.csv"))
    if not sheet_files:
        raise FileNotFoundError(f"No phan_cong_*.csv files found in {sheets_dir}")

    for csv_path in sheet_files:
        with csv_path.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                qid = (row.get("Ma_ID_Khong_Sua") or "").strip()
                if not qid:
                    continue
                verdict = _parse_verdict(row.get("Kết quả duyệt (Điền: Đúng / Sửa)", ""))
                note = (row.get("Ghi chú sửa (Bỏ trống nếu Đúng)") or "").strip()
                role = (row.get("Nhiệm vụ") or "").strip()
                if not verdict and not note:
                    continue
                if role.startswith("1"):
                    verdicts_a[qid] = (verdict, note)
                elif role.startswith("2"):
                    verdicts_b[qid] = (verdict, note)

    out_dir.mkdir(parents=True, exist_ok=True)
    flagged_rows: list[dict] = []
    labels_a: list[str] = []
    labels_b: list[str] = []
    verified_counts: dict[str, int] = {}
    total_counts: dict[str, int] = {}

    for fname in ("dev_positive.jsonl", "test_positive.jsonl", "dev_negative.jsonl", "test_negative.jsonl"):
        rows = read_jsonl(data_dir / fname)
        is_test = fname.startswith("test_")
        verified = 0
        for row in rows:
            qid = row["id"]
            ann = dict(row.get("annotation") or {})
            agree_lbl = _agree_class(row)
            if qid in verdicts_a:
                va, na = verdicts_a[qid]
                if va:
                    ann["agreement_label_a"] = agree_lbl if va == "agree" else "needs_edit"
                if na:
                    ann["review_note_a"] = na
            if qid in verdicts_b:
                vb, nb = verdicts_b[qid]
                if vb:
                    ann["agreement_label_b"] = agree_lbl if vb == "agree" else "needs_edit"
                if nb:
                    ann["review_note_b"] = nb

            la = (ann.get("agreement_label_a") or "").strip()
            lb = (ann.get("agreement_label_b") or "").strip()
            if is_test and la and lb:
                labels_a.append(la)
                labels_b.append(lb)
                if la != lb and adjudicator and not ann.get("adjudicator"):
                    ann["adjudicator"] = adjudicator

            if la == "needs_edit" or lb == "needs_edit":
                flagged_rows.append(
                    {
                        "id": qid,
                        "split_file": fname,
                        "annotator_a": ann.get("annotator_a", ""),
                        "label_a": la,
                        "note_a": ann.get("review_note_a", ""),
                        "annotator_b": ann.get("annotator_b", ""),
                        "label_b": lb,
                        "note_b": ann.get("review_note_b", ""),
                        "question": row.get("question", ""),
                    }
                )

            if is_test:
                is_verified = (la == agree_lbl and lb == agree_lbl) or (bool(la and lb) and bool(ann.get("adjudicator")))
            else:
                is_verified = la == agree_lbl and lb != "needs_edit"
            row["gold_verified"] = bool(is_verified)
            if is_verified:
                verified += 1
            row["annotation"] = ann

        out_path = out_dir / fname
        out_path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + ("\n" if rows else ""),
            encoding="utf-8",
        )
        verified_counts[fname] = verified
        total_counts[fname] = len(rows)

    if flagged_rows:
        report_path = sheets_dir / "can_sua_tong_hop.csv"
        with report_path.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(flagged_rows[0].keys()))
            writer.writeheader()
            writer.writerows(flagged_rows)

    kappa = compute_cohen_kappa(labels_a, labels_b) if labels_a else None
    return {
        "sheets_read": len(sheet_files),
        "primary_verdicts": len(verdicts_a),
        "cross_verdicts": len(verdicts_b),
        "verified": verified_counts,
        "totals": total_counts,
        "flagged_needs_edit": len(flagged_rows),
        "test_paired_labels": len(labels_a),
        "test_cohen_kappa": round(kappa, 4) if kappa is not None else None,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import reviewed member CSV sheets back into JSONL.")
    parser.add_argument("--sheets-dir", type=Path, default=ROOT / "review_sheets")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "drafts")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "drafts")
    parser.add_argument("--adjudicator", type=str, default="", help="Optional adjudicator name for resolved disagreements")
    args = parser.parse_args(argv)

    result = import_member_sheets(args.sheets_dir, args.data_dir, args.out_dir, adjudicator=args.adjudicator)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
