"""Write proposed_not_ready.csv: not_ready docs left after the Chrome fetch (30/11), for the corpus PR.

Run after assemble_final.py:  python -X utf8 tools_session1/write_proposed.py
"""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# doc_key -> (what was tried on 30/11, proposed action)
NOTES = {
    "361qdbtp": ("tvpl page = Phần I list only, no attachfile; Free account cannot download docx/original; not on vbpl.vn (not a QPPL)",
                 "get the TTHC appendix (Phần II) from a paid tvpl account or the Bộ Tư pháp portal, then add a file: append override"),
    "42vbhnbca": ("tvpl page has the body (7 Điều) but no attachfile; forms only in docx/original (Free account cannot download); not on vbpl.vn",
                  "get the forms file from bocongan.gov.vn or a paid tvpl account; otherwise keep body-only"),
    "4101vbhnbtp": ("vbpl.vn PDF = VBHN body + footnotes only; forms in RAR5 'bieumausotokhaivequoctichkemtheovbhnccktcyk.rar' (needs 7-Zip)",
                    "expired (base 02/2020/TT-BTP); propose keep not_ready, or extract the RAR forms if the team wants them"),
    "5798vbhnbtp": ("vbpl.vn PDF = VBHN body + footnotes only, forms not published",
                    "superseded by a newer VBHN (3508/VBHN-BTP); propose drop"),
    "152019ttbgddt": ("tvpl attachfile001.zip = 70-page scanned PDF (ABBYY OCR), Braille dot tables, OCR unusable",
                      "out of HNGĐ/hành chính tư pháp scope in practice; propose drop"),
    "512002qdbtp": ("vbpl.vn: 1-page scanned PDF (decision page only), content empty; tvpl search (searchlegal, 30/11): only cited by TT 06/2021/TT-BTP (repealer), the QĐ itself not on tvpl",
                    "expired 14/10/2021; propose drop"),
    "81ttlbli": ("vbpl.vn: content = title only, no files; tvpl search '81-TT/LB' (30/11): only 81/TTLB 1992 (phí qua cầu, different doc)",
                 "expired 06/12/2001; propose drop"),
    "01vbhnbca": ("vbpl.vn: file name 'VBHN 01.doc' in metadata but download 404, content empty; tvpl search (30/11, number + title words): 01/VBHN-BCA of 2018-2023 only, not the 2024 cư trú one",
                  "get it from bocongan.gov.vn or the Công báo; validity unverified"),
    "6vbhnbyt": ("vbpl.vn: no files, content empty; tvpl search (30/11, number + title words): only 6/VBHN-BYT 2021 (thuốc, different doc)",
                 "expired (base 10/2015/NĐ-CP); propose drop"),
    "dp_122026qdubnd": ("vbpl.vn: no files, content empty; tvpl search (30/11, number + 'chuyển giao thẩm quyền chứng thực Nghệ An'): not found",
                        "local doc (disabled for retrieval); retry tvpl or the Nghệ An portal in phase 2"),
}

rows = [r for r in csv.DictReader((ROOT / "corpus_final_manifest.csv").open(encoding="utf-8-sig"))
        if r["readiness"] == "not_ready" and r["doc_key"] in NOTES]
missing = set(NOTES) - {r["doc_key"] for r in rows}
assert not missing, f"not not_ready any more: {missing}"
fields = ["doc_key", "so_ky_hieu", "title", "group", "tinh_trang", "not_ready_reason", "tried_2026_11_30", "proposed_action"]
with (ROOT / "proposed_not_ready.csv").open("w", encoding="utf-8-sig", newline="") as out:
    w = csv.DictWriter(out, fields)
    w.writeheader()
    for r in rows:
        tried, action = NOTES[r["doc_key"]]
        w.writerow({**{k: r[k] for k in fields[:6]}, "tried_2026_11_30": tried, "proposed_action": action})
print(len(rows), "rows")
