"""Serve the Streamlit demo fixtures over HTTP on localhost."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

from pydantic import ValidationError
from requests import Timeout

from api.errors import ApiError, ValidationDetail
from frontend.mock_api import ask
from schemas.models import AskRequest, ErrorCode


HTTP_ERRORS = {
    "[mock:http401]": (401, "AUTH_REQUIRED", "Mock API key required"),
    "[mock:http422]": (422, "INVALID_REQUEST", "Mock request validation failed"),
}


class MockAskHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path != "/api/v1/ask":
            self.send_error(404)
            return

        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 32_768:
                raise ValueError("Invalid request body size")
            request = AskRequest.model_validate_json(self.rfile.read(size))
        except ValidationError as exc:
            details = [
                ValidationDetail(loc=["body", *error["loc"]], msg=error["msg"], type=error["type"])
                for error in exc.errors()
            ]
            self.send_api_error(422, "INVALID_REQUEST", "Request không hợp lệ", details=details)
            return
        except ValueError:
            self.send_api_error(422, "INVALID_REQUEST", "Request không hợp lệ")
            return

        query = request.query.casefold()
        for marker, (status, code, message) in HTTP_ERRORS.items():
            if marker in query:
                self.send_api_error(status, code, message)
                return

        fixture_query = request.query
        status = 200
        if "[mock:network_timeout]" in query:
            time.sleep(3)
            fixture_query = "[mock:success]"
        elif "[mock:http503]" in query:
            fixture_query = "[mock:error]"
            status = 503

        try:
            response = ask(
                fixture_query,
                as_of_date=request.as_of_date,
                request_id=request.request_id,
            )
        except Timeout:
            self.send_error(504, "Mock upstream timeout")
            return

        if status == 503:
            response["error_code"] = "LLM_UNAVAILABLE"
            response["error"] = {"message": "Mô phỏng Qwen không kết nối được.", "retryable": True}
        elif response.get("error_code") == "INTERNAL_ERROR":
            status = 500
        elif response.get("error_code") == "LLM_TIMEOUT":
            status = 504
        self.send_json(status, response)

    def send_api_error(
        self, status: int, code: ErrorCode, message: str, *, details: list[ValidationDetail] | None = None
    ) -> None:
        query_id = f"q_{uuid4().hex}"
        response = ApiError(error_code=code, message=message, query_id=query_id, details=details or [])
        headers = {"X-Query-ID": query_id}
        if status == 401:
            headers["WWW-Authenticate"] = "ApiKey"
        self.send_json(status, response.model_dump(mode="json"), headers=headers)

    def send_json(self, status: int, response: dict, *, headers: dict[str, str] | None = None) -> None:
        body = json.dumps(response, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # The client may have timed out before the mock responded.


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8001), MockAskHandler) as server:
        print("Mock API: http://127.0.0.1:8001/api/v1/ask", flush=True)
        server.serve_forever()
