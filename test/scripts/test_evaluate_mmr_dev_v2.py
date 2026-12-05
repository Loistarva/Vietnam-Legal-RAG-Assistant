import hashlib
import json
from pathlib import Path

import pytest

from scripts import evaluate_mmr_dev_v2 as evaluator
from scripts.run_corpus_v3_dev_regression import _build_dump_rows


def _write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _hit(rank, parent, score):
    return {
        "chunk_id": f"c{rank}", "chunk_text": f"word{rank}", "reranker_score": score,
        "metadata": {"parent_id": parent, "doc_key": "law", "article_number": str(rank)},
    }


@pytest.fixture
def inputs(tmp_path):
    (tmp_path / "corpus_final_manifest.csv").write_text("doc_key,structure\nlaw,ok\n", encoding="utf-8")
    conf = tmp_path / "confidence.yaml"
    conf.write_text(
        "confidence:\n  enabled: true\n  min_top1_score: 0.6\n  min_evidence_score: 0.5\n"
        "  threshold_config_version: synthetic\nmmr:\n  same_parent_weight: 0.8\n", encoding="utf-8",
    )
    rerank = tmp_path / "rerank.yaml"
    rerank.write_text("reranker:\n  rerank_output_k: 6\n  max_evidence: 5\n", encoding="utf-8")

    def envelope(number, group, hits):
        return {"query_id": f"V2_DEV_{number}", "domain_group": group, "as_of_date": "2026-12-01",
                "rows": _build_dump_rows(hits)}

    records = [
        envelope(3, "G2", [_hit(1, "p1", 0.55)]),
        envelope(2, "G2", [_hit(i, f"p{i}", 0.95 if i == 1 else 0.4) for i in range(1, 8)]),
        envelope(1, "G1", [_hit(i, parent, 1 - i / 100) for i, parent in enumerate(
            ("p1", "p2", "p3", "p4", "p1", "p6"), start=1)]),
    ]
    gold = [{"id": record["query_id"], "gold_citations": [{"doc_key": "law", "article": article}]}
            for record, article in zip(records, ["1", "1", "5"], strict=True)]
    dump = tmp_path / "dev_dump.jsonl"
    dev_pos = tmp_path / "dev_positive.jsonl"
    _write_jsonl(dump, records)
    _write_jsonl(dev_pos, gold)
    return dict(dump=dump, dev_pos=dev_pos, staging_dir=tmp_path, confidence_config=conf, rerank_config=rerank)


@pytest.mark.req("FR3.2")
@pytest.mark.req("FR2.8")
def test_grid_and_reports(inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(evaluator, "_git_commit", lambda: "abc123")
    json_path = tmp_path / "reports" / "selection.json"
    md_path = json_path.with_suffix(".md")
    args = [part for key, path in inputs.items() for part in ("--" + key.replace("_", "-"), str(path))]
    assert evaluator.main([*args, "--lambdas", "1.0,0.5", "--output-json", str(json_path),
                           "--output-md", str(md_path)]) == 0
    report = json.loads(json_path.read_text(encoding="utf-8"))
    ids = ["V2_DEV_1", "V2_DEV_2", "V2_DEV_3"]
    assert report["query_ids"] == ids
    assert report["query_ids_sha256"] == hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode()).hexdigest()
    assert report["dump_sha256"] == hashlib.sha256(inputs["dump"].read_text(encoding="utf-8").encode()).hexdigest()
    assert report["query_count"] == 3
    assert report["git_commit"] == "abc123"
    assert report["threshold_config_version"] == "synthetic"
    assert (report["rerank_output_k"], report["max_evidence"]) == (6, 5)
    baseline, diverse = report["grid"]
    assert baseline["changed_query_ids"] == []
    assert baseline["cit_recall@5"] == pytest.approx(2 / 3)
    assert baseline["avg_distinct_parents"] == pytest.approx(5 / 3)
    assert baseline["by_domain_group"] == {"G1": 1, "G2": 0.5}
    assert diverse["changed_query_ids"] == ["V2_DEV_1"]
    assert diverse["cit_recall@5"] == pytest.approx(1 / 3)
    assert diverse["avg_distinct_parents"] == 2
    assert diverse["by_domain_group"] == {"G1": 0, "G2": 0.5}
    for row in report["grid"]:
        assert row["doc_recall@5"] == pytest.approx(2 / 3)
        assert row["abstained_queries"] == 1
        assert row["dropped_before_mmr_total"] == 6
    assert report["selection"]["recommend_enable"] is False
    assert report["selection"]["selected_lambda"] is None
    md = md_path.read_text(encoding="utf-8")
    assert "mmr.enabled=false" in md and "Nhóm lĩnh vực" in md and "G2" in md
    assert report["dump_sha256"] in md and report["query_ids_sha256"] in md


@pytest.mark.req("FR3.2")
def test_largest_qualifying_lambda_wins(inputs, monkeypatch):
    monkeypatch.setattr(evaluator, "_git_commit", lambda: "abc123")
    gold = [{"id": f"V2_DEV_{i}", "gold_citations": [{"doc_key": "law", "article": "1"}]} for i in (1, 2, 3)]
    _write_jsonl(inputs["dev_pos"], gold)
    report = evaluator.run_evaluation(**inputs, lambdas=[1.0, 0.5, 0.9])
    assert report["selection"]["recommend_enable"] is True
    assert report["selection"]["selected_lambda"] == 0.9
    assert "mmr.enabled=true" in evaluator.render_markdown(report)


@pytest.mark.req("FR3.2")
@pytest.mark.parametrize(("source", "field"), [("dump", "query_id"), ("dev_pos", "id")])
def test_refuses_non_dev_ids(inputs, source, field):
    _write_jsonl(inputs[source], [{field: "V2_TEST_1"}])
    with pytest.raises(ValueError, match="V2_DEV_"):
        evaluator.run_evaluation(**inputs)


@pytest.mark.req("FR3.2")
@pytest.mark.parametrize("path", ["archive/TEST_Positive/renamed.jsonl", "test_negative.jsonl"])
def test_refuses_split_paths_before_reading(path):
    with pytest.raises(ValueError, match="Test"):
        evaluator.run_evaluation(dump=Path(path))
