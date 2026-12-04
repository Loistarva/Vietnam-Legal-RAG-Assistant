"""Refusal messages read the scope from configs/legal_scope.yaml (SRS 2.4.0 section 1.2, D-21, FR1.4-AC2)."""
from __future__ import annotations

import pytest
import yaml

from agent.router.rule_router import CLASSIFIER_VERSION
from orchestration.response_builder import (
    LEGAL_SCOPE_CONFIG,
    MIXED_SCOPE_MESSAGE,
    OUT_OF_SCOPE_MESSAGE,
    REFUSAL_SCOPE_TEXT,
    load_refusal_scope_text,
    policy_abstention_fields,
)
from schemas.models import RouteDecision

G1_TO_G3_PHRASES = ("hôn nhân và gia đình", "hộ tịch", "dân sự", "thừa kế")
SCOPE = yaml.safe_load(LEGAL_SCOPE_CONFIG.read_text(encoding="utf-8"))


def _flat(text: str) -> str:
    return " ".join(text.split())


@pytest.mark.req("FR1.4-AC2")
@pytest.mark.parametrize(("route", "expected"), [
    ("LEGAL_OUT_OF_SCOPE", OUT_OF_SCOPE_MESSAGE),
    ("MIXED_REVIEW", MIXED_SCOPE_MESSAGE),
])
def test_policy_refusals_state_the_scope_of_the_active_router(route, expected):
    decision = RouteDecision(route=route, reason_code="LEGAL_OUT_OF_SCOPE_MATCH", action="POLICY_ABSTENTION",
                             policy_version=CLASSIFIER_VERSION, explanation="test")
    fields = policy_abstention_fields(decision)
    assert (fields["status"], fields["error_code"]) == ("ABSTAIN", "ROUTE_POLICY")
    assert fields["abstention_message"] == expected
    assert expected.endswith(REFUSAL_SCOPE_TEXT)


@pytest.mark.req("FR1.4-AC2")
def test_router_v5_keeps_the_marriage_and_family_scope():
    """Dev 4 review of #87: Router v5 still refuses inheritance, so the message must not announce it."""
    assert CLASSIFIER_VERSION != SCOPE["refusal_scope_router"], "Router v6 is active: drop this test"
    assert REFUSAL_SCOPE_TEXT == _flat(SCOPE["refusal_scope_text_before_rollout"])
    assert "thừa kế" not in OUT_OF_SCOPE_MESSAGE.lower() and "thừa kế" not in MIXED_SCOPE_MESSAGE.lower()


@pytest.mark.req("FR1.4-AC2")
def test_rollout_router_announces_g1_to_g3():
    text = load_refusal_scope_text(router_version=SCOPE["refusal_scope_router"]).lower()
    assert text == _flat(SCOPE["refusal_scope_text"]).lower()
    assert all(phrase in text for phrase in G1_TO_G3_PHRASES)
    assert "chỉ hỗ trợ" not in text


def test_unknown_router_version_fails_instead_of_keeping_the_old_scope():
    """A Router v6 released under another name must not silently keep the marriage-and-family sentence."""
    with pytest.raises(ValueError, match="rule_router_v6_1"):
        load_refusal_scope_text(router_version="rule_router_v6_1")


ROUTERS = "refusal_scope_routers_before_rollout: [r5]\n"


@pytest.mark.parametrize(("content", "missing"), [
    ("scope_version: legal_scope_v1\n", "refusal_scope_router"),
    ("refusal_scope_router: r6\n", "refusal_scope_routers_before_rollout"),
    ("refusal_scope_router: r6\n" + ROUTERS + "refusal_scope_text_before_rollout: '  '\n",
     "refusal_scope_text_before_rollout"),
    ("refusal_scope_router: r5\n" + ROUTERS + "refusal_scope_text_before_rollout: a\n", "refusal_scope_text"),
    ("- a\n", "refusal_scope_text"),
])
def test_missing_scope_fields_fail_loudly(tmp_path, content, missing):
    path = tmp_path / "legal_scope.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=rf"thiếu {missing}$"):
        load_refusal_scope_text(path, router_version="r5")
