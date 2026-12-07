"""HTTP requests wait for pipeline capacity before dispatching worker threads."""
import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock, Mock

import anyio.to_thread
import pytest
from fastapi.testclient import TestClient
from starlette.concurrency import run_in_threadpool

from test.api.test_sse_endpoint import LEGAL, read_stream

ASK = "/api/v1/ask"


@pytest.fixture
def api(make_api):
    harness = make_api(max_concurrency=1)
    with TestClient(harness.client.app, headers=harness.auth, raise_server_exceptions=False) as http:
        harness.client = http
        yield harness


def wait_for_queue(slots, count):
    deadline = time.monotonic() + 5
    while slots.queued() != count:
        assert time.monotonic() < deadline, f"Timed out waiting for {count} queued requests"
        time.sleep(0.01)


@pytest.mark.req("IR2.1")
def test_ask_waits_before_using_worker(api, monkeypatch):
    http = api.client
    slots = http.app.state.pipeline_slots
    worker = AsyncMock(wraps=run_in_threadpool)
    monkeypatch.setattr("api.routes.ask.run_in_threadpool", worker)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with slots:
            request = pool.submit(http.post, ASK, json={"query": LEGAL})
            wait_for_queue(slots, 1)
            worker.assert_not_called()
        assert request.result(timeout=5).status_code == 200
    worker.assert_awaited_once()


@pytest.mark.req("IR2.1")
def test_ask_serves_waiters_in_arrival_order(api, monkeypatch):
    http = api.client
    slots = http.app.state.pipeline_slots
    service = http.app.state.ask_service
    run = service.run
    order = []

    def record_query(body, **kwargs):
        order.append(body.query)
        return run(body, **kwargs)

    monkeypatch.setattr(service, "run", record_query)
    second_query = "Nữ phải đủ bao nhiêu tuổi để kết hôn?"
    with ThreadPoolExecutor(max_workers=2) as pool:
        with slots:
            first = pool.submit(http.post, ASK, json={"query": LEGAL})
            wait_for_queue(slots, 1)
            second = pool.submit(http.post, ASK, json={"query": second_query})
            wait_for_queue(slots, 2)
        assert first.result(timeout=5).status_code == 200
        assert second.result(timeout=5).status_code == 200
    assert order == [LEGAL, second_query]


@pytest.mark.req("IR2.1")
def test_ask_releases_slot_on_error(api, monkeypatch):
    http = api.client
    slots = http.app.state.pipeline_slots
    monkeypatch.setattr(http.app.state.ask_service, "run", Mock(side_effect=RuntimeError))
    response = http.post(ASK, json={"query": LEGAL})
    assert response.status_code == 500
    assert response.json()["error_code"] == "INTERNAL_ERROR"
    assert slots.acquire(blocking=False)
    slots.release()
    assert slots.queued() == 0


@pytest.mark.req("IR2.2")
def test_stream_waits_before_submitting_work(api, monkeypatch):
    slots = api.client.app.state.pipeline_slots
    submitted = []
    run_in_executor = asyncio.base_events.BaseEventLoop.run_in_executor

    def record_submission(loop, executor, func, *args):
        submitted.append(getattr(func, "__name__", None))
        return run_in_executor(loop, executor, func, *args)

    monkeypatch.setattr(asyncio.base_events.BaseEventLoop, "run_in_executor", record_submission)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with slots:
            request = pool.submit(read_stream, api, LEGAL)
            wait_for_queue(slots, 1)
            assert "work" not in submitted
        _, events = request.result(timeout=5)
    assert events[-1][0] == "final"
    assert submitted.count("work") == 1


@pytest.mark.req("IR2.2")
def test_stream_releases_slot_on_error(api, monkeypatch):
    slots = api.client.app.state.pipeline_slots
    monkeypatch.setattr(api.client.app.state.ask_service, "run", Mock(side_effect=RuntimeError))
    _, events = read_stream(api, LEGAL)
    assert events[-1][0] == "error"
    assert events[-1][1]["error_code"] == "INTERNAL_ERROR"
    assert slots.acquire(blocking=False)
    slots.release()
    assert slots.queued() == 0


@pytest.mark.req("IR2.1")
def test_health_stays_responsive_with_six_queued_requests(api):
    http = api.client
    slots = http.app.state.pipeline_slots

    def set_worker_limit(tokens):
        limiter = anyio.to_thread.current_default_thread_limiter()
        previous = limiter.total_tokens
        limiter.total_tokens = tokens
        return previous

    previous = http.portal.call(set_worker_limit, 4)
    try:
        with ThreadPoolExecutor(max_workers=7) as pool:
            with slots:
                requests = [pool.submit(http.post, ASK, json={"query": LEGAL}) for _ in range(6)]
                wait_for_queue(slots, 6)
                health = pool.submit(http.get, "/api/v1/health")
                assert health.result(timeout=2).status_code == 200
            assert all(request.result(timeout=5).status_code == 200 for request in requests)
    finally:
        http.portal.call(set_worker_limit, previous)
