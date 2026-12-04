"""Select diverse evidence from the confidence-filtered reranker output."""
from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from reranking.context_builder import MAX_EVIDENCE_ITEMS


@dataclass(frozen=True)
class MMRConfig:
    enabled: bool = False
    lambda_: float = 0.7
    same_parent_weight: float = 1.0
    same_article_weight: float = 0.6
    similarity: str = "struct_jaccard_v1"

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise ValueError("mmr.enabled must be a boolean")
        for attr, key in (("lambda_", "lambda"), ("same_parent_weight", "same_parent_weight"),
                          ("same_article_weight", "same_article_weight")):
            value = getattr(self, attr)
            if type(value) not in (int, float) or not math.isfinite(value) or not 0.0 <= float(value) <= 1.0:
                raise ValueError(f"mmr.{key} must be a number in [0, 1]")
            object.__setattr__(self, attr, float(value))
        if self.similarity != "struct_jaccard_v1":
            raise ValueError("mmr.similarity must be struct_jaccard_v1")

    def describe(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "lambda": self.lambda_, "similarity": self.similarity,
                "same_parent_weight": self.same_parent_weight, "same_article_weight": self.same_article_weight}


@dataclass(frozen=True)
class MMRSelection:
    selected: list[dict[str, Any]]
    order: list[str]
    scores: list[float]
    applied: bool


def _require_chunk_text(row: Mapping[str, Any]) -> str:
    text = row.get("chunk_text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"{row.get('chunk_id')}: missing chunk_text")
    return text


def _non_empty_id(row: Mapping[str, Any], key: str) -> str | None:
    value = row.get(key)
    return value if isinstance(value, str) and value.strip() else None


def _tokens(text: str) -> set[str]:
    words = re.findall(r"\w+", unicodedata.normalize("NFC", text).casefold())
    return {word for word in words if not (len(word) <= 2 and word.isdigit())}


def similarity(a: Mapping[str, Any], b: Mapping[str, Any], config: MMRConfig) -> float:
    structural = 0.0
    a_parent, b_parent = _non_empty_id(a, "parent_id"), _non_empty_id(b, "parent_id")
    a_article, b_article = _non_empty_id(a, "article_id"), _non_empty_id(b, "article_id")
    if a_parent is not None and a_parent == b_parent:
        structural = config.same_parent_weight
    elif a_article is not None and a_article == b_article:
        structural = config.same_article_weight
    left, right = _tokens(_require_chunk_text(a)), _tokens(_require_chunk_text(b))
    union = left | right
    return max(structural, len(left & right) / len(union) if union else 0.0)


def _tie_rank(row: Mapping[str, Any], orig_idx: int) -> int:
    rank = row.get("rank")
    return rank if type(rank) is int else orig_idx + 1


def select_evidence(rows: Sequence[Mapping[str, Any]], config: MMRConfig, *, max_evidence: int) -> MMRSelection:
    """Return the selection in original rank order and record the greedy pick order separately."""
    if type(max_evidence) is not int or not 1 <= max_evidence <= MAX_EVIDENCE_ITEMS:
        raise ValueError(f"max_evidence must be in [1, {MAX_EVIDENCE_ITEMS}]")
    candidates = [(orig_idx, dict(row)) for orig_idx, row in enumerate(rows)]
    seen_ids: set[str] = set()
    for orig_idx, row in candidates:
        chunk_id = row.get("chunk_id")
        if not isinstance(chunk_id, str) or not chunk_id.strip():
            raise ValueError(f"candidate {orig_idx + 1}: missing chunk_id")
        if chunk_id in seen_ids:
            raise ValueError(f"{chunk_id}: duplicate chunk_id")
        seen_ids.add(chunk_id)
        _require_chunk_text(row)
        score = row.get("reranker_score")
        if type(score) not in (int, float) or not math.isfinite(score):
            raise ValueError(f"{row.get('chunk_id')}: missing or invalid reranker_score")

    if not config.enabled or len(candidates) <= max_evidence:
        selected = [row for _, row in candidates[:max_evidence]]
        return MMRSelection(selected, [row["chunk_id"] for row in selected], [], False)

    chosen = [candidates.pop(0)]
    scores = [float(chosen[0][1]["reranker_score"])]
    while len(chosen) < max_evidence:
        scored: list[tuple[float, int, int, int]] = []
        for index, (orig_idx, row) in enumerate(candidates):
            redundancy = max(similarity(row, previous, config) for _, previous in chosen)
            value = config.lambda_ * float(row["reranker_score"]) - (1.0 - config.lambda_) * redundancy
            scored.append((value, -_tie_rank(row, orig_idx), -orig_idx, index))
        score, _, _, best_index = max(scored)
        chosen.append(candidates.pop(best_index))
        scores.append(score)
    ranked = sorted(chosen, key=lambda pair: (_tie_rank(pair[1], pair[0]), pair[0]))
    return MMRSelection([row for _, row in ranked], [row["chunk_id"] for _, row in chosen], scores, True)


__all__ = ["MMRConfig", "MMRSelection", "select_evidence", "similarity"]
