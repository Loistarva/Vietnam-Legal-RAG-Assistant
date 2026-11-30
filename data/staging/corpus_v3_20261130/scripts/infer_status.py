"""Fill missing / 'Chưa xác định' validity status from vbpl relationships (with provenance).

Direction (verified on NĐ 123/2015 vs 158/2005, Luật HNGĐ 52/2014 vs 22/2000):
  (D, 'Thay thế', O)                          -> O expired fully, end = D's effective date
  (D, 'Văn bản hết hiệu lực', O)              -> O expired fully
  (D, 'Bãi bỏ', O)                            -> O expired fully or partly (marked partial_or_full)
  (D, 'Văn bản quy định hết hiệu lực', O)      -> D expired fully by O, end = O's effective date
  (D, 'Văn bản quy định hết hiệu lực 1 phần', O) -> D expired partly by O
tvpl docs have no vbpl id: matched to vbpl ids by normalized number (only if the number is unique).
Writes metadata_status.csv; does not edit manifest.csv.
"""
import csv
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT.parent / "corpus_crawl_2026-11-29/hf_th1nhng0/data"


def norm_num(s):
    s = unicodedata.normalize("NFC", s or "").lower().translate(str.maketrans("đðсро", "ddcpo"))
    return re.sub(r"[^0-9a-z]", "", s)


meta = pq.read_table(DATA / "metadata.parquet", columns=["id", "so_ky_hieu", "ngay_co_hieu_luc", "tinh_trang_hieu_luc"]).to_pylist()
info = {m["id"]: m for m in meta}
by_num = defaultdict(list)
for m in meta:
    if m["so_ky_hieu"] and m["so_ky_hieu"] != "Không số":
        by_num[norm_num(m["so_ky_hieu"])].append(m["id"])
rels = pq.read_table(DATA / "relationships.parquet").to_pylist()
ended = defaultdict(list)  # target id -> [(kind, by_id, rel)]
for r in rels:
    d, o, rel = r["doc_id"], r["other_doc_id"], r["relationship"]
    if rel in ("Thay thế", "Văn bản hết hiệu lực"):
        ended[o].append(("full", d, rel))
    elif rel == "Bãi bỏ":
        ended[o].append(("partial_or_full", d, rel))
    elif rel == "Văn bản quy định hết hiệu lực":
        ended[d].append(("full", o, rel))
    elif rel == "Văn bản quy định hết hiệu lực 1 phần":
        ended[d].append(("partial", o, rel))

meta_full = {m["id"]: m for m in pq.read_table(DATA / "metadata.parquet", columns=["id", "so_ky_hieu", "loai_van_ban", "ngay_ban_hanh", "tinh_trang_hieu_luc"]).to_pylist()}
consolidates = defaultdict(set)  # VBHN id -> consolidated doc ids (either direction of 'Hợp nhất')
for r in rels:
    if r["relationship"] == "Hợp nhất":
        a, b = r["doc_id"], r["other_doc_id"]
        if meta_full.get(a, {}).get("loai_van_ban") == "Văn bản hợp nhất":
            consolidates[a].add(b)
        if meta_full.get(b, {}).get("loai_van_ban") == "Văn bản hợp nhất":
            consolidates[b].add(a)


def dkey(s):
    s = s or ""
    return s[-4:] + s[3:5] + s[:2] if re.match(r"\d{2}/\d{2}/\d{4}", s) else ""


def vbhn_base(vid):
    parts = [p for p in consolidates.get(vid, ()) if meta_full.get(p, {}).get("loai_van_ban") != "Văn bản hợp nhất"]
    return min(parts, key=lambda p: dkey(meta_full[p]["ngay_ban_hanh"]) or "9999") if parts else None


man = list(csv.DictReader(open(ROOT / "manifest.csv", encoding="utf-8-sig")))
newest_vbhn = {}
for x in man:
    if x["source"] == "vbpl" and x["loai"] == "Văn bản hợp nhất" and (b := vbhn_base(x["source_id"])):
        cur = newest_vbhn.get(b)
        if cur is None or dkey(x["ngay_ban_hanh"]) > dkey(cur[1]):
            newest_vbhn[b] = (x["doc_key"], x["ngay_ban_hanh"])
out, stats = [], defaultdict(int)
for x in man:
    st = (x["tinh_trang"] or "").strip()
    row = {"doc_key": x["doc_key"], "source": x["source"], "so_ky_hieu": x["so_ky_hieu"], "tinh_trang_source": st,
           "het_hieu_luc_source": x["het_hieu_luc"], "tinh_trang_final": st, "het_hieu_luc_final": x["het_hieu_luc"],
           "status_provenance": "vbpl_metadata" if st and st != "Chưa xác định" else "", "evidence": ""}
    if not st or st == "Chưa xác định":
        if x["source"] == "vbpl":
            vid = x["source_id"]
        else:
            cands = by_num.get(norm_num(x["so_ky_hieu"]), [])
            vid = cands[0] if len(cands) == 1 else None
        ev = ended.get(vid, []) if vid else []
        base = vbhn_base(vid) if (vid and x["loai"] == "Văn bản hợp nhất") else None
        if base:
            bst = meta_full[base]["tinh_trang_hieu_luc"] or "Chưa xác định"
            newest = newest_vbhn.get(base, (x["doc_key"],))[0] == x["doc_key"]
            row.update(tinh_trang_final=bst if newest else "Hết hiệu lực toàn bộ",
                       status_provenance="vbhn_inherits_base" if newest else "vbhn_superseded_by_newer",
                       evidence=f"base {meta_full[base]['so_ky_hieu']} ({bst})" + ("" if newest else f"; newer {newest_vbhn[base][0]}"))
        elif vid and info.get(vid, {}).get("tinh_trang_hieu_luc") not in (None, "", "Chưa xác định") and x["source"] != "vbpl":
            row.update(tinh_trang_final=info[vid]["tinh_trang_hieu_luc"], status_provenance="vbpl_metadata_by_number",
                       evidence=f"vbpl:{vid}")
        elif ev:
            kinds = {e[0] for e in ev}
            final = "Hết hiệu lực toàn bộ" if "full" in kinds else "Hết hiệu lực một phần"
            ends = [info.get(e[1], {}).get("ngay_co_hieu_luc") for e in ev if e[0] == "full"]
            ends = [e for e in ends if e and e != "None"]
            row.update(tinh_trang_final=final, status_provenance="inferred_relationship",
                       het_hieu_luc_final=row["het_hieu_luc_final"] or (min(ends, key=lambda s: s[-4:] + s[3:5] + s[:2]) if ends else ""),
                       evidence="; ".join(f"{e[2]}<-{info.get(e[1], {}).get('so_ky_hieu')}" for e in ev[:4]))
        else:
            row.update(tinh_trang_final="Chưa xác minh", status_provenance="unverified")
    stats[row["status_provenance"]] += 1
    out.append(row)
with open(ROOT / "metadata_status.csv", "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(out[0]))
    w.writeheader()
    w.writerows(out)
print(dict(stats))
