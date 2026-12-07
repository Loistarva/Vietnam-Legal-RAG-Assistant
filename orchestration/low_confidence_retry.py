"""Second retrieval attempt after a Confidence Filter refusal (``LOW_CONFIDENCE``), no extra LLM call.

Two rules, applied in this order to the question the user typed:

1. Clause drop (mixed questions): split on "và / còn / đồng thời / ngoài ra" and on , ; ? . and keep the
   clauses the router classifies as in scope (``LEGAL_HNGD``). Clauses without a legal signal (a person,
   a sports or general-knowledge question) are dropped. A clause in an excluded legal field stops the
   retry: that question stays refused as before (D-21 rule 3).
2. Legal-term expansion (colloquial inheritance questions): a question about a will, or about a family
   member who died and left property, that never names "thừa kế" / "di sản" gets the statutory terms
   appended for retrieval only. OFF by default (``expand_terms=False``): on 07/12/2026 retrieval then found
   BLDS art. 644, but Qwen 2.5 7B computed the two-thirds share wrongly and the Gate (citation checks only)
   passed it, so a safe refusal became a wrong answer. Turn it on only with a reasoning check.

The retried question is only used when the second attempt passes the Confidence Filter; otherwise the
first refusal stands. The Grounding Gate still checks every answer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from agent.router.rule_router import strip_vietnamese_diacritics

RETRY_VERSION = "low_confidence_retry_v1"

# A connector between two requests, or punctuation that ends a clause.
_CLAUSE_BREAK = re.compile(
    r"(\s+(?:và|còn|đồng thời|ngoài ra|với lại)\s+|\s*[,;?]\s*|\.\s+)",
    re.IGNORECASE,
)
_IN_SCOPE_ROUTES = frozenset({"LEGAL_HNGD"})
# Only a clause the router positively identifies as General Chat is dropped ("Sơn Tùng là ai",
# "tổng thống Mỹ là ai"). An uncertain clause stays: in a narrative question it is context
# ("Gia đình có 2 con nam") or the question itself ("tỉ lệ chia của từng người là bao nhiêu").
_DROP_ROUTES = frozenset({"NON_LEGAL"})
_CONTEXT_ROUTES = frozenset({"LEGAL_SCOPE_UNCERTAIN"})
_LEADING_CONNECTOR = re.compile(r"^(?:và|còn|đồng thời|ngoài ra|với lại)\s+", re.IGNORECASE)
_MIN_DROPPED_WORDS = 2

_INHERITANCE_NAMED = re.compile(r"\b(?:thua ke|di san)\b")
_WILL = re.compile(r"\bdi chuc\b")
_FAMILY_DEATH = re.compile(
    r"\b(?:bo|cha|me|chong|vo|ong|ba|con|anh|chi|em)\b(?:\s+\w+){0,2}?\s+(?:da\s+)?(?:mat|chet|qua doi|tu tran)\b"
)
_PROPERTY = re.compile(r"\b(?:tai san|de lai|nha|dat|tien|chia|huong|phan)\b")
WILL_TERMS = ("Thừa kế theo di chúc; người thừa kế không phụ thuộc vào nội dung của di chúc; "
              "hàng thừa kế thứ nhất")
INTESTATE_TERMS = "Thừa kế theo pháp luật; hàng thừa kế thứ nhất; chia di sản thừa kế"


@dataclass(frozen=True)
class RetryPlan:
    answer_query: str  # what the prompt and the Gate see
    retrieval_query: str  # what BM25, Dense and the reranker see
    kinds: tuple[str, ...]
    dropped_clauses: tuple[str, ...] = field(default_factory=tuple)

    def trace(self) -> dict[str, Any]:
        """Counts only: no question text in logs."""
        return {"version": RETRY_VERSION, "kinds": list(self.kinds),
                "dropped_clause_count": len(self.dropped_clauses)}


def _fold(text: str) -> str:
    return strip_vietnamese_diacritics(text).lower()


def expansion_terms(query: str) -> str | None:
    """Statutory terms for a colloquial inheritance question, or None."""
    folded = _fold(query)
    if _INHERITANCE_NAMED.search(folded):
        return None
    if _WILL.search(folded):
        return WILL_TERMS
    if _FAMILY_DEATH.search(folded) and _PROPERTY.search(folded):
        return INTESTATE_TERMS
    return None


def drop_clauses(query: str, router: Any, *, query_id: str, as_of_date: str) -> tuple[str, tuple[str, ...]] | None:
    """``(kept question, dropped clauses)`` when at least one clause is in scope and one has no legal
    signal; None otherwise (single clause, nothing to drop, or a clause in an excluded field)."""
    parts = _CLAUSE_BREAK.split(query)
    clauses = parts[0::2]
    separators = parts[1::2] + [""]
    if len([c for c in clauses if c.strip()]) < 2:
        return None
    keep: list[bool] = []
    in_scope = False
    for clause in clauses:
        text = _LEADING_CONNECTOR.sub("", clause.strip())
        if not text:
            keep.append(False)
            continue
        decision = router.route(query=text, query_id=query_id, as_of_date=as_of_date)
        route = getattr(decision, "router_route", None) or getattr(decision, "route", None)
        if route in _IN_SCOPE_ROUTES:
            in_scope = True
            keep.append(True)
        elif route in _CONTEXT_ROUTES:
            keep.append(True)
        elif route in _DROP_ROUTES:
            keep.append(False)
        else:  # excluded field, mixed-scope refusal or anything unexpected: no retry
            return None
    dropped = tuple(_LEADING_CONNECTOR.sub("", c.strip()) for c, k in zip(clauses, keep) if not k and c.strip())
    if not in_scope or not dropped:
        return None
    if any(len(c.split()) < _MIN_DROPPED_WORDS for c in dropped):
        return None
    pieces: list[str] = []
    for clause, separator, kept in zip(clauses, separators, keep):
        if kept:
            if pieces and not pieces[-1].endswith(tuple(",;?. ")):
                pieces.append(" ")
            pieces.append(clause.strip())
            if separator.strip() in (",", ";", "?", "."):
                pieces.append(separator.strip())
    kept_query = re.sub(r"\s+", " ", "".join(pieces)).strip(" ,;")
    kept_query = re.sub(r"\s+(?:và|còn|đồng thời|ngoài ra|với lại)$", "", kept_query, flags=re.IGNORECASE)
    return (kept_query, dropped) if kept_query else None


def plan_retry(query: str, router: Any, *, query_id: str, as_of_date: str,
               expand_terms: bool = False) -> RetryPlan | None:
    kinds: list[str] = []
    answer_query, dropped = query, ()
    split = drop_clauses(query, router, query_id=query_id, as_of_date=as_of_date)
    if split is not None:
        answer_query, dropped = split
        kinds.append("clause_drop")
    retrieval_query = answer_query
    terms = expansion_terms(answer_query) if expand_terms else None
    if terms:
        retrieval_query = f"{answer_query.rstrip(' .?')}. {terms}"
        kinds.append("term_expansion")
    if not kinds:
        return None
    return RetryPlan(answer_query=answer_query, retrieval_query=retrieval_query, kinds=tuple(kinds),
                     dropped_clauses=dropped)


def clause_drop_note(answered: str, dropped_clauses: tuple[str, ...]) -> str:
    dropped = "; ".join(f"“{clause}”" for clause in dropped_clauses)
    return (f"Lưu ý: mình chỉ trả lời phần “{answered}”; phần {dropped} nằm ngoài phạm vi pháp luật "
            "hệ thống hỗ trợ nên không được trả lời.")


def partial_answer_note(plan: RetryPlan) -> str:
    return clause_drop_note(plan.answer_query, plan.dropped_clauses)


__all__ = ["INTESTATE_TERMS", "RETRY_VERSION", "RetryPlan", "WILL_TERMS", "clause_drop_note", "drop_clauses",
           "expansion_terms", "partial_answer_note", "plan_retry"]
