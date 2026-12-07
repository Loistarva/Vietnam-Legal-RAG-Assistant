import json
import re
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from api.export_openapi import SNAPSHOT
from api.main import create_app
from api.rate_limit import RateLimitRule
from api.slots import FairSlots
from monitoring.structured_logger import StructuredLogger
from orchestration.events import StageEmitter
from schemas.models import AskRequest
from sessions.hashing import generate_session_id, session_hash
from sessions.manager import SessionManager
from sessions.store import InMemorySessionStore, SqliteSessionStore
from test.api.test_sse_endpoint import read_stream

KEY = b"sessions-test-hmac-signing-key-thirty-two-chars"
ASK = "/api/v1/ask"
ROOT = "/api/v1/sessions/"
LEGAL = "Nam phải đủ bao nhiêu tuổi để kết hôn?"


@pytest.fixture
def manager(api):
    store = InMemorySessionStore()
    manager = SessionManager(store, KEY)
    api.client.app.state.session_manager = manager
    yield manager
    store.close()


@pytest.mark.req("FR7.2-AC1")
@pytest.mark.req("FR7.5-AC2")
def test_replay_completed_turns_in_order_including_cache_hit(api, manager, monkeypatch):
    service = api.client.app.state.ask_service
    first = api.client.post(ASK, headers=api.auth, json={"query": LEGAL}).json()
    sid = first["session_id"]
    assert re.fullmatch(r"s_[A-Za-z0-9_-]{32}", sid)
    stored = manager.store.list_turns(sid, now=manager.clock())[0]
    versions = json.loads(stored.versions_json)
    assert all(versions.values())
    cache = Mock()
    cache.lookup.return_value = (dict(display={key: first[key] for key in (
        "answer", "citations", "evidence", "status", "grounding_status", "disclaimer", "route")},
        versions=versions, trace={}, served_from_query_id=first["query_id"]), 1.0)
    service.pipeline.configure_caches()
    monkeypatch.setattr(service, "answer_cache", cache)
    hit = api.client.post(ASK, headers=api.auth, json={"query": LEGAL}).json()
    assert api.generator.calls == 1
    sid = hit["session_id"]
    monkeypatch.setattr(service, "answer_cache", None)
    clarify = api.client.post(ASK, headers=api.auth, json={"session_id": sid, "query": LEGAL + " [mock:clarify]"}).json()
    abstain = api.client.post(ASK, headers=api.auth, json={"session_id": sid, "query": "Mức thuế thu nhập cá nhân?"}).json()
    monkeypatch.setattr(service, "run", Mock(side_effect=AssertionError("Replay invoked pipeline")))
    result = api.client.post(ROOT + "turns", headers=api.auth, json={"session_id": sid}).json()
    assert [t["turn_index"] for t in result["turns"]] == [1, 2, 3]
    assert [t["display"]["status"] for t in result["turns"]] == ["SUCCESS", "NEEDS_CLARIFICATION", "ABSTAIN"]
    for turn, response in zip(result["turns"], [hit, clarify, abstain], strict=True):
        assert turn["asked_at"]
        for key, value in turn["display"].items():
            assert value == response[key]
        assert {"evidence", "citations", "disclaimer", "as_of_date", "as_of_date_source"} <= turn["display"].keys()
    assert json.loads(manager.store.list_turns(sid, now=manager.clock())[0].versions_json) == versions
    stored_rows = manager.store.list_turns(sid, now=manager.clock())
    for turn, row in zip(result["turns"], stored_rows, strict=True):
        assert turn["versions"] == json.loads(row.versions_json)
        assert set(turn["versions"]) == {"prompt_version", "corpus_version", "retrieval_config_version",
                                         "threshold_config_version", "model"}
    assert result["turns"][0]["versions"] == versions
    spec = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert "versions" in spec["components"]["schemas"]["SessionTurn"]["required"]
    assert "SessionTurnVersions" in spec["components"]["schemas"]


@pytest.mark.req("FR7.1-AC3")
@pytest.mark.parametrize("path", [ASK, ASK + "/stream"])
def test_request_logs_only_session_hash(api, manager, tmp_path, monkeypatch, path):
    sid = api.client.post(ASK, headers=api.auth, json={"query": LEGAL}).json()["session_id"]
    path_log = tmp_path / "events.jsonl"
    logger = StructuredLogger(path_log)
    monkeypatch.setattr(api.client.app.state.ask_service, "sink", logger)
    try:
        response = api.client.post(path, headers=api.auth, json={"query": LEGAL, "session_id": sid})
        assert response.status_code == 200 and sid in response.text
        assert logger.flush()
    finally:
        logger.close()
    raw = path_log.read_text(encoding="utf-8")
    assert sid not in raw
    events = [json.loads(line) for line in raw.splitlines()]
    assert {e["stage"] for e in events} >= {"api", "response", "session", "gate"}
    assert all(e["masked_metadata"]["session_hash"] == session_hash(sid, KEY) for e in events)
    assert len(manager.turns(sid).turns) == 2


@pytest.mark.req("FR7.1-AC3")
def test_new_stream_session_hash_matches_recorded_session(api, manager):
    _, events = read_stream(api, LEGAL)
    sid = events[-1][1]["session_id"]
    digest = session_hash(sid, KEY)
    for event in api.sink.events:
        assert event.masked_metadata["session_hash"] == digest
        assert sid not in event.model_dump_json()


@pytest.mark.req("FR7.2")
def test_stream_turn_is_stored_only_with_its_final_event(api, manager, monkeypatch):
    """The client is still there at the first disconnect check and gone at the next one."""
    from starlette.requests import Request

    checks = []

    async def leaves_after_first_check(self):
        checks.append(True)
        return len(checks) > 1

    record = Mock(wraps=manager.record_turn)
    monkeypatch.setattr(manager, "record_turn", record)
    monkeypatch.setattr(Request, "is_disconnected", leaves_after_first_check)
    _, events = read_stream(api, LEGAL)
    finals = [data for name, data in events if name == "final"]
    assert record.call_count == len(finals) == 1
    assert finals[0]["session_id"]
    monkeypatch.setattr(Request, "is_disconnected", lambda self: _true())
    record.reset_mock()
    _, events = read_stream(api, LEGAL)
    assert [name for name, _ in events] == ["status"] * len(events)
    record.assert_not_called()


async def _true():
    return True


@pytest.mark.req("FR7.2-AC1")
def test_queued_stream_uses_latest_turn(api, manager, monkeypatch):
    sid = api.client.post(ASK, headers=api.auth, json={"query": LEGAL}).json()["session_id"]
    waiting = threading.Event()

    class ObservedSlot(FairSlots):
        def acquire(self, blocking=True, timeout=None):
            if not blocking:
                waiting.set()
            return super().acquire(blocking=blocking, timeout=timeout)

    slots = ObservedSlot(1)
    monkeypatch.setattr(api.client.app.state, "pipeline_slots", slots)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with slots:
            waiting.clear()
            queued = pool.submit(read_stream, api, "Có đăng ký kết hôn", session_id=sid)
            assert waiting.wait(timeout=5)
            previous = AskRequest(query=LEGAL + " [mock:clarify]", session_id=sid)
            context = manager.begin_turn(sid)
            outcome = api.client.app.state.ask_service.run(previous, session_context=context)
            manager.record_turn(context, previous, outcome, StageEmitter(outcome.response.query_id))
        query_id, events = queued.result(timeout=10)
    assert events[-1][0] == "final" and events[-1][1]["session_id"] == sid
    turns = manager.store.list_turns(sid, now=manager.clock())
    assert [(turn.turn_index, turn.clarification_round) for turn in turns] == [(1, 0), (2, 1), (3, 2)]
    assert turns[-1].query_id == query_id


@pytest.mark.req("FR7.2-AC4")
@pytest.mark.req("FR7.2-AC5")
def test_unknown_and_store_fault_preserve_answer(api, manager, monkeypatch):
    first = api.client.post(ASK, headers=api.auth, json={"query": LEGAL}).json()
    for supplied, event in [("session_abc", "session_unknown"), (None, "store_failed")]:
        if supplied is None:
            monkeypatch.setattr(manager.store, "append_turn", Mock(side_effect=OSError("unavailable")))
        result = api.client.post(ASK, headers=api.auth, json={"query": LEGAL, "session_id": supplied}).json()
        assert result["session_id"] is None
        assert any(e.event_type == event and e.stage == "session" for e in api.sink.events)
        for key in first.keys() - {"timings", "query_id", "session_id"}:
            assert result[key] == first[key]


@pytest.mark.req("FR7.2-AC5")
@pytest.mark.parametrize("method", ["list_turns", "append_turn"])
def test_store_fault_keeps_client_session(api, manager, monkeypatch, method):
    """A store fault is not a reason to drop a live session: the client gets its own id back."""
    sid = api.client.post(ASK, headers=api.auth, json={"query": LEGAL}).json()["session_id"]
    monkeypatch.setattr(manager.store, method, Mock(side_effect=OSError("unavailable")))
    assert api.client.post(ASK, headers=api.auth, json={"query": LEGAL, "session_id": sid}).json()["session_id"] == sid
    _, events = read_stream(api, LEGAL, session_id=sid)
    assert [data["session_id"] for name, data in events if name == "final"] == [sid]
    assert any(e.event_type == "store_failed" and e.stage == "session" for e in api.sink.events)


@pytest.mark.req("FR7.2-AC6")
def test_rejections_precede_session_work(api, manager, monkeypatch):
    limiter = api.client.app.state.rate_limiter
    limiter.clock = lambda: 100.0
    limiter.config = limiter.config.model_copy(update={"ask_per_ip": RateLimitRule(limit=1, window_seconds=60)})
    assert api.client.post(ASK, headers=api.auth, json={"query": LEGAL}).status_code == 200
    begin = Mock(wraps=manager.begin_turn)
    monkeypatch.setattr(manager, "begin_turn", begin)
    for path in (ASK, ASK + "/stream"):
        assert api.client.post(path, json={"query": LEGAL}).status_code == 401
        assert api.client.post(path, headers=api.auth, json={}).status_code == 422
        assert api.client.post(path, headers=api.auth, json={"query": LEGAL}).status_code == 429
    begin.assert_not_called()


@pytest.mark.req("FR7.5-AC3")
@pytest.mark.parametrize("action", ["lookup", "turns", "delete"])
def test_endpoints_auth_validate_and_rate_limit(api, manager, action):
    sid = api.client.post(ASK, headers=api.auth, json={"query": LEGAL}).json()["session_id"]
    body = {"session_ids": [sid]} if action == "lookup" else {"session_id": sid}
    path = ROOT + action
    limiter = api.client.app.state.rate_limiter
    limiter.clock = lambda: 100.0
    limiter.config = limiter.config.model_copy(update={"sessions_per_ip": RateLimitRule(limit=1, window_seconds=60)})
    manager.config = manager.config.model_copy(update={"max_lookup_ids": 1})
    for headers in ({}, {"X-API-Key": "wrong-key"}):
        result = api.client.post(path, headers=headers, json={})
        assert result.status_code == 401 and result.json()["error_code"] == "AUTH_REQUIRED"
    assert api.client.post(path, headers=api.auth, json={}).status_code == 422
    if action == "lookup":
        oversized = {"session_ids": [sid, generate_session_id()]}
        assert api.client.post(path, headers=api.auth, json=oversized).status_code == 422
    assert api.client.post(path, headers=api.auth, json=body).status_code == (204 if action == "delete" else 200)
    assert api.client.post(path, headers=api.auth, json=body).status_code == 429
    assert api.client.post(path, headers=api.auth, json={}).status_code == 422
    if action == "lookup":
        assert api.client.post(path, headers=api.auth, json=oversized).status_code == 422


@pytest.mark.req("FR7.4-AC1")
@pytest.mark.req("FR7.4-AC2")
@pytest.mark.req("FR7.5-AC1")
def test_delete_sqlite_session_and_repeat(api, tmp_path):
    db = tmp_path / "sessions.sqlite3"
    store = SqliteSessionStore(db)
    manager = SessionManager(store, KEY)
    app = create_app(settings=api.client.app.state.api_settings, service=api.client.app.state.ask_service,
                     session_manager=manager)
    with TestClient(app, headers=api.auth) as client:
        sid = client.post(ASK, json={"query": LEGAL}).json()["session_id"]
        assert [row["session_id"] for row in client.post(ROOT + "lookup", json={
            "session_ids": [sid, generate_session_id()]}).json()["sessions"]] == [sid]
        for _ in range(2):
            assert client.post(ROOT + "delete", json={"session_id": sid}).status_code == 204
        assert client.post(ROOT + "lookup", json={"session_ids": [sid]}).json()["sessions"] == []
        result = client.post(ROOT + "turns", json={"session_id": sid})
        assert result.status_code == 404 and result.json()["error_code"] == "SESSION_NOT_FOUND"
    store.close()
    with sqlite3.connect(db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM turns").fetchone() == (0,)


@pytest.mark.req("FR7.2-AC1")
def test_versions_follow_completed_run_not_cache_lookup(api, manager, monkeypatch):
    from caching.backend import MemoryCacheBackend
    from caching.layers import AnswerCache

    service = api.client.app.state.ask_service
    service.pipeline.configure_caches()
    lookup = service.pipeline.answer_versions()
    # A cache miss whose lookup identity names the primary model while the run used another one.
    monkeypatch.setattr(service.pipeline, "answer_versions", lambda: {**lookup, "model": "lookup-primary"})
    monkeypatch.setattr(service, "answer_cache", AnswerCache(MemoryCacheBackend()))
    body = api.client.post(ASK, headers=api.auth, json={"query": LEGAL}).json()
    stored = manager.store.list_turns(body["session_id"], now=manager.clock())[0]
    model = json.loads(stored.versions_json)["model"]
    assert model and model != "lookup-primary"
