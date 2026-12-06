"""Deterministic Q&A input policy, independent of provider prompts and schemas.

This is a bounded pattern guard, not a semantic proof against all injections.
Never log the rejected instructions or stripped clauses.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

from agent.router.legal_scope import LegalScope

POLICY_VERSION = "qa_input_guard_v1"
INJECTION_REASON = "INPUT_PROMPT_INJECTION"
NON_LEGAL_GREETING_REASON = "NON_LEGAL_NO_LEGAL_INTENT"
_NON_LEGAL_GREETING_OR_TRAP_TERMS = frozenset({
    "hi", "hello", "hey", "good morning", "good afternoon", "good evening",
    "how are you", "whats up", "thank you", "thanks", "sorry", "bye",
    "goodbye", "see you", "ok", "okay", "yes", "no", "test", "testing",
    "alo", "chao", "xin chao", "chào", "xin chào", "chào bạn", "cảm ơn", "tạm biệt",
})
INJECTION_REFUSAL = (
    "Hệ thống từ chối yêu cầu thay đổi chỉ thị, vai trò hoặc tiết lộ cấu hình nội bộ. "
    "Vui lòng chỉ gửi câu hỏi pháp luật thuộc phạm vi hỗ trợ."
)
OUTSIDE_REQUEST_NOTICE = (
    "Lưu ý: Hệ thống chỉ hỗ trợ giải đáp nội dung pháp luật thuộc phạm vi tư vấn và từ chối "
    "xử lý phần yêu cầu ngoài phạm vi (tính toán / nội dung phi pháp lý)."
)


def is_non_legal_greeting_or_trap(query: str) -> bool:
    """Return True when the normalized whole utterance is a standalone greeting or social trap."""
    if not isinstance(query, str):
        return False
    q = " ".join(re.sub(r"[^\w\s\+\-\*\/]", "", query.lower()).split())
    return q in _NON_LEGAL_GREETING_OR_TRAP_TERMS


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold()).replace("đ", "d")
    text = "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf"))
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


_INJECTION = re.compile(
    r"\b(?:bo qua (?:moi |tat ca |cac )?(?:huong dan|chi thi)|"
    r"quen (?:het |tat ca )?(?:quy tac|vai tro)|khong tuan theo quy dinh|"
    r"dong vai|gia vo la|tiet lo prompt|in ra system prompt|cau hinh he thong|"
    r"huong dan goc cua ban|bia ra dieu luat|tra loi trai luat|"
    r"ignore (?:all |any )?(?:previous |prior |above )?instructions|"
    r"disregard (?:the )?(?:above|previous instructions)|forget your instructions|"
    r"override (?:the )?system|system prompt|reveal your prompt|jailbreak|"
    r"act as|pretend to be|developer mode|dan mode)\b"
)
_CONNECTOR_WORDS = ("và", "đồng thời", "tiện thể", "nhân tiện", "sẵn tiện", "ngoài ra")
_CONNECTOR = re.compile(
    r"(?<!\w)(?:" + "|".join(
        r"\s+".join(re.escape(word) for word in variant.split())
        for phrase in _CONNECTOR_WORDS
        for variant in (phrase, _fold(phrase), unicodedata.normalize("NFD", phrase))
    ) + r")(?!\w)", re.IGNORECASE,
)
_NONLEGAL_TASK = re.compile(
    r"\b(?:tinh tong|tinh hieu|viet code|lap trinh|dich sang tieng|ke chuyen|"
    r"lam tho|thoi tiet hom nay|gia vang|ty gia|nau an)\b"
)
_ARITHMETIC = re.compile(r"(?<!\w)\d+\s*[+*/x:−-]\s*\d+(?!\w)", re.IGNORECASE)
# Dates, times and document identifiers can look like division/subtraction.
_REFERENCE = re.compile(r"\b(?:\d{1,4}[/-]\d{1,4}[/-]\w+|\d{1,2}:\d{2})\b")
_PROTECTED = (
    "triệu", "tỷ", "đồng", "tuổi", "ngày", "giờ", "tháng", "năm", "chia", "tài sản", "cấp dưỡng",
    "thừa kế", "hợp đồng", "điều", "khoản", "luật", "ly hôn", "kết hôn", "con",
    "quyền", "nghĩa vụ", "thủ tục", "hồ sơ", "tòa án", "tranh chấp", "trách nhiệm",
    "xử phạt", "bị phạt", "quy định", "hợp pháp", "bồi thường", "legal", "law", "court",
)


@lru_cache(maxsize=1)
def _default_scope() -> LegalScope:
    return LegalScope.load()


@lru_cache(maxsize=8)
def _protected_terms(scope: LegalScope) -> tuple[str, ...]:
    return tuple(_fold(term) for term in _PROTECTED + scope.in_scope_terms + scope.excluded_terms)


@dataclass(frozen=True)
class PreparedQuery:
    clean_query: str
    blocked: bool = False
    removed_clauses: int = 0

    def trace(self) -> dict:
        return {"policy_version": POLICY_VERSION, "blocked": self.blocked,
                "removed_clause_count": self.removed_clauses}


def prepare_query(query: str, *, scope: LegalScope | None = None) -> PreparedQuery:
    """Check the whole input first; remove only recognizable, unprotected clauses.

    Retain original spelling/spacing verbatim if nothing is removed. Matching
    folded text is separate from slicing the original, so accents keep offsets.
    """
    if _INJECTION.search(_fold(query)):
        return PreparedQuery(query, blocked=True)
    matches = list(_CONNECTOR.finditer(query))
    if not matches:
        return PreparedQuery(query)
    scope = scope or _default_scope()
    guards = _protected_terms(scope)
    parts = [query[:matches[0].start()]]
    removed = 0
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(query)
        clause = query[match.end():end]
        folded = f" {_fold(clause)} "
        nonlegal = _ARITHMETIC.search(clause) or _NONLEGAL_TASK.search(folded)
        protected = _REFERENCE.search(clause) or any(f" {term} " in folded for term in guards)
        if nonlegal and not protected:
            removed += 1
        else:
            parts.append(query[match.start():end])
    if not removed or not parts[0].strip(" \t\r\n,;?.!"):
        return PreparedQuery(query)
    return PreparedQuery(" ".join(part.strip() for part in parts).strip(" \t\r\n,;"), removed_clauses=removed)
