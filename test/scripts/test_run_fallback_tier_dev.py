import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from model_gateway.llm_gateway import DEFAULT_CONFIG_PATH, GatewayExecutionError, QwenGateway
from scripts import run_fallback_tier_dev as tier


@pytest.fixture
def backend(monkeypatch):
    gateway = Mock(side_effect=lambda config: SimpleNamespace(config=config, model_digest="digest-3b"))
    gateway.load_config.side_effect = QwenGateway.load_config
    pipeline = Mock()
    factory = Mock(return_value=pipeline)

    def build(*, precomputed, generator):
        pipeline.generator = generator
        return pipeline

    factory.side_effect = build
    monkeypatch.setattr(tier, "QwenGateway", gateway)
    monkeypatch.setattr(tier, "build_pipeline", factory)
    monkeypatch.setattr(tier, "_model", "qwen2.5:3b")
    monkeypatch.setattr(tier, "_precomputed", tier.DEFAULT_PRECOMPUTED)
    tier._pipeline.cache_clear()
    yield gateway, factory, pipeline
    tier._pipeline.cache_clear()


@pytest.mark.req("FR6.3")
def test_adapter_changes_only_model_and_reuses_pipeline(backend, monkeypatch):
    gateway, factory, pipeline = backend
    query = {"query_id": "Q1", "query": "Câu hỏi", "as_of_date": "2025-01-01"}
    pipeline.run.return_value.record.model_dump.return_value = {"query_id": "Q1"}
    assert tier.run_rag_with_model(query) == {"query_id": "Q1"}
    second = {**query, "query_id": "Q2"}
    tier.run_rag_with_model(second)
    pipeline.run.assert_called_with(**second, as_of_date_source="benchmark")
    pipeline.run.return_value.record.model_dump.assert_called_with(mode="json")
    gateway.load_config.assert_called_once_with(DEFAULT_CONFIG_PATH)
    config = gateway.call_args.args[0]
    assert config.model_dump() == {**QwenGateway.load_config(DEFAULT_CONFIG_PATH).model_dump(), "model": "qwen2.5:3b"}
    factory.assert_called_once_with(precomputed=tier.DEFAULT_PRECOMPUTED, generator=pipeline.generator)
    monkeypatch.setattr(tier, "_model", "qwen2.5:7b")
    tier.run_rag_with_model(second)
    assert gateway.call_count == factory.call_count == 2
    assert gateway.call_args.args[0].model == "qwen2.5:7b"


@pytest.mark.req("FR6.3")
def test_missing_model_propagates_without_switching_tier(backend):
    gateway, _, pipeline = backend
    pipeline.run.side_effect = GatewayExecutionError("model qwen2.5:3b not found")
    with pytest.raises(GatewayExecutionError, match="qwen2.5:3b not found"):
        tier.run_rag_with_model({"query_id": "Q1", "query": "Câu hỏi", "as_of_date": "2025-01-01"})
    assert [call.args[0].model for call in gateway.call_args_list] == ["qwen2.5:3b"]


@pytest.mark.req("FR6.3")
def test_summary_scores_raw_run_b_envelopes(tmp_path, monkeypatch):
    gold_path = tmp_path / "gold.json"
    clause = "LAW_art_1_clause_1"
    ids = ["Q1", "Q2", "Q3"]
    gold_path.write_text(json.dumps([{"id": qid, "split": "dev", "gold_clause_ids": [clause]}
                                     for qid in ids]), encoding="utf-8")
    monkeypatch.setattr(tier, "GOLD", gold_path)
    results = tmp_path / "results.jsonl"
    with results.open("w", encoding="utf-8") as stream:
        for i, qid in enumerate(ids, 1):
            answer = "中文" if i == 3 else "Câu trả lời."
            record = {
                "grounding_status": "FAIL" if i == 3 else "PASS",
                "llm_calls": 1, "latency_ms": 100 * i,
                "retrieval_trace": {"llm": {"answer_before_gate": answer, "cjk_chars_before_gate": 2 if i == 3 else 0}},
                "citations": [] if i == 3 else [{"clause_id": clause}],
            }
            stream.write(json.dumps({"status": "SUCCESS", "query_id": qid, "result": record}) + "\n")
    summary = tier._summary(results, "qwen2.5:3b", None, failed=1)
    assert summary["model_digest"] is None
    assert (summary["num_questions"], summary["evaluated_questions"], summary["error_count"]) == (4, 3, 1)
    assert summary["gate_pass_rate"] == pytest.approx(2 / 3)
    assert summary["non_vietnamese_answer_rate"] == pytest.approx(1 / 3)
    assert summary["citation_precision"] == summary["citation_recall"] == 0.6667
    assert summary["latency_ms"] == {"p50": 200, "p95": 290}


@pytest.mark.req("FR6.3")
def test_dev45_manifest_and_resume_are_model_specific(tmp_path, backend):
    gateway, factory, pipeline = backend
    ids = json.loads(tier.DEV45_SELECTION.read_text(encoding="utf-8"))["query_ids"]
    pipeline.run.return_value.record.model_dump.return_value = {"grounding_status": "ABSTAIN", "llm_calls": 0}
    args = ["--output-dir", str(tmp_path), "--model"]
    assert tier.main([*args, "qwen2.5:3b"]) == 0
    assert [call.kwargs["query_id"] for call in pipeline.run.call_args_list] == ids
    assert len(ids) == 45
    results = (tmp_path / "results.jsonl").read_bytes()
    assert tier.main([*args, "qwen2.5:3b"]) == 0
    manifest = json.loads((tmp_path / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["skipped"] == 45
    assert manifest["runtime"]["model"] == "qwen2.5:3b"
    assert manifest["precomputed_artifact"]["path"] == "retrieval/results/dev_hybrid_reranker.json"
    assert tier.main([*args, "qwen2.5:7b"]) == 1
    assert (tmp_path / "results.jsonl").read_bytes() == results
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert (summary["model"], summary["model_digest"]) == ("qwen2.5:3b", "digest-3b")
    assert pipeline.run.call_count == 45


@pytest.mark.req("FR6.3")
def test_mixed_dev_and_test_ids_rejected_before_execution(tmp_path, backend, capsys):
    gateway, factory, _ = backend
    test_id = (tier.ROOT / "evaluation/rubrics/test30_ids_v1.txt").read_text(encoding="utf-8-sig").splitlines()[0]
    ids = tmp_path / "ids.txt"
    ids.write_text(f"HN_001\n{test_id}\n", encoding="utf-8")
    output = tmp_path / "run"
    assert tier.main(["--model", "qwen2.5:3b", "--output-dir", str(output), "--input", str(ids)]) == 1
    assert test_id in capsys.readouterr().err
    gateway.assert_not_called()
    factory.assert_not_called()
    assert not output.exists()
