from unittest.mock import Mock

import pytest
import requests
from streamlit.testing.v1 import AppTest

from frontend import api_client
from test.frontend.test_streamlit_app import APP_PATH


@pytest.mark.req("FR7.2-AC7")
def test_keep_server_id_until_new_conversation(monkeypatch):
    sid = "s_" + "a" * 32
    ask = Mock(return_value={"session_id": sid, "status": "SUCCESS", "answer": "Xin chào"})
    monkeypatch.setattr(api_client, "ask", ask)
    app = AppTest.from_file(str(APP_PATH)).run()
    app.radio[0].set_value("API").run()
    for i in range(2):
        app.chat_input[0].set_value("Xin chào").run()
        assert ask.call_args.kwargs.get("session_id") == (sid if i else None)
        assert app.session_state["session_id"] == sid
    next(button for button in app.button if button.label == "Cuộc trò chuyện mới").click().run()
    assert app.session_state["messages"] == []
    app.chat_input[0].set_value("Xin chào").run()
    assert "session_id" not in ask.call_args.kwargs
    assert not app.exception


@pytest.mark.req("FR7.2-AC7")
@pytest.mark.parametrize("failure,keep_session", [
    ({"status": "ERROR", "error_code": "LLM_TIMEOUT", "session_id": "s_" + "a" * 32}, True),
    ({"status": "ERROR", "error_code": "LLM_TIMEOUT"}, True),
    (api_client.APIRequestError("RATE_LIMITED", requests.Response()), True),
    ({"status": "ERROR", "error_code": "LLM_TIMEOUT", "session_id": None}, False),
    (api_client.APIRequestError("SESSION_NOT_FOUND", requests.Response()), False),
])
def test_session_after_failed_request(monkeypatch, failure, keep_session):
    sid = "s_" + "a" * 32
    ask = Mock(side_effect=[{"session_id": sid, "status": "SUCCESS", "answer": "Xin chào"}, failure])
    monkeypatch.setattr(api_client, "ask", ask)
    app = AppTest.from_file(str(APP_PATH)).run()
    app.radio[0].set_value("API").run()
    app.chat_input[0].set_value("Xin chào").run()
    app.chat_input[0].set_value("Câu hỏi tiếp theo").run()
    assert not app.exception
    assert ask.call_args.kwargs["session_id"] == sid
    if keep_session:
        assert app.session_state["session_id"] == sid
    else:
        assert "session_id" not in app.session_state


@pytest.mark.req("IR1.3-AC2")
@pytest.mark.req("FR7.2-AC7")
def test_rate_limit_error_shows_retry_after_and_keeps_session(monkeypatch):
    sid = "s_" + "a" * 32
    retry_msg = "Bạn gửi quá nhiều yêu cầu. Vui lòng thử lại sau 17 giây."
    err = api_client.APIRequestError("RATE_LIMITED", requests.Response(), retry_msg)
    ask = Mock(side_effect=[{"session_id": sid, "status": "SUCCESS", "answer": "Xin chào"}, err])
    monkeypatch.setattr(api_client, "ask", ask)
    app = AppTest.from_file(str(APP_PATH)).run()
    app.radio[0].set_value("API").run()
    app.chat_input[0].set_value("Xin chào").run()
    app.chat_input[0].set_value("Câu hỏi thứ hai").run()
    assert not app.exception
    assert app.session_state["session_id"] == sid
    assert app.error[0].value == retry_msg
    assert app.session_state["messages"][-1]["content"] == retry_msg


@pytest.mark.req("FR7.2-AC7")
def test_answered_request_with_null_session_drops_saved_id(monkeypatch):
    sid = "s_" + "a" * 32
    ask = Mock(side_effect=[
        {"session_id": sid, "status": "SUCCESS", "answer": "Xin chào"},
        {"session_id": None, "status": "SUCCESS", "answer": "Xin chào"},
        {"session_id": None, "status": "SUCCESS", "answer": "Xin chào"},
    ])
    monkeypatch.setattr(api_client, "ask", ask)
    app = AppTest.from_file(str(APP_PATH)).run()
    app.radio[0].set_value("API").run()
    app.chat_input[0].set_value("Xin chào").run()
    app.chat_input[0].set_value("Câu hỏi tiếp theo").run()
    assert ask.call_args.kwargs["session_id"] == sid
    assert "session_id" not in app.session_state
    app.chat_input[0].set_value("Câu hỏi mới").run()
    assert ask.call_args.kwargs.get("session_id") is None
    assert not app.exception
