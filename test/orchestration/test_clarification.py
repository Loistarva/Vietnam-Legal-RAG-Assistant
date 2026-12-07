"""Closed-catalog clarification and configuration validation."""
import pytest

from orchestration.clarification import Clarification, ClarificationCatalog, build_clarification, load_clarification_catalog
from orchestration.rag_pipeline import CLARIFY_MESSAGE
from orchestration.wiring import ServiceSettings, build_ask_service

pytestmark = [pytest.mark.req("FR3.4"), pytest.mark.req("FR3.4-AC4")]


def test_keeps_model_order_without_repeating_questions_or_echoing_unknown_text():
    catalog = ClarificationCatalog("v1", {"a": "Khi nào?", "b": "Ở đâu?"})
    result = build_clarification(["b", "Free model text", "b", "a", "Free model text"], catalog)
    assert result == Clarification(
        "Để xác định quy định áp dụng, vui lòng cho biết thêm:\n- Ở đâu?\n- Khi nào?",
        ("b", "a"), 1, "v1", False,
    )


@pytest.mark.req("FR3.6-AC1")
def test_no_catalog_uses_policy_message():
    assert build_clarification(["a", "b", "a"], None) == Clarification(CLARIFY_MESSAGE, (), 2, None, True)


def test_all_unknown_uses_catalog_generic():
    catalog = ClarificationCatalog("v1", {"a": "Khi nào?"}, "Vui lòng bổ sung thông tin.")
    assert build_clarification(["Free model text"], catalog) == Clarification(catalog.generic_message, (), 1, "v1", True)


@pytest.mark.req("NFR5.1")
@pytest.mark.parametrize(("data", "key"), [
    ({"facts": {}}, "version"),
    ({"version": "v1"}, "facts"),
    ({"version": " ", "facts": {}}, "version"),
    ({"version": "v1", "facts": []}, "facts"),
    ({"version": "v1", "facts": {"a": {}}}, "question"),
    ({"version": "v1", "facts": {"a": None}}, "question"),
    ({"version": "v1", "facts": {" ": {"question": "Khi nào?"}}}, "facts"),
    ({"version": "v1", "facts": {1: {"question": "Khi nào?"}}}, "facts"),
    ({"version": "v1", "facts": {"a": {"question": ""}}}, "question"),
    ({"version": "v1", "facts": {"a": {"question": 1}}}, "question"),
    ({"version": "v1", "facts": {}, "generic_message": None}, "generic_message"),
])
def test_invalid_catalog_names_key(data, key):
    with pytest.raises(ValueError, match=key):
        ClarificationCatalog.from_mapping(data)


@pytest.mark.req("NFR5.1")
def test_load_utf8_yaml(tmp_path):
    path = tmp_path / "catalog.yaml"
    path.write_text("version: v1\nfacts:\n  a:\n    question: Khi nào?\n    description: ignored\n", encoding="utf-8")
    assert load_clarification_catalog(path) == ClarificationCatalog("v1", {"a": "Khi nào?"}, CLARIFY_MESSAGE)


@pytest.mark.req("NFR5.1")
def test_configured_missing_file_propagates():
    settings = ServiceSettings.from_env({"LEGAL_RAG_PIPELINE_MODE": "mock",
                                         "LEGAL_RAG_CLARIFICATION_CATALOG": "nonexistent-test-catalog.yaml"})
    with pytest.raises(FileNotFoundError):
        build_ask_service(settings)


@pytest.mark.req("NFR5.1")
def test_load_dev3_taxonomy_yaml_and_fail_fast_on_invalid_categories(tmp_path):
    from generation.prompt_builder import MISSING_FACTS_CONFIG

    catalog = load_clarification_catalog("configs/missing_facts_taxonomy.yaml")
    assert catalog.version == MISSING_FACTS_CONFIG.taxonomy_version == "missing_facts_v1.0"
    assert catalog.generic_message == MISSING_FACTS_CONFIG.generic_clarification_message
    assert dict(catalog.questions) == MISSING_FACTS_CONFIG.clarification_templates

    for bad_yaml, match in (
        ("taxonomy_version: v1\ncategories: []\n", "categories"),
        ("taxonomy_version: v1\ncategories:\n  ngay_su_kien: {}\n", "clarification_template"),
        ("taxonomy_version: v1\ncategories:\n  ngay_su_kien:\n    clarification_template: '   '\n", "question"),
        ("taxonomy_version: v1\ncategories: [unclosed\n", "YAML"),
    ):
        bad_path = tmp_path / "bad.yaml"
        bad_path.write_text(bad_yaml, encoding="utf-8")
        with pytest.raises(ValueError, match=match):
            load_clarification_catalog(bad_path)


@pytest.mark.req("FR3.4")
@pytest.mark.req("FR3.4-AC4")
@pytest.mark.req("FR3.6")
def test_gateway_to_ask_service_clarification_with_taxonomy_yaml():
    import json
    from generation.prompt_builder import MISSING_FACTS_CONFIG
    from model_gateway.llm_gateway import QwenGateway
    from schemas.models import AskRequest

    settings = ServiceSettings.from_env({
        "LEGAL_RAG_PIPELINE_MODE": "mock",
        "LEGAL_RAG_CLARIFICATION_CATALOG": "configs/missing_facts_taxonomy.yaml",
    })
    service = build_ask_service(settings)
    legal_query = "Nam phải đủ bao nhiêu tuổi để kết hôn?"

    def make_gateway(missing_facts: list[str]) -> QwenGateway:
        payload = json.dumps({
            "answer": "",
            "evidence_indices": [],
            "abstained": False,
            "needs_clarification": True,
            "missing_facts": missing_facts,
        }, ensure_ascii=False)
        return QwenGateway(
            {"max_retries": 0},
            transport=lambda _url, _body, _timeout: {"response": payload, "done": True, "done_reason": "stop"},
        )

    service.pipeline.generator = make_gateway(["ngay_su_kien", "UNKNOWN_CODE"])
    partial_outcome = service.run(AskRequest(query=legal_query))
    assert partial_outcome.response.status == "NEEDS_CLARIFICATION"
    assert partial_outcome.response.grounding_status == "NEEDS_CLARIFICATION"
    assert partial_outcome.response.answer is None
    assert partial_outcome.response.citations == []
    assert MISSING_FACTS_CONFIG.clarification_templates["ngay_su_kien"] in partial_outcome.response.clarification
    assert "UNKNOWN_CODE" not in partial_outcome.response.clarification
    partial_clarify_event, = (e for e in partial_outcome.events if e.event_type == "clarification_built")
    assert partial_clarify_event.masked_metadata == {
        "missing_facts": ["ngay_su_kien"],
        "kept_count": 1,
        "dropped_count": 1,
        "catalog_version": "missing_facts_v1.0",
        "generic_clarification": False,
    }
    assert all("UNKNOWN_CODE" not in e.model_dump_json() for e in partial_outcome.events)

    service.pipeline.generator = make_gateway(["UNKNOWN_CODE"])
    unknown_outcome = service.run(AskRequest(query=legal_query))
    assert unknown_outcome.response.status == "NEEDS_CLARIFICATION"
    assert unknown_outcome.response.grounding_status == "NEEDS_CLARIFICATION"
    assert unknown_outcome.response.answer is None
    assert unknown_outcome.response.citations == []
    assert unknown_outcome.response.clarification == MISSING_FACTS_CONFIG.generic_clarification_message
    unknown_clarify_event, = (e for e in unknown_outcome.events if e.event_type == "clarification_built")
    assert unknown_clarify_event.masked_metadata == {
        "missing_facts": [],
        "kept_count": 0,
        "dropped_count": 1,
        "catalog_version": "missing_facts_v1.0",
        "generic_clarification": True,
    }
    assert all("UNKNOWN_CODE" not in e.model_dump_json() for e in unknown_outcome.events)
