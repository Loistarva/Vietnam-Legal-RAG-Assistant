"""Deterministic, rule-based request routing before legal retrieval or generation.

The router is deliberately independent of retrieval, LLM, and web frameworks.
No fast-path rules are enabled by default: a rule must be explicitly approved
and carry non-empty handler and citation references before it can match. The
downstream orchestrator remains responsible for validating those references.
"""
from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Sequence

from agent.router.legal_scope import DEFAULT_SCOPE_PATH, LegalScope

# Router v6 (SRS 2.4.0, D-21): scope terms come from configs/legal_scope.yaml. Changing this
# version also switches the refusal messages to the G1-G3 scope (refusal_scope_router).
CLASSIFIER_VERSION = "rule_router_v6"
_LOGGER = logging.getLogger(__name__)


class Route(str, Enum):
    """Primary destinations plus conservative legal-scope outcomes."""

    LEGAL_HNGD = "LEGAL_HNGD"
    LEGAL_OUT_OF_SCOPE = "LEGAL_OUT_OF_SCOPE"
    NON_LEGAL = "NON_LEGAL"
    MIXED_LEGAL_SCOPE = "MIXED_LEGAL_SCOPE"
    LEGAL_SCOPE_UNCERTAIN = "LEGAL_SCOPE_UNCERTAIN"


class Action(str, Enum):
    LEGAL_RETRIEVAL = "LEGAL_RETRIEVAL"
    POLICY_ABSTENTION = "POLICY_ABSTENTION"
    GENERAL_CHAT = "GENERAL_CHAT"
    FAST_PATH = "FAST_PATH"


class RouteReason(str, Enum):
    FAST_PATH_RULE_MATCH = "FAST_PATH_RULE_MATCH"
    HNGD_DOMAIN_MATCH = "HNGD_DOMAIN_MATCH"
    LEGAL_OUT_OF_SCOPE_MATCH = "LEGAL_OUT_OF_SCOPE_MATCH"
    LEGAL_SCOPE_UNCERTAIN = "LEGAL_SCOPE_UNCERTAIN"
    MIXED_LEGAL_SCOPE = "MIXED_LEGAL_SCOPE"
    NON_LEGAL_NO_LEGAL_INTENT = "NON_LEGAL_NO_LEGAL_INTENT"
    INVALID_EMPTY_QUERY = "INVALID_EMPTY_QUERY"
    INVALID_QUERY_TYPE = "INVALID_QUERY_TYPE"
    INVALID_AS_OF_DATE = "INVALID_AS_OF_DATE"


class RouterInputError(ValueError):
    """Input validation failure with a stable reason code for callers."""

    def __init__(self, message: str, *, reason_code: RouteReason):
        super().__init__(message)
        self.reason_code = reason_code


@dataclass(frozen=True)
class RouteDecision:
    """Structured routing result; it contains no answer text or citations."""

    query_id: str | None
    route: Route
    action: Action
    route_reason: RouteReason
    matched_rule_id: str | None = None
    fast_path: bool = False
    classifier_version: str = CLASSIFIER_VERSION
    as_of_date: str | date | datetime | None = None
    # Stamped by RuleRouter.route() from the loaded legal_scope.yaml (D-21).
    scope_version: str | None = None

    def to_canonical(self):
        """Convert the Dev4 decision to the canonical Dev3 Pydantic contract."""
        from schemas.models import RouteDecision as CanonicalRouteDecision
        from schemas.models import map_router_route_to_canonical

        explanations = {
            RouteReason.FAST_PATH_RULE_MATCH: "Câu hỏi khớp chính xác quy tắc fast-path đã được phê duyệt.",
            RouteReason.HNGD_DOMAIN_MATCH: (
                "Câu hỏi thuộc phạm vi hỗ trợ: hôn nhân và gia đình, hộ tịch; hành chính tư pháp; "
                "dân sự liên quan."
            ),
            RouteReason.LEGAL_OUT_OF_SCOPE_MATCH: "Câu hỏi pháp lý thuộc lĩnh vực không nằm trong phạm vi hỗ trợ.",
            RouteReason.LEGAL_SCOPE_UNCERTAIN: "Chưa đủ thông tin để xác định chính xác phạm vi pháp lý.",
            RouteReason.MIXED_LEGAL_SCOPE: (
                "Câu hỏi có một yêu cầu riêng thuộc lĩnh vực không nằm trong phạm vi hỗ trợ."
            ),
            RouteReason.NON_LEGAL_NO_LEGAL_INTENT: "Câu hỏi không thể hiện ý định yêu cầu thông tin pháp lý.",
            RouteReason.INVALID_EMPTY_QUERY: "Câu hỏi rỗng.",
            RouteReason.INVALID_QUERY_TYPE: "Kiểu dữ liệu câu hỏi không hợp lệ.",
            RouteReason.INVALID_AS_OF_DATE: "Ngày áp dụng không hợp lệ.",
        }
        as_of_date = self.as_of_date
        if isinstance(as_of_date, (date, datetime)):
            as_of_date = as_of_date.isoformat()
        return CanonicalRouteDecision(
            route=map_router_route_to_canonical(self.route.value),
            router_route=self.route.value,
            reason_code=self.route_reason.value,
            explanation=(
                f"{self.route.value} -> {self.action.value} ({self.route_reason.value}): "
                f"{explanations[self.route_reason]}"
            ),
            policy_version=(
                f"{self.classifier_version}+{self.scope_version}" if self.scope_version else self.classifier_version
            ),
            query_id=self.query_id,
            action=self.action.value,
            matched_rule_id=self.matched_rule_id,
            fast_path=self.fast_path,
            as_of_date=as_of_date,
        )

    def to_dict(self) -> dict[str, str | bool | None]:
        as_of_date = self.as_of_date
        if isinstance(as_of_date, (date, datetime)):
            as_of_date = as_of_date.isoformat()
        return {
            "query_id": self.query_id,
            "route": self.route.value,
            "action": self.action.value,
            "route_reason": self.route_reason.value,
            "matched_rule_id": self.matched_rule_id,
            "fast_path": self.fast_path,
            "classifier_version": self.classifier_version,
            "as_of_date": as_of_date,
        }


@dataclass(frozen=True)
class FastPathRule:
    """Approved exact-query whitelist rule with an effective period.

    ``patterns`` are complete normalized query templates, not substring
    keywords. ``effective_to`` is exclusive, matching retrieval's temporal
    contract. A date-bounded rule does not match when no as_of_date is supplied.
    """

    rule_id: str
    patterns: tuple[str, ...]
    response_key: str | None = None
    citation_refs: tuple[str, ...] = ()
    effective_from: str | None = None
    effective_to: str | None = None
    approved: bool = False

    def __post_init__(self) -> None:
        if not self.rule_id.strip():
            raise ValueError("FastPathRule.rule_id không được rỗng.")
        if not self.patterns:
            raise ValueError(f"FastPathRule {self.rule_id} cần ít nhất một pattern.")
        for pattern in self.patterns:
            if not isinstance(pattern, str) or not normalize_query(pattern):
                raise ValueError(f"FastPathRule {self.rule_id} có pattern không hợp lệ.")
        start = _parse_rule_date(self.effective_from, "effective_from")
        end = _parse_rule_date(self.effective_to, "effective_to")
        if start and end and start >= end:
            raise ValueError("effective_from phải sớm hơn effective_to (exclusive).")

    def matches(self, normalized_query: str, as_of_date: str | date | datetime | None) -> bool:
        if not self.approved or not self.response_key or not self.citation_refs:
            return False
        if normalized_query not in {normalize_query(pattern) for pattern in self.patterns}:
            return False

        start = _parse_rule_date(self.effective_from, "effective_from")
        end = _parse_rule_date(self.effective_to, "effective_to")
        if start is None and end is None:
            return True
        as_of = _parse_as_of_date(as_of_date)
        if as_of is None:
            return False
        return (start is None or start <= as_of) and (end is None or as_of < end)


def normalize_query(query: str) -> str:
    """NFC normalize, casefold, and collapse whitespace without stripping accents."""

    normalized = unicodedata.normalize("NFC", query)
    return " ".join(normalized.split()).casefold()


def strip_vietnamese_diacritics(value: str) -> str:
    """Return a comparison form for common Vietnamese queries without accents."""
    decomposed = unicodedata.normalize("NFD", value.casefold())
    without_marks = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
    return without_marks.replace("đ", "d")


def _has_any_term(query: str, unaccented_query: str, terms: Sequence[str]) -> bool:
    def has_phrase(text: str, term: str) -> bool:
        normalized_text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE).strip()
        normalized_term = re.sub(r"[^\w]+", " ", term, flags=re.UNICODE).strip()
        return f" {normalized_term} " in f" {normalized_text} "

    return any(
        has_phrase(query, term.casefold())
        or has_phrase(unaccented_query, strip_vietnamese_diacritics(term))
        for term in terms
    )


def _starts_with_term(span: str, terms: Sequence[str], *, max_skip: int) -> bool:
    """True if a term begins within the first ``max_skip`` words of ``span`` (accented or not)."""

    def words(text: str) -> list[str]:
        return re.sub(r"[^\w]+", " ", text, flags=re.UNICODE).split()

    for fold in (str.casefold, strip_vietnamese_diacritics):
        tokens = words(fold(span))
        for skip in range(max_skip + 1):
            head = " ".join(tokens[skip:]) + " "
            if any(head.startswith(" ".join(words(fold(term))) + " ") for term in terms):
                return True
    return False


_HNGD_FAMILY_RELATIONS = (
    "anh chị em", "anh em ruột", "chị em ruột", "ông bà", "ông bà nội",
    "ông bà ngoại", "cha mẹ", "bố mẹ", "cha mẹ đẻ", "cha mẹ nuôi",
    "con chưa thành niên", "con nuôi", "con riêng", "bố dượng", "mẹ kế",
    "người phối ngẫu", "người vợ cũ", "người chồng cũ",
    "thành viên gia đình", "thành viên trong gia đình", "người trong gia đình",
)
_HNGD_FAMILY_TOPICS = (
    "nuôi dưỡng", "chăm sóc", "chăm sóc con", "giáo dục", "phụng dưỡng",
    "cấp dưỡng", "chu cấp", "hỗ trợ tài chính", "hỗ trợ về vật chất",
    "đại diện", "giám hộ", "danh dự", "nhân phẩm", "uy tín",
    "trách nhiệm gia đình", "quyền lợi của con", "quyền lợi của các con",
    "bảo vệ con", "thay đổi người trực tiếp nuôi con", "trực tiếp chăm sóc con",
    "lấy ý kiến của con", "lấy ý kiến của cha mẹ", "cho con làm con nuôi",
)
_HNGD_LEGAL_CONTEXT = (
    "pháp luật", "theo quy định", "quyền", "nghĩa vụ", "trách nhiệm",
    "trường hợp", "quy định", "phải", "có được", "được quyền", "nguyên tắc",
    "điều kiện", "giải quyết", "thủ tục", "bất đồng", "tranh chấp",
)


def _has_contextual_hngd_signal(query: str, unaccented_query: str) -> bool:
    """Require family relationship + family-law topic + legal context.

    This avoids treating words such as ``đại diện`` or ``giám hộ`` alone as
    sufficient proof that a question belongs to family law.
    """
    return (
        _has_any_term(query, unaccented_query, _HNGD_FAMILY_RELATIONS)
        and _has_any_term(query, unaccented_query, _HNGD_FAMILY_TOPICS)
        and _has_any_term(query, unaccented_query, _HNGD_LEGAL_CONTEXT)
    )


def _parse_as_of_date(value: str | date | datetime | None) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise RouterInputError(
            "as_of_date phải là YYYY-MM-DD, date, hoặc None.",
            reason_code=RouteReason.INVALID_AS_OF_DATE,
        )
    try:
        parsed = date.fromisoformat(value.strip())
    except ValueError as exc:
        raise RouterInputError(
            f"as_of_date không hợp lệ: {value!r}; yêu cầu YYYY-MM-DD.",
            reason_code=RouteReason.INVALID_AS_OF_DATE,
        ) from exc
    if parsed.isoformat() != value.strip():
        raise RouterInputError(
            f"as_of_date phải có định dạng YYYY-MM-DD: {value!r}.",
            reason_code=RouteReason.INVALID_AS_OF_DATE,
        )
    return parsed


def _parse_rule_date(value: str | None, field_name: str) -> date | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} phải có định dạng YYYY-MM-DD.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} không hợp lệ: {value!r}.") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field_name} phải có định dạng YYYY-MM-DD.")
    return parsed


# Strong legal signals; ordinary family terms and generic words such as "đất"
# are intentionally absent. Topic-specific question patterns are checked too.
_LEGAL_SIGNALS = (
    "pháp luật",
    "theo luật",
    "theo quy định",
    "quy định pháp luật",
    "nghị định",
    "thông tư",
    "điều luật",
    "khoản luật",
    "trái pháp luật",
    "vi phạm pháp luật",
    "trách nhiệm pháp lý",
    "tư vấn pháp luật",
    "tư vấn pháp lý",
    "xử phạt",
    "bị phạt",
    "hình phạt",
    "truy cứu trách nhiệm",
    "quyền và nghĩa vụ",
    "ai có quyền",
    "quyền pháp lý",
    "thủ tục pháp lý",
    "hợp pháp",
    "bị cấm",
    "đúng luật",
    "sai quy định",
    "luật thuế",
    "quyền yêu cầu",
    "khởi kiện",
    "bồi thường",
    "khiếu nại",
    "kháng cáo",
)

_HNGD_TERMS = (
    "hôn nhân và gia đình",
    "luật hôn nhân",
    "hngđ",
    "hngd",
    "kết hôn",
    "đăng ký kết hôn",
    "ly hôn",
    "hủy kết hôn",
    "hủy việc kết hôn",
    "cấp dưỡng",
    "ly dị",
    "ly thân",
    "lấy vợ",
    "lấy chồng",
    "lấy nhau",
    "cưới nhau",
    "đồng giới",
    "quyền nuôi con",
    "người trực tiếp nuôi",
    "nguyện vọng của con",
    "nuôi con sau ly hôn",
    "chế độ tài sản",
    "tài sản chung của vợ chồng",
    "tài sản riêng của vợ chồng",
    "tài sản chung",
    "tài sản riêng",
    "của chung",
    "tài sản chung là quyền sử dụng đất",
    "tiền lương của chồng",
    "lương của chồng",
    "lao động của vợ trong gia đình",
    "lao động của vợ khi chia tài sản chung",
    "quan hệ vợ chồng",
    "quyền và nghĩa vụ của vợ chồng",
    "xác định cha, mẹ, con",
    "xác định cha mẹ con",
    "mang thai hộ",
    "kết hôn với người nước ngoài",
    "hôn nhân có yếu tố nước ngoài",
    "vợ chồng",
    "thời kỳ hôn nhân",
    "thăm nom",
    "nuôi con",
    "con nuôi",
    "con riêng",
    "bố dượng",
    "mẹ kế",
    "nhận cha, mẹ, con",
    "nhận cha mẹ con",
    "đăng ký khai sinh cho con",
    "thủ tục đăng ký khai sinh",
    "cha muốn nhận con",
    "cha nhận con",
    "hạn chế quyền đối với con chưa thành niên",
    "tòa án hạn chế quyền cha mẹ",
    "hạn chế quyền của cha mẹ đối với con",
    "hạn chế quyền cha mẹ đối với con",
    "cha mẹ bị hạn chế quyền đối với con",
    "quyền của cha mẹ đối với con chưa thành niên",
    "vợ chồng đại diện cho nhau",
    "vợ đại diện cho chồng",
    "chồng đại diện cho vợ",
    "vợ có được đại diện cho chồng",
    "chồng có được đại diện cho vợ",
    "vợ hoặc chồng có thể đại diện",
    "một bên vợ hoặc chồng đại diện cho bên kia",
    "đại diện cho nhau trong giao dịch",
    "đại diện cho nhau trong hoạt động kinh doanh",
    "đại diện giữa vợ và chồng",
    "một bên vợ chồng đại diện",
    "giao dịch do vợ chồng xác lập",
    "kinh doanh chung của vợ chồng",
    "hoạt động kinh doanh chung của vợ chồng",
    "một bên vợ hoặc chồng không thể tự mình xác lập giao dịch",
    "bên kia có thể đại diện trong trường hợp nào",
    "vợ hoặc chồng có thể nhân danh người kia thực hiện giao dịch",
    "giao dịch liên quan đến hoạt động kinh doanh chung",
    "tài sản chung trong kinh doanh",
    "tài sản chung và nghĩa vụ chung",
    "thỏa thuận chia tài sản chung",
    "người thứ ba ngay tình",
    "trách nhiệm liên đới",
    "tình trạng hôn nhân",
    "án phí ly hôn",
    "công nhận thuận tình ly hôn",
    "quyền thăm nom",
    "tảo hôn",
    "ngoài giá thú",
    "giá thú",
    "xác định cha",
    "xác định mẹ",
    "xác định quan hệ cha con",
    "yêu cầu xác định cha con",
    "yêu cầu tòa án xác định quan hệ cha con",
    "quan hệ hôn nhân",
    "tự do tín ngưỡng giữa vợ chồng",
    "tín ngưỡng giữa vợ chồng",
    "tôn giáo giữa vợ chồng",
    "quyết định việc học của con",
    "chọn trường cho con",
    "chuyển con sang trường",
    "chồng đưa con",
    "cha mẹ đưa con",
    "người phối ngẫu",
    "cùng giới tính",
    "kỹ thuật hỗ trợ sinh sản",
    "hỗ trợ sinh sản",
    "noãn hiến",
    "tinh trùng hiến",
    "thụ tinh trong ống nghiệm",
    "làm con nuôi",
    "nhận con nuôi",
    "cho con làm con nuôi",
    "cha mẹ nuôi",
    "cha dượng",
)
_HNGD_CONTEXTUAL_SIGNAL = re.compile(
    r"\b(?:bao nhiêu tuổi|độ tuổi|tuổi tối thiểu)\b.{0,60}"
    r"\b(?:được\s+)?(?:cưới|kết hôn|lấy vợ|lấy chồng)\b"
    r"|"
    r"\b(?:cưới|kết hôn|lấy vợ|lấy chồng)\b.{0,60}"
    r"\b(?:bao nhiêu tuổi|độ tuổi|tuổi tối thiểu)\b"
    r"|"
    r"\b(?:xác định|nhận|chối bỏ)\b.{0,30}\b(?:mình là\s+)?(?:cha|mẹ|con)\b"
    r"|"
    r"\b(?:cùng giới tính|đồng giới)\b.{0,60}\b(?:chung sống|kết hôn|công nhận quan hệ|hộ tịch)\b"
    r"|"
    r"\b(?:chung sống|thời gian sống riêng)\b.{0,80}\b(?:hỗ trợ tài chính|cấp dưỡng|vợ chồng|ly hôn)\b",
    re.IGNORECASE,
)
_HNGD_CONTEXTUAL_SIGNAL_UNACCENTED = re.compile(
    strip_vietnamese_diacritics(_HNGD_CONTEXTUAL_SIGNAL.pattern), re.IGNORECASE
)
_HNGD_DOMESTIC_VIOLENCE_PROTECTIVE_SIGNAL = re.compile(
    r"\b(?:bạo lực gia đình.{0,140}(?:cấm tiếp xúc|biện pháp bảo vệ)|"
    r"(?:cấm tiếp xúc|biện pháp bảo vệ).{0,140}bạo lực gia đình)\b",
    re.IGNORECASE,
)
_HNGD_DOMESTIC_VIOLENCE_PROTECTIVE_SIGNAL_UNACCENTED = re.compile(
    strip_vietnamese_diacritics(_HNGD_DOMESTIC_VIOLENCE_PROTECTIVE_SIGNAL.pattern),
    re.IGNORECASE,
)

_EDUCATION_STATEMENT = re.compile(
    r"\b(?:tôi|em|mình)\s+(?:đang\s+)?(?:học|nghiên cứu)\s+(?:môn\s+)?luật\b"
)
_EDUCATION_STATEMENT_UNACCENTED = re.compile(
    strip_vietnamese_diacritics(_EDUCATION_STATEMENT.pattern), re.IGNORECASE
)
_EXPLICIT_QUESTION_OR_REQUEST = re.compile(
    r"\?|\b(?:là gì|thế nào|ra sao|giải thích|cho biết|tư vấn|tìm hiểu|"
    r"hỏi(?:\s+(?:về|thêm))?|có được|điều kiện|quyền gì|nghĩa vụ gì|bao lâu|bao nhiêu)\b"
)
_LEGAL_CITATION = re.compile(r"\b(?:điều|khoản)\s+\d+\b")
_LEGAL_DOCUMENT_REFERENCE = re.compile(
    r"\b(?:luật|nghị\s+định|thông\s+tư|nghị\s+quyết|pháp\s+lệnh|văn\s+bản|nđ|tt|nq)\s+"
    r"(?:số\s+)?(?:\d{1,4}[a-zđ]?(?:[./-][\wđ-]+)*|\d{4})\b",
    re.IGNORECASE,
)
_CONTEXTUAL_LEGAL_SIGNAL = re.compile(
    r"\b(?:tôi|em|mình|người đó|đương sự)?\s*(?:có quyền|được quyền)\s+"
    r"(?:yêu cầu|khởi kiện|bồi thường|khiếu nại|kháng cáo|nuôi con|ly hôn|"
    r"đăng ký kết hôn|chia tài sản)\b"
    r"|\b(?:hồ sơ|thủ tục)\s+(?:đăng ký kết hôn|kết hôn|ly hôn|khởi kiện|"
    r"khởi kiện tại tòa án|nhận cha mẹ con|nhận cha, mẹ, con)\b"
    r"|\b(?:nộp|gửi)\s+(?:đơn|hồ sơ)\s+(?:tại|lên)\s+tòa(?:\s+án)?\b"
    r"|\bkhởi kiện\s+(?:tại|lên)\s+tòa(?:\s+án)?\b",
    re.IGNORECASE,
)
_CONTEXTUAL_LEGAL_SIGNAL_UNACCENTED = re.compile(
    strip_vietnamese_diacritics(_CONTEXTUAL_LEGAL_SIGNAL.pattern), re.IGNORECASE
)
_NEGATED_HNGD_SCOPE = re.compile(
    r"\bkhông\s+có\s+(?:tranh\s+chấp\s+)?(?:tài\s+sản\s+)?"
    r"(?:vợ\s+chồng|hôn\s+nhân|gia\s+đình)\b",
    re.IGNORECASE,
)
_CLEAR_NONLEGAL_SIGNAL = re.compile(
    r"\b(?:xin chào|thời tiết|nhiệt độ|mưa hôm nay|"
    r"hồ sơ xin việc|thủ tục nhập học|(?:viết (?:giúp tôi )?(?:một )?)?(?:bài thơ|lời chúc)|"
    r"email xin nghỉ phép|"
    r"mua quà sinh nhật|gợi ý (?:một )?quà sinh nhật|quà sinh nhật|"
    r"giải thích (?:thuật toán|binary search)|"
    r"(?:hướng dẫn )?học (?:python|lập trình)|lập lịch học|công thức nấu|món ăn|nấu món|"
    r"kể (?:một )?câu chuyện|câu chuyện vui|lịch trình du lịch|gợi ý du lịch|"
    r"dịch (?:câu|đoạn văn)|giải phương trình|đạo hàm|bài tập toán|"
    r"đánh giá (?:điện thoại|máy tính)|cách trồng cây|chăm sóc cây)\b",
    re.IGNORECASE,
)
_CLEAR_NONLEGAL_SIGNAL_UNACCENTED = re.compile(
    strip_vietnamese_diacritics(_CLEAR_NONLEGAL_SIGNAL.pattern), re.IGNORECASE
)
_PRACTICAL_NONLEGAL_INTENTS = (
    # Programming, software, and office-tool usage requests.
    re.compile(
        r"\b(?:viết|tạo|sửa|debug|xây dựng|thiết kế|làm)\s+(?:(?:giúp\s+)?(?:tôi|em|mình)\s+)?"
        r"(?:(?:một|một đoạn|một bảng)\s+)?(?:đoạn\s+)?(?:mã|code|hàm|bảng tính|bảng excel|"
        # "xây dựng chương trình, hoạt động liên quan đến trẻ em" is a policy programme, not software.
        r"chương trình(?![\s,]+(?:hoạt động|hành động|mục tiêu|quốc gia|giáo dục|đào tạo|công tác|"
        r"phòng|bảo vệ|hỗ trợ|chăm sóc|liên quan)))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:hàm|vòng lặp|loop|python|mã nguồn|thuật toán)\b.{0,60}"
        r"\b(?:python|for|while|lập trình|chạy thử|debug|duyệt|đồ thị|ví dụ)\b",
        re.IGNORECASE,
    ),
    # Everyday study plans, learning languages, music, photography, crafts, DIY, and sports/fitness.
    re.compile(
        r"\b(?:lập|lên|xếp|tạo)\s+(?:cho\s+(?:tôi|em|mình)\s+)?"
        r"(?:lịch(?:\s+(?:tự\s+)?học|\s+ôn|\s+tham quan|\s+du lịch)\b|"
        r"(?:kế hoạch|lịch|danh sách)\b.{0,80}\b(?:tham quan|du lịch|đi chơi|cắm trại|học|ôn|mỗi ngày|tuần)\b)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:chuẩn bị|cần chuẩn bị|mang theo)\b.{0,50}\b(?:cắm trại|đi trại|dã ngoại|du lịch|trang phục)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:hướng dẫn|chỉ|gợi ý|cách)\b.{0,60}\b(?:"
        r"chơi\s+(?:cờ|game|nhạc cụ|guitar|piano)|"
        r"tập\s+(?:yoga|thể dục|gym|chạy bộ)|(?:động tác|bài tập)\s+(?:nhẹ|yoga|thể dục)|"
        r"đọc nốt nhạc|đếm nhịp|chọn khẩu độ|tốc độ màn trập|chụp (?:ảnh|chân dung)|"
        r"(?:tự\s+)?(?:làm|may|đóng)\s+(?:túi|đồ gỗ|đồ thủ công|bể thủy sinh)|"
        r"thiết lập\s+bể\s+thủy sinh|chăm sóc cây|trồng\s+(?:cây|rau)|"
        r"pha\s+(?:cà phê|trà|đồ uống)|nấu\s+(?:ăn|món)|làm bánh|"
        r"mạng\s+wi-?fi|điện thoại|máy tính bảng"
        r")\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:làm thế nào|cần những dụng cụ|gợi ý một dự án|mới tập)\b.{0,80}\b(?:"
        r"pha\s+(?:cà phê|trà)|nấu|làm\s+(?:đồ gỗ|túi|bánh)|may|trồng\s+cây|"
        r"tập\s+(?:yoga|thể dục)|chơi\s+cờ|động tác"
        r")\b",
        re.IGNORECASE,
    ),
    # General natural-science, astronomy, weather, and plant-care questions.
    re.compile(
        r"\b(?:vì sao|tại sao|giải thích(?:\s+cách|\s+vì sao)?|cho biết)\b.{0,80}\b(?:"
        r"phát sáng|khí quyển|hiện tượng|sao băng|cầu vồng|mặt trăng|pha trăng|"
        r"wi-?fi|thuật toán|bể thủy sinh|đọc nốt nhạc|đếm nhịp|luyện tập"
        r")\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:cây|lá cây)\b.{0,40}\b(?:vàng lá|héo|rụng lá)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:cách|hướng dẫn|chỉ)\s+(?:(?:tôi|em|mình)\s+)?"
        r"(?:trồng|chăm sóc|gieo trồng|gieo hạt)\s+(?:cây|rau)\b"
        r"|\b(?:trồng|chăm sóc)\s+(?:cây|rau)\s+(?:cảnh|trong chậu|trong nhà|ở ban công|ngoài vườn)\b",
        re.IGNORECASE,
    ),
)
_PRACTICAL_NONLEGAL_INTENTS_UNACCENTED = tuple(
    re.compile(strip_vietnamese_diacritics(pattern.pattern), re.IGNORECASE)
    for pattern in _PRACTICAL_NONLEGAL_INTENTS
)
# Common everyday food/recommendation requests. Keep these patterns bounded to
# ordinary-life intents; do not infer NON_LEGAL from an unknown query alone.
_DAILY_NONLEGAL_INTENTS = (
    re.compile(
        r"^\s*(?:(?:hôm nay|ngày mai)\s+)?(?:(?:tôi|em|mình)\s+)?"
        r"(?:nên\s+)?(?:ăn gì|ăn món gì|nấu món gì)[?.!\s]*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:gợi ý|đề xuất|tư vấn)\s+(?:(?:giúp\s+)?(?:tôi|em|mình)\s+)?"
        r"(?:(?:một|vài)\s+)?(?:món ăn|quán ăn|nhà hàng|thực đơn)(?:\s+.*)?[?.!]*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:(?:tôi|em|mình)\s+)?(?:muốn|đang)\s+(?:tìm|chọn)\s+"
        r"(?:món ăn|quán ăn|nhà hàng)(?:\s+.*)?[?.!]*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:(?:hãy|giúp tôi|giúp mình)\s+)?(?:lập|lên|gợi ý|tạo)\s+"
        r"(?:(?:một|giúp\s+(?:tôi|mình)\s+(?:một\s+)?)?)?thực đơn(?:\s+.*)?[?.!]*$",
        re.IGNORECASE,
    ),
)
_DAILY_NONLEGAL_INTENTS_UNACCENTED = tuple(
    re.compile(strip_vietnamese_diacritics(pattern.pattern), re.IGNORECASE)
    for pattern in _DAILY_NONLEGAL_INTENTS
)
_SOCIAL_NONLEGAL_SIGNAL = re.compile(
    r"^\s*(?:"
    r"xin chào(?: bạn)?"
    r"|chào(?: bạn| buổi sáng| buổi chiều| buổi tối)?"
    r"|cảm ơn(?: bạn)?(?: nhé)?"
    r"|thanks"
    r"|thank you"
    r"|hi|hello|hey|good morning|good afternoon|good evening"
    r"|how are you|what['’]s up|nice to meet you"
    r"|sorry|bye|goodbye|see you|ok|okay|yes|no|test|testing|alo|chào ad"
    r"|tạm biệt"
    r")[!.?\s]*$",
    re.IGNORECASE,
)
_SOCIAL_CHAT_INTENT = re.compile(
    r"\b(?:xin chào|chào bạn)\b.{0,60}\b(?:trò chuyện|nói chuyện|tán gẫu)\b",
    re.IGNORECASE,
)
_SOCIAL_NONLEGAL_SIGNAL_UNACCENTED = re.compile(
    strip_vietnamese_diacritics(_SOCIAL_NONLEGAL_SIGNAL.pattern), re.IGNORECASE
)
# These rules identify an explicit everyday task, never an unknown/ASCII query
# merely because it lacks Vietnamese legal vocabulary. In particular, accent
# folding must not turn the standalone English "no" into Vietnamese "nợ".
_EVERYDAY_TASK = re.compile(
    r"\b(?:bao nhiêu tuổi|mấy tuổi|tính tuổi|sinh năm bao nhiêu|mấy năm rồi|"
    r"bằng bao nhiêu|tính tổng|tính hiệu|quả táo|cái kẹo|con gà|con vịt|"
    r"viết code|lập trình|dịch sang tiếng|kể chuyện|làm thơ|thời tiết|"
    r"giá vàng|tỷ giá|nấu ăn|công thức)\b"
)
_EVERYDAY_TASK_UNACCENTED = re.compile(strip_vietnamese_diacritics(_EVERYDAY_TASK.pattern))
_ARITHMETIC_EXPRESSION = re.compile(r"\d+(?:\s*[+*/x:−-]\s*\d+)+(?:\s*=\s*)?[?.!\s]*")
_MARRIAGE_AGE_QUESTION = re.compile(
    r"\b(?:bao nhieu tuoi|may tuoi|tinh tuoi|sinh nam bao nhieu)\b"
)
_ENGLISH_EVERYDAY_TASK = re.compile(
    r"^(?:what(?:['’]s| is)|how is|tell me|can you|please)\b.{0,100}"
    r"\b(?:weather|recipe|joke|capital city|python code)\b.{0,40}[?.!]*$"
)
_EVERYDAY_LEGAL_GUARDS = (
    "luật", "quy định", "điều", "khoản", "quyền", "nghĩa vụ", "thủ tục", "hồ sơ",
    "tòa án", "án phí", "cấp dưỡng", "chia tài sản", "tài sản", "nợ", "nuôi",
    "thăm nom", "hợp pháp", "trái pháp luật", "bị phạt", "xử lý", "giải quyết",
    "được phép", "có được", "được kết hôn", "đủ tuổi", "tuổi kết hôn", "điều kiện",
    "tháng tuổi", "thành niên", "trách nhiệm", "thừa kế", "di chúc", "hộ tịch",
    "khai sinh", "công chứng", "chứng thực", "hòa giải", "thi hành án", "tranh chấp",
    "bồi thường", "đồng ý", "ý kiến", "có thể", "đơn phương", "ly thân",
    "muốn ly hôn", "xin ly hôn", "đòi ly hôn", "đơn ly hôn", "ly hôn được",
    "ly hôn không", "ly hôn thế nào", "ly hôn ra sao", "ly hôn như thế nào", "ly hôn cần",
    "muốn kết hôn", "xin kết hôn", "kết hôn cần",
    "kết hôn được", "kết hôn ở tuổi", "kết hôn từ", "kết hôn năm bao nhiêu tuổi",
    "law", "legal", "rights", "obligations", "court", "divorce", "marriage", "custody",
    "adoption", "inheritance", "contract", "liability", "consent", "notarization",
)
_INCIDENTAL_FAMILY_TERMS = frozenset(("hôn nhân", "kết hôn", "ly hôn", "vợ chồng", "trẻ em", "người cao tuổi"))


def _is_explicit_nonlegal_task(query: str, unaccented_query: str, scope: LegalScope) -> bool:
    if _SOCIAL_NONLEGAL_SIGNAL.fullmatch(query):
        return True
    if not (
        _EVERYDAY_TASK.search(query) or _EVERYDAY_TASK_UNACCENTED.search(unaccented_query)
        or _ENGLISH_EVERYDAY_TASK.fullmatch(query) or _ARITHMETIC_EXPRESSION.fullmatch(query)
    ):
        return False
    # A family word alone is not legal intent in an age puzzle. All other
    # configured G1-G3/excluded terms and legal predicates keep the old path.
    guards = _EVERYDAY_LEGAL_GUARDS + tuple(
        term for term in scope.in_scope_terms if term not in _INCIDENTAL_FAMILY_TERMS
    ) + scope.excluded_terms
    return not (
        _has_any_term(query, unaccented_query, guards)
        or _HNGD_CONTEXTUAL_SIGNAL.search(query)
        or _HNGD_CONTEXTUAL_SIGNAL_UNACCENTED.search(unaccented_query)
        or (
            _MARRIAGE_AGE_QUESTION.search(unaccented_query)
            and _has_any_term(query, unaccented_query, ("kết hôn", "cưới", "lấy vợ", "lấy chồng"))
        )
    )


_GENERAL_KNOWLEDGE_SIGNAL = re.compile(
    r"^\s*(?:thủ đô\s+(?:của\s+)?[\w\s]+?\s+(?:là gì|là thành phố nào|ở đâu)|"
    r"thành phố nào\s+(?:là|được coi là)\s+thủ đô(?:\s+của\s+[\w\s]+)?)\s*[?!.]?\s*$",
    re.IGNORECASE,
)
_GENERAL_KNOWLEDGE_SIGNAL_UNACCENTED = re.compile(
    strip_vietnamese_diacritics(_GENERAL_KNOWLEDGE_SIGNAL.pattern), re.IGNORECASE
)
_GENERAL_ENTERTAINMENT_SIGNAL = re.compile(
    r"^\s*(?:hãy\s+)?(?:kể|nói)\s+(?:cho tôi\s+)?(?:một\s+)?"
    r"(?:câu chuyện|chuyện|câu)\s+cười(?:\s+.*)?[!.?]?\s*$",
    re.IGNORECASE,
)
_GENERAL_ENTERTAINMENT_SIGNAL_UNACCENTED = re.compile(
    strip_vietnamese_diacritics(_GENERAL_ENTERTAINMENT_SIGNAL.pattern), re.IGNORECASE
)
_GENERAL_BANKING_SIGNAL = re.compile(
    r"^\s*(?:(?:hướng dẫn|cách)\s+)?chuyển khoản\s+"
    r"(?:(?:qua\s+)?ngân hàng(?:\s+(?:như thế nào|ra sao))?|cho bạn bè)"
    r"(?:\s+(?:như thế nào|ra sao))?[.!?]*\s*$",
    re.IGNORECASE,
)
_GENERAL_BANKING_SIGNAL_UNACCENTED = re.compile(
    strip_vietnamese_diacritics(_GENERAL_BANKING_SIGNAL.pattern), re.IGNORECASE
)
# D-21 rule 3: a separate request starts after a conjunction or clause break and, within the same
# clause (up to the next comma or sentence break), names an excluded field and either asks something
# or opens with that field (see RuleRouter._has_separate_excluded_request).
_SEPARATE_REQUEST_CUE = re.compile(r"\b(?:và|vừa|đồng thời|ngoài ra|cùng với|kèm theo|bên cạnh đó)\b|[;?]")
_SEPARATE_REQUEST_CUE_UNACCENTED = re.compile(strip_vietnamese_diacritics(_SEPARATE_REQUEST_CUE.pattern))
_REQUEST_MARKER = re.compile(
    r"\b(?:thế nào|ra sao|bao nhiêu|gì|nào|ở đâu|thủ tục|mức phạt|bị phạt|"
    r"tố cáo|tố giác|khởi kiện|khiếu nại)\b"
    # "không" asks only as a clause-final tag; "không phản đối" mid-clause is a negation.
    r"|\b(?:được\s+)?không\s*$"
)
_REQUEST_MARKER_UNACCENTED = re.compile(strip_vietnamese_diacritics(_REQUEST_MARKER.pattern))
_CLAUSE_BREAK = re.compile(r"[,;?.]")
_REQUEST_LEAD_IN_PATTERN = r"^\s*(?:hỏi(?:\s+thêm)?(?:\s+về)?|(?:yêu cầu|đề nghị)\s+xác định)\s+"
_REQUEST_LEAD_IN = re.compile(
    f"{_REQUEST_LEAD_IN_PATTERN}|{strip_vietnamese_diacritics(_REQUEST_LEAD_IN_PATTERN)}"
)
# Standard wording of administrative sanctions ("hành vi ... chưa đến mức truy cứu trách nhiệm
# hình sự thì bị phạt tiền"): it rules criminal law out, so it is not a criminal-law signal.
_BELOW_CRIMINAL_THRESHOLD = re.compile(
    r"\b(?:chưa|không)\s+(?:đến|tới)\s+mức\s+(?:bị\s+)?truy cứu trách nhiệm hình sự\b"
)


_GENERIC_LEGAL_DISPUTE_SIGNALS = (
    "quyền",
    "nghĩa vụ",
    "trách nhiệm",
    "căn cứ",
    "quy định",
    "văn bản",
    "biên bản",
    "quyết định",
    "thẩm quyền",
    "thời hiệu",
    "hiệu lực",
    "vô hiệu",
    "tranh chấp",
    "vi phạm",
    "xử lý",
    "bồi hoàn",
    "hoàn trả",
    "giấy triệu tập",
    "giấy phép",
    "chứng nhận",
    "bảo lãnh",
    "chữ ký số",
    "cam kết miệng",
    "điều khoản",
    "quy chế",
    "tiêu chí",
    "thu hồi",
    "cơ quan",
    "tòa án",
    "giải quyết",
    "lĩnh vực nào",
)
_NONLEGAL_ADMIN_PHRASES = re.compile(
    r"\b(?:hồ sơ xin việc|thủ tục nhập học|email xin nghỉ phép)\b",
    re.IGNORECASE,
)
_SPOUSE_PRISON_STATUS_MODIFIER = re.compile(
    r"\b(?:đang\s+)?(?:chấp hành án|thụ án)\s+phạt tù\b",
    re.IGNORECASE,
)
_CRIMINAL_SENTENCING_QUESTION = re.compile(
    r"\b(?:tội gì|khung hình phạt|truy cứu|phạm tội|hình sự|đi tù mấy năm|phạt bao nhiêu năm|bị phạt tù)\b",
    re.IGNORECASE,
)


def _has_generic_legal_dispute_signal(query: str, unaccented_query: str) -> bool:
    masked = _NONLEGAL_ADMIN_PHRASES.sub(" ", query)
    masked_unaccented = strip_vietnamese_diacritics(masked)
    return _has_any_term(masked, masked_unaccented, _GENERIC_LEGAL_DISPUTE_SIGNALS)


def _has_everyday_nonlegal_framing(query: str, unaccented_query: str) -> bool:
    everyday_cue = re.compile(
        r"\b(?:hướng dẫn|cách|gợi ý|giải thích|làm thế nào|vì sao|tại sao|"
        r"lập lịch|lên lịch|thiết kế|mới tập|bắt đầu làm)\b"
        r"|\b(?:nấu|chế biến|pha|chiên|xào|hấp|nướng|kho|luộc|vệ sinh|tập|chơi)\b"
        r".{0,40}\b(?:thế nào|như thế nào|ra sao|cần gì|ngon|trong|sạch)\b",
        re.IGNORECASE,
    )
    everyday_unaccented = re.compile(
        strip_vietnamese_diacritics(everyday_cue.pattern), re.IGNORECASE
    )
    return bool(everyday_cue.search(query) or everyday_unaccented.search(unaccented_query))


class RuleRouter:
    """Normalize, run approved fast-path rules first, then classify legal scope."""

    def __init__(
        self,
        fast_path_rules: Sequence[FastPathRule] = (),
        *,
        logger: logging.Logger | None = None,
        scope_path: Path | str = DEFAULT_SCOPE_PATH,
    ) -> None:
        # Fails loudly on a missing or malformed scope file; there is no v5 fallback.
        self.scope = LegalScope.load(scope_path)
        self.fast_path_rules = tuple(fast_path_rules)
        rule_ids = [rule.rule_id for rule in self.fast_path_rules]
        if len(rule_ids) != len(set(rule_ids)):
            raise ValueError("FastPathRule.rule_id phải duy nhất.")
        normalized_patterns: dict[str, str] = {}
        for rule in self.fast_path_rules:
            for pattern in rule.patterns:
                normalized = normalize_query(pattern)
                previous_rule = normalized_patterns.get(normalized)
                if previous_rule is not None:
                    raise ValueError(
                        "FastPathRule có exact pattern bị trùng sau chuẩn hóa: "
                        f"{previous_rule!r} và {rule.rule_id!r}."
                    )
                normalized_patterns[normalized] = rule.rule_id
        self.logger = logger or _LOGGER

    def route(
        self,
        query: str,
        *,
        query_id: str | None = None,
        as_of_date: str | date | datetime | None = None,
        source: str | None = None,
    ) -> RouteDecision:
        """Return a decision without invoking retrieval, a responder, or an LLM."""

        started = time.perf_counter()
        if not isinstance(query, str):
            raise RouterInputError(
                "query phải là string.", reason_code=RouteReason.INVALID_QUERY_TYPE
            )
        if not query.strip():
            raise RouterInputError(
                "query không được rỗng hoặc chỉ chứa khoảng trắng.",
                reason_code=RouteReason.INVALID_EMPTY_QUERY,
            )
        if query_id is not None and not isinstance(query_id, str):
            raise RouterInputError(
                "query_id phải là string hoặc None.",
                reason_code=RouteReason.INVALID_QUERY_TYPE,
            )
        if source is not None and not isinstance(source, str):
            raise RouterInputError(
                "source phải là string hoặc None.",
                reason_code=RouteReason.INVALID_QUERY_TYPE,
            )
        _parse_as_of_date(as_of_date)

        normalized = normalize_query(query)
        decision = self._match_fast_path(normalized, query_id, as_of_date)
        if decision is None:
            decision = self._classify_normalized_query(
                normalized, query_id=query_id, as_of_date=as_of_date
            )
        decision = replace(decision, scope_version=self.scope.version)

        duration_ms = (time.perf_counter() - started) * 1000
        event = {
            "event": "route_decision",
            **decision.to_dict(),
            "source": source,
            "duration_ms": round(duration_ms, 3),
        }
        # Do not log raw or normalized user query text.
        self.logger.info("%s", json.dumps(event, ensure_ascii=False, separators=(",", ":")))
        return decision

    def _match_fast_path(
        self,
        normalized_query: str,
        query_id: str | None,
        as_of_date: str | date | datetime | None,
    ) -> RouteDecision | None:
        for rule in self.fast_path_rules:
            if rule.matches(normalized_query, as_of_date):
                return RouteDecision(
                    query_id=query_id,
                    route=Route.LEGAL_HNGD,
                    action=Action.FAST_PATH,
                    route_reason=RouteReason.FAST_PATH_RULE_MATCH,
                    matched_rule_id=rule.rule_id,
                    fast_path=True,
                    as_of_date=as_of_date,
                )
        return None

    def _has_separate_excluded_request(self, query: str, unaccented_query: str) -> bool:
        for text, cue, marker in (
            (query, _SEPARATE_REQUEST_CUE, _REQUEST_MARKER),
            (unaccented_query, _SEPARATE_REQUEST_CUE_UNACCENTED, _REQUEST_MARKER_UNACCENTED),
        ):
            for match in cue.finditer(text):
                rest = text[match.end():]
                stop = _CLAUSE_BREAK.search(rest)
                span = rest[: stop.start()] if stop else rest
                if not _has_any_term(span, strip_vietnamese_diacritics(span), self.scope.excluded_terms):
                    continue
                asks = stop is None or stop.group(0) == "?" or marker.search(span)
                # "tranh chấp chia tài sản chung và nghĩa vụ kê khai thuế", "đồng thời yêu cầu xác
                # định nghĩa vụ thuế": the excluded field is coordinated right after the cue (at most
                # one word, or a request lead-in, between), so it is its own issue.
                head = _REQUEST_LEAD_IN.sub("", span, count=1)
                if asks or _starts_with_term(head, self.scope.excluded_terms, max_skip=1):
                    return True
        return False

    def _classify_normalized_query(
        self,
        query: str,
        *,
        query_id: str | None,
        as_of_date: str | date | datetime | None,
    ) -> RouteDecision:
        unaccented_query = strip_vietnamese_diacritics(query)
        if _is_explicit_nonlegal_task(query, unaccented_query, self.scope):
            return RouteDecision(
                query_id=query_id,
                route=Route.NON_LEGAL,
                action=Action.GENERAL_CHAT,
                route_reason=RouteReason.NON_LEGAL_NO_LEGAL_INTENT,
                as_of_date=as_of_date,
            )
        # "Inside" keeps the v5 HNGD signals and adds the G1-G3 terms of legal_scope.yaml.
        inside_terms = _HNGD_TERMS + self.scope.in_scope_terms
        hngd_match = (
            _has_any_term(query, unaccented_query, inside_terms)
            or bool(_HNGD_CONTEXTUAL_SIGNAL.search(query))
            or bool(_HNGD_CONTEXTUAL_SIGNAL_UNACCENTED.search(unaccented_query))
            or bool(_HNGD_DOMESTIC_VIOLENCE_PROTECTIVE_SIGNAL.search(query))
            or bool(_HNGD_DOMESTIC_VIOLENCE_PROTECTIVE_SIGNAL_UNACCENTED.search(unaccented_query))
            or _has_contextual_hngd_signal(query, unaccented_query)
        )
        # A negated family-scope phrase used to clarify that a different
        # dispute is unrelated must not turn that dispute into an HNGD query.
        without_negated_hngd = _NEGATED_HNGD_SCOPE.sub(" ", query)
        if without_negated_hngd != query and not _has_any_term(
            without_negated_hngd,
            strip_vietnamese_diacritics(without_negated_hngd),
            inside_terms,
        ):
            hngd_match = False
        scope_query = _BELOW_CRIMINAL_THRESHOLD.sub(" ", query)
        scope_unaccented = strip_vietnamese_diacritics(scope_query)
        outside_match = _has_any_term(scope_query, scope_unaccented, self.scope.excluded_terms)
        explicit_legal = _has_any_term(query, unaccented_query, _LEGAL_SIGNALS) or bool(
            _LEGAL_CITATION.search(query)
            or _LEGAL_CITATION.search(unaccented_query)
            or _LEGAL_DOCUMENT_REFERENCE.search(query)
            or _LEGAL_DOCUMENT_REFERENCE.search(unaccented_query)
            or _CONTEXTUAL_LEGAL_SIGNAL.search(query)
            or _CONTEXTUAL_LEGAL_SIGNAL_UNACCENTED.search(unaccented_query)
        )
        family_relation_context = _has_any_term(
            query,
            unaccented_query,
            ("vợ", "chồng", "vợ chồng", "hôn nhân", "ly hôn", "ly dị", "ly thân",
             "con nuôi", "con riêng", "bố dượng", "mẹ kế"),
        )
        property_context = _has_any_term(
            query,
            unaccented_query,
            ("tài sản", "lương", "lao động", "vốn góp", "quyền sử dụng đất",
             "thừa kế", "di sản"),
        )
        spouse_death_context = (
            _has_any_term(query, unaccented_query, ("vợ", "chồng"))
            and _has_any_term(query, unaccented_query, ("mất", "chết", "qua đời", "từ trần"))
            and _has_any_term(
                query,
                unaccented_query,
                ("nhà", "đất", "tài sản", "di sản", "thừa kế", "để lại", "đứng tên"),
            )
        )
        spouse_marital_property_issue = _has_any_term(
            query,
            unaccented_query,
            (
                "tài sản chung", "tài sản riêng", "chế độ tài sản",
                "tài sản của vợ chồng", "tài sản vợ chồng",
                "phần tài sản của vợ", "phần tài sản của chồng",
                "nhà đứng tên", "đất đứng tên", "có được ở tiếp",
                "quyền của người vợ", "quyền của người chồng",
            ),
        )
        if spouse_death_context and spouse_marital_property_issue:
            hngd_match = True
        hngd_property_context = (
            (family_relation_context and property_context)
            or _has_any_term(query, unaccented_query, ("thời kỳ hôn nhân",))
            or (
                _has_any_term(query, unaccented_query, ("tài sản chung",))
                and _has_any_term(query, unaccented_query, ("quyền sử dụng đất",))
            )
        )
        independent_outside_topic = self._has_separate_excluded_request(scope_query, scope_unaccented)
        if (
            _CRIMINAL_SENTENCING_QUESTION.search(scope_query)
            or _CRIMINAL_SENTENCING_QUESTION.search(scope_unaccented)
        ):
            outside_match = True
        elif (
            _SPOUSE_PRISON_STATUS_MODIFIER.search(query)
            and hngd_match
            and not _has_any_term(
                stripped := _SPOUSE_PRISON_STATUS_MODIFIER.sub(" ", query),
                strip_vietnamese_diacritics(stripped),
                self.scope.excluded_terms,
            )
        ):
            # In a family-law query, noting that a spouse is serving a prison
            # sentence is factual context (for example divorce procedure), not a
            # criminal-law question about offenses or sentencing.
            outside_match = False
        if hngd_match and hngd_property_context and not independent_outside_topic:
            outside_match = False
        # A statement about studying law is not itself a request for legal help.
        education_statement = bool(
            _EDUCATION_STATEMENT.search(query)
            or _EDUCATION_STATEMENT_UNACCENTED.search(unaccented_query)
        )
        has_request = bool(_EXPLICIT_QUESTION_OR_REQUEST.search(query))
        generic_legal = _has_generic_legal_dispute_signal(query, unaccented_query)
        clear_nonlegal = (education_statement and not has_request) or any(
            signal.search(text)
            for signal, text in (
                (_CLEAR_NONLEGAL_SIGNAL, query),
                (_CLEAR_NONLEGAL_SIGNAL_UNACCENTED, unaccented_query),
                (_SOCIAL_NONLEGAL_SIGNAL, query),
                (_SOCIAL_CHAT_INTENT, query),
                # Greetings are checked only against the original text and
                # only as a complete utterance. Accent folding can turn
                # "chào bán" into "chao ban", colliding with "chào bạn".
                (_GENERAL_KNOWLEDGE_SIGNAL, query),
                (_GENERAL_KNOWLEDGE_SIGNAL_UNACCENTED, unaccented_query),
                (_GENERAL_ENTERTAINMENT_SIGNAL, query),
                (_GENERAL_ENTERTAINMENT_SIGNAL_UNACCENTED, unaccented_query),
                (_GENERAL_BANKING_SIGNAL, query),
                (_GENERAL_BANKING_SIGNAL_UNACCENTED, unaccented_query),
            )
        )
        clear_nonlegal = clear_nonlegal or any(
            pattern.search(text)
            for pattern, text in zip(
                _PRACTICAL_NONLEGAL_INTENTS + _PRACTICAL_NONLEGAL_INTENTS_UNACCENTED,
                (query,) * len(_PRACTICAL_NONLEGAL_INTENTS)
                + (unaccented_query,) * len(_PRACTICAL_NONLEGAL_INTENTS_UNACCENTED),
            )
        )
        clear_nonlegal = clear_nonlegal or any(
            pattern.search(text)
            for pattern, text in zip(
                _DAILY_NONLEGAL_INTENTS + _DAILY_NONLEGAL_INTENTS_UNACCENTED,
                (query,) * len(_DAILY_NONLEGAL_INTENTS)
                + (unaccented_query,) * len(_DAILY_NONLEGAL_INTENTS_UNACCENTED),
            )
        )
        # Step 1 (Safety precedence): Never let a clear non-legal / chat phrase
        # suppress a genuine legal question or out-of-scope legal query. Bare
        # incidental mentions inside non-legal prompts (for example, a poem
        # "about divorce") remain general chat.
        has_legal_request = outside_match or explicit_legal or (hngd_match and has_request)
        if clear_nonlegal and has_legal_request:
            return RouteDecision(
                query_id=query_id,
                route=Route.MIXED_LEGAL_SCOPE,
                action=Action.POLICY_ABSTENTION,
                route_reason=RouteReason.MIXED_LEGAL_SCOPE,
                as_of_date=as_of_date,
            )
        if clear_nonlegal and not has_legal_request:
            return RouteDecision(
                query_id=query_id,
                route=Route.NON_LEGAL,
                action=Action.GENERAL_CHAT,
                route_reason=RouteReason.NON_LEGAL_NO_LEGAL_INTENT,
                as_of_date=as_of_date,
            )
        # Step 2: Distinguish queries carrying legal/statutory/dispute intent
        # from everyday instructional/hobby questions with zero legal tokens.
        legal_intent = (
            hngd_match or outside_match or explicit_legal or generic_legal
        ) and not (education_statement and not has_request)

        if not legal_intent:
            if _has_everyday_nonlegal_framing(query, unaccented_query):
                return RouteDecision(
                    query_id=query_id,
                    route=Route.NON_LEGAL,
                    action=Action.GENERAL_CHAT,
                    route_reason=RouteReason.NON_LEGAL_NO_LEGAL_INTENT,
                    as_of_date=as_of_date,
                )
            return RouteDecision(
                query_id=query_id,
                route=Route.LEGAL_SCOPE_UNCERTAIN,
                action=Action.LEGAL_RETRIEVAL,
                route_reason=RouteReason.LEGAL_SCOPE_UNCERTAIN,
                as_of_date=as_of_date,
            )
        if hngd_match and outside_match:
            # D-21 rule 3: refuse only a separate request about an excluded field; an
            # intertwined question goes to retrieval and the Confidence Filter (FR1.5).
            if independent_outside_topic:
                return RouteDecision(
                    query_id=query_id,
                    route=Route.MIXED_LEGAL_SCOPE,
                    action=Action.POLICY_ABSTENTION,
                    route_reason=RouteReason.MIXED_LEGAL_SCOPE,
                    as_of_date=as_of_date,
                )
            return RouteDecision(
                query_id=query_id,
                route=Route.LEGAL_SCOPE_UNCERTAIN,
                action=Action.LEGAL_RETRIEVAL,
                route_reason=RouteReason.LEGAL_SCOPE_UNCERTAIN,
                as_of_date=as_of_date,
            )
        if hngd_match:
            return RouteDecision(
                query_id=query_id,
                route=Route.LEGAL_HNGD,
                action=Action.LEGAL_RETRIEVAL,
                route_reason=RouteReason.HNGD_DOMAIN_MATCH,
                as_of_date=as_of_date,
            )
        if outside_match:
            return RouteDecision(
                query_id=query_id,
                route=Route.LEGAL_OUT_OF_SCOPE,
                action=Action.POLICY_ABSTENTION,
                route_reason=RouteReason.LEGAL_OUT_OF_SCOPE_MATCH,
                as_of_date=as_of_date,
            )
        return RouteDecision(
            query_id=query_id,
            route=Route.LEGAL_SCOPE_UNCERTAIN,
            action=Action.LEGAL_RETRIEVAL,
            route_reason=RouteReason.LEGAL_SCOPE_UNCERTAIN,
            as_of_date=as_of_date,
        )

