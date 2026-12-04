"""Authenticated, bounded multipart upload; all business logic lives in the service."""
import threading
import time
import asyncio
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from api.errors import ApiError, SummaryApiError, error_response
from api.security.api_key_guard import require_api_key
from orchestration.summarization_service import build_summarization_service
from schemas.models import SummarizationResponse
from summarization.config import load_config
from summarization.errors import SummaryError

router = APIRouter(prefix="/api/v1")
SUMMARY_DIAGNOSTIC_KEYS = ("failed_task", "failed_batch_id", "aligned_offset_count", "unaligned_quote_count",
                           "ledger_issue_types")


def _resolve_upload_media_type(upload: UploadFile, data: bytes) -> str:
    """Resolve generic/empty browser MIME types safely from filename extension + payload header."""
    raw_mime = (upload.content_type or "").split(";", 1)[0].strip().lower()
    if raw_mime in {"", "application/octet-stream"}:
        filename = (upload.filename or "").strip().lower()
        if filename.endswith(".txt"):
            if b"\x00" not in data:
                try:
                    data.decode("utf-8-sig")
                    return "text/plain"
                except UnicodeDecodeError:
                    pass
        elif filename.endswith(".pdf") and data.startswith(b"%PDF-"):
            return "application/pdf"
    return upload.content_type or ""


def get_summary_slots(request: Request) -> threading.BoundedSemaphore:
    return request.app.state.summary_slots
BODY = {"required": True, "content": {"multipart/form-data": {"schema": {"type": "object",
        "required": ["file"], "properties": {"file": {"type": "string", "format": "binary"},
        "document_type": {"type": "string", "enum": ["judgment"], "default": "judgment"},
        "language": {"type": "string", "enum": ["vi"], "default": "vi"},
        "include_sources": {"type": "boolean", "default": True}}}}}}


@router.post("/summarize", response_model=SummarizationResponse,
             dependencies=[Depends(require_api_key)], tags=["summarization"],
             responses={401: {"model": ApiError}, 500: {"model": ApiError},
                        **{code: {"model": SummaryApiError} for code in (408, 413, 415, 422, 502, 503, 504)}},
             openapi_extra={"requestBody": BODY})
async def summarize(request: Request, slots: threading.BoundedSemaphore = Depends(get_summary_slots)):
    request_id = "sum_" + uuid4().hex
    request.state.query_id = request_id
    cfg = getattr(request.app.state.summary_service, "config", None) or load_config()
    started = time.monotonic()
    # Multipart headers/fields have a separate small allowance. Stream cap covers
    # chunked uploads too, before a parser can spool unbounded bytes to disk.
    async def bounded_stream():
        total = 0
        iterator = request.stream().__aiter__()
        while True:
            left = cfg.deadline_seconds - (time.monotonic() - started)
            if left <= 0:
                raise MultiPartException("UPLOAD_TIMEOUT")
            try:
                chunk = await asyncio.wait_for(anext(iterator), timeout=left)
            except StopAsyncIteration:
                return
            except TimeoutError:
                raise MultiPartException("UPLOAD_TIMEOUT") from None
            total += len(chunk)
            if total > cfg.max_bytes + 65536:
                raise MultiPartException("FILE_TOO_LARGE")
            if time.monotonic() - started > cfg.deadline_seconds:
                raise MultiPartException("UPLOAD_TIMEOUT")
            yield chunk

    form = None
    try:
        if request.headers.get("content-type", "").split(";")[0].lower() != "multipart/form-data":
            raise SummaryError("UNSUPPORTED_FILE_TYPE")
        try:
            parser = MultiPartParser(request.headers, bounded_stream(), max_files=1, max_fields=3)
            parser.spool_max_size = cfg.max_bytes + 65536
            try:
                form = await parser.parse()
            except BaseException:
                # Starlette closes its spooled files on MultiPartException. Also
                # close them for malformed parser input/disconnect/cancellation.
                # This compatibility hook is covered by Dev 2's runtime tests.
                for temporary in getattr(parser, "_files_to_close_on_error", ()):
                    temporary.close()
                raise
        except MultiPartException as exc:
            code = exc.message if exc.message in {"FILE_TOO_LARGE", "UPLOAD_TIMEOUT"} else "DOCUMENT_PARSE_FAILED"
            raise SummaryError(code) from None
        pairs = list(form.multi_items())
        if len(pairs) != len(set(k for k, _ in pairs)) or set(form) - {"file", "document_type", "language", "include_sources"}:
            return error_response(422, "INVALID_REQUEST", "Trường multipart không hợp lệ", query_id=request_id, retryable=False)
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            return error_response(422, "INVALID_REQUEST", "Thiếu tệp bản án", query_id=request_id, retryable=False)
        if form.get("document_type", "judgment") != "judgment" or form.get("language", "vi") != "vi":
            raise SummaryError("UNSUPPORTED_DOCUMENT_TYPE")
        include = form.get("include_sources", "true")
        if include not in {"true", "false"}:
            return error_response(422, "INVALID_REQUEST", "include_sources phải là true hoặc false", query_id=request_id, retryable=False)
        data = await upload.read(cfg.max_bytes + 1)
        if len(data) > cfg.max_bytes:
            raise SummaryError("FILE_TOO_LARGE")

        def execute():
            left = cfg.deadline_seconds - (time.monotonic() - started)
            if left <= 0 or not slots.acquire(timeout=max(0, left)):
                raise SummaryError("LLM_TIMEOUT")
            try:
                with request.app.state.summary_init_lock:
                    if request.app.state.summary_service is None:
                        request.app.state.summary_service = build_summarization_service(cfg)
                service = request.app.state.summary_service
                # Include upload/queue/init time in the business deadline without
                # mutating the singleton service's config under concurrent requests.
                from orchestration.summarization_service import SummarizationService
                left = cfg.deadline_seconds - (time.monotonic() - started)
                if left <= 0:
                    raise SummaryError("LLM_TIMEOUT")
                local = SummarizationService(service.gateway, cfg.model_copy(update={"deadline_seconds": left}))
                from orchestration.events import StageEmitter
                ask_service = getattr(request.app.state, "ask_service", None)
                emitter = StageEmitter(request_id, getattr(ask_service, "sink", None))
                def log_stage(event):
                    failed = event.get("status") == "error"
                    diagnostics = {key: event[key] for key in SUMMARY_DIAGNOSTIC_KEYS if key in event}
                    emitter.emit(event["stage"], "stage_failed" if failed else "stage_completed",
                                 "error" if failed else "complete", duration_ms=event["duration_ms"],
                                 error_code=event.get("error_code"), request_id=request_id, **diagnostics)
                media_type = _resolve_upload_media_type(upload, data)
                return local.run(data, media_type, include_sources=include == "true", request_id=request_id,
                                 sink=log_stage)
            finally:
                slots.release()
        return await run_in_threadpool(execute)
    except SummaryError as exc:
        from orchestration.events import StageEmitter
        service = getattr(request.app.state, "ask_service", None)
        StageEmitter(request_id, getattr(service, "sink", None)).emit(
            "api", "request_rejected", "error", error_code=exc.code, http_status=exc.http_status,
            duration_ms=(time.monotonic() - started) * 1000)
        return error_response(exc.http_status, exc.code, "Không thể xử lý bản án: " + exc.code, query_id=request_id,
                              retryable=exc.code in {"LLM_UNAVAILABLE", "LLM_TIMEOUT", "UPLOAD_TIMEOUT"})
    finally:
        if form is not None:
            await form.close()
