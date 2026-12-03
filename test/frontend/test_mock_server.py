from http.server import ThreadingHTTPServer
from threading import Thread

import pytest
import requests

from api.errors import ApiError
from frontend.mock_server import MockAskHandler


@pytest.fixture
def mock_url():
    with ThreadingHTTPServer(("127.0.0.1", 0), MockAskHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/api/v1/ask"
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.req("IR2.5-AC1")
@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        pytest.param(
            '{"query": "test [MOCK:HTTP401] suffix"}', 401, "AUTH_REQUIRED",
            marks=pytest.mark.req("IR2.2-AC1"),
        ),
        pytest.param(
            '{"query": "test [mock:http422] suffix"}', 422, "INVALID_REQUEST",
            marks=pytest.mark.req("IR2.1-AC2"),
        ),
        ('{"query":', 422, "INVALID_REQUEST"),
        ('{}', 422, "INVALID_REQUEST"),
    ],
)
def test_mock_rejections_follow_api_error_contract(mock_url, body, status, code):
    response = requests.post(
        mock_url, data=body, headers={"Content-Type": "application/json"}, timeout=2
    )
    assert response.status_code == status
    payload = response.json()
    error = ApiError.model_validate(payload)
    assert {"schema_version", "query_id", "details"} <= payload.keys()
    assert error.error_code == code
    assert error.query_id == response.headers["X-Query-ID"]
    if status == 401:
        assert response.headers["WWW-Authenticate"] == "ApiKey"
    if body in ('{"query":', '{}'):
        assert error.details[0].loc[0] == "body"


@pytest.mark.req("IR1.3-AC2")
def test_mock_timeout_uses_client_deadline(mock_url):
    with pytest.raises(requests.Timeout):
        requests.post(mock_url, json={"query": "test [mock:network_timeout] suffix"}, timeout=1)
