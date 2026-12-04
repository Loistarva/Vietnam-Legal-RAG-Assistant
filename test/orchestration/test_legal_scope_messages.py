"""Refusal messages read the scope from configs/legal_scope.yaml (SRS 2.4.0 section 1.2, D-21, FR1.4-AC2)."""
from __future__ import annotations

import pytest
import yaml

from orchestration.response_builder import (
    LEGAL_SCOPE_CONFIG,
    MIXED_SCOPE_MESSAGE,
    OUT_OF_SCOPE_MESSAGE,
    REFUSAL_SCOPE_TEXT,
    load_refusal_scope_text,
    policy_abstention_fields,
)
from schemas.models import RouteDecision

SCOPE_PHRASES = ("hôn nhân và gia đình", "hộ tịch", "dân sự")


@pytest.mark.req("FR1.4-AC2")
@pytest.mark.parametrize(("route", "expected"), [
    ("LEGAL_OUT_OF_SCOPE", OUT_OF_SCOPE_MESSAGE),
    ("MIXED_REVIEW", MIXED_SCOPE_MESSAGE),
])
def test_policy_refusals_state_the_g1_to_g3_scope(route, expected):
    decision = RouteDecision(route=route, reason_code="LEGAL_OUT_OF_SCOPE_MATCH", action="POLICY_ABSTENTION",
                             policy_version="rule_router_v5", explanation="test")
    fields = policy_abstention_fields(decision)
    assert (fields["status"], fields["error_code"]) == ("ABSTAIN", "ROUTE_POLICY")
    assert fields["abstention_message"] == expected
    message = expected.lower()
    assert all(phrase in message for phrase in SCOPE_PHRASES)
    assert "chỉ hỗ trợ" not in message


def test_scope_text_comes_from_the_shared_config():
    data = yaml.safe_load(LEGAL_SCOPE_CONFIG.read_text(encoding="utf-8"))
    assert REFUSAL_SCOPE_TEXT == " ".join(data["refusal_scope_text"].split())
    assert REFUSAL_SCOPE_TEXT in OUT_OF_SCOPE_MESSAGE and REFUSAL_SCOPE_TEXT in MIXED_SCOPE_MESSAGE


@pytest.mark.parametrize("content", ["scope_version: legal_scope_v1\n", "refusal_scope_text: '  '\n", "- a\n"])
def test_missing_scope_text_fails_loudly(tmp_path, content):
    path = tmp_path / "legal_scope.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="refusal_scope_text"):
        load_refusal_scope_text(path)
