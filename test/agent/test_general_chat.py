"""General Chat by kind of social message (demo fix 07/12/2026): router + fixed scripts, no LLM."""
from __future__ import annotations

import re
from datetime import date

import pytest

from agent.config import GENERAL_CHAT_RESPONSES, GENERAL_CHAT_SCRIPTS
from agent.general_chat import general_chat_reply, social_kind
from agent.router.adapter import RuleRouterAdapter
from orchestration.ask_service import AskService
from orchestration.events import ListEventSink
from orchestration.fakes import FixtureSource, ScriptedGenerator, build_mock_pipeline
from orchestration.response_builder import UNCERTAIN_NO_MATCH_MESSAGE
from schemas.models import AskRequest

ROUTER = RuleRouterAdapter()


def route_of(query: str) -> str:
    return ROUTER.route(query=query, query_id="q_gc", as_of_date="2026-12-07").router_route


@pytest.mark.parametrize(("query", "kind"), [
    ("hello", "greeting"), ("Hi!", "greeting"), ("hey bạn", "greeting"), ("alo", "greeting"),
    ("Xin chào bạn", "greeting"), ("chào buổi sáng", "greeting"),
    ("cảm ơn nhiều", "thanks"), ("cám ơn bạn nhé", "thanks"), ("thank you!", "thanks"),
    ("ok", "acknowledge"), ("oke", "acknowledge"), ("dạ vâng", "acknowledge"), ("hiểu rồi", "acknowledge"),
    ("bye", "goodbye"), ("tạm biệt nhé", "goodbye"), ("hẹn gặp lại", "goodbye"),
    ("bạn là ai?", "about_assistant"), ("bạn tên gì", "about_assistant"), ("bạn làm được gì?", "about_assistant"),
    ("bạn có thể giúp gì cho tôi", "about_assistant"), ("Bạn ơi, bạn giúp được gì vậy?", "about_assistant"),
])
def test_social_message_kind_and_general_chat_route(query, kind):
    assert social_kind(query) == kind
    assert route_of(query) == "NON_LEGAL"
    assert general_chat_reply(query) in GENERAL_CHAT_SCRIPTS[kind]


@pytest.mark.parametrize("query", [
    "Chào bạn, cho hỏi tuổi kết hôn của nữ là bao nhiêu?",  # FR1.6-AC1
    "cảm ơn, vậy ly hôn đơn phương thì sao?",
    "ok vậy thủ tục đăng ký kết hôn thế nào",
    "bạn có thể giúp tôi viết đơn ly hôn không",
    "dạ cho em hỏi về chia tài sản khi ly hôn",
])
def test_a_legal_question_with_a_social_opening_still_goes_to_retrieval(query):
    assert social_kind(query) is None
    assert route_of(query) == "LEGAL_HNGD"


@pytest.mark.parametrize("query", [
    "how are you?", "nice to meet you", "test", "yes", "no",
    "1 + 1 bằng bao nhiêu?", "2*3=?", "15 x 4 bằng mấy", "1 cộng 1 bằng mấy", "100 chia 4 bang may",
    "tell me a joke", "what's the weather today?",
])
def test_english_social_phrases_arithmetic_and_everyday_requests_are_general_chat(query):
    assert route_of(query) == "NON_LEGAL"


@pytest.mark.parametrize("query", ["1/1/2020", "12:30", "can you explain divorce law in Vietnam?"])
def test_dates_times_and_english_legal_requests_are_not_general_chat(query):
    assert route_of(query) != "NON_LEGAL"


def test_arithmetic_inside_a_legal_question_keeps_the_legal_route():
    assert route_of("Nam bao nhiêu tuổi được kết hôn và 1 + 1 bằng bao nhiêu?") == "LEGAL_HNGD"
    assert route_of("Chia tài sản 500 triệu và 300 triệu khi ly hôn thế nào?") == "LEGAL_HNGD"


def test_la_nguoi_nao_is_a_general_fact_question_only_without_legal_intent():
    assert route_of("Tổng thống Mỹ là người nào?") == "NON_LEGAL"
    assert route_of("Người giám hộ là người nào?") == "LEGAL_HNGD"


def test_other_general_chat_gets_the_out_of_domain_script():
    assert social_kind("Tổng thống Mỹ là người nào?") is None
    assert general_chat_reply("Tổng thống Mỹ là người nào?") in GENERAL_CHAT_SCRIPTS["out_of_domain"]


@pytest.mark.req("FR1.2-AC2")
def test_scripts_never_cite_an_article_or_a_document_number():
    assert set(GENERAL_CHAT_SCRIPTS) == {"greeting", "thanks", "acknowledge", "goodbye", "about_assistant",
                                         "out_of_domain"}
    for message in GENERAL_CHAT_RESPONSES:
        assert message and not re.search(r"\bđiều\b|\b\d+/\d{4}/", message, re.IGNORECASE)


def test_same_text_gets_the_same_variant():
    assert general_chat_reply("hello") == general_chat_reply("  Hello ")


def service_for(source):
    pipeline = build_mock_pipeline(source=source, generator=ScriptedGenerator())
    return AskService(ROUTER, pipeline, sink=ListEventSink(), today=lambda: date(2026, 12, 7))


@pytest.mark.req("FR1.2-AC1")
def test_service_answers_a_greeting_without_retrieval_or_llm():
    source = FixtureSource()
    response = service_for(source).run(AskRequest(query="hello")).response
    assert (response.status, response.route, response.grounding_status) == ("SUCCESS", "NON_LEGAL", "NOT_RUN")
    assert response.answer in GENERAL_CHAT_SCRIPTS["greeting"] and source.calls == 0


class AlwaysLow(FixtureSource):
    def fetch(self, *, query_id, query, as_of_date, metadata_filters=None):
        return super().fetch(query_id=query_id, query=f"{query} [mock:low]", as_of_date=as_of_date,
                             metadata_filters=metadata_filters)


def test_uncertain_question_with_nothing_relevant_gets_the_softer_message():
    query = "tung tung tung sahur"
    assert route_of(query) == "LEGAL_SCOPE_UNCERTAIN"
    response = service_for(AlwaysLow()).run(AskRequest(query=query)).response
    assert (response.status, response.abstention_reason, response.error_code) == (
        "ABSTAIN", "LOW_CONFIDENCE", "LOW_CONFIDENCE")
    assert response.abstention_message == UNCERTAIN_NO_MATCH_MESSAGE


def test_in_scope_question_with_nothing_relevant_keeps_the_original_message():
    query = "Nam phải đủ bao nhiêu tuổi để kết hôn?"
    response = service_for(AlwaysLow()).run(AskRequest(query=query)).response
    assert response.abstention_reason == "LOW_CONFIDENCE"
    assert response.abstention_message.startswith("Không tìm thấy đủ căn cứ")
