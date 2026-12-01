"""Join manifest + appendix + precedents + inferred status into corpus_final_manifest.csv with a readiness flag.

ready              : text OK, structure usable, validity known
ready_verify_status: text OK, validity 'Chưa xác minh' (needs manual check before as_of_date filtering)
not_ready          : excluded / no content / attachment missing / unresolved low coverage / out of scope
Run order: build_corpus_v3 -> write_anle -> normalize_txt -> appendix_mode -> infer_status -> assemble_final -> qa_check
"""
import csv
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


PARSER_BUG = {}  # vbpl:32801 (Hiến pháp 2013) fixed on fix/parser-terminal-articles
# Body has no "Điều" (Phần/Mục/I, II); the first "Điều 1." sits inside a form, so the article parse
# is wrong. Treat as no_articles (sliding-window chunks over the whole txt, no appendix segments).
# The repo chunker must do the same when this doc is integrated.
NO_ARTICLES = {
    "8024vbhnbtp": "Sections Phần/I./II. only; first 'Điều 1.' is inside Mẫu số 07-TP-TGPL.",
    "05nv": "Guidance circular without articles; line-start 'Điều 1. – …' lines quote Luật HNGĐ 1959.",
}
# Announced attachment absent although text follows the cut (checked by hand).
ATTACHMENT_MISSING = {
    "5798vbhnbtp": "Forms announced ('Ban hành kèm theo Thông tư này các mẫu'); the tail holds only amendment notes.",
}


def rd(name):
    p = ROOT / name
    if not p.exists():
        return []
    with p.open(encoding="utf-8-sig") as source:
        return list(csv.DictReader(source))


if __name__ == "__main__":
    man = rd("manifest.csv")
    app = {r["doc_key"]: r for r in rd("appendix_manifest.csv")}
    st = {r["doc_key"]: r for r in rd("metadata_status.csv")}
    norm = Counter((r["doc_key"], r["action"]) for r in rd("normalization_log.csv"))
    excluded = {k for (k, a) in norm if a == "excluded"}
    rows = []
    for x in man:
        k = x["doc_key"]
        s = st.get(k, {})
        a = app.get(k, {})
        structure = x["status"]
        if k in NO_ARTICLES:
            structure, a = "no_articles", {}
        elif structure == "low_coverage":
            if k in PARSER_BUG:
                structure = "parser_bug"
            elif a.get("new_status") == "attachment_missing":
                structure = "attachment_missing"
            elif a.get("new_status") in ("ok_with_appendix", "body_only"):
                structure = a["new_status"]
            elif float(x["chars"] or 0) < 2500:
                structure = "ok_short"
        tinh_trang = s.get("tinh_trang_final", x["tinh_trang"])
        if k in excluded or structure in ("no_content", "out_of_scope", "parse_error", "attachment_missing", "parser_bug") or not x["txt_path"]:
            ready, why = "not_ready", "excluded" if k in excluded else structure
        elif structure == "low_coverage":
            ready, why = "not_ready", "low_coverage"
        elif tinh_trang == "Chưa xác minh":
            ready, why = "ready_verify_status", s.get("status_provenance", "")
        else:
            ready, why = "ready", ""
        rows.append({"doc_key": k, "kind": "legal_doc", "group": x["group"], "source": x["source"], "source_ref": x["source_ref"],
                     "so_ky_hieu": x["so_ky_hieu"], "title": x["title"], "loai": x["loai"], "co_quan": x["co_quan"],
                     "ngay_ban_hanh": x["ngay_ban_hanh"], "hieu_luc_tu": s.get("hieu_luc_tu_final") or x["hieu_luc_tu"],
                     "het_hieu_luc": s.get("het_hieu_luc_final") or x["het_hieu_luc"], "tinh_trang": tinh_trang,
                     "status_provenance": s.get("status_provenance", ""), "status_evidence": s.get("evidence", ""),
                     "structure": structure, "n_dieu": x["n_dieu"], "keep_articles": x.get("keep_articles", ""),
                     "n_appendix_segments": a.get("n_segments", "0"), "chars": x["chars"], "txt_path": x["txt_path"],
                     "readiness": ready, "not_ready_reason": why})
    for p in rd("precedents_manifest.csv"):
        rows.append({"doc_key": p["doc_key"], "kind": "precedent", "group": p["group"], "source": p["source"],
                     "source_ref": p["source_ref"], "so_ky_hieu": p["so_ky_hieu"], "title": p["title"], "loai": "Án lệ",
                     "co_quan": "Hội đồng Thẩm phán TANDTC", "ngay_ban_hanh": "", "hieu_luc_tu": "", "het_hieu_luc": "",
                     "tinh_trang": "Còn hiệu lực", "status_provenance": "precedent_default", "status_evidence": "",
                     "structure": "precedent", "n_dieu": "", "keep_articles": "", "n_appendix_segments": "0",
                     "chars": p["chars"], "txt_path": p["txt_path"], "readiness": "ready", "not_ready_reason": ""})
    for x in rd("local_manifest.csv"):
        ok = x["status"] in ("ok", "no_articles") and x["txt_path"] and x["doc_key"] not in excluded
        rows.append({"doc_key": x["doc_key"], "kind": "local", "group": "LOCAL_" + (x["tinh"] or "unknown"), "source": x["source"],
                     "source_ref": x["source_ref"], "so_ky_hieu": x["so_ky_hieu"], "title": x["title"], "loai": x["loai"],
                     "co_quan": x["co_quan"], "ngay_ban_hanh": x["ngay_ban_hanh"], "hieu_luc_tu": x["hieu_luc_tu"],
                     "het_hieu_luc": x["het_hieu_luc"], "tinh_trang": x["tinh_trang"], "status_provenance": "vbpl_metadata",
                     "status_evidence": "", "structure": x["status"], "n_dieu": x["n_dieu"], "keep_articles": "",
                     "n_appendix_segments": "0", "chars": x["chars"], "txt_path": x["txt_path"],
                     "readiness": "ready_local_disabled" if ok else "not_ready",
                     "not_ready_reason": "" if ok else x["status"]})
    with open(ROOT / "corpus_final_manifest.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(len(rows), Counter(r["readiness"] for r in rows))
    print("not_ready", Counter(r["not_ready_reason"] for r in rows if r["readiness"] == "not_ready"))
    print("ready by group", Counter(r["group"] for r in rows if r["readiness"] != "not_ready"))
    print("structure (ready*)", Counter(r["structure"] for r in rows if r["readiness"] != "not_ready"))
