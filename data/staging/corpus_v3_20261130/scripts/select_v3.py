"""Select central normative docs for the 'HNGD + hanh chinh tu phap' corpus from th1nhng0 metadata."""
import csv
import json
import re
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

B = Path("D:/AI_PRJ/corpus_crawl_2026-11-29")
OUT = Path("D:/AI_PRJ/corpus_v3_staging")
OUT.mkdir(exist_ok=True)


def norm(s):
    s = (s or "").lower().replace("đ", "d").replace("ð", "d").replace("с", "c").replace("р", "p")
    return re.sub(r"[^0-9a-z]", "", s)


rep = json.load(open(B / "chunking_report_trial.json", encoding="utf-8"))
IN85 = {norm(re.sub(r"^(bl|l|nd|nq|tt|ttlt)_", "", Path(f).stem)) for f in rep["included_source_files"]}

NORMATIVE = {"Luật", "Bộ luật", "Pháp lệnh", "Nghị định", "Nghị quyết", "Nghị quyết liên tịch", "Thông tư",
             "Thông tư liên tịch", "Văn bản hợp nhất", "Sắc lệnh", "Quyết định", "Hiến pháp"}
LOCAL_AUTH = re.compile(r"nhân dân (tỉnh|thành phố|huyện|quận|xã)|ủy ban nhân dân|uỷ ban nhân dân|hội đồng nhân dân", re.I)
SKIP = re.compile(
    r"kế hoạch|đề án|chương trình|chỉ thị|phê duyệt|kiện toàn|thành lập|công bố thủ tục|"
    r"kinh phí|ngân sách|dự toán|quyết toán|biên chế|chức năng, nhiệm vụ|cơ cấu tổ chức|thi đua|khen thưởng|"
    r"tổng kết|sơ kết|tháng hành động|ngày gia đình|giải thưởng|tuyên truyền|phổ biến .*cho cán bộ|"
    r"đính chính|cải chính sắc lệnh|thống kê|báo cáo|"
    # individual nationality decisions, non-family "quốc tịch"/"chứng thực"/"cư trú" senses
    r"cho (thôi|nhập|trở lại|giữ) quốc tịch|xin (thôi|nhập)|tàu bay|tàu biển|phương tiện|"
    r"chữ ký số|chứng thư số|chữ ký điện tử|ngoại tệ|tín dụng|ngân hàng|tài khoản|cho vay|"
    # internal HR / staff regimes / criminal / unrelated
    r"phụ cấp|bồi dưỡng|trang phục|công chức|viên chức|tổ chức, cán bộ|cán bộ, nhân viên|phân cấp quản lý|"
    r"tiền lương|thâm niên|chế độ .*(đối với|cho) (cán bộ|chấp hành viên)|phạm nhân|án phạt|cải tạo|"
    r"quyền tác giả|sở hữu trí tuệ|di tích|bảo tàng|danh lam|tinh dầu|kiểm tra và xử lý văn bản|"
    r"quỹ bảo trợ|ngày truyền thống|ban công tác|chuẩn phát triển|hình sự(?!.*dân sự)|"
    r"trại giam|vật chứng|tạm giữ|sữa|thực phẩm|diễn đàn|ma tuý|ma túy|bán dâm|tủ sách|tuyển chọn|đầu tư", re.I)

G1_LV = {"Hộ tịch", "Nuôi con nuôi", "Gia đình", "Hộ tịch, quốc tịch, chứng thực, Nuôi con nuôi"}
G1_KW = re.compile(r"hôn nhân|kết hôn|ly hôn|hộ tịch|khai sinh|khai tử|con nuôi|giám hộ|nhận cha|nhận con|"
                   r"cấp dưỡng|ngoài giá thú|xác định lại giới tính|mang thai hộ|hỗ trợ sinh sản|thụ tinh|"
                   r"bạo lực gia đình|tình trạng hôn nhân", re.I)
G2_LV = {"Hộ tịch, quốc tịch, chứng thực", "Hành chính tư pháp", "Thi hành án dân sự",
         "Trợ giúp pháp lý", "Phổ biến, giáo dục pháp luật, hòa giải ở cơ sở", "Tổ chức hoạt động hòa giải ở cơ sở",
         "Lý lịch tư pháp"}
G2_KW = re.compile(r"quốc tịch|chứng thực|thi hành án dân sự|trợ giúp pháp lý|hòa giải|hoà giải|lý lịch tư pháp|"
                   r"công chứng|thừa phát lại|tương trợ tư pháp", re.I)
G3_LV = {"Đăng ký, quản lý cư trú", "Bảo vệ và chăm sóc trẻ em"}
G3_KW = re.compile(r"cư trú|căn cước|trẻ em|người cao tuổi|bình đẳng giới|bộ luật dân sự|luật dân sự|"
                   r"tố tụng dân sự|án phí|lệ phí tòa án|người khuyết tật", re.I)
G3_NOISE = re.compile(r"xuất cảnh|nhập cảnh|người nước ngoài tại việt nam|tạm giữ|tạm giam|cư trú bắt buộc|"
                      r"thẻ căn cước.*(chíp|kỹ thuật|mẫu thẻ)|trường|giáo dục mầm non|y tế học đường|tiêm chủng|"
                      r"dinh dưỡng|vui chơi|sách|xuất bản|phim|truyền hình|bảo hiểm y tế", re.I)


def group(m):
    t = m["title"] or ""
    lv = {v.strip() for v in str(m["linh_vuc"] or "").split(";")} | {str(m["linh_vuc"] or "").strip()}
    if lv & G1_LV or G1_KW.search(t):
        return "G1_hngd_hotich"
    if lv & G2_LV or G2_KW.search(t):
        return "G2_hanh_chinh_tu_phap"
    if (lv & G3_LV or G3_KW.search(t)) and not G3_NOISE.search(t):
        return "G3_dan_su_lien_quan"
    return None


meta = pq.read_table(B / "hf_th1nhng0/data/metadata.parquet").to_pylist()
sel, why = [], Counter()
for m in meta:
    if m["pham_vi"] not in ("Trung ương", "Toàn quốc") or LOCAL_AUTH.search(m["co_quan_ban_hanh"] or ""):
        continue
    g = group(m)
    if not g:
        continue
    if m["loai_van_ban"] not in NORMATIVE:
        why["type:" + str(m["loai_van_ban"])] += 1
        continue
    if SKIP.search(m["title"] or ""):
        why["skip_title"] += 1
        continue
    if norm(m["so_ky_hieu"]) in IN85 and m["so_ky_hieu"] not in ("Không số",):
        why["in85"] += 1
        continue
    sel.append({"group": g, **m})

print("selected", len(sel), dict(why))
print(Counter(x["group"] for x in sel))
for g in sorted({x["group"] for x in sel}):
    s = [x for x in sel if x["group"] == g]
    print(g, "types", Counter(x["loai_van_ban"] for x in s).most_common(8))
    print(g, "status", Counter(x["tinh_trang_hieu_luc"] for x in s).most_common())
with (OUT / "select_vbpl_raw.csv").open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(sel[0]))
    w.writeheader()
    w.writerows(sel)
