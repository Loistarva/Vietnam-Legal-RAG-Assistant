import hashlib
import json

from caching.normalize import normalize_query

CACHE_SCHEMA = "cache_v1"


def corpus_prefix(layer: str, corpus_version: str) -> str:
    short = corpus_version.removeprefix("sha256:")[:12]
    return f"legal_rag:{layer}:{short}:"


def _key(layer, fields):
    fields["cache_schema"] = CACHE_SCHEMA
    corpus = fields["corpus_version"]
    encoded = json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return corpus_prefix(layer, corpus) + hashlib.sha256(encoded).hexdigest()


def retrieval_cache_key(*, normalized_query, as_of_date, metadata_filters, corpus_version,
                        retrieval_config_version, rerank_config_sha256, rerank_output_k):
    fields = locals().copy()
    fields["normalized_query"] = normalize_query(normalized_query)
    return _key("retrieval", fields)


def answer_cache_key(*, normalized_query, as_of_date, metadata_filters, corpus_version,
                     retrieval_config_version, rerank_config_sha256, threshold_config_version,
                     prompt_version, model, model_digest, gen_params, gate_version):
    fields = locals().copy()
    fields["normalized_query"] = normalize_query(normalized_query)
    return _key("answer", fields)


def prompt_cache_key(*, prompt, model, model_digest, gen_params, structured_output_schema_version,
                     corpus_version):
    fields = locals().copy()
    fields["prompt_sha256"] = hashlib.sha256(fields.pop("prompt").encode()).hexdigest()
    return _key("prompt", fields)
