"""Build Corpus v3 union chunks (85 core + 510 active v3 staging = 595 docs).

Outputs to data/chunking_output_v3/ (never modifies frozen data/chunking_output/):
  - chunks_v3.jsonl
  - parents.json
  - chunking_report.json
  - document_versions_v3.json

Also supports --verify-benchmark-v2 to cross-check 100% of Benchmark v2 positive
gold_citations (300 Dev + 150 Test) against chunks_v3.jsonl.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import csv
from datetime import date
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata
from typing import Any

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(REPO / "chunking") not in sys.path:
    sys.path.insert(0, str(REPO / "chunking"))

from chunking.chunking_rules import (  # noqa: E402
    CHILD_CONTEXT_MAX_WORDS,
    CHILD_MAX_TOKENS,
    CHILD_MAX_UNITS,
    CHILD_MIN_CHARS,
    CHILD_MIN_WORDS,
    FALLBACK_OVERLAP_WORDS,
    PARENT_MAX_CHARS,
    chunk_legal_document,
    normalize_text,
    tokenizer_version,
)
from embedding.vector_store import (  # noqa: E402
    VALID_STATUSES,
    chunk_file_sha256,
    normalize_chunk_record,
)
from retrieval.temporal import is_effective_at  # noqa: E402

TRANS = str.maketrans("đðср", "ddcp")
DEFAULT_STAGING_DIR = REPO / "data/staging/corpus_v3_20261130"
DEFAULT_OUTPUT_DIR = REPO / "data/chunking_output_v3"
DEFAULT_BENCHMARK_DIR = REPO / "data/staging/benchmark_v2_20261201/drafts"
DEFAULT_CORE_REF = "origin/data/trial-13-documents"
TEXT_VERSIONS_FILE = "text_versions.json"
# Supplemental scoped articles explicitly cited in Benchmark v2 alongside keep_articles.
EXTRA_KEEP_ARTICLES: dict[str, set[str]] = {
    "1002015qh13": {"2"},
}

LINE_ARTICLE_RE = re.compile(
    r"(?m)^Điều\s+(\d+[a-z]?)(?:\s*\[+\d+\]+)?\s*[.:](?:\s*\[+\d+\]+)?(?=\s|$)",
    re.IGNORECASE,
)
QUOTED_ARTICLE_DEF_RE = re.compile(
    r"(?:^|[“\"'\n\s])Điều\s+(\d+[a-z]?)\.\s+[A-ZĐÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴ]",
)

_PARSER_MOD: Any = None


def number_key(number: str | None) -> str:
    text = unicodedata.normalize("NFC", number or "").strip().lower()
    if text == "không số":
        return ""
    return re.sub("[^0-9a-z]", "", text.translate(TRANS))


def sanitize_doc_id(doc_key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", doc_key.strip().lower()).strip("_")


def parse_vn_date(value: str | None) -> str | None:
    s = (value or "").strip()
    if not s:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return date.fromisoformat(s).isoformat()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if not m:
        raise ValueError(f"Unrecognized date format: {value!r}")
    return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()


def map_validity_status(tinh_trang: str, effective_to: str | None) -> str:
    status = (tinh_trang or "").strip()
    if status == "Còn hiệu lực":
        return "Còn hiệu lực"
    if status == "Hết hiệu lực toàn bộ":
        return "Hết hiệu lực"
    if status == "Hết hiệu lực một phần":
        return "Sửa đổi bổ sung"
    if status == "Chưa có hiệu lực":
        return "Sắp có hiệu lực"
    if status == "Ngưng hiệu lực":
        return "Hết hiệu lực" if effective_to else "Không xác định"
    if status in VALID_STATUSES:
        return status
    return "Không xác định"


def resolve_source_url(source: str, source_ref: str) -> str:
    ref = (source_ref or "").strip()
    if ref.startswith(("http://", "https://")):
        return ref
    if ref.startswith("hf:th1nhng0#"):
        item_id = ref.split("#", 1)[1].strip()
        if item_id.isdigit():
            return f"https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID={item_id}"
        return f"https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID={item_id}"
    return ref or f"corpus_v3:{source}"


def extract_precedent_date(so_ky_hieu: str, text: str) -> str:
    """Extract promulgation/adoption ISO date matching the precedent's year."""
    yr_match = re.search(r"/(\d{4})/AL\b", so_ky_hieu or "", re.IGNORECASE)
    target_year = int(yr_match.group(1)) if yr_match else None
    head = text[:2000]
    for pat in (
        r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})",
        r"(\d{1,2})/(\d{1,2})/(\d{4})",
    ):
        for m in re.finditer(pat, head, re.IGNORECASE):
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if target_year is None or y == target_year:
                try:
                    return date(y, mo, d).isoformat()
                except ValueError:
                    continue
    if target_year is not None:
        return f"{target_year:04d}-01-01"
    return "2016-01-01"


def parse_keep_articles(keep_articles: str) -> set[str] | None:
    spec = (keep_articles or "").strip()
    if not spec:
        return None
    allowed: set[str] = set()
    for part in re.split(r"[,;\s]+", spec):
        if not part:
            continue
        if "-" in part:
            lo, hi = part.split("-", 1)
            for n in range(int(lo), int(hi) + 1):
                allowed.add(str(n))
        else:
            allowed.add(part.strip())
    return allowed


def _pack_text_to_clauses(
    text: str,
    article_id: str,
    *,
    max_clause_chars: int = 850,
    min_clause_chars: int = CHILD_MIN_CHARS,
) -> list[dict[str, Any]]:
    """Split unstructured prose into cleanly bounded clauses for chunk_legal_document."""
    paragraphs = [normalize_text(line) for line in text.splitlines()]
    paragraphs = [p for p in paragraphs if p]
    if not paragraphs:
        return []

    packed: list[str] = []
    buf: list[str] = []
    buf_len = 0
    for para in paragraphs:
        # Split oversized single paragraphs along sentence/word boundaries.
        pieces: list[str] = []
        if len(para) <= max_clause_chars:
            pieces = [para]
        else:
            words = para.split()
            cur: list[str] = []
            cur_len = 0
            for w in words:
                add = len(w) + (1 if cur else 0)
                if cur and cur_len + add > max_clause_chars:
                    pieces.append(" ".join(cur))
                    cur = [w]
                    cur_len = len(w)
                else:
                    cur.append(w)
                    cur_len += add
            if cur:
                pieces.append(" ".join(cur))

        for piece in pieces:
            add = len(piece) + (1 if buf else 0)
            if buf and buf_len + add > max_clause_chars:
                packed.append("\n".join(buf))
                buf = [piece]
                buf_len = len(piece)
            else:
                buf.append(piece)
                buf_len += add
    if buf:
        packed.append("\n".join(buf))

    # Merge any trailing or tiny block (< min_clause_chars) into its neighbor.
    merged: list[str] = []
    for block in packed:
        if merged and len(block) < min_clause_chars:
            merged[-1] = f"{merged[-1]}\n{block}"
        elif merged and len(merged[-1]) < min_clause_chars:
            merged[-1] = f"{merged[-1]}\n{block}"
        else:
            merged.append(block)

    return [
        {
            "clause_id": f"{article_id}_clause_{idx}",
            "parent_article_id": article_id,
            "clause_number": str(idx),
            "clause_text": block,
            "chunks": None,
        }
        for idx, block in enumerate(merged, start=1)
    ]


def _normalize_parsed_articles(
    doc_id: str,
    articles: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Ensure every parsed article satisfies chunk_legal_document invariants."""
    cleaned_articles: list[dict[str, Any]] = []
    seen_art_ids: set[str] = set()

    for art_idx, art in enumerate(articles, start=1):
        art_copy = dict(art)
        art_num = str(art_copy.get("article_number") or art_idx).strip()
        clean_num = re.sub(r"[^a-z0-9]+", "_", art_num.lower()).strip("_") or str(art_idx)
        art_id = f"{doc_id}_art_{clean_num}"
        if art_id in seen_art_ids:
            suffix = 2
            while f"{art_id}_{suffix}" in seen_art_ids:
                suffix += 1
            art_id = f"{art_id}_{suffix}"
        seen_art_ids.add(art_id)
        art_copy["article_id"] = art_id
        art_copy["article_number"] = art_num

        raw_clauses = list(art_copy.get("clauses") or [])
        intro = normalize_text(art_copy.get("intro") or "")
        art_title = normalize_text(art_copy.get("article_title") or "")
        art_copy["article_title"] = art_title or None

        # If intro is too long to share a 1500-char parent with header + first clause,
        # convert it into clause 0 so zero content is lost and chunking never overflows.
        if intro and len(intro) + len(art_title) > 900:
            raw_clauses.insert(
                0,
                {
                    "clause_id": f"{art_id}_clause_0",
                    "parent_article_id": art_id,
                    "clause_number": "0",
                    "clause_text": intro,
                    "chunks": None,
                },
            )
            art_copy["intro"] = None
        else:
            art_copy["intro"] = intro or None

        # Ensure every clause has >= CHILD_MIN_CHARS and unique valid clause_id.
        norm_clauses: list[dict[str, Any]] = []
        seen_clause_ids: set[str] = set()
        for cl_idx, cl in enumerate(raw_clauses, start=1):
            text = normalize_text(cl.get("clause_text") or cl.get("text") or "")
            if not text:
                continue
            cl_num = str(cl.get("clause_number") or cl_idx).strip()
            clean_cl = re.sub(r"[^a-z0-9]+", "_", cl_num.lower()).strip("_") or str(cl_idx)
            cl_id = f"{art_id}_clause_{clean_cl}"
            if cl_id in seen_clause_ids:
                suffix = 2
                while f"{cl_id}_{suffix}" in seen_clause_ids:
                    suffix += 1
                cl_id = f"{cl_id}_{suffix}"
            seen_clause_ids.add(cl_id)
            norm_clauses.append(
                {
                    "clause_id": cl_id,
                    "parent_article_id": art_id,
                    "clause_number": cl_num,
                    "clause_text": text,
                    "chunks": None,
                }
            )

        if not norm_clauses:
            continue

        # Merge short (< CHILD_MIN_CHARS) clauses into a neighbor or enrich lone short clause.
        fixed_clauses: list[dict[str, Any]] = []
        for cl in norm_clauses:
            if len(cl["clause_text"]) < CHILD_MIN_CHARS:
                if fixed_clauses:
                    fixed_clauses[-1]["clause_text"] = (
                        f"{fixed_clauses[-1]['clause_text']} {cl['clause_text']}"
                    )
                else:
                    fixed_clauses.append(cl)
            else:
                if fixed_clauses and len(fixed_clauses[-1]["clause_text"]) < CHILD_MIN_CHARS:
                    fixed_clauses[-1]["clause_text"] = (
                        f"{fixed_clauses[-1]['clause_text']} {cl['clause_text']}"
                    )
                else:
                    fixed_clauses.append(cl)

        if len(fixed_clauses) == 1 and len(fixed_clauses[0]["clause_text"]) < CHILD_MIN_CHARS:
            prefix = f"Điều {art_num}"
            if art_title:
                prefix = f"{prefix}. {art_title}"
            enriched = f"{prefix}: {fixed_clauses[0]['clause_text']}"
            if len(enriched) < CHILD_MIN_CHARS:
                enriched = f"{enriched} (quy định pháp luật)"
            fixed_clauses[0]["clause_text"] = enriched

        art_copy["clauses"] = fixed_clauses
        cleaned_articles.append(art_copy)

    return cleaned_articles


def _get_parser() -> Any:
    """Return the repo parser (``parser/parser.py``), imported once per process."""
    global _PARSER_MOD
    if _PARSER_MOD is None:
        _PARSER_MOD = importlib.import_module("parser.parser")
    return _PARSER_MOD


def _parse_articles_recovering_gaps(
    raw_text: str,
    doc_id: str,
    parser_mod: Any,
    baseline_articles: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Recover articles missed by strict 1..N integer parsing (letter suffixes or gaps)."""
    text = unicodedata.normalize("NFC", raw_text)
    text = re.sub(r"[\u200b-\u200d\u2060\ufeff\u00ad]", "", text)
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    text = parser_mod.HYPHEN_LINE_BREAK_RE.sub("-", text)

    chapter_start_re = re.compile(r"(?<!\S)Chương\s+(?:I|1)\s*[.:]?(?=\s)", re.IGNORECASE)
    m0 = None
    for cand in chapter_start_re.finditer(text):
        boundary = parser_mod.HEADING_BOUNDARY_RE.search(text, cand.end())
        title_cand = parser_mod._heading_title_candidate(text, cand, boundary)
        if title_cand and parser_mod.uppercase_ratio(title_cand) >= 0.80:
            m0 = cand
            break
    if m0:
        first_art = re.search(parser_mod.article_marker_pattern("1"), text)
        after = parser_mod.ARTICLE_MARKER_ANY_RE.search(text, m0.end())
        if (
            first_art
            and first_art.start() < m0.start()
            and after
            and not re.match(r"Điều\s+1\.", after.group(0).strip())
        ):
            m0 = None
    if m0:
        text = text[m0.start():]
    text = parser_mod.strip_terminal_material(text)

    markers: list[tuple[str, int, int]] = []
    seen_labels: set[str] = set()
    prev_base = 0
    for m in LINE_ARTICLE_RE.finditer(text):
        label = m.group(1).lower()
        base = int(re.match(r"\d+", label).group(0))
        if not markers:
            if base != 1:
                continue
        else:
            if label in seen_labels:
                continue
            if base < prev_base or base > prev_base + 15:
                continue
            if base == prev_base and label.isdigit():
                continue
        markers.append((label, m.start(), m.end()))
        seen_labels.add(label)
        prev_base = base

    if len(markers) <= len(baseline_articles):
        return baseline_articles

    state: dict[str, str | None] = {"chapter": None, "section": None}
    parser_mod.update_headings(text[: markers[0][1]], state)
    recovered: list[dict[str, Any]] = []
    for i, (label, s_pos, e_pos) in enumerate(markers):
        end = markers[i + 1][1] if i + 1 < len(markers) else len(text)
        raw = text[e_pos:end].strip()
        chapter = state["chapter"]
        section = state["section"]
        mh = next(parser_mod.iter_headings(raw), None)
        if mh:
            heading_suffix = raw[mh[0]:]
            if len(heading_suffix) <= 300:
                parser_mod.update_headings(heading_suffix, state)
                raw = raw[: mh[0]].strip()
        if not raw:
            raw = f"Điều {label} (được bãi bỏ)."
        if parser_mod.marker_has_no_title_on_line(text[s_pos:e_pos]):
            title, intro, body, has_clauses = parser_mod.split_head_without_title(raw)
        else:
            title, intro, body, has_clauses = parser_mod.split_head(label, raw)
        art_id = f"{doc_id}_art_{label}"
        try:
            clauses = parser_mod.split_clauses(body, art_id, has_clauses)
        except Exception:
            clauses = [
                {
                    "clause_id": f"{art_id}_clause_1",
                    "parent_article_id": art_id,
                    "clause_number": "1",
                    "clause_text": body or raw,
                    "chunks": None,
                }
            ]
        recovered.append(
            {
                "article_id": art_id,
                "article_number": label,
                "article_title": title,
                "chapter": chapter,
                "section": section,
                "intro": intro,
                "clauses": clauses,
            }
        )
    return recovered


def build_structured_v3_doc(row: dict[str, str], staging_dir: Path) -> dict[str, Any]:
    """Convert one Corpus v3 manifest row into the structured JSON dict for chunking."""
    doc_key = row["doc_key"]
    doc_id = sanitize_doc_id(doc_key)
    txt_path = staging_dir / row["txt_path"]
    text = txt_path.read_text(encoding="utf-8-sig")

    if row["kind"] == "precedent":
        prec_date = extract_precedent_date(row["so_ky_hieu"], text)
        issue_date = prec_date
        effective_date = prec_date
        expiry_date = None
        validity_status = "Còn hiệu lực"
        source_status = "Còn hiệu lực"
    else:
        issue_date = parse_vn_date(row["ngay_ban_hanh"])
        effective_date = parse_vn_date(row["hieu_luc_tu"]) or issue_date
        expiry_date = parse_vn_date(row["het_hieu_luc"])
        if not issue_date:
            issue_date = effective_date
        validity_status = map_validity_status(row["tinh_trang"], expiry_date)
        source_status = row["tinh_trang"]

    source_url = resolve_source_url(row["source"], row["source_ref"])
    metadata = {
        "title": normalize_text(row["title"]) or row["so_ky_hieu"] or doc_key,
        "document_type": normalize_text(row["loai"]) or ("Án lệ" if row["kind"] == "precedent" else "Văn bản pháp luật"),
        "document_number": normalize_text(row["so_ky_hieu"]) or doc_key,
        "issue_date": issue_date,
        "effective_date": effective_date,
        "expiry_date": expiry_date,
        "issuing_body": normalize_text(row["co_quan"]) or "Cơ quan nhà nước có thẩm quyền",
        "validity_status": validity_status,
        "source_url": source_url,
        "source_status": source_status,
        "provision_status": "document_level_only",
        "doc_key": doc_key,
        "domain_group": row["group"],
        "corpus_source": "corpus_v3",
        "kind": row["kind"],
    }

    structure = row["structure"]
    articles: list[dict[str, Any]] = []

    if structure in ("ok", "ok_with_appendix", "body_only", "ok_short"):
        parser_mod = _get_parser()
        # Suppress verbose parser stdout inside worker processes.
        saved_stdout = sys.stdout
        try:
            with open(os.devnull, "w", encoding="utf-8") as devnull:
                sys.stdout = devnull
                parsed_articles, _ = parser_mod.parse_text_to_articles(text, doc_id)
                parsed_articles = _parse_articles_recovering_gaps(
                    text, doc_id, parser_mod, parsed_articles
                )
        finally:
            sys.stdout = saved_stdout

        keep = parse_keep_articles(row.get("keep_articles", ""))
        if keep is not None:
            keep = keep | EXTRA_KEEP_ARTICLES.get(doc_key, set())
            parsed_articles = [
                a for a in parsed_articles if str(a.get("article_number")) in keep
            ]
        articles.extend(_normalize_parsed_articles(doc_id, parsed_articles))

        if structure == "ok_with_appendix":
            app_path = staging_dir / "appendix" / f"{doc_key}.json"
            if app_path.is_file():
                segments = json.loads(app_path.read_text(encoding="utf-8-sig"))
                for seg_idx, seg in enumerate(segments, start=1):
                    seg_text = normalize_text(seg.get("text") or "")
                    if len(seg_text) < CHILD_MIN_CHARS:
                        continue
                    art_num = f"PL{seg_idx}"
                    art_id = f"{doc_id}_art_pl{seg_idx}"
                    clauses = _pack_text_to_clauses(seg_text, art_id)
                    if not clauses:
                        continue
                    articles.append(
                        {
                            "article_id": art_id,
                            "article_number": art_num,
                            "article_title": normalize_text(seg.get("heading") or f"Phụ lục {seg_idx}")[:120],
                            "chapter": normalize_text(seg.get("context") or "")[:120] or None,
                            "section": None,
                            "intro": None,
                            "clauses": clauses,
                        }
                    )
    elif structure == "precedent":
        art_id = f"{doc_id}_art_al"
        clauses = _pack_text_to_clauses(text, art_id)
        if clauses:
            articles.append(
                {
                    "article_id": art_id,
                    "article_number": "AL",
                    "article_title": metadata["title"][:120],
                    "chapter": None,
                    "section": None,
                    "intro": None,
                    "clauses": clauses,
                }
            )
    else:  # no_articles
        art_id = f"{doc_id}_art_0"
        clauses = _pack_text_to_clauses(text, art_id)
        if clauses:
            articles.append(
                {
                    "article_id": art_id,
                    "article_number": "0",
                    "article_title": metadata["title"][:120],
                    "chapter": None,
                    "section": None,
                    "intro": None,
                    "clauses": clauses,
                }
            )

    if not articles:
        raise ValueError(f"{doc_key} ({structure}): produced zero structured articles")

    return {
        "document_id": doc_id,
        "metadata": metadata,
        "articles": articles,
    }


def _chunk_single_v3_row(task: tuple[dict[str, str], str]) -> dict[str, Any]:
    row, staging_str = task
    staging_dir = Path(staging_str)
    doc = build_structured_v3_doc(row, staging_dir)
    result = chunk_legal_document(doc)
    extra_meta = {
        "doc_key": row["doc_key"],
        "domain_group": row["group"],
        "corpus_source": "corpus_v3",
        "kind": row["kind"],
    }

    parents_out = []
    for p in result.parents:
        pd = p.to_store_dict()
        pd["metadata"].update(extra_meta)
        parents_out.append(pd)

    children_out = []
    for c in result.children:
        payload = c.to_qdrant_payload()
        payload["metadata"].update(extra_meta)
        quoted_arts = sorted(
            {
                m.group(1).lower()
                for m in QUOTED_ARTICLE_DEF_RE.finditer(c.text)
                if m.group(1).lower() != str(c.metadata.get("article_number") or "").lower()
            }
        )
        if quoted_arts:
            payload["metadata"]["quoted_articles"] = quoted_arts
        payload.update(
            {
                "chunk_id": c.chunk_id,
                "document_id": c.doc_id,
                "article_id": c.article_id,
                "clause_id": c.clause_id,
                "parent_clause_id": c.parent_clause_id,
                "article_number": c.metadata.get("article_number"),
                "chunk_text": c.text,
                "doc_key": row["doc_key"],
                "domain_group": row["group"],
                "corpus_source": "corpus_v3",
            }
        )
        children_out.append(payload)

    meta = doc["metadata"]
    summary = {
        "document_id": doc["document_id"],
        "doc_key": row["doc_key"],
        "document_number": meta["document_number"],
        "title": meta["title"],
        "document_type": meta["document_type"],
        "issuing_body": meta["issuing_body"],
        "issue_date": meta["issue_date"],
        "effective_date": meta["effective_date"],
        "expiry_date": meta["expiry_date"],
        "validity_status": meta["validity_status"],
        "source_status": meta["source_status"],
        "source_url": meta["source_url"],
        "domain_group": row["group"],
        "kind": row["kind"],
        "structure": row["structure"],
        "corpus_source": "corpus_v3",
        "num_articles": len(doc["articles"]),
        "num_parents": len(parents_out),
        "num_children": len(children_out),
    }
    return {"parents": parents_out, "children": children_out, "summary": summary}


def load_core_85_from_git(core_ref: str, repo_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Load pre-built 85 core documents (chunks, parents, catalog) from git ref."""
    def git_show(rel_path: str) -> str:
        raw = subprocess.check_output(
            ["git", "-C", str(repo_dir), "show", f"{core_ref}:{rel_path}"]
        )
        return raw.decode("utf-8-sig")

    report = json.loads(git_show("data/chunking_output/chunking_report.json"))
    expected_ver = tokenizer_version()
    if (
        report.get("tokenization_backend") != "underthesea"
        or str(report.get("tokenization_version")) != str(expected_ver)
    ):
        raise ValueError(
            f"Core 85 tokenizer mismatch: {report.get('tokenization_backend')}=={report.get('tokenization_version')} "
            f"(expected underthesea=={expected_ver})"
        )

    parents = json.loads(git_show("data/chunking_output/parents.json"))
    chunks = [json.loads(line) for line in git_show("data/chunking_output/chunks.jsonl").splitlines() if line.strip()]
    catalog_rows = json.loads(git_show("data/reference/document_versions.json"))
    catalog_by_id = {r["document_id"]: r for r in catalog_rows}

    # Build per-document summary & annotate corpus_source/doc_key metadata.
    child_counts = Counter(c["document_id"] for c in chunks)
    parent_counts = Counter(p["doc_id"] for p in parents)
    doc_ids = sorted(child_counts)

    for p in parents:
        doc_id = p["doc_id"]
        num = (p.get("metadata") or {}).get("document_number") or catalog_by_id.get(doc_id, {}).get("document_number", "")
        dk = number_key(num) or doc_id
        p.setdefault("metadata", {})
        p["metadata"]["doc_key"] = dk
        p["metadata"]["domain_group"] = "G1_hngd_hotich"
        p["metadata"]["corpus_source"] = "core_85"
        p["metadata"]["kind"] = "legal_doc"

    for c in chunks:
        doc_id = c["document_id"]
        num = c.get("document_number") or (c.get("metadata") or {}).get("document_number") or ""
        dk = number_key(num) or doc_id
        c.setdefault("metadata", {})
        c["metadata"]["doc_key"] = dk
        c["metadata"]["domain_group"] = "G1_hngd_hotich"
        c["metadata"]["corpus_source"] = "core_85"
        c["metadata"]["kind"] = "legal_doc"
        c["doc_key"] = dk
        c["domain_group"] = "G1_hngd_hotich"
        c["corpus_source"] = "core_85"

    doc_summaries = []
    for doc_id in doc_ids:
        cat = catalog_by_id.get(doc_id, {})
        sample = next(c for c in chunks if c["document_id"] == doc_id)
        meta = sample.get("metadata") or {}
        doc_num = sample.get("document_number") or meta.get("document_number") or cat.get("document_number", "")
        dk = number_key(doc_num) or doc_id
        doc_summaries.append(
            {
                "document_id": doc_id,
                "doc_key": dk,
                "document_number": doc_num,
                "title": sample.get("title") or meta.get("title") or cat.get("title", ""),
                "document_type": sample.get("document_type") or meta.get("document_type") or "",
                "issuing_body": sample.get("issuing_body") or meta.get("issuing_body") or "",
                "issue_date": sample.get("issue_date") or meta.get("issue_date") or "",
                "effective_date": sample.get("effective_date") or meta.get("effective_from") or "",
                "expiry_date": meta.get("effective_to") or meta.get("expiry_date"),
                "validity_status": sample.get("validity_status") or meta.get("validity_status") or "",
                "source_status": meta.get("source_status") or "",
                "source_url": meta.get("source_url") or cat.get("source_url") or "",
                "domain_group": "G1_hngd_hotich",
                "kind": "legal_doc",
                "structure": "core_parsed",
                "corpus_source": "core_85",
                "num_parents": parent_counts[doc_id],
                "num_children": child_counts[doc_id],
            }
        )

    return parents, chunks, doc_summaries


def load_text_versions(staging_dir: Path) -> dict[str, Any]:
    """Load explicit union rules (VBHN text versions, duplicate drops) from the staging snapshot."""
    path = staging_dir / TEXT_VERSIONS_FILE
    if not path.exists():
        return {"vbhn_text_versions": [], "union_drops": []}
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    keys = [d["doc_key"] for d in cfg.get("union_drops", [])]
    if len(keys) != len(set(keys)):
        raise ValueError(f"Duplicate doc_key in {path.name} union_drops")
    return cfg


def drop_core_documents(
    parents: list[dict[str, Any]],
    chunks: list[dict[str, Any]],
    summaries: list[dict[str, Any]],
    drop_keys: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Remove core documents listed in union_drops (by doc_key); fail if a listed key is not in core."""
    drop_ids = {s["document_id"] for s in summaries if s["doc_key"] in drop_keys}
    found = {s["doc_key"] for s in summaries if s["doc_key"] in drop_keys}
    if found != drop_keys:
        raise ValueError(f"union_drops core doc_keys not found in core 85: {sorted(drop_keys - found)}")
    return (
        [p for p in parents if p["doc_id"] not in drop_ids],
        [c for c in chunks if c["document_id"] not in drop_ids],
        [s for s in summaries if s["document_id"] not in drop_ids],
        sorted(found),
    )


def apply_text_versions(
    parents: list[dict[str, Any]],
    children: list[dict[str, Any]],
    summaries: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Make a VBHN and its base document non-overlapping in time.

    The VBHN is the text in force from ``text_from`` (its signing date); every base chunk/parent
    gets ``effective_to = min(existing, text_from)``. Only metadata.effective_from/effective_to
    (which retrieval, ES and Qdrant read first) change; legal fields stay as published.
    """
    summary_by_key = {s["doc_key"]: s for s in summaries}
    key_by_doc_id = {s["document_id"]: s["doc_key"] for s in summaries}
    records_by_key: dict[str, list[dict[str, Any]]] = {}
    for rec in [*children, *parents]:
        doc_id = rec.get("document_id") or rec.get("doc_id")
        records_by_key.setdefault(key_by_doc_id[doc_id], []).append(rec)

    applied = []
    seen: set[str] = set()
    for pair in pairs:
        vb, base, start = pair["vbhn"], pair["base"], pair["text_from"]
        if vb in seen or base in seen:
            raise ValueError(f"Document listed in more than one VBHN text-version pair: {vb}/{base}")
        seen.update((vb, base))
        if vb not in summary_by_key or base not in summary_by_key:
            raise ValueError(f"VBHN text-version pair not in union: {vb} / {base}")
        base_from = summary_by_key[base]["effective_date"]
        if not base_from or base_from >= start:
            raise ValueError(f"{vb} text_from {start} must be after base {base} effective_date {base_from}")

        for rec in records_by_key[vb]:
            meta = rec.setdefault("metadata", {})
            cur = meta.get("effective_from") or rec.get("effective_date") or meta.get("effective_date")
            new_from = max(cur or start, start)
            end = meta.get("effective_to")
            if end and end <= new_from:
                raise ValueError(f"{vb}: text_from {new_from} not before effective_to {end}")
            meta["effective_from"] = new_from
            meta["text_version_of"] = base
        for rec in records_by_key[base]:
            meta = rec.setdefault("metadata", {})
            cur_from = meta.get("effective_from") or rec.get("effective_date") or meta.get("effective_date")
            if cur_from and cur_from >= start:
                raise ValueError(f"{base}: record starts {cur_from} on/after VBHN {vb} text_from {start}")
            cur_to = meta.get("effective_to")
            meta["effective_to"] = min(cur_to, start) if cur_to else start
            meta["superseded_text_by"] = vb

        summary_by_key[vb]["text_effective_from"] = start
        summary_by_key[base]["text_effective_to"] = start
        summary_by_key[base]["superseded_text_by"] = vb
        applied.append({"vbhn": vb, "base": base, "text_from": start})
    return applied


def _article_code(rec: dict[str, Any]) -> str:
    ref = str(rec.get("article_ref") or "").strip()
    return ref[len("Điều "):].strip() if ref.startswith("Điều ") else ref


def apply_procedure_versions(
    parents: list[dict[str, Any]],
    children: list[dict[str, Any]],
    summaries: list[dict[str, Any]],
    rules: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """End procedures of a TTHC publication decision when a later decision republishes them.

    Each rule says ``successor`` republishes procedures of ``base`` from ``text_from`` (the
    successor's own effective date). Without ``base_articles`` every base record ends at
    ``text_from``; with it, only records whose ``article_ref`` is ``Điều <article>`` end there.
    Chains are allowed: a document can be the successor in one rule and the base in the next.
    Only metadata.effective_to and provenance fields change, as in apply_text_versions.
    """
    summary_by_key = {s["doc_key"]: s for s in summaries}
    key_by_doc_id = {s["document_id"]: s["doc_key"] for s in summaries}
    records_by_key: dict[str, list[dict[str, Any]]] = {}
    for rec in [*children, *parents]:
        doc_id = rec.get("document_id") or rec.get("doc_id")
        records_by_key.setdefault(key_by_doc_id[doc_id], []).append(rec)

    applied = []
    seen: set[tuple[str, str]] = set()
    for rule in rules:
        succ, base, start = rule["successor"], rule["base"], rule["text_from"]
        if succ == base or (succ, base) in seen:
            raise ValueError(f"Duplicate or self procedure-version rule: {succ}/{base}")
        seen.add((succ, base))
        if succ not in summary_by_key or base not in summary_by_key:
            raise ValueError(f"Procedure-version rule not in union: {succ} / {base}")
        base_from = summary_by_key[base]["effective_date"]
        if not base_from or base_from >= start:
            raise ValueError(f"{succ} text_from {start} must be after base {base} effective_date {base_from}")
        if summary_by_key[succ]["effective_date"] != start:
            raise ValueError(
                f"{succ} text_from {start} must equal its effective_date {summary_by_key[succ]['effective_date']}"
            )

        articles = rule.get("base_articles") or []
        targets = records_by_key[base]
        if articles:
            wanted = set(articles)
            if len(wanted) != len(articles):
                raise ValueError(f"{base}: duplicate base_articles in rule for {succ}")
            targets = [r for r in targets if _article_code(r) in wanted]
            missing = wanted - {_article_code(r) for r in targets}
            if missing:
                raise ValueError(f"{base}: base_articles not found: {sorted(missing)}")

        for rec in targets:
            meta = rec.setdefault("metadata", {})
            cur_from = meta.get("effective_from") or rec.get("effective_date") or meta.get("effective_date")
            if cur_from and cur_from >= start:
                raise ValueError(f"{base}: record starts {cur_from} on/after {succ} text_from {start}")
            cur_to = meta.get("effective_to")
            meta["effective_to"] = min(cur_to, start) if cur_to else start
            meta["superseded_text_by"] = succ
        for rec in records_by_key[succ]:
            rec.setdefault("metadata", {})["text_version_of"] = base

        entry = {"successor": succ, "base": base, "text_from": start, "base_articles": articles or "all"}
        summary_by_key[base].setdefault("procedure_versions", []).append(
            {"superseded_by": succ, "text_from": start, "base_articles": articles or "all"}
        )
        if not articles:
            summary_by_key[base]["text_effective_to"] = start
            summary_by_key[base]["superseded_text_by"] = succ
        applied.append({**entry, "records_ended": len(targets)})
    return applied


def validate_union_output(
    parents: list[dict[str, Any]],
    children: list[dict[str, Any]],
    catalog: list[dict[str, Any]],
) -> None:
    """Validate every parent & child against retrieval/vector_store/corpus_release contracts."""
    parent_by_id: dict[str, dict[str, Any]] = {}
    for p in parents:
        pid = str(p.get("parent_id") or "").strip()
        if not pid or pid in parent_by_id:
            raise ValueError(f"Invalid or duplicate parent_id: {pid!r}")
        if not 0 < len(p.get("text") or "") <= PARENT_MAX_CHARS:
            raise ValueError(f"Parent text length out of bounds ({len(p.get('text') or '')}): {pid}")
        parent_by_id[pid] = p

    seen_child_ids: set[str] = set()
    catalog_by_id = {d["document_id"]: d for d in catalog}
    for raw in children:
        doc_id = str(raw.get("document_id") or "")
        if doc_id not in catalog_by_id or not str(catalog_by_id[doc_id].get("source_url") or "").strip():
            raise ValueError(f"Missing catalog/source_url for document_id={doc_id!r}")
        norm = normalize_chunk_record(raw)
        cid = norm["chunk_id"]
        if cid in seen_child_ids:
            raise ValueError(f"Duplicate chunk_id: {cid}")
        if not re.fullmatch(r"[a-z0-9_]+", cid):
            raise ValueError(f"chunk_id violates [a-z0-9_]+ contract: {cid}")
        clause_id = norm["clause_id"]
        if not re.fullmatch(re.escape(clause_id) + r"_chunk_\d+", cid):
            raise ValueError(f"chunk_id does not match clause_id_chunk_N: {cid} vs {clause_id}")
        if clause_id != norm["parent_clause_id"]:
            raise ValueError(f"clause_id != parent_clause_id on {cid}")
        if norm["parent_id"] not in parent_by_id:
            raise ValueError(f"Orphan parent_id {norm['parent_id']!r} on {cid}")
        if len(norm["chunk_text"]) < CHILD_MIN_CHARS:
            raise ValueError(f"Child chunk shorter than {CHILD_MIN_CHARS} chars: {cid}")
        if len(norm["chunk_text"].split()) > CHILD_MAX_TOKENS:
            raise ValueError(f"Child chunk exceeds {CHILD_MAX_TOKENS} words: {cid}")
        if "\x00" in norm["chunk_text"] or "\x00" in str(raw.get("seg_text") or ""):
            raise ValueError(f"NUL byte detected in {cid}")
        meta = raw.get("metadata") or {}
        eff_from = norm["effective_from"]
        eff_to = norm["effective_to"]
        if not eff_from:
            raise ValueError(f"Missing effective_from on {cid}")
        if eff_to and eff_to <= eff_from:
            raise ValueError(f"Invalid temporal range [{eff_from}, {eff_to}) on {cid}")
        if not str(meta.get("article_number") or raw.get("article_number") or "").strip():
            raise ValueError(f"Missing article_number on {cid}")
        seen_child_ids.add(cid)

    parent_links = [cid for p in parents for cid in p.get("child_ids", [])]
    if Counter(parent_links) != Counter(seen_child_ids):
        raise ValueError("Mismatch between Parent.child_ids and Child chunk_ids")


def repo_relative(path: Path, repo: Path = REPO) -> str:
    """POSIX path relative to the repo when the file lies inside it (relative CLI paths included), else absolute."""
    resolved, root = path.resolve(), repo.resolve()
    return resolved.relative_to(root).as_posix() if resolved.is_relative_to(root) else str(resolved)


BENCHMARK_POSITIVE_FILES = ("dev_positive.jsonl", "test_positive.jsonl")


def require_build_inputs(staging_dir: Path, benchmark_dir: Path | None) -> None:
    """Fail before the build when the staging snapshot or a Benchmark v2 Positive file is missing.

    The raw staging files and the Test v2 drafts are not in git (TL review of PR #88): the snapshot comes from
    scripts/fetch_corpus_v3_staging.py, the Test v2 drafts from branch data/corpus-v3-staging (PR #77)."""
    if not (staging_dir / "corpus_final_manifest.csv").is_file() or not (staging_dir / "txt").is_dir():
        raise SystemExit(f"Thiếu bản staging Corpus v3 tại {staging_dir}: chạy scripts/fetch_corpus_v3_staging.py trước.")
    if benchmark_dir is None:
        return
    missing = [name for name in BENCHMARK_POSITIVE_FILES if not (benchmark_dir / name).is_file()]
    if missing:
        raise SystemExit(f"Thiếu {', '.join(missing)} trong {benchmark_dir}: bản nháp Test v2 không có trên git, "
                         "lấy từ nhánh data/corpus-v3-staging (PR #77) để kiểm Gold.")


def verify_benchmark_v2_coverage(
    chunks: list[dict[str, Any]],
    benchmark_dir: Path,
    staging_dir: Path,
) -> dict[str, Any]:
    """Verify 100% of 450 Benchmark v2 positive gold citations exist & are temporally valid."""
    manifest = {
        r["doc_key"]: r
        for r in csv.DictReader((staging_dir / "corpus_final_manifest.csv").open(encoding="utf-8-sig"))
    }

    by_doc_key: dict[str, list[dict[str, Any]]] = {}
    by_doc_art: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for c in chunks:
        meta = c.get("metadata") or {}
        dk = str(c.get("doc_key") or meta.get("doc_key") or "").strip()
        if not dk:
            continue
        by_doc_key.setdefault(dk, []).append(c)
        art = str(c.get("article_number") or meta.get("article_number") or "").strip().lower()
        if art:
            by_doc_art.setdefault((dk, art), []).append(c)
        for q_art in meta.get("quoted_articles") or ():
            by_doc_art.setdefault((dk, str(q_art).strip().lower()), []).append(c)

    total_items = 0
    total_citations = 0
    missing_citations: list[dict[str, Any]] = []
    temporal_mismatches: list[dict[str, Any]] = []

    for split_file in BENCHMARK_POSITIVE_FILES:
        path = benchmark_dir / split_file
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            total_items += 1
            as_of = item["as_of_date"]
            for cit in item["gold_citations"]:
                total_citations += 1
                dk = cit["doc_key"]
                art = str(cit["article"]).strip()
                struct = manifest.get(dk, {}).get("structure", "")

                if struct in ("ok", "ok_with_appendix", "body_only", "ok_short") and art.lower() not in (
                    "toàn văn",
                    "nội dung án lệ",
                    "trạng thái hiệu lực",
                ):
                    matched = by_doc_art.get((dk, art.lower()), [])
                else:
                    matched = by_doc_key.get(dk, [])

                if not matched:
                    missing_citations.append(
                        {"id": item["id"], "doc_key": dk, "article": art, "structure": struct}
                    )
                    continue

                if art.lower() != "trạng thái hiệu lực":
                    valid_at = [c for c in matched if is_effective_at(c.get("metadata") or c, as_of)]
                    if not valid_at:
                        sample_meta = matched[0].get("metadata") or {}
                        temporal_mismatches.append(
                            {
                                "id": item["id"],
                                "doc_key": dk,
                                "article": art,
                                "as_of_date": as_of,
                                "effective_from": sample_meta.get("effective_from"),
                                "effective_to": sample_meta.get("effective_to"),
                            }
                        )

    return {
        "total_positive_items": total_items,
        "total_gold_citations": total_citations,
        "matched_citations": total_citations - len(missing_citations),
        "coverage_rate": round((total_citations - len(missing_citations)) / total_citations, 6)
        if total_citations
        else 0.0,
        "missing_count": len(missing_citations),
        "missing_citations": missing_citations[:25],
        "temporal_mismatch_count": len(temporal_mismatches),
        "temporal_mismatches": temporal_mismatches[:25],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Build Corpus v3 union chunks (core 85 + v3 staging)")
    ap.add_argument("--staging-dir", type=Path, default=DEFAULT_STAGING_DIR)
    ap.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    ap.add_argument("--benchmark-dir", type=Path, default=DEFAULT_BENCHMARK_DIR)
    ap.add_argument("--core-ref", type=str, default=DEFAULT_CORE_REF)
    ap.add_argument("--workers", type=int, default=min(8, max(1, (os.cpu_count() or 4) // 2)))
    ap.add_argument("--verify-benchmark-v2", action="store_true", default=True)
    args = ap.parse_args()
    require_build_inputs(args.staging_dir, args.benchmark_dir if args.verify_benchmark_v2 else None)

    t0 = time.time()
    backend_version = tokenizer_version()
    print(f"[1/5] Loading 85 core documents from {args.core_ref} (underthesea {backend_version})...")
    core_parents, core_chunks, core_summaries = load_core_85_from_git(args.core_ref, REPO)
    text_versions = load_text_versions(args.staging_dir)
    drops = {d["doc_key"]: d for d in text_versions.get("union_drops", [])}
    core_parents, core_chunks, core_summaries, dropped_core = drop_core_documents(
        core_parents,
        core_chunks,
        core_summaries,
        {k for k, d in drops.items() if d["corpus_source"] == "core_85"},
    )
    skipped_overlap: list[dict[str, str]] = [
        {"doc_key": k, "so_ky_hieu": "", "reason": f"duplicate_of:{drops[k]['keep']}", "corpus_source": "core_85"}
        for k in dropped_core
    ]
    v3_drop_keys = {k for k, d in drops.items() if d["corpus_source"] == "corpus_v3"}
    core_num_keys = {
        number_key(s["document_number"]) for s in core_summaries if number_key(s["document_number"])
    }
    core_doc_ids = {s["document_id"] for s in core_summaries}
    print(f"      Core loaded: {len(core_summaries)} docs, {len(core_parents)} parents, {len(core_chunks)} children")

    print(f"[2/5] Selecting active-indexable Corpus v3 documents from {args.staging_dir}...")
    manifest_rows = list(
        csv.DictReader((args.staging_dir / "corpus_final_manifest.csv").open(encoding="utf-8-sig"))
    )
    v3_ready = [
        r
        for r in manifest_rows
        if r["readiness"] == "ready" and r["status_provenance"] != "vbhn_superseded_by_newer"
    ]
    v3_rows: list[dict[str, str]] = []
    seen_v3_doc_ids: set[str] = set()
    missing_v3_drops = v3_drop_keys - {r["doc_key"] for r in v3_ready}
    if missing_v3_drops:
        raise ValueError(f"union_drops corpus_v3 doc_keys not active in staging: {sorted(missing_v3_drops)}")
    for r in sorted(v3_ready, key=lambda x: x["doc_key"]):
        if r["doc_key"] in v3_drop_keys:
            skipped_overlap.append(
                {"doc_key": r["doc_key"], "so_ky_hieu": r["so_ky_hieu"], "reason": f"duplicate_of:{drops[r['doc_key']]['keep']}"}
            )
            continue
        nk = number_key(r["so_ky_hieu"])
        if nk and nk in core_num_keys:
            skipped_overlap.append({"doc_key": r["doc_key"], "so_ky_hieu": r["so_ky_hieu"], "reason": "in_core_85"})
            continue
        did = sanitize_doc_id(r["doc_key"])
        if did in core_doc_ids or did in seen_v3_doc_ids:
            raise ValueError(f"Document ID collision: {did} ({r['doc_key']})")
        seen_v3_doc_ids.add(did)
        v3_rows.append(r)

    print(
        f"      Selected {len(v3_rows)} v3 staging docs (skipped {len(skipped_overlap)} core overlap: "
        f"{[s['doc_key'] for s in skipped_overlap]})"
    )

    print(f"[3/5] Parsing and chunking {len(v3_rows)} v3 documents with {args.workers} workers...")
    tasks = [(row, str(args.staging_dir)) for row in v3_rows]
    v3_parents: list[dict[str, Any]] = []
    v3_children: list[dict[str, Any]] = []
    v3_summaries: list[dict[str, Any]] = []

    if args.workers <= 1:
        results = [_chunk_single_v3_row(t) for t in tasks]
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            results = list(pool.map(_chunk_single_v3_row, tasks, chunksize=4))

    for res in results:
        v3_parents.extend(res["parents"])
        v3_children.extend(res["children"])
        v3_summaries.append(res["summary"])

    print(
        f"      v3 chunked in {time.time() - t0:.1f}s: "
        f"{len(v3_summaries)} docs, {len(v3_parents)} parents, {len(v3_children)} children"
    )

    all_parents = core_parents + v3_parents
    all_children = core_chunks + v3_children
    all_summaries = core_summaries + v3_summaries

    applied_versions = apply_text_versions(
        all_parents, all_children, all_summaries, text_versions.get("vbhn_text_versions", [])
    )
    print(f"      Applied {len(applied_versions)} VBHN text-version pairs from {TEXT_VERSIONS_FILE}")
    applied_procedures = apply_procedure_versions(
        all_parents, all_children, all_summaries, text_versions.get("procedure_versions", [])
    )
    print(f"      Applied {len(applied_procedures)} TTHC procedure-version rules from {TEXT_VERSIONS_FILE}")

    print(f"[4/5] Validating union contract ({len(all_summaries)} docs, {len(all_parents)} parents, {len(all_children)} children)...")
    validate_union_output(all_parents, all_children, all_summaries)
    print("      Contract validation: PASS (0 errors)")

    cov_report = None
    if args.verify_benchmark_v2:
        print(f"[5/5] Cross-checking 450 Benchmark v2 positive items in {args.benchmark_dir}...")
        cov_report = verify_benchmark_v2_coverage(all_children, args.benchmark_dir, args.staging_dir)
        print(
            f"      Benchmark v2 coverage: {cov_report['matched_citations']}/{cov_report['total_gold_citations']} "
            f"({cov_report['coverage_rate'] * 100:.2f}%), missing={cov_report['missing_count']}, "
            f"temporal_mismatches={cov_report['temporal_mismatch_count']}"
        )
        if cov_report["missing_count"] > 0 or cov_report["temporal_mismatch_count"] > 0:
            print("ERROR: Benchmark v2 cross-check failed!", file=sys.stderr)
            print(json.dumps(cov_report, ensure_ascii=False, indent=2), file=sys.stderr)
            return 1

    out_dir = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    chunks_path = out_dir / "chunks_v3.jsonl"
    parents_path = out_dir / "parents.json"
    versions_path = out_dir / "document_versions_v3.json"
    report_path = out_dir / "chunking_report.json"

    for path, content in (
        (chunks_path, "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in all_children)),
        (parents_path, json.dumps(all_parents, ensure_ascii=False, indent=2) + "\n"),
        (versions_path, json.dumps(all_summaries, ensure_ascii=False, indent=2) + "\n"),
    ):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)

    chunks_sha = chunk_file_sha256(chunks_path)
    parents_sha = chunk_file_sha256(parents_path)
    manifest_sha = chunk_file_sha256(args.staging_dir / "corpus_final_manifest.csv")

    report = {
        "corpus_version": "v3",
        "num_documents": len(all_summaries),
        "num_core_documents": len(core_summaries),
        "num_v3_staging_documents": len(v3_summaries),
        "skipped_overlap_documents": skipped_overlap,
        "vbhn_text_versions": applied_versions,
        "procedure_versions": applied_procedures,
        "num_parents": len(all_parents),
        "num_children": len(all_children),
        "num_duplicate_child_ids": 0,
        "chunks_path": repo_relative(chunks_path),
        "chunks_sha256": chunks_sha,
        "parents_sha256": parents_sha,
        "staging_manifest_sha256": manifest_sha,
        "core_git_ref": args.core_ref,
        "chunker": "scripts/build_corpus_v3_chunks.py + chunking/chunking_rules.py",
        "chunking_config": {
            "parent_max_chars": PARENT_MAX_CHARS,
            "child_max_tokens": CHILD_MAX_TOKENS,
            "child_max_units": CHILD_MAX_UNITS,
            "child_min_words": CHILD_MIN_WORDS,
            "child_min_chars": CHILD_MIN_CHARS,
            "child_context_max_words": CHILD_CONTEXT_MAX_WORDS,
            "fallback_overlap_words": FALLBACK_OVERLAP_WORDS,
        },
        "tokenization_backend": "underthesea",
        "tokenization_version": backend_version,
        "domain_group_counts": dict(Counter(s["domain_group"] for s in all_summaries)),
        "kind_counts": dict(Counter(s["kind"] for s in all_summaries)),
        "structure_counts": dict(Counter(s["structure"] for s in all_summaries)),
        "validity_status_counts": dict(Counter(s["validity_status"] for s in all_summaries)),
        "benchmark_v2_coverage": cov_report,
        "documents": all_summaries,
    }
    tmp_rep = report_path.with_suffix(".json.tmp")
    tmp_rep.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_rep.replace(report_path)

    print(f"\nDONE in {time.time() - t0:.1f}s")
    print(f"  chunks_v3.jsonl : {chunks_path} ({len(all_children):,} chunks, sha256={chunks_sha[:12]})")
    print(f"  parents.json    : {parents_path} ({len(all_parents):,} parents, sha256={parents_sha[:12]})")
    print(f"  chunking_report : {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
