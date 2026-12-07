"""Dependency wiring for the CLI and the API (Sprint 10 D5.1). No business logic here.

Settings come from the environment (or CLI flags):

===================================  =========================================================
``LEGAL_RAG_PIPELINE_MODE``           ``live`` (default) or ``mock`` (orchestration/fakes.py)
``LEGAL_RAG_REGENERATION``            ``on`` (default) or ``off`` for one production Gate retry
``RAG_PRECOMPUTED``                   reranked artifact instead of live retrieval (optional)
``ELASTICSEARCH_URL``                 BM25 index (live)
``QDRANT_URL``                        Qdrant server (live; use it when a batch run also reads)
``QDRANT_PATH``                       embedded Qdrant folder (live, single process only)
``LEGAL_RAG_EVENT_LOG``               JSONL via monitoring.StructuredLogger (PII/secret masked)
``LEGAL_RAG_CLARIFICATION_CATALOG``  Optional YAML catalog path (unset: generic clarification)
===================================  =========================================================
"""
from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Literal

from agent.router.adapter import RuleRouterAdapter
from agent.router.metadata_extraction import load_metadata_extraction_config
from caching.backend import DEFAULT_CONFIG, MemoryCacheBackend, load_cache_config
from caching.layers import AnswerCache, CacheLayer
from monitoring.pii_masker import PIIMasker
from monitoring.structured_logger import StructuredLogger
from orchestration.ask_service import AskService
from orchestration.clarification import load_clarification_catalog
from orchestration.events import EventSink, NullEventSink
from orchestration.regeneration import RegenerationPolicy

PRODUCTION_RUN_MODE = "C_production_rag"


@dataclass(frozen=True)
class ServiceSettings:
    mode: Literal["live", "mock"] = "live"
    precomputed: str | None = None
    elasticsearch_url: str | None = None
    qdrant_url: str | None = None
    qdrant_path: str | None = None
    event_log: str | None = None
    clarification_catalog: str | None = None
    metadata_extraction_config: str | None = None
    regeneration_enabled: bool = True
    litellm_url: str | None = None
    litellm_api_key: str | None = field(default=None, repr=False)
    litellm_client_config: str | None = None
    cache_enabled: bool | None = None
    cache_config: str | None = None
    low_confidence_retry: bool = True
    query_preparation: bool = True

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "ServiceSettings":
        env = os.environ if env is None else env

        def get(name: str) -> str | None:
            value = env.get(name, "").strip()
            return value or None

        mode = (get("LEGAL_RAG_PIPELINE_MODE") or "live").lower()
        if mode not in ("live", "mock"):
            raise ValueError(f"LEGAL_RAG_PIPELINE_MODE={mode!r} không hợp lệ, cần live hoặc mock")
        regeneration = (get("LEGAL_RAG_REGENERATION") or "on").lower()
        if regeneration not in ("on", "off"):
            raise ValueError(f"LEGAL_RAG_REGENERATION={regeneration!r} không hợp lệ, cần on hoặc off")
        cache = get("LEGAL_RAG_CACHE")
        if cache not in (None, "on", "off"):
            raise ValueError("LEGAL_RAG_CACHE must be on or off")
        retry = (get("LEGAL_RAG_LOW_CONFIDENCE_RETRY") or "on").lower()
        if retry not in ("on", "off"):
            raise ValueError("LEGAL_RAG_LOW_CONFIDENCE_RETRY must be on or off")
        preparation = (get("LEGAL_RAG_QUERY_PREPARATION") or "on").lower()
        if preparation not in ("on", "off"):
            raise ValueError("LEGAL_RAG_QUERY_PREPARATION must be on or off")
        return cls(mode=mode, regeneration_enabled=regeneration == "on", low_confidence_retry=retry == "on",
                   query_preparation=preparation == "on",
                   cache_config=get("LEGAL_RAG_CACHE_CONFIG"), cache_enabled=None if cache is None else cache == "on",
                   precomputed=get("RAG_PRECOMPUTED"), elasticsearch_url=get("ELASTICSEARCH_URL"),
                   qdrant_url=get("QDRANT_URL"), qdrant_path=get("QDRANT_PATH"), event_log=get("LEGAL_RAG_EVENT_LOG"),
                   clarification_catalog=get("LEGAL_RAG_CLARIFICATION_CATALOG"),
                   metadata_extraction_config=get("LEGAL_RAG_METADATA_EXTRACTION_CONFIG"),
                   litellm_url=get("LEGAL_RAG_LITELLM_URL"), litellm_api_key=get("LEGAL_RAG_LITELLM_API_KEY"),
                   litellm_client_config=get("LEGAL_RAG_LITELLM_CLIENT_CONFIG"))


def parse_api_keys(value: str) -> tuple[str, ...]:
    return tuple(key for key in map(str.strip, value.split(",")) if key)


def build_event_sink(settings: ServiceSettings, *, secret_values: Iterable[str] = ()) -> EventSink:
    if settings.event_log:
        if settings.litellm_api_key:
            secret_values = (*secret_values, settings.litellm_api_key)
        return StructuredLogger(settings.event_log, masker=PIIMasker(secret_values=secret_values))
    return NullEventSink()


def build_ask_service(settings: ServiceSettings | None = None, *, sink: EventSink | None = None,
                      secret_values: Iterable[str] = ()) -> AskService:
    """Real router + the shared RAGPipeline in production mode (or the mock pipeline)."""
    settings = settings or ServiceSettings.from_env()
    secret_values = tuple(secret_values)
    regeneration = RegenerationPolicy() if settings.regeneration_enabled else None
    catalog = load_clarification_catalog(settings.clarification_catalog) if settings.clarification_catalog else None
    answer_cache = retrieval_cache = prompt_cache = None
    if settings.cache_enabled is not False:
        config = load_cache_config(settings.cache_config or DEFAULT_CONFIG)
        if config.answer.enabled:
            answer_cache = AnswerCache(MemoryCacheBackend(config.max_entries), config.ttl_seconds)
        if config.retrieval.enabled:
            retrieval_cache = CacheLayer(MemoryCacheBackend(config.max_entries), config.ttl_seconds)
        if config.prompt.enabled:
            prompt_cache = CacheLayer(MemoryCacheBackend(config.max_entries), config.ttl_seconds)
    if settings.mode == "mock":
        from orchestration.fakes import build_mock_pipeline

        pipeline = build_mock_pipeline(run_mode=PRODUCTION_RUN_MODE, regeneration=regeneration)
        if retrieval_cache or prompt_cache:
            pipeline.configure_caches(retrieval_cache, prompt_cache)
    else:
        from orchestration.rag_pipeline import build_pipeline

        generator = None
        if settings.litellm_url:
            from model_gateway.openai_compatible import OpenAICompatibleGateway, load_litellm_client_config

            generator = OpenAICompatibleGateway(settings.litellm_url, load_litellm_client_config(settings.litellm_client_config),
                                                api_key=settings.litellm_api_key, secret_values=secret_values)
        pipeline = build_pipeline(generator=generator, precomputed=settings.precomputed, elasticsearch_url=settings.elasticsearch_url,
                                  qdrant_url=settings.qdrant_url, qdrant_path=settings.qdrant_path,
                                  run_mode=PRODUCTION_RUN_MODE, regeneration=regeneration,
                                  retrieval_cache=retrieval_cache, prompt_cache=prompt_cache)
    router = RuleRouterAdapter()
    meta_config = (
        load_metadata_extraction_config(settings.metadata_extraction_config)
        if settings.metadata_extraction_config
        else load_metadata_extraction_config()
    )
    metadata_extractor = None
    if meta_config.enabled:
        from orchestration.rag_pipeline import build_metadata_extractor

        # Same corpus as retrieval; live mode also checks the hash the pipeline loaded (FR2.2, FR8.9).
        expected = None if settings.mode == "mock" else pipeline.versions.corpus_version
        metadata_extractor = build_metadata_extractor(meta_config, expected_corpus_version=expected)
    if sink is None:
        sink = build_event_sink(settings, secret_values=secret_values)
    return AskService(router, pipeline, sink=sink, clarification_catalog=catalog,
                      metadata_extractor=metadata_extractor, answer_cache=answer_cache,
                      low_confidence_retry=settings.low_confidence_retry,
                      query_preparation=settings.query_preparation)


__all__ = ["PRODUCTION_RUN_MODE", "ServiceSettings", "build_ask_service", "build_event_sink", "parse_api_keys"]
