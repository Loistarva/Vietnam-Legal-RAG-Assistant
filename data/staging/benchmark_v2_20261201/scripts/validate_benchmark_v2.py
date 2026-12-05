"""Validate Benchmark v2 (Dev/Test Positive & Negative + Gold v2) against Corpus v3.

Modes:
  --mode draft  : structural, grounding, temporal, anti-leakage, and shortcut checks (for active authoring).
  --mode final  : all draft checks + strict quota enforcement, dual-annotator sign-off, and Cohen's kappa >= 0.80.
  --freeze-test : writes canonical SHA-256 freeze manifest for Test v2 (only allowed when --mode final passes).
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parents[1]

VALID_DOMAIN_GROUPS = frozenset({
    "G1_hngd_hotich",
    "G2_hanh_chinh_tu_phap",
    "G3_dan_su_lien_quan",
})
VALID_REASONING_TYPES = frozenset({
    "single_doc_lookup",
    "multi_doc_synthesis",
    "temporal_as_of",
    "procedural_exception_precedent",
})
VALID_DIFFICULTIES = frozenset({"easy", "medium", "hard"})

# Patterns indicating a literal legal-number / document-title shortcut inside the question text.
SHORTCUT_RE = re.compile(
    r"(?:"
    r"\b\d{1,4}/\d{4}/(?:QH\d+|NĐ-CP|TT-BTP|TT-BCA|TT-BTC|TT-BYT|TT-BLĐTBXH|TT-BVHTTDL|TT-TANDTC|TT-BNG|TTLT|NQ-HĐTP|NQ-UBTVQH\d+|QĐ-TTg|QĐ-BTP|QĐ-BYT|VBHN|PL-UBTVQH\d+|AL)\b"
    r"|\b\d{1,4}/VBHN-[A-ZĐ]+\b"
    r"|\b(?:Nghị định|Thông tư|Thông tư liên tịch|Nghị quyết|Quyết định|Pháp lệnh|Án lệ)\s+(?:số\s+)?\d{1,4}(?:/\d{4})?\b"
    r"|\bLuật\s+số\s+\d{1,4}/\d{4}\b"
    r")",
    re.IGNORECASE,
)

VN_TOKEN_RE = re.compile(r"[0-9a-zàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợuùúủũụưừứửữựỳýỷỹỵđ]+", re.IGNORECASE)


def canonical_json_sha256(obj) -> str:
    blob = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).replace("\r\n", "\n") + "\n"
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def parse_iso_date(value: str | None) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = date.fromisoformat(value.strip())
        return parsed if parsed.isoformat() == value.strip() else None
    except ValueError:
        return None


def parse_vn_date(value: str | None) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    s = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return parse_iso_date(s)
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def normalize_text(text: str) -> str:
    s = unicodedata.normalize("NFC", text or "").casefold()
    return " ".join(VN_TOKEN_RE.findall(s))


def lexical_shingles(text: str) -> set[str]:
    tokens = VN_TOKEN_RE.findall(unicodedata.normalize("NFC", text or "").casefold())
    if not tokens:
        return set()
    bigrams = {f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)}
    return set(tokens) | bigrams


def jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def has_doc_shortcut(question: str) -> bool:
    return bool(SHORTCUT_RE.search(question or ""))


def compute_cohen_kappa(labels_a: list[str], labels_b: list[str]) -> float:
    """Compute unweighted Cohen's kappa over paired categorical labels."""
    if len(labels_a) != len(labels_b) or not labels_a:
        return 0.0
    n = len(labels_a)
    po = sum(1 for a, b in zip(labels_a, labels_b) if a == b) / n
    ca = Counter(labels_a)
    cb = Counter(labels_b)
    pe = sum((ca[k] / n) * (cb[k] / n) for k in set(ca) | set(cb))
    if pe >= 1.0:
        return 1.0 if po == 1.0 else 0.0
    return (po - pe) / (1.0 - pe)


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8-sig")
    rows = []
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path.name}:{lineno}: invalid JSON: {exc}") from exc
        if not isinstance(obj, dict):
            raise ValueError(f"{path.name}:{lineno}: JSONL row must be an object")
        rows.append(obj)
    return rows


def load_corpus_manifest(manifest_path: Path) -> dict[str, dict]:
    with manifest_path.open(encoding="utf-8-sig", newline="") as fh:
        return {row["doc_key"]: row for row in csv.DictReader(fh)}


def _article_exists_in_text(doc_text: str, article_number: str) -> bool:
    art = str(article_number).strip()
    if not art or art.lower() in ("trạng thái hiệu lực", "toàn văn", "nội dung án lệ"):
        return True
    pat = re.compile(rf"(?m)^\s*Điều\s+{re.escape(art)}\b(?:\.|:|\s|$)", re.IGNORECASE)
    return bool(pat.search(doc_text))


def _validate_positive_record(
    item: dict,
    expected_split: str,
    corpus: dict[str, dict],
    corpus_root: Path,
    text_cache: dict[str, str],
    final: bool,
) -> list[str]:
    issues: list[str] = []
    qid = item.get("id", "<missing-id>")
    for req in ("id", "split", "cluster_id", "domain_group", "reasoning_type", "difficulty", "as_of_date", "question", "gold_citations", "reference_answer"):
        val = item.get(req)
        if val is None or (isinstance(val, str) and not val.strip()):
            issues.append(f"{qid}: missing required field '{req}'")
    if item.get("split") != expected_split:
        issues.append(f"{qid}: split='{item.get('split')}' != expected '{expected_split}'")
    if item.get("domain_group") not in VALID_DOMAIN_GROUPS:
        issues.append(f"{qid}: invalid domain_group '{item.get('domain_group')}'")
    if item.get("reasoning_type") not in VALID_REASONING_TYPES:
        issues.append(f"{qid}: invalid reasoning_type '{item.get('reasoning_type')}'")
    if item.get("difficulty") not in VALID_DIFFICULTIES:
        issues.append(f"{qid}: invalid difficulty '{item.get('difficulty')}'")

    as_of = parse_iso_date(item.get("as_of_date"))
    if as_of is None:
        issues.append(f"{qid}: invalid ISO as_of_date '{item.get('as_of_date')}'")

    citations = item.get("gold_citations")
    if not isinstance(citations, list) or not citations:
        issues.append(f"{qid}: gold_citations must be a non-empty list")
        citations = []

    distinct_docs = set()
    for idx, cit in enumerate(citations):
        if not isinstance(cit, dict):
            issues.append(f"{qid}: gold_citations[{idx}] must be an object")
            continue
        doc_key = cit.get("doc_key", "")
        art = str(cit.get("article", "")).strip()
        if not doc_key or not art:
            issues.append(f"{qid}: gold_citations[{idx}] requires 'doc_key' and 'article'")
            continue
        distinct_docs.add(doc_key)
        meta = corpus.get(doc_key)
        if meta is None:
            issues.append(f"{qid}: gold_citations[{idx}] unknown corpus doc_key '{doc_key}'")
            continue
        if meta.get("readiness") != "ready":
            issues.append(f"{qid}: gold_citations[{idx}] doc_key '{doc_key}' readiness is '{meta.get('readiness')}' (must be 'ready')")
        if meta.get("status_provenance") == "vbhn_superseded_by_newer" and item.get("reasoning_type") != "temporal_as_of":
            issues.append(f"{qid}: gold_citations[{idx}] cites superseded VBHN '{doc_key}' outside temporal_as_of query")

        # Temporal validity check against Corpus v3 manifest dates
        if as_of is not None and art.lower() != "trạng thái hiệu lực" and meta.get("kind") != "precedent":
            eff_from = parse_vn_date(meta.get("hieu_luc_tu"))
            eff_to = parse_vn_date(meta.get("het_hieu_luc"))
            if eff_from and as_of < eff_from:
                issues.append(
                    f"{qid}: temporal violation on '{doc_key}': as_of_date {as_of} < hieu_luc_tu {eff_from}"
                )
            if eff_to and as_of >= eff_to:
                issues.append(
                    f"{qid}: temporal violation on '{doc_key}': as_of_date {as_of} >= het_hieu_luc {eff_to}"
                )

        # Verify cited article exists in staged text (when document has parsed articles)
        if meta.get("structure") in ("ok", "ok_with_appendix", "body_only", "ok_short") and meta.get("txt_path"):
            if doc_key not in text_cache:
                txt_file = corpus_root / meta["txt_path"]
                text_cache[doc_key] = txt_file.read_text(encoding="utf-8") if txt_file.is_file() else ""
            if text_cache[doc_key] and not _article_exists_in_text(text_cache[doc_key], art):
                issues.append(f"{qid}: cited article 'Điều {art}' not found in '{doc_key}' text")

    if item.get("reasoning_type") == "multi_doc_synthesis" and len(distinct_docs) < 2:
        issues.append(f"{qid}: reasoning_type='multi_doc_synthesis' requires >= 2 distinct doc_keys in gold_citations")

    if final:
        if item.get("gold_verified") is not True:
            issues.append(f"{qid}: final mode requires gold_verified=true")
        ann = item.get("annotation") or {}
        if not isinstance(ann, dict):
            issues.append(f"{qid}: final mode requires annotation object")
        else:
            a1 = (ann.get("annotator_a") or "").strip()
            a2 = (ann.get("annotator_b") or "").strip()
            if not a1:
                issues.append(f"{qid}: missing annotation.annotator_a")
            if expected_split == "test" and (not a2 or a1 == a2):
                issues.append(f"{qid}: Test v2 final mode requires two distinct annotators (annotator_a != annotator_b)")
            if ann.get("agreement_label_a") and ann.get("agreement_label_b"):
                if ann["agreement_label_a"] != ann["agreement_label_b"] and not (ann.get("adjudicator") or "").strip():
                    issues.append(f"{qid}: disagreement requires non-empty annotation.adjudicator")

    return issues


def _validate_negative_record(
    item: dict,
    expected_split: str,
    neg_policies: dict[str, dict],
    final: bool,
) -> list[str]:
    issues: list[str] = []
    qid = item.get("id", "<missing-id>")
    for req in ("id", "split", "cluster_id", "negative_category", "expected_route", "expected_policy", "as_of_date", "question", "rationale"):
        val = item.get(req)
        if val is None or (isinstance(val, str) and not val.strip()):
            issues.append(f"{qid}: missing required field '{req}'")
    if item.get("split") != expected_split:
        issues.append(f"{qid}: split='{item.get('split')}' != expected '{expected_split}'")
    if parse_iso_date(item.get("as_of_date")) is None:
        issues.append(f"{qid}: invalid ISO as_of_date '{item.get('as_of_date')}'")
    cat = item.get("negative_category")
    if cat not in neg_policies:
        issues.append(f"{qid}: invalid negative_category '{cat}'")
    else:
        exp = neg_policies[cat]
        if item.get("expected_route") != exp["expected_route"]:
            issues.append(f"{qid}: expected_route '{item.get('expected_route')}' != policy '{exp['expected_route']}'")
        if item.get("expected_policy") != exp["expected_policy"]:
            issues.append(f"{qid}: expected_policy '{item.get('expected_policy')}' != policy '{exp['expected_policy']}'")
    if item.get("gold_citations"):
        issues.append(f"{qid}: negative query must not carry non-empty gold_citations")
    if final and item.get("gold_verified") is not True:
        issues.append(f"{qid}: final mode requires gold_verified=true")
    return issues


def validate_benchmark_v2(
    dev_pos: list[dict],
    test_pos: list[dict],
    dev_neg: list[dict],
    test_neg: list[dict],
    corpus: dict[str, dict],
    corpus_root: Path,
    config: dict,
    legacy_test_v1: list[dict] | None = None,
    final: bool = False,
) -> tuple[list[str], dict]:
    """Validate all 4 Benchmark v2 splits and return (issues, metrics_summary)."""
    issues: list[str] = []
    text_cache: dict[str, str] = {}
    neg_policies = config["negative_policies"]

    # 1. Per-record validation
    for row in dev_pos:
        issues.extend(_validate_positive_record(row, "dev", corpus, corpus_root, text_cache, final))
    for row in test_pos:
        issues.extend(_validate_positive_record(row, "test", corpus, corpus_root, text_cache, final))
    for row in dev_neg:
        issues.extend(_validate_negative_record(row, "dev", neg_policies, final))
    for row in test_neg:
        issues.extend(_validate_negative_record(row, "test", neg_policies, final))

    all_rows = dev_pos + test_pos + dev_neg + test_neg
    all_ids = [r.get("id") for r in all_rows if r.get("id")]
    if len(all_ids) != len(set(all_ids)):
        dups = sorted(k for k, c in Counter(all_ids).items() if c > 1)
        issues.append(f"Duplicate question IDs across splits: {dups[:10]}")

    norm_qs = [normalize_text(r.get("question", "")) for r in all_rows]
    if len(norm_qs) != len(set(norm_qs)):
        dup_qs = [q for q, c in Counter(norm_qs).items() if c > 1]
        issues.append(f"Exact duplicate normalized questions found ({len(dup_qs)}): {dup_qs[:3]}")

    # 2. Cluster-level zero-leakage between Dev and Test
    dev_clusters = {r.get("cluster_id") for r in dev_pos + dev_neg if r.get("cluster_id")}
    test_clusters = {r.get("cluster_id") for r in test_pos + test_neg if r.get("cluster_id")}
    shared_clusters = sorted(dev_clusters & test_clusters)
    if shared_clusters and not config["anti_leakage"].get("allow_shared_clusters", False):
        issues.append(f"Cluster leakage between Dev and Test ({len(shared_clusters)} shared): {shared_clusters[:10]}")

    # 3. Pairwise lexical similarity anti-leakage (Dev vs Test, and Test v2 vs legacy Test v1)
    max_j = config["anti_leakage"]["max_dev_test_jaccard"]
    dev_shingles = [(r.get("id", "?"), lexical_shingles(r.get("question", ""))) for r in dev_pos + dev_neg]
    test_shingles = [(r.get("id", "?"), lexical_shingles(r.get("question", ""))) for r in test_pos + test_neg]
    max_observed_j = 0.0
    leak_pairs = []
    for tid, ts in test_shingles:
        for did, ds in dev_shingles:
            sim = jaccard_similarity(ts, ds)
            if sim > max_observed_j:
                max_observed_j = sim
            if sim >= max_j:
                leak_pairs.append((tid, did, round(sim, 3)))
    if leak_pairs:
        issues.append(f"Lexical leakage (Jaccard >= {max_j}) between Test and Dev: {leak_pairs[:5]}")

    max_v1_j = config["anti_leakage"]["max_legacy_v1_jaccard"]
    v1_leaks = []
    if legacy_test_v1:
        v1_shingles = [(r.get("id", "?"), lexical_shingles(r.get("question", ""))) for r in legacy_test_v1]
        for tid, ts in test_shingles:
            for vid, vs in v1_shingles:
                sim = jaccard_similarity(ts, vs)
                if sim >= max_v1_j:
                    v1_leaks.append((tid, vid, round(sim, 3)))
        if v1_leaks:
            issues.append(f"Overlap with legacy Test v1 (Jaccard >= {max_v1_j}): {v1_leaks[:5]}")

    # 4. Article-level overlap ceiling between Dev Positive and Test Positive
    dev_articles = {
        (c.get("doc_key"), str(c.get("article", "")).strip())
        for r in dev_pos
        for c in (r.get("gold_citations") or [])
        if isinstance(c, dict) and c.get("doc_key")
    }
    test_articles = {
        (c.get("doc_key"), str(c.get("article", "")).strip())
        for r in test_pos
        for c in (r.get("gold_citations") or [])
        if isinstance(c, dict) and c.get("doc_key")
    }
    art_overlap = dev_articles & test_articles
    art_overlap_rate = (len(art_overlap) / len(test_articles)) if test_articles else 0.0
    max_art_overlap = config["anti_leakage"]["max_dev_test_article_overlap_rate"]
    if test_articles and art_overlap_rate > max_art_overlap:
        issues.append(
            f"Dev/Test article overlap rate {art_overlap_rate:.1%} exceeds ceiling {max_art_overlap:.1%} "
            f"({len(art_overlap)}/{len(test_articles)} Test articles)"
        )

    # 5. Anti-shortcut rate (literal document numbers/titles inside questions)
    def shortcut_rate(rows: list[dict]) -> float:
        if not rows:
            return 0.0
        return sum(1 for r in rows if has_doc_shortcut(r.get("question", ""))) / len(rows)

    dev_sc = shortcut_rate(dev_pos)
    test_sc = shortcut_rate(test_pos)
    if final:
        if dev_sc > config["splits"]["dev_positive"]["max_shortcut_rate"]:
            issues.append(
                f"Dev Positive shortcut rate {dev_sc:.1%} > max {config['splits']['dev_positive']['max_shortcut_rate']:.1%}"
            )
        if test_sc > config["splits"]["test_positive"]["max_shortcut_rate"]:
            issues.append(
                f"Test Positive shortcut rate {test_sc:.1%} > max {config['splits']['test_positive']['max_shortcut_rate']:.1%}"
            )

    # 6. Stratified Quota Enforcement & Concentration Caps (--mode final)
    def check_positive_quotas(name: str, rows: list[dict], spec: dict):
        if len(rows) != spec["target_count"]:
            issues.append(f"{name}: count {len(rows)} != target {spec['target_count']}")
        doc_counts = Counter(
            c.get("doc_key")
            for r in rows
            for c in (r.get("gold_citations") or [])
            if isinstance(c, dict) and c.get("doc_key")
        )
        if len(doc_counts) < spec["min_distinct_docs"]:
            issues.append(f"{name}: distinct cited docs {len(doc_counts)} < min {spec['min_distinct_docs']}")
        if rows and doc_counts:
            top_doc, top_cnt = doc_counts.most_common(1)[0]
            # Count unique queries citing top_doc
            top_q_share = sum(
                1 for r in rows if any(isinstance(c, dict) and c.get("doc_key") == top_doc for c in (r.get("gold_citations") or []))
            ) / len(rows)
            if top_q_share > spec["max_single_doc_share"]:
                issues.append(
                    f"{name}: single-doc concentration on '{top_doc}' is {top_q_share:.1%} > max {spec['max_single_doc_share']:.1%}"
                )
        dom_counts = Counter(r.get("domain_group") for r in rows)
        for dom, bounds in spec["domain_quotas"].items():
            cnt = dom_counts.get(dom, 0)
            if not (bounds["min"] <= cnt <= bounds["max"]):
                issues.append(f"{name}: domain '{dom}' count {cnt} outside [{bounds['min']}, {bounds['max']}]")
        reas_counts = Counter(r.get("reasoning_type") for r in rows)
        for rt, bounds in spec["reasoning_quotas"].items():
            cnt = reas_counts.get(rt, 0)
            if not (bounds["min"] <= cnt <= bounds["max"]):
                issues.append(f"{name}: reasoning '{rt}' count {cnt} outside [{bounds['min']}, {bounds['max']}]")
        multi_doc = sum(
            1 for r in rows if len({c.get("doc_key") for c in (r.get("gold_citations") or []) if isinstance(c, dict)}) >= 2
        )
        if multi_doc < spec["min_multi_doc_items"]:
            issues.append(f"{name}: multi-doc items {multi_doc} < min {spec['min_multi_doc_items']}")
        prec_cnt = sum(
            1 for r in rows
            if any(corpus.get(c.get("doc_key", ""), {}).get("kind") == "precedent" for c in (r.get("gold_citations") or []) if isinstance(c, dict))
        )
        if prec_cnt < spec["min_precedent_items"]:
            issues.append(f"{name}: precedent items {prec_cnt} < min {spec['min_precedent_items']}")
        default_date = parse_iso_date(config["default_as_of_date"])
        hist_cnt = sum(
            1 for r in rows if (d := parse_iso_date(r.get("as_of_date"))) and default_date and d < default_date
        )
        if hist_cnt < spec["min_historical_as_of_items"]:
            issues.append(f"{name}: historical as_of_date items {hist_cnt} < min {spec['min_historical_as_of_items']}")

    def check_negative_quotas(name: str, rows: list[dict], spec: dict):
        if len(rows) != spec["target_count"]:
            issues.append(f"{name}: count {len(rows)} != target {spec['target_count']}")
        cat_counts = Counter(r.get("negative_category") for r in rows)
        for cat, bounds in spec["category_quotas"].items():
            cnt = cat_counts.get(cat, 0)
            if not (bounds["min"] <= cnt <= bounds["max"]):
                issues.append(f"{name}: negative_category '{cat}' count {cnt} outside [{bounds['min']}, {bounds['max']}]")

    if final:
        check_positive_quotas("test_positive", test_pos, config["splits"]["test_positive"])
        check_positive_quotas("dev_positive", dev_pos, config["splits"]["dev_positive"])
        check_negative_quotas("test_negative", test_neg, config["splits"]["test_negative"])
        check_negative_quotas("dev_negative", dev_neg, config["splits"]["dev_negative"])

    # 7. Dual-annotator Cohen's kappa gate
    labels_a, labels_b = [], []
    dual_test = 0
    for r in test_pos + test_neg:
        ann = r.get("annotation") or {}
        if isinstance(ann, dict) and ann.get("annotator_a") and ann.get("annotator_b") and ann["annotator_a"] != ann["annotator_b"]:
            dual_test += 1
        if isinstance(ann, dict) and ann.get("agreement_label_a") and ann.get("agreement_label_b"):
            labels_a.append(str(ann["agreement_label_a"]))
            labels_b.append(str(ann["agreement_label_b"]))
    kappa = compute_cohen_kappa(labels_a, labels_b) if labels_a else None
    if final:
        min_kappa = config["quality_gates"]["min_cohen_kappa"]
        if kappa is None or kappa < min_kappa:
            issues.append(f"Inter-annotator Cohen's kappa {kappa} < required {min_kappa}")

    metrics = {
        "counts": {
            "dev_positive": len(dev_pos),
            "test_positive": len(test_pos),
            "dev_negative": len(dev_neg),
            "test_negative": len(test_neg),
            "total": len(all_rows),
        },
        "shared_clusters": len(shared_clusters),
        "max_dev_test_jaccard": round(max_observed_j, 4),
        "dev_test_article_overlap_rate": round(art_overlap_rate, 4),
        "dev_shortcut_rate": round(dev_sc, 4),
        "test_shortcut_rate": round(test_sc, 4),
        "distinct_docs_test_positive": len({
            c.get("doc_key") for r in test_pos for c in (r.get("gold_citations") or []) if isinstance(c, dict) and c.get("doc_key")
        }),
        "cohen_kappa": round(kappa, 4) if kappa is not None else None,
        "dual_annotated_test": dual_test,
    }
    return issues, metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Benchmark v2 against Corpus v3.")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "templates", help="Directory containing dev/test JSONL files")
    parser.add_argument("--config", type=Path, default=ROOT / "benchmark_v2_config.json", help="Path to benchmark_v2_config.json")
    parser.add_argument("--corpus-manifest", type=Path, default=None, help="Override path to corpus_final_manifest.csv")
    parser.add_argument("--mode", choices=("draft", "final"), default="draft", help="Validation strictness")
    parser.add_argument("--freeze-test", type=Path, default=None, help="Write Test v2 SHA-256 freeze manifest if final validation passes")
    args = parser.parse_args(argv)

    config = json.loads(args.config.read_text(encoding="utf-8-sig"))
    manifest_path = args.corpus_manifest or (args.config.parent / config["corpus_manifest_relpath"]).resolve()
    corpus = load_corpus_manifest(manifest_path)

    legacy_path = (args.config.parent / config["legacy_test_v1_relpath"]).resolve()
    legacy_test_v1 = json.loads(legacy_path.read_text(encoding="utf-8-sig")) if legacy_path.is_file() else []

    dev_pos = read_jsonl(args.data_dir / "dev_positive.jsonl")
    test_pos = read_jsonl(args.data_dir / "test_positive.jsonl")
    dev_neg = read_jsonl(args.data_dir / "dev_negative.jsonl")
    test_neg = read_jsonl(args.data_dir / "test_negative.jsonl")

    issues, metrics = validate_benchmark_v2(
        dev_pos=dev_pos,
        test_pos=test_pos,
        dev_neg=dev_neg,
        test_neg=test_neg,
        corpus=corpus,
        corpus_root=manifest_path.parent,
        config=config,
        legacy_test_v1=legacy_test_v1,
        final=(args.mode == "final"),
    )

    print(json.dumps({"mode": args.mode, "metrics": metrics, "issue_count": len(issues)}, ensure_ascii=False, indent=2))
    if issues:
        for item in issues[:40]:
            print(f"[FAIL] {item}")
        if len(issues) > 40:
            print(f"... and {len(issues) - 40} more issues")
        return 1

    if args.freeze_test:
        if args.mode != "final":
            print("[FAIL] --freeze-test requires --mode final")
            return 1
        payload = {"test_positive": test_pos, "test_negative": test_neg}
        freeze_obj = {
            "benchmark_version": config["benchmark_version"],
            "frozen_on": date.today().isoformat(),
            "test_positive_count": len(test_pos),
            "test_negative_count": len(test_neg),
            "test_ids": [r["id"] for r in test_pos + test_neg],
            "sha256": canonical_json_sha256(payload),
        }
        args.freeze_test.write_text(json.dumps(freeze_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[FROZEN] Wrote {args.freeze_test} (sha256={freeze_obj['sha256'][:16]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
