"""``POST /api/v1/ask/stream``: SSE status events, then the verified response (Sprint 10 D5.5, P1).

Same body, API key and pipeline as ``POST /api/v1/ask``. Event order (``sse_v2``)::

    status (accepted) -> status (routing, retrieving, reranking, generating, validating, ...)
      -> final (AskResponse) | error

* Status events come from the stage ``LogEvent``s, which never carry query, prompt or
  answer text, so nothing of the draft can reach the client before the Gate.
* The answer is only in the final event, i.e. after the Gate decided (buffer -> Gate -> emit).
* Every status event has ``elapsed_ms`` since the request was accepted; the server logs the first
  status byte and the final event time separately (``stream_first_status``, ``stream_final``).
* If the client disconnects, the stream stops and ``client_disconnected`` is logged. The
  pipeline call already running (a local Qwen request) cannot be interrupted; it finishes in
  its worker thread and releases its slot.

Format and examples: docs/api/sse_events.md.
"""
from __future__ import annotations

import asyncio
import json
import queue as sync_queue
import time
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from api.dependencies import get_service, get_slots, validated_ask_request
from api.errors import ApiError, router_input_details
from api.rate_limit import enforce_ask_rate_limit
from api.routes.ask import ASK_RESPONSES, begin_session, session_events
from api.security.api_key_guard import require_api_key
from api.slots import FairSlots
from orchestration.ask_service import AskService, InvalidAskRequest
from schemas.models import SCHEMA_VERSION, AskRequest, LogEvent
from sessions.hashing import generate_session_id

router = APIRouter(prefix="/api/v1")

SSE_VERSION = "sse_v2"
# How long the worker keeps its pipeline slot waiting for the stream to confirm the client is there.
TURN_DECISION_TIMEOUT_S = 30.0
PHASES = {"router": "routing", "retrieval": "retrieving", "rerank": "reranking", "confidence": "reranking",
          "context": "generating",
          "llm": "generating", "citation": "validating", "gate": "validating"}


def format_sse(event: str, seq: int, data: dict[str, Any]) -> str:
    return f"event: {event}\nid: {seq}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class _QueueSink:
    """Hands stage events from the worker thread to the event loop."""

    def __init__(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue):
        self.loop, self.queue = loop, queue

    def emit(self, event: LogEvent) -> None:
        try:
            self.loop.call_soon_threadsafe(self.queue.put_nowait, ("stage", event))
        except RuntimeError:  # loop closed after a disconnect at shutdown
            pass


@router.post("/ask/stream", tags=["ask"], dependencies=[Depends(require_api_key)],
             response_class=StreamingResponse, response_model=None,
             responses={200: {"content": {"text/event-stream": {}},
                              "description": "Chuỗi SSE `sse_v2` (docs/api/sse_events.md)."},
                        **{k: v for k, v in ASK_RESPONSES.items() if k in (401, 422, 429)}},
             summary="Hỏi đáp qua SSE: trạng thái trước, câu trả lời sau Grounding Gate")
async def ask_stream(request: Request, body: AskRequest = Depends(validated_ask_request),
                     _: None = Depends(enforce_ask_rate_limit),
                     service: AskService = Depends(get_service),
                     slots: FairSlots = Depends(get_slots)) -> StreamingResponse:
    query_id = request.state.query_id
    manager = request.app.state.session_manager
    new_session_id = generate_session_id() if manager and body.session_id is None else None
    sid = body.session_id or new_session_id
    log = session_events(request, body, service, manager.hash_session_id(sid) if manager and sid else None)
    started = time.perf_counter()
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    # FR7 spec 4.4: a turn is stored only when its final event is sent. The stream decides (client
    # still connected) and the worker records inside its slot, so a queued request on the same
    # session reads the updated turn_count; the stream sends the final event after the record.
    keep_turn: sync_queue.Queue = sync_queue.Queue(maxsize=1)

    def client_keeps_turn() -> bool:
        try:
            loop.call_soon_threadsafe(queue.put_nowait, ("ready", None))
            return keep_turn.get(timeout=TURN_DECISION_TIMEOUT_S)
        except (RuntimeError, sync_queue.Empty):  # loop closed or stream gone without answering
            return False

    def work() -> None:
        outcome = None
        try:
            try:
                context = begin_session(request, body, new_session_id=new_session_id)
                kwargs = {"session_context": context} if context else {}
                outcome = service.run(body, query_id=query_id, sink=_QueueSink(loop, queue), **kwargs)
                if context and client_keeps_turn():
                    manager.record_turn(context, body, outcome, log)
            finally:
                slots.release()
        except InvalidAskRequest as exc:
            outcome = exc
            log.emit("api", "stream_failed", "error", error_code="INVALID_REQUEST", reason_code=exc.reason_code)
        except Exception as exc:  # noqa: BLE001 - reported as an error event without details
            outcome = None
            log.emit("api", "stream_failed", "error", error_code="INTERNAL_ERROR", error_type=type(exc).__name__)
        try:
            loop.call_soon_threadsafe(queue.put_nowait, ("final", outcome))
        except RuntimeError:
            pass

    def elapsed() -> float:
        return round((time.perf_counter() - started) * 1000.0, 2)

    async def events() -> AsyncIterator[str]:
        seq = 0
        seen: set[str] = set()
        finished = False
        decided = False
        log.emit("api", "request_received", "accepted", request_id=body.request_id,
                 transport="sse")
        try:
            yield format_sse("status", seq, {"schema_version": SCHEMA_VERSION, "sse_version": SSE_VERSION,
                                             "query_id": query_id, "phase": "accepted", "elapsed_ms": elapsed()})
            log.emit("api", "stream_first_status", "sent", duration_ms=elapsed(), transport="sse")
            await slots.acquire_async()
            try:
                loop.run_in_executor(None, work)
            except BaseException:
                slots.release()
                raise
            while True:
                kind, item = await queue.get()
                if kind == "ready":
                    decided = True
                    connected = not await request.is_disconnected()
                    keep_turn.put_nowait(connected)
                    if not connected:
                        return
                    continue
                if kind == "stage":
                    phase = PHASES.get(item.stage)
                    if phase is None or phase in seen:
                        continue
                    seen.add(phase)
                    seq += 1
                    yield format_sse("status", seq, {"sse_version": SSE_VERSION, "query_id": query_id,
                                                     "phase": phase, "elapsed_ms": elapsed()})
                    continue
                seq += 1
                if isinstance(item, InvalidAskRequest):
                    data = ApiError(query_id=query_id, error_code="INVALID_REQUEST", message="Request không hợp lệ",
                                    details=router_input_details(item)).model_dump(mode="json")
                    final_status = "ERROR"
                elif item is None:
                    data = ApiError(query_id=query_id, error_code="INTERNAL_ERROR",
                                    message="Hệ thống gặp lỗi khi xử lý request").model_dump(mode="json")
                    final_status = "ERROR"
                else:
                    if not decided and await request.is_disconnected():
                        return
                    response = item.response
                    data = response.model_dump(mode="json")
                    final_status = response.status
                    if response.error is not None:
                        data = {"query_id": query_id, "error_code": response.error_code,
                                "message": response.error.message, "response": data}
                finished = True
                log.emit("api", "stream_final", final_status, duration_ms=elapsed(), transport="sse")
                yield format_sse("error" if final_status == "ERROR" else "final", seq, data)
                return
        finally:
            if not decided:
                keep_turn.put_nowait(False)
            if not finished:
                log.emit("api", "client_disconnected", "cancelled", duration_ms=elapsed(), transport="sse")

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Query-ID": quote(query_id, safe=""),
                                      "X-Accel-Buffering": "no"})


__all__ = ["PHASES", "SSE_VERSION", "format_sse", "router"]
