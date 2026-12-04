"""Dev 3 contract audit tests: SummaryField JSON Schema/Pydantic invariants, SRS 5.3.4b errors, and Q&A compatibility."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError

from api.errors import SummaryApiError
from schemas.models import (
    CANONICAL_SCHEMA_MODELS,
    SCHEMA_VERSION,
    SUMMARY_SCHEMA_MODELS,
    AskResponse,
    SchemaVersionType,
    StructuredSummary,
    SummarizationResponse,
    SummaryField,
)
from summarization.errors import HTTP_STATUS

ROOT = Path(__file__).resolve().parents[2]
GENERATED_DIR = ROOT / "schemas" / "generated"
FIXTURE_PASS = ROOT / "test" / "fixtures" / "summarization" / "response_pass.json"
FIXTURE_QA_FAILED = ROOT / "test" / "fixtures" / "summarization" / "response_qa_failed.json"


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.req("FR10.5")
def test_summary_field_json_schema_and_pydantic_enforce_status_items_invariant():
    summary_schema = _load_json(GENERATED_DIR / "structured_summary.schema.json")
    pass_payload = _load_json(FIXTURE_PASS)["summary"]
    jsonschema.validate(instance=pass_payload, schema=summary_schema)
    StructuredSummary.model_validate(pass_payload)

    sample_item = copy.deepcopy(pass_payload["decision"]["items"][0])

    # 1. status == PRESENT with items == [] must fail BOTH raw JSON Schema & Pydantic
    bad_present = copy.deepcopy(pass_payload)
    bad_present["decision"] = {"status": "PRESENT", "items": []}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=bad_present, schema=summary_schema)
    with pytest.raises(ValidationError):
        SummaryField.model_validate(bad_present["decision"])

    # 2. NOT_STATED / NOT_APPLICABLE / UNRESOLVED with non-empty items must fail BOTH
    for status in ("NOT_STATED", "NOT_APPLICABLE", "UNRESOLVED"):
        bad_non_present = copy.deepcopy(pass_payload)
        bad_non_present["facts"] = {"status": status, "items": [sample_item]}
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(instance=bad_non_present, schema=summary_schema)
        with pytest.raises(ValidationError):
            SummaryField.model_validate(bad_non_present["facts"])

        # Valid empty list passes both
        good_non_present = copy.deepcopy(pass_payload)
        good_non_present["facts"] = {"status": status, "items": []}
        jsonschema.validate(instance=good_non_present, schema=summary_schema)
        assert SummaryField.model_validate(good_non_present["facts"]).status == status


@pytest.mark.req("FR10.8")
def test_summarization_response_fixtures_and_error_contract_5_3_4b():
    resp_schema = _load_json(GENERATED_DIR / "summarization_response.schema.json")
    for fixture_path, expected_status, expected_code in (
        (FIXTURE_PASS, "PASS", None),
        (FIXTURE_QA_FAILED, "QA_FAILED", "SUMMARY_QA_FAILED"),
    ):
        payload = _load_json(fixture_path)
        jsonschema.validate(instance=payload, schema=resp_schema)
        parsed = SummarizationResponse.model_validate(payload)
        assert parsed.schema_version == "week12_v1.0"
        assert parsed.status == expected_status
        assert parsed.error_code == expected_code

    # SRS 5.3.4b HTTP codes + retryable rules on SummaryApiError
    expected_http_and_retryable = [
        ("UPLOAD_TIMEOUT", 408, True),
        ("FILE_TOO_LARGE", 413, False),
        ("UNSUPPORTED_FILE_TYPE", 415, False),
        ("EMPTY_DOCUMENT", 422, False),
        ("DOCUMENT_PARSE_FAILED", 422, False),
        ("OCR_REQUIRED", 422, False),
        ("UNSUPPORTED_DOCUMENT_TYPE", 422, False),
        ("DECISION_NOT_FOUND", 422, False),
        ("DOCUMENT_LIMIT_EXCEEDED", 422, False),
        ("SUMMARY_GENERATION_FAILED", 502, False),
        ("LLM_UNAVAILABLE", 503, True),
        ("LLM_TIMEOUT", 504, True),
    ]
    for code, http_code, retryable in expected_http_and_retryable:
        assert HTTP_STATUS[code] == http_code
        err = SummaryApiError(error_code=code, message=f"Lỗi kiểm thử: {code}", retryable=retryable)
        assert err.error_code == code
        assert err.retryable is retryable


@pytest.mark.req("FR6.1")
@pytest.mark.req("FR10.8")
def test_week10_qa_backward_compatibility_preserved_with_week12_summary():
    from typing import get_args

    # GĐ3 moved the Q&A contract to week14_v1.0; the week10 versions stay accepted.
    assert SCHEMA_VERSION == "week14_v1.0"
    assert set(get_args(SchemaVersionType)) == {"week10_v1.0", "week10_v1.1", "week14_v1.0"}
    assert len(CANONICAL_SCHEMA_MODELS) == 10
    assert len(SUMMARY_SCHEMA_MODELS) == 5

    ok_example = _load_json(ROOT / "schemas" / "examples" / "ask_response_ok.json")
    parsed_v11 = AskResponse.model_validate(ok_example)
    assert parsed_v11.schema_version == "week10_v1.1"

    legacy_v10 = copy.deepcopy(ok_example)
    legacy_v10["schema_version"] = "week10_v1.0"
    parsed_v10 = AskResponse.model_validate(legacy_v10)
    assert parsed_v10.schema_version == "week10_v1.0"
