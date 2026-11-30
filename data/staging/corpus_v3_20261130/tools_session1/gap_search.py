"""Find in-topic central documents in both HF datasets that are not in staging, the 85 or drops.
usage: gap_search.py <out.csv>   (run from D:/AI_PRJ/corpus_v3_staging)"""
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

B = Path("D:/AI_PRJ/corpus_crawl_2026-11-29")
sys.path.insert(0, "scripts")
sel = {}
exec(Path("scripts/select_v3.py").read_text(encoding="utf-8").split("meta = pq.read_table")[0], sel)
norm, SKIP, NORMATIVE, LOCAL_AUTH, group = sel["norm"], sel["SKIP"], sel["NORMATIVE"], sel["LOCAL_AUTH"], sel["group"]
IN85 = sel["IN85"]

man = list(csv.DictReader(open("manifest.csv", encoding="utf-8-sig")))
drops = list(csv.DictReader(open("drops.csv", encoding="utf-8-sig")))
have_ids = {(r["source"], r["source_id"]) for r in man} | {tuple(r["doc"].split(":", 1)) for r in drops}
have_num = {(norm(r["so_ky_hieu"]), r["ngay_ban_hanh"][-4:]) for r in man if r["so_ky_hieu"] not in ("Không số", "Khongso")}
have_title = {norm(r["title"])[-60:] for r in man}

EXTRA_KW = re.compile(r"thừa kế|di chúc|di sản|tài sản chung|vợ chồng|cha mẹ|người chưa thành niên|"
                      r"giám định tư pháp|biện pháp bảo đảm|giao dịch bảo đảm|bồi thường của nhà nước|"
                      r"trách nhiệm bồi thường|luật sư|đấu giá tài sản|quản tài viên|trọng tài thương mại|"
                      r"xử lý vi phạm hành chính|tư pháp xã|công chức tư pháp", re.I)
VALUABLE_SKIP = re.compile(r"công bố thủ tục|chuẩn hóa thủ tục|thủ tục hành chính", re.I)
NOT_NORM_OK = {"Điều ước quốc tế", "Hiệp định", "Công ước", "Thỏa thuận quốc tế", "Nghị định thư"}
out = []


def known(source, i, number, title, day):
    if (source, str(i)) in have_ids:
        return True
    if number and number not in ("Không số", "Khongso") and (norm(number), (day or "")[-4:]) in have_num:
        return True
    if norm(number) in IN85 and number not in ("Không số", "Khongso"):
        return True
    return norm(title)[-60:] in have_title


for m in pq.read_table(B / "hf_th1nhng0/data/metadata.parquet").to_pylist():
    if m["pham_vi"] not in ("Trung ương", "Toàn quốc") or LOCAL_AUTH.search(m["co_quan_ban_hanh"] or ""):
        continue
    t, typ = m["title"] or "", m["loai_van_ban"] or ""
    g = group(m)
    cat = None
    if g and typ not in NORMATIVE and typ in NOT_NORM_OK:
        cat = "a_treaty_type"
    elif g and typ in NORMATIVE and SKIP.search(t) and VALUABLE_SKIP.search(t):
        cat = "b_tthc_skipped"
    elif g and typ in NORMATIVE and SKIP.search(t):
        cat = "b_other_skipped"
    elif not g and typ in NORMATIVE and EXTRA_KW.search(t) and not SKIP.search(t):
        cat = "c_new_topic"
    if cat and not known("vbpl", m["id"], m["so_ky_hieu"], t, m["ngay_ban_hanh"]):
        out.append({"cat": cat, "source": "vbpl", "id": m["id"], "group": g or "", "type": typ,
                    "number": m["so_ky_hieu"], "date": m["ngay_ban_hanh"], "status": m["tinh_trang_hieu_luc"],
                    "title": " ".join(t.split())[:200]})

tv = pq.read_table(B / "hf_nhn309261/metadata/data-00000-of-00001.parquet",
                   columns=["id", "document_number", "title", "legal_type", "issuing_authority", "issuance_date"]).to_pylist()
for r in tv:
    t, typ, num = r["title"] or "", r["legal_type"] or "", r["document_number"] or ""
    if re.search(r"UBND|HĐND|SYT|STP", num) or LOCAL_AUTH.search(r["issuing_authority"] or "") or typ == "Công văn":
        continue
    g = group({"title": t, "linh_vuc": ""})
    cat = None
    if g and typ in NOT_NORM_OK | {"Điều ước quốc tế"}:
        cat = "a_treaty_type"
    elif g and SKIP.search(t) and VALUABLE_SKIP.search(t):
        cat = "b_tthc_skipped"
    elif g and not SKIP.search(t) and typ in NORMATIVE:
        cat = "d_tvpl_in_topic"
    elif not g and typ in NORMATIVE and EXTRA_KW.search(t) and not SKIP.search(t):
        cat = "c_new_topic"
    if cat and not known("tvpl", r["id"], num, t, r["issuance_date"]):
        out.append({"cat": cat, "source": "tvpl", "id": r["id"], "group": g or "", "type": typ, "number": num,
                    "date": r["issuance_date"], "status": "", "title": " ".join(t.split())[:200]})

with open(sys.argv[1], "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(out[0]))
    w.writeheader()
    w.writerows(out)
print(len(out), Counter((o["cat"], o["source"]) for o in out))
print(Counter((o["cat"], o["group"]) for o in out))
