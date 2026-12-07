"""Low-confidence retry (demo fix after the Test v2 freeze): clause drop and inheritance terms."""
from __future__ import annotations

from datetime import date

import pytest

from agent.router.adapter import RuleRouterAdapter
from orchestration.ask_service import AskService
from orchestration.events import ListEventSink
from orchestration.fakes import MOCK_ANSWER, FixtureSource, ScriptedGenerator, build_mock_pipeline
from orchestration.low_confidence_retry import INTESTATE_TERMS, WILL_TERMS, expansion_terms, plan_retry
from orchestration.wiring import ServiceSettings
from schemas.models import AskRequest

ROUTER = RuleRouterAdapter()
MIXED = "Nam bao nhiêu tuổi được kết hôn và tổng thống Mỹ là ai"
WILL_STORY = ("Gia đình có 2 con nam và 2 con nữ, nam trưởng, mẹ và 1 bà (mẹ ruột của bố) còn sống, bố mất trong "
              "di chúc để 100% tài sản cho con út nữ, vậy thực tế là tỉ lệ chia tài sản của từng người là bao nhiêu")


def plan(query, **kwargs):
    return plan_retry(query, ROUTER, query_id="q_test", as_of_date="2026-12-07", **kwargs)


@pytest.mark.parametrize(("query", "kept", "dropped"), [
    (MIXED, "Nam bao nhiêu tuổi được kết hôn", ("tổng thống Mỹ là ai",)),
    ("Thủ tục ly hôn thuận tình thế nào, còn Sơn Tùng là ai?", "Thủ tục ly hôn thuận tình thế nào", ("Sơn Tùng là ai",)),
    ("Đăng ký kết hôn ở đâu, và Hồ Chí Minh sinh năm nào?", "Đăng ký kết hôn ở đâu", ("Hồ Chí Minh sinh năm nào",)),
    ("Nam bao nhiêu tuổi được kết hôn và 1 + 1 bằng bao nhiêu?", "Nam bao nhiêu tuổi được kết hôn",
     ("1 + 1 bằng bao nhiêu",)),
])
def test_general_chat_clause_is_dropped_from_a_mixed_question(query, kept, dropped):
    result = plan(query)
    assert result.kinds == ("clause_drop",)
    assert (result.answer_query, result.retrieval_query, result.dropped_clauses) == (kept, kept, dropped)


def test_inheritance_terms_are_off_by_default():
    """07/12 end-to-end check: with the terms Qwen 7B answered the 2/3 share wrongly and the Gate passed it."""
    assert plan(WILL_STORY) is None


def test_narrative_context_is_kept_and_only_retrieval_gets_the_inheritance_terms_when_enabled():
    result = plan(WILL_STORY, expand_terms=True)
    assert result.kinds == ("term_expansion",)
    assert result.answer_query == WILL_STORY and result.dropped_clauses == ()
    assert result.retrieval_query.startswith(WILL_STORY.rstrip(" .?")) and result.retrieval_query.endswith(WILL_TERMS)


@pytest.mark.parametrize(("query", "terms"), [
    ("Bố tôi mất, để lại một căn nhà. Tôi là con gái thì được hưởng bao nhiêu?", INTESTATE_TERMS),
    ("bo toi mat de lai di chuc cho em toi", WILL_TERMS),
    ("Chồng tôi qua đời, nhà đất đứng tên anh ấy chia thế nào?", INTESTATE_TERMS),
    ("Chia thừa kế theo di chúc thế nào?", None),  # already uses the statutory term
    ("Tôi bị mất bản sao giấy chứng nhận kết hôn thì đăng ký lại thế nào?", None),  # "mất" a document
])
def test_inheritance_terms_only_for_colloquial_inheritance_questions(query, terms):
    assert expansion_terms(query) == terms


@pytest.mark.parametrize("query", [
    "Ly hôn chia tài sản và thủ tục thành lập doanh nghiệp tư nhân thế nào?",  # excluded field: rule 3 stays
    "Thủ tục ly hôn thuận tình thế nào, còn Messi đá cho đội nào?",  # uncertain clause is kept, not dropped
    "Tài sản chung của vợ và chồng khi ly hôn chia thế nào",
    "Tôi và vợ ly hôn, người nhận quyền tài sản là ai?",
    "Nam phải đủ bao nhiêu tuổi để kết hôn?",
])
def test_no_retry_plan(query):
    assert plan(query) is None


class LowUnless(FixtureSource):
    """Low-confidence rows unless ``passes(query)``; records every retrieval query."""

    def __init__(self, passes):
        super().__init__()
        self.passes, self.queries = passes, []

    def fetch(self, *, query_id, query, as_of_date, metadata_filters=None):
        self.queries.append(query)
        marked = query if self.passes(query) else f"{query} [mock:low]"
        return super().fetch(query_id=query_id, query=marked, as_of_date=as_of_date, metadata_filters=metadata_filters)


def service_with(source, *, retry=True):
    generator, sink = ScriptedGenerator(), ListEventSink()
    pipeline = build_mock_pipeline(source=source, generator=generator)
    service = AskService(ROUTER, pipeline, sink=sink, today=lambda: date(2026, 12, 7), low_confidence_retry=retry)
    return service, generator, sink


def retry_events(sink):
    return [e.status for e in sink.events if e.event_type == "low_confidence_retry"]


def test_mixed_question_answers_the_legal_part_and_says_what_was_dropped():
    source = LowUnless(lambda q: "tổng thống" not in q)
    service, generator, sink = service_with(source)
    outcome = service.run(AskRequest(query=MIXED))
    response = outcome.response
    assert (response.status, response.grounding_status) == ("SUCCESS", "PASS")
    assert response.answer.startswith(MOCK_ANSWER)
    assert "“tổng thống Mỹ là ai” nằm ngoài phạm vi pháp luật" in response.answer
    assert source.queries == [MIXED, "Nam bao nhiêu tuổi được kết hôn"]
    assert "tổng thống" not in outcome.rag.prompt
    assert generator.calls == 1
    assert retry_events(sink) == ["started", "passed"]
    trace = outcome.rag.record.retrieval_trace["low_confidence_retry"]
    assert trace == {"version": "low_confidence_retry_v1", "kinds": ["clause_drop"], "dropped_clause_count": 1,
                     "passed": True}


def test_inheritance_story_stays_refused_in_the_service():
    source = LowUnless(lambda q: WILL_TERMS in q)
    service, generator, sink = service_with(source)
    response = service.run(AskRequest(query=WILL_STORY)).response
    assert (response.status, response.abstention_reason) == ("ABSTAIN", "LOW_CONFIDENCE")
    assert len(source.queries) == 1 and generator.calls == 0 and retry_events(sink) == ["skipped"]


def test_retrieval_query_reaches_retrieval_but_not_the_prompt():
    source = LowUnless(lambda q: "EXTRA_TERMS" in q)
    pipeline = build_mock_pipeline(source=source, generator=ScriptedGenerator())
    query = "Nam phải đủ bao nhiêu tuổi để kết hôn?"
    rag = pipeline.run(query_id="q_rq", query=query, as_of_date="2026-12-07", as_of_date_source="system_today",
                       retrieval_query=f"{query} EXTRA_TERMS")
    assert rag.record.grounding_status == "PASS"
    assert source.queries == [f"{query} EXTRA_TERMS"] and "EXTRA_TERMS" not in rag.prompt
    assert rag.record.retrieval_trace["retrieval_query_rewritten"] is True


def test_retry_that_stays_low_keeps_the_first_refusal():
    source = LowUnless(lambda q: False)
    service, generator, sink = service_with(source)
    outcome = service.run(AskRequest(query=MIXED))
    response = outcome.response
    assert (response.status, response.abstention_reason, response.error_code) == (
        "ABSTAIN", "LOW_CONFIDENCE", "LOW_CONFIDENCE")
    assert len(source.queries) == 2 and generator.calls == 0
    assert retry_events(sink) == ["started", "still_low"]
    assert outcome.rag.record.retrieval_trace["low_confidence_retry"]["passed"] is False


def test_no_plan_means_one_retrieval():
    source = LowUnless(lambda q: False)
    service, generator, sink = service_with(source)
    service.run(AskRequest(query="Nam phải đủ bao nhiêu tuổi để kết hôn?"))
    assert len(source.queries) == 1 and retry_events(sink) == ["skipped"]


def test_retry_is_off_unless_enabled():
    source = LowUnless(lambda q: "tổng thống" not in q)
    service, _, sink = service_with(source, retry=False)
    response = service.run(AskRequest(query=MIXED)).response
    assert response.status == "ABSTAIN" and len(source.queries) == 1 and retry_events(sink) == []


def test_api_setting_defaults_on_and_can_be_turned_off():
    assert ServiceSettings.from_env({}).low_confidence_retry is True
    assert ServiceSettings.from_env({"LEGAL_RAG_LOW_CONFIDENCE_RETRY": "off"}).low_confidence_retry is False
    with pytest.raises(ValueError, match="LEGAL_RAG_LOW_CONFIDENCE_RETRY"):
        ServiceSettings.from_env({"LEGAL_RAG_LOW_CONFIDENCE_RETRY": "maybe"})
