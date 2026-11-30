"""Topic check: classify ready docs by title into fine topics and compare with the assigned group.

Run after assemble_final.py:  python -X utf8 tools_session1/topic_check.py
Output: topic_check.csv (one row per ready national doc) + summary on stdout.
"""
import csv
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# topic -> (expected group, title regex). Order only matters for display.
TOPICS = {
    "hon_nhan_gia_dinh": ("G1", r"hôn nhân|kết hôn|ly hôn|vợ chồng|gia đình|cấp dưỡng|mang thai hộ|thụ tinh|sinh sản|ngoài giá thú|xác định lại giới tính|tiền hôn nhân"),
    "ho_tich": ("G1", r"hộ tịch|khai sinh|khai tử|giám hộ|nhận cha|nhận con|nhận mẹ|tình trạng hôn nhân|cải chính|xác định lại dân tộc"),
    "nuoi_con_nuoi": ("G1", r"con nuôi"),
    "quoc_tich": ("G2", r"quốc tịch"),
    "chung_thuc_cong_chung": ("G2", r"chứng thực|công chứng|hợp pháp hóa lãnh sự|chứng nhận lãnh sự"),
    "ly_lich_tu_phap": ("G2", r"lý lịch tư pháp"),
    "tro_giup_phap_ly": ("G2", r"trợ giúp pháp lý"),
    "hoa_giai_pbgdpl": ("G2", r"hòa giải|hoà giải|phổ biến, giáo dục pháp luật|tiếp cận pháp luật|hương ước|quy ước"),
    "thi_hanh_an_dan_su": ("G2", r"thi hành án|thừa phát lại|chấp hành viên"),
    "tuong_tro_tu_phap": ("G2", r"tương trợ tư pháp|ủy thác tư pháp|uỷ thác tư pháp"),
    "giam_dinh_tu_phap": ("G2", r"giám định tư pháp"),
    "cu_tru_can_cuoc": ("G3", r"cư trú|căn cước|chứng minh nhân dân|hộ khẩu"),
    "tre_em_nct_nkt_bdg": ("G3", r"trẻ em|người cao tuổi|người khuyết tật|bình đẳng giới|người chưa thành niên"),
    "dan_su_to_tung": ("G3", r"(?<!thi hành án )(?<!vụ việc )dân sự|thừa kế|án phí|lệ phí tòa án|lệ phí toà án"),
    "an_le": ("G3", r"^án lệ|án lệ số"),
}
# Cross-cutting: not a topic of its own, flagged separately.
CROSS = {
    "xu_phat_vphc": r"xử phạt|vi phạm hành chính",
    "to_chuc_bo_may": r"chức năng, nhiệm vụ|cơ cấu tổ chức|tổ chức bộ máy|biên chế|chức danh nghề nghiệp|tiêu chuẩn chức danh",
    "tai_chinh_ke_toan": r"kế toán|quản lý tài chính|kinh phí|ngân sách|mức thu|lệ phí|phí ",
    "tthc_cong_bo": r"công bố thủ tục hành chính|công bố danh mục thủ tục|thủ tục hành chính",
}
TOPIC_RE = {k: re.compile(p, re.I) for k, (_, p) in TOPICS.items()}
CROSS_RE = {k: re.compile(p, re.I) for k, p in CROSS.items()}

rows = [r for r in csv.DictReader((ROOT / "corpus_final_manifest.csv").open(encoding="utf-8-sig"))
        if r["readiness"] in ("ready", "ready_verify_status")]
out, stats, verdicts = [], Counter(), Counter()
for r in rows:
    title = r["title"] or ""
    group = r["group"][:2]
    topics = [k for k, rx in TOPIC_RE.items() if rx.search(title)]
    expected = sorted({TOPICS[k][0] for k in topics})
    cross = [k for k, rx in CROSS_RE.items() if rx.search(title)]
    if r["kind"] == "precedent" or r["structure"] == "precedent":
        verdict = "precedent"
    elif not topics:
        verdict = "no_topic_in_title"
    elif group in expected and len(expected) == 1:
        verdict = "match"
    elif group in expected:
        verdict = "multi_topic_includes_group"
    else:
        verdict = "mismatch"
    verdicts[(r["group"], verdict)] += 1
    for k in topics:
        stats[(r["group"], k)] += 1
    out.append({"doc_key": r["doc_key"], "group": r["group"], "verdict": verdict,
                "expected_groups": "/".join(expected), "topics": ";".join(topics), "cross": ";".join(cross),
                "so_ky_hieu": r["so_ky_hieu"], "tinh_trang": r["tinh_trang"], "title": title})

with (ROOT / "topic_check.csv").open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, list(out[0]))
    w.writeheader()
    w.writerows(sorted(out, key=lambda x: (x["verdict"], x["group"], x["expected_groups"], x["doc_key"])))

print(len(out), "ready national docs")
for g in sorted({r["group"] for r in rows}):
    print(g, {v: n for (gg, v), n in verdicts.items() if gg == g})
print("topic counts by group:")
for g in sorted({r["group"] for r in rows}):
    print(" ", g, sorted(((k, n) for (gg, k), n in stats.items() if gg == g), key=lambda x: -x[1]))
