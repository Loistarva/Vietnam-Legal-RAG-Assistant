import pytest

from scripts import analyze_test_v2_retrieval_errors as analysis

pytestmark = pytest.mark.req("FR9.1")

MANIFEST = {"law": {"structure": "ok"}, "decree": {"structure": "ok"}, "treaty": {"structure": "ok"}}
DOCUMENTS = {
    "law": {"document_type": "Luật", "document_number": "52/2014/QH13"},
    "decree": {"document_type": "Nghị định", "document_number": "123/2015/NĐ-CP"},
    "treaty": {"document_type": "Công ước", "document_number": ""},
}


def _hit(chunk_id, doc_key, article):
    return {"chunk_id": chunk_id, "doc_key": doc_key, "article_number": article,
            "metadata": {"doc_key": doc_key, "article_number": article}}


def _result(query_id, chunk_ids, status="SUCCESS", **extra):
    return {
        "query_id": query_id, "status": status,
        "rag_record": {"retrieval_trace": {
            "candidates": [{"chunk_id": chunk_id, "rank": rank} for rank, chunk_id in enumerate(chunk_ids, start=1)],
        }},
        **extra,
    }


TOP10 = [_hit(f"c{i}", "law", str(i)) for i in range(1, 6)] + [
    _hit("c6", "decree", "3"), _hit("c7", "law", "9"), _hit("c8", "law", "9"),
    _hit("c9", "law", "10"), _hit("c10", "law", "11"),
]


@pytest.mark.parametrize(
    ("citation", "expected"),
    [
        ({"doc_key": "law", "article": "2"}, None),
        ({"doc_key": "law", "article": "9"}, "article_rank_6_10"),
        ({"doc_key": "law", "article": "40"}, "same_doc_other_article"),
        ({"doc_key": "decree", "article": "7"}, "doc_rank_6_10_only"),
        ({"doc_key": "treaty", "article": "1"}, "doc_absent_top10"),
    ],
)
def test_classify_miss_orders_the_reasons(citation, expected):
    assert analysis.classify_miss(citation, TOP10, MANIFEST) == expected


def test_document_type_groups_treaties():
    assert analysis.document_type("treaty", DOCUMENTS) == "Điều ước quốc tế"
    assert analysis.document_type("law", DOCUMENTS) == "Luật"
    assert analysis.document_type("missing", DOCUMENTS) == "unknown"


def test_analyze_test_counts_misses_types_and_unreached_questions():
    chunks = {hit["chunk_id"]: hit for hit in TOP10}
    gold = {
        "Q1": {"domain_group": "G1", "question": "Theo luật 52/2014/QH13 thì sao?", "gold_citations": [
            {"doc_key": "law", "article": "1"}, {"doc_key": "decree", "article": "7"}]},
        "Q2": {"domain_group": "G2", "question": "Câu hỏi khác", "gold_citations": [{"doc_key": "treaty", "article": "1"}]},
        "Q3": {"domain_group": "G1", "question": "Bị chặn", "gold_citations": [{"doc_key": "law", "article": "1"}]},
    }
    results = [
        _result("Q1", [f"c{i}" for i in range(1, 11)]),
        _result("Q2", ["c1", "c1", "c2"]),
        _result("Q3", [], status="ABSTAIN", route="LEGAL_OUT_OF_SCOPE", refusal_source="router",
                response={"abstention_reason": "LEGAL_OUT_OF_SCOPE_MATCH", "error_code": "ROUTE_POLICY"}),
        _result("NEG", ["c1"]),
    ]
    out = analysis.analyze_test(results, gold, chunks, DOCUMENTS, MANIFEST)

    assert out["questions_with_retrieval"] == 2
    assert out["gold_citations"] == 3
    assert out["missed_at_5"]["citations"] == 2
    assert out["missed_at_5"]["questions"] == 2
    assert out["missed_at_5"]["by_category"] == {
        "article_rank_6_10": 0, "same_doc_other_article": 0, "doc_rank_6_10_only": 1, "doc_absent_top10": 1}
    assert out["missed_at_5"]["by_domain_group"]["G2"]["doc_absent_top10"] == 1
    assert out["recall_by_gold_document_type"]["Luật"] == {"gold_citations": 1, "recall@5": 1.0, "recall@10": 1.0}
    assert out["recall_by_gold_document_type"]["Nghị định"]["recall@5"] == 0.0
    assert out["top5_distinct_articles"] == {"mean": 3.5, "questions_with_at_most_2": 1}
    assert out["gold_document_number_in_question"] == {"citations": 1, "found@5": 1}
    assert out["not_reached_retrieval"] == [{
        "query_id": "Q3", "domain_group": "G1", "status": "ABSTAIN", "route": "LEGAL_OUT_OF_SCOPE",
        "refusal_source": "router", "abstention_reason": "LEGAL_OUT_OF_SCOPE_MATCH", "error_code": "ROUTE_POLICY"}]
    assert out["misses"][0]["top5"] == ["law:1", "law:2", "law:3", "law:4", "law:5"]


def test_collapse_articles_keeps_first_row_per_article():
    rows = [_hit("a", "law", "9"), _hit("b", "law", "9"), _hit("c", "decree", "9"), _hit("d", "law", "9")]
    assert [row["chunk_id"] for row in analysis.collapse_articles(rows)] == ["a", "c"]


def test_simulate_dev_collapse_counts_questions_up_and_down():
    rows = [dict(_hit(f"r{i}", "law", "1"), rank=i) for i in range(1, 6)] + [dict(_hit("r6", "law", "2"), rank=6)]
    envelopes = [{"query_id": "D1", "rows": rows}, {"query_id": "D2", "rows": []}, {"query_id": "X", "rows": rows}]
    gold = {"D1": {"gold_citations": [{"doc_key": "law", "article": "2"}]},
            "D2": {"gold_citations": [{"doc_key": "law", "article": "1"}]}}
    out = analysis.simulate_dev_collapse(envelopes, gold, MANIFEST)
    assert out["num_questions"] == 1
    assert out["baseline"] == {"cit_recall@5": 0.0, "cit_recall@10": 1.0}
    assert out["article_collapsed"] == {"cit_recall@5": 1.0}
    assert (out["questions_up"], out["questions_down"]) == (1, 0)


def test_simulate_dev_collapse_rejects_empty_input():
    with pytest.raises(ValueError):
        analysis.simulate_dev_collapse([], {}, MANIFEST)
