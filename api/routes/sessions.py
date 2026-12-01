"""Body-only session history endpoints."""
from fastapi import APIRouter, Depends, Request, Response

from api.errors import ApiError, error_response
from api.rate_limit import enforce_session_rate_limit
from api.security.api_key_guard import require_api_key
from schemas.models import (SessionDeleteRequest, SessionLookupRequest, SessionLookupResponse,
                           SessionTurnsRequest, SessionTurnsResponse)

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"],
                   dependencies=[Depends(require_api_key)],
                   responses={401: {"model": ApiError}, 422: {"model": ApiError}, 429: {"model": ApiError}})


@router.post("/lookup", response_model=SessionLookupResponse)
def lookup(body: SessionLookupRequest, request: Request):
    manager = request.app.state.session_manager
    if manager and len(body.session_ids) > manager.config.max_lookup_ids:
        return error_response(422, "INVALID_REQUEST", "Danh sách mã phiên quá dài.")
    enforce_session_rate_limit(request)
    return manager.lookup(body.session_ids) if manager else SessionLookupResponse()


@router.post("/turns", response_model=SessionTurnsResponse, responses={404: {"model": ApiError}})
def turns(body: SessionTurnsRequest, request: Request):
    enforce_session_rate_limit(request)
    manager = request.app.state.session_manager
    result = manager.turns(body.session_id) if manager else None
    if result is None:
        return error_response(404, "SESSION_NOT_FOUND", "Không tìm thấy cuộc trò chuyện.")
    return result


@router.post("/delete", status_code=204, response_class=Response)
def delete(body: SessionDeleteRequest, request: Request) -> Response:
    enforce_session_rate_limit(request)
    manager = request.app.state.session_manager
    if manager:
        manager.delete(body.session_id)
    return Response(status_code=204)
