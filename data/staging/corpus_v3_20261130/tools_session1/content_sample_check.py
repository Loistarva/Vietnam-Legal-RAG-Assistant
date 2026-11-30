"""Content sample check (30/11): staging TXT vs the raw source record, with an extractor independent of the pipeline.

Catches pipeline damage (normalization, cuts, recovery/override, appendix append, wrong-document fallback).
Does NOT prove the source equals the official text (Công báo / original PDF): that stays a manual reviewer step.

Run: python -X utf8 tools_session1/content_sample_check.py
Out: content_sample_check.csv (one row per doc) + content_sample_diffs.txt (every body diff span >= 3 words).
"""
import csv
import difflib
import glob
import html
import json
import random
import re
import subprocess
import unicodedata
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.dataset as ds

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT.parent / "corpus_crawl_2026-11-29"
SEED = 20261130


def tokens(text):
    return re.findall(r"\w+", unicodedata.normalize("NFC", text).lower())


def html_to_text(raw):  # independent of build_corpus_v3.HTMLText
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw or "")
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", raw)
    raw = re.sub(r"(?i)</t[dh]>", " ", raw)
    return html.unescape(re.sub(r"<[^>]+>", " ", raw))


def parquet_row(paths, column, field, value, dtype):
    for path in paths:
        for b in ds.dataset(path, format="parquet").to_batches(
                columns=[field, column], filter=ds.field(field).isin(pa.array([value], type=dtype))):
            for row in b.to_pylist():
                return row[column]
    return None


def reference(m, f):
    """Return (reference_text, kind) for a manifest row m (manifest.csv) and final row f."""
    fb = m.get("content_fallback") or ""
    if f["kind"] == "precedent":
        pages = json.loads((INPUT / "anle_raw/anle_pages.json").read_text(encoding="utf-8"))
        slug = f["source_ref"].rstrip("/").split("/")[-1].removesuffix(".html")
        hit = next((p for p in pages if p["slug"].startswith(slug[:25])), None)
        if hit and (INPUT / "anle_raw/pages" / hit["file"]).exists():
            return html_to_text((INPUT / "anle_raw/pages" / hit["file"]).read_text(encoding="utf-8")), "anle_raw page"
        return None, "precedent raw page not found"
    src = fb.removeprefix("override:") if fb else f"{m['source']}:{m['source_id']}"
    kind, _, ident = src.partition(":")
    if kind == "vbpl":
        raw = parquet_row([INPUT / "hf_th1nhng0/data/content.parquet"], "content_html", "id", ident, pa.string())
        return (html_to_text(raw), "vbpl raw HTML") if raw else (None, "vbpl raw missing")
    if kind == "tvpl":
        raw = parquet_row(sorted(glob.glob(str(INPUT / "hf_nhn309261/content/*.parquet"))), "content", "id", int(ident), pa.int64())
        return (raw, "tvpl raw text") if raw else (None, "tvpl raw missing")
    if kind == "file":
        p = INPUT / ident
        if p.suffix == ".docx":  # Word's own text export made on 30/11 (independent of python-docx)
            alt = p.with_suffix(".txt")
            return (alt.read_text(encoding="utf-8-sig"), "Word .txt export") if alt.exists() else (None, "no Word export")
        if p.suffix == ".pdf":
            return subprocess.check_output(["pdftotext", "-enc", "UTF-8", str(p), "-"], encoding="utf-8"), "pdftotext"
        if p.suffix == ".txt":
            return p.read_text(encoding="utf-8-sig"), "page text copy"
    return None, f"unsupported {src}"


def stratum(m, f):
    fb = m.get("content_fallback") or ""
    if f["kind"] == "precedent":
        return "precedent"
    if fb.startswith("override:file:"):
        return "attachment_append"
    if fb:
        return "override_or_fallback"
    if f["so_ky_hieu"].upper().find("VBHN") >= 0:
        return "vbhn"
    if f["source"] == "tvpl":
        return "tvpl"
    if f["structure"] in ("ok_with_appendix", "body_only"):
        return "vbpl_appendix"
    if f["structure"] == "no_articles":
        return "vbpl_no_articles"
    return "vbpl_ok"


QUOTA = {"vbpl_ok": 5, "vbpl_no_articles": 2, "vbpl_appendix": 2, "vbhn": 2, "tvpl": 3,
         "override_or_fallback": 2, "attachment_append": 2, "precedent": 2}

final = [r for r in csv.DictReader((ROOT / "corpus_final_manifest.csv").open(encoding="utf-8-sig"))
         if r["readiness"] in ("ready", "ready_verify_status")]
man = {r["doc_key"]: r for r in csv.DictReader((ROOT / "manifest.csv").open(encoding="utf-8-sig"))}
strata = {}
for f in final:
    strata.setdefault(stratum(man.get(f["doc_key"], {}), f), []).append(f)
rng = random.Random(SEED)
sample = []
for s, n in QUOTA.items():
    pool = sorted(strata.get(s, []), key=lambda r: r["doc_key"])
    sample += [(s, r) for r in rng.sample(pool, min(n, len(pool)))]

rows, diff_lines = [], []
for s, f in sample:
    m = man.get(f["doc_key"], {})
    stg_text = Path(f["txt_path"] if Path(f["txt_path"]).is_absolute() else ROOT / f["txt_path"]).read_text(encoding="utf-8")
    ref_text, kind = reference(m, f)
    row = {"stratum": s, "doc_key": f["doc_key"], "so_ky_hieu": f["so_ky_hieu"], "source": f["source"],
           "reference": kind, "verdict": "", "title": f["title"][:120]}
    if not ref_text:
        row["verdict"] = "NO_REFERENCE"
        rows.append(row)
        continue
    a, b = tokens(ref_text), tokens(stg_text)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    blocks = [x for x in sm.get_matching_blocks() if x.size]
    lo, hi = blocks[0].a, blocks[-1].a + blocks[-1].size  # reference body = first..last match
    matched = sum(x.size for x in blocks)
    spans = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal" or i1 < lo or i1 >= hi:
            continue
        if max(i2 - i1, j2 - j1) >= 3:
            spans.append((op, " ".join(a[i1:i2])[:160], " ".join(b[j1:j2])[:160], i2 - i1, j2 - j1))
    digits_ref = Counter(t for t in a[lo:hi] if t.isdigit())
    digits_stg = Counter(t for t in b if t.isdigit())
    lost_digits = digits_ref - digits_stg
    row.update({"ref_words": len(a), "stg_words": len(b), "body_coverage": round(matched / max(1, hi - lo), 4),
                "head_trim_words": lo, "tail_trim_words": len(a) - hi, "diff_spans": len(spans),
                "missing_words_in_body": sum(x[3] for x in spans if x[0] in ("delete", "replace")),
                "lost_numbers": " ".join(f"{k}x{v}" for k, v in lost_digits.most_common(8))})
    row["verdict"] = "PASS" if row["body_coverage"] >= 0.995 and not lost_digits else "REVIEW"
    rows.append(row)
    diff_lines.append(f"## {f['doc_key']} ({s}, {kind}) coverage={row['body_coverage']} lost_numbers={row['lost_numbers'] or '-'}")
    diff_lines.append(f"   head trimmed {lo} words: {' '.join(a[max(0, lo - 12):lo])!r}")
    diff_lines.append(f"   tail trimmed {len(a) - hi} words: {' '.join(a[hi:hi + 15])!r}")
    for op, x, y, nx, ny in spans[:25]:
        diff_lines.append(f"   {op:7} ref[{nx}]={x!r}\n           stg[{ny}]={y!r}")

fields = ["stratum", "doc_key", "so_ky_hieu", "source", "reference", "verdict", "body_coverage", "ref_words", "stg_words",
          "head_trim_words", "tail_trim_words", "diff_spans", "missing_words_in_body", "lost_numbers", "title"]
with (ROOT / "content_sample_check.csv").open("w", encoding="utf-8-sig", newline="") as out:
    w = csv.DictWriter(out, fields)
    w.writeheader()
    w.writerows(rows)
(ROOT / "content_sample_diffs.txt").write_text("\n".join(diff_lines) + "\n", encoding="utf-8")
print(Counter(r["verdict"] for r in rows))
for r in rows:
    print(r["verdict"], r["stratum"], r["doc_key"], r.get("body_coverage"), r.get("tail_trim_words"), r.get("lost_numbers", ""), r["reference"])
