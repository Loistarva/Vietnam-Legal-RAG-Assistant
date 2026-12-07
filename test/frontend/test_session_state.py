from unittest.mock import Mock

import pytest
import requests
from frontend import api_client
from test.frontend.test_streamlit_app import open_workspace


@pytest.mark.req("FR7.2-AC7")
def test_keep_server_id_until_new_conversation(monkeypatch):
    sid = "s_" + "a" * 32
    ask = Mock(return_value={"session_id": sid, "status": "SUCCESS", "answer": "Xin chào"})
    monkeypatch.setattr(api_client, "ask", ask)
    app = open_workspace()
    app.radio[0].set_value("API").run()
    for i in range(2):
        app.chat_input[0].set_value("Xin chào").run()
        assert ask.call_args.kwargs.get("session_id") == (sid if i else None)
        assert app.session_state["session_id"] == sid
    next(button for button in app.button if button.label == "Cuộc trò chuyện mới").click().run()
    assert app.session_state["messages"] == []
    assert "session_id" not in app.session_state
    assert ask.call_count == 2
    app.chat_input[0].set_value("Xin chào").run()
    assert "session_id" not in ask.call_args.kwargs
    assert not app.exception


def test_sidebar_history_reopens_conversation_and_restores_server_session(monkeypatch):
    sid = "s_" + "a" * 32
    ask = Mock(return_value={"session_id": sid, "status": "SUCCESS", "answer": "Phản hồi"})
    monkeypatch.setattr(api_client, "ask", ask)
    app = open_workspace()
    assert any(item.value == "Chưa có cuộc trò chuyện nào." for item in app.sidebar.caption)
    app.sidebar.radio(key="response_source").set_value("API").run()
    app.chat_input[0].set_value("Câu hỏi đầu").run()
    next(button for button in app.sidebar.button if button.label == "Cuộc trò chuyện mới").click().run()
    app.sidebar.radio(key="response_source").set_value("Demo (mock)").run()
    assert all(button.label != "Câu hỏi đầu" for button in app.sidebar.button)
    app.sidebar.radio(key="response_source").set_value("API").run()
    assert app.session_state["messages"] == []
    next(button for button in app.sidebar.button if button.label == "Câu hỏi đầu").click().run()
    assert not app.exception
    assert app.sidebar.radio(key="response_source").value == "API"
    assert app.session_state["messages"][0]["content"] == "Câu hỏi đầu"
    app.chat_input[0].set_value("Câu hỏi tiếp theo").run()
    assert ask.call_args.kwargs["session_id"] == sid
    assert not app.exception


def test_demo_local_and_cloud_keep_separate_active_conversations(monkeypatch):
    # Local and Cloud stay separate even if both are configured with the same URL.
    endpoint = "http://localhost:8000/api/v1/ask"
    monkeypatch.setenv("LEGAL_RAG_API_URL", endpoint)
    monkeypatch.setenv("LEGAL_RAG_CLOUD_API_URL", endpoint)
    monkeypatch.delenv("LEGAL_RAG_MOCK_URL", raising=False)
    local = {"session_id": "local-session", "status": "SUCCESS", "answer": "Local answer"}
    cloud = {"session_id": "cloud-session", "status": "SUCCESS", "answer": "Cloud answer"}
    ask = Mock(side_effect=[local, cloud, local, cloud])
    monkeypatch.setattr(api_client, "ask", ask)
    app = open_workspace()
    app.chat_input[0].set_value("Demo question").run()
    app.sidebar.radio(key="response_source").set_value("API").run()
    assert app.session_state["messages"] == []
    app.chat_input[0].set_value("Local question").run()
    app.sidebar.radio(key="api_environment").set_value("Cloud").run()
    assert app.session_state["messages"] == []
    app.chat_input[0].set_value("Cloud question").run()
    assert not ask.call_args.kwargs.get("session_id")

    app.sidebar.radio(key="response_source").set_value("Demo (mock)").run()
    assert app.session_state["messages"][0]["content"] == "Demo question"
    assert [button.label for button in app.sidebar.button if (button.key or "").startswith("history_")] == [
        "Demo question"
    ]

    app.sidebar.radio(key="response_source").set_value("API").run()
    assert app.sidebar.radio(key="api_environment").value == "Cloud"
    assert app.session_state["messages"][0]["content"] == "Cloud question"
    assert "Local question" not in [button.label for button in app.sidebar.button]
    app.sidebar.radio(key="api_environment").set_value("Local").run()
    assert app.session_state["messages"][0]["content"] == "Local question"
    assert "Cloud question" not in [button.label for button in app.sidebar.button]
    app.chat_input[0].set_value("Local follow-up").run()
    assert ask.call_args.kwargs["session_id"] == "local-session"
    app.sidebar.radio(key="api_environment").set_value("Cloud").run()
    app.chat_input[0].set_value("Cloud follow-up").run()
    assert ask.call_args.kwargs["session_id"] == "cloud-session"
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
    app = open_workspace()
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
    app = open_workspace()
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
    app = open_workspace()
    app.radio[0].set_value("API").run()
    app.chat_input[0].set_value("Xin chào").run()
    app.chat_input[0].set_value("Câu hỏi tiếp theo").run()
    assert ask.call_args.kwargs["session_id"] == sid
    assert "session_id" not in app.session_state
    app.chat_input[0].set_value("Câu hỏi mới").run()
    assert ask.call_args.kwargs.get("session_id") is None
    assert not app.exception
