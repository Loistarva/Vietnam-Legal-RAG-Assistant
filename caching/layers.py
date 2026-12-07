"""Cache boundaries around the post-Gate display, reranked candidates and raw model output."""
import json
from threading import local
from time import perf_counter

from caching.backend import CacheBackend
from caching.keys import prompt_cache_key, retrieval_cache_key
from monitoring.pii_masker import PIIMasker
from schemas.models import LLMResponse


def model_identity(generator):
    cfg = generator.config
    return {
        "model": cfg.model,
        "model_digest": getattr(generator, "model_digest", None),
        "gen_params": {name: getattr(cfg, name, None) for name in
                       ("temperature", "num_predict", "num_ctx", "repeat_penalty",
                        "model_alias", "structured_output_mode", "external_fallback_enabled")},
    }


class CacheLayer:
    def __init__(self, backend: CacheBackend, ttl_seconds: int = 86400, *, external_backend=False):
        self.backend = backend
        self.ttl_seconds = ttl_seconds
        self.external_backend = external_backend

    def lookup(self, key, events=None, trace=None):
        layer = key.split(":")[1]
        started = perf_counter()
        value = self.backend.get(key)
        elapsed = (perf_counter() - started) * 1000
        status = "hit" if value is not None else "miss"
        if trace is not None:
            trace[layer] = status
        if events is not None:
            events.emit("cache", f"{layer}_cache_lookup", status, duration_ms=elapsed,
                        cache_layer=layer, cache_backend="external" if self.external_backend else "memory",
                        cache_key_prefix=key.rsplit(":", 1)[1][:12])
        return json.loads(value) if value is not None else None, elapsed

    def write(self, key, data, query):
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        # A provider can echo user text in the output. Skip the entry to preserve it verbatim on misses.
        if query and json.dumps(query, ensure_ascii=False)[1:-1] in encoded:
            return
        self.backend.set(key, encoded.encode(), self.ttl_seconds)


class AnswerCache(CacheLayer):
    def store(self, key, response, *, versions, fallback_status, query, trace):
        if (response.status != "SUCCESS" or response.grounding_status != "PASS"
                or response.route not in ("LEGAL_IN_SCOPE", "MIXED_REVIEW") or fallback_status != "none"):
            return
        display = response.model_dump(mode="json", include={
            "answer", "citations", "evidence", "status", "grounding_status", "disclaimer", "route",
        })
        # Raw model drafts are unnecessary when replaying a verified answer.
        trace = dict(trace)
        for section, draft in (("llm", "answer_before_gate"), ("regeneration", "first_answer_before_gate")):
            if section in trace:
                trace[section] = {k: v for k, v in trace[section].items() if k != draft}
        data = dict(display=display, versions=versions, served_from_query_id=response.query_id, trace=trace)
        if self.external_backend:
            data = PIIMasker(debug=True).sanitize(data)
        self.write(key, data, query)


class CachedCandidateSource:
    def __init__(self, source, layer: CacheLayer, *, corpus_version, retrieval_config_version,
                 rerank_config_sha256, rerank_output_k):
        self.source = source
        self.name = source.name
        self.measures_retrieval = getattr(source, "measures_retrieval", False)
        self.layer = layer
        self.identity = dict(corpus_version=corpus_version, retrieval_config_version=retrieval_config_version,
                             rerank_config_sha256=rerank_config_sha256, rerank_output_k=rerank_output_k)

    def __getattr__(self, name):
        return getattr(self.source, name)

    def fetch(self, *, query_id, query, as_of_date, metadata_filters=None, events=None, cache_trace=None):
        filters = (metadata_filters.model_dump(exclude_none=True) if hasattr(metadata_filters, "model_dump")
                   else metadata_filters)
        key = retrieval_cache_key(normalized_query=query, as_of_date=as_of_date, metadata_filters=filters,
                                  **self.identity)
        cached, _ = self.layer.lookup(key, events, cache_trace)
        if cached is not None:
            for row in cached["results"]:
                if "query_id" in row:
                    row["query_id"] = query_id
                if "query" in row:
                    row["query"] = query
            return dict(cached, query_id=query_id, query=query)
        kwargs = {"metadata_filters": metadata_filters} if metadata_filters is not None else {}
        envelope = self.source.fetch(query_id=query_id, query=query, as_of_date=as_of_date, **kwargs)
        if envelope.get("query_id") == query_id:
            data = {k: v for k, v in envelope.items() if k not in ("query", "query_id", "results")}
            data["results"] = [
                {k: None if k in ("query", "query_id") else v for k, v in row.items()}
                for row in envelope.get("results", [])[:self.identity["rerank_output_k"]]
            ]
            self.layer.write(key, data, query)
        return envelope


class CachingGenerator:
    def __init__(self, generator, layer: CacheLayer, *, corpus_version):
        self.generator = generator
        self.layer = layer
        self.corpus_version = corpus_version
        self._call = local()

    def __getattr__(self, name):
        return getattr(self.generator, name)

    @property
    def config(self):
        return self.generator.config

    @property
    def model_digest(self):
        return getattr(self.generator, "model_digest", None)

    @property
    def last_call_metadata(self):
        return getattr(self._call, "metadata", {})

    def generate(self, prompt, query_id, run_mode, prompt_version, structured_output=False, schema=None,
                 max_evidence_index=None, allowed_missing_facts=None, *, events=None, cache_trace=None, query=None):
        options = {"structured_output": structured_output}
        options.update({k: v for k, v in (("schema", schema), ("max_evidence_index", max_evidence_index),
                                          ("allowed_missing_facts", allowed_missing_facts)) if v is not None})
        schema_identity = {"version": "structured_v1", "run_mode": run_mode, "prompt_version": prompt_version, **options}
        key = prompt_cache_key(prompt=prompt, structured_output_schema_version=schema_identity,
                               corpus_version=self.corpus_version, **model_identity(self.generator))
        self._call.metadata = {}
        started = perf_counter()
        cached, _ = self.layer.lookup(key, events, cache_trace)
        if cached is not None:
            # No model ran: report zero cost and the lookup time, not the stored call's (NFR8.1, NFR2.2).
            metadata = {**cached["metadata"], "cache_hit": True}
            if "cost_usd" in metadata:
                metadata["cost_usd"] = 0.0
            self._call.metadata = metadata
            replay = dict(cached["response"], query_id=query_id,
                          latency_ms=round((perf_counter() - started) * 1000.0, 3))
            for field in ("load_duration_ms", "prompt_eval_duration_ms", "eval_duration_ms",
                          "total_duration_ms", "ttft_model_ms"):
                replay[field] = None
            return LLMResponse.model_validate(replay)
        response = self.generator.generate(prompt, query_id, run_mode, prompt_version, **options)
        metadata = getattr(self.generator, "last_call_metadata", {})
        self._call.metadata = {**metadata, "cache_hit": False}
        if response.fallback_status == "none":
            data = {"response": response.model_dump(mode="json", exclude={"query_id"}),
                    "metadata": {k: metadata[k] for k in ("provider", "pii_masked", "cost_usd", "fallback_status")
                                 if k in metadata}}
            if self.layer.external_backend:
                # Values leave the process: mask contact details as the answer layer does (FR2.9 3.4).
                data = PIIMasker(debug=True).sanitize(data)
            self.layer.write(key, data, query)
        return response
