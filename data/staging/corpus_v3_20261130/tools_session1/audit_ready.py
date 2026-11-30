"""Metadata/structure audit of ready + ready_verify_status rows. usage: audit_ready.py <staging dir> <out.csv>"""
import csv
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

R = Path(sys.argv[1])
rows = [r for r in csv.DictReader(open(R / "corpus_final_manifest.csv", encoding="utf-8-sig"))
        if r["readiness"] in ("ready", "ready_verify_status") and r["kind"] == "legal_doc"]
man = {r["doc_key"]: r for r in csv.DictReader(open(R / "manifest.csv", encoding="utf-8-sig"))}
TODAY = date(2026, 11, 30)
MODERN = re.compile(r"^\d{1,5}[a-z]?/\d{4}/[A-ZĐ][A-ZĐ0-9]*(?:-[A-ZĐa-z0-9]+)*$")
LEGACY = re.compile(r"^\d{1,5}[a-z]?[-/][A-ZĐ][A-ZĐa-z0-9]*(?:[-/][A-ZĐa-z0-9]+)*$")
NUM_IN_TITLE = re.compile(r"(?:số|Số)\s+(\d{1,5}[a-z]?[/-][\wĐđ/.-]+)")


def d(s):
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", s or "")
    return date(int(m[3]), int(m[2]), int(m[1])) if m else None


def key(s):
    return re.sub(r"[^0-9a-z]", "", s.lower().replace("đ", "d"))


issues = []
by_num = defaultdict(list)
for r in rows:
    k, n = r["doc_key"], r["so_ky_hieu"]
    add = lambda kind, detail="": issues.append({"doc_key": k, "readiness": r["readiness"], "group": r["group"][:2],
                                                 "issue": kind, "detail": detail, "so_ky_hieu": n, "title": r["title"][:120]})
    by_num[key(n)].append(k)
    if n != "Không số" and not (MODERN.match(n) or LEGACY.match(n)):
        add("number_format", n)
    t = NUM_IN_TITLE.search(r["title"])
    if t and key(t[1]) != key(n) and not key(n).startswith(key(t[1])) and not key(t[1]).startswith(key(n)):
        add("title_number_mismatch", t[1])
    ban, tu, het = d(r["ngay_ban_hanh"]), d(r["hieu_luc_tu"]), d(r["het_hieu_luc"])
    if not ban:
        add("no_issue_date")
    if ban and tu and tu < ban:
        add("effective_before_issue", f"{r['ngay_ban_hanh']} > {r['hieu_luc_tu']}")
    if tu and het and het < tu:
        add("expiry_before_effective", f"{r['hieu_luc_tu']} > {r['het_hieu_luc']}")
    st = r["tinh_trang"]
    if st.startswith("Còn hiệu lực") and het and het <= TODAY:
        add("valid_but_expired_date", r["het_hieu_luc"])
    if st.startswith("Chưa có hiệu lực") and tu and tu <= TODAY:
        add("not_yet_valid_but_started", r["hieu_luc_tu"])
    if ban and ban > TODAY:
        add("issue_date_in_future", r["ngay_ban_hanh"])
    # structure: article markers at line start vs parsed articles
    m = man.get(k, {})
    p = R / r["txt_path"]
    if p.exists() and r["structure"] in ("ok", "ok_with_appendix") and not m.get("keep_articles"):
        txt = p.read_text(encoding="utf-8")
        seq = 0
        for x in re.finditer(r"(?m)^\s*Điều\s+(\d+)\s*\.", txt):
            if int(x[1]) == seq + 1:
                seq += 1
        nd = int(r["n_dieu"] or 0)
        if seq > nd:
            add("articles_missed", f"parsed {nd}, txt sequence {seq}")
        head = txt[:3000]
        so = re.search(r"Số\s*:\s*([^\s|]+)", head)
        if so and n != "Không số" and key(so[1])[:6] != key(n)[:6]:
            add("header_number_mismatch", so[1])
for kk, ks in by_num.items():
    if len(ks) > 1:
        for k in ks:
            r = next(x for x in rows if x["doc_key"] == k)
            issues.append({"doc_key": k, "readiness": r["readiness"], "group": r["group"][:2], "issue": "same_number",
                           "detail": "|".join(ks), "so_ky_hieu": r["so_ky_hieu"], "title": r["title"][:120]})
with open(sys.argv[2], "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(issues[0]))
    w.writeheader()
    w.writerows(issues)
print("rows", len(rows), Counter(r["readiness"] for r in rows))
print(Counter(i["issue"] for i in issues))
print("docs with any issue", len({i["doc_key"] for i in issues}))
