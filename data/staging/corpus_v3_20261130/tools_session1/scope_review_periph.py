"""Peripheral-scope review G1/G2/G3 (30/11, user: "xóa các văn bản ngoại vi, không xóa nhầm").

Writes scope_review_periph.csv (doc_key, source_ref, decision, reason, title) for every reviewed doc
and prints the SCOPE_DROPS lines to paste. Borderline docs are KEPT.
Run: python -X utf8 tools_session1/scope_review_periph.py
"""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# --- Thi hành án dân sự (separate lĩnh vực from hành chính tư pháp, NĐ 82/2020 / 109/2026) ---
# Keep: current core law + detail decree + procedure TTLT, current fee, and THA items tied to HNGĐ/án phí.
THADS_KEEP = {
    "1062025qh15": "Luật THADS 2025 hiện hành (thi hành án cấp dưỡng, nuôi con)",
    "10vbhnvpqh": "VBHN Luật THADS hiện hành",
    "115vbhnvpqh": "VBHN Luật THADS hiện hành",
    "1522026ndcp": "NĐ hướng dẫn Luật THADS hiện hành",
    "1512026ndcp": "văn phòng THADS, Thừa hành viên (luật 2025, người dân chọn nơi thi hành)",
    "112016ttltbtptandtcvksndtc": "thủ tục THADS, phối hợp liên ngành (còn hiệu lực)",
    "722026ttbtc": "phí THADS hiện hành (người dân nộp)",
    "022005ttlttandtcvksndtcbtpbcabtc": "miễn, giảm thi hành án phí/án phí",
    "09ttln": "thi hành án cấp dưỡng trong bản án",
    "09btpbtctandtcvksndtcttlt": "thi hành án cấp dưỡng trong bản án",
    "1092026ndcp": "xử phạt VPHC gồm HNGĐ",
    "1172024ndcp": "xử phạt VPHC gồm HNGĐ",
    "162007ttltbldtbxhbtc": "xử phạt VPHC gồm HNGĐ",
    "462vbhnbtp": "xử phạt VPHC gồm HNGĐ",
    "6545vbhnbtp": "xử phạt VPHC gồm HNGĐ",
    "672015ndcp": "xử phạt VPHC gồm HNGĐ",
    "822020ndcp": "xử phạt VPHC gồm HNGĐ",
}

# --- Other peripheral docs: explicit drops with reason ---
DROP = {
    # tổ chức bộ máy / chức danh / cán bộ
    "1195qdbtp": "tổ chức bộ máy (Vụ Con nuôi)", "2278qdbtp": "tổ chức bộ máy (Cục Con nuôi)",
    "3139qdbtp": "tổ chức bộ máy (Cục Con nuôi)", "639qdbtp": "tổ chức bộ máy (Cục Con nuôi)",
    "25022006qdbtp": "tổ chức bộ máy (Cục Con nuôi quốc tế)", "1198qdbtp": "tổ chức bộ máy (Cục HTQTCT)",
    "1491qdbtp": "tổ chức bộ máy (Cục HTQTCT)", "283qdbtp": "tổ chức bộ máy (Cục HTQTCT)",
    "4581998qdbtp": "tổ chức bộ máy (Cục TGPL)", "132024ttbtp": "chức danh nghề nghiệp LLTP",
    "142024ttbtp": "thăng hạng chức danh LLTP", "152024ttbtp": "chức danh nghề nghiệp công chứng viên, đấu giá viên",
    "362006ndcp": "tổ chức thanh tra dân số, gia đình, trẻ em (2006)",
    # TGPL nội bộ
    "022008qdbtp": "quy chế mẫu Trung tâm TGPL (tổ chức)", "032008qdbtp": "điều lệ mẫu CLB TGPL",
    "052008qdbtp": "quy chế cộng tác viên TGPL", "3582003qdbtp": "quy chế cộng tác viên TGPL",
    "4591998qdbtp": "quy chế cộng tác viên TGPL", "082008qdbtp": "quy chế Quỹ TGPL",
    "2582002qdbtp": "quy chế Quỹ TGPL", "412009ttbtc": "tài chính Quỹ TGPL", "1742012ttbtc": "tài chính Quỹ TGPL",
    # tài chính nội bộ / bãi bỏ không liên quan
    "1161998tttc": "tài chính Hội người cao tuổi", "472006qdbtc": "tài chính Quỹ chăm sóc NCT",
    "132026ttbtc": "bãi bỏ quy chế tài chính Quỹ NCT", "442024ttbtc": "bãi bỏ TTLT tài chính giáo dục",
    "562005ttltbtcbldtbxh": "trợ cấp tại cơ sở chữa bệnh cho người không nơi cư trú (BLĐTBXH)",
    # BHXH / liên thông nội bộ, đề án, kế hoạch
    "1199qdbhxh": "dịch vụ công BHXH ốm đau thai sản", "1674qdbhxh": "quy trình BHXH ốm đau thai sản",
    "3504qdbhxh": "quy trình BHXH trợ cấp mai táng", "706qdbhxh": "quy trình liên thông nội bộ BHXH",
    "1449qdbhxh": "quy trình liên thông nội bộ BHXH", "976qdbhxh": "quy trình liên thông nội bộ BHXH",
    "3509qdbhxh": "thí điểm liên thông nội bộ BHXH", "69qdttg": "liên thông dữ liệu cho chế độ BHXH",
    "1299qdttg": "đề án liên thông (chính sách)", "2015qdbtp": "kế hoạch thực hiện đề án",
    "1380qdttg": "đề án liên thông (chính sách)", "239tbvpcp": "thông báo kết luận cuộc họp",
    "11862qdubnd": "văn bản địa phương HCM 2014 chỉ bãi bỏ quy chế một cửa",
    # y tế hành chính / kỹ thuật
    "1972qdbyt": "công nhận cơ sở y tế", "2364qdbyt": "công nhận cơ sở y tế", "871qdsyt": "công nhận cơ sở y tế (Sở Y tế HCM)",
    "5859qdbyt": "tài liệu đào tạo cán bộ y tế", "122012ttbyt": "quy trình kỹ thuật y khoa (hết hiệu lực)",
    # thống kê / báo cáo cũ
    "07ttlb": "tổng kiểm tra đăng ký hộ tịch + điều tra dân số 1960", "23dctt": "báo cáo thống kê hộ tịch 1957",
    # PBGDPL / hương ước / tiếp cận pháp luật / hòa giải thương mại / khác
    "032000ttltbtpbvhttbttubtmttqvn": "hương ước, quy ước", "222018qdttg": "hương ước, quy ước",
    "072017ttbtp": "chỉ tiêu tiếp cận pháp luật", "142017qdttg": "bãi bỏ chuẩn tiếp cận pháp luật",
    "022018ttbtp": "hòa giải thương mại (ngoài phạm vi)", "162025ttbkhcn": "chứng thực chữ ký điện tử (không phải chứng thực bản sao)",
    "152013ttltbtpbgtvtbtnmtbca": "đăng ký giao dịch bảo đảm (ngoài phạm vi)",
    "712016ndcp": "thi hành án hành chính", "01ttln_19920110": "xử lý tài sản trong vụ án (1992, hết hiệu lực)",
}

THA_TOPIC = "thi_hanh_an_dan_su"
rows = list(csv.DictReader((ROOT / "topic_check.csv").open(encoding="utf-8-sig")))
man = {r["doc_key"]: r for r in csv.DictReader((ROOT / "manifest.csv").open(encoding="utf-8-sig"))}
out = []
for r in rows:
    k = r["doc_key"]
    is_tha = THA_TOPIC in r["topics"] or "thừa phát lại" in r["title"].lower() or "chấp hành viên" in r["title"].lower()
    if k in DROP:
        decision, reason = "drop", DROP[k]
    elif is_tha and k in THADS_KEEP:
        decision, reason = "keep", THADS_KEEP[k]
    elif is_tha and r["group"].startswith("G2"):
        decision, reason = "drop", "thi hành án dân sự ngoài phần cốt lõi hiện hành (tổ chức/kế toán/quân đội/biểu mẫu/thừa phát lại/hết hiệu lực)"
    elif is_tha:
        decision, reason = "keep", "THA gắn HNGĐ/án phí (không thuộc G2)"
    else:
        continue
    m = man[k]
    out.append({"doc_key": k, "source_ref": f"{m['source']}:{m['source_id']}",
                "group": r["group"], "decision": decision, "reason": reason, "so_ky_hieu": r["so_ky_hieu"],
                "tinh_trang": r["tinh_trang"], "title": r["title"]})
missing = (set(DROP) | set(THADS_KEEP)) - {o["doc_key"] for o in out}
assert not missing, f"unknown keys: {missing}"
with (ROOT / "scope_review_periph.csv").open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, list(out[0]))
    w.writeheader()
    w.writerows(sorted(out, key=lambda o: (o["decision"], o["group"], o["doc_key"])))
print("drop", sum(o["decision"] == "drop" for o in out), "keep", sum(o["decision"] == "keep" for o in out))
