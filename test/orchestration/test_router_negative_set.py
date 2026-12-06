"""Real router + mock pipeline on the Dev negative set v2 (FR1.1-AC2, FR1.4, FR1.6-AC1, FR1.9-AC2).

Read-only use of ``evaluation/negative_set/dev_negative_queries_v2.jsonl``; no retrieval service or model."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from orchestration.ask_service import AskService, RuleRouterAdapter
from orchestration.events import ListEventSink
from orchestration.fakes import FixtureSource, ScriptedGenerator, build_mock_pipeline
from orchestration.response_builder import STANDARD_DISCLAIMER
from schemas.models import AskRequest
from orchestration.response_builder import REFUSAL_SCOPE_TEXT

ROOT = Path(__file__).resolve().parents[2]
NEGATIVE_SET = ROOT / "evaluation" / "negative_set" / "dev_negative_queries_v2.jsonl"
ROWS = [json.loads(line) for line in NEGATIVE_SET.read_text(encoding="utf-8").splitlines() if line.strip()]


# D-21 (SRS 2.4.0) moved these rows into scope; the data file keeps its original labels.
D21_RELABELS = json.loads((ROOT / "evaluation/router_holdout/d21_scope_relabels.json").read_text(encoding="utf-8"))["rows"]


def by_label(label: str) -> list[dict]:
    return [row for row in ROWS if row["label"] == label and row["id"] not in D21_RELABELS]


def run(query: str):
    source, generator = FixtureSource(), ScriptedGenerator()
    service = AskService(RuleRouterAdapter(), build_mock_pipeline(source=source, generator=generator),
                         sink=ListEventSink(), today=lambda: date(2026, 11, 30))
    return service.run(AskRequest(query=query)), source, generator


def assert_disclaimer_once(response) -> None:
    assert response.disclaimer == STANDARD_DISCLAIMER
    for text in (response.answer, response.abstention_message):
        assert STANDARD_DISCLAIMER not in (text or "")


def test_negative_set_groups_have_the_sizes_the_srs_counts():
    counts = {label: sum(row["label"] == label for row in ROWS) for label in ("non_legal", "legal_out_of_scope")}
    assert counts == {"non_legal": 6, "legal_out_of_scope": 8}
    assert [row["id"] for row in ROWS if row["id"] in D21_RELABELS] == ["NEG_DEV_025"]


@pytest.mark.req("FR1.4-AC1")
def test_inheritance_question_relabeled_by_d21_goes_to_retrieval():
    """NEG_DEV_025 (chia di sản theo hàng thừa kế) is G3 under D-21, so the router must not refuse it."""
    row = next(row for row in ROWS if row["id"] == "NEG_DEV_025")
    outcome, source, generator = run(row["question"])
    assert outcome.route.router_route == "LEGAL_HNGD"
    assert outcome.response.error_code != "ROUTE_POLICY"
    assert source.calls == 1


@pytest.mark.req("FR1.1-AC2")
@pytest.mark.req("FR1.9-AC2")
@pytest.mark.parametrize("row", by_label("non_legal"), ids=lambda row: row["id"])
def test_non_legal_negative_questions_get_static_reply_without_retrieval_or_llm(row):
    outcome, source, generator = run(row["question"])
    response = outcome.response
    assert (response.route, response.status, response.grounding_status) == ("NON_LEGAL", "SUCCESS", "NOT_RUN")
    assert response.citations == [] and response.evidence == []
    assert (source.calls, generator.calls) == (0, 0)
    assert {event.stage for event in outcome.events} == {"router", "response"}
    assert_disclaimer_once(response)


@pytest.mark.req("FR1.4-AC1")
@pytest.mark.req("FR1.4-AC2")
@pytest.mark.req("FR1.9-AC2")
@pytest.mark.parametrize("row", by_label("legal_out_of_scope"), ids=lambda row: row["id"])
def test_out_of_scope_negative_questions_abstain_without_retrieval_or_llm(row):
    outcome, source, generator = run(row["question"])
    response = outcome.response
    assert (response.route, response.status, response.error_code) == ("LEGAL_OUT_OF_SCOPE", "ABSTAIN", "ROUTE_POLICY")
    assert (source.calls, generator.calls) == (0, 0)
    message = response.abstention_message.lower()
    assert REFUSAL_SCOPE_TEXT.lower() in message
    assert_disclaimer_once(response)


@pytest.mark.req("FR1.6-AC1")
def test_greeting_with_legal_question_takes_the_legal_branch():
    outcome, source, generator = run("Chào bạn, cho hỏi tuổi kết hôn của nữ là bao nhiêu?")
    assert outcome.route.router_route == "LEGAL_HNGD"
    assert outcome.response.route == "LEGAL_IN_SCOPE"
    assert source.calls == 1 and generator.calls == 1


@pytest.mark.req("FR1.1-AC2")
@pytest.mark.req("FR1.9-AC2")
@pytest.mark.parametrize("query", [
    "Hi", "Hello", "How are you?", "Thank you", "Bye",
    "1 + 1 bằng bao nhiêu?",
    "Ba mẹ ly hôn năm 2010, lúc đó con 2 tuổi, vậy bây giờ con bao nhiêu tuổi?",
    "Hai vợ chồng có 10 quả táo chia đôi mỗi người mấy quả?",
])
def test_social_and_puzzle_requests_never_call_retrieval_or_generator(query):
    outcome, source, generator = run(query)
    response = outcome.response
    assert (response.route, response.status, response.grounding_status) == ("NON_LEGAL", "SUCCESS", "NOT_RUN")
    assert (source.calls, generator.calls) == (0, 0)
    assert response.evidence == response.citations == []
    assert {event.stage for event in outcome.events} == {"router", "response"}
    assert_disclaimer_once(response)
