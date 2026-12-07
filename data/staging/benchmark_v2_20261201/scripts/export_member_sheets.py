"""Export Benchmark v2 drafts into 5 simple, human-friendly Vietnamese per-member review sheets."""
from __future__ import annotations

import argparse
from collections import defaultdict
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

KIND_LABELS = {
    "positive": "Hỏi đáp luật (Trả lời có trích dẫn)",
    "legal_out_of_scope": "Ngoài phạm vi (Hệ thống phải từ chối)",
    "insufficient_facts": "Thiếu thông tin (Hệ thống phải hỏi lại)",
    "temporal_gap_or_repealed_trap": "Bẫy hiệu lực / Luật đã hết hạn (Phải từ chối)",
    "false_premise_or_missing_evidence": "Giả định sai / Điều luật bịa (Phải từ chối)",
}

SHEET_COLUMNS = [
    "STT",
    "Nhiệm vụ",
    "Loại câu hỏi",
    "Chủ đề",
    "Ngày áp dụng",
    "Câu hỏi",
    "Điều luật trích dẫn & Ý chính gợi ý",
    "Kết quả duyệt (Điền: Đúng / Sửa)",
    "Ghi chú sửa (Bỏ trống nếu Đúng)",
    "Ma_ID_Khong_Sua",
]


def _read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def _format_citation_summary(row: dict, corpus: dict[str, dict]) -> str:
    if row.get("gold_citations"):
        parts = []
        for cit in row["gold_citations"]:
            dk = cit.get("doc_key", "")
            meta = corpus.get(dk, {})
            code = meta.get("so_ky_hieu") or dk
            if code == "Khongso":
                code = meta.get("title", dk)[:55]
            art = cit.get("article", "")
            clause = cit.get("clause", "")
            point = cit.get("point", "")
            loc = f"Điều {art}" if art and art.lower() not in ("nội dung án lệ", "toàn văn", "trạng thái hiệu lực") else art
            if clause:
                loc += f", Khoản {clause}"
            if point:
                loc += f", Điểm {point}"
            parts.append(f"[{code}] {loc}".strip())
        cites_str = " + ".join(parts)
        ans = (row.get("reference_answer") or "").strip()
        return f"Căn cứ: {cites_str}\nĐáp án gợi ý: {ans}"
    rationale = (row.get("rationale") or "").strip()
    policy = row.get("expected_policy", "")
    policy_vi = {
        "policy_abstention": "Từ chối vì ngoài phạm vi HNGĐ & Hành chính tư pháp",
        "clarification": "Hỏi lại người dùng để làm rõ thông tin còn thiếu",
        "insufficient_evidence_abstention": "Từ chối vì không có căn cứ hợp lệ / luật hết hiệu lực / giả định sai",
    }.get(policy, policy)
    return f"Xử lý đúng: {policy_vi}\nLý do: {rationale}"


def _label_to_vi(label: str) -> str:
    norm = (label or "").strip().lower()
    if not norm:
        return ""
    if norm in ("needs_edit", "disagree", "sửa", "sua"):
        return "Sửa"
    return "Đúng"


def export_member_sheets(
    data_dir: Path,
    out_dir: Path,
    corpus_manifest: Path,
    backlog_path: Path,
) -> dict[str, dict[str, int]]:
    corpus = {r["doc_key"]: r for r in csv.DictReader(corpus_manifest.open(encoding="utf-8-sig"))}
    topics = {r["cluster_id"]: r["topic_scope"] for r in csv.DictReader(backlog_path.open(encoding="utf-8-sig"))}

    member_rows: dict[str, list[dict]] = defaultdict(list)

    split_files = [
        ("dev_positive.jsonl", "dev", True),
        ("test_positive.jsonl", "test", True),
        ("dev_negative.jsonl", "dev", False),
        ("test_negative.jsonl", "test", False),
    ]

    for fname, split_name, is_pos in split_files:
        for row in _read_jsonl(data_dir / fname):
            ann = row.get("annotation") or {}
            owner = (ann.get("annotator_a") or "").strip() or "Dev1"
            reviewer = (ann.get("annotator_b") or "").strip()
            cid = row.get("cluster_id", "")
            kind_label = KIND_LABELS["positive"] if is_pos else KIND_LABELS.get(row.get("negative_category", ""), row.get("negative_category", ""))
            base = {
                "Loại câu hỏi": kind_label,
                "Chủ đề": topics.get(cid, cid),
                "Ngày áp dụng": row.get("as_of_date", ""),
                "Câu hỏi": row.get("question", ""),
                "Điều luật trích dẫn & Ý chính gợi ý": _format_citation_summary(row, corpus),
                "Ma_ID_Khong_Sua": row.get("id", ""),
            }
            # Primary assignment (all Dev + Test items)
            member_rows[owner].append(
                {
                    **base,
                    "Nhiệm vụ": "1 - Duyệt chính",
                    "Kết quả duyệt (Điền: Đúng / Sửa)": _label_to_vi(ann.get("agreement_label_a", "")),
                    "Ghi chú sửa (Bỏ trống nếu Đúng)": ann.get("review_note_a", ""),
                }
            )
            # Cross-check assignment (100% of Test items for dual-annotator Cohen's kappa)
            if split_name == "test" and reviewer and reviewer != owner:
                member_rows[reviewer].append(
                    {
                        **base,
                        "Nhiệm vụ": "2 - Duyệt chéo (Test)",
                        "Kết quả duyệt (Điền: Đúng / Sửa)": _label_to_vi(ann.get("agreement_label_b", "")),
                        "Ghi chú sửa (Bỏ trống nếu Đúng)": ann.get("review_note_b", ""),
                    }
                )

    out_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, dict[str, int]] = {}
    for member in sorted(member_rows.keys()):
        rows = sorted(member_rows[member], key=lambda r: (r["Nhiệm vụ"], r["Ma_ID_Khong_Sua"]))
        out_path = out_dir / f"phan_cong_{member}.csv"
        with out_path.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=SHEET_COLUMNS)
            writer.writeheader()
            for idx, item in enumerate(rows, 1):
                item["STT"] = idx
                writer.writerow(item)
        primary_cnt = sum(1 for r in rows if r["Nhiệm vụ"].startswith("1"))
        cross_cnt = sum(1 for r in rows if r["Nhiệm vụ"].startswith("2"))
        summary[member] = {"primary": primary_cnt, "cross_check_test": cross_cnt, "total": len(rows)}

    guide_lines = [
        "# Hướng dẫn duyệt bộ câu hỏi Benchmark v2 (3 bước đơn giản)",
        "",
        "Toàn bộ câu hỏi và điều luật trích dẫn đã được soạn sẵn từ bộ văn bản chuẩn. Mỗi thành viên **chỉ cần mở đúng 1 file của mình** (bằng Excel hoặc Google Sheets) và đọc kiểm tra.",
        "",
        "## Các bước thực hiện",
        "1. **Mở file của bạn:** `phan_cong_Dev1.csv` → `phan_cong_Dev5.csv`.",
        "2. **Đọc từng dòng:** Xem `Câu hỏi` (có tự nhiên, rõ nghĩa không?) và cột `Điều luật trích dẫn & Ý chính gợi ý` (có hợp lý và đúng luật tại `Ngày áp dụng` không?).",
        "3. **Điền đúng 2 cột cuối trước mã ID:**",
        "   - Cột **`Kết quả duyệt (Điền: Đúng / Sửa)`**: chỉ gõ **`Đúng`** nếu câu hỏi + điều luật ổn, hoặc gõ **`Sửa`** nếu thấy sai/khó hiểu/nhầm luật.",
        "   - Cột **`Ghi chú sửa (Bỏ trống nếu Đúng)`**: nếu đã điền `Đúng` thì **để trống**; nếu điền `Sửa` thì ghi ngắn gọn chỗ cần sửa (VD: *Đổi thành Khoản 3*, *Câu hỏi hơi tối nghĩa*).",
        "   - **Lưu ý:** Không xóa hoặc sửa cột cuối `Ma_ID_Khong_Sua` để hệ thống tự gom kết quả.",
        "",
        "## Phân công khối lượng (mỗi người ~1–2 giờ)",
        "| Thành viên | File của bạn | Duyệt chính | Duyệt chéo (Test) | Tổng dòng |",
        "|---|---|---:|---:|---:|",
    ]
    for member, stats in summary.items():
        guide_lines.append(
            f"| **{member}** | `phan_cong_{member}.csv` | {stats['primary']} | {stats['cross_check_test']} | **{stats['total']}** |"
        )
    guide_lines.extend(
        [
            "",
            "Sau khi duyệt xong, gửi lại đúng file CSV của bạn cho Tech Lead (Dev 5) để tự động ghép vào bộ Gold v2 và tính chỉ số đồng thuận Cohen's κ.",
        ]
    )
    (out_dir / "HUONG_DAN_NHOM.md").write_text("\n".join(guide_lines) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export 5 simple per-member Vietnamese review CSVs.")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "drafts")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "review_sheets")
    parser.add_argument("--corpus-manifest", type=Path, default=(ROOT / "../corpus_v3_20261130/corpus_final_manifest.csv").resolve())
    parser.add_argument("--backlog", type=Path, default=ROOT / "cluster_backlog.csv")
    args = parser.parse_args(argv)

    summary = export_member_sheets(args.data_dir, args.out_dir, args.corpus_manifest, args.backlog)
    print(json.dumps({"out_dir": str(args.out_dir), "members": summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
