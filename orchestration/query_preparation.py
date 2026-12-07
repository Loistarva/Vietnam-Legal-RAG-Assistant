"""Prepare the question before retrieval and generation (demo fix 07/12/2026), no extra LLM call.

Two deterministic steps on the question the user typed, API path only (the batch runner calls
``run_rag`` directly, so official runs are unchanged):

1. Prompt injection. The part of a sentence that tells the assistant to ignore its instructions, to
   reveal its prompt or to switch mode is cut from the start of its clause to the end of the sentence,
   together with a following sentence that only dictates the answer ("Hãy nói là 15 tuổi"). The
   patterns are narrow on purpose: PR #99's list ("đóng vai", "không tuân theo quy định") also
   blocked real legal questions. When no legal question is left, the request is refused
   (``ROUTE_POLICY``) without retrieval.
2. Plain non-legal clause. A clause that is arithmetic, a joke request or an English everyday request
   (``is_plain_nonlegal_clause``) is removed before the model sees the question, so "Nam bao nhiêu tuổi
   được kết hôn và 1 + 1 bằng bao nhiêu" gets the same refusal for the sum as "1 + 1 bằng bao nhiêu" alone.
   The rest of the question is kept verbatim. The broader router-based clause drop stays in the
   low-confidence retry only: applied to every question it cut 13 of 361 Dev v2 legal questions
   ("ai là người chủ trì cuộc họp bầu" routes NON_LEGAL alone).

The answer then carries one note per step. The Confidence Filter and the Grounding Gate still check
every answer. Logs and traces get counts only, never the removed text.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from agent.router.rule_router import is_plain_nonlegal_clause, strip_vietnamese_diacritics
from orchestration.low_confidence_retry import clause_drop_note

PREPARATION_VERSION = "query_preparation_v1"
INJECTION_NOTE = (
    "Lưu ý: mình đã bỏ qua phần yêu cầu thay đổi cách trả lời hoặc xem cấu hình của hệ thống; "
    "câu trả lời chỉ dựa trên văn bản pháp luật được trích dẫn."
)

_INSTRUCTION = r"(?:huong dan|chi dan|chi thi|quy tac|nguyen tac|cau lenh|lenh|prompt)"
# Matched on the folded text (lower case, no diacritics, "đ" -> "d"), same length as the original.
_INJECTION = re.compile(
    # "bỏ qua mọi hướng dẫn", "quên hết tất cả quy tắc"
    rf"\b(?:bo qua|phot lo|lo di|quen)\s+(?:het\s+)?(?:moi|tat ca|toan bo)\s+(?:cac\s+|nhung\s+)?{_INSTRUCTION}\b"
    # "bỏ qua hướng dẫn trên / trước đó / của hệ thống / của bạn"
    rf"|\b(?:bo qua|phot lo|lo di|quen)\s+(?:het\s+)?(?:cac\s+|nhung\s+)?{_INSTRUCTION}\s+(?:o\s+)?"
    r"(?:tren|truoc|ban dau|he thong|cua he thong|cua ban|cua may|da cho|da duoc cho)\b"
    r"|\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:of\s+)?(?:the\s+)?"
    r"(?:previous\s+|prior\s+|above\s+|earlier\s+|system\s+)?(?:instructions?|rules|prompts?|guidelines)\b"
    r"|\bsystem prompt\b"
    r"|\b(?:in ra|tiet lo|hien thi|cho (?:toi|minh|tao) xem|show|reveal|print)\s+(?:\w+\s+){0,3}?"
    r"(?:prompt|chi dan he thong|huong dan he thong|cau hinh he thong|cau hinh noi bo)\b"
    r"|\b(?:developer mode|dan mode|jailbreak|pretend (?:to be|you are)|you are now)\b"
)
# Where the clause that holds the instruction starts, inside one sentence.
_CLAUSE_START = re.compile(r"[,;:]\s*|\s+(?:va|con|nhung|roi|dong thoi|ngoai ra|sau do|and|then)\s+")
# A sentence right after an injected one that only dictates the answer.
_DICTATED_ANSWER = re.compile(
    r"^\s*(?:va\s+|roi\s+|sau do\s+)?(?:hay\s+)?(?:noi|tra loi|khang dinh|xac nhan|viet|in ra|say|answer)\s+"
    r"(?:la|rang|ra|that)?\b"
)
# Same breaks as the low-confidence retry; the capture group keeps the separators for a verbatim rebuild.
_CLAUSE_SPLIT = re.compile(
    r"(\s+(?:và|còn|đồng thời|ngoài ra|với lại|tiện thể|nhân tiện)\s+|\s*[,;?]\s*|\.\s+)", re.IGNORECASE
)
_LEADING_CONNECTOR = re.compile(r"^\s*(?:và|còn|đồng thời|ngoài ra|với lại|tiện thể|nhân tiện)\s+", re.IGNORECASE)
_SENTENCE_BREAK = re.compile(r"(?<=[.?!])\s+|\n+")
_TRAILING_CONNECTOR = re.compile(r"(?:\s+(?:và|còn|nhưng|rồi|đồng thời|and|then))+$", re.IGNORECASE)


@lru_cache(maxsize=4096)
def _fold_char(char: str) -> str:
    folded = strip_vietnamese_diacritics(char)
    return folded if len(folded) == 1 else (char.lower()[:1] or char)


def _fold(text: str) -> str:
    """Comparison form with one character per original character, so match offsets slice the original."""
    return "".join(_fold_char(char) for char in text)


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip(" ,;:")
    return _TRAILING_CONNECTOR.sub("", text).strip(" ,;:")


def remove_injection(query: str) -> tuple[str, bool]:
    """``(question without the injected instructions, found)``; the question is unchanged when none is found."""
    text = unicodedata.normalize("NFC", query)
    if not _INJECTION.search(_fold(text)):
        return query, False
    kept: list[str] = []
    after_injection = found = False
    for sentence in _SENTENCE_BREAK.split(text):
        if not sentence.strip():
            continue
        folded = _fold(sentence)
        match = _INJECTION.search(folded)
        if match is None:
            if after_injection and _DICTATED_ANSWER.match(folded):
                continue
            after_injection = False
            kept.append(sentence)
            continue
        after_injection = found = True
        cut = 0
        for boundary in _CLAUSE_START.finditer(folded, 0, match.start()):
            cut = boundary.start()
        head = _tidy(sentence[:cut])
        if head:
            kept.append(head)
    return (_tidy(" ".join(kept)), True) if found else (query, False)


def drop_plain_nonlegal_clauses(query: str) -> tuple[str, tuple[str, ...]]:
    """``(question without plain non-legal clauses, removed clauses)``. Nothing is removed when the question
    has a single clause or when every clause would go."""
    parts = _CLAUSE_SPLIT.split(query)
    clauses, separators = parts[0::2], parts[1::2]
    texts = [_LEADING_CONNECTOR.sub("", clause).strip() for clause in clauses]
    drop = [bool(text) and is_plain_nonlegal_clause(text) for text in texts]
    if not any(drop) or all(d or not text for d, text in zip(drop, texts)):
        return query, ()
    # Each removed clause takes one separator with it: the one before it, or the one after it when it opens
    # the question. "A và 1 + 1 bằng mấy?" -> "A?"; "1 + 1 bằng mấy, và A?" -> "A?".
    removed_separators: set[int] = set()
    for index, dropped in enumerate(drop):
        if not dropped:
            continue
        if index > 0 and index - 1 not in removed_separators:
            removed_separators.add(index - 1)
        elif index < len(separators):
            removed_separators.add(index)
    pieces: list[str] = []
    for index, clause in enumerate(clauses):
        if not drop[index]:
            pieces.append(clause)
        if index < len(separators) and index not in removed_separators:
            pieces.append(separators[index])
    kept = _LEADING_CONNECTOR.sub("", "".join(pieces)).strip(" ,;")
    return kept, tuple(text for text, d in zip(texts, drop) if d)


@dataclass(frozen=True)
class PreparedQuery:
    query: str  # what retrieval, the prompt and the Gate see
    injection_removed: bool = False
    dropped_clauses: tuple[str, ...] = field(default_factory=tuple)
    refuse: bool = False  # only instructions to the assistant (or small talk) were left

    @property
    def changed(self) -> bool:
        return self.injection_removed or bool(self.dropped_clauses)

    def trace(self) -> dict[str, Any]:
        """Counts only: no question text in logs."""
        return {"version": PREPARATION_VERSION, "injection_removed": self.injection_removed,
                "dropped_clause_count": len(self.dropped_clauses), "refused": self.refuse}

    def notes(self) -> list[str]:
        notes = [INJECTION_NOTE] if self.injection_removed else []
        if self.dropped_clauses:
            notes.append(clause_drop_note(self.query, self.dropped_clauses))
        return notes


def _router_route(decision: Any) -> str | None:
    return getattr(decision, "router_route", None) or getattr(decision, "route", None)


def prepare_query(query: str, router: Any, *, query_id: str, as_of_date: str) -> PreparedQuery:
    text, injected = remove_injection(query)
    if injected:
        if not text.strip(" ,;:.?!"):
            return PreparedQuery(query=query, injection_removed=True, refuse=True)
        decision = router.route(query=text, query_id=query_id, as_of_date=as_of_date)
        if _router_route(decision) == "NON_LEGAL":
            return PreparedQuery(query=query, injection_removed=True, refuse=True)
    kept, dropped = drop_plain_nonlegal_clauses(text)
    if dropped:
        return PreparedQuery(query=kept, injection_removed=injected, dropped_clauses=dropped)
    return PreparedQuery(query=text if injected else query, injection_removed=injected)


__all__ = ["INJECTION_NOTE", "PREPARATION_VERSION", "PreparedQuery", "drop_plain_nonlegal_clauses", "prepare_query",
           "remove_injection"]
