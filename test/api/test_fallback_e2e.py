"""E2E API tests for LiteLLM fallback, error handling, wiring, official-run locking, and live NFR3.5."""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import requests
from fastapi.testclient import TestClient

import orchestration.rag_pipeline as rag_pipeline_mod
import reranking.pipeline as reranking_pipeline
import reranking.reranker as reranking_reranker
import scripts.run_rag_batch as run_rag_batch
from api.main import create_app
from api.settings import ApiSettings
from generation.prompt_builder import PROMPT_B_VERSION, build_controlled_rag_prompt
from model_gateway.llm_gateway import QwenGateway
from model_gateway.openai_compatible import (
    OpenAICompatibleConfig,
    OpenAICompatibleGateway,
    load_litellm_client_config,
)
from orchestration.ask_service import AskService, RuleRouterAdapter
from orchestration.events import ListEventSink, StageEmitter
from orchestration.fakes import FixtureSource, build_mock_pipeline
from orchestration.wiring import ServiceSettings, build_ask_service, build_event_sink
from schemas.models import AskResponse

API_KEY = "fallback-e2e-configured-test-key"
AUTH = {"X-API-Key": API_KEY}
LEGAL_QUERY = "Nam phải đủ bao nhiêu tuổi để kết hôn?"
ASK_PATH = "/api/v1/ask"


class _FakeRetriever:
    def search(self, query: str, top_k: int, *, as_of_date: str | None = None) -> list[dict[str, Any]]:
        return []


class _FakeReranker:
    def rerank(self, query: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return []


def _make_response(
    *,
    status_code: int = 200,
    body: dict[str, Any] | str | None = None,
    headers: dict[str, str] | None = None,
) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    if headers:
        resp.headers.update(headers)
    if isinstance(body, str):
        resp._content = body.encode("utf-8")
    elif body is not None:
        resp._content = json.dumps(body, ensure_ascii=False).encode("utf-8")
    else:
        resp._content = b""
    return resp


def _build_litellm_api_client(
    *,
    base_url: str = "http://secret-litellm.internal:4000",
    api_key: str | None = "sk-proxy-secret-987654321",
    config: OpenAICompatibleConfig | None = None,
) -> tuple[TestClient, ListEventSink]:
    sink = ListEventSink()
    gateway = OpenAICompatibleGateway(
        base_url,
        config if config is not None else load_litellm_client_config(),
        api_key=api_key,
    )
    pipeline = build_mock_pipeline(source=FixtureSource(), generator=gateway, run_mode="C_production_rag")
    service = AskService(RuleRouterAdapter(), pipeline, sink=sink, today=lambda: date(2026, 11, 16))
    app = create_app(settings=ApiSettings(api_keys=API_KEY), service=service)
    return TestClient(app), sink


@pytest.mark.req("FR6.3-AC4")
@pytest.mark.parametrize(
    ("outcome", "expected_http", "expected_code", "expected_retryable"),
    [
        (_make_response(status_code=503, body="legal-rag-primary and legal-rag-fallback down"), 503, "LLM_UNAVAILABLE", True),
        (_make_response(status_code=429, body="rate limit on legal-rag-fallback"), 503, "LLM_UNAVAILABLE", True),
        (requests.ConnectionError("refused http://secret-litellm.internal:4000"), 503, "LLM_UNAVAILABLE", True),
        (_make_response(status_code=504, body="timeout legal-rag-primary"), 504, "LLM_TIMEOUT", True),
        (requests.ReadTimeout("timed out sk-proxy-secret-987654321"), 504, "LLM_TIMEOUT", True),
        (_make_response(status_code=401, body="bad key sk-proxy-secret-987654321"), 500, "INTERNAL_ERROR", False),
    ],
    ids=["http-503", "http-429", "connection-error", "http-504", "read-timeout", "http-401"],
)
def test_api_returns_fixed_vietnamese_error_without_leaking_proxy_details(
    monkeypatch,
    outcome: requests.Response | Exception,
    expected_http: int,
    expected_code: str,
    expected_retryable: bool,
):
    def fake_post(*args, **kwargs):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(requests, "post", fake_post)
    client, sink = _build_litellm_api_client()

    response = client.post(ASK_PATH, json={"query": LEGAL_QUERY}, headers=AUTH)

    assert response.status_code == expected_http
    body = AskResponse.model_validate(response.json())
    assert body.status == "ERROR"
    assert body.grounding_status == "NOT_RUN"
    assert body.error_code == expected_code
    assert body.error is not None
    assert body.error.retryable is expected_retryable
    assert body.answer is None

    # Fixed Vietnamese message must never leak internal proxy URL, API key, or tier names.
    # The port is checked in the message only: random IDs elsewhere in the JSON may contain "4000".
    assert "4000" not in body.error.message
    raw_text = response.text
    for forbidden in (
        "secret-litellm.internal",
        "http://secret-litellm",
        "sk-proxy-secret-987654321",
        "legal-rag-primary",
        "legal-rag-fallback",
    ):
        assert forbidden not in raw_text

    failed_events = [e for e in sink.events if e.event_type == "generation_failed"]
    assert len(failed_events) == 1
    assert failed_events[0].error_code == expected_code


@pytest.mark.req("FR6.3-AC1")
@pytest.mark.req("NFR8.1-AC1")
def test_api_e2e_fallback_tier_passes_gate_and_logs_cost_and_fallback_status(monkeypatch):
    answer_json = json.dumps(
        {
            "answer": "Theo [1], nam từ đủ 20 tuổi trở lên mới đủ điều kiện kết hôn.",
            "evidence_indices": [1],
            "abstained": False,
        },
        ensure_ascii=False,
    )

    def fake_post(*args, **kwargs):
        return _make_response(
            body={
                "model": "qwen2.5:3b",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": answer_json}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 220, "completion_tokens": 45},
            },
            headers={"x-litellm-response-cost": "0.00175"},
        )

    monkeypatch.setattr(requests, "post", fake_post)
    client, sink = _build_litellm_api_client()

    response = client.post(ASK_PATH, json={"query": LEGAL_QUERY}, headers=AUTH)

    assert response.status_code == 200
    body = AskResponse.model_validate(response.json())
    assert body.status == "SUCCESS"
    assert body.grounding_status == "PASS"
    assert body.answer is not None and "20 tuổi" in body.answer
    assert len(body.citations) == 1

    finished = [e for e in sink.events if e.event_type == "generation_finished"]
    assert len(finished) == 1
    assert finished[0].masked_metadata["model"] == "qwen2.5:3b"
    assert finished[0].masked_metadata["fallback_status"] == "fallback"
    assert finished[0].masked_metadata["cost_usd"] == pytest.approx(0.00175)


@pytest.mark.req("FR6.3-AC5")
def test_official_batch_mode_always_uses_native_qwen_even_when_litellm_env_is_set(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("LEGAL_RAG_LITELLM_URL", "http://127.0.0.1:4000")
    monkeypatch.setenv("LEGAL_RAG_LITELLM_API_KEY", "sk-should-be-ignored-in-official")

    input_path = tmp_path / "ids.txt"
    input_path.write_text("HN_001\n", encoding="utf-8")
    benchmark_path = tmp_path / "queries_dev.json"
    benchmark_path.write_text(
        json.dumps([{"id": "HN_001", "question": LEGAL_QUERY, "as_of_date": "2026-10-15"}], ensure_ascii=False),
        encoding="utf-8",
    )

    # 1. Both official=True and --allow-test-split reject custom runners
    rc_official = run_rag_batch.main(
        [
            "--input",
            str(input_path),
            "--benchmark",
            str(benchmark_path),
            "--output-dir",
            str(tmp_path / "out1"),
            "--runner",
            "custom.module:litellm_runner",
        ],
        official=True,
    )
    assert rc_official == 2

    rc_test_split = run_rag_batch.main(
        [
            "--input",
            str(input_path),
            "--benchmark",
            str(benchmark_path),
            "--output-dir",
            str(tmp_path / "out2"),
            "--allow-test-split",
            "--runner",
            "custom.module:litellm_runner",
        ]
    )
    assert rc_test_split == 2

    # 2. The official batch runner (orchestration.rag_pipeline:run_rag -> build_pipeline) ignores LEGAL_RAG_LITELLM_URL
    #    and constructs native QwenGateway with fallback_locked=True.
    monkeypatch.setattr(reranking_pipeline, "build_hybrid_retriever", lambda settings, **kw: _FakeRetriever())
    monkeypatch.setattr(reranking_reranker, "build_reranker", lambda config, **kw: _FakeReranker())
    monkeypatch.setattr(QwenGateway, "_probe_ollama_metadata", lambda self: None)

    pipeline = rag_pipeline_mod.build_pipeline()
    assert isinstance(pipeline.generator, QwenGateway)
    assert not isinstance(pipeline.generator, OpenAICompatibleGateway)
    assert pipeline.generator.config.fallback_locked is True


@pytest.mark.req("FR6.1-AC2")
@pytest.mark.req("FR6.3-AC5")
def test_wiring_selects_openai_compatible_when_litellm_url_set_and_masks_key(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(reranking_pipeline, "build_hybrid_retriever", lambda settings, **kw: _FakeRetriever())
    monkeypatch.setattr(reranking_reranker, "build_reranker", lambda config, **kw: _FakeReranker())
    monkeypatch.setattr(QwenGateway, "_probe_ollama_metadata", lambda self: None)

    env = {
        "LEGAL_RAG_PIPELINE_MODE": "live",
        "LEGAL_RAG_LITELLM_URL": "http://127.0.0.1:4000",
        "LEGAL_RAG_LITELLM_API_KEY": "sk-wiring-secret-12345678",
    }
    settings = ServiceSettings.from_env(env)
    assert settings.litellm_url == "http://127.0.0.1:4000"
    assert settings.litellm_api_key == "sk-wiring-secret-12345678"
    assert "sk-wiring-secret-12345678" not in repr(settings)

    svc_litellm = build_ask_service(settings)
    litellm_gen = getattr(svc_litellm.pipeline.generator, "generator", svc_litellm.pipeline.generator)
    assert isinstance(litellm_gen, OpenAICompatibleGateway)

    # Without LEGAL_RAG_LITELLM_URL -> native QwenGateway
    svc_native = build_ask_service(ServiceSettings.from_env({"LEGAL_RAG_PIPELINE_MODE": "live"}))
    native_gen = getattr(svc_native.pipeline.generator, "generator", svc_native.pipeline.generator)
    assert isinstance(native_gen, QwenGateway)
    assert native_gen.config.fallback_locked is True

    # Event sink masks litellm_api_key when writing logs
    log_file = tmp_path / "events.jsonl"
    sink = build_event_sink(
        ServiceSettings(event_log=str(log_file), litellm_api_key="sk-wiring-secret-12345678"),
    )
    emitter = StageEmitter("q_mask_key", sink)
    emitter.emit("llm", "generation_failed", "error", error_code="LLM_UNAVAILABLE", reason="sk-wiring-secret-12345678")
    close = getattr(sink, "close", None)
    if close is not None:
        close(timeout=2.0)
    content = log_file.read_text(encoding="utf-8")
    assert "sk-wiring-secret-12345678" not in content


@pytest.mark.live
@pytest.mark.req("NFR3.5-AC1")
def test_live_litellm_proxy_fallback_returns_http_200_non_error():
    if os.getenv("LEGAL_RAG_LITELLM_LIVE_TEST", "").strip() != "1":
        pytest.skip("Set LEGAL_RAG_LITELLM_LIVE_TEST=1 with a running LiteLLM Proxy Docker container to run live test.")

    base_url = os.getenv("LEGAL_RAG_LITELLM_URL", "http://127.0.0.1:4000").strip()
    api_key = os.getenv("LEGAL_RAG_LITELLM_API_KEY", "").strip() or None
    client, sink = _build_litellm_api_client(base_url=base_url, api_key=api_key)

    response = client.post(ASK_PATH, json={"query": LEGAL_QUERY}, headers=AUTH)

    assert response.status_code == 200
    body = AskResponse.model_validate(response.json())
    assert body.status in ("SUCCESS", "ABSTAIN", "NEEDS_CLARIFICATION")
    assert body.status != "ERROR"
    # The proxy for this test has a broken primary (docs/operations/litellm_proxy.md), so the
    # answer must come from the fallback tier and be labelled as such.
    finished = [e for e in sink.events if e.event_type == "generation_finished"]
    assert finished and finished[0].masked_metadata["fallback_status"] == "fallback"


@pytest.mark.live
@pytest.mark.req("FR6.3-AC8")
@pytest.mark.skipif(
    os.getenv("LEGAL_RAG_LITELLM_LIVE_TEST", "").strip() != "1",
    reason="Set LEGAL_RAG_LITELLM_LIVE_TEST=1 with Ollama and LiteLLM running.",
)
def test_live_litellm_matches_native_qwen_on_dev30(tmp_path: Path):
    from scripts.verify_qwen_live import QUERIES_DEV, ROOT_DIR, build_context_payload

    manifest = json.loads((ROOT_DIR / "evaluation/manifests/dev_gold_30_manifest.json").read_text(encoding="utf-8"))
    query_ids = sorted(manifest["question_ids"])[:10]
    assert len(set(query_ids)) == 10
    dev_queries = {
        query["id"]: query for query in json.loads(QUERIES_DEV.read_text(encoding="utf-8-sig"))
        if query["split"] == "dev"
    }
    native = QwenGateway(ROOT_DIR / "model_gateway/config/local_qwen.yaml")
    proxy = OpenAICompatibleGateway(
        os.getenv("LEGAL_RAG_LITELLM_URL", "http://127.0.0.1:4000"),
        api_key=os.getenv("LEGAL_RAG_LITELLM_API_KEY"),
    )
    comparisons = []
    mismatches = []
    new_truncations = []
    for query_id in query_ids:
        context = build_context_payload(dev_queries[query_id])
        prompt = build_controlled_rag_prompt(context)
        outcomes = {}
        for name, gateway in (("qwen", native), ("litellm", proxy)):
            response = gateway.generate(
                prompt, query_id, "B_controlled_rag", PROMPT_B_VERSION,
                structured_output=True, max_evidence_index=len(context.evidence_items),
            )
            gate = rag_pipeline_mod.apply_grounding_gate(context, response)
            outcomes[name] = {
                "model": response.model,
                "gate_status": gate.grounding_status,
                "evidence_indices": response.evidence_indices,
                "done_reason": response.done_reason,
                "truncated": response.truncated,
            }
        comparisons.append({"query_id": query_id, **outcomes})
        qwen, litellm = outcomes["qwen"], outcomes["litellm"]
        if any(qwen[key] != litellm[key] for key in ("gate_status", "evidence_indices")):
            mismatches.append(query_id)
        if litellm["done_reason"] == "length" and not qwen["truncated"]:
            new_truncations.append(query_id)

    report = tmp_path / "litellm_dev30_comparison.json"
    report.write_text(json.dumps(comparisons, ensure_ascii=False, indent=2), encoding="utf-8")
    assert len(mismatches) <= 1, f"Gate or evidence mismatch for {mismatches}, see {report}"
    assert not new_truncations, f"New LiteLLM truncations for {new_truncations}, see {report}"
