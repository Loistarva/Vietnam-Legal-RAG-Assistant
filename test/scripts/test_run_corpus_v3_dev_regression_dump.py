from copy import deepcopy

import pytest

from reranking.mmr import MMRConfig, similarity
from scripts.evaluate_mmr_dev_v2 import _mmr_row
from scripts.run_corpus_v3_dev_regression import _build_dump_rows, _eval_ranking


@pytest.mark.req("FR2.8")
@pytest.mark.req("FR3.2")
def test_dump_preserves_matching_and_lexical_similarity():
    meta = {
        "doc_key": "law", "article_number": "5", "quoted_articles": ["23"],
        "parent_id": "p", "article_id": "a", "clause_id": "c",
        "chunk_text": "long", "text": "long", "content": "long", "parent_text": "long",
        "embedding": [0.3], "embeddings": [0.7],
    }
    first = {
        **meta, "doc_key": "preferred", "article_number": "6", "parent_id": "primary",
        "chunk_id": "r1", "rank": 15, "reranker_score": 0.9, "metadata": meta,
        "chunk_text": "QUYỀN quyền chung 12",
    }
    second = {"chunk_id": "r2", "rank": 38, "reranker_score": 0.8, "metadata": meta, "text": "quyền riêng 2"}
    hits = [first, second]
    originals = deepcopy(hits)
    rows = _build_dump_rows(hits)
    assert hits == originals
    assert [row["rank"] for row in rows] == [1, 2]
    assert rows[0]["chunk_id"] == "r1"
    assert rows[0]["parent_id"] == "primary"
    assert rows[1]["parent_id"] == "p"
    assert rows[1]["article_id"] == "a"
    assert rows[1]["clause_id"] == "c"
    assert rows[1]["reranker_score"] == 0.8
    for row in rows:
        for obj in (row, row["metadata"]):
            assert {"chunk_text", "text", "parent_text", "content", "embedding", "embeddings"}.isdisjoint(obj)
    manifest = {key: {"structure": "ok"} for key in ("preferred", "law")}
    gold = [{"doc_key": "preferred", "article": "6"}, {"doc_key": "law", "article": "23"}]
    assert _eval_ranking(rows, gold, manifest) == _eval_ranking(hits, gold, manifest)

    # Compare exact word overlap with structural weights zeroed out.
    config = MMRConfig(same_parent_weight=0, same_article_weight=0)
    original_similarity = similarity(first, {**second, "chunk_text": second["text"]}, config)
    assert similarity(*map(_mmr_row, rows), config) == original_similarity == pytest.approx(1 / 3)
    assert len(_build_dump_rows(hits * 6)) == 10
    assert _build_dump_rows([]) == []


@pytest.mark.req("FR3.2")
def test_dump_preserves_empty_token_sets_and_refuses_missing_source_text():
    hit = {"chunk_id": "c", "reranker_score": 1.0, "chunk_text": "1. 23!"}
    row, = _build_dump_rows([hit])
    assert row["mmr_token_ids"] == []
    replay = _mmr_row(row)
    assert similarity(replay, replay, MMRConfig()) == 0
    with pytest.raises(ValueError, match="missing reranked chunk text"):
        _build_dump_rows([{**hit, "chunk_text": ""}])
