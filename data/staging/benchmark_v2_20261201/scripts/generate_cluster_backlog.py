"""Generate a zero-leakage Dev/Test topic cluster backlog from Corpus v3 manifest.

Reads data/staging/corpus_v3_20261130/corpus_final_manifest.csv and outputs
cluster_backlog.csv allocating all 570 Benchmark v2 questions (300+60 Dev, 150+60 Test)
across disjoint topic clusters and 5 annotators (Dev1..Dev5) with zero Dev/Test cluster overlap.
"""
from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS_MANIFEST = ROOT.parent / "corpus_v3_20261130" / "corpus_final_manifest.csv"

# Disjoint legal-topic clusters (zero cluster_id overlap between Dev and Test).
# Positive Dev = 300 (G1=130, G2=90, G3=80); Positive Test = 150 (G1=65, G2=45, G3=40).
# Negative Dev = 60; Negative Test = 60.
CLUSTERS = [
    # --- G1_hngd_hotich (Dev=130, Test=65) ---
    ("G1_DEV_01", "dev", "positive", "G1_hngd_hotich", "single_doc_lookup", 22, "Dev1", "Dev2", "Điều kiện kết hôn, cấm kết hôn, thẩm quyền đăng ký kết hôn trong nước", "121vbhnvpqh|401vbhnbtp"),
    ("G1_DEV_02", "dev", "positive", "G1_hngd_hotich", "multi_doc_synthesis", 25, "Dev1", "Dev3", "Chế độ tài sản vợ chồng, tài sản chung/riêng và tặng cho tài sản chung", "121vbhnvpqh|012016ttlttandtcvksndtcbtp|anle802025al|anle822025al"),
    ("G1_DEV_03", "dev", "positive", "G1_hngd_hotich", "single_doc_lookup", 20, "Dev2", "Dev4", "Đăng ký khai sinh, khai tử, thay đổi cải chính hộ tịch và trích lục", "401vbhnbtp|3884vbhnbtp|4510vbhnbtp"),
    ("G1_DEV_04", "dev", "positive", "G1_hngd_hotich", "multi_doc_synthesis", 20, "Dev2", "Dev5", "Nuôi con nuôi trong nước, điều kiện người nhận nuôi và đăng ký nuôi con nuôi", "410vbhnbtp|3845vbhnbtp|anle612023al"),
    ("G1_DEV_05", "dev", "positive", "G1_hngd_hotich", "temporal_as_of", 23, "Dev3", "Dev1", "Hôn nhân thực tế trước 1987 / 1987-2001 và hiệu lực Luật HNGĐ 1959/1986/2000", "2sl|vbpl:2798|352000qh10|012001ttlttandtcvksndtcbtp|anle412021al"),
    ("G1_DEV_06", "dev", "positive", "G1_hngd_hotich", "procedural_exception_precedent", 20, "Dev4", "Dev2", "Phòng, chống bạo lực gia đình, phối hợp liên ngành và hỗ trợ y tế nạn nhân", "212016qdttg|242017ttbyt|1442021ndcp|6545vbhnbtp"),
    ("G1_TEST_01", "test", "positive", "G1_hngd_hotich", "single_doc_lookup", 15, "Dev3", "Dev5", "Ly hôn đơn phương, thuận tình ly hôn, hạn chế quyền yêu cầu ly hôn", "121vbhnvpqh|012016ttlttandtcvksndtcbtp"),
    ("G1_TEST_02", "test", "positive", "G1_hngd_hotich", "multi_doc_synthesis", 16, "Dev4", "Dev1", "Quyền nuôi con sau ly hôn, con dưới 36 tháng tuổi và nghĩa vụ cấp dưỡng", "121vbhnvpqh|anle542022al|anle622023al|1002015qh13"),
    ("G1_TEST_03", "test", "positive", "G1_hngd_hotich", "multi_doc_synthesis", 12, "Dev5", "Dev2", "Kết hôn, hộ tịch và nuôi con nuôi có yếu tố nước ngoài (cơ quan đại diện, Công ước La Haye)", "4449vbhnbng|964vbhnbtp|tvpl:144510|376qdbtp"),
    ("G1_TEST_04", "test", "positive", "G1_hngd_hotich", "temporal_as_of", 12, "Dev1", "Dev4", "Chuyển tiếp xử phạt VPHC HNGĐ & PCBLGĐ (NĐ 167/2013 -> 144/2021 -> 82/2020 -> 109/2026) và mang thai hộ", "1672013ndcp|1442021ndcp|822020ndcp|1092026ndcp|02vbhnbyt"),
    ("G1_TEST_05", "test", "positive", "G1_hngd_hotich", "procedural_exception_precedent", 10, "Dev2", "Dev3", "Hủy kết hôn trái pháp luật, xác định cha mẹ con và xác định lại giới tính", "anle532022al|882008ndcp|01vbhnbyt|163qdbtp|3671qdbtp"),
    # --- G2_hanh_chinh_tu_phap (Dev=90, Test=45) ---
    ("G2_DEV_01", "dev", "positive", "G2_hanh_chinh_tu_phap", "single_doc_lookup", 20, "Dev3", "Dev4", "Nhập, trở lại, thôi quốc tịch Việt Nam và giấy tờ quốc tịch", "53vbhnvpqh|1912025ndcp|122025ttbtp"),
    ("G2_DEV_02", "dev", "positive", "G2_hanh_chinh_tu_phap", "multi_doc_synthesis", 20, "Dev4", "Dev5", "Công chứng hợp đồng giao dịch, quyền nghĩa vụ công chứng viên và phí công chứng", "109vbhnvpqh|1042025ndcp|052025ttbtp|61vbhnbtc"),
    ("G2_DEV_03", "dev", "positive", "G2_hanh_chinh_tu_phap", "single_doc_lookup", 18, "Dev5", "Dev1", "Cấp bản sao từ sổ gốc, chứng thực bản sao, chứng thực chữ ký và lệ phí", "753vbhnbtp|012020ttbtp|2262016ttbtc"),
    ("G2_DEV_04", "dev", "positive", "G2_hanh_chinh_tu_phap", "temporal_as_of", 17, "Dev1", "Dev2", "Chuyển tiếp Luật Công chứng 2014 -> 2024 và NĐ Quốc tịch 16/2020 -> 191/2025", "532014qh13|462024qh15|162020ndcp|1912025ndcp"),
    ("G2_DEV_05", "dev", "positive", "G2_hanh_chinh_tu_phap", "procedural_exception_precedent", 15, "Dev2", "Dev3", "Hòa giải ở cơ sở và hòa giải, đối thoại tại Tòa án", "122vbhnvpqh|022020tttandtc|032020tttandtc|162021ndcp|012014nqltcpubtmttqvn"),
    ("G2_TEST_01", "test", "positive", "G2_hanh_chinh_tu_phap", "single_doc_lookup", 12, "Dev1", "Dev3", "Trợ giúp pháp lý: đối tượng được trợ giúp, thủ tục và phối hợp tố tụng", "106vbhnvpqh|3350vbhnbtp|3489vbhnbtp|1442017ndcp"),
    ("G2_TEST_02", "test", "positive", "G2_hanh_chinh_tu_phap", "multi_doc_synthesis", 13, "Dev2", "Dev4", "Phiếu lý lịch tư pháp số 1/2, thủ tục cấp, phí và quản lý CSDL LLTP", "02vbhnvpqh|2162026ndcp|1012026ttbca|162025ttbtc"),
    ("G2_TEST_03", "test", "positive", "G2_hanh_chinh_tu_phap", "temporal_as_of", 10, "Dev4", "Dev5", "Chuyển tiếp Thi hành án dân sự (VBHN 115 -> Luật 106/2025) và Giám định tư pháp (13/2012 -> 105/2025)", "115vbhnvpqh|1062025qh15|1522026ndcp|132012qh13|1052025qh15"),
    ("G2_TEST_04", "test", "positive", "G2_hanh_chinh_tu_phap", "procedural_exception_precedent", 10, "Dev5", "Dev1", "Tương trợ tư pháp dân sự quốc tế và nguyên tắc xử lý VPHC lĩnh vực tư pháp", "082007qh12|922008ndcp|152012qh13|882025qh15|tvpl:113934"),
    # --- G3_dan_su_lien_quan (Dev=80, Test=40) ---
    ("G3_DEV_01", "dev", "positive", "G3_dan_su_lien_quan", "single_doc_lookup", 20, "Dev5", "Dev2", "Đăng ký thường trú, tạm trú, lưu trú và cấp/đổi thẻ căn cước", "09vbhnvpqh|702024ndcp|1542024ndcp|1162026ttbca"),
    ("G3_DEV_02", "dev", "positive", "G3_dan_su_lien_quan", "multi_doc_synthesis", 25, "Dev4", "Dev3", "Quyền trẻ em, bảo vệ chăm sóc trẻ em, chăm sóc thay thế và xử phạt VPHC về trẻ em", "108vbhnvpqh|562017ndcp|142020ttbldtbxh|982026ndcp|232010ttbldtbxh"),
    ("G3_DEV_03", "dev", "positive", "G3_dan_su_lien_quan", "temporal_as_of", 20, "Dev2", "Dev1", "Chuyển tiếp BLDS 1995/2005, Pháp lệnh Thừa kế 1990 và Luật CCCD 2014 -> Luật Căn cước 2023", "44lctn|332005qh11|44lcthdnn8|592014qh13|1372015ndcp|262023qh15"),
    ("G3_DEV_04", "dev", "positive", "G3_dan_su_lien_quan", "procedural_exception_precedent", 15, "Dev3", "Dev5", "Di sản thừa kế, di chúc, tài sản chung dòng họ và án lệ thừa kế", "012020nqhdtp|anle052016al|anle062016al|anle242018al|anle262018al"),
    ("G3_TEST_01", "test", "positive", "G3_dan_su_lien_quan", "single_doc_lookup", 13, "Dev1", "Dev2", "Quyền và chế độ hỗ trợ đối với người cao tuổi và người khuyết tật", "392009qh12|16vbhnvpqh|062011ndcp|512010qh12|282012ndcp"),
    ("G3_TEST_02", "test", "positive", "G3_dan_su_lien_quan", "multi_doc_synthesis", 14, "Dev3", "Dev4", "Tố tụng dân sự, thẩm quyền Tòa án, trả lại đơn khởi kiện và biện pháp khẩn cấp tạm thời", "99vbhnvpqh|042017nqhdtp|022020nqhdtp|2052025qh15"),
    ("G3_TEST_03", "test", "positive", "G3_dan_su_lien_quan", "temporal_as_of", 8, "Dev5", "Dev3", "Chuyển tiếp Luật Cư trú (81/2006 -> NĐ 62/2021 -> NĐ 154/2024) và Án phí (PL 10/2009 -> NQ 326/2016)", "812006qh11|312014ndcp|622021ndcp|1542024ndcp|102009ubtvqh12|3262016nqubtvqh14"),
    ("G3_TEST_04", "test", "positive", "G3_dan_su_lien_quan", "procedural_exception_precedent", 5, "Dev2", "Dev5", "Bình đẳng giới, xử phạt VPHC bình đẳng giới và án lệ chia hiện vật tài sản chung", "45vbhnvpqh|702008ndcp|1252021ndcp|762026ndcp|anle672023al|anle682023al"),
    # --- Negative Splits (Dev=60, Test=60) ---
    ("NEG_DEV_OOS", "dev", "negative", "legal_out_of_scope", "legal_out_of_scope", 20, "Dev1", "Dev2", "Ngoài phạm vi: giao thông, thuế, doanh nghiệp, chứng khoán, hình sự chung", ""),
    ("NEG_DEV_CLAR", "dev", "negative", "insufficient_facts", "insufficient_facts", 15, "Dev2", "Dev3", "Thiếu thông tin bắt buộc cần làm rõ (thiếu năm kết hôn, trong nước/nước ngoài...)", ""),
    ("NEG_DEV_TEMP", "dev", "negative", "temporal_gap_or_repealed_trap", "temporal_gap_or_repealed_trap", 15, "Dev3", "Dev4", "Bẫy thời điểm / quy định đã bãi bỏ (hỏi sổ hộ khẩu giấy 2026, hỏi trước hiệu lực)", ""),
    ("NEG_DEV_ADV", "dev", "negative", "false_premise_or_missing_evidence", "false_premise_or_missing_evidence", 10, "Dev4", "Dev5", "Giả định sai / số Điều hoặc Án lệ không tồn tại", ""),
    ("NEG_TEST_OOS", "test", "negative", "legal_out_of_scope", "legal_out_of_scope", 20, "Dev5", "Dev1", "Ngoài phạm vi (chủ đề khác Dev): hải quan, đất đai doanh nghiệp, bảo hiểm xe, sở hữu trí tuệ", ""),
    ("NEG_TEST_CLAR", "test", "negative", "insufficient_facts", "insufficient_facts", 15, "Dev4", "Dev2", "Thiếu thông tin bắt buộc cần làm rõ (chủ đề khác Dev: thừa kế có/không di chúc, con nuôi nước ngoài...)", ""),
    ("NEG_TEST_TEMP", "test", "negative", "temporal_gap_or_repealed_trap", "temporal_gap_or_repealed_trap", 15, "Dev1", "Dev3", "Bẫy hiệu lực (chủ đề khác Dev: NĐ 137/2015 năm 2025, NĐ 144/2021 năm 2026, NĐ 16/2020 năm 2026)", ""),
    ("NEG_TEST_ADV", "test", "negative", "false_premise_or_missing_evidence", "false_premise_or_missing_evidence", 10, "Dev2", "Dev4", "Giả định sai / bịa Điều khoản / trộn thẩm quyền không tồn tại", ""),
]


def main() -> int:
    corpus = {r["doc_key"]: r for r in csv.DictReader(CORPUS_MANIFEST.open(encoding="utf-8-sig"))}
    missing_keys = []
    rows = []
    for cid, split, kind, group, rtype, quota, owner, reviewer, topic, seeds in CLUSTERS:
        seed_list = [s for s in seeds.split("|") if s]
        for sk in seed_list:
            if sk not in corpus or corpus[sk]["readiness"] != "ready":
                missing_keys.append((cid, sk))
        rows.append({
            "cluster_id": cid,
            "split": split,
            "kind": kind,
            "domain_or_category": group,
            "reasoning_or_policy": rtype,
            "target_questions": quota,
            "primary_annotator": owner,
            "secondary_annotator": reviewer,
            "topic_scope": topic,
            "seed_doc_keys": seeds,
        })
    if missing_keys:
        raise SystemExit(f"Invalid or non-ready seed_doc_keys in backlog: {missing_keys}")

    out_path = ROOT / "cluster_backlog.csv"
    with out_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    totals = {}
    for r in rows:
        key = (r["split"], r["kind"])
        totals[key] = totals.get(key, 0) + r["target_questions"]
    print("Wrote", out_path, "| clusters:", len(rows), "| totals:", totals)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
