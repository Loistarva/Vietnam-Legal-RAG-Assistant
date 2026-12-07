"""Dev 2 executes with Streamlit installed; checks final-response gating in the UI."""
import json
from concurrent.futures import Future
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.req("FR10.8")


def render(payload):
    code = "import json\nfrom frontend.components.summary_panel import render_summary\n"
    code += "render_summary(json.loads(" + repr(json.dumps(payload, ensure_ascii=False)) + "))"
    return AppTest.from_string(code).run()


def test_released_summary_renders_five_fields_and_sources():
    payload = json.loads((ROOT / "test/fixtures/summarization/response_pass.json").read_text(encoding="utf-8"))
    app = render(payload)
    assert not app.exception
    assert len(app.subheader) == 5
    assert app.expander


def test_qa_failed_never_displays_a_draft_even_if_server_sends_one():
    payload = {"status": "QA_FAILED", "request_id": "synthetic", "summary": {"decision": "PRIVATE_DRAFT"}}
    app = render(payload)
    assert not app.exception
    assert len(app.warning) == 1
    assert not app.subheader
    assert "PRIVATE_DRAFT" not in str(app)


def test_invalid_status_is_not_rendered_as_a_summary():
    app = render({"status": "UNVERIFIED_EVALUATION_ONLY", "summary": {}})
    assert not app.exception
    assert app.error
    assert not app.subheader


def test_failure_reasons_render_without_draft_or_arbitrary_messages():
    app = render({"status": "QA_FAILED", "verification_report": {"issues": [
        {"issue_type": "CRITICAL_OMISSION", "target_id": "B0000_I0001", "message": "PRIVATE_DRAFT"}]}})
    assert not app.exception
    assert "CRITICAL_OMISSION" in app.text[0].value
    assert "PRIVATE_DRAFT" not in str(app)


def test_api_error_renders_safe_code_and_explanation():
    app = AppTest.from_string("from frontend.components.summary_panel import render_api_error\n"
                             "render_api_error({'error_code': 'LLM_UNAVAILABLE', 'message': 'PRIVATE_PROVIDER'}, 503)").run()
    assert not app.exception and "LLM_UNAVAILABLE" in app.error[0].value
    assert "PRIVATE_PROVIDER" not in str(app)


@pytest.mark.req("NFR3.2")
@pytest.mark.parametrize("retry_after,wait", [("17", "17 giây"), (None, "ít phút"), ("invalid", "ít phút")])
def test_summary_rate_limit_displays_safe_wait(retry_after, wait):
    app = AppTest.from_string(
        "from frontend.components.summary_panel import render_api_error\n"
        "payload = {'error_code': 'RATE_LIMITED', 'message': 'PRIVATE_PROVIDER', 'details': ['PRIVATE_DETAIL']}\n"
        f"render_api_error(payload, 429, {retry_after!r})"
    ).run(timeout=10)
    assert not app.exception
    assert app.error[0].value == f"RATE_LIMITED: Bạn gửi quá nhiều yêu cầu tóm tắt. Vui lòng thử lại sau {wait}. (HTTP 429)"
    assert "PRIVATE_PROVIDER" not in str(app)
    assert "PRIVATE_DETAIL" not in str(app)


class _SessionState(dict):
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def __setattr__(self, name, value):
        self[name] = value


class _NullContext:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _UploadedFile:
    name = "sample.txt"

    @staticmethod
    def getvalue():
        return b"Toa an quyet dinh chap nhan ly hon."


def _stub_st(monkeypatch, module):
    state = _SessionState()

    def click(*args, on_click=None, **kwargs):
        if on_click is not None:
            on_click(*kwargs.get("args", ()))

    def submit(function, *args, **kwargs):
        job = Future()
        job.set_result(function(*args, **kwargs))
        return job

    monkeypatch.setattr(module._SUMMARY_EXECUTOR, "submit", submit)
    stub = type("StreamlitStub", (), {
        "session_state": state,
        "write": staticmethod(lambda *a, **kw: None),
        "caption": staticmethod(lambda *a, **kw: None),
        "file_uploader": staticmethod(lambda *a, **kw: _UploadedFile()),
        "button": staticmethod(click),
        "spinner": staticmethod(lambda *a, **kw: _NullContext()),
        "error": staticmethod(lambda *a, **kw: None),
        "warning": staticmethod(lambda *a, **kw: None),
        "info": staticmethod(lambda *a, **kw: None),
        "subheader": staticmethod(lambda *a, **kw: None),
        "text": staticmethod(lambda *a, **kw: None),
    })()
    monkeypatch.setattr(module, "st", stub)
    return state


def test_render_summary_tab_resolves_endpoint_from_ui_config_and_env(monkeypatch):
    import frontend.components.summary_panel as module
    from frontend.config import load_config

    calls = []

    class _Response:
        status_code = 200

        @staticmethod
        def json():
            return {"status": "QA_FAILED", "request_id": "req_test", "verification_report": {"issues": []}}

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return _Response()

    monkeypatch.setattr(module.requests, "post", fake_post)

    # 1. Without LEGAL_RAG_SUMMARY_API_URL: falls back cleanly from load_config().local_api_url
    monkeypatch.delenv("LEGAL_RAG_SUMMARY_API_URL", raising=False)
    monkeypatch.delenv("LEGAL_RAG_API_URL", raising=False)
    monkeypatch.delenv("LEGAL_RAG_LOCAL_API_URL", raising=False)
    _stub_st(monkeypatch, module)
    module.render_summary_tab(load_config())
    assert calls[-1][0] == "http://127.0.0.1:8000/api/v1/summarize"

    # 2. Explicit active api_url (e.g. Cloud API selected in sidebar)
    _stub_st(monkeypatch, module)
    module.render_summary_tab(load_config(), api_url="https://cloud.example/api/v1/ask")
    assert calls[-1][0] == "https://cloud.example/api/v1/summarize"

    # 3. LEGAL_RAG_SUMMARY_API_URL as base URL vs full endpoint URL
    monkeypatch.setenv("LEGAL_RAG_SUMMARY_API_URL", "http://127.0.0.1:9000")
    _stub_st(monkeypatch, module)
    module.render_summary_tab(load_config())
    assert calls[-1][0] == "http://127.0.0.1:9000/api/v1/summarize"

    monkeypatch.setenv("LEGAL_RAG_SUMMARY_API_URL", "https://summary.example/api/v1/summarize")
    _stub_st(monkeypatch, module)
    module.render_summary_tab(load_config())
    assert calls[-1][0] == "https://summary.example/api/v1/summarize"


@pytest.mark.parametrize(
    "filename,raw_type,expected_name,expected_mime",
    [
        ("A.txt", "application/octet-stream", "judgment.txt", "text/plain; charset=utf-8"),
        ("A.txt", "", "judgment.txt", "text/plain; charset=utf-8"),
        ("case.pdf", "application/octet-stream", "judgment.pdf", "application/pdf"),
    ],
)
def test_render_summary_tab_resolves_upload_mime_from_extension(monkeypatch, filename, raw_type, expected_name, expected_mime):
    import frontend.components.summary_panel as module
    from frontend.config import load_config

    calls = []

    class _Upload:
        name = filename
        type = raw_type

        @staticmethod
        def getvalue():
            return b"Toa an quyet dinh chap nhan ly hon."

    class _Response:
        status_code = 200

        @staticmethod
        def json():
            return {"status": "QA_FAILED", "request_id": "req_test", "verification_report": {"issues": []}}

    monkeypatch.setattr(module.requests, "post", lambda url, **kw: calls.append((url, kw)) or _Response())
    _stub_st(monkeypatch, module)
    monkeypatch.setattr(module.st, "file_uploader", staticmethod(lambda *a, **kw: _Upload()))

    module.render_summary_tab(load_config())
    sent_name, sent_bytes, sent_mime = calls[-1][1]["files"]["file"]
    assert (sent_name, sent_bytes, sent_mime) == (expected_name, b"Toa an quyet dinh chap nhan ly hon.", expected_mime)
