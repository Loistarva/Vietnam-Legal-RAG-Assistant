"""Unit tests for deterministic metadata filter extraction (FR2.2)."""
from __future__ import annotations

import json
import shutil
import unicodedata
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent.router.metadata_extraction import (
    DEFAULT_CONFIG,
    MetadataExtractionConfig,
    MetadataFilterExtractor,
    load_metadata_extraction_config,
)
from embedding.vector_store import chunk_file_sha256
from evaluation.document_aliases import build_alias_map
from retrieval.metadata_filters import normalize_metadata_filters
from retrieval.temporal import extract_question_as_of_date
from schemas.models import MAX_METADATA_FILTER_IDS, MetadataFilters

ROOT = Path(__file__).resolve().parents[2]
V1_METADATA_CONFIG = ROOT / "test/fixtures/metadata_extraction_v1.yaml"
REGISTRY_PATH = ROOT / "data" / "reference" / "document_versions.json"
CORPUS_PATH = ROOT / "data" / "chunking_output" / "chunks.jsonl"


@pytest.fixture(scope="module")
def extractor() -> MetadataFilterExtractor:
    return MetadataFilterExtractor(load_metadata_extraction_config(V1_METADATA_CONFIG))


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


@pytest.mark.req("FR2.2-AC1")
@pytest.mark.parametrize("key", ["registry_path", "alias_map_path", "corpus_path"])
def test_config_requires_data_paths(key):
    values = load_metadata_extraction_config().model_dump()
    del values[key]
    with pytest.raises(ValidationError, match=key):
        MetadataExtractionConfig.model_validate(values)


@pytest.mark.req("FR2.2-AC1")
def test_extractor_reads_configured_data_paths(tmp_path):
    config = load_metadata_extraction_config(V1_METADATA_CONFIG)
    paths = {}
    for key in ("registry_path", "alias_map_path", "corpus_path"):
        source = ROOT / getattr(config, key)
        paths[key] = str(shutil.copyfile(source, tmp_path / source.name))
    corpus = Path(paths["corpus_path"])
    with corpus.open("ab") as stream:
        stream.write(b"\n")

    extractor = MetadataFilterExtractor(config.model_copy(update=paths))
    result = extractor.extract("Điều 8 Luật Hôn nhân và gia đình 2014 quy định gì?")
    assert result.metadata_filters.article_ids == ["l_52_2014_qh13_art_8"]
    assert result.trace["corpus_sha256"] == chunk_file_sha256(corpus)


@pytest.mark.req("FR2.2-AC1")
@pytest.mark.parametrize("key", ["registry_path", "alias_map_path", "corpus_path"])
def test_missing_configured_file_raises(key, tmp_path):
    missing = tmp_path / "missing"
    config = load_metadata_extraction_config().model_copy(update={key: str(missing)})
    with pytest.raises(FileNotFoundError) as exc:
        MetadataFilterExtractor(config)
    assert Path(exc.value.filename) == missing


@pytest.mark.req("FR2.2-AC5")
@pytest.mark.req("FR2.2-AC12")
def test_config_defaults_and_catalog_keyword_targets():
    config = load_metadata_extraction_config(V1_METADATA_CONFIG)
    assert config.enabled is True
    assert config.extraction_version == "metadata_extraction_v1"
    assert config.max_ids_per_field == MAX_METADATA_FILTER_IDS
    assert config.fallback_on_empty is True

    catalog = json.loads(REGISTRY_PATH.read_text(encoding="utf-8-sig"))
    catalog_types = {doc["document_type"] for doc in catalog}
    catalog_bodies = [_fold(doc["issuing_body"]) for doc in catalog]

    for keyword, target_type in config.document_type_keywords.items():
        assert target_type in catalog_types, f"{keyword!r} -> {target_type!r} not in catalog"
    for keyword, target_body in config.issuing_body_keywords.items():
        folded = _fold(target_body)
        assert any(folded in body for body in catalog_bodies), f"{keyword!r} -> {target_body!r} not in catalog"


@pytest.mark.req("FR8.9")
@pytest.mark.req("FR2.2-AC13")
def test_active_config_uses_corpus_v3_with_rule_2_off():
    config = load_metadata_extraction_config(DEFAULT_CONFIG)
    assert config.registry_path == "data/chunking_output_v3/release_20261207/document_versions_v3.json"
    assert config.alias_map_path == "data/reference/document_aliases_v3.json"
    assert config.corpus_path == "data/chunking_output_v3/release_20261207/chunks_v3.jsonl"
    assert config.extraction_version == "metadata_extraction_v2"
    assert config.ambiguous_document_filter is False
    assert config.enabled is True
    assert config.max_ids_per_field == MAX_METADATA_FILTER_IDS
    assert config.fallback_on_empty is True


@pytest.mark.req("FR2.2-AC1")
def test_extracts_resolved_document_article_and_clause(extractor):
    result = extractor.extract("Theo Điều 8 Luật Hôn nhân và gia đình 2014, nữ bao nhiêu tuổi được kết hôn?")
    assert result.metadata_filters is not None
    assert result.metadata_filters.model_dump(exclude_none=True) == {
        "document_ids": ["l_52_2014_qh13"],
        "article_ids": ["l_52_2014_qh13_art_8"],
    }
    assert result.trace["version"] == "metadata_extraction_v1"
    assert result.trace["rules"] == [1]
    assert result.trace["skipped"] is None
    assert result.trace["document_mentions"] == 1
    assert result.trace["corpus_sha256"] == chunk_file_sha256(CORPUS_PATH)

    clause_result = extractor.extract("Khoản 1 Điều 8 Luật Hôn nhân và gia đình 2014 quy định gì?")
    assert clause_result.metadata_filters is not None
    assert clause_result.metadata_filters.model_dump(exclude_none=True) == {
        "document_ids": ["l_52_2014_qh13"],
        "article_ids": ["l_52_2014_qh13_art_8"],
        "clause_ids": ["l_52_2014_qh13_art_8_clause_1"],
    }

    repeated = extractor.extract("Luật Hôn nhân và gia đình 2014 (Luật số 52/2014/QH13) quy định thế nào?")
    assert repeated.metadata_filters is not None
    assert repeated.metadata_filters.model_dump(exclude_none=True) == {"document_ids": ["l_52_2014_qh13"]}
    assert repeated.trace["rules"] == [1]


@pytest.mark.req("FR2.2-AC2")
def test_ambiguous_family_law_extracts_all_versions_without_article_filter(extractor):
    result = extractor.extract("Luật hôn nhân và gia đình quy định tuổi kết hôn thế nào?")
    assert result.metadata_filters is not None
    assert result.metadata_filters.document_ids == ["l_21_lct_hdnn7", "l_22_2000_qh10", "l_52_2014_qh13"]
    assert result.metadata_filters.article_ids is None
    assert result.metadata_filters.clause_ids is None
    assert result.trace["rules"] == [2]
    assert result.trace["skipped"] is None

    with_article = extractor.extract("Điều 8 Luật hôn nhân và gia đình quy định gì?")
    assert with_article.metadata_filters is not None
    assert with_article.metadata_filters.document_ids == ["l_21_lct_hdnn7", "l_22_2000_qh10", "l_52_2014_qh13"]
    assert with_article.metadata_filters.article_ids is None


@pytest.mark.req("FR2.2-AC3")
def test_multiple_documents_skips_document_filter(extractor):
    result = extractor.extract("So sánh Luật Hôn nhân và gia đình 2014 và Nghị định 123/2015 về đăng ký kết hôn?")
    assert result.metadata_filters is None
    assert result.trace["rules"] == [3]
    assert result.trace["skipped"] == "multiple_documents"
    assert result.trace["document_mentions"] == 2


@pytest.mark.req("FR2.2-AC5")
def test_catalog_rule_matches_type_issuing_body_and_issue_year(extractor):
    catalog = json.loads(REGISTRY_PATH.read_text(encoding="utf-8-sig"))
    expected = sorted(
        doc["document_id"]
        for doc in catalog
        if doc["document_type"] == "Nghị định"
        and "chính phủ" in _fold(doc["issuing_body"])
        and doc["issue_date"].startswith("2015")
    )
    assert expected == ["nd_10_2015_nd_cp", "nd_123_2015_nd_cp"]

    result = extractor.extract("Nghị định của Chính phủ năm 2015 về hộ tịch quy định gì?")
    assert result.metadata_filters is not None
    assert result.metadata_filters.model_dump(exclude_none=True) == {"document_ids": expected}
    assert result.trace["rules"] == [4]
    assert result.trace["skipped"] is None

    no_match = extractor.extract("Nghị quyết của Bộ Y tế năm 1990 quy định gì?")
    assert no_match.metadata_filters is None
    assert no_match.trace["rules"] == [4]
    assert no_match.trace["skipped"] == "no_catalog_match"


@pytest.mark.req("FR2.2-AC6")
def test_temporal_year_and_generic_law_words_do_not_create_issue_year_filter(extractor):
    query = "Năm 2010 kết hôn thì áp dụng luật nào?"
    assert extract_question_as_of_date(query) == "2010-12-31"

    result = extractor.extract(query)
    assert result.metadata_filters is None
    assert result.trace["rules"] == [5]
    assert result.trace["skipped"] is None

    generic = extractor.extract("Theo quy định pháp luật hiện hành, độ tuổi kết hôn là bao nhiêu?")
    assert generic.metadata_filters is None
    assert generic.trace["rules"] == [5]

    article_only = extractor.extract("Điều 8 quy định gì về điều kiện kết hôn?")
    assert article_only.metadata_filters is None


@pytest.mark.req("FR2.2-AC7")
def test_missing_article_in_corpus_keeps_document_filter_and_marks_skipped(extractor):
    result = extractor.extract("Điều 999 Luật Hôn nhân và gia đình 2014 quy định gì?")
    assert result.metadata_filters is not None
    assert result.metadata_filters.model_dump(exclude_none=True) == {"document_ids": ["l_52_2014_qh13"]}
    assert result.trace["rules"] == [1]
    assert result.trace["skipped"] == "article_not_in_corpus"


@pytest.mark.req("FR2.2-AC9")
def test_metadata_filters_validation_rejects_conflicts_and_oversized_lists():
    with pytest.raises(ValidationError, match="document_id"):
        MetadataFilters(document_id="x", document_ids=["y"])

    with pytest.raises(ValidationError, match="document_ids"):
        MetadataFilters(document_ids=[f"doc_{i}" for i in range(MAX_METADATA_FILTER_IDS + 1)])

    with pytest.raises(ValidationError, match="article_ids"):
        MetadataFilters(article_ids=[])

    with pytest.raises(ValidationError, match="clause_ids"):
        MetadataFilters(clause_ids=["c1", "c1"])

    with pytest.raises(ValueError, match="document_ids"):
        normalize_metadata_filters({"document_id": "x", "document_ids": ["y"]})

    with pytest.raises(ValueError, match="document_ids"):
        normalize_metadata_filters({"document_ids": [f"doc_{i}" for i in range(MAX_METADATA_FILTER_IDS + 1)]})


@pytest.mark.req("FR2.2-AC12")
def test_longest_match_first_and_filter_too_broad_on_large_catalog(extractor, tmp_path):
    ttlt = extractor.extract("Thông tư liên tịch của Bộ Tư pháp hướng dẫn giải quyết ly hôn thế nào?")
    assert ttlt.metadata_filters is not None
    assert ttlt.metadata_filters.document_ids == ["ttlt_01_2016_ttlt_tandtc"]
    assert ttlt.trace["rules"] == [4]

    hdtp = extractor.extract("Nghị quyết của Hội đồng Thẩm phán Tòa án nhân dân tối cao năm 2024 hướng dẫn gì?")
    assert hdtp.metadata_filters is not None
    assert hdtp.metadata_filters.document_ids == ["nq_01_2024_nq_hdtp"]
    assert hdtp.trace["rules"] == [4]

    # Fixture catalog with 40 decrees from the Government (> max_ids_per_field=30).
    registry = [
        {
            "document_id": f"nd_{i:02d}_2020_nd_cp",
            "document_number": f"{i:02d}/2020/NĐ-CP",
            "file_code": f"ND{i:02d}",
            "title": f"Nghị định mẫu số {i:02d}",
            "document_type": "Nghị định",
            "issuing_body": "Chính phủ",
            "issue_date": "2020-01-15",
            "effective_date": "2020-03-01",
            "expiry_date": "",
            "validity_status": "Còn hiệu lực",
            "provision_status": "document_level_only",
        }
        for i in range(1, 41)
    ]
    registry_file = tmp_path / "document_versions.json"
    registry_file.write_text(json.dumps(registry, ensure_ascii=False), encoding="utf-8")
    alias_file = tmp_path / "document_aliases.json"
    alias_file.write_text(json.dumps(build_alias_map(registry), ensure_ascii=False), encoding="utf-8")
    corpus_file = tmp_path / "chunks.jsonl"
    corpus_file.write_text(
        json.dumps({
            "chunk_id": "nd_01_2020_nd_cp_art_1_clause_1_chunk_1",
            "document_id": "nd_01_2020_nd_cp",
            "article_id": "nd_01_2020_nd_cp_art_1",
            "article_number": "1",
            "clause_id": "nd_01_2020_nd_cp_art_1_clause_1",
            "clause_ref": "Khoản 1",
        }) + "\n",
        encoding="utf-8",
    )
    config = MetadataExtractionConfig(
        enabled=True,
        registry_path=extractor.config.registry_path,
        alias_map_path=extractor.config.alias_map_path,
        corpus_path=extractor.config.corpus_path,
        extraction_version="metadata_extraction_v1",
        max_ids_per_field=30,
        fallback_on_empty=True,
        document_type_keywords={"nghị định": "Nghị định", "thông tư liên tịch": "Thông tư liên tịch", "thông tư": "Thông tư"},
        issuing_body_keywords={"chính phủ": "Chính phủ"},
    )
    large_extractor = MetadataFilterExtractor(
        config, registry_path=registry_file, alias_map_path=alias_file, corpus_path=corpus_file,
    )
    broad = large_extractor.extract("Nghị định của Chính phủ quy định gì?")
    assert broad.metadata_filters is None
    assert broad.trace["rules"] == [4]
    assert broad.trace["skipped"] == "filter_too_broad"
