"""Run Zero-shot (Prompt A, qwen2.5:7b) baseline on a Dev v2 Positive subset and score against Gold + Run B.

Strictly restricted to Dev v2 Positive queries (enforces D-12 via require_queries_not_consumed).
Reuses Prompt A (generation.prompt_builder), QwenGateway (model_gateway.llm_gateway),
citation_parser (with document_aliases_v3.json), and evaluation.metrics.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
import sys
import time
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

from evaluation.citation_parser import parse_citations
from evaluation.document_aliases import load_alias_map
from evaluation.evaluate_zero_shot import exact_match, token_f1
from evaluation.metrics import (
    BOOTSTRAP_SEED,
    _bootstrap_mean_confidence_interval,
    citation_match_scores,
)
from evaluation.test_run_freeze import require_queries_not_consumed
from evaluation.zero_shot import RUN_MODE, count_cjk_chars
from generation.prompt_builder import PROMPT_A_VERSION, build_zero_shot_prompt
from model_gateway.llm_gateway import DEFAULT_CONFIG_PATH, QwenGateway
from retrieval.settings import load_settings
from scripts.run_corpus_v3_dev_regression import _check_dev_path, _percentile, _read_jsonl

DEFAULT_DEV_POS = REPO / "data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl"
DEFAULT_IDS_FILE = REPO / "reports/retrieval/mmr_dev_v2/run_b/ids_scored.txt"
DEFAULT_RUN_B_RESULTS = REPO / "reports/retrieval/mmr_dev_v2/run_b/l08_scored/results.jsonl"
DEFAULT_ALIAS_MAP = REPO / "data/reference/document_aliases_v3.json"
DEFAULT_REGISTRY = REPO / "data/chunking_output_v3/release_20261207/document_versions_v3.json"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _git_sha() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO, check=True, capture_output=True, text=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def select_stratified_sample(
    rows: list[dict[str, Any]],
    sample_size: int,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Deterministically select a sample stratified by (domain_group, reasoning_type)."""
    if sample_size >= len(rows):
        return list(rows)
    rng = random.Random(seed)
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in sorted(rows, key=lambda r: r["id"]):
        buckets[(row["domain_group"], row["reasoning_type"])].append(row)

    # Largest-remainder allocation proportional to bucket size
    total = len(rows)
    exact = {k: len(v) * sample_size / total for k, v in buckets.items()}
    alloc = {k: int(v) for k, v in exact.items()}
    # Guarantee at least 1 from any non-empty bucket if sample_size >= len(buckets)
    if sample_size >= len(buckets):
        for k in buckets:
            if alloc[k] == 0:
                alloc[k] = 1
    while sum(alloc.values()) > sample_size:
        # Trim from bucket with smallest fractional overshoot among alloc > 1
        cand = max(
            (k for k, c in alloc.items() if c > 1),
            key=lambda k: (alloc[k] - exact[k], k),
        )
        alloc[cand] -= 1
    while sum(alloc.values()) < sample_size:
        cand = max(
            (k for k, c in alloc.items() if c < len(buckets[k])),
            key=lambda k: (exact[k] - alloc[k], -len(buckets[k]), k),
        )
        alloc[cand] += 1

    picked: list[dict[str, Any]] = []
    for key in sorted(buckets):
        pool = list(buckets[key])
        rng.shuffle(pool)
        picked.extend(pool[: alloc[key]])
    picked.sort(key=lambda r: r["id"])
    return picked


def _build_doc_key_to_doc_id(chunks_path: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    with chunks_path.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            dk = row.get("doc_key")
            doc_id = row.get("document_id")
            if dk and doc_id:
                mapping.setdefault(str(dk), str(doc_id))
    return mapping


def _gold_targets_for_row(row: dict[str, Any], doc_map: dict[str, str]) -> tuple[list[str], set[str], set[str]]:
    """Return (gold_clause_ids, gold_article_ids, gold_article_numbers)."""
    clause_ids: list[str] = []
    article_ids: set[str] = set()
    article_nums: set[str] = set()
    for cit in row["gold_citations"]:
        doc_id = doc_map.get(str(cit["doc_key"]))
        art = str(cit.get("article") or "").strip()
        clause = str(cit.get("clause") or "").strip()
        if doc_id and re.fullmatch(r"\d+[a-z]?", art):
            article_ids.add(f"{doc_id}_art_{art}")
            article_nums.add(art.lower())
            if clause and re.fullmatch(r"\d+[a-z]?", clause):
                clause_ids.append(f"{doc_id}_art_{art}_clause_{clause}")
    return clause_ids, article_ids, article_nums


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    tmp.replace(path)


def main() -> int:
    ap = argparse.ArgumentParser(description="Corpus v3 Dev v2 Zero-shot baseline (Prompt A, Qwen 2.5 7B)")
    ap.add_argument("--dev-pos", type=Path, default=DEFAULT_DEV_POS)
    ap.add_argument("--ids-file", type=Path, default=DEFAULT_IDS_FILE)
    ap.add_argument("--run-b-results", type=Path, default=DEFAULT_RUN_B_RESULTS)
    ap.add_argument("--alias-map", type=Path, default=DEFAULT_ALIAS_MAP)
    ap.add_argument("--registry-path", type=Path, default=DEFAULT_REGISTRY)
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    ap.add_argument("--sample-size", type=int, default=30)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args()

    _check_dev_path(args.dev_pos)
    if "test" in args.dev_pos.name.lower():
        raise ValueError(f"Refusing Test split input: {args.dev_pos}")
    all_dev = _read_jsonl(args.dev_pos)
    for row in all_dev:
        if row.get("split") != "dev" or not str(row.get("id", "")).startswith("V2_DEV_POS_"):
            raise ValueError(f"Non-Dev row detected: {row.get('id')!r}")

    allowed_ids = set(args.ids_file.read_text(encoding="utf-8").split())
    pool = [r for r in all_dev if r["id"] in allowed_ids]
    selected = select_stratified_sample(pool, sample_size=args.sample_size, seed=args.seed)
    require_queries_not_consumed(selected)

    settings = load_settings()
    chunks_path = REPO / settings["retrieval"]["corpus_path"]
    doc_map = _build_doc_key_to_doc_id(chunks_path)
    alias_map = load_alias_map(args.alias_map, registry_path=args.registry_path)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    results_path = args.out_dir / f"zero_shot_dev_v2_{len(selected)}.jsonl"
    existing_by_id: dict[str, dict[str, Any]] = {}
    if results_path.exists():
        for row in _read_jsonl(results_path):
            existing_by_id[row["query_id"]] = row

    gateway = QwenGateway(args.config)
    cfg = gateway.config
    started_at = datetime.now(timezone.utc).isoformat()
    print(
        f"[1/2] Running Zero-shot ({cfg.model}, {PROMPT_A_VERSION}) on {len(selected)} Dev v2 queries "
        f"(resumed {len(existing_by_id)})...",
        flush=True,
    )

    ordered_results: list[dict[str, Any]] = []
    t_all = time.perf_counter()
    for idx, item in enumerate(selected, start=1):
        qid = item["id"]
        if qid in existing_by_id:
            ordered_results.append(existing_by_id[qid])
            continue
        question = item["question"]
        as_of = item["as_of_date"]
        prompt = build_zero_shot_prompt(query=question, as_of_date=as_of)
        t0 = time.perf_counter()
        try:
            resp = gateway.generate(
                prompt=prompt,
                query_id=qid,
                run_mode=RUN_MODE,
                prompt_version=PROMPT_A_VERSION,
            )
            lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            tok_usage = resp.token_usage.model_dump()
            answer_text = resp.answer or ""
            rec = {
                "query_id": qid,
                "split": "dev",
                "domain_group": item["domain_group"],
                "reasoning_type": item["reasoning_type"],
                "difficulty": item["difficulty"],
                "as_of_date": as_of,
                "question": question,
                "answer": answer_text,
                "error": None,
                "context_used": False,
                "model": resp.model,
                "model_digest": resp.model_digest or gateway.model_digest,
                "ollama_version": resp.ollama_version or gateway.ollama_version,
                "prompt_version": resp.prompt_version,
                "temperature": resp.temperature,
                "num_predict": resp.num_predict,
                "num_ctx": resp.num_ctx,
                "input_tokens": tok_usage.get("input") or tok_usage.get("input_tokens") or tok_usage.get("prompt_tokens"),
                "output_tokens": tok_usage.get("output") or tok_usage.get("output_tokens") or tok_usage.get("completion_tokens"),
                "token_usage": tok_usage,
                "done_reason": resp.done_reason,
                "truncated": bool(resp.truncated),
                "cjk_chars": count_cjk_chars(answer_text),
                "latency_ms": lat_ms,
                "llm_total_ms": resp.latency_ms,
                "load_ms": resp.load_duration_ms,
                "prompt_eval_ms": resp.prompt_eval_duration_ms,
                "eval_ms": resp.eval_duration_ms,
                "ttft_model_ms": resp.ttft_model_ms,
                "prediction_sha256": hashlib.sha256(answer_text.encode("utf-8")).hexdigest(),
            }
        except Exception as exc:
            lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            rec = {
                "query_id": qid,
                "split": "dev",
                "domain_group": item["domain_group"],
                "reasoning_type": item["reasoning_type"],
                "difficulty": item["difficulty"],
                "as_of_date": as_of,
                "question": question,
                "answer": None,
                "error": f"{type(exc).__name__}: {exc}",
                "context_used": False,
                "model": cfg.model,
                "prompt_version": PROMPT_A_VERSION,
                "truncated": False,
                "cjk_chars": 0,
                "latency_ms": lat_ms,
            }
        ordered_results.append(rec)
        _write_jsonl(results_path, ordered_results)
        print(
            f"      [{idx}/{len(selected)}] {qid} ({item['domain_group']}) "
            f"{lat_ms/1000:.1f}s out_tok={rec.get('output_tokens')} err={rec['error']}",
            flush=True,
        )

    print(f"[2/2] Scoring Zero-shot predictions against Gold + Run B ({time.perf_counter() - t_all:.1f}s)...", flush=True)
    gold_by_id = {r["id"]: r for r in selected}
    run_b_by_id: dict[str, dict[str, Any]] = {}
    if args.run_b_results.exists():
        for row in _read_jsonl(args.run_b_results):
            run_b_by_id[row["query_id"]] = row

    scored_rows: list[dict[str, Any]] = []
    rubric_rows: list[dict[str, Any]] = []
    total_gen_cits = 0
    total_correct_cits = 0
    for rec in ordered_results:
        qid = rec["query_id"]
        gold_row = gold_by_id[qid]
        ref_ans = gold_row["reference_answer"]
        ans = rec.get("answer") or ""
        em = exact_match(ans, ref_ans)
        f1 = token_f1(ans, ref_ans)

        parsed_cits = parse_citations(ans, alias_map=alias_map)
        gold_clauses, gold_arts, gold_art_nums = _gold_targets_for_row(gold_row, doc_map)

        # Strict clause-level citation scores (same scorer as Run A/B)
        cit_score = citation_match_scores(parsed_cits, {"gold_clause_ids": gold_clauses}) or {
            "citation_precision": 0.0,
            "citation_recall": 0.0,
            "generated_citations": 0,
            "correct_citations": 0,
        }
        tok_usage = rec.get("token_usage") or {}
        in_tok = rec.get("input_tokens") if rec.get("input_tokens") is not None else tok_usage.get("input")
        out_tok = rec.get("output_tokens") if rec.get("output_tokens") is not None else tok_usage.get("output")
        total_gen_cits += int(cit_score["generated_citations"])
        total_correct_cits += int(cit_score["correct_citations"])

        # Article-level citation recall (exact document_id + article)
        cited_arts = {c["article_id"] for c in parsed_cits if c.get("article_id")}
        art_recall = len(cited_arts & gold_arts) / len(gold_arts) if gold_arts else 0.0

        # Article-number-only mention recall (lenient diagnostic: ignores VBHN vs original doc_id mismatch)
        mentioned_art_nums = {
            str(c["article_number"]).strip().lower()
            for c in parsed_cits
            if c.get("article_number")
        }
        art_num_recall = len(mentioned_art_nums & gold_art_nums) / len(gold_art_nums) if gold_art_nums else 0.0

        # Compare with Run B (Controlled RAG, MMR lambda=0.8) on exact same question
        rb = run_b_by_id.get(qid)
        rb_cs = (rb or {}).get("citation_scores") or {}
        rb_arts = {c["article_id"] for c in (rb or {}).get("citations") or [] if c.get("article_id")}
        rb_pass = (rb or {}).get("grounding_status") == "PASS"
        rb_art_recall = (len(rb_arts & gold_arts) / len(gold_arts)) if (rb_pass and gold_arts) else 0.0

        scored_rows.append(
            {
                "query_id": qid,
                "domain_group": rec["domain_group"],
                "reasoning_type": rec["reasoning_type"],
                "difficulty": rec["difficulty"],
                "as_of_date": rec["as_of_date"],
                "exact_match": round(em, 4),
                "token_f1": round(f1, 4),
                "citation_precision": round(float(cit_score["citation_precision"]), 4),
                "citation_recall": round(float(cit_score["citation_recall"]), 4),
                "generated_citations": int(cit_score["generated_citations"]),
                "correct_citations": int(cit_score["correct_citations"]),
                "article_recall": round(art_recall, 4),
                "article_number_mention_recall": round(art_num_recall, 4),
                "parsed_citations_count": len(parsed_cits),
                "cjk_chars": rec.get("cjk_chars", 0),
                "truncated": bool(rec.get("truncated", False)),
                "latency_ms": rec.get("latency_ms"),
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "run_b_grounding_status": (rb or {}).get("grounding_status"),
                "run_b_citation_precision": rb_cs.get("citation_precision"),
                "run_b_citation_recall": rb_cs.get("citation_recall"),
                "run_b_article_recall": round(rb_art_recall, 4) if rb else None,
            }
        )
        rubric_cits = [
            {("document_slug" if k == "doc_key" else k): v for k, v in c.items()}
            for c in gold_row["gold_citations"]
        ]
        rubric_rows.append(
            {
                "query_id": qid,
                "domain_group": rec["domain_group"],
                "reasoning_type": rec["reasoning_type"],
                "as_of_date": rec["as_of_date"],
                "question": rec["question"],
                "reference_answer": ref_ans,
                "gold_citations": json.dumps(rubric_cits, ensure_ascii=False),
                "zero_shot_answer": ans,
                "prediction_sha256": rec.get("prediction_sha256", ""),
                "token_f1": round(f1, 4),
                "answer_relevance_manual_1_5": "",
                "faithfulness_manual_1_5": "",
                "hallucination_yes_no": "",
                "reviewer_notes": "",
            }
        )

    def _mean(vals: list[float]) -> float:
        return round(sum(vals) / len(vals), 4) if vals else 0.0

    rng = random.Random(BOOTSTRAP_SEED)
    ci_metrics = ("token_f1", "citation_precision", "citation_recall", "article_recall", "article_number_mention_recall")
    cis = {}
    for mk in ci_metrics:
        ci = _bootstrap_mean_confidence_interval([r[mk] for r in scored_rows], rng)
        cis[mk] = {
            "lower": round(float(ci["lower"]), 4) if ci["lower"] is not None else None,
            "upper": round(float(ci["upper"]), 4) if ci["upper"] is not None else None,
            "num_questions": ci["num_questions"],
        }

    # Breakdowns
    by_group: dict[str, dict[str, Any]] = {}
    grp_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    rt_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in scored_rows:
        grp_map[r["domain_group"]].append(r)
        rt_map[r["reasoning_type"]].append(r)
    for g, rows in sorted(grp_map.items()):
        by_group[g] = {
            "n": len(rows),
            "token_f1": _mean([r["token_f1"] for r in rows]),
            "citation_recall": _mean([r["citation_recall"] for r in rows]),
            "citation_precision": _mean([r["citation_precision"] for r in rows]),
            "article_recall": _mean([r["article_recall"] for r in rows]),
            "article_number_mention_recall": _mean([r["article_number_mention_recall"] for r in rows]),
        }
    by_reason: dict[str, dict[str, Any]] = {}
    for rt, rows in sorted(rt_map.items()):
        by_reason[rt] = {
            "n": len(rows),
            "token_f1": _mean([r["token_f1"] for r in rows]),
            "citation_recall": _mean([r["citation_recall"] for r in rows]),
            "citation_precision": _mean([r["citation_precision"] for r in rows]),
            "article_recall": _mean([r["article_recall"] for r in rows]),
            "article_number_mention_recall": _mean([r["article_number_mention_recall"] for r in rows]),
        }

    lats = [float(r["latency_ms"]) for r in scored_rows if r.get("latency_ms") is not None]
    in_toks = [int(r["input_tokens"]) for r in scored_rows if r.get("input_tokens") is not None]
    out_toks = [int(r["output_tokens"]) for r in scored_rows if r.get("output_tokens") is not None]

    rb_matched = [r for r in scored_rows if r["run_b_citation_recall"] is not None]
    run_b_comparison = None
    if rb_matched:
        run_b_comparison = {
            "num_questions": len(rb_matched),
            "run_b_source": str(args.run_b_results.relative_to(REPO).as_posix()),
            "zero_shot_citation_recall": _mean([r["citation_recall"] for r in rb_matched]),
            "zero_shot_citation_precision": _mean([r["citation_precision"] for r in rb_matched]),
            "zero_shot_article_recall": _mean([r["article_recall"] for r in rb_matched]),
            "run_b_citation_recall": _mean([float(r["run_b_citation_recall"]) for r in rb_matched]),
            "run_b_citation_precision": _mean([float(r["run_b_citation_precision"]) for r in rb_matched]),
            "run_b_article_recall": _mean([float(r["run_b_article_recall"]) for r in rb_matched]),
            "run_b_gate_pass": sum(r["run_b_grounding_status"] == "PASS" for r in rb_matched),
        }

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "started_at_utc": started_at,
        "git_sha": _git_sha(),
        "split": "dev_v2_positive_stratified",
        "sampling_pool": str(args.ids_file.relative_to(REPO).as_posix()),
        "sampling_seed": args.seed,
        "num_questions": len(scored_rows),
        "succeeded": sum(r.get("answer") is not None for r in ordered_results),
        "failed": sum(r.get("answer") is None for r in ordered_results),
        "model": cfg.model,
        "model_digest": gateway.model_digest,
        "ollama_version": gateway.ollama_version,
        "prompt_version": PROMPT_A_VERSION,
        "temperature": cfg.temperature,
        "num_predict": cfg.num_predict,
        "num_ctx": cfg.num_ctx,
        "alias_map_path": str(args.alias_map.relative_to(REPO).as_posix()),
        "alias_map_sha256": _sha256_file(args.alias_map),
        "dev_pos_sha256": _sha256_file(args.dev_pos),
        "results_path": str(results_path.resolve().relative_to(REPO).as_posix()),
        "results_sha256": _sha256_file(results_path),
        "query_ids": [r["query_id"] for r in scored_rows],
        "domain_group_counts": dict(Counter(r["domain_group"] for r in scored_rows)),
        "reasoning_type_counts": dict(Counter(r["reasoning_type"] for r in scored_rows)),
        "average": {
            "exact_match": _mean([r["exact_match"] for r in scored_rows]),
            "token_f1": _mean([r["token_f1"] for r in scored_rows]),
            "citation_precision": _mean([r["citation_precision"] for r in scored_rows]),
            "citation_recall": _mean([r["citation_recall"] for r in scored_rows]),
            "article_recall": _mean([r["article_recall"] for r in scored_rows]),
            "article_number_mention_recall": _mean([r["article_number_mention_recall"] for r in scored_rows]),
        },
        "ci95": cis,
        "citation_totals": {
            "generated_citations": total_gen_cits,
            "correct_citations": total_correct_cits,
        },
        "quality_diagnostics": {
            "non_vietnamese_cjk_responses": sum(r["cjk_chars"] > 0 for r in scored_rows),
            "total_cjk_chars": sum(r["cjk_chars"] for r in scored_rows),
            "truncated_count": sum(r["truncated"] for r in scored_rows),
            "truncation_rate": round(sum(r["truncated"] for r in scored_rows) / len(scored_rows), 4),
            "mean_input_tokens": round(sum(in_toks) / len(in_toks), 1) if in_toks else 0.0,
            "mean_output_tokens": round(sum(out_toks) / len(out_toks), 1) if out_toks else 0.0,
            "latency_ms_p50": _percentile(lats, 50),
            "latency_ms_p95": _percentile(lats, 95),
            "latency_ms_mean": round(sum(lats) / len(lats), 2) if lats else 0.0,
        },
        "by_domain_group": by_group,
        "by_reasoning_type": by_reason,
        "run_b_paired_comparison": run_b_comparison,
        "manual_rubric_status": "not_scored_yet",
    }

    summary_path = args.out_dir / f"zero_shot_dev_v2_{len(selected)}_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    scored_path = args.out_dir / f"zero_shot_dev_v2_{len(selected)}_scored.json"
    scored_path.write_text(json.dumps(scored_rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    rubric_csv = args.out_dir / f"zero_shot_dev_v2_{len(selected)}_rubric_template.csv"
    with rubric_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rubric_rows[0].keys()))
        writer.writeheader()
        writer.writerows(rubric_rows)

    print(f"Done! Wrote {summary_path}, {scored_path}, and {rubric_csv}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
