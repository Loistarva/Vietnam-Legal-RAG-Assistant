"""Fill missing / 'Chưa xác định' validity status and missing dates from vbpl relationships (with provenance).

Direction (verified on NĐ 123/2015 vs 158/2005, Luật HNGĐ 52/2014 vs 22/2000):
  (D, 'Thay thế', O)                          -> O expired fully, end = D's effective date
  (D, 'Văn bản hết hiệu lực', O)              -> O expired fully
  (D, 'Bãi bỏ', O)                            -> O expired fully or partly (marked partial_or_full)
  (D, 'Văn bản quy định hết hiệu lực', O)      -> D expired fully by O, end = O's effective date
  (D, 'Văn bản quy định hết hiệu lực 1 phần', O) -> D expired partly by O
tvpl docs have no vbpl id: matched to non-translation vbpl ids by normalized number (+ issue date ±7d when ambiguous).
Writes metadata_status.csv; does not edit manifest.csv.
"""
import csv
import re
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
DATA = next(
    (p for p in (ROOT.parent / "corpus_crawl_2026-11-29/hf_th1nhng0/data", ROOT.parents[3] / "corpus_crawl_2026-11-29/hf_th1nhng0/data") if p.exists()),
    ROOT.parent / "corpus_crawl_2026-11-29/hf_th1nhng0/data",
)

# Cross-source (VBPL <-> TVPL) superseded VBHN lineage that VBPL relationships alone miss;
# kept on disk for dated queries, excluded from default retrieval index via vbhn_superseded_by_newer.
# Maps old VBHN doc_key -> (newer_doc_key, note)
SUPERSEDED_VBHN = {
    "11vbhnvpqh": ("99vbhnvpqh", "BLTTDS 2025 consolidation"),
    "20vbhnvpqh": ("99vbhnvpqh", "BLTTDS 2025 consolidation"),
    "10vbhnvpqh": ("115vbhnvpqh", "Luật THADS 2025 consolidation"),
    "1069vbhnbtp": ("401vbhnbtp", "NĐ 123/2015 Luật Hộ tịch 2026 consolidation"),
    "1843vbhnbtp": ("401vbhnbtp", "NĐ 123/2015 Luật Hộ tịch 2026 consolidation"),
    "1844vbhnbtp": ("3884vbhnbtp", "TT 04/2020 Luật Hộ tịch 2024 consolidation"),
    "275vbhnbtp": ("410vbhnbtp", "NĐ 19/2011 Luật Nuôi con nuôi 2026 consolidation"),
    "5926vbhnbtp": ("3845vbhnbtp", "TT 10/2020 sổ nuôi con nuôi 2025 consolidation"),
    "32vbhnvpqh": ("108vbhnvpqh", "Luật Trẻ em 2025 consolidation"),
    "02vbhnbca": ("43vbhnbca", "TT 55/2021 Luật Cư trú 2025 consolidation"),
    "1067vbhnbtp": ("753vbhnbtp", "NĐ 23/2015 Chứng thực 2026 consolidation"),
    "8191vbhnbtp": ("5960vbhnbtp", "TT 13/2011 Lý lịch tư pháp 2024 consolidation"),
    "6770vbhnbtp": ("1449vbhnbtp", "TTLT 05/2010 Luật Quốc tịch 2018 consolidation"),
    "5183vbhnbtp": ("1066vbhnbtp", "NĐ 78/2009 / NĐ 16/2020 Luật Quốc tịch newer consolidation"),
    "301vbhnbtp": ("3350vbhnbtp", "TT 08/2017 Trợ giúp pháp lý 2026 consolidation"),
    "2435vbhnbtp": ("3350vbhnbtp", "TT 08/2017 Trợ giúp pháp lý 2026 consolidation"),
    "302vbhnbtp": ("3508vbhnbtp", "TT 12/2018 Trợ giúp pháp lý 2026 consolidation"),
    "2436vbhnbtp": ("3508vbhnbtp", "TT 12/2018 Trợ giúp pháp lý 2026 consolidation"),
}

# Verified base VBPL IDs for TVPL/unlinked VBHNs (extracted from each VBHN preamble).
VBHN_BASE_ID = {
    "03vbhnbca": "148325",     # 56/2021/TT-BCA
    "8022vbhnbtp": "25267",    # 08.a/2010/TT-BTP
    "8026vbhnbtp": "12545",    # 11/2008/TTLT-BTP-BNG
    "09vbhnvpqh": "165958",    # 26/2023/QH15 Luật Căn cước
    "401vbhnbtp": "92897",     # 123/2015/NĐ-CP Luật Hộ tịch
    "02vbhnbyt": "49308",      # 10/2015/NĐ-CP mang thai hộ
    "4510vbhnbtp": "152812",   # 01/2022/TT-BTP CSDL hộ tịch điện tử
    "121vbhnvpqh": "36870",    # 52/2014/QH13 Luật HNGĐ
    "410vbhnbtp": "26222",     # 19/2011/NĐ-CP Luật Nuôi con nuôi
    "43vbhnbca": "148326",     # 55/2021/TT-BCA Luật Cư trú
    "122vbhnvpqh": "147588",   # 58/2020/QH14 Luật Hòa giải, đối thoại tại Tòa án
    "99vbhnvpqh": "96115",     # 92/2015/QH13 BLTTDS
    "108vbhnvpqh": "101871",   # 102/2016/QH13 Luật Trẻ em
    "115vbhnvpqh": "12318",    # 26/2008/QH12 Luật THADS (expired 01/07/2026 by 106/2025/QH15)
    "44vbhnbca": "170084",     # 17/2024/TT-BCA Luật Căn cước
    "16vbhnvpqh": "25164",     # 39/2009/QH12 Luật Người cao tuổi
    "753vbhnbtp": "52553",     # 23/2015/NĐ-CP Chứng thực
}

# Explicit base-instrument overrides where VBPL 'Hợp nhất' edge links the wrong decree.
VBHN_BASE_OVERRIDE = {
    "8016vbhnbtp": (
        "77/2001/NĐ-CP",
        "Hết hiệu lực toàn bộ",
        "06/11/2001",
        "01/01/2016",
        "body consolidates NĐ 77/2001/NĐ-CP (vbpl:22950, expired 01/01/2016), not 77/2008/NĐ-CP",
    ),
}


def norm_num(s):
    s = unicodedata.normalize("NFC", s or "").lower().translate(str.maketrans("đðсро", "ddcpo"))
    return re.sub(r"[^0-9a-z]", "", s)


def parse_day(s):
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})", s or "")
    return date(int(m[3]), int(m[2]), int(m[1])) if m else None


def dkey(s):
    s = s or ""
    return s[-4:] + s[3:5] + s[:2] if re.match(r"\d{2}/\d{2}/\d{4}", s) else ""


def clean_date(v):
    v = (v or "").strip()
    return "" if not v or v.lower() == "none" else v


meta = pq.read_table(
    DATA / "metadata.parquet",
    columns=["id", "so_ky_hieu", "loai_van_ban", "ngay_ban_hanh", "ngay_co_hieu_luc", "ngay_het_hieu_luc", "tinh_trang_hieu_luc"],
).to_pylist()
info = {m["id"]: m for m in meta}
by_num = defaultdict(list)
for m in meta:
    if str(m["id"]).startswith("vbpqta"):
        continue  # skip English translation mirrors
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

consolidates = defaultdict(set)  # VBHN id -> consolidated doc ids (either direction of 'Hợp nhất')
for r in rels:
    if r["relationship"] == "Hợp nhất":
        a, b = r["doc_id"], r["other_doc_id"]
        if info.get(a, {}).get("loai_van_ban") == "Văn bản hợp nhất":
            consolidates[a].add(b)
        if info.get(b, {}).get("loai_van_ban") == "Văn bản hợp nhất":
            consolidates[b].add(a)


def vbhn_base(vid):
    parts = [p for p in consolidates.get(vid, ()) if info.get(p, {}).get("loai_van_ban") != "Văn bản hợp nhất"]
    return min(parts, key=lambda p: dkey(info[p]["ngay_ban_hanh"]) or "9999") if parts else None


def resolve_vbpl_id(x):
    if x["source"] == "vbpl":
        return x["source_id"]
    cands = by_num.get(norm_num(x["so_ky_hieu"]), [])
    if len(cands) == 1:
        return cands[0]
    if len(cands) > 1:
        own = parse_day(x.get("ngay_ban_hanh"))
        if own:
            matched = [cid for cid in cands if (od := parse_day(info[cid].get("ngay_ban_hanh"))) and abs((own - od).days) <= 7]
            if len(matched) == 1:
                return matched[0]
    return None


def earliest_full_end(vid):
    ends = [clean_date(info.get(e[1], {}).get("ngay_co_hieu_luc")) for e in ended.get(vid, []) if e[0] == "full"]
    ends = [e for e in ends if e]
    return min(ends, key=dkey) if ends else ""


man = list(csv.DictReader(open(ROOT / "manifest.csv", encoding="utf-8-sig")))
man_by_key = {x["doc_key"]: x for x in man}
newest_vbhn = {}
for x in man:
    if x["source"] == "vbpl" and x["loai"] == "Văn bản hợp nhất" and (b := vbhn_base(x["source_id"])):
        cur = newest_vbhn.get(b)
        if cur is None or dkey(x["ngay_ban_hanh"]) > dkey(cur[1]):
            newest_vbhn[b] = (x["doc_key"], x["ngay_ban_hanh"])

out, stats = [], defaultdict(int)
for x in man:
    st = (x["tinh_trang"] or "").strip()
    h_from = clean_date(x["hieu_luc_tu"])
    h_to = clean_date(x["het_hieu_luc"])
    row = {
        "doc_key": x["doc_key"],
        "source": x["source"],
        "so_ky_hieu": x["so_ky_hieu"],
        "tinh_trang_source": st,
        "het_hieu_luc_source": h_to,
        "tinh_trang_final": st,
        "hieu_luc_tu_final": h_from,
        "het_hieu_luc_final": h_to,
        "status_provenance": "vbpl_metadata" if st and st != "Chưa xác định" else "",
        "evidence": "",
    }
    if x["doc_key"] in VBHN_BASE_OVERRIDE:
        bnum, bst, bfrom, bto, bev = VBHN_BASE_OVERRIDE[x["doc_key"]]
        row.update(
            tinh_trang_final=bst,
            hieu_luc_tu_final=h_from or bfrom,
            het_hieu_luc_final=h_to or bto,
            status_provenance="vbhn_base_override",
            evidence=f"base {bnum} ({bst}); {bev}",
        )
    elif x["doc_key"] in SUPERSEDED_VBHN:
        newer_key, note = SUPERSEDED_VBHN[x["doc_key"]]
        newer_date = clean_date(man_by_key.get(newer_key, {}).get("ngay_ban_hanh"))
        row.update(
            tinh_trang_final="Hết hiệu lực toàn bộ",
            hieu_luc_tu_final=h_from or clean_date(x.get("ngay_ban_hanh")),
            het_hieu_luc_final=h_to or newer_date,
            status_provenance="vbhn_superseded_by_newer",
            evidence=f"superseded by newer {newer_key} ({note})",
        )
    elif x["doc_key"] in VBHN_BASE_ID and (not st or st == "Chưa xác định"):
        base_id = VBHN_BASE_ID[x["doc_key"]]
        bm = info[base_id]
        bst = bm["tinh_trang_hieu_luc"] or "Chưa xác định"
        row.update(
            tinh_trang_final=bst,
            hieu_luc_tu_final=h_from or clean_date(bm.get("ngay_co_hieu_luc")) or clean_date(x.get("ngay_ban_hanh")),
            het_hieu_luc_final=h_to or clean_date(bm.get("ngay_het_hieu_luc")),
            status_provenance="vbhn_inherits_base",
            evidence=f"base {bm['so_ky_hieu']} (vbpl:{base_id}, {bst})",
        )
    elif not st or st == "Chưa xác định":
        vid = resolve_vbpl_id(x)
        ev = ended.get(vid, []) if vid else []
        base = vbhn_base(vid) if (vid and x["loai"] == "Văn bản hợp nhất") else None
        if base:
            bm = info[base]
            bst = bm["tinh_trang_hieu_luc"] or "Chưa xác định"
            newest = newest_vbhn.get(base, (x["doc_key"],))[0] == x["doc_key"]
            newer_key, newer_date = newest_vbhn.get(base, (x["doc_key"], ""))
            row.update(
                tinh_trang_final=bst if newest else "Hết hiệu lực toàn bộ",
                hieu_luc_tu_final=h_from or clean_date(bm.get("ngay_co_hieu_luc")) or clean_date(x.get("ngay_ban_hanh")),
                het_hieu_luc_final=h_to or (clean_date(bm.get("ngay_het_hieu_luc")) if newest else clean_date(newer_date)),
                status_provenance="vbhn_inherits_base" if newest else "vbhn_superseded_by_newer",
                evidence=f"base {bm['so_ky_hieu']} ({bst})" + ("" if newest else f"; newer {newer_key}"),
            )
        elif vid and info.get(vid, {}).get("tinh_trang_hieu_luc") not in (None, "", "Chưa xác định") and x["source"] != "vbpl":
            vm = info[vid]
            end_d = clean_date(vm.get("ngay_het_hieu_luc")) or (earliest_full_end(vid) if vm["tinh_trang_hieu_luc"] == "Hết hiệu lực toàn bộ" else "")
            row.update(
                tinh_trang_final=vm["tinh_trang_hieu_luc"],
                hieu_luc_tu_final=h_from or clean_date(vm.get("ngay_co_hieu_luc")),
                het_hieu_luc_final=h_to or end_d,
                status_provenance="vbpl_metadata_by_number",
                evidence=f"vbpl:{vid}",
            )
        elif ev:
            kinds = {e[0] for e in ev}
            final = "Hết hiệu lực toàn bộ" if "full" in kinds else "Hết hiệu lực một phần"
            end_d = earliest_full_end(vid) if "full" in kinds else ""
            row.update(
                tinh_trang_final=final,
                status_provenance="inferred_relationship",
                het_hieu_luc_final=h_to or end_d,
                evidence="; ".join(f"{e[2]}<-{info.get(e[1], {}).get('so_ky_hieu')}" for e in ev[:4]),
            )
        else:
            row.update(tinh_trang_final="Chưa xác minh", status_provenance="unverified")
    else:
        # Already has a known tinh_trang from vbpl_metadata or metadata_fixes.json; still backfill missing het_hieu_luc from relationships.
        if st == "Hết hiệu lực toàn bộ" and not h_to:
            vid = resolve_vbpl_id(x)
            if vid and (end_d := earliest_full_end(vid)):
                row["het_hieu_luc_final"] = end_d
                row["evidence"] = f"end date backfilled from vbpl relationships (vbpl:{vid})"
    stats[row["status_provenance"]] += 1
    out.append(row)

with open(ROOT / "metadata_status.csv", "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(out[0]))
    w.writeheader()
    w.writerows(out)
print(dict(stats))
