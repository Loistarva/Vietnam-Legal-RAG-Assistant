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


@pytest.mark.parametrize("query", [
    "Chủ tịch nước Việt Nam hiện nay là ai?",
    "Tổng thống nước Việt Nam dân chủ cộng hòa là ai?",
    "Thủ tướng Nhật Bản là ai",
    "Ai là người phát minh ra bóng đèn?",
    "Dân số Việt Nam bao nhiêu người?",
    "Năm 1945 có sự kiện gì?",
    "chu tich nuoc viet nam hien nay la ai",
])
def test_v6_1_general_fact_questions_are_general_chat(query):
    decision = ROUTER.route(query)
    assert (decision.route, decision.action) == (Route.NON_LEGAL, Action.GENERAL_CHAT)
    assert decision.route_reason == RouteReason.NON_LEGAL_NO_LEGAL_INTENT


@pytest.mark.parametrize("query", [
    "Tôi và vợ ly hôn, người nhận quyền tài sản là ai?",
    "Người giám hộ của con tôi là ai khi bố mẹ đều mất?",
    "Người thừa kế hàng thứ nhất là ai?",
    "Sau ly hôn ai là người được nuôi con dưới 36 tháng tuổi?",
    "Người đại diện theo pháp luật của con chưa thành niên là ai?",
    "Ai là người có thẩm quyền đăng ký kết hôn có yếu tố nước ngoài?",
    "Người có thẩm quyền quyết định cho nhập quốc tịch Việt Nam là ai, có phải Chủ tịch nước không?",
    "Bố tôi mất, người được hưởng di sản là ai?",
])
def test_v6_1_legal_who_questions_still_go_to_retrieval(query):
    decision = ROUTER.route(query)
    assert decision.action == Action.LEGAL_RETRIEVAL


def test_v6_1_sends_no_dev_v2_positive_question_to_general_chat():
    """The fact-question rule fires only without any legal signal; it must not block a labelled legal question."""
    general_chat = [row_id for row_id, row in DEV_POSITIVE.items()
                    if ROUTER.route(row["question"], query_id=row_id).action == Action.GENERAL_CHAT]
    assert general_chat == []


def test_policy_version_records_router_and_scope_versions():
    canonical = ROUTER.route("Điều kiện kết hôn là gì?", query_id="HN_001").to_canonical()
    assert canonical.policy_version == f"rule_router_v6_1+{default_scope_version()}"


def test_router_fails_loudly_without_a_valid_scope_file(tmp_path):
    with pytest.raises(ValueError, match="Cannot read legal scope file"):
        RuleRouter(scope_path=tmp_path / "missing.yaml")
    broken = tmp_path / "legal_scope.yaml"
    broken.write_text("scope_version: x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="srs_version"):
        RuleRouter(scope_path=broken)
