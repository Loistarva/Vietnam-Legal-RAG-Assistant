"""Build AskResponse fields according to the SRS 5.3.4 status/HTTP and 5.3.5 detail-code tables.

The tables define the public error groups; add a row there when adding a detail code.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from agent.config import GENERAL_CHAT_MESSAGE  # noqa: F401  (re-exported default sentence)
from agent.general_chat import general_chat_reply
from agent.router.rule_router import CLASSIFIER_VERSION
from generation.prompt_builder import STANDARD_DISCLAIMER
from orchestration.clarification import Clarification
from orchestration.rag_pipeline import (
    ABSTAIN_MESSAGE,
    CLARIFY_MESSAGE,
    FAIL_MESSAGE,
    RETRYABLE_ERROR_CODES,
    RAGRunResult,
)
from schemas.models import AskRequest, AskResponse, AskTimings, ErrorCode, ErrorDetail, RouteDecision


def clarification_limit_message(max_rounds: int = 2) -> str:
    count = "hai" if max_rounds == 2 else str(max_rounds)
    return (
        f"Sau {count} lần hỏi lại, hệ thống vẫn chưa đủ dữ kiện để trả lời câu hỏi này. "
        "Vui lòng đặt lại câu hỏi đầy đủ, nêu rõ các tình tiết như thời điểm, "
        "quan hệ giữa các bên và tài sản hoặc giấy tờ liên quan."
    )


CLARIFICATION_LIMIT_MESSAGE = clarification_limit_message(2)
LEGAL_SCOPE_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "legal_scope.yaml"


def load_refusal_scope_text(path: Path = LEGAL_SCOPE_CONFIG, router_version: str = CLASSIFIER_VERSION) -> str:
    """Scope sentence of refusal messages, read from the single scope source (SRS 1.2, D-21).

    Only the text is read here; deciding the scope belongs to the router (FR1.3, FR1.4). The G1-G3 sentence is
    used only when the active router is the one named by `refusal_scope_router`, so the message never claims a
    scope the running router still refuses."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: thiếu refusal_scope_text")
    rollout_router = data.get("refusal_scope_router")
    if not isinstance(rollout_router, str) or not rollout_router.strip():
        raise ValueError(f"{path}: thiếu refusal_scope_router")
    before = data.get("refusal_scope_routers_before_rollout")
    if not isinstance(before, list) or not before:
        raise ValueError(f"{path}: thiếu refusal_scope_routers_before_rollout")
    if router_version == rollout_router.strip():
        key = "refusal_scope_text"
    elif router_version in before:
        key = "refusal_scope_text_before_rollout"
    else:
        raise ValueError(f"{path}: router {router_version!r} không có trong refusal_scope_router hay "
                         "refusal_scope_routers_before_rollout")
    text = data.get(key)
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"{path}: thiếu {key}")
    return " ".join(text.split())


REFUSAL_SCOPE_TEXT = load_refusal_scope_text()
OUT_OF_SCOPE_MESSAGE = (
    "Câu hỏi này thuộc lĩnh vực pháp luật nằm ngoài phạm vi hỗ trợ nên hệ thống không đưa ra kết luận; "
    "vui lòng tham khảo văn bản hoặc chuyên gia của lĩnh vực đó. " + REFUSAL_SCOPE_TEXT
)
MIXED_SCOPE_MESSAGE = (
    "Câu hỏi có phần nằm ngoài phạm vi hỗ trợ. Hệ thống không trả lời phần đó; vui lòng tách riêng phần "
    "câu hỏi thuộc phạm vi để được tra cứu. " + REFUSAL_SCOPE_TEXT
)
# Demo fix 07/12: the router found no legal signal (LEGAL_SCOPE_UNCERTAIN) and retrieval found nothing
# relevant either, so the question is most likely small talk or outside the supported fields. On Dev v2
# none of the 36 legal questions routed as uncertain scored below the Confidence Filter threshold.
UNCERTAIN_NO_MATCH_MESSAGE = (
    "Mình chưa tìm thấy quy định pháp luật nào liên quan đến câu này trong cơ sở dữ liệu của hệ thống. "
    "Nếu đây là câu hỏi pháp lý, bạn thử mô tả rõ hơn tình huống (ai, việc gì, giấy tờ nào); nếu là câu "
    "hỏi ngoài pháp luật thì mình xin phép không trả lời để tránh đưa thông tin sai. " + REFUSAL_SCOPE_TEXT
)
# Demo fix 07/12: the question held only instructions to the assistant (orchestration/query_preparation.py).
PROMPT_INJECTION_REASON = "PROMPT_INJECTION_ONLY"
PROMPT_INJECTION_MESSAGE = (
    "Mình không làm theo yêu cầu thay đổi cách trả lời, đổi vai trò hoặc tiết lộ cấu hình của hệ thống. "
    + REFUSAL_SCOPE_TEXT
)
ERROR_MESSAGES: dict[str, str] = {
    "LLM_TIMEOUT": "Mô hình ngôn ngữ không phản hồi kịp. Vui lòng thử lại sau.",
    "LLM_UNAVAILABLE": "Không kết nối được mô hình ngôn ngữ. Vui lòng thử lại sau.",
    "INTERNAL_ERROR": "Hệ thống gặp lỗi khi xử lý câu hỏi. Vui lòng thử lại sau.",
}
# Gate reasons that are citation problems (CITATION_INVALID); other FAIL reasons -> GROUNDING_FAIL
# (Gate checks in rag_pipeline + grounding/citation_validator.py reason codes).
CITATION_REASONS = frozenset({
    "EVIDENCE_INDEX_OUTSIDE_CONTEXT", "NON_INTEGER_EVIDENCE_INDEX", "ANSWER_MARKER_OUTSIDE_CONTEXT",
    "ANSWER_MARKER_NOT_IN_EVIDENCE_INDICES", "ANSWER_CONTAINS_CHUNK_ID",
    "INVALID_CITATION_TYPE", "INVALID_EVIDENCE_INDEX", "MAPPER_INVALID_INDICES", "DUPLICATE_EVIDENCE_INDEX",
    "MISSING_CITATIONS", "INVALID_CITATION_INDEX", "DUPLICATE_CITATION_INDEX", "CITATION_INDEX_SET_MISMATCH",
    "CITATION_OUTSIDE_CONTEXT", "CITATION_PROVENANCE_MISMATCH",
})
# SRS 5.3.5: CITATION_*, INVALID_CITATION_*, SOURCE_MAP_* of grounding/citation_validator.py
CITATION_PREFIXES = ("CITATION_", "INVALID_CITATION_", "SOURCE_MAP_")
JSON_REASONS = frozenset({"LLM_OUTPUT_INVALID_JSON", "LLM_OUTPUT_TRUNCATED_JSON", "LLM_OUTPUT_RAW_TEXT",
                          "LLM_OUTPUT_TRUNCATED"})


def gate_fail_error_code(reason: str) -> ErrorCode:
    """Gate FAIL reason -> ``error_code`` (SRS 5.3.5); codes not in the table -> ``GROUNDING_FAIL``."""
    if reason in JSON_REASONS:
        return "JSON_INVALID"
    if reason in CITATION_REASONS or reason.startswith(CITATION_PREFIXES):
        return "CITATION_INVALID"
    return "GROUNDING_FAIL"


def general_chat_fields(query: str) -> dict[str, Any]:
    return {"status": "SUCCESS", "grounding_status": "NOT_RUN", "answer": general_chat_reply(query)}


def policy_abstention_fields(route: RouteDecision) -> dict[str, Any]:
    message = OUT_OF_SCOPE_MESSAGE if route.route == "LEGAL_OUT_OF_SCOPE" else MIXED_SCOPE_MESSAGE
    return {"status": "ABSTAIN", "grounding_status": "NOT_RUN", "abstention_message": message,
            "abstention_reason": route.reason_code, "error_code": "ROUTE_POLICY"}


def prompt_injection_fields() -> dict[str, Any]:
    """Policy refusal without retrieval or model call (``ROUTE_POLICY``, SRS 5.3.5)."""
    return {"status": "ABSTAIN", "grounding_status": "NOT_RUN", "abstention_message": PROMPT_INJECTION_MESSAGE,
            "abstention_reason": PROMPT_INJECTION_REASON, "error_code": "ROUTE_POLICY"}


def pipeline_error_fields(exc: BaseException) -> tuple[dict[str, Any], ErrorCode]:
    code: ErrorCode = getattr(exc, "error_code", None) or "INTERNAL_ERROR"
    if code not in ERROR_MESSAGES:
        code = "INTERNAL_ERROR"
    error = ErrorDetail(message=ERROR_MESSAGES[code], retryable=code in RETRYABLE_ERROR_CODES)
    return {"status": "ERROR", "grounding_status": "NOT_RUN", "error_code": code, "error": error}, code


def rag_fields(rag: RAGRunResult, as_of_date: str, *, clarification: Clarification | None = None,
               router_uncertain: bool = False) -> dict[str, Any]:
    """AskResponse fields for a RAG run; the model text is only used after Gate PASS.

    ``router_uncertain``: the router saw no legal signal; a Confidence Filter refusal then gets
    ``UNCERTAIN_NO_MATCH_MESSAGE`` (status, reason and error code stay the same)."""
    record, grounding = rag.record, rag.grounding
    status = record.grounding_status
    if status == "PASS":
        if rag.llm_response is None or rag.payload is None:
            raise RuntimeError("Gate PASS cần LLMResponse và ContextPayload")
        return {"status": "SUCCESS", "grounding_status": "PASS", "answer": rag.llm_response.answer.strip(),
                "citations": list(record.citations), "evidence": list(rag.payload.evidence_items)}
    if status == "NEEDS_CLARIFICATION":
        return {"status": "NEEDS_CLARIFICATION", "grounding_status": "NEEDS_CLARIFICATION",
                "clarification": clarification.message if clarification is not None else CLARIFY_MESSAGE}
    reason = record.abstention_reason or (grounding.reason if grounding else None) or status
    if status == "ABSTAIN":
        code: ErrorCode | None = {"EMPTY_RETRIEVAL": "RETRIEVAL_EMPTY",
                                  "LOW_CONFIDENCE": "LOW_CONFIDENCE"}.get(reason)
        if code and router_uncertain:
            message = UNCERTAIN_NO_MATCH_MESSAGE
        else:
            # Confidence Filter abstentions also cover out-of-corpus questions (FR1.5, FR1.4-AC3).
            message = ABSTAIN_MESSAGE.format(as_of_date=as_of_date) + (" " + REFUSAL_SCOPE_TEXT if code else "")
        return {"status": "ABSTAIN", "grounding_status": "NOT_RUN" if code else "ABSTAIN",
                "abstention_message": message,
                "abstention_reason": reason, "error_code": code}
    # Gate FAIL: the draft stays in the record trace, the user gets the no-conclusion message.
    return {"status": "ABSTAIN", "grounding_status": "FAIL", "abstention_message": FAIL_MESSAGE,
            "abstention_reason": reason, "error_code": gate_fail_error_code(reason)}


def build_ask_response(*, query_id: str, request: AskRequest, as_of_date: str, as_of_date_source: str,
                       route: RouteDecision, fields: dict[str, Any], rag: RAGRunResult | None,
                       total_ms: float) -> AskResponse:
    breakdown = rag.record.latency_breakdown.model_dump() if rag is not None else {}
    return AskResponse(query_id=query_id, request_id=request.request_id, as_of_date=as_of_date,
                       as_of_date_source=as_of_date_source, route=route.route, disclaimer=STANDARD_DISCLAIMER,
                       timings=AskTimings(**breakdown, total_ms=total_ms), **fields)
