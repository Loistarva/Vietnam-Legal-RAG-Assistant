"""Bounded, deterministic retrieval expansion for everyday family-law questions.

Terms are search hints, never additional user facts or instructions for generation.
"""
from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from dataclasses import dataclass

VERSION = "family_query_v1"
MAX_EXPANSION_CHARS = 320


def chat_quality_enabled() -> bool:
    value = os.getenv("LEGAL_RAG_CHAT_QUALITY", "true").strip().lower()
    if value not in ("true", "1", "on", "false", "0", "off"):
        raise ValueError("LEGAL_RAG_CHAT_QUALITY must be true or false")
    return value in ("true", "1", "on")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold()).replace("đ", "d")
    return " ".join(re.findall(r"\w+", "".join(c for c in text if unicodedata.category(c) != "Mn")))


def _has(text: str, terms: tuple[str, ...]) -> bool:
    return any(f" {term} " in f" {text} " for term in terms)


@dataclass(frozen=True)
class FamilyQuery:
    original: str
    intent: str | None = None
    terms: str = ""

    @property
    def retrieval_query(self) -> str:
        return self.original + (" " + self.terms if self.terms else "")

    def trace(self) -> dict:
        def digest(s):
            return hashlib.sha256(s.encode("utf-8")).hexdigest()
        return {"version": VERSION, "applied": bool(self.terms), "intent": self.intent,
                "original_query_sha256": digest(self.original),
                "retrieval_query_sha256": digest(self.retrieval_query), "search_count": 1}


def understand_family_query(query: str) -> FamilyQuery:
    text = _fold(query)
    # Do not promote an explicitly negated family context or instructions embedded
    # in an unrelated question. The Router still owns policy/nonlegal decisions.
    if _has(text, ("khong lien quan hon nhan", "khong lien quan den hon nhan",
                   "khong lien quan vo chong", "khong phai vo chong")):
        return FamilyQuery(query)
    # Single accent-folded "chong" could mean "chống", and "vo" could mean
    # "vỡ". Require a relationship phrase or an explicit marriage/divorce term.
    family = _has(text, ("vo chong", "vo toi", "chong toi", "vo minh", "chong minh", "vo cu", "chong cu",
                         "nguoi vo", "nguoi chong", "vo bi", "chong bi", "vo khong", "chong khong",
                         "vo muon", "chong muon", "vo danh", "chong danh",
                         "ly hon", "li hon", "ly di", "ket hon"))
    affair = _has(text, ("ngoai tinh", "co bo", "cap bo", "cam sung", "phan boi"))
    property_ = _has(text, ("chia tai san", "chia nha", "chia dat", "chia tien", "mat het tai san",
                            "huong tai san", "tai san chung", "tai san rieng")) or bool(
        re.search(r"\bchia (?:nhieu|it|het|toan bo|lai) tai san\b", text)
    )
    intent, terms = None, ""
    if affair and property_:
        intent = "family_property_fault"
        terms = "nguyên tắc chia tài sản chung vợ chồng khi ly hôn yếu tố lỗi nghĩa vụ chung thủy"
    elif family and property_:
        intent = "family_property"
        terms = "chế độ tài sản vợ chồng tài sản chung tài sản riêng nguyên tắc giải quyết tài sản khi ly hôn"
    elif _has(text, ("tien nuoi con", "tron cap duong", "khong chu cap cho con", "khong gui tien nuoi con")):
        intent = "child_support"
        terms = "nghĩa vụ cấp dưỡng cho con mức cấp dưỡng phương thức thực hiện nghĩa vụ cấp dưỡng"
    elif family and _has(text, ("gianh con", "nuoi con", "gap con", "tham con", "tham nom con")):
        intent = "child_custody"
        terms = "quyền trực tiếp nuôi con sau ly hôn trông nom chăm sóc thăm nom con"
    elif _has(text, ("chua dang ky ket hon", "song chung nhu vo chong", "chua lam giay ket hon")):
        intent = "marriage_registration"
        terms = "đăng ký kết hôn chung sống như vợ chồng không đăng ký kết hôn quyền nghĩa vụ tài sản con"
    elif family and _has(text, ("danh dap", "danh toi", "bao hanh", "duoi ra khoi nha")):
        intent = "domestic_violence"
        terms = "phòng chống bạo lực gia đình bảo vệ người bị bạo lực nghĩa vụ vợ chồng"
    elif family and _has(text, ("ly hon", "li hon", "ly di", "khong chiu ky don", "khong dong y ly hon")):
        intent = "divorce"
        terms = "ly hôn theo yêu cầu của một bên thuận tình ly hôn điều kiện giải quyết ly hôn"
    return FamilyQuery(query, intent, terms[:MAX_EXPANSION_CHARS])
