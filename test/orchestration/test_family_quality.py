"""Quality policy: recover formatting only, keep legal-evidence failures closed."""
import json
from types import SimpleNamespace

import pytest

from generation.family_quality import VERSION, build_family_quality_prompt
from generation.prompt_builder import PROMPT_B_VERSION, verify_prompt_template_integrity
from orchestration.rag_pipeline import (
    LivePipelineSource, RAGPipeline, RunVersions, build_pipeline,
)
from reranking.pipeline import RetrievalPipeline

pytestmark = pytest.mark.req("FR5.2")


def interactive(rag, response):
    old, gen = rag.make_pipeline([rag.make_row(1), rag.make_row(2)], rag.FakeGenerator(**response))
    new = RAGPipeline(old.source, gen, versions=old.versions, confidence=old.confidence,
                      max_context_chars=6000, run_mode="C_production_rag", recover_inline_citations=True,
                      prompt_builder=build_family_quality_prompt, prompt_version=VERSION)
    return old, new


@pytest.mark.parametrize("response", [
    {"answer": "Theo [1], nguyên tắc được nêu trong nguồn.", "evidence_indices": []},
    {"answer": "Theo [1] và [2], nguyên tắc được nêu trong nguồn.", "evidence_indices": [1]},
])
def test_valid_inline_reference_can_repair_missing_json_indices(rag, response):
    old, new = interactive(rag, response)
    before, after = rag.run(old), rag.run(new)
    assert before.record.grounding_status == "FAIL"
    assert after.record.grounding_status == "PASS"
    expected = [1, 2] if "[2]" in response["answer"] else [1]
    assert after.record.evidence_indices == expected
    assert [c.evidence_index for c in after.record.citations] == expected
    assert after.record.retrieval_trace["llm"]["evidence_indices"] == response["evidence_indices"]
    assert after.record.retrieval_trace["gate"]["recovered_inline_indices"]
    assert after.record.prompt_version == VERSION


@pytest.mark.parametrize("response", [
    {"answer": "Có.", "evidence_indices": []},
    {"answer": "Theo [3], có.", "evidence_indices": []},
    {"answer": "Theo [1], có.", "evidence_indices": [9]},
    {"answer": "Theo [1], có.", "evidence_indices": [1, 1]},
    {"answer": "Theo [1], có.", "rejected_evidence_values": ['"1"']},
    {"answer": "Theo [1], có.", "truncated": True},
    {"answer": "Theo [1], có.", "context_truncated": True},
    {"answer": "Theo [1], có.", "query_id": "wrong-request"},
    {"answer": "Theo [1], có.", "parse_status": "invalid_json"},
])
def test_formatting_recovery_does_not_relax_evidence_or_transport_guards(rag, response):
    _, new = interactive(rag, response)
    result = rag.run(new)
    assert result.record.grounding_status == "FAIL"
    assert result.record.citations == []


def test_model_abstention_and_clarification_are_not_forced_to_pass(rag):
    for flags, status in [({"abstained": True}, "ABSTAIN"), ({"needs_clarification": True}, "NEEDS_CLARIFICATION")]:
        _, new = interactive(rag, {"answer": "Theo [1], chưa kết luận.", **flags})
        assert rag.run(new).record.grounding_status == status


def test_prompt_uses_original_question_and_all_old_hashes_stay_valid(rag):
    _, pipeline = interactive(rag, {})
    query = "Tôi ngoại tình thì chia tài sản như nào"
    result = rag.run(pipeline, query=query)
    assert result.prompt.endswith(query)
    assert "Không tự ấn định" in result.prompt
    assert "Nếu trả lời được nguyên tắc chung" in result.prompt
    assert result.record.query == query
    assert verify_prompt_template_integrity()


def test_retrieval_expansion_does_not_rewrite_rerank_or_user_question(rag):
    searches, reranks = [], []
    class Retriever:
        def search(self, query, top_k, *, as_of_date, metadata_filters=None):
            searches.append((query, top_k, as_of_date, metadata_filters))
            return [rag.make_row(1)]
    class Reranker:
        rerank_output_k = 1
        max_candidates = 50
        backend = "cross_encoder"
        last_stats = {}
        def rerank(self, query, candidates, top_k):
            reranks.append(query)
            return candidates[:top_k]
        def describe(self):
            return {}
    source = LivePipelineSource(RetrievalPipeline(Retriever(), Reranker()), expand_family_queries=True)
    query = "Tôi ngoại tình thì chia tài sản như nào"
    result = source.fetch(query=query, query_id="DEV_FAMILY_001", as_of_date="2026-12-06",
                          metadata_filters={"document_id": "doc_a"})
    assert len(searches) == 1 and searches[0][0].startswith(query)
    assert "nghĩa vụ chung thủy" in searches[0][0]
    assert searches[0][2] == "2026-12-06"
    assert searches[0][3] == {"document_id": "doc_a"}
    assert reranks == [query] and result["query"] == query
    assert result["stats"]["query_understanding"]["applied"]
    assert query not in json.dumps(result["stats"]["query_understanding"], ensure_ascii=False)


@pytest.mark.parametrize("enabled,mode,precomputed,expected", [
    ("true", "C_production_rag", None, VERSION), ("false", "C_production_rag", None, PROMPT_B_VERSION),
    ("true", "B_controlled_rag", None, PROMPT_B_VERSION),
    ("true", "C_production_rag", "fixture-artifact.json", PROMPT_B_VERSION),
])
def test_factory_separates_interactive_and_official_policy(rag, monkeypatch, enabled, mode, precomputed, expected):
    monkeypatch.setenv("LEGAL_RAG_CHAT_QUALITY", enabled)
    monkeypatch.setattr("reranking.pipeline.build_hybrid_retriever", lambda *args, **kwargs: SimpleNamespace(search=lambda *a: []))
    monkeypatch.setattr("reranking.reranker.build_reranker", lambda cfg: SimpleNamespace())
    monkeypatch.setattr("orchestration.rag_pipeline.load_parent_context_config",
                        lambda path: SimpleNamespace(enabled=False, max_context_chars=6000))
    monkeypatch.setattr("orchestration.rag_pipeline.compute_run_versions",
                        lambda **kwargs: RunVersions("sha256:corpus", "sha256:legacy", "conf_v2_20261201"))
    monkeypatch.setattr("orchestration.rag_pipeline.PrecomputedRerankedSource.from_file",
                        lambda *args, **kwargs: rag.StaticSource([]))
    pipeline = build_pipeline(generator=rag.FakeGenerator(), run_mode=mode, precomputed=precomputed)
    assert pipeline.prompt_version == expected
    active = expected == VERSION
    assert getattr(pipeline.source, "expand_family_queries", False) == active
    assert pipeline.recover_inline_citations == active
    assert (pipeline.versions.retrieval_config_version != "sha256:legacy") == active


def test_official_mode_rejects_quality_policy_injection(rag):
    old, _ = rag.make_pipeline([rag.make_row(1)])
    with pytest.raises(ValueError, match="official Run B"):
        RAGPipeline(old.source, old.generator, versions=old.versions, confidence=old.confidence,
                    max_context_chars=6000, recover_inline_citations=True)


def test_chat_response_can_return_grounded_answer_for_colloquial_question(rag):
    from agent.router.adapter import RuleRouterAdapter
    from orchestration.ask_service import AskService
    from schemas.models import AskRequest

    _, pipeline = interactive(rag, {"answer": "Theo [1], có thể giải thích nguyên tắc trong nguồn.",
                                   "evidence_indices": []})
    service = AskService(RuleRouterAdapter(understand_family=True), pipeline)
    query = "Tôi ngoại tình thì chia tài sản như nào"
    outcome = service.run(AskRequest(query=query, as_of_date="2026-12-06"))
    assert outcome.response.status == "SUCCESS" and outcome.response.route == "LEGAL_IN_SCOPE"
    assert outcome.response.citations and outcome.response.evidence
    assert outcome.rag.record.query == query
    assert outcome.rag.record.llm_calls == 1


def test_recovery_still_checks_source_map(rag):
    from orchestration.rag_pipeline import apply_grounding_gate

    old, _ = rag.make_pipeline([rag.make_row(1)])
    result = rag.run(old)
    corrupted = result.payload.model_copy(deep=True)
    corrupted.source_map[1]["document_id"] = "another-document"
    recovered = result.llm_response.model_copy(update={"evidence_indices": []})
    gate = apply_grounding_gate(corrupted, recovered, recover_inline_citations=True)
    assert gate.grounding_status == "FAIL" and gate.reason == "SOURCE_MAP_PROVENANCE_MISMATCH"
