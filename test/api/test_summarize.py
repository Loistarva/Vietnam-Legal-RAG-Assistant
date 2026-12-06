"""Dev 2 runs after installing API/multipart dependencies; not silently skipped."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from starlette.concurrency import run_in_threadpool

from api.main import create_app
from api.settings import ApiSettings
from orchestration.summarization_service import SummarizationService
from orchestration.wiring import ServiceSettings, build_ask_service
from summarization.config import SummaryConfig
from test.summarization.fakes import FakeJsonGateway
from test.summarization.test_pipeline import FIXTURE

KEY = "summary-test-key-not-a-production-secret"
pytestmark = pytest.mark.req("FR10.8")


def client(defect=None, config=None):
    return TestClient(create_app(settings=ApiSettings(api_keys=KEY, summary_max_concurrency=1),
        service=build_ask_service(ServiceSettings(mode="mock")),
        summary_service=SummarizationService(FakeJsonGateway(defect=defect), config)))


def test_auth_happens_before_summary_model():
    with client() as http:
        result = http.post("/api/v1/summarize", files={"file": ("a.txt", FIXTURE.read_bytes(), "text/plain")})
    assert result.status_code == 401


@pytest.mark.parametrize("defect,status", [(None, "PASS"), ("incomplete", "QA_FAILED")])
def test_summary_contract_and_business_failure(defect, status):
    with client(defect) as http:
        result = http.post("/api/v1/summarize", headers={"X-API-Key": KEY},
                           files={"file": ("a.txt", FIXTURE.read_bytes(), "text/plain")})
    assert result.status_code == 200
    assert result.json()["status"] == status
    if status == "QA_FAILED":
        assert result.json()["summary"] is None


@pytest.mark.parametrize("raw,media,code,http_code", [(b"", "text/plain", "EMPTY_DOCUMENT", 422),
    (b"bad", "application/pdf", "UNSUPPORTED_FILE_TYPE", 415),
    (b"\xff", "text/plain", "UNSUPPORTED_FILE_TYPE", 415)])
def test_summary_error_envelope(raw, media, code, http_code):
    with client() as http:
        result = http.post("/api/v1/summarize", headers={"X-API-Key": KEY}, files={"file": ("a", raw, media)})
    assert result.status_code == http_code
    assert result.json()["error_code"] == code


def test_summary_openapi_declares_multipart_and_auth():
    with client() as http:
        spec = http.get("/openapi.json").json()
    op = spec["paths"]["/api/v1/summarize"]["post"]
    assert "multipart/form-data" in op["requestBody"]["content"]
    assert op["security"]


def test_summary_does_not_hold_question_answer_slot():
    entered, release = threading.Event(), threading.Event()
    class WaitingGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            entered.set()
            assert release.wait(5), "test failed to release summary gateway"
            return super().generate_json(prompt, schema, before_attempt=before_attempt)
    app = create_app(settings=ApiSettings(api_keys=KEY, max_concurrency=1, summary_max_concurrency=1),
        service=build_ask_service(ServiceSettings(mode="mock")),
        summary_service=SummarizationService(WaitingGateway()))
    with TestClient(app) as http, ThreadPoolExecutor(max_workers=2) as pool:
        summary = pool.submit(http.post, "/api/v1/summarize", headers={"X-API-Key": KEY},
                              files={"file": ("a.txt", FIXTURE.read_bytes(), "text/plain")})
        try:
            assert entered.wait(2)
            ask = pool.submit(http.post, "/api/v1/ask", headers={"X-API-Key": KEY},
                              json={"query": "Nam phải đủ bao nhiêu tuổi để kết hôn?"})
            assert ask.result(timeout=2).status_code == 200
            assert not summary.done()
        finally:
            release.set()
        assert summary.result(timeout=5).status_code == 200


@pytest.fixture
def summary_worker(monkeypatch):
    worker = AsyncMock(wraps=run_in_threadpool)
    monkeypatch.setattr("api.routes.summarize.run_in_threadpool", worker)
    return worker


def test_summary_waits_for_slot_before_using_worker(summary_worker, monkeypatch):
    with client() as http, ThreadPoolExecutor(max_workers=1) as pool:
        slots = http.app.state.summary_slots
        acquire = slots.acquire
        waiting = threading.Event()

        def record_acquire(*args, **kwargs):
            waiting.set()
            return acquire(*args, **kwargs)

        assert acquire(blocking=False)
        try:
            monkeypatch.setattr(slots, "acquire", record_acquire)
            upload = pool.submit(http.post, "/api/v1/summarize", headers={"X-API-Key": KEY},
                                 files={"file": ("a.txt", FIXTURE.read_bytes(), "text/plain")})
            assert waiting.wait(5)
            time.sleep(0.3)
            summary_worker.assert_not_called()
            assert not upload.done()
        finally:
            slots.release()
        assert upload.result(timeout=5).status_code == 200
        summary_worker.assert_awaited_once()


def test_summary_slot_wait_timeout_preserves_capacity(summary_worker):
    with client(config=SummaryConfig(deadline_seconds=0.5)) as http:
        slots = http.app.state.summary_slots
        assert slots.acquire(blocking=False)
        try:
            response = http.post("/api/v1/summarize", headers={"X-API-Key": KEY},
                                 files={"file": ("a.txt", FIXTURE.read_bytes(), "text/plain")})
            assert response.status_code == 504
            assert response.json()["error_code"] == "LLM_TIMEOUT"
            assert response.json()["retryable"] is True
            summary_worker.assert_not_called()
        finally:
            slots.release()
        assert slots.acquire(blocking=False)
        assert not slots.acquire(blocking=False)
        slots.release()


def test_upload_timeout_is_distinct_from_model_timeout():
    import asyncio
    import httpx
    app = create_app(settings=ApiSettings(api_keys=KEY), service=build_ask_service(ServiceSettings(mode="mock")),
        summary_service=SummarizationService(FakeJsonGateway(), SummaryConfig(deadline_seconds=0.03)))
    async def run():
        async def slow_upload():
            await asyncio.sleep(0.10)
            yield b'--slow\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\na\r\n--slow--\r\n'
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
            return await http.post("/api/v1/summarize", content=slow_upload(),
                                   headers={"X-API-Key": KEY, "Content-Type": "multipart/form-data; boundary=slow"})
    response = asyncio.run(run())
    assert response.status_code == 408
    assert response.json()["error_code"] == "UPLOAD_TIMEOUT"
    assert response.json()["retryable"] is True


def test_invalid_multipart_fields_are_nonretryable():
    with client() as http:
        response = http.post("/api/v1/summarize", headers={"X-API-Key": KEY},
                             files={"file": ("a.txt", FIXTURE.read_bytes(), "text/plain")}, data={"unexpected": "x"})
    assert response.status_code == 422
    assert response.json()["error_code"] == "INVALID_REQUEST" and response.json()["retryable"] is False


@pytest.mark.req("NFR10.3")
def test_large_upload_above_1mb_stays_in_memory_without_disk_rollover(monkeypatch):
    import tempfile

    rollover_calls = []
    original_rollover = tempfile.SpooledTemporaryFile.rollover

    def tracking_rollover(self, *args, **kwargs):
        rollover_calls.append(True)
        return original_rollover(self, *args, **kwargs)

    monkeypatch.setattr(tempfile.SpooledTemporaryFile, "rollover", tracking_rollover)
    payload = b"A" * 1_500_000  # > Starlette default 1 MB spool_max_size
    with client() as http:
        response = http.post(
            "/api/v1/summarize",
            headers={"X-API-Key": KEY},
            files={"file": ("large.txt", payload, "text/plain")},
        )
    assert response.status_code in {200, 422}
    if response.status_code == 422:
        assert response.json()["error_code"] == "DOCUMENT_LIMIT_EXCEEDED"
    assert rollover_calls == []


@pytest.mark.parametrize("content_type", ["application/octet-stream", ""])
def test_txt_upload_with_generic_or_empty_mime_is_accepted(content_type):
    with client() as http:
        result = http.post(
            "/api/v1/summarize",
            headers={"X-API-Key": KEY},
            files={"file": ("A.txt", FIXTURE.read_bytes(), content_type)},
        )
    assert result.status_code == 200
    assert result.json()["status"] == "PASS"


@pytest.mark.parametrize("raw", [b"abc\x00def", b"\xff\xfe"])
def test_txt_upload_with_generic_mime_still_rejects_binary_or_invalid_utf8(raw):
    with client() as http:
        result = http.post(
            "/api/v1/summarize",
            headers={"X-API-Key": KEY},
            files={"file": ("A.txt", raw, "application/octet-stream")},
        )
    assert result.status_code == 415
    assert result.json()["error_code"] == "UNSUPPORTED_FILE_TYPE"


def test_txt_upload_with_pdf_form_feed_and_eof_control_chars_is_accepted():
    text = FIXTURE.read_text(encoding="utf-8")
    raw = text.replace("\n", "\x0c\n", 1).replace("\n", "\x0b", 1).encode("utf-8") + b"\x1a"
    with client() as http:
        result = http.post(
            "/api/v1/summarize",
            headers={"X-API-Key": KEY},
            files={"file": ("A.txt", raw, "application/octet-stream")},
        )
    assert result.status_code == 200
    assert result.json()["status"] == "PASS"
