"""Write selected family-law precedents into the staging corpus (separate from the rebuildable manifest)."""
import csv
import json
import re
from pathlib import Path

import pyarrow.parquet as pq

D = Path("D:/AI_PRJ/corpus_crawl_2026-11-29")
OUT = Path("D:/AI_PRJ/corpus_v3_staging/precedents")
OUT.mkdir(exist_ok=True)
SEL = {
    "G1_hngd_hotich": ["03/2016/AL", "04/2016/AL", "41/2021/AL", "53/2022/AL", "54/2022/AL", "61/2023/AL", "62/2023/AL", "80/2025/AL"],
    "G3_dan_su_lien_quan": ["05/2016/AL", "06/2016/AL", "16/2017/AL", "24/2018/AL", "26/2018/AL", "34/2020/AL", "67/2023/AL", "68/2023/AL"],
}
pages = {o["number"]: o for o in json.load(open(D / "anle_raw/anle_pages.json", encoding="utf-8")) if o["number"]}
END = re.compile(r"\n(\d+ Bình luận|Bình luận|Tin cùng chuyên mục|Tin liên quan|Bài viết liên quan|Cải chính:|Ý kiến bạn đọc|Gửi bình luận)")
rows = []
for group, nums in SEL.items():
    for num in nums:
        o = pages[num]
        b = o["body"]
        m = re.search(r"Án lệ (số\s*)?" + re.escape(num.split("/")[0].lstrip("0") or "0") + r"?.{0,20}được Hội đồng Thẩm phán", b)
        m = m or re.search(r"được Hội đồng Thẩm phán Tòa án nhân dân tối cao thông qua", b)
        start = b.rfind("\n", 0, m.start()) + 1 if m else 0
        e = END.search(b, start + 2000)
        text = b[start:e.start() if e else len(b)].strip()
        lines = text.splitlines()
        for i, ln in enumerate(lines):
            if re.match(r"^(Bài liên quan|Ảnh minh họa|Ảnh minh hoạ|Tin liên quan)\b", ln):
                lines = lines[:i]
                break
        while lines and (re.search(r"[-–]\s*Ảnh\s*:|\(Ảnh", lines[-1]) or
                         (len(lines[-1]) <= 25 and (lines[-1].isupper() or len(lines[-1].split()) <= 3))):
            lines.pop()  # author byline / tag words
        text = "\n".join(lines)
        title = re.search(r"Án lệ số[^\n]+", b)
        fn = "anle_" + num.replace("/AL", "").replace("/", "_") + ".txt"
        (OUT / fn).write_text(f"Án lệ số {num}\n{text}\n", encoding="utf-8")
        rows.append({"doc_key": "anle" + num.replace("/", "").lower(), "group": group, "source": "tapchitoaan.vn",
                     "source_ref": "https://tapchitoaan.vn/" + o["slug"], "so_ky_hieu": num,
                     "title": title.group(0)[:200] if title else num, "loai": "Án lệ", "chars": len(text),
                     "trimmed_from": len(b), "txt_path": str(OUT / fn)})
# 82/2025/AL only exists in the HF dataset (underlying cassation decision text)
for x in pq.read_table(D / "hf_anle/documents-00000-of-00001.parquet").to_pylist():
    if x["precedent_number"] == "82/2025/AL":
        fn = "anle_82_2025.txt"
        (OUT / fn).write_text("Án lệ số 82/2025/AL (nguồn: quyết định giám đốc thẩm được chọn làm án lệ)\n" + x["markdown"], encoding="utf-8")
        rows.append({"doc_key": "anle822025al", "group": "G1_hngd_hotich", "source": "hf:tmquan/anle-toaan-gov-vn",
                     "source_ref": x["web_url"] or x["pdf_url"], "so_ky_hieu": "82/2025/AL",
                     "title": "Án lệ số 82/2025/AL về xác định tài sản chung của vợ chồng trước khi đăng ký kết hôn",
                     "loai": "Án lệ", "chars": len(x["markdown"]), "trimmed_from": len(x["markdown"]), "txt_path": str(OUT / fn)})
        break
with open(OUT.parent / "precedents_manifest.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
for r in rows:
    print(r["so_ky_hieu"], r["group"][:2], r["chars"], "of", r["trimmed_from"], "|", r["title"][:90])
