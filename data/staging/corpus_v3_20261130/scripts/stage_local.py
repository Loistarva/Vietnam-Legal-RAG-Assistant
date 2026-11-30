"""Stage the post-merger (>= 01/07/2025) local documents as a separate, retrieval-disabled set.

Input : corpus_crawl_2026-11-29/local_post_merger_useful.csv (82 rows, vbpl ids, category)
Output: local/txt/*.txt, local_manifest.csv (pham_vi=dia_phuong, tinh=<new province>, enabled_for_retrieval=false)
Reuses build_corpus_v3.HTMLText / rewrite_markers / slug so text handling matches the national set.
Run: python -X utf8 scripts/stage_local.py   (then normalize_txt.py, assemble_final.py, qa_check.py)
"""
import csv
import importlib.util
import sys
from collections import Counter
from pathlib import Path

import pyarrow as pa

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build", ROOT / "scripts/build_corpus_v3.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
pspec = importlib.util.spec_from_file_location("parser_testing", ROOT / "vendor/parser_testing.py")
P = importlib.util.module_from_spec(pspec)
pspec.loader.exec_module(P)

NEW = ["Hà Nội", "Huế", "Lai Châu", "Điện Biên", "Sơn La", "Lạng Sơn", "Quảng Ninh", "Thanh Hóa", "Nghệ An", "Hà Tĩnh",
       "Cao Bằng", "Tuyên Quang", "Lào Cai", "Thái Nguyên", "Phú Thọ", "Bắc Ninh", "Hưng Yên", "Hải Phòng", "Ninh Bình",
       "Quảng Trị", "Đà Nẵng", "Quảng Ngãi", "Gia Lai", "Khánh Hòa", "Lâm Đồng", "Đắk Lắk", "Hồ Chí Minh", "Đồng Nai",
       "Tây Ninh", "Cần Thơ", "Vĩnh Long", "Đồng Tháp", "Cà Mau", "An Giang"]
SRC = ROOT.parent / "corpus_crawl_2026-11-29"
OUT = ROOT / "local/txt"
OUT.mkdir(parents=True, exist_ok=True)
for f in OUT.glob("*.txt"):
    f.unlink()

rows = B.read_csv(SRC / "local_post_merger_useful.csv")
ids = [r["id"] for r in rows]
html = {r["id"]: r["content_html"] for r in B.filtered(
    B.VB / "content.parquet", ["id", "content_html"], B.id_filter("id", ids, pa.string()))}
overrides, records = B.recovery_inputs(local=True)

seen, out = set(), []
for r in rows:
    key = B.number_key(r["so_ky_hieu"]) or f"vbpl{r['id']}"
    if key in seen:  # e.g. Hải Phòng 43/2025/NQ-HĐND listed twice
        continue
    seen.add(key)
    h = B.HTMLText()
    h.feed(html.get(r["id"]) or "")
    text, has_table = h.result()
    text, has_table, fallback = B.apply_recovery("dp_" + key, text, has_table, overrides, records)
    text, n_rw = B.rewrite_markers(text)
    tinh = next((p for p in NEW if p.lower() in (r["co_quan_ban_hanh"] or "").lower()), "")
    if not tinh and "quảng bình" in r["title"].lower():
        tinh = "Quảng Trị"  # Quảng Bình merged into Quảng Trị (01/07/2025)
    if not tinh and "bộ tư pháp" in (r["co_quan_ban_hanh"] or "").lower():
        continue  # central documents mislabelled as local in the source (no content either)
    status, n_dieu = "no_content", 0
    path = ""
    if len(text) >= 300:
        try:
            arts, _ = P.parse_text_to_articles(text, key)
            n_dieu = len(arts)
            status = "ok" if arts else "no_articles"
        except Exception as e:  # noqa: BLE001
            status = f"parse_error:{type(e).__name__}"
        fn = f"{B.slug(r['so_ky_hieu'] or 'khong_so')}__vbpl{r['id']}.txt"
        (OUT / fn).write_text(text + "\n", encoding="utf-8")
        path = str(OUT / fn)
    out.append({"doc_key": "dp_" + key, "kind": "local", "pham_vi": "dia_phuong", "tinh": tinh, "category": r["category"],
                "source": "vbpl", "source_id": r["id"], "source_ref": f"hf:th1nhng0#{r['id']}",
                "so_ky_hieu": r["so_ky_hieu"], "title": r["title"], "loai": r["loai_van_ban"], "co_quan": r["co_quan_ban_hanh"],
                "ngay_ban_hanh": r["ngay_ban_hanh"], "hieu_luc_tu": r["ngay_co_hieu_luc"], "het_hieu_luc": r["ngay_het_hieu_luc"],
                "tinh_trang": r["tinh_trang_hieu_luc"], "chars": len(text), "has_table": has_table, "n_markers_rewritten": n_rw,
                "status": status, "n_dieu": n_dieu, "enabled_for_retrieval": "false", "txt_path": path,
                "content_fallback": fallback})

with open(ROOT / "local_manifest.csv", "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(out[0]))
    w.writeheader()
    w.writerows(out)
print("local staged", len(out), Counter(o["status"] for o in out), "provinces", len({o["tinh"] for o in out}),
      "no tinh", sum(1 for o in out if not o["tinh"]))
print(Counter(o["category"] for o in out).most_common())
