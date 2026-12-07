"""Dev v2 confidence sweep (SRS 2.4.0 D-22): losses per threshold, Dev-only inputs."""
from __future__ import annotations

import json

import pytest

from scripts import calibrate_confidence_dev_v2 as cli


def _pos(qid, score, hit, group="G1_hngd_hotich", top5=None):
    return {"id": qid, "domain_group": group, "top1_rerank_score": score,
            "rerank_metrics": {"cit_hit@5": 1.0 if hit else 0.0},
            "top5_docs": top5 or [{"doc_key": "d1", "article": "8", "score": score}]}


def _neg(qid, score, category):
    return {"id": qid, "negative_category": category, "top1_rerank_score": score}


def _write(path, rows):
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


@pytest.fixture
def inputs(tmp_path):
    details = tmp_path / "details"
    details.mkdir()
    positives = [
        _pos("V2_DEV_POS_001", 0.25, True),
        _pos("V2_DEV_POS_002", 0.9, True, top5=[{"doc_key": "d0", "article": "1", "score": 0.9},
                                                {"doc_key": "d1", "article": "8", "score": 0.12}]),
        _pos("V2_DEV_POS_003", 0.2, False, group="G3_dan_su_lien_quan"),
    ]
    negatives = [_neg("V2_DEV_NEG_001", 0.01, "legal_out_of_scope"),
                 _neg("V2_DEV_NEG_002", 0.28, "insufficient_facts"),
                 _neg("V2_DEV_NEG_003", 0.6, "temporal_gap_or_repealed_trap")]
    _write(details / "dev_positive_details.jsonl", positives)
    _write(details / "dev_negative_details.jsonl", negatives)
    gold = tmp_path / "gold.jsonl"
    _write(gold, [{"id": p["id"], "gold_citations": [{"doc_key": "d1", "article": "8"}]} for p in positives])
    return details, gold, tmp_path / "out" / "sweep.json"


def _run(details, gold, out):
    assert cli.main(["--details-dir", str(details), "--gold", str(gold), "--output", str(out)]) == 0
    return json.loads(out.read_text(encoding="utf-8"))


def test_sweep_splits_real_losses_from_missed_retrieval_and_counts_clarification(inputs):
    report = _run(*inputs)
    rows = {row["min_top1_score"]: row for row in report["top1_sweep"]}
    assert rows[0.3]["positive_rejected_gold_in_top5_ids"] == ["V2_DEV_POS_001"]
    assert rows[0.3]["positive_rejected_retrieval_missed"] == 1
    assert rows[0.3]["negative_rejected_by_category"] == {"legal_out_of_scope": 1, "insufficient_facts": 1}
    assert rows[0.3]["clarification_lost"] == 1
    assert rows[0.25]["clarification_lost"] == 0
    assert rows[0.05]["positive_rejected_gold_in_top5"] == 0
    assert report["inputs"]["positive_details"]["count"] == 3


def test_evidence_floor_reports_gold_rows_dropped(inputs):
    report = _run(*inputs)
    floors = {row["min_evidence_score"]: row for row in report["evidence_sweep"]}
    assert floors[0.1]["gold_dropped"] == 0
    assert floors[0.15]["gold_dropped_ids"] == ["V2_DEV_POS_002"]


def test_non_dev_ids_are_refused(inputs):
    details, gold, out = inputs
    _write(details / "dev_negative_details.jsonl", [_neg("V2_TEST_NEG_001", 0.1, "legal_out_of_scope")])
    with pytest.raises(SystemExit, match="V2_DEV_"):
        cli.main(["--details-dir", str(details), "--gold", str(gold), "--output", str(out)])
    assert not out.exists()
