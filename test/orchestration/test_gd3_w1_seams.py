"""Seams found in the GĐ3 Wave 1 review pass (FR2.2 extraction, FR5.6 regeneration, FR6.3 cost)."""
from __future__ import annotations

from pathlib import Path

import pytest

from agent.router.metadata_extraction import MetadataFilterExtractor, load_metadata_extraction_config
from orchestration.events import ListEventSink, StageEmitter
from orchestration.fakes import build_mock_pipeline
from orchestration.regeneration import RegenerationPolicy
from orchestration.wiring import ServiceSettings, build_ask_service
from schemas.models import AskRequest
from scripts.run_rag_batch import main as batch_main

FILTERED = "Thông tư của Bộ Tư pháp quy định gì về hộ tịch?"
LEGAL = "Nam phải đủ bao nhiêu tuổi để kết hôn?"
# FILTERED resolves to a narrow filter only on the 28-document Corpus v1; on Corpus v3 it is "filter_too_broad".
V1_METADATA_CONFIG = Path(__file__).resolve().parents[1] / "fixtures" / "metadata_extraction_v1.yaml"


@pytest.fixture(scope="module")
def mock_service():
    return build_ask_service(ServiceSettings(mode="mock", metadata_extraction_config=str(V1_METADATA_CONFIG)))


@pytest.mark.req("FR2.2")
def test_mock_mode_with_extracted_filters_takes_recorded_fallback(mock_service):
    outcome = mock_service.run(AskRequest(query=FILTERED))
    assert outcome.response.status == "SUCCESS", outcome.response.error_code
    types = [event.event_type for event in outcome.events]
    assert "metadata_filters_extracted" in types
    assert "metadata_filter_dropped" in types
    assert "pipeline_failed" not in types


@pytest.mark.req("FR2.2")
def test_extractor_failure_runs_unfiltered_and_logs_error(mock_service, monkeypatch):
    def broken(query):
        raise RuntimeError("registry edge case")

    monkeypatch.setattr(mock_service.metadata_extractor, "extract", broken)
    outcome = mock_service.run(AskRequest(query=FILTERED))
    assert outcome.response.status == "SUCCESS"
    errors = [event for event in outcome.events
              if event.event_type == "metadata_filters_extracted" and event.status == "error"]
    assert len(errors) == 1
    assert errors[0].masked_metadata["error_type"] == "RuntimeError"
    assert errors[0].masked_metadata["fallback"] == "extraction_failed"


@pytest.mark.req("FR2.2")
def test_issuer_keyword_matches_both_tone_placements():
    extractor = MetadataFilterExtractor(load_metadata_extraction_config())
    old = extractor.extract("Tòa án nhân dân tối cao ban hành nghị quyết nào?")
    new = extractor.extract("Toà án nhân dân tối cao ban hành nghị quyết nào?")
    assert old.metadata_filters is not None
    assert new.metadata_filters == old.metadata_filters
    assert new.trace["rules"] == old.trace["rules"] == [4]


@pytest.mark.req("FR5.6")
@pytest.mark.req("NFR8.1")
def test_regeneration_keeps_first_attempt_and_total_cost(monkeypatch):
    pipeline = build_mock_pipeline(regeneration=RegenerationPolicy())
    generator = pipeline.generator
    scripted = generator.generate
    per_call = [
        {"provider": "litellm", "cost_usd": 0.002, "pii_masked": True, "fallback_status": "fallback"},
        {"provider": "litellm", "cost_usd": 0.001, "pii_masked": False, "fallback_status": "none"},
    ]

    def generate(*args, **kwargs):
        response = scripted(*args, **kwargs)
        generator.last_call_metadata = per_call[generator.calls - 1]
        return response

    monkeypatch.setattr(generator, "generate", generate)
    sink = ListEventSink()
    result = pipeline.run(query_id="regen", query=f"{LEGAL} [mock:truncated_once]", as_of_date="2025-01-01",
                          as_of_date_source="user_input", events=StageEmitter("regen", sink))
    assert result.record.llm_calls == 2
    llm = result.trace["llm"]
    assert llm["fallback_status"] == "none"
    assert llm["cost_usd"] == pytest.approx(0.003)
    assert llm["first_attempt"] == per_call[0]
    finished = [event.masked_metadata for event in sink.events if event.event_type == "generation_finished"]
    assert [(m["attempt"], m["cost_usd"], m["fallback_status"]) for m in finished] == [
        (1, 0.002, "fallback"), (2, 0.001, "none")]


@pytest.mark.req("FR2.2")
def test_batch_rejects_metadata_extraction_with_custom_runner(tmp_path, capsys):
    status = batch_main(["--input", str(tmp_path / "ids.txt"), "--runner", "mymod:run",
                         "--metadata-extraction", "--output-dir", str(tmp_path / "out")])
    assert status == 2
    assert "--metadata-extraction" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
