"""Dev 2 executes with Streamlit installed; checks final-response gating in the UI."""
import json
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
