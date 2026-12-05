"""Versioned interactive prompt; official templates and their hashes stay intact."""
import hashlib
from pathlib import Path

from generation.prompt_builder import (
    MISSING_FACTS_CONFIG, STANDARD_DISCLAIMER, format_evidence_item,
)

VERSION = "v1.4_family_quality"
PATH = Path(__file__).resolve().parent / "prompts/legal_rag_family_quality_v1.md"


def prompt_digest() -> str:
    return hashlib.sha256(PATH.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def build_family_quality_prompt(payload) -> str:
    if not payload.evidence_items:
        raise ValueError("Empty retrieval: no evidence for generation")
    evidence = "\n\n".join(format_evidence_item(item, as_of_date=payload.as_of_date) for item in payload.evidence_items)
    catalog = "\n".join(f"- {code}: {description}" for code, description in MISSING_FACTS_CONFIG.descriptions.items())
    return (f"{PATH.read_text(encoding='utf-8').strip()}\n\n"
            f"Phiên bản: {VERSION}\nNgày áp dụng: {payload.as_of_date}\n"
            f"Khuyến cáo: {STANDARD_DISCLAIMER}\n\n"
            f"DANH MỤC DỮ KIỆN CÓ THỂ HỎI THÊM:\n{catalog}\n\n"
            f"BẰNG CHỨNG PHÁP LUẬT:\n{evidence}\n\nCÂU HỎI GỐC:\n{payload.query}")
