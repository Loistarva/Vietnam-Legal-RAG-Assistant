import json
import unicodedata
from pathlib import Path

import pytest
from pydantic import ValidationError

from caching.backend import CacheConfig, MemoryCacheBackend, load_cache_config
from caching.keys import answer_cache_key, corpus_prefix, prompt_cache_key, retrieval_cache_key
from caching.normalize import normalize_query
from scripts import cache_admin
from scripts.run_rag_batch import main as batch

COMMON = dict(as_of_date="2026-01-01", metadata_filters={"document_id": "law"}, corpus_version="corpus",
              retrieval_config_version="retrieval", rerank_config_sha256="rerank")
MODEL = dict(model="local", model_digest="digest", gen_params={"temperature": 0})
ANSWER = dict(**COMMON, **MODEL, threshold_config_version="threshold", prompt_version="prompt", gate_version="gate")


@pytest.mark.req("FR2.9-AC2")
@pytest.mark.parametrize("field", list(ANSWER))
def test_each_answer_key_dimension_invalidates(field):
    args = dict(ANSWER, normalized_query="kết hôn")
    changed = dict(args, **{field: {"changed": True} if isinstance(args[field], dict) else "changed"})
    assert answer_cache_key(**args) != answer_cache_key(**changed)


@pytest.mark.req("FR2.9-AC3")
def test_contrast_pairs_at_all_three_layers():
    path = Path(__file__).parents[1] / "fixtures/cache/contrast_pairs_v1.jsonl"
    pairs = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert sum(not p["same_meaning"] for p in pairs) >= 40
    for pair in pairs:
        a, b = pair["left"], pair["right"]
        for build in (lambda q: answer_cache_key(normalized_query=q, **ANSWER),
                      lambda q: retrieval_cache_key(normalized_query=q, rerank_output_k=10, **COMMON)):
            assert (build(a) == build(b)) == pair["normalized_match"]
        assert prompt_cache_key(prompt=a, structured_output_schema_version="v1", corpus_version="c", **MODEL) != (
            prompt_cache_key(prompt=b, structured_output_schema_version="v1", corpus_version="c", **MODEL))
    assert normalize_query(unicodedata.normalize("NFD", "  KẾT   HÔN 52/2014… ")) == "kết hôn 52/2014"
    assert normalize_query("con?") != normalize_query("cón?")


@pytest.mark.req("FR2.9-AC9")
def test_flush_isolates_corpus_and_all_layers():
    backend = MemoryCacheBackend()
    for version in ("old", "new"):
        for layer in ("answer", "retrieval", "prompt"):
            backend.set(corpus_prefix(layer, version) + "hash", b"value", 100)
    assert cache_admin.main(["flush", "--corpus-version", "sha256:old"], backend=backend) == 0
    for layer in ("answer", "retrieval", "prompt"):
        assert backend.get(corpus_prefix(layer, "old") + "hash") is None
        assert backend.get(corpus_prefix(layer, "new") + "hash") == b"value"
    assert cache_admin.main(["flush", "--all"], backend=backend) == 0
    assert backend.stats()["entries"] == 0


@pytest.mark.req("FR2.9-AC10")
@pytest.mark.parametrize("selector", [["--corpus-version", "X"], ["--all"]])
def test_flush_without_backend_requires_api_restart(selector, capsys):
    assert not hasattr(cache_admin, "MemoryCacheBackend")
    assert cache_admin.main(["flush", *selector]) == 2
    assert "khởi động lại API" in capsys.readouterr().err


@pytest.mark.req("FR2.9-AC1")
def test_lru_ttl_and_config():
    now = [0]
    cache = MemoryCacheBackend(2, clock=lambda: now[0])
    cache.set("a", b"a", 2)
    cache.set("b", b"b", 4)
    assert cache.get("a") == b"a"
    cache.set("c", b"c", 4)
    assert cache.get("b") is None
    now[0] = 2
    assert cache.get("a") is None
    assert cache.get("c") == b"c"
    assert load_cache_config() == CacheConfig()
    for bad in ({"unknown": 1}, {"prompt": {"unknown": 1}}):
        with pytest.raises(ValidationError):
            CacheConfig.model_validate(bad)


@pytest.mark.req("FR2.9-AC6")
@pytest.mark.parametrize("switch", ["on", "config"])
def test_official_rejects_cache_before_input(monkeypatch, capsys, switch):
    if switch == "on":
        monkeypatch.setenv("LEGAL_RAG_CACHE", "on")
    else:
        monkeypatch.delenv("LEGAL_RAG_CACHE", raising=False)
        monkeypatch.setenv("LEGAL_RAG_CACHE_CONFIG", "configs/cache.yaml")
    assert batch(["--input", "unread", "--prepare-only"], official=True) == 2
    assert "answer_cache_enabled" in capsys.readouterr().err


@pytest.mark.req("FR2.9-AC6")
def test_official_manifest_records_and_validates_each_layer(monkeypatch):
    from model_gateway import run_metadata

    monkeypatch.setenv("LEGAL_RAG_CACHE", "off")
    monkeypatch.setattr(run_metadata, "collect_git_state", lambda root: dict(
        git_branch="test", git_sha="a" * 40, working_tree_clean=True))
    fixture = Path(__file__).parents[1] / "fixtures/cache/contrast_pairs_v1.jsonl"
    manifest = run_metadata.build_model_run_manifest(
        benchmark_path=fixture, corpus_path=fixture, dataset_ids=["fixture"],
        retrieval_config_path="retrieval/config.yaml", rerank_config_path="reranking/config.yaml",
        threshold_config_path="reranking/confidence.yaml", prompt_version="test", model_digest="test",
        ollama_version="test", hardware=dict(os="test", cpu="test", gpu="test", vram="test"), official=True,
    )
    runtime = manifest["runtime"]
    for flag in ("answer_cache_enabled", "retrieval_cache_enabled", "prompt_cache_enabled"):
        assert runtime[flag] is False
        runtime[flag] = True
        assert any(flag in error for error in run_metadata.validate_run_manifest(manifest, official=True))
        runtime[flag] = False


@pytest.mark.req("FR2.9-AC6")
def test_official_ignores_api_cache_config_without_run_override(monkeypatch):
    from caching.backend import check_official_cache

    monkeypatch.delenv("LEGAL_RAG_CACHE", raising=False)
    monkeypatch.delenv("LEGAL_RAG_CACHE_CONFIG", raising=False)
    assert load_cache_config().answer.enabled  # the API default stays on
    check_official_cache()  # the batch never builds caches, so the official run is not refused
