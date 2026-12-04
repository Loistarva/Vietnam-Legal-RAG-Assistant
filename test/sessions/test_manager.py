import json
import re

import pytest

from orchestration.ask_service import AskOutcome
from orchestration.events import StageEmitter
from schemas.models import AskRequest, AskResponse
from sessions.manager import SessionManager
from sessions.store import SqliteSessionStore


@pytest.mark.req("FR7.2-AC1")
@pytest.mark.req("FR7.2-AC2")
@pytest.mark.parametrize("status,fields", [
    ("SUCCESS", {"answer": "TEXT"}),
    ("NEEDS_CLARIFICATION", {"clarification": "TEXT"}),
    ("ABSTAIN", {"abstention_message": "TEXT"}),
    ("ERROR", {"error": {"message": "TEXT", "retryable": False}, "error_code": "INTERNAL_ERROR"}),
])
def test_mask_before_sqlite_write(tmp_path, status, fields):
    path = tmp_path / "sessions.sqlite3"
    store = SqliteSessionStore(path)
    manager = SessionManager(store, b"sessions-test-hmac-signing-key-thirty-two-chars")
    pii = "person@example.org, 0912345678, 123456789012"
    request = AskRequest(query=pii + " luật" * 30)
    context = manager.begin_turn(None)
    assert re.fullmatch(r"s_[A-Za-z0-9_-]{32}", context.session_id)
    fields = json.loads(json.dumps(fields).replace("TEXT", pii))
    response = AskResponse(query_id="first", route="NON_LEGAL", status=status, grounding_status="NOT_RUN",
                           as_of_date="2012-12-31", as_of_date_source="query_text", disclaimer="Luật", **fields)
    manager.record_turn(context, request, AskOutcome(response=response, effective_query=pii),
                        StageEmitter("first"))
    assert response.session_id == context.session_id
    rows = store.list_turns(context.session_id, now=manager.clock())
    masked = "[REDACTED_EMAIL], [REDACTED_PHONE], [REDACTED_ID]"
    assert rows[0].effective_query_masked == masked
    assert manager.lookup([context.session_id]).sessions[0].title == rows[0].question_masked[:80] + "…"
    assert masked in rows[0].response_json
    assert set(json.loads(rows[0].versions_json)) == {
        "prompt_version", "corpus_version", "retrieval_config_version", "threshold_config_version", "model"}
    store.close()
    for file in tmp_path.glob("sessions.sqlite3*"):
        contents = file.read_bytes()
        assert all(value.encode() not in contents for value in pii.split(", "))
