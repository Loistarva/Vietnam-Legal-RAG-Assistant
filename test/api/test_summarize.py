"""Dev 2 runs after installing API/multipart dependencies; not silently skipped."""
import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.settings import ApiSettings
from orchestration.summarization_service import SummarizationService
from orchestration.wiring import ServiceSettings, build_ask_service
from test.summarization.fakes import FakeJsonGateway
from test.summarization.test_pipeline import FIXTURE

KEY = "summary-test-key-not-a-production-secret"
pytestmark = pytest.mark.req("FR10.8")


def client(defect=None):
    return TestClient(create_app(settings=ApiSettings(api_keys=KEY),
        service=build_ask_service(ServiceSettings(mode="mock")),
        summary_service=SummarizationService(FakeJsonGateway(defect=defect))))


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
    (b"\xff", "text/plain", "DOCUMENT_PARSE_FAILED", 422)])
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
