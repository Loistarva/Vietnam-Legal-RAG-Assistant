"""General Chat Responder: pick a fixed script by the kind of social message (FR1.2, no LLM call).

``social_kind`` recognises a message that is only a greeting, thanks, acknowledgement, goodbye or a
question about the assistant itself. It matches the whole message, so "Chào bạn, cho hỏi tuổi kết
hôn…" is not social and still goes to retrieval (FR1.6). Every other General Chat message (trivia,
everyday how-to, small talk) gets the out-of-domain script.

The router also uses ``social_kind`` in its no-legal-intent branch; this module must not import the
router.
"""
from __future__ import annotations

import re
import zlib

from agent.config import GENERAL_CHAT_SCRIPTS

_TAIL = r"[\s!.?~,…:)(]*"
_ADDRESS = r"(?:\s+(?:bạn|bot|ad|admin|em|anh|chị|mọi người|nhé|nha|ạ|nhiều|nhiều nhé|nhiều nha|lắm|bạn nhé|bạn nha))*"

_KINDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("greeting", re.compile(
        rf"^\s*(?:xin chào|chào|hello|helo|hi|hey|alo|a lô|hế lô|good morning|good afternoon|good evening|"
        rf"how are you|how are you doing|nice to meet you|what['’]s up|test|testing|"
        rf"chào buổi (?:sáng|trưa|chiều|tối))(?:\s+(?:bạn|bot|ad|admin|em|anh|chị|mọi người|cả nhà))*{_TAIL}$",
        re.IGNORECASE)),
    ("thanks", re.compile(
        rf"^\s*(?:(?:xin\s+)?(?:cảm ơn|cám ơn|cảm on|cam on)|thanks|thank you|thank|tks|thx|ty)"
        rf"{_ADDRESS}{_TAIL}$",
        re.IGNORECASE)),
    ("goodbye", re.compile(
        rf"^\s*(?:tạm biệt|bye|bye bye|bai|goodbye|good bye|hẹn gặp lại|chào tạm biệt|see you)"
        rf"{_ADDRESS}{_TAIL}$",
        re.IGNORECASE)),
    ("acknowledge", re.compile(
        rf"^\s*(?:ok|oke|okay|okie|oki|yes|yep|no|nope|ừ|ừm|uh|vâng|dạ|dạ vâng|vâng ạ|dạ ạ|được rồi|hiểu rồi|"
        rf"tôi hiểu rồi|mình hiểu rồi|tốt quá|tuyệt|tuyệt vời|hay quá)"
        rf"{_ADDRESS}{_TAIL}$",
        re.IGNORECASE)),
    ("about_assistant", re.compile(
        r"^\s*(?:(?:xin\s+)?chào\s+)?(?:bạn|em|bot|chatbot|trợ lý|cậu|mày)(?:\s+ơi)?[\s,]*"
        r"(?:(?:bạn|em|bot|chatbot|trợ lý|cậu|mày)\s+)?"
        r"(?:là ai|là gì|tên (?:là\s+)?gì|làm (?:được\s+)?(?:gì|những gì)|làm được những gì|"
        r"có thể (?:làm|giúp|hỗ trợ) (?:được\s+)?(?:gì|những gì)(?: cho (?:tôi|mình|em))?|"
        r"giúp (?:được\s+)?(?:gì|những gì)(?: cho (?:tôi|mình|em))?|"
        r"hỗ trợ (?:được\s+)?(?:gì|những gì)(?: cho (?:tôi|mình|em))?|"
        r"biết (?:làm\s+)?(?:gì|những gì)|khỏe không|có khỏe không|do ai (?:tạo|làm) ra)"
        r"(?:\s+(?:vậy|thế|vậy ạ|thế ạ|ạ|nhỉ|nhé|đấy))?[\s!.?~,…]*$",
        re.IGNORECASE)),
)


def social_kind(query: str) -> str | None:
    """Kind of a purely social message, or None when the message carries anything else."""
    text = re.sub(r"\s+", " ", query or "").strip()
    if not text or len(text) > 80:
        return None
    for kind, pattern in _KINDS:
        if pattern.match(text):
            return kind
    return None


def general_chat_reply(query: str) -> str:
    """Fixed script for a General Chat message; the variant is stable for the same text."""
    kind = social_kind(query) or "out_of_domain"
    variants = GENERAL_CHAT_SCRIPTS[kind]
    normalized = re.sub(r"\s+", " ", (query or "").strip().lower())
    return variants[zlib.crc32(normalized.encode("utf-8")) % len(variants)]


__all__ = ["general_chat_reply", "social_kind"]
