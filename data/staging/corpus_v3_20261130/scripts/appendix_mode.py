"""Recover appendices that the parser drops after the end-of-decision marker.

Uses the parser's own ARTICLE_MARKER_ANY_RE / TERMINAL_MARKER_PATTERNS so the cut matches
strip_terminal_material. Writes appendix/<doc_key>.json and appendix_manifest.csv; does not
touch manifest.csv (which build_corpus_v3.py regenerates).
Run: python -X utf8 scripts/appendix_mode.py
"""
import csv
import importlib.util
import json
import re
import runpy
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("parser_testing", ROOT / "vendor/parser_testing.py")
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)

OUT = ROOT / "appendix"
OUT.mkdir(exist_ok=True)
for f in OUT.glob("*.json"):
    f.unlink()

HEADING = re.compile(r"^(PHỤ LỤC|Phụ lục|PHU LUC|DANH MỤC|Danh mục|THỦ TỤC HÀNH CHÍNH|PHẦN\s+[IVX\d]+|Phần\s+[IVX\d]+|"
                     r"Mẫu số|MẪU SỐ|Mẫu\s+[A-Z0-9]|BIỂU|Biểu\s|BẢNG|Bảng\s|NỘI DUNG (CỤ THỂ|THỦ TỤC))")
PART = re.compile(r"^(PHẦN\s+[IVX\d]+|Phần\s+[IVX\d]+|[A-D]\.\s|[IVX]+\.\s|DANH MỤC|NỘI DUNG)")
PROC = re.compile(r"^(\d+(\.\d+)*\.?\s+\S|Thủ tục\s)")
FORM = re.compile(r"^(?:Phụ lục|Mẫu số|TP-TGPL-\d)", re.IGNORECASE)
SPLIT = re.compile(r"^(PHỤ LỤC|Phụ lục|Mẫu số|MẪU SỐ|BIỂU|Biểu\s|DANH MỤC|BẢNG|Bảng\s)")


TITLE = re.compile(r"^(?:QUY TRÌNH|QUY ĐỊNH|QUY CHẾ|KẾ HOẠCH|DANH SÁCH|CHƯƠNG TRÌNH|"
                   r"ĐIỀU LỆ|HƯỚNG DẪN|ĐỀ ÁN|NỘI DUNG|QUY CHUẨN)\b")
ARTICLE = re.compile(r"^Điều \d+[a-z]?\.(?:\s|$)")
CHAPTER = re.compile(r"^Chương\s*(?:[IVXLCDM]+|\d+)\b", re.IGNORECASE)
ANNOUNCES = re.compile(r"ban hành kèm theo(?!\s+(?:quyết định|thông tư|nghị định)\s+số)|kèm theo (?:quyết định|thông tư|nghị quyết) này|"
                       r"danh sách kèm theo|ban hành các biểu mẫu sau", re.IGNORECASE)
SIGNATURE = re.compile(r"^(?:KT\.|TM\.|TL\.|Q\.|\(\s*Đã ký|(?:PHÓ |TỔNG )?(?:THỦ TƯỚNG|"
                       r"GIÁM ĐỐC|CHỦ TỊCH)|(?:BỘ|THỨ|CỤC) TRƯỞNG|CHÁNH ÁN|BỘ TÀI CHÍNH|"
                       r"BỘ TƯ PHÁP\s*\||NƯỚC CỘNG HÒA XÃ HỘI|VIỆT NAM$)", re.IGNORECASE)


def attached_title(line):
    return len(line) < 250 and line.isupper() and TITLE.match(line)


def substantive_tail(tail):
    """Skip leading closing material only. Unrecognized prose counts towards the denominator."""
    recipients = signed = False
    lines = tail.splitlines(keepends=True)
    for i, raw in enumerate(lines):
        line = raw.strip().removeprefix("./.").strip(" |")
        if not line:
            continue
        if attached_title(line) or HEADING.match(line):
            break
        if re.match(r"^Nơi nhận\s*:", line, re.IGNORECASE):
            recipients = True
        elif recipients and (line.startswith("-") or line.endswith(";") or
                             re.match(r"^(?:Lưu|Lvu|Ủy ban Trung ương|Thủ tướng|Ban Bí thư)\b", line)):
            continue
        elif SIGNATURE.match(line):
            signed = True
            recipients = False
        elif signed and len(line.split()) <= 6 and line.istitle():
            continue
        else:
            break
    else:
        return ""
    return "".join(lines[i:]).strip()


def cut_point(text):
    first = P.ARTICLE_MARKER_ANY_RE.search(text)
    if not first:
        return None
    cands = [m.start() for _, pat in P.TERMINAL_MARKER_PATTERNS if (m := pat.search(text, first.end()))]
    cands = [c for c in cands if c > first.end()]
    return min(cands) if cands else None


def segments(tail, base):
    lines = tail.splitlines(keepends=True)
    offs, pos = [], 0
    for ln in lines:
        offs.append(pos)
        pos += len(ln)
    start = next((i for i, ln in enumerate(lines) if HEADING.match(ln.strip()) or attached_title(ln.strip())), None)
    if start is None:
        return [], False
    is_tthc = sum("Trình tự thực hiện" in ln for ln in lines) >= 2
    bounds, context, ctx_at = [], "", {}
    title = lines[start].strip()
    attached = attached_title(title) and not HEADING.match(title)
    # Forms following the regulation have their own numbering, often restarting at Article 1.
    form_start = next((i for i in range(start + 1, len(lines))
                       if FORM.match(lines[i].strip(" |\r\n"))), len(lines))
    articles = [i for i in range(start + 1, form_start) if ARTICLE.match(lines[i].strip())]
    by_article = attached and not is_tthc and len(articles) >= 2
    if by_article:
        preamble_end = next((i for i in range(start, articles[0]) if CHAPTER.match(lines[i].strip())), articles[0])
        context = "\n".join(line.strip() for line in lines[start:preamble_end] if line.strip().strip("_-"))
    chapter = ""
    ends = {}
    for i in range(start, len(lines)):
        s = lines[i].strip()
        if is_tthc:
            if PART.match(s) and len(s) < 250:
                context = s
                bounds.append(i)
                ctx_at[i] = ""
            elif PROC.match(s) and len(s) < 300 and any("Trình tự thực hiện" in x for x in lines[i + 1:i + 16]):
                bounds.append(i)
                ctx_at[i] = context
        elif attached and i >= form_start and FORM.match(s.strip(" |")):
            bounds.append(i)
            ctx_at[i] = title
        elif by_article and i < form_start:
            if CHAPTER.match(s):
                if bounds:
                    ends[bounds[-1]] = i
                chapter = s
                if i + 1 < len(lines) and lines[i + 1].strip().isupper():
                    chapter += "\n" + lines[i + 1].strip()
            elif ARTICLE.match(s):
                bounds.append(i)
                ctx_at[i] = "\n".join(filter(None, (context, chapter)))
        elif (SPLIT.match(s) or (attached and PART.match(s))) and len(s) < 250:
            bounds.append(i)
            ctx_at[i] = title if attached else ""
    if not by_article and (not bounds or bounds[0] != start):
        bounds.insert(0, start)
        ctx_at.setdefault(start, title if attached and not is_tthc else "")
    segs = []
    for j, b in enumerate(bounds):
        e = bounds[j + 1] if j + 1 < len(bounds) else len(lines)
        e = ends.get(b, e)
        raw = "".join(lines[b:e])
        end = len(raw)
        # Drop the attached document's own closing block ("./." + signer) from its last segment.
        p = raw.rfind("./.")
        if attached and p >= 0 and len(raw) - p - 3 < 300 and not any(ARTICLE.match(ln.strip()) for ln in raw[p:].splitlines()):
            end = p + 3
        body = raw[:end].strip()
        if len(body) < (50 if by_article and ARTICLE.match(lines[b].strip()) else 200):
            continue
        segs.append({"heading": lines[b].strip() if by_article else lines[b].strip()[:300], "context": ctx_at.get(b, ""), "text": body,
                     "start_char": base + offs[b], "end_char": base + offs[b] + end})
    return segs, is_tthc


_final = runpy.run_path(str(ROOT / "scripts/assemble_final.py"))
parser_bugs, manual_missing, no_articles = _final["PARSER_BUG"], _final["ATTACHMENT_MISSING"], _final["NO_ARTICLES"]
with open(ROOT / "normalization_log.csv", encoding="utf-8-sig") as log:
    placeholders = {r["doc_key"] for r in csv.DictReader(log) if r["action"] == "attachment_placeholder_removed"}

with open(ROOT / "manifest.csv", encoding="utf-8-sig") as manifest:
    man = list(csv.DictReader(manifest))
rows, stats = [], Counter()
for x in man:
    if not x["txt_path"] or x["doc_key"] in no_articles:  # whole txt is chunked; no appendix split
        continue
    text = Path(x["txt_path"]).read_text(encoding="utf-8")
    cut = cut_point(text)
    if cut is None:
        continue
    segs, is_tthc = segments(text[cut:], cut)
    if not segs and x["status"] != "low_coverage":
        continue
    for n, s in enumerate(segs, 1):
        s["seg_id"] = f"{x['doc_key']}_PL{n}"
    if segs:
        (OUT / f"{x['doc_key']}.json").write_text(json.dumps(segs, ensure_ascii=False, indent=1), encoding="utf-8")
    app = sum(len(s["text"]) for s in segs)
    cov = float(x["coverage"] or 0)
    total = min(1.0, (cov * len(text) + app) / len(text))
    new = x["status"]
    substance = substantive_tail(text[cut:])
    # The attached title block is carried as segment context, so it counts as covered (once).
    covered = app + (len(segs[0]["context"]) if segs else 0)
    tail_coverage = min(1.0, covered / len(substance)) if substance else 0.0
    if x["status"] == "low_coverage":
        if x["doc_key"] in parser_bugs:
            new = "parser_bug"
        elif x["doc_key"] in placeholders and (not segs or total < 0.8):
            new = "attachment_missing"
        elif segs and (total >= 0.8 or tail_coverage >= 0.9):
            new = "ok_with_appendix"
        elif not segs:
            announced = ANNOUNCES.search(text[:cut])
            if announced and (not substance or x["doc_key"] in manual_missing):
                new = "attachment_missing"
            elif not announced and len(substance) < 300:
                new = "body_only"
    stats[(x["status"], new)] += 1
    stats["tthc_segments"] += len(segs) if is_tthc else 0
    rows.append({"doc_key": x["doc_key"], "group": x["group"], "so_ky_hieu": x["so_ky_hieu"], "title": x["title"][:200],
                 "old_status": x["status"], "new_status": new, "is_tthc": is_tthc, "n_segments": len(segs),
                 "appendix_chars": app, "coverage_main": round(cov, 3), "coverage_total": round(total, 3),
                 "tail_coverage": round(tail_coverage, 3)})

with open(ROOT / "appendix_manifest.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
print("docs with appendix", sum(bool(r["n_segments"]) for r in rows), "segments", sum(r["n_segments"] for r in rows))
for k, v in sorted(stats.items(), key=str):
    print(k, v)
low = [x for x in man if x["status"] == "low_coverage"]
fixed = {r["doc_key"] for r in rows if r["new_status"] == "ok_with_appendix"}
print("low_coverage total", len(low), "ok_with_appendix", len(fixed))
