"""Quota boundaries and the HTTP contract, with deterministic time and a mock pipeline."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
import yaml
from fastapi import Depends
from fastapi.testclient import TestClient

from api.errors import ApiError
from api.main import create_app
from api.rate_limit import (
    MemoryRateLimitBackend,
    RateLimitDecision,
    RateLimiter,
    RateLimitRule,
    enforce_session_rate_limit,
    load_rate_limit_config,
)
from api.settings import ApiSettings
from frontend.api_client import APIRequestError, ask
from orchestration.summarization_service import SummarizationService
from test.summarization.fakes import FakeJsonGateway
from test.summarization.test_pipeline import FIXTURE

ASK = "/api/v1/ask"
SUMMARIZE = "/api/v1/summarize"
BODY = {"query": "Xin chào"}


@pytest.fixture
def limited(api):
    clock = Mock(return_value=0.25)
    config = load_rate_limit_config().model_copy(update={
        "ask_per_ip": RateLimitRule(limit=3, window_seconds=60),
        "ask_per_session": RateLimitRule(limit=2, window_seconds=60),
        "sessions_per_ip": RateLimitRule(limit=1, window_seconds=60),
        "summarize_per_ip": RateLimitRule(limit=1, window_seconds=60),
    })
    app = api.client.app
    limiter = RateLimiter(config, clock=clock)
    app = create_app(settings=app.state.api_settings, service=app.state.ask_service, rate_limiter=limiter,
                     summary_service=SummarizationService(FakeJsonGateway()))
    client = TestClient(app, headers=api.auth, client=("192.0.2.1", 1234))
    return client, clock, limiter


@pytest.mark.req("NFR3.2-AC8")
@pytest.mark.req("FR10.8")
def test_summary_ip_quota_and_error_contract(limited, monkeypatch):
    client, _, _ = limited
    files = {"file": ("a.txt", FIXTURE.read_bytes(), "text/plain")}
    assert client.post(SUMMARIZE, files=files).status_code == 200
    with monkeypatch.context() as patch:
        patch.setattr("starlette.requests.Request.stream", Mock(side_effect=AssertionError("Upload was read")))
        response = client.post(SUMMARIZE, files=files)
        assert response.status_code == 429
        assert response.headers["Retry-After"] == "60"
        error = ApiError.model_validate(response.json())
        assert error.error_code == "RATE_LIMITED"
        assert error.details[0].loc == ["rate_limit", "ip"]
        assert response.headers["X-Query-ID"] == error.query_id
        assert error.query_id.startswith("sum_")
        with TestClient(client.app, client=("192.0.2.1", 1234)) as anonymous:
            assert anonymous.post(SUMMARIZE, files=files).status_code == 401

    for _ in range(3):
        assert client.post(ASK, json=BODY).status_code == 200
    assert client.post(ASK, json=BODY).status_code == 429


@pytest.mark.req("NFR3.2-AC3")
@pytest.mark.req("FR10.8")
def test_unauthenticated_uploads_preserve_summary_quota(limited):
    client, _, _ = limited
    files = {"file": ("a.txt", FIXTURE.read_bytes(), "text/plain")}
    with TestClient(client.app, client=("192.0.2.1", 1234)) as anonymous:
        for _ in range(3):
            assert anonymous.post(SUMMARIZE, files=files).status_code == 401
    assert client.post(SUMMARIZE, files=files).status_code == 200


@pytest.mark.req("NFR3.2-AC1")
@pytest.mark.parametrize("path", [ASK, ASK + "/stream"])
def test_shared_ip_quota_before_service_and_stream(api, limited, monkeypatch, path):
    client, clock, _ = limited
    service = client.app.state.ask_service
    run = Mock(wraps=service.run)
    monkeypatch.setattr(service, "run", run)
    for _ in range(3):
        assert client.post(ASK, json=BODY).status_code == 200
    for _ in range(3):
        response = client.post(path, json={**BODY, "query_id": "limited-query"})
        assert response.status_code == 429
        assert response.headers["content-type"] == "application/json"
        assert response.headers["X-Query-ID"] == "limited-query"
        assert response.headers["Retry-After"] == "60"
        error = ApiError.model_validate(response.json())
        assert error.query_id == "limited-query"
        assert error.error_code == "RATE_LIMITED"
        assert error.message == "Bạn gửi quá nhiều yêu cầu. Vui lòng thử lại sau ít phút."
        assert [detail.model_dump() for detail in error.details] == [
            {"loc": ["rate_limit", "ip"], "msg": "Vượt giới hạn theo ip; thử lại sau 60 giây", "type": "rate_limited"}
        ]
    assert run.call_count == 3
    clock.return_value += 60
    assert client.post(path, json=BODY).status_code == 200


@pytest.mark.req("NFR3.2-AC1")
@pytest.mark.parametrize("hits, denied_at, expected_wait", [
    pytest.param([1, 2, 3], 59, 2, id="near-window-end"),
    pytest.param([0, 0, 0], 0, 61, id="exact-rollover"),
    pytest.param([0, 0, 61, 61], 62, 29, id="previous-window-weight"),
])
def test_retry_after_is_first_accepted_second(limited, hits, denied_at, expected_wait):
    client, clock, _ = limited
    for now in hits:
        clock.return_value = now
        assert client.post(ASK, json=BODY).status_code == 200
    clock.return_value = denied_at
    response = client.post(ASK, json=BODY)
    assert response.status_code == 429
    wait = int(response.headers["Retry-After"])
    assert wait == expected_wait
    clock.return_value += wait - 1
    assert client.post(ASK, json=BODY).status_code == 429
    clock.return_value += 1
    assert client.post(ASK, json=BODY).status_code == 200


@pytest.mark.req("NFR3.2-AC2")
@pytest.mark.req("NFR3.2-AC7")
def test_session_across_peers_and_private_log(api, limited):
    first, _, _ = limited
    second = TestClient(first.app, headers=api.auth, client=("192.0.2.2", 1234))
    body = {**BODY, "session_id": "private-session"}
    assert first.post(ASK, json=body).status_code == 200
    assert second.post(ASK, json=body).status_code == 200
    response = second.post(ASK, json=body)
    assert response.status_code == 429
    assert response.json()["details"][0]["loc"] == ["rate_limit", "session"]
    event, = (e for e in api.sink.events if e.event_type == "rate_limited")
    assert (event.stage, event.status, event.error_code) == ("api", "rejected", "RATE_LIMITED")
    metadata = event.masked_metadata
    assert metadata["rate_limit_scope"] == "session"
    assert metadata["retry_after_seconds"] == 60
    assert metadata["http_status"] == 429
    assert len(metadata["client_hash"]) == 64
    for raw in ("192.0.2.2", "private-session"):
        assert raw not in event.model_dump_json()
    for _ in range(2):
        assert second.post(ASK, json=BODY).status_code == 200


@pytest.mark.req("NFR3.2-AC3")
def test_invalid_requests_never_consume_quota(limited):
    client, _, _ = limited
    for _ in range(10):
        assert client.post(ASK, headers={"X-API-Key": "incorrect"}, json=BODY).status_code == 401
        assert client.post(ASK, json={}).status_code == 422
        assert client.post(ASK, json={"query": "x" * 2001}).status_code == 422
    for _ in range(3):
        assert client.post(ASK, json=BODY).status_code == 200
    assert client.post(ASK, json={}).status_code == 422
    assert client.post(ASK, headers={"X-API-Key": "incorrect"}, json=BODY).status_code == 401


@pytest.mark.req("NFR3.2-AC4")
@pytest.mark.parametrize("proxies, suffix, different_client_status", [
    ([], "", 429),
    (["192.0.2.1"], "", 200),
    (["192.0.2.1", "192.0.2.2"], ", 192.0.2.2", 200),
])
def test_only_trusted_peer_can_forward_client_ip(limited, proxies, suffix, different_client_status):
    client, _, limiter = limited
    limiter.config = type(limiter.config).model_validate({
        **limiter.config.model_dump(), "trusted_proxies": proxies})
    for i, expected in enumerate((200, 200, 200, 429), start=1):
        headers = {"X-Forwarded-For": f"198.51.100.{i}, 203.0.113.10{suffix}"}
        assert client.post(ASK, headers=headers, json=BODY).status_code == expected
    headers = {"X-Forwarded-For": "203.0.113.10"}
    assert client.post(ASK, headers=headers, json=BODY).status_code == 429
    headers = {"X-Forwarded-For": f"203.0.113.11{suffix}"}
    assert client.post(ASK, headers=headers, json=BODY).status_code == different_client_status


@pytest.mark.req("NFR3.2-AC4")
@pytest.mark.parametrize("forwarded", ["", "203.0.113.10, invalid", "192.0.2.2, 192.0.2.1"])
def test_forwarded_chain_falls_back_to_peer(limited, forwarded):
    client, _, limiter = limited
    limiter.config = type(limiter.config).model_validate({
        **limiter.config.model_dump(), "trusted_proxies": ["192.0.2.1", "192.0.2.2"]})
    for _ in range(3):
        assert client.post(ASK, json=BODY).status_code == 200
    assert client.post(ASK, headers={"X-Forwarded-For": forwarded}, json=BODY).status_code == 429


@pytest.mark.req("NFR3.2-AC5")
def test_health_and_sessions_have_independent_budgets(limited):
    client, _, _ = limited

    @client.app.get("/session-test")
    def session_endpoint(_: None = Depends(enforce_session_rate_limit)):
        return {}

    assert client.get("/session-test").status_code == 200
    assert client.get("/session-test").status_code == 429
    for _ in range(3):
        assert client.post(ASK, json=BODY).status_code == 200
    assert client.post(ASK, json=BODY).status_code == 429
    for _ in range(5):
        assert client.get("/api/v1/health").status_code == 200


@pytest.mark.req("NFR3.2-AC6")
def test_backend_connection_error_fails_open_and_throttles_log(api, limited):
    client, clock, limiter = limited
    limiter.backend = Mock()
    limiter.backend.check_and_hit.side_effect = ConnectionError()
    for now, count in [(0, 1), (59.9, 1), (60, 2)]:
        clock.return_value = now
        assert client.post(ASK, json=BODY).status_code == 200
        assert sum(e.event_type == "rate_limit_backend_unavailable" for e in api.sink.events) == count


@pytest.mark.req("NFR3.2-AC1")
@pytest.mark.req("NFR3.2-AC6")
def test_rate_limit_without_ask_service(limited):
    client, _, limiter = limited
    client.app.state.ask_service = None

    @client.app.get("/session-test", dependencies=[Depends(enforce_session_rate_limit)])
    def session_endpoint():
        return {}

    assert client.get("/session-test").status_code == 200
    assert client.get("/session-test").status_code == 429
    limiter.backend = Mock()
    limiter.backend.check_and_hit.side_effect = ConnectionError()
    assert client.get("/session-test").status_code == 200


@pytest.mark.req("NFR3.2-AC7")
def test_hash_key_minimum_length(monkeypatch):
    config = load_rate_limit_config()
    key = "é" * 31
    monkeypatch.setenv("LEGAL_RAG_SESSION_HASH_KEY", key)
    with pytest.raises(ValueError, match="LEGAL_RAG_SESSION_HASH_KEY requires at least 32 characters"):
        RateLimiter(config)
    for length in (32, 33):
        key = "é" * length
        monkeypatch.setenv("LEGAL_RAG_SESSION_HASH_KEY", key)
        assert RateLimiter(config)._secret == key.encode()


@pytest.mark.req("NFR3.2-AC1")
def test_backend_denial_requires_scope(limited):
    client, _, limiter = limited
    limiter.backend = Mock()
    limiter.backend.check_and_hit.return_value = RateLimitDecision(False, None, 5)
    with pytest.raises(RuntimeError, match="RateLimitBackend returned allowed=False without scope"):
        client.post(ASK, json=BODY)


@pytest.mark.req("NFR3.2-AC1")
def test_weighted_retry_and_longest_blocked_scope():
    backend = MemoryRateLimitBackend()
    keys = [("ip:client", 4, 60), ("session:one", 4, 120)]
    for _ in range(4):
        assert backend.check_and_hit(keys, now=0).allowed
    decision = backend.check_and_hit(keys, now=50)
    assert (decision.scope, decision.retry_after_seconds) == ("session", 71)
    assert backend.check_and_hit(keys[:1], now=65).allowed
    decision = backend.check_and_hit(keys[:1], now=66)
    assert (decision.scope, decision.retry_after_seconds) == ("ip", 10)
    assert backend.check_and_hit(keys[:1], now=76).allowed


@pytest.mark.req("NFR3.2-AC1")
def test_concurrent_hits_share_one_counter_and_cleanup():
    backend = MemoryRateLimitBackend()
    with ThreadPoolExecutor(max_workers=8) as pool:
        hits = list(pool.map(lambda _: backend.check_and_hit([("ip:old", 10, 60)], now=0), range(100)))
    assert sum(hit.allowed for hit in hits) == 10
    for _ in range(900):
        backend.check_and_hit([("ip:active", 1, 60)], now=120)
    assert set(backend._windows) == {"ip:active"}


@pytest.mark.req("NFR3.2-AC1")
@pytest.mark.parametrize("override", [
    {"unknown": True}, {"enabled": 1}, {"backend": "unknown"}, {"trusted_proxies": ["bogus"]},
    {"ask_per_ip": {"limit": 0, "window_seconds": 60}},
    {"ask_per_ip": {"limit": 2, "window_seconds": True}},
    {"ask_per_ip": {"limit": 2, "window_seconds": 60, "extra": 1}},
    {"summarize_per_ip": {"limit": 0, "window_seconds": 60}},
    pytest.param(None, id="missing-summarize-per-ip"),
])
def test_invalid_configuration(monkeypatch, override):
    section = load_rate_limit_config().model_dump(mode="json")
    if override is None:
        del section["summarize_per_ip"]
    else:
        section.update(override)
    contents = yaml.safe_dump({"rate_limit": section})
    monkeypatch.setattr("pathlib.Path.read_text", lambda *args, **kwargs: contents)
    with pytest.raises(ValueError):
        load_rate_limit_config()


@pytest.mark.req("NFR3.2-AC1")
def test_environment_override_disables_limits(api):
    settings = ApiSettings.from_env({"LEGAL_RAG_API_KEYS": api.key, "LEGAL_RAG_RATE_LIMIT": "false",
                                     "LEGAL_RAG_RATE_LIMIT_CONFIG": "configs/api_limits.yaml"})
    app = create_app(settings=settings, service=api.client.app.state.ask_service)
    client = TestClient(app, headers=api.auth)
    for _ in range(11):
        assert client.post(ASK, json={**BODY, "session_id": "one"}).status_code == 200


@pytest.mark.req("IR1.3-AC2")
@pytest.mark.req("NFR3.2-AC1")
@pytest.mark.parametrize("headers, wait", [({"Retry-After": "17"}, "17 giây"), ({}, "ít phút")])
def test_frontend_reports_wait_without_parsing_stream(monkeypatch, headers, wait):
    response = Mock(status_code=429, headers=headers)
    monkeypatch.setattr("frontend.api_client.requests.post", Mock(return_value=response))
    with pytest.raises(APIRequestError, match=f"Vui lòng thử lại sau {wait}") as exc:
        ask("Xin chào", api_url="http://testserver/api/v1/ask/stream")
    assert exc.value.error_code == "RATE_LIMITED"
    response.close.assert_called_once()


@pytest.mark.req("NFR3.2-AC4")
def test_launcher_leaves_forwarded_for_to_the_limiter(limited):
    """Through Uvicorn's real app loading: its proxy middleware would let a loopback client pick its IP."""
    import uvicorn

    from api.__main__ import build_config

    client, _, _ = limited

    def statuses(config: uvicorn.Config, prefix: str) -> list[int]:
        config.load()
        loopback = TestClient(config.loaded_app, headers=client.headers, client=("127.0.0.1", 5000))
        return [loopback.post(ASK, json=BODY, headers={"X-Forwarded-For": f"{prefix}.{i}"}).status_code
                for i in range(4)]

    launcher = build_config(client.app, log_config=None, proxy_headers=True)
    assert launcher.proxy_headers is False
    assert statuses(launcher, "198.51.100") == [200, 200, 200, 429]
    # Control: Uvicorn's default middleware rewrites the client from the header, so the quota never trips.
    default = uvicorn.Config(client.app, log_config=None, forwarded_allow_ips="127.0.0.1")
    assert statuses(default, "203.0.113") == [200, 200, 200, 200]
