"""OpenAPI snapshot = app (Sprint 10 D5.6). A failing test means the API contract changed:
run ``python -m api.export_openapi``, review the diff and tell Dev 2."""
from __future__ import annotations

import json

import pytest

from api.export_openapi import SNAPSHOT, build_spec, render


def test_snapshot_matches_app():
    assert SNAPSHOT.exists(), "Thiếu api/openapi.json: chạy python -m api.export_openapi"
    assert SNAPSHOT.read_text(encoding="utf-8") == render(build_spec()), (
        "api/openapi.json đã cũ: chạy python -m api.export_openapi rồi review thay đổi contract")


@pytest.mark.req("IR2.3-AC2")
def test_paths_methods_and_security():
    spec = build_spec()
    session_paths = {f"/api/v1/sessions/{action}" for action in ("lookup", "turns", "delete")}
    assert set(spec["paths"]) == {"/api/v1/ask", "/api/v1/ask/stream", "/api/v1/health", "/api/v1/summarize",
                                  *session_paths}
    for path in session_paths:
        assert set(spec["paths"][path]) == {"post"}
        operation = spec["paths"][path]["post"]
        assert operation["security"] == [{"APIKeyHeader": []}]
        assert all(p["in"] not in ("query", "path") for p in operation.get("parameters", []))
    summary = spec["paths"]["/api/v1/summarize"]["post"]
    assert summary["security"] == [{"APIKeyHeader": []}]
    assert "multipart/form-data" in summary["requestBody"]["content"]
    assert summary["responses"]["429"]["content"]["application/json"]["schema"]["$ref"].endswith("/ApiError")
    assert spec["components"]["securitySchemes"]["APIKeyHeader"] == {
        "type": "apiKey", "in": "header", "name": "X-API-Key",
        "description": "API key cấp cho client (biến môi trường LEGAL_RAG_API_KEYS ở server)."}
    ask = spec["paths"]["/api/v1/ask"]["post"]
    assert ask["security"] == [{"APIKeyHeader": []}]
    stream = spec["paths"]["/api/v1/ask/stream"]["post"]
    assert set(stream["responses"]["200"]["content"]) == {"text/event-stream"}
    for operation in [stream, ask]:
        for status in ["401", "422", "429"]:
            assert operation["responses"][status]["content"]["application/json"]["schema"]["$ref"].endswith("/ApiError")
    assert "security" not in spec["paths"]["/api/v1/health"]["get"]
    assert {"200", "401", "422", "429", "500", "503", "504"} == set(ask["responses"])


@pytest.mark.req("IR2.3-AC2")
def test_request_and_response_use_shared_contract_models():
    spec = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    ask = spec["paths"]["/api/v1/ask"]["post"]
    assert ask["requestBody"]["content"]["application/json"]["schema"]["$ref"].endswith("/AskRequest")
    assert ask["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/AskResponse")
    schemas = spec["components"]["schemas"]
    response = schemas["AskResponse"]["properties"]
    for field in ("query_id", "as_of_date", "as_of_date_source", "status", "route", "answer", "clarification",
                  "abstention_message", "citations", "evidence", "grounding_status", "disclaimer", "timings",
                  "error_code", "error"):
        assert field in response
    assert {"as_of_date", "as_of_date_source"} <= set(schemas["AskResponse"]["required"])
    assert "total_ms" in schemas["AskTimings"]["properties"]
    assert set(schemas["ErrorDetail"]["properties"]) == {"message", "retryable"}
    request = schemas["AskRequest"]["properties"]
    assert set(request) == {"schema_version", "query", "as_of_date", "session_id", "request_id", "query_id"}
    assert schemas["ApiError"]["properties"]["error_code"]
