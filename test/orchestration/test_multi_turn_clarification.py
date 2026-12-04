from unittest.mock import Mock, create_autospec

import pytest

from orchestration.events import StageEmitter
from orchestration.response_builder import CLARIFICATION_LIMIT_MESSAGE
from schemas.models import AskRequest, AskResponse
from sessions.config import SessionConfig
from sessions.manager import SessionManager
from sessions.store import InMemorySessionStore
from test.orchestration.test_ask_service import LEGAL, FixedRouter, make_service


@pytest.fixture
def conversation():
    service, source, generator, _ = make_service()
    manager = SessionManager(InMemorySessionStore(), b"sessions-test-hmac-signing-key-thirty-two-chars")
    sid = None

    def ask(query, **fields):
        nonlocal sid
        request = AskRequest(query=query, session_id=sid, **fields)
        ctx = manager.begin_turn(sid)
        result = service.run(request, session_context=ctx)
        manager.record_turn(ctx, request, result, StageEmitter(result.response.query_id))
        sid = result.response.session_id
        assert sid
        return result

    return ask, service, manager, source, generator


@pytest.mark.req("FR3.5-AC1")
@pytest.mark.req("FR3.5-AC2")
def test_cumulative_rounds_and_gate_record(conversation, monkeypatch):
    ask, service, manager, source, _ = conversation
    fetch = create_autospec(source.fetch, wraps=source.fetch)
    monkeypatch.setattr(source, "fetch", fetch)
    root = LEGAL + " [mock:clarify]"
    first = ask(root)
    assert first.clarification_round == first.clarification_root == 1
    # A pending clarification must bypass both reads and writes.
    service.answer_cache = Mock()
    reply = "Năm 2012 chúng tôi đăng ký kết hôn"
    combined = f"{root}\nThông tin bổ sung: {reply}"
    second = ask(reply)
    assert second.effective_query == service.router.calls[-1]["query"] == fetch.call_args.kwargs["query"] == combined
    assert (second.response.as_of_date, second.response.as_of_date_source) == ("2012-12-31", "query_text")
    assert (second.clarification_round, second.clarification_root) == (2, 1)
    third = ask("Có đăng ký kết hôn tại UBND")
    response = AskResponse.model_validate(third.response.model_dump())
    assert third.effective_query == combined + "\nThông tin bổ sung: Có đăng ký kết hôn tại UBND"
    assert service.router.calls[-1]["query"] == third.effective_query
    assert third.rag.record.grounding_status == "NEEDS_CLARIFICATION"
    assert (response.status, response.error_code, response.grounding_status) == ("ABSTAIN", "CLARIFICATION_LIMIT", "NOT_RUN")
    assert response.disclaimer and response.abstention_message == CLARIFICATION_LIMIT_MESSAGE
    assert service.answer_cache.mock_calls == []
    rows = manager.store.list_turns(response.session_id, now=manager.clock())
    assert [r.clarification_round for r in rows] == [1, 2, 0]
    assert rows[1].effective_query_masked == combined


@pytest.mark.req("FR3.5-AC2")
def test_configured_clarification_limit_on_fourth_round(conversation):
    ask, _, manager, _, _ = conversation
    manager.config = SessionConfig(max_clarification_rounds=3)
    for index, query in enumerate([LEGAL + " [mock:clarify]", "Năm 2012", "Có đăng ký kết hôn"], start=1):
        outcome = ask(query)
        assert outcome.response.status == "NEEDS_CLARIFICATION"
        assert outcome.clarification_round == index
    response = ask("Có tài sản chung").response
    assert (response.status, response.error_code) == ("ABSTAIN", "CLARIFICATION_LIMIT")
    assert "Sau 3 lần hỏi lại" in response.abstention_message


@pytest.mark.req("FR3.5-AC3")
@pytest.mark.parametrize("route,action,status", [
    ("NON_LEGAL", "GENERAL_CHAT", "SUCCESS"), ("LEGAL_OUT_OF_SCOPE", "POLICY_ABSTENTION", "ABSTAIN")])
def test_standalone_routes_end_chain(conversation, route, action, status):
    ask, service, *_ = conversation
    ask(LEGAL + " [mock:clarify]")
    service.router = FixedRouter(route, action)
    result = ask("Cảm ơn bạn")
    assert result.response.status == status and result.effective_query is None
    assert result.clarification_round == 0
    assert ask("Câu tiếp theo").effective_query is None


@pytest.mark.req("FR3.5-AC4")
def test_long_composition_runs_reply_alone(conversation):
    ask, service, *_ = conversation
    ask(LEGAL + " [mock:clarify]")
    reply = "a" * 2000
    outcome = ask(reply)
    assert outcome.retrieval_trace["clarification"]["compose_skipped"] == "too_long"
    assert service.router.calls[-1]["query"] == reply and outcome.effective_query is None


@pytest.mark.req("FR3.5-AC4")
@pytest.mark.req("FR3.5-AC2")
def test_long_replies_stay_in_the_round_count(conversation):
    ask, *_ = conversation
    first = ask(LEGAL + " [mock:clarify]")
    long_reply = LEGAL + " [mock:clarify] " + "a" * 1900
    second = ask(long_reply)
    assert second.retrieval_trace["clarification"]["compose_skipped"] == "too_long"
    assert second.response.status == "NEEDS_CLARIFICATION"
    assert (second.clarification_round, second.clarification_root) == (2, first.clarification_root)
    third = ask(long_reply).response
    assert (third.status, third.error_code) == ("ABSTAIN", "CLARIFICATION_LIMIT")


@pytest.mark.req("FR3.5-AC5")
@pytest.mark.req("FR3.5-AC6")
@pytest.mark.parametrize("base,reply,selected,expected,source", [
    (LEGAL, "Có đăng ký", None, "2015-06-01", "user_input"),
    (LEGAL, "Có đăng ký", "2016-01-01", "2016-01-01", "user_input"),
    ("Năm 2011 " + LEGAL, "Năm 2012", "2016-01-01", "2012-12-31", "query_text"),
    ("Năm 2011 " + LEGAL, "Có đăng ký", "2016-01-01", "2011-12-31", "query_text"),
    ("Năm 2011 " + LEGAL, "Có đăng ký", None, "2011-12-31", "query_text"),
])
def test_clarification_date_priority(conversation, base, reply, selected, expected, source):
    ask, *_ = conversation
    ask(base + " [mock:clarify]", as_of_date="2015-06-01")
    response = ask(reply, as_of_date=selected).response
    assert (response.as_of_date, response.as_of_date_source) == (expected, source)


@pytest.mark.req("FR3.5-AC7")
@pytest.mark.parametrize("selected", [None, "2016-01-01"])
def test_corrected_date_survives_a_later_reply_without_date(conversation, selected):
    ask, *_ = conversation
    first = ask("Năm 2011 " + LEGAL + " [mock:clarify]", as_of_date=selected).response
    assert (first.as_of_date, first.as_of_date_source) == ("2011-12-31", "query_text")
    second = ask("Năm 2012 chúng tôi đăng ký kết hôn", as_of_date=selected).response
    assert (second.as_of_date, second.as_of_date_source) == ("2012-12-31", "query_text")
    third = ask("Có đăng ký kết hôn tại UBND", as_of_date=selected).response
    assert (third.as_of_date, third.as_of_date_source) == ("2012-12-31", "query_text")


@pytest.mark.req("FR7.3-AC1")
def test_previous_display_never_enters_retrieval_or_prompt(conversation, monkeypatch):
    ask, service, _, source, generator = conversation
    original = generator.generate

    def first_generation(*args, **kwargs):
        response = original(*args, **kwargs)
        response.answer += " Previous answer sentinel."
        return response

    original_fetch = source.fetch

    def first_fetch(*, query_id, query, as_of_date):
        envelope = original_fetch(query_id=query_id, query=query, as_of_date=as_of_date)
        rows = []
        for row in envelope.get("results", []):
            row = dict(row)
            for key in ("chunk_text", "parent_text", "candidate_text", "content"):
                if isinstance(row.get(key), str):
                    row[key] += " Previous evidence sentinel."
            rows.append(row)
        return {**envelope, "results": rows}

    monkeypatch.setattr(generator, "generate", first_generation)
    monkeypatch.setattr(source, "fetch", first_fetch)
    first = ask(LEGAL)
    assert first.response.status == "SUCCESS"
    assert any("Previous evidence sentinel" in item.content for item in first.response.evidence)
    monkeypatch.setattr(source, "fetch", original_fetch)
    fetch = create_autospec(source.fetch, wraps=source.fetch)
    generate = create_autospec(original, wraps=original)
    monkeypatch.setattr(source, "fetch", fetch)
    monkeypatch.setattr(generator, "generate", generate)
    second = ask("Tài sản chung khi ly hôn?")
    assert second.effective_query is None and second.response.status == "SUCCESS"
    assert service.router.calls[-1]["query"] == fetch.call_args.kwargs["query"] == "Tài sản chung khi ly hôn?"
    for sentinel in ("Previous answer sentinel", "Previous evidence sentinel"):
        assert sentinel not in str(generate.call_args)
        assert sentinel not in str(fetch.call_args)
    assert "Previous evidence sentinel" not in str(second.response.evidence)
    assert LEGAL not in str(generate.call_args)
