"""P14 regressions for the live Prompt B, its closed taxonomy and runtime provenance."""
import json
from pathlib import Path

import pytest

from generation.prompt_builder import (
    CLARIFICATION_RULE_B_V1_4,
    EXPECTED_TEMPLATE_SHA256,
    EXPECTED_V1_2_PROMPTS_SHA256,
    EXPECTED_V1_3_PROMPT_SHA256,
    EXPECTED_V1_4_PROMPT_SHA256,
    MISSING_FACTS_CONFIG,
    MISSING_FACTS_TAXONOMY,
    MISSING_FACTS_TAXONOMY_V1_1,
    MISSING_FACTS_TAXONOMY_V1_1_VERSION,
    OFFICIAL_PROMPT_B_VERSION,
    PROMPT_B_V1_3_VERSION,
    PROMPT_B_V1_4_VERSION,
    PROMPT_B_VERSION,
    PROMPT_TEMPLATE_FILES,
    build_controlled_rag_prompt,
    build_controlled_rag_prompt_v1_4,
    get_prompt_hash,
    missing_facts_taxonomy_for,
    verify_prompt_template_integrity,
)
from orchestration.events import ListEventSink, StageEmitter
from orchestration.fakes import build_mock_pipeline
from test.generation.test_prompt_builder import _canonical_v12_payload
from test.model_gateway.test_structured_output import _make_gateway


@pytest.mark.req("FR3.4-AC4")
def test_official_prompt_renders_v1_4_rules_and_catalog():
    ctx = _canonical_v12_payload()
    prompt = build_controlled_rag_prompt(ctx)
    assert OFFICIAL_PROMPT_B_VERSION == PROMPT_B_V1_4_VERSION == "v1.4_controlled_rag"
    assert prompt == build_controlled_rag_prompt_v1_4(ctx)
    assert f"Phiên bản hướng dẫn: {PROMPT_B_V1_4_VERSION}" in prompt
    assert "QUY TẮC PHẠM VI" not in prompt
    assert CLARIFICATION_RULE_B_V1_4 in prompt
    assert all(f"`{code}`" in prompt for code in MISSING_FACTS_TAXONOMY_V1_1)
    assert get_prompt_hash(prompt) == EXPECTED_V1_4_PROMPT_SHA256


@pytest.mark.req("FR3.4-AC4")
def test_taxonomy_selection_and_overrides():
    assert MISSING_FACTS_TAXONOMY_V1_1_VERSION == "missing_facts_v1.1"
    assert len(MISSING_FACTS_TAXONOMY_V1_1) == 14
    assert set(MISSING_FACTS_TAXONOMY) < set(MISSING_FACTS_TAXONOMY_V1_1)
    assert missing_facts_taxonomy_for(PROMPT_B_V1_4_VERSION) == MISSING_FACTS_TAXONOMY_V1_1
    for version in (PROMPT_B_VERSION, PROMPT_B_V1_3_VERSION, "unknown"):
        assert missing_facts_taxonomy_for(version) == MISSING_FACTS_TAXONOMY

    ctx = _canonical_v12_payload()
    prompt = build_controlled_rag_prompt_v1_4(ctx, config=MISSING_FACTS_CONFIG)
    assert "`uy_quyen_dai_dien`" not in prompt
    prompt = build_controlled_rag_prompt(ctx, missing_facts_taxonomy=["uy_quyen_dai_dien"])
    assert "`uy_quyen_dai_dien`" in prompt and "`ngay_su_kien`" not in prompt
    with pytest.raises(ValueError, match="không được để rỗng"):
        build_controlled_rag_prompt(ctx, missing_facts_taxonomy=[])


@pytest.mark.req("FR4.6-AC2")
def test_prompt_hash_locks():
    hashes = verify_prompt_template_integrity()
    assert hashes[PROMPT_B_VERSION] == EXPECTED_V1_2_PROMPTS_SHA256[PROMPT_B_VERSION]
    assert hashes[f"{PROMPT_B_V1_3_VERSION}_rendered"] == EXPECTED_V1_3_PROMPT_SHA256
    assert hashes[PROMPT_B_V1_4_VERSION] == EXPECTED_TEMPLATE_SHA256[PROMPT_B_V1_4_VERSION]
    assert hashes[f"{PROMPT_B_V1_4_VERSION}_rendered"] == EXPECTED_V1_4_PROMPT_SHA256


@pytest.mark.req("FR4.6-AC2")
def test_tampered_v1_4_template_fails_integrity_check(tmp_path: Path):
    source = PROMPT_TEMPLATE_FILES[PROMPT_B_V1_4_VERSION]
    tampered = tmp_path / source.name
    tampered.write_bytes(source.read_bytes() + b"\nEdited\n")
    with pytest.raises(ValueError, match="chưa nâng phiên bản"):
        verify_prompt_template_integrity(template_paths={PROMPT_B_V1_4_VERSION: tampered})


@pytest.mark.req("FR3.4-AC4")
@pytest.mark.parametrize(("version", "allowed", "expected"), [
    (PROMPT_B_V1_4_VERSION, None, ["uy_quyen_dai_dien"]),
    (PROMPT_B_V1_3_VERSION, None, []),
    (PROMPT_B_V1_4_VERSION, [], []),
    (PROMPT_B_V1_3_VERSION, ["uy_quyen_dai_dien"], ["uy_quyen_dai_dien"]),
])
def test_gateway_filters_v1_1_code_by_prompt_version(version, allowed, expected):
    raw = json.dumps({"answer": "", "needs_clarification": True, "abstained": False,
                      "evidence_indices": [], "missing_facts": ["uy_quyen_dai_dien"]})
    response = _make_gateway(raw).generate(
        "Prompt", "q_v14", "C_production_rag", version, structured_output=True, allowed_missing_facts=allowed,
    )
    assert response.parse_status == "ok"
    assert response.missing_facts == expected
    assert response.dropped_missing_facts_count == 1 - len(expected)


@pytest.mark.req("FR4.6-AC1")
@pytest.mark.parametrize("mode", ["B_controlled_rag", "C_production_rag"])
def test_pipeline_records_the_rendered_prompt_version(mode):
    pipeline = build_mock_pipeline(run_mode=mode)
    pipeline.configure_caches()
    sink = ListEventSink()
    result = pipeline.run(query_id="q_v14", query="Điều kiện kết hôn?", as_of_date="2026-10-15",
                          as_of_date_source="user_input", events=StageEmitter("q_v14", sink))
    assert result.prompt == build_controlled_rag_prompt_v1_4(result.payload)
    assert result.llm_response.prompt_version == result.record.prompt_version == PROMPT_B_V1_4_VERSION
    assert pipeline.answer_versions()["prompt_version"] == PROMPT_B_V1_4_VERSION
    versions = [e.masked_metadata["prompt_version"] for e in sink.events if e.stage == "llm"]
    assert versions == [PROMPT_B_V1_4_VERSION, PROMPT_B_V1_4_VERSION]
