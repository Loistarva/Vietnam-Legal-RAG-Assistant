"""FR2.2 extraction on the Corpus v3 catalog: rule 2 switch and text versions (FR2.2-AC13, FR2.2-AC14).

chunks_v3.jsonl is not in git (D4), so the article catalog is a small fixture with the real ids.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent.router.metadata_extraction import (
    MetadataExtractionConfig,
    MetadataFilterExtractor,
    load_metadata_extraction_config,
)
from evaluation.document_aliases import VERSION_V2, build_alias_map

ROOT = Path(__file__).resolve().parents[2]
V1_METADATA_CONFIG = ROOT / "test/fixtures/metadata_extraction_v1.yaml"
REGISTRY_V3 = ROOT / "data/chunking_output_v3/release_20261207/document_versions_v3.json"
ALIASES_V3 = ROOT / "data/reference/document_aliases_v3.json"


def _chunk(document_id: str, article: str, clause: str) -> dict:
    article_id = f"{document_id}_art_{article}"
    return {"chunk_id": f"{article_id}_clause_{clause}_chunk_1", "document_id": document_id,
            "article_id": article_id, "article_number": article,
            "clause_id": f"{article_id}_clause_{clause}", "clause_ref": f"Khoản {clause}"}


@pytest.fixture(scope="module")
def corpus(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("corpus_v3") / "chunks.jsonl"
    chunks = [_chunk("l_52_2014_qh13", "8", "1"), _chunk("121vbhnvpqh", "8", "1"), _chunk("l_22_2000_qh10", "9", "1")]
    path.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks), encoding="utf-8")
    return path


def _extractor(corpus: Path, *, ambiguous: bool, registry: Path = REGISTRY_V3,
               aliases: Path = ALIASES_V3) -> MetadataFilterExtractor:
    config = load_metadata_extraction_config().model_copy(update={"ambiguous_document_filter": ambiguous})
    return MetadataFilterExtractor(config, registry_path=registry, alias_map_path=aliases, corpus_path=corpus)


@pytest.fixture(scope="module")
def v3(corpus) -> MetadataFilterExtractor:
    return _extractor(corpus, ambiguous=False)


@pytest.mark.req("FR2.2-AC13")
def test_ambiguous_name_creates_no_document_filter_when_rule_2_is_off(v3):
    result = v3.extract("Luật hôn nhân và gia đình quy định tuổi kết hôn thế nào?")
    assert result.metadata_filters is None
    assert result.trace["rules"] == [2] and result.trace["skipped"] == "ambiguous_document"


@pytest.mark.req("FR2.2-AC13")
def test_rule_2_switch_defaults_on_and_is_strict():
    config = load_metadata_extraction_config(V1_METADATA_CONFIG)
    assert config.ambiguous_document_filter is True
    values = config.model_dump(exclude={"ambiguous_document_filter"})
    assert MetadataExtractionConfig.model_validate(values).ambiguous_document_filter is True
    values["ambiguous_document_filter"] = "no"
    with pytest.raises(ValidationError, match="ambiguous_document_filter"):
        MetadataExtractionConfig.model_validate(values)


@pytest.mark.req("FR2.2-AC2")
@pytest.mark.req("FR2.2-AC14")
def test_rule_2_on_adds_the_consolidated_text_to_the_named_versions(corpus):
    result = _extractor(corpus, ambiguous=True).extract("Luật hôn nhân và gia đình quy định tuổi kết hôn thế nào?")
    ids = result.metadata_filters.document_ids
    assert {"l_52_2014_qh13", "l_22_2000_qh10", "121vbhnvpqh"} <= set(ids)
    assert result.metadata_filters.article_ids is None
    assert result.trace["text_versions_added"] >= 1


@pytest.mark.req("FR2.2-AC14")
def test_named_law_adds_its_consolidated_text_and_the_same_article(v3):
    result = v3.extract("Theo Khoản 1 Điều 8 Luật Hôn nhân và gia đình 2014, nữ bao nhiêu tuổi được kết hôn?")
    filters = result.metadata_filters
    assert filters.document_ids == ["121vbhnvpqh", "l_52_2014_qh13"]
    assert filters.article_ids == ["121vbhnvpqh_art_8", "l_52_2014_qh13_art_8"]
    assert filters.clause_ids == ["121vbhnvpqh_art_8_clause_1", "l_52_2014_qh13_art_8_clause_1"]
    assert result.trace["rules"] == [1] and result.trace["text_versions_added"] == 1


@pytest.mark.req("FR2.2-AC14")
def test_article_in_one_text_version_only_still_filters(v3):
    result = v3.extract("Điều 9 Luật Hôn nhân và gia đình 2000 quy định gì?")
    assert result.metadata_filters.document_ids == ["l_22_2000_qh10"]
    assert result.metadata_filters.article_ids == ["l_22_2000_qh10_art_9"]
    assert result.trace["text_versions_added"] == 0
    missing = v3.extract("Điều 999 Luật Hôn nhân và gia đình 2014")
    assert missing.metadata_filters.article_ids is None
    assert missing.trace["skipped"] == "article_not_in_corpus"


@pytest.mark.req("FR2.2-AC14")
def test_text_versions_follow_the_whole_chain(v3):
    registry = {doc["document_id"]: doc for doc in json.loads(REGISTRY_V3.read_text(encoding="utf-8-sig"))}
    number = registry["169qdbtp"]["document_number"]
    result = v3.extract(f"Quyết định {number} công bố thủ tục gì?")
    assert result.metadata_filters.document_ids == ["169qdbtp", "1848qdbtp", "2687qdbtp", "71qdbtp"]
    assert result.trace["text_versions_added"] == 3


@pytest.mark.req("FR2.2-AC14")
def test_successor_outside_the_catalog_fails_at_startup(corpus, tmp_path):
    registry = json.loads(REGISTRY_V3.read_text(encoding="utf-8-sig"))
    next(doc for doc in registry if doc["document_id"] == "l_52_2014_qh13")["superseded_text_by"] = "missing_doc"
    registry_path, alias_path = tmp_path / "registry.json", tmp_path / "aliases.json"
    registry_path.write_text(json.dumps(registry, ensure_ascii=False), encoding="utf-8")
    alias_path.write_text(json.dumps(build_alias_map(registry, VERSION_V2), ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="missing_doc"):
        _extractor(corpus, ambiguous=False, registry=registry_path, aliases=alias_path)


@pytest.mark.req("FR2.2-AC14")
def test_v1_catalog_has_no_text_versions():
    result = MetadataFilterExtractor(load_metadata_extraction_config(V1_METADATA_CONFIG)).extract(
        "Điều 8 Luật Hôn nhân và gia đình 2014 quy định gì?")
    assert result.metadata_filters.document_ids == ["l_52_2014_qh13"]
    assert result.trace["text_versions_added"] == 0
