"""Data-readiness checks for the staging corpus (TXT, precedents, appendix JSON, manifest metadata).

Read-only. Writes qa_issues.csv (one row per doc x issue) and prints a summary.
Run: python -X utf8 scripts/qa_check.py
"""
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VN = "àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
VN_RE = re.compile(f"[{VN}{VN.upper()}]")
CHECKS = {
    "not_nfc": lambda t: t != unicodedata.normalize("NFC", t),
    "bom": lambda t: "﻿" in t,
    "zero_width_or_soft_hyphen": lambda t: bool(re.search("[​-‍⁠­]", t)),
    "nbsp": lambda t: " " in t,
    "control_chars": lambda t: bool(re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", t)),
    "replacement_char": lambda t: "�" in t,
    "cyrillic_greek_homoglyph": lambda t: bool(re.search(r"[A-Za-zĐđ][Ͱ-ϿЀ-ӿ]|[Ͱ-ϿЀ-ӿ][A-Za-zĐđ]", t)),
    "mojibake_utf8_as_cp1252": lambda t: len(re.findall(r"Ã[\x80-\xbf¡-ÿ]|Æ°|á»|áº|Ä‘|Ä\u0090", t)) >= 3,
    "legacy_tcvn3_vni": lambda t: len(re.findall(r"[§−¬µ¸¹»¼½¾¿ÐÑÒÓÔÕÖ×ØÙÚÛÜÝÞß]", t)) > 20 and len(VN_RE.findall(t)) < len(t) * 0.02,
    "html_leftover": lambda t: bool(re.search(r"</?(p|div|span|table|td|tr|br|style|script)\b|&(nbsp|amp|lt|gt|quot);|font-family|Document Content", t)),
    "pipe_only_lines": lambda t: len(re.findall(r"(?m)^\s*\|[\s|]*$", t)) > 0,
    "attachment_placeholder": lambda t: "FILE ĐƯỢC ĐÍNH KÈM" in t.upper(),
    "very_long_line_gt_8000": lambda t: any(len(x) > 8000 for x in t.splitlines()),
    "few_lines_for_size": lambda t: len(t) > 20000 and t.count("\n") < 20,
    "split_diacritic_words": lambda t: len(re.findall(rf"\b[{VN}]\s[a-z]{{1,2}}\b(?=\s)", t)) > 15,
}


def vn_ratio(t):
    letters = re.findall(r"[A-Za-z" + VN + VN.upper() + "]", t)
    return len(VN_RE.findall(t)) / max(1, len(letters))


def norm_num(s):
    s = unicodedata.normalize("NFC", s or "").lower().translate(str.maketrans("đðсро", "ddcpo"))
    return re.sub(r"[^0-9a-z]", "", s)


def parse_date(s):
    s = (s or "").strip()
    if not s or s.lower() in ("none", "nan"):
        return None
    for f in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            pass
    return "bad"


issues = []
man = list(csv.DictReader(open(ROOT / "manifest.csv", encoding="utf-8-sig")))
prec = list(csv.DictReader(open(ROOT / "precedents_manifest.csv", encoding="utf-8-sig")))
local = list(csv.DictReader(open(ROOT / "local_manifest.csv", encoding="utf-8-sig"))) if (ROOT / "local_manifest.csv").exists() else []
docs = ([dict(x, kind="corpus") for x in man if x["txt_path"]] + [dict(x, kind="precedent") for x in prec]
        + [dict(x, kind="corpus") for x in local if x["txt_path"]])
hashes = defaultdict(list)
for x in docs:
    p = Path(x["txt_path"])
    raw = p.read_bytes()
    try:
        t = raw.decode("utf-8")
    except UnicodeDecodeError:
        issues.append((x["doc_key"], "invalid_utf8", ""))
        continue
    for name, fn in CHECKS.items():
        if fn(t):
            issues.append((x["doc_key"], name, ""))
    r = vn_ratio(t)
    if r < 0.15:
        issues.append((x["doc_key"], "not_vietnamese_or_no_diacritics", f"vn_ratio={r:.3f}"))
    if len(t) < 800:
        issues.append((x["doc_key"], "very_short_lt_800", str(len(t))))
    last = t.rstrip().splitlines()[-1] if t.strip() else ""
    if last and not re.search(r"[.;:)”\"'./]$", last) and len(last) > 60:
        issues.append((x["doc_key"], "ends_mid_sentence", last[-80:]))
    num = x["so_ky_hieu"]
    if num and num != "Không số" and x["kind"] == "corpus":
        k = norm_num(num)
        head = norm_num(t[:6000])
        digits = re.match(r"\d+", k)
        if digits and k not in norm_num(t) and digits.group(0) not in head:
            issues.append((x["doc_key"], "number_not_in_text", num))
    hashes[hashlib.sha1(re.sub(r"\s+", " ", t).strip().encode()).hexdigest()].append(x["doc_key"])

for h, keys in hashes.items():
    if len(keys) > 1:
        for k in keys:
            issues.append((k, "exact_duplicate_text", "|".join(keys)))

# metadata checks (corpus rows only)
for x in man:
    k = x["doc_key"]
    for f in ("so_ky_hieu", "title", "loai", "ngay_ban_hanh"):
        if not (x.get(f) or "").strip() or x[f].strip().lower() == "none":
            issues.append((k, f"missing_{f}", ""))
    d_bh, d_from, d_to = (parse_date(x.get(f)) for f in ("ngay_ban_hanh", "hieu_luc_tu", "het_hieu_luc"))
    for name, d in (("ngay_ban_hanh", d_bh), ("hieu_luc_tu", d_from), ("het_hieu_luc", d_to)):
        if d == "bad":
            issues.append((k, f"bad_date_{name}", x.get(name, "")))
    st = (x.get("tinh_trang") or "").strip()
    if not st:
        issues.append((k, "missing_tinh_trang", x["source"]))
    elif st == "Chưa xác định":
        issues.append((k, "tinh_trang_chua_xac_dinh", ""))
    if st == "Hết hiệu lực toàn bộ" and not isinstance(d_to, type(d_bh)) and d_to in (None,):
        issues.append((k, "expired_without_end_date", ""))
    if isinstance(d_from, type(datetime.now().date())) and isinstance(d_to, type(d_from)) and d_to < d_from:
        issues.append((k, "end_before_start", f"{x['hieu_luc_tu']}>{x['het_hieu_luc']}"))
    if st == "Còn hiệu lực" and isinstance(d_to, type(datetime.now().date())) and d_to <= datetime(2026, 11, 30).date():
        issues.append((k, "status_in_force_but_end_date_past", x["het_hieu_luc"]))
    if x.get("loai") and x["title"] and re.match(r"^(Law|Decree|Circular|Decision|Resolution)\b", x["title"]):
        issues.append((k, "english_title", x["title"][:60]))

# duplicate numbers across corpus rows (same normalized number, both kept)
bynum = defaultdict(list)
for x in man:
    if x["txt_path"] and x["so_ky_hieu"] != "Không số":
        bynum[norm_num(x["so_ky_hieu"])].append(x["doc_key"])
for n, keys in bynum.items():
    if len(keys) > 1:
        for k in keys:
            issues.append((k, "same_number_multiple_rows", "|".join(keys)))

# appendix json validity
for f in (ROOT / "appendix").glob("*.json"):
    try:
        segs = json.loads(f.read_text(encoding="utf-8"))
        assert all({"seg_id", "heading", "text", "start_char", "end_char"} <= set(s) for s in segs)
    except Exception as e:  # noqa: BLE001
        issues.append((f.stem, "bad_appendix_json", str(e)[:80]))

with open(ROOT / "qa_issues.csv", "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["doc_key", "issue", "detail"])
    w.writerows(issues)
c = Counter(i[1] for i in issues)
print("docs checked", len(docs), "| issues", len(issues), "| docs with issues", len({i[0] for i in issues}))
for k, v in c.most_common():
    print(f"  {k}: {v}")
