"""Router v6 on the D-21 scope (SRS 2.4.0: FR1.3-AC2, FR1.4-AC1, FR1.6; D-21 routing rules 1-4).

Reads the tracked Dev v2 drafts and negative set v2 only; Test v2 is never opened (D-12, D-22).
"""
from __future__ import annotations

import collections
import json
from pathlib import Path

import pytest

from agent.router.legal_scope import default_scope_version
from agent.router.rule_router import Action, Route, RouteReason, RuleRouter

ROOT = Path(__file__).resolve().parents[2]
DEV_V2 = ROOT / "data/staging/benchmark_v2_20261201/drafts"
NEGATIVE_V2 = ROOT / "evaluation/negative_set/dev_negative_queries_v2.jsonl"
ROUTER = RuleRouter()


def _rows(path: Path) -> dict[str, dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    return {row["id"]: row for row in rows}


DEV_POSITIVE = _rows(DEV_V2 / "dev_positive.jsonl")
DEV_NEGATIVE = {**_rows(NEGATIVE_V2), **_rows(DEV_V2 / "dev_negative.jsonl")}

# SRS 2.4.0 FR1.4-AC1: excluded-field questions labelled by their authors, not by router keywords.
FR1_4_AC1_IDS = (
    [f"NEG_DEV_{number:03d}" for number in range(7, 13)]
    + [f"V2_DEV_NEG_{number:03d}" for number in (1, 2, 3, 4, 5, 17, 21)]
)
# D-21 spec section 4.1 step 2: legal questions the v5 non-legal heuristic used to swallow (FR1.6).
FR1_6_IDS = (
    "V2_DEV_POS_014", "V2_DEV_POS_022", "V2_DEV_POS_028", "V2_DEV_POS_033", "V2_DEV_POS_139",
    "V2_DEV_POS_143", "V2_DEV_POS_252", "V2_DEV_POS_266", "V2_DEV_NEG_046",
)


@pytest.mark.req("FR1.3-AC2")
def test_at_most_fifteen_dev_v2_positive_questions_are_blocked():
    assert len(DEV_POSITIVE) == 300
    blocked = collections.defaultdict(list)
    for row_id, row in DEV_POSITIVE.items():
        decision = ROUTER.route(row["question"], query_id=row_id)
        if decision.action not in (Action.LEGAL_RETRIEVAL, Action.FAST_PATH):
            blocked[row["domain_group"]].append(f"{row_id}:{decision.route.value}")
    print("FR1.3-AC2 blocked by domain_group:", {group: len(ids) for group, ids in sorted(blocked.items())})
    assert sum(map(len, blocked.values())) <= 15, dict(blocked)


@pytest.mark.req("FR1.4-AC1")
@pytest.mark.parametrize("row_id", FR1_4_AC1_IDS)
def test_excluded_field_questions_are_refused_by_the_router(row_id):
    row = DEV_NEGATIVE[row_id]
    assert row["expected_route"] in ("legal_out_of_scope", "LEGAL_OUT_OF_SCOPE")
    decision = ROUTER.route(row["question"], query_id=row_id)
    assert (decision.route, decision.action) == (Route.LEGAL_OUT_OF_SCOPE, Action.POLICY_ABSTENTION)
    assert decision.route_reason == RouteReason.LEGAL_OUT_OF_SCOPE_MATCH


@pytest.mark.req("FR1.6-AC1")
@pytest.mark.parametrize("row_id", FR1_6_IDS)
def test_legal_signal_wins_over_the_nonlegal_heuristic(row_id):
    row = DEV_POSITIVE.get(row_id) or DEV_NEGATIVE[row_id]
    decision = ROUTER.route(row["question"], query_id=row_id)
    assert decision.route == Route.LEGAL_HNGD
    assert decision.action == Action.LEGAL_RETRIEVAL


@pytest.mark.parametrize("query", [
    "Giúp tôi lập lịch học Python trong hai tuần, mỗi ngày khoảng ba mươi phút.",
    "Lên lịch hai ngày tham quan ở Đà Nẵng cho tôi.",
    "Lập cho tôi lịch tự học tiếng Hàn trong sáu tuần, dành khoảng nửa giờ mỗi ngày.",
    "Viết đoạn mã Python đảo ngược một chuỗi ký tự.",
    "Viết giúp tôi chương trình tính tổng các số chẵn.",
])
def test_everyday_planning_and_coding_requests_stay_general_chat(query):
    decision = ROUTER.route(query)
    assert (decision.route, decision.action) == (Route.NON_LEGAL, Action.GENERAL_CHAT)


@pytest.mark.parametrize("query", [
    # G3: inheritance, wills, loans, deposits, leases, sale contracts.
    "Chồng mất không để lại di chúc. Phần di sản của chồng sẽ được chia theo hàng thừa kế nào?",
    "Lập di chúc để lại nhà đất cần điều kiện gì?",
    "Cho vay tiền không có giấy tờ có đòi được không?",
    "Thuê nhà mà chủ nhà không trả tiền cọc thì làm sao?",
    "Người mua nhà đã đặt cọc nhưng bên bán không ký hợp đồng mua bán thì xử lý thế nào?",
    # G1/G2: civil status, residence, notarisation.
    "Thủ tục đăng ký thường trú cho con ở nhà ông bà thế nào?",
    "Tôi muốn công chứng hợp đồng mua bán nhà thì cần giấy tờ gì?",
])
def test_g1_to_g3_questions_are_in_scope(query):
    decision = ROUTER.route(query)
    assert (decision.route, decision.action) == (Route.LEGAL_HNGD, Action.LEGAL_RETRIEVAL)


@pytest.mark.parametrize("query", [
    "Chia tài sản khi ly hôn và nghĩa vụ kê khai thuế thu nhập cá nhân",
    "Ly hôn chia tài sản, đồng thời hỏi thủ tục thành lập doanh nghiệp tư nhân thế nào?",
    "Một người muốn ly hôn, đồng thời yêu cầu xác định nghĩa vụ thuế phát sinh từ việc chuyển nhượng "
    "tài sản chung; cần áp dụng những quy định nào?",
])
def test_rule_3_separate_excluded_request_is_mixed(query):
    decision = ROUTER.route(query)
    assert (decision.route, decision.action) == (Route.MIXED_LEGAL_SCOPE, Action.POLICY_ABSTENTION)


@pytest.mark.parametrize("query", [
    "Vợ chồng mang thai hộ, bệnh viện lưu trữ phôi sai quy trình; cần áp dụng Hôn nhân gia đình và khám chữa bệnh?",
    "Sau khi cha mẹ ly hôn, họ bất đồng về việc cho con đi du học ở nước ngoài; cần áp dụng quy định nào?",
    # "không phản đối" is a negation inside the clause, not a question about land administration.
    "So sánh cách thực tiễn xét xử đánh giá yếu tố biết rõ và không phản đối trong hai vụ việc: cha mẹ chồng "
    "để vợ chồng con kê khai sổ đỏ, xây nhà không khiếu nại với trường hợp người vợ biết chồng bán nhà đất chung?",
])
def test_rule_3_intertwined_excluded_field_goes_to_retrieval(query):
    decision = ROUTER.route(query)
    assert decision.route in (Route.LEGAL_SCOPE_UNCERTAIN, Route.LEGAL_HNGD)
    assert decision.action == Action.LEGAL_RETRIEVAL


def test_administrative_sanction_wording_is_not_a_criminal_law_signal():
    query = ("Hành vi bạo lực gia đình chưa đến mức truy cứu trách nhiệm hình sự thì bị xử phạt "
             "vi phạm hành chính như thế nào?")
    decision = ROUTER.route(query)
    assert decision.action == Action.LEGAL_RETRIEVAL
    criminal = ROUTER.route("Người chồng đánh vợ gây thương tích thì bị truy cứu trách nhiệm hình sự tội gì?")
    assert criminal.action == Action.POLICY_ABSTENTION


def test_policy_version_records_router_and_scope_versions():
    canonical = ROUTER.route("Điều kiện kết hôn là gì?", query_id="HN_001").to_canonical()
    assert canonical.policy_version == f"rule_router_v6+{default_scope_version()}"


def test_router_fails_loudly_without_a_valid_scope_file(tmp_path):
    with pytest.raises(ValueError, match="Cannot read legal scope file"):
        RuleRouter(scope_path=tmp_path / "missing.yaml")
    broken = tmp_path / "legal_scope.yaml"
    broken.write_text("scope_version: x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="srs_version"):
        RuleRouter(scope_path=broken)


@pytest.mark.req("FR1.1-AC2")
@pytest.mark.req("FR1.6-AC1")
@pytest.mark.parametrize("query", [
    "Hi", "Hello", "hey", "good morning", "good afternoon", "good evening",
    "How are you?", "what's up", "what’s up", "nice to meet you", "Thank you",
    "Thanks", "sorry", "Bye", "goodbye", "see you", "ok", "okay", "yes", "no",
    "test", "testing", "alo", "chào", "xin chào", "chào bạn", "chào ad", "cảm ơn", "tạm biệt",
    "  HELLO!!!  ", "  How   are\t you?! ",
    "Ba mẹ ly hôn năm 2010, lúc đó con 2 tuổi, vậy bây giờ con bao nhiêu tuổi?",
    "Ba me ly hon nam 2010, luc do con 2 tuoi, vay bay gio con bao nhieu tuoi?",
    "1 + 1 bằng bao nhiêu?", "8 / 2 = ?", "5 x 3 bằng bao nhiêu?",
    "Hai vợ chồng có 10 quả táo chia đôi mỗi người mấy quả?",
    "Viết code Python tính tuổi của con khi ba mẹ ly hôn.",
    "Kể chuyện hai vợ chồng đi du lịch.", "Thời tiết hôm nay thế nào?",
    "What's the weather today?", "Tell me a joke.",
])
def test_explicit_nonlegal_tasks_exit_before_legal_scope(query):
    decision = ROUTER.route(query, query_id="nonlegal", as_of_date="2026-12-06")
    assert (decision.route, decision.action) == (Route.NON_LEGAL, Action.GENERAL_CHAT)
    canonical = decision.to_canonical()
    assert canonical.route == canonical.router_route == "NON_LEGAL"
    assert canonical.as_of_date == "2026-12-06"


@pytest.mark.req("FR1.6-AC1")
@pytest.mark.parametrize("query", [
    "Nam bao nhiêu tuổi thì được kết hôn?", "Nam bao nhiêu tuổi thì kết hôn?",
    "Nam mấy tuổi thì kết hôn?", "Nữ mấy tuổi lấy chồng?", "Mấy tuổi mới cưới nhau?",
    "Nam bao nhieu tuoi thi duoc ket hon?",
    "Con dưới 36 tháng tuổi khi ly hôn giao cho ai nuôi?",
    "Con dưới 36 tháng tuổi giao cho ai trực tiếp nuôi khi ly hôn?",
    "Chồng góp 500 triệu, vợ góp 300 triệu thì chia tài sản khi ly hôn thế nào?",
    "Hello, nam bao nhiêu tuổi thì được kết hôn?",
    "Hi, thủ tục công chứng di chúc thế nào?",
    "Khi ly hôn thì nợ chung được chia thế nào?",
    "Theo Hiến pháp, quyền kết hôn được quy định thế nào?",
    "Con mấy tuổi được nhận làm con nuôi?",
    "Trẻ em bao nhiêu tuổi thì phải chịu trách nhiệm?",
    "Tỷ giá dùng để tính nghĩa vụ cấp dưỡng thế nào?",
    "1 + 1 bằng bao nhiêu theo quy định về chia tài sản chung?",
    "Vợ chồng ly hôn mấy năm rồi thì được kết hôn lại?",
    "Tính tuổi thành niên theo Bộ luật dân sự thế nào?",
])
def test_legal_intent_is_not_suppressed_by_social_age_or_numeric_words(query):
    decision = ROUTER.route(query)
    assert (decision.route, decision.action) == (Route.LEGAL_HNGD, Action.LEGAL_RETRIEVAL)


@pytest.mark.req("FR1.4-AC1")
@pytest.mark.parametrize("query", [
    "Hello, trách nhiệm hình sự khi lập trình phát tán mã độc là gì?",
    "Thanks, dùng chất cấm trong thể thao bị phạt thế nào?",
])
def test_social_prefix_does_not_bypass_excluded_legal_policy(query):
    assert ROUTER.route(query).route == Route.LEGAL_OUT_OF_SCOPE


@pytest.mark.req("FR1.6-AC1")
@pytest.mark.parametrize("query", [
    "nợ", "thì", "khi", "hiến", "xyzzy", "How can I divorce?",
    "Quyền của người hiến noãn được quy định thế nào?",
    "Vợ chồng ly hôn ngày 1/1/2020 thì sao?",
    "Con bao nhiêu tuổi thì hỏi ý kiến khi ba mẹ ly hôn?",
    "Tell me the legal liability for Python code.",
    "1 + 1 bằng bao nhiêu? Ngoài ra tôi muốn ly hôn.",
    "Kể chuyện vui. Tôi xin ly hôn được không?",
])
def test_unknown_or_legal_words_are_not_english_social_substrings(query):
    assert ROUTER.route(query).route != Route.NON_LEGAL
