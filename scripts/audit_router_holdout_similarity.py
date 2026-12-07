"""Screen a frozen Router holdout for exact and near duplicates without running the Router."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

import yaml

from validate_router_holdout import DEFAULT_COMPARISON_PATHS, ROOT, validate_holdout

from agent.router.rule_router import strip_vietnamese_diacritics

HOLDOUT = ROOT / "evaluation/router_holdout/router_holdout_week10_v6.jsonl"
RULES = ROOT / "agent/router/rule_router.py"
# Router v6 rules and regression data added for the D-21 holdout (SRS 2.4.0 FR1.8-AC1). Test v2 is
# never read (D-12, D-22).
D21_COMPARISON_PATHS = (
    ROOT / "evaluation/router_holdout/router_holdout_week10_v6.jsonl",
    ROOT / "data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl",
    ROOT / "data/staging/benchmark_v2_20261201/drafts/dev_negative.jsonl",
    ROOT / "test/agent/test_router_v6_scope.py",
)
SCOPE_TERMS = ROOT / "configs/legal_scope.yaml"
EDIT_THRESHOLD = 0.82
BIGRAM_THRESHOLD = 0.65


def normalize(text):
    return " ".join(re.findall(r"[^\W_]+", strip_vietnamese_diacritics(text.casefold())))


def references(path):
    content = path.read_text(encoding="utf-8-sig")
    if path.suffix == ".yaml":
        data = yaml.safe_load(content)
        for section in ("in_scope_groups", "excluded_fields"):
            for entry in data[section]:
                for term in entry["terms"]:
                    yield f"{entry['id']} term", term
        return
    if path.suffix == ".py":
        for node in ast.walk(ast.parse(content)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield f"line {node.lineno}", node.value
        return
    rows = (json.loads(line) for line in content.splitlines() if line.strip()) if path.suffix == ".jsonl" else json.loads(content)
    for index, row in enumerate(rows, 1):
        query = row.get("query", row.get("question"))
        if isinstance(query, str):
            yield str(row.get("id") or row.get("query_id") or f"record {index}"), query


def bigrams(text):
    tokens = text.split()
    return set(zip(tokens, tokens[1:]))


def sha256_lf(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--holdout", type=Path, default=HOLDOUT)
    holdout = parser.parse_args().holdout
    holdout = holdout if holdout.is_absolute() else ROOT / holdout
    exact_sources = tuple(
        path for path in (*DEFAULT_COMPARISON_PATHS, *D21_COMPARISON_PATHS, RULES)
        if path.resolve() != holdout.resolve()
    )
    result = validate_holdout(holdout, exact_sources)
    print(f"Holdout: {holdout.relative_to(ROOT).as_posix()}, {len(result['rows'])} cases, "
          f"SHA-256 LF {sha256_lf(holdout)}")
    print(f"Router source SHA-256 LF: {sha256_lf(RULES)}; scope SHA-256 LF: {sha256_lf(SCOPE_TERMS)}")
    print(f"Exact matches: {len(result['comparison_matches'])}; validation errors: {len(result['errors'])}")
    print(f"Review thresholds: character similarity >= {EDIT_THRESHOLD} or token-bigram Jaccard >= {BIGRAM_THRESHOLD}")
    if result["errors"]:
        return 1
    for path in (*exact_sources, SCOPE_TERMS):
        entries = [(ref, normalize(text)) for ref, text in references(path)]
        entries = [(ref, text, bigrams(text)) for ref, text in entries if text]
        relative = path.relative_to(ROOT).as_posix()
        print(f"\n{relative}: {len(entries)} references, SHA-256 LF {sha256_lf(path)}")
        for row in result["rows"]:
            query = normalize(row["query"])
            query_bigrams = bigrams(query)
            for reference, text, text_bigrams in entries:
                union = query_bigrams | text_bigrams
                jaccard = len(query_bigrams & text_bigrams) / len(union) if union else 0
                matcher = SequenceMatcher(None, query, text, autojunk=False)
                if jaccard < BIGRAM_THRESHOLD and matcher.real_quick_ratio() < EDIT_THRESHOLD:
                    continue
                similarity = matcher.ratio()
                if similarity >= EDIT_THRESHOLD or jaccard >= BIGRAM_THRESHOLD:
                    print(f"  {row['id']} | {reference} | {similarity:.3f} | {jaccard:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
