import json

import pytest

from scripts import score_test_v2_retrieval_from_log as scorer

pytestmark = pytest.mark.req("FR9.1")

MANIFEST = {"law": {"structure": "ok"}, "other": {"structure": "ok"}}


def _hit(chunk_id, doc_key, article):
    return {"chunk_id": chunk_id, "doc_key": doc_key, "article_number": article,
            "metadata": {"doc_key": doc_key, "article_number": article}}


CHUNKS = {
    "c1": _hit("c1", "other", "9"),
    "c2": _hit("c2", "law", "5"),
    "c3": _hit("c3", "law", "7"),
    "c4": _hit("c4", "other", "1"),
}


def _result(query_id, candidates, selected, status="SUCCESS", refusal_source=None):
    return {
        "query_id": query_id, "status": status, "refusal_source": refusal_source,
        "rag_record": {"retrieval_trace": {
            "candidates": [{"chunk_id": chunk_id, "rank": rank} for rank, chunk_id in candidates],
            "mmr": {"selected_chunk_ids": selected},
        }},
    }


def test_score_hits_counts_recall_rank_and_documents():
    gold = [{"doc_key": "law", "article": "5"}, {"doc_key": "law", "article": "8"}]
    scores = scorer.score_hits([CHUNKS["c1"], CHUNKS["c2"], CHUNKS["c3"]], gold, MANIFEST)
    assert scores == {"cit_recall@5": 0.5, "mrr@5": 0.5, "cit_hit@5": 1.0, "doc_recall@5": 1.0}


def test_score_hits_only_reads_top_five():
    hits = [CHUNKS["c1"]] * 5 + [CHUNKS["c2"]]
    scores = scorer.score_hits(hits, [{"doc_key": "law", "article": "5"}], MANIFEST)
    assert scores == {"cit_recall@5": 0.0, "mrr@5": 0.0, "cit_hit@5": 0.0, "doc_recall@5": 0.0}


def test_score_run_orders_candidates_by_rank_and_zeroes_router_blocks():
    gold = {
        "Q1": {"domain_group": "G1", "gold_citations": [{"doc_key": "law", "article": "5"}]},
        "Q2": {"domain_group": "G2", "gold_citations": [{"doc_key": "law", "article": "7"}]},
    }
    results = [
        # Logged out of order on purpose: rank 1 is c2.
        _result("Q1", [(2, "c1"), (1, "c2")], ["c4", "c2"]),
        _result("Q2", [], [], status="ABSTAIN", refusal_source="router"),
        _result("NEG", [(1, "c3")], ["c3"]),
    ]
    report = scorer.score_run(results, gold, CHUNKS, MANIFEST, seed=1)

    q1 = report["questions"][0]
    assert q1["rerank"]["mrr@5"] == 1.0
    assert q1["selected"]["mrr@5"] == 0.5
    assert [row["query_id"] for row in report["questions"]] == ["Q1", "Q2"]
    assert report["not_reached_retrieval"] == [{"query_id": "Q2", "status": "ABSTAIN", "refusal_source": "router"}]
    assert report["summary"]["rerank"]["all"]["cit_recall@5"] == 0.5
    assert report["summary"]["rerank"]["reached_retrieval"]["cit_recall@5"] == 1.0
    assert report["summary"]["rerank"]["reached_retrieval"]["num_questions"] == 1
    assert set(report["by_domain_group_rerank_all"]) == {"G1", "G2"}


def test_score_run_rejects_gold_without_result():
    gold = {"Q1": {"gold_citations": [{"doc_key": "law", "article": "5"}]}}
    with pytest.raises(ValueError, match="without a result row"):
        scorer.score_run([], gold, CHUNKS, MANIFEST)


def test_load_chunk_fields_fails_on_unknown_chunk(tmp_path):
    path = tmp_path / "chunks.jsonl"
    path.write_text(json.dumps({"chunk_id": "c1", "doc_key": "law", "article_number": "5", "metadata": {}}) + "\n",
                    encoding="utf-8")
    assert scorer.load_chunk_fields(path, {"c1"})["c1"]["doc_key"] == "law"
    with pytest.raises(ValueError, match="not in"):
        scorer.load_chunk_fields(path, {"c1", "c9"})
