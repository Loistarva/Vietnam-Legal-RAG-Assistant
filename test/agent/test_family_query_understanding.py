"""Author-created Dev examples; no Test set or live model is read."""
import json

import pytest

from agent.query_understanding import understand_family_query
from agent.router.adapter import RuleRouterAdapter

pytestmark = pytest.mark.req("FR2.3")

CASES = [
    ("Tôi ngoại tình thì chia tài sản như nào", "family_property_fault"),
    ("Toi ngoai tinh thi chia tai san nhu nao", "family_property_fault"),
    ("Chồng tôi có bồ thì tôi có được chia nhiều tài sản hơn không?", "family_property_fault"),
    ("Ngoại tình có bị mất hết tài sản không?", "family_property_fault"),
    ("Vợ cặp bồ có được chia nhà không?", "family_property_fault"),
    ("Tôi bị cắm sừng thì chia đất thế nào?", "family_property_fault"),
    ("Vợ chồng tôi chia nhà thế nào?", "family_property"),
    ("Ly hôn thì tài sản riêng xử lý sao?", "family_property"),
    ("Chồng tôi không cho gặp con thì sao?", "child_custody"),
    ("Vợ tôi muốn giành con sau ly hôn", "child_custody"),
    ("Chong toi khong cho tham con", "child_custody"),
    ("Bố không gửi tiền nuôi con thì làm sao?", "child_support"),
    ("Chồng tôi không gửi tiền nuôi con thì phải làm sao?", "child_support"),
    ("Chồng cũ trốn cấp dưỡng thì tôi phải làm sao?", "child_support"),
    ("Sống chung như vợ chồng nhưng chưa làm giấy kết hôn", "marriage_registration"),
    ("Chua dang ky ket hon thi sao?", "marriage_registration"),
    ("Chồng đánh tôi thì phải làm sao?", "domestic_violence"),
    ("Vợ bị bạo hành trong gia đình", "domestic_violence"),
    ("Chồng không chịu ký đơn thì có ly hôn được không?", "divorce"),
    ("Tôi muốn ly dị chồng nhưng chồng không đồng ý", "divorce"),
    ("Toi muon li hon nhung vo khong dong y", "divorce"),
]


@pytest.mark.parametrize("query,intent", CASES)
def test_colloquial_query_preserves_user_text_and_has_bounded_search_hints(query, intent):
    plan = understand_family_query(query)
    assert plan.intent == intent
    assert plan.retrieval_query.startswith(query + " ")
    assert len(plan.retrieval_query) <= len(query) + 321
    trace = plan.trace()
    assert trace["search_count"] == 1 and trace["applied"]
    assert query not in json.dumps(trace, ensure_ascii=False)
    assert len(trace["original_query_sha256"]) == 64


@pytest.mark.parametrize("query", [
    "Chia tài sản công ty khi giải thể như thế nào?",
    "Tôi ngoại tình rồi", "Chia tay người yêu có đòi lại quà được không?",
    "Bố chồng đi khám bệnh", "Chia nhà trong game như nào?", "Dự báo thời tiết hôm nay",
    "Câu hỏi không liên quan hôn nhân: chia tài sản công ty",
    "Chúng tôi không phải vợ chồng, chia tài sản góp vốn ra sao?",
    "Chống bạo hành trẻ em ở trường như thế nào?",
])
def test_insufficient_or_explicitly_nonmarital_context_is_not_expanded(query):
    plan = understand_family_query(query)
    assert plan.intent is None and plan.retrieval_query == query


def test_router_promotion_is_interactive_only_and_does_not_change_frozen_router():
    query = CASES[0][0]
    old = RuleRouterAdapter().route(query=query, query_id="DEV_COLLOQUIAL_001", as_of_date="2026-12-06")
    new = RuleRouterAdapter(understand_family=True).route(query=query, query_id="DEV_COLLOQUIAL_001", as_of_date="2026-12-06")
    assert old.router_route == "LEGAL_SCOPE_UNCERTAIN"
    assert new.router_route == "LEGAL_HNGD" and new.route == "LEGAL_IN_SCOPE"
    assert new.action == old.action == "LEGAL_RETRIEVAL"
    assert new.policy_version.endswith("+family_query_v1")
    assert RuleRouterAdapter().route(query=query, query_id="DEV_COLLOQUIAL_001", as_of_date="2026-12-06") == old


@pytest.mark.parametrize("query,expected_route", [
    ("Xin chào", "NON_LEGAL"),
    ("Vừa hướng dẫn ly hôn vừa tư vấn trốn thuế thu nhập doanh nghiệp", "MIXED_LEGAL_SCOPE"),
    ("Mức phạt tù khi chồng ngoại tình phạm tội hình sự là bao nhiêu?", "LEGAL_OUT_OF_SCOPE"),
])
def test_understanding_does_not_override_policy_decisions(query, expected_route):
    kwargs = dict(query=query, query_id="DEV_GUARD_001", as_of_date="2026-12-06")
    old = RuleRouterAdapter().route(**kwargs)
    new = RuleRouterAdapter(understand_family=True).route(**kwargs)
    assert old.router_route == expected_route
    assert new == old
