from concurrent.futures import Future
from datetime import date
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest
import requests
from streamlit.testing.v1 import AppTest

from frontend import api_client
from frontend.components import summary_panel
from frontend.streamlit_app import FALLBACK_DISCLAIMER


APP_PATH = Path(__file__).resolve().parents[2] / "frontend" / "streamlit_app.py"


def open_workspace():
    app = AppTest.from_file(str(APP_PATH)).run()
    return app.button(key="enter_legal_workspace").click().run()


def test_landing_opens_before_workspace():
    app = AppTest.from_file(str(APP_PATH)).run()
    assert not app.exception
    assert not app.chat_input
    app.button(key="enter_legal_workspace").click().run()
    assert not app.exception
    mode = app.sidebar.selectbox(key="workspace_mode")
    assert mode.options == ["Hỏi đáp pháp luật", "Tóm tắt bản án"]
    mode.select("Tóm tắt bản án").run()
    assert not app.exception
    assert app.get("file_uploader")
    assert not app.chat_input
    app.sidebar.selectbox(key="workspace_mode").select("Hỏi đáp pháp luật").run()
    app.run()
    assert app.chat_input
    return_button, new_chat_button, *_ = app.sidebar.button
    assert return_button.key == "return_to_legal_landing"
    assert new_chat_button.label == "Cuộc trò chuyện mới"
    return_button.click().run()
    assert not app.exception
    assert not app.chat_input
    assert app.button(key="enter_legal_workspace")


def test_theme_selection_follows_user_between_pages():
    app = AppTest.from_file(str(APP_PATH)).run()
    picker = app.selectbox(key="season_theme")
    assert picker.value == "Light"
    assert picker.options == ["Azure Daylight", "Rose Porcelain", "Glacier Indigo", "Midnight Gold"]

    picker.select("Winter").run()
    assert any('data-theme="Winter"' in element.proto.body for element in app.get("html"))
    app.button(key="enter_legal_workspace").click().run()
    assert app.selectbox(key="season_theme").value == "Winter"
    app.selectbox(key="season_theme").select("Dark").run()
    app.sidebar.button(key="return_to_legal_landing").click().run()
    assert not app.exception
    assert app.selectbox(key="season_theme").value == "Dark"
    assert any('data-theme="Dark"' in element.proto.body for element in app.get("html"))


def _request_error(code, status):
    response = requests.Response()
    response.status_code = status
    return api_client.APIRequestError(code, response)


def test_landing_round_trip_preserves_cloud_conversation(monkeypatch):
    cloud_url = "https://cloud.example/api/v1/ask"
    monkeypatch.setenv("LEGAL_RAG_CLOUD_API_URL", cloud_url)
    api_ask = Mock(return_value={"status": "SUCCESS", "answer": "Cloud answer", "session_id": "cloud-session"})
    monkeypatch.setattr(api_client, "ask", api_ask)
    app = open_workspace()
    app.radio[0].set_value("API").run()
    app.radio[1].set_value("Cloud").run()
    day = date(2020, 1, 1)
    app.sidebar.checkbox[0].check().run()
    app.sidebar.date_input[0].set_value(day).run()
    app.chat_input[0].set_value("First question").run()
    assert not app.exception
    assert app.session_state["session_id"] == "cloud-session"
    assert api_ask.call_args.kwargs["as_of_date"] == day.isoformat()

    app.sidebar.button(key="return_to_legal_landing").click().run()
    assert not app.radio
    app.button(key="enter_legal_workspace").click().run()

    assert not app.exception
    assert [radio.value for radio in app.radio] == ["API", "Cloud"]
    assert app.session_state["session_id"] == "cloud-session"
    assert app.sidebar.checkbox[0].value
    assert app.sidebar.date_input[0].value == day
    assert len(app.chat_message) == 2
    app.chat_input[0].set_value("Follow-up question").run()

    assert not app.exception
    assert api_ask.call_count == 2
    assert api_ask.call_args.args == ("Follow-up question",)
    assert api_ask.call_args.kwargs["api_url"] == cloud_url
    assert api_ask.call_args.kwargs["session_id"] == "cloud-session"
    assert api_ask.call_args.kwargs["as_of_date"] == day.isoformat()


def test_summary_document_and_result_survive_switching_workspace_modes(monkeypatch):
    response = Mock(status_code=200)
    response.json.return_value = {"status": "PASS", "request_id": "summary-1", "summary": {}}
    post = Mock(return_value=response)
    monkeypatch.setattr(summary_panel.requests, "post", post)
    app = open_workspace()
    mode_key = "workspace_mode"
    app.sidebar.selectbox(key=mode_key).select("Tóm tắt bản án").run()
    app.file_uploader[0].set_value(("case.txt", b"Judgment", "text/plain")).run()
    submit_summary(app)
    assert not app.exception
    assert "Mã yêu cầu: summary-1" in [caption.value for caption in app.caption]

    app.sidebar.selectbox(key=mode_key).select("Hỏi đáp pháp luật").run()
    assert not app.file_uploader
    app.sidebar.selectbox(key=mode_key).select("Tóm tắt bản án").run()

    assert not app.exception
    assert any("case.txt" in caption.value for caption in app.caption)
    assert "Mã yêu cầu: summary-1" in [caption.value for caption in app.caption]
    post.assert_called_once()

    submit_summary(app)
    assert post.call_count == 2
    assert post.call_args.kwargs["files"]["file"] == ("judgment.txt", b"Judgment", "text/plain; charset=utf-8")

    app.file_uploader[0].set_value(("other.txt", b"Other judgment", "text/plain")).run()
    assert "Mã yêu cầu: summary-1" not in [caption.value for caption in app.caption]
    submit_summary(app)
    assert post.call_args.kwargs["files"]["file"][1] == b"Other judgment"
    app.file_uploader[0].clear().run()
    assert not app.exception
    assert "summaries_by_endpoint" not in app.session_state
    assert not any(button.key == "summary_submit" for button in app.button)


def submit_summary(app):
    app.button(key="summary_submit").click().run()
    job = pending_summary(app)
    if job is not None:
        job.result(timeout=5)
        app.run()


def pending_summary(app):
    states = app.session_state["summaries_by_endpoint"].values()
    return next((state["job"] for state in states if "job" in state), None)


def test_summary_finishes_after_theme_change(monkeypatch):
    started, release = Event(), Event()
    response = Mock(status_code=200)
    response.json.return_value = {"status": "PASS", "request_id": "theme-summary", "summary": {}}

    def delayed_post(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        return response

    post = Mock(side_effect=delayed_post)
    monkeypatch.setattr(summary_panel.requests, "post", post)
    app = open_workspace()
    app.sidebar.selectbox(key="workspace_mode").select("Tóm tắt bản án").run()
    app.file_uploader[0].set_value(("case.txt", b"Judgment", "text/plain")).run()

    try:
        app.button(key="summary_submit").click().run()
        assert started.wait(timeout=5)
        job = pending_summary(app)
        app.selectbox(key="season_theme").select("Dark").run()
        assert not app.exception
        assert pending_summary(app) is job
        assert app.button(key="summary_submit").proto.disabled
        assert any("Đang tóm tắt" in item.value for item in app.info)
    finally:
        release.set()

    job.result(timeout=5)
    app.run()
    assert not app.exception
    assert not app.button(key="summary_submit").proto.disabled
    assert "Mã yêu cầu: theme-summary" in [caption.value for caption in app.caption]
    post.assert_called_once()


def test_pending_cloud_summary_stays_with_cloud_after_switching_to_local(monkeypatch):
    monkeypatch.setenv("LEGAL_RAG_CLOUD_API_URL", "https://cloud.example/api/v1/ask")
    monkeypatch.setenv("LEGAL_RAG_SUMMARY_API_URL", "http://localhost:8012")
    cloud_job, local_job = Future(), Future()
    submit = Mock(side_effect=[cloud_job, local_job])
    monkeypatch.setattr(summary_panel._SUMMARY_EXECUTOR, "submit", submit)
    app = open_workspace()
    app.radio(key="response_source").set_value("API").run()
    app.radio(key="api_environment").set_value("Cloud").run()
    app.selectbox(key="workspace_mode").select("Tóm tắt bản án").run()
    app.file_uploader[0].set_value(("case.txt", b"Judgment", "text/plain")).run()
    app.button(key="summary_submit").click().run()
    assert app.button(key="summary_submit").proto.disabled
    assert submit.call_args.args[1] == "https://cloud.example/api/v1/summarize"

    app.radio(key="api_environment").set_value("Local").run()
    assert not app.button(key="summary_submit").proto.disabled
    app.button(key="summary_submit").click().run()
    assert submit.call_args.args[1] == "http://localhost:8012/api/v1/summarize"

    for job, request_id in [(cloud_job, "cloud-summary"), (local_job, "local-summary")]:
        response = Mock(status_code=200)
        response.json.return_value = {"status": "PASS", "request_id": request_id, "summary": {}}
        job.set_result(response)
    app.run()
    assert not app.exception
    assert "Mã yêu cầu: local-summary" in [caption.value for caption in app.caption]
    assert "Mã yêu cầu: cloud-summary" not in [caption.value for caption in app.caption]

    app.radio(key="api_environment").set_value("Cloud").run()
    assert not app.exception
    assert "Mã yêu cầu: cloud-summary" in [caption.value for caption in app.caption]
    assert "Mã yêu cầu: local-summary" not in [caption.value for caption in app.caption]


def test_cloud_without_url_blocks_summary_submission(monkeypatch):
    monkeypatch.delenv("LEGAL_RAG_CLOUD_API_URL", raising=False)
    monkeypatch.setenv("LEGAL_RAG_SUMMARY_API_URL", "http://localhost:8012")
    submit = Mock()
    monkeypatch.setattr(summary_panel._SUMMARY_EXECUTOR, "submit", submit)
    app = open_workspace()
    app.radio(key="response_source").set_value("API").run()
    app.radio(key="api_environment").set_value("Cloud").run()
    app.selectbox(key="workspace_mode").select("Tóm tắt bản án").run()
    app.file_uploader[0].set_value(("case.txt", b"Judgment", "text/plain")).run()
    assert app.button(key="summary_submit").proto.disabled
    assert any("LEGAL_RAG_CLOUD_API_URL" in warning.value for warning in app.warning)
    assert not app.exception
    submit.assert_not_called()


@pytest.mark.req("IR1.7-AC1")
def test_cloud_without_url_blocks_chat_submission(monkeypatch):
    monkeypatch.setenv("LEGAL_RAG_API_URL", "http://127.0.0.1:8012/api/v1/ask")
    monkeypatch.delenv("LEGAL_RAG_CLOUD_API_URL", raising=False)
    api_ask = Mock()
    monkeypatch.setattr(api_client, "ask", api_ask)
    app = open_workspace()
    app.radio[0].set_value("API").run()
    app.radio[1].set_value("Cloud").run()

    assert app.chat_input[0].proto.disabled
    assert [warning.value for warning in app.warning] == [
        "Chưa cấu hình LEGAL_RAG_CLOUD_API_URL cho API Cloud."
    ]
    assert not app.exception
    assert not app.error
    assert app.session_state["messages"] == []
    api_ask.assert_not_called()

    app.radio[1].set_value("Local").run()
    assert not app.chat_input[0].proto.disabled


@pytest.mark.req("IR1.5-AC1")
@pytest.mark.parametrize(
    ("source", "failure", "expected"),
    [
        ("Local", _request_error("AUTH_REQUIRED", 401), "API key"),
        ("Local", _request_error("INVALID_REQUEST", 422), "2.000 ký tự"),
        (
            "Local",
            _request_error("INTERNAL_ERROR", 500),
            "API gặp lỗi khi xử lý yêu cầu. Vui lòng thử lại sau.",
        ),
        ("Cloud", requests.ConnectionError("unreachable"), "Không gọi được API"),
        ("Cloud", ValueError("invalid JSON"), "Không đọc được phản hồi từ API"),
        pytest.param("Mock URL", requests.Timeout(), "quá chậm", marks=pytest.mark.req("IR1.3-AC2")),
    ],
)
def test_client_error_shows_disclaimer_on_submission(monkeypatch, source, failure, expected):
    urls = {
        "Local": "http://localhost:8012/api/v1/ask",
        "Cloud": "https://cloud.example/api/v1/ask",
        "Mock URL": "http://localhost:8001/api/v1/ask",
    }
    monkeypatch.setenv("LEGAL_RAG_API_URL", urls["Local"])
    monkeypatch.setenv("LEGAL_RAG_CLOUD_API_URL", urls["Cloud"])
    monkeypatch.setenv("LEGAL_RAG_MOCK_URL", urls["Mock URL"])
    monkeypatch.setenv("LEGAL_RAG_REQUEST_TIMEOUT_SECONDS", "7")
    api_ask = Mock(side_effect=failure)
    monkeypatch.setattr(api_client, "ask", api_ask)
    app = open_workspace()
    question = "[mock:network_timeout]" if source == "Mock URL" else "Xin chào"
    if source != "Mock URL":
        app.radio[0].set_value("API").run()
        app.radio[1].set_value(source).run()
    app.chat_input[0].set_value(question).run()

    api_ask.assert_called_once()
    assert api_ask.call_args.kwargs["api_url"] == urls[source]
    assert api_ask.call_args.kwargs["timeout_seconds"] == 7
    assert len(app.error) == 1
    assert expected in app.error[0].value
    if isinstance(failure, api_client.APIRequestError):
        assert expected in app.session_state["messages"][-1]["content"]
    assert [caption.value for caption in app.caption].count(f"- *{FALLBACK_DISCLAIMER}*") == 1
    assert app.session_state["messages"][-1]["disclaimer"] == FALLBACK_DISCLAIMER
    app.run()
    assert [caption.value for caption in app.caption].count(f"- *{FALLBACK_DISCLAIMER}*") == 1


@pytest.mark.req("IR1.3-AC1")
@pytest.mark.req("IR1.5-AC1")
@pytest.mark.parametrize(
    ("query", "status", "element", "field"),
    [
        ("[mock:error]", "ERROR", "error", "error"),
        ("[mock:clarify]", "NEEDS_CLARIFICATION", "info", "clarification"),
    ],
)
def test_internal_mock_renders_response_without_evidence_panel(monkeypatch, query, status, element, field):
    monkeypatch.delenv("LEGAL_RAG_MOCK_URL", raising=False)
    app = open_workspace()
    app.chat_input[0].set_value(query).run()

    payload = app.session_state["messages"][-1]["payload"]
    assert payload["status"] == status
    message = payload[field] if field == "clarification" else payload[field]["message"]
    assert message in [item.value for item in getattr(app, element)]
    assert not app.expander
    assert f"- *{payload['disclaimer']}*" in [caption.value for caption in app.caption]


@pytest.mark.req("IR1.4-AC1")
def test_clicking_second_citation_opens_only_its_evidence(monkeypatch):
    monkeypatch.delenv("LEGAL_RAG_MOCK_URL", raising=False)
    app = open_workspace()
    app.chat_input[0].set_value("[mock:many_evidence]").run()
    def headings():
        return [item.value for item in app.expander[0].markdown if item.value.startswith("**[")]

    assert len(headings()) == 3

    assert any(item.value == "**Nguồn trích dẫn**" for item in app.markdown)
    next(
        button for button in app.button
        if button.label == "Điều 2" and button.key.endswith("_source")
    ).click().run()
    panel = app.expander[0]
    assert len(headings()) == 1
    assert headings()[0].startswith("**[2]")

    panel.button[0].click().run()
    assert len(headings()) == 3


@pytest.mark.req("IR1.3-AC2")
def test_rate_limit_error_shows_retry_after_message(monkeypatch):
    retry_msg = "Bạn gửi quá nhiều yêu cầu. Vui lòng thử lại sau 17 giây."
    response = requests.Response()
    response.status_code = 429
    monkeypatch.setattr(api_client, "ask", Mock(side_effect=api_client.APIRequestError("RATE_LIMITED", response, retry_msg)))
    app = open_workspace()
    app.radio[0].set_value("API").run()
    app.chat_input[0].set_value("Xin chào").run()
    assert not app.exception
    assert app.error[0].value == retry_msg
    assert app.session_state["messages"][-1]["content"] == retry_msg
