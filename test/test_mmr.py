"""Unit tests for MMR evidence selection, config loaders, and Dev-45 offline evaluator."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

import reranking.mmr as mmr_module
from reranking.confidence import load_confidence_config, load_mmr_config
from reranking.mmr import MMRConfig, MMRSelection, select_evidence, similarity
from reranking.reranker import MockScorer, RerankerConfig, build_reranker, load_reranker_config
from scripts import evaluate_mmr_dev


def make_candidate(
    rank: int,
    score: float,
    *,
    chunk_id: str | None = None,
    parent_id: str | None = None,
    article_id: str | None = None,
    chunk_text: str | None = None,
) -> dict:
    cid = chunk_id or f"doc_{rank}_art_{rank}_clause_1_chunk_1"
    return {
        "chunk_id": cid,
        "document_id": f"doc_{rank}",
        "article_id": article_id if article_id is not None else f"doc_{rank}_art_{rank}",
        "clause_id": f"{cid}_clause",
        "parent_clause_id": f"{cid}_clause",
        "parent_id": parent_id if parent_id is not None else f"doc_{rank}_parent_{rank}",
        "rank": rank,
        "score": score,
        "reranker_score": score,
        "chunk_text": (
            chunk_text
            if chunk_text is not None
            else f"Quy định độc lập mã hiệu token_{rank} lĩnh vực hôn nhân nhóm_{rank}."
        ),
    }


@pytest.mark.req("FR2.8-AC4")
def test_reranker_config_validates_bounds_and_supports_legacy_rerank_top_k(tmp_path):
    with pytest.raises(ValueError, match="max_evidence"):
        RerankerConfig(max_evidence=6, rerank_output_k=10, max_candidates=50)
    with pytest.raises(ValueError, match="max_evidence"):
        RerankerConfig(max_evidence=5, rerank_output_k=4, max_candidates=50)
    with pytest.raises(ValueError, match="rerank_output_k"):
        RerankerConfig(max_evidence=5, rerank_output_k=51, max_candidates=50)

    legacy_yaml = tmp_path / "legacy.yaml"
    legacy_yaml.write_text(
        "reranker:\n  enabled: true\n  backend: mock\n  rerank_top_k: 5\n  max_candidates: 20\n",
        encoding="utf-8",
    )
    cfg = load_reranker_config(legacy_yaml)
    assert cfg.rerank_output_k == 5
    assert cfg.max_evidence == 5
    assert cfg.rerank_top_k == 5

    mixed_yaml = tmp_path / "mixed.yaml"
    mixed_yaml.write_text(
        "reranker:\n  rerank_top_k: 5\n  rerank_output_k: 10\n  max_evidence: 5\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="rerank_top_k"):
        load_reranker_config(mixed_yaml)


@pytest.mark.req("FR2.8-AC3")
def test_reranker_defaults_to_rerank_output_k_ten():
    cfg = load_reranker_config()
    assert cfg.rerank_output_k == 10
    assert cfg.max_evidence == 5
    assert cfg.rerank_top_k == 5

    scores = {f"c{i}": round(1.0 - i * 0.05, 3) for i in range(1, 15)}
    reranker = build_reranker(
        RerankerConfig(backend="mock", rerank_output_k=10, max_evidence=5, max_candidates=50),
        scorer=MockScorer(scores),
    )
    assert reranker is not None
    hits = [make_candidate(i, 0.0, chunk_id=f"c{i}") for i in range(1, 15)]
    ranked = reranker.rerank("tuổi kết hôn", hits)
    assert len(ranked) == 10
    assert [row["chunk_id"] for row in ranked] == [f"c{i}" for i in range(1, 11)]
    assert [row["score"] for row in ranked] == sorted([row["score"] for row in ranked], reverse=True)


@pytest.mark.req("FR3.2-AC1")
def test_similarity_combines_structural_and_lexical_jaccard():
    cfg = MMRConfig(enabled=True, lambda_=0.7, same_parent_weight=1.0, same_article_weight=0.6)
    a = make_candidate(1, 0.9, parent_id="p1", article_id="art1", chunk_text="Khoản 1 Điều 8 kết hôn tự nguyện")
    same_parent = make_candidate(2, 0.8, parent_id="p1", article_id="art1", chunk_text="Nội dung hoàn toàn khác biệt")
    same_article = make_candidate(3, 0.7, parent_id="p2", article_id="art1", chunk_text="Nội dung hoàn toàn khác biệt")
    diff_struct_same_text = make_candidate(
        4, 0.6, parent_id="", article_id="", chunk_text="Khoản 2 Điều 9 kết hôn tự nguyện"
    )
    missing_struct_diff_text = {
        "chunk_id": "no_struct",
        "chunk_text": "Tài sản chung vợ chồng sau chia tách",
        "reranker_score": 0.5,
        "rank": 5,
    }

    assert similarity(a, same_parent, cfg) == 1.0
    assert similarity(a, same_article, cfg) == 0.6
    # Numbers with <= 2 digits (1, 2, 8, 9) are ignored; remaining tokens are identical -> Jaccard == 1.0
    assert similarity(a, diff_struct_same_text, cfg) == pytest.approx(1.0)
    # Missing parent_id / article_id produces struct=0 without raising
    assert similarity(a, missing_struct_diff_text, cfg) == 0.0


@pytest.mark.req("FR3.2-AC2")
def test_mmr_prefers_rank_6_diverse_chunk_over_same_parent_rank_2():
    cfg = MMRConfig(enabled=True, lambda_=0.7, same_parent_weight=1.0, same_article_weight=0.6)
    rows = [
        make_candidate(1, 0.95, parent_id="p1", article_id="art1",
                       chunk_text="Điều kiện kết hôn độ tuổi nam nữ tự nguyện"),
        make_candidate(2, 0.85, parent_id="p1", article_id="art1",
                       chunk_text="Chi tiết đăng ký tại cơ quan hộ tịch"),
        make_candidate(3, 0.84, parent_id="p1", article_id="art1",
                       chunk_text="Hồ sơ xác nhận tình trạng dân sự"),
        make_candidate(4, 0.83, parent_id="p1", article_id="art1",
                       chunk_text="Thủ tục cấp giấy chứng nhận bản chính"),
        make_candidate(5, 0.82, parent_id="p1", article_id="art1",
                       chunk_text="Thời hạn giải quyết hồ sơ tại ủy ban"),
        make_candidate(6, 0.80, parent_id="p6", article_id="art6",
                       chunk_text="Tòa án xử lý yêu cầu hủy giao dịch trái luật"),
    ]
    assert similarity(rows[0], rows[5], cfg) <= 0.2
    selection = select_evidence(rows, cfg, max_evidence=5)
    assert isinstance(selection, MMRSelection)
    assert selection.applied is True
    # Second pick must be rank 6 (score >= 0.50) ahead of rank 2 (score = 0.295)
    assert selection.order[0] == rows[0]["chunk_id"]
    assert selection.order[1] == rows[5]["chunk_id"]
    assert selection.scores[1] >= 0.50
    # Final selected rows are re-sorted by original rank ascending
    assert [row["rank"] for row in selection.selected] == [1, 2, 3, 4, 6]


@pytest.mark.req("FR3.2-AC3")
def test_mmr_skips_similarity_when_kept_at_or_below_max_evidence(monkeypatch):
    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("similarity must not be called when len(rows) <= max_evidence")

    monkeypatch.setattr(mmr_module, "similarity", fail_if_called)
    cfg = MMRConfig(enabled=True, lambda_=0.7)
    rows = [make_candidate(i, 0.9 - i * 0.1) for i in range(1, 5)]
    selection = select_evidence(rows, cfg, max_evidence=5)
    assert selection.applied is False
    assert [row["chunk_id"] for row in selection.selected] == [row["chunk_id"] for row in rows]
    assert selection.order == [row["chunk_id"] for row in rows]
    assert selection.scores == []


@pytest.mark.req("FR3.2-AC5")
def test_mmr_lambda_one_or_disabled_matches_top_max_evidence_prefix():
    rows = [make_candidate(i, round(0.95 - i * 0.05, 3), parent_id="same_p") for i in range(1, 11)]
    expected_ids = [row["chunk_id"] for row in rows[:5]]

    sel_disabled = select_evidence(rows, MMRConfig(enabled=False, lambda_=0.5), max_evidence=5)
    assert sel_disabled.applied is False
    assert [row["chunk_id"] for row in sel_disabled.selected] == expected_ids

    sel_lambda_one = select_evidence(rows, MMRConfig(enabled=True, lambda_=1.0), max_evidence=5)
    assert sel_lambda_one.applied is True
    assert [row["chunk_id"] for row in sel_lambda_one.selected] == expected_ids
    assert sel_lambda_one.order == expected_ids


@pytest.mark.req("FR3.2-AC6")
def test_mmr_is_deterministic_and_breaks_ties_by_smaller_rank():
    cfg = MMRConfig(enabled=True, lambda_=0.7)
    rows = [
        make_candidate(1, 0.95, chunk_text="alpha_one alpha_two"),
        make_candidate(2, 0.80, chunk_text="beta_one beta_two"),
        make_candidate(3, 0.80, chunk_text="gamma_one gamma_two"),
        make_candidate(4, 0.80, chunk_text="delta_one delta_two"),
        make_candidate(5, 0.80, chunk_text="epsilon_one epsilon_two"),
        make_candidate(6, 0.80, chunk_text="zeta_one zeta_two"),
    ]
    first = select_evidence(rows, cfg, max_evidence=5)
    second = select_evidence(rows, cfg, max_evidence=5)
    assert first == second
    assert first.order == [row["chunk_id"] for row in rows[:5]]
    assert [row["rank"] for row in first.selected] == [1, 2, 3, 4, 5]


@pytest.mark.req("FR3.2-AC6")
def test_mmr_breaks_ties_by_original_position_when_rank_is_missing_or_invalid():
    cfg = MMRConfig(enabled=True, lambda_=1.0)
    rows = [make_candidate(i, 0.8, chunk_id=f"c{i}") for i in range(1, 7)]
    del rows[0]["rank"]
    rows[1]["rank"] = None
    rows[2]["rank"] = "0"
    rows[3]["rank"] = 2
    rows[3]["reranker_score"] = 0.9
    rows[4]["rank"] = True
    rows[5]["rank"] = 1
    original = [row.copy() for row in rows]

    selection = select_evidence(rows, cfg, max_evidence=5)
    assert selection == select_evidence(rows, cfg, max_evidence=5)
    assert selection.order == ["c1", "c4", "c6", "c2", "c3"]
    assert selection.selected == [original[i] for i in (0, 5, 1, 3, 2)]
    assert rows == original


@pytest.mark.req("FR3.2-AC8")
@pytest.mark.parametrize("bad_field,bad_value", [
    ("chunk_text", ""),
    ("chunk_text", "   "),
    ("chunk_text", None),
    ("reranker_score", None),
    ("reranker_score", True),
    ("reranker_score", float("nan")),
])
def test_mmr_raises_value_error_with_chunk_id_on_missing_required_fields(bad_field, bad_value):
    rows = [make_candidate(1, 0.9), make_candidate(2, 0.8, chunk_id="broken_chunk_99")]
    rows[1][bad_field] = bad_value
    with pytest.raises(ValueError, match="broken_chunk_99"):
        select_evidence(rows, MMRConfig(enabled=True), max_evidence=2)
    if bad_field == "chunk_text":
        with pytest.raises(ValueError, match="broken_chunk_99"):
            similarity(rows[0], rows[1], MMRConfig(enabled=True))


@pytest.mark.req("FR3.2-AC8")
@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("bad_value", [None, "", "   ", 7])
def test_mmr_raises_value_error_on_missing_or_blank_chunk_id(enabled, bad_value):
    rows = [make_candidate(1, 0.9), make_candidate(2, 0.8)]
    if bad_value is None:
        del rows[1]["chunk_id"]
    else:
        rows[1]["chunk_id"] = bad_value
    with pytest.raises(ValueError, match="candidate 2: missing chunk_id"):
        select_evidence(rows, MMRConfig(enabled=enabled), max_evidence=2)


@pytest.mark.req("FR3.2-AC8")
@pytest.mark.parametrize("enabled", [True, False])
def test_mmr_raises_value_error_on_duplicate_chunk_id(enabled):
    rows = [make_candidate(1, 0.9, chunk_id="dup_chunk"), make_candidate(2, 0.8),
            make_candidate(3, 0.7, chunk_id="dup_chunk")]
    with pytest.raises(ValueError, match="dup_chunk: duplicate chunk_id"):
        select_evidence(rows, MMRConfig(enabled=enabled), max_evidence=2)


@pytest.mark.req("FR3.2-AC2")
def test_mmr_dev_path_guard_matches_whole_words_and_ignores_temp_dirs(tmp_path):
    root = evaluate_mmr_dev.ROOT
    accepted = [
        tmp_path / "dev_latest.json",
        tmp_path / "test_dir" / "dev_current.json",
        root / "reports" / "dev_latest.json",
        root / ".pytest_tmp" / "test_case0" / "dev.json",  # pytest basetemp inside the checkout
        root / "data" / "benchmark" / "queries_dev.json",
    ]
    refused = [
        tmp_path / "queries_test.json",
        tmp_path / "Test30.json",
        root / "retrieval" / "results" / "test" / "dev.json",
        root / "evaluation" / "results" / "precompute" / "test30_s12_001" / "reranked.json",
    ]
    for path in accepted:
        evaluate_mmr_dev.reject_test_path(path, "queries")
    for path in refused:
        with pytest.raises(ValueError, match="Test"):
            evaluate_mmr_dev.reject_test_path(path, "artifact")


@pytest.mark.req("FR3.2-AC13")
def test_mmr_dev_refuses_consumed_test_id_relabelled_as_dev(tmp_path):
    from evaluation.test_run_freeze import load_consumed_test_sets

    consumed = load_consumed_test_sets()[0]["test_ids"][0]
    queries = tmp_path / "queries_dev.json"
    queries.write_text(json.dumps([{"id": consumed, "question": "Q?", "split": "dev"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="D-12"):
        evaluate_mmr_dev.load_dev_eval_cases(
            artifact_path=tmp_path / "dev_artifact.json", queries_path=queries,
            ground_truth_path=tmp_path / "ground_truth.json", official_ids_path=tmp_path / "ids.txt",
        )


@pytest.mark.req("FR3.2-AC10")
def test_load_mmr_config_reads_repo_file_and_rejects_invalid_yaml(tmp_path):
    path = Path(__file__).resolve().parents[1] / "reranking/confidence.yaml"
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    mmr_cfg = load_mmr_config()
    conf_cfg = load_confidence_config()
    assert mmr_cfg.describe() == config["mmr"]
    assert conf_cfg.threshold_config_version == config["confidence"]["threshold_config_version"]
    # ConfidenceConfig.describe() stays unchanged (no MMR keys leaked into confidence section)
    assert "mmr" not in conf_cfg.describe()

    legacy_conf = tmp_path / "legacy_conf.yaml"
    legacy_conf.write_text("confidence:\n  enabled: false\n", encoding="utf-8")
    assert load_mmr_config(legacy_conf) == MMRConfig(enabled=False)

    unknown_key = tmp_path / "unknown.yaml"
    unknown_key.write_text("mmr:\n  enabled: true\n  bogus: 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="bogus"):
        load_mmr_config(unknown_key)

    bad_range = tmp_path / "bad_range.yaml"
    bad_range.write_text("mmr:\n  lambda: 1.5\n", encoding="utf-8")
    with pytest.raises(ValueError, match="mmr.lambda"):
        load_mmr_config(bad_range)

    bad_sim = tmp_path / "bad_sim.yaml"
    bad_sim.write_text("mmr:\n  similarity: cosine_v9\n", encoding="utf-8")
    with pytest.raises(ValueError, match="mmr.similarity"):
        load_mmr_config(bad_sim)


@pytest.mark.req("FR3.2-AC2")
def test_evaluate_mmr_dev_refuses_test_paths_and_runs_lambda_grid(tmp_path):
    with pytest.raises(ValueError, match="Test"):
        evaluate_mmr_dev.reject_test_path(Path("data/benchmark/queries_test.json"), "queries")
    with pytest.raises(ValueError, match="Test"):
        evaluate_mmr_dev.reject_test_path(Path("evaluation/results/precompute/test30_s12_001/reranked.json"), "artifact")
    with pytest.raises(ValueError, match="Test"):
        evaluate_mmr_dev.reject_test_path(tmp_path / "test_split.json", "queries")

    # Build a synthetic Dev-only fixture in tmp_path (no 'test' in filenames)
    rows = [
        make_candidate(1, 0.95, chunk_id="c1", parent_id="p1", article_id="art1",
                       chunk_text="Điều kiện kết hôn độ tuổi nam nữ"),
        make_candidate(2, 0.88, chunk_id="c2", parent_id="p1", article_id="art1",
                       chunk_text="Đăng ký kết hôn tại ủy ban xã"),
        make_candidate(3, 0.84, chunk_id="c3", parent_id="p1", article_id="art1",
                       chunk_text="Giấy chứng nhận kết hôn bản chính"),
        make_candidate(4, 0.80, chunk_id="c4", parent_id="p4", article_id="art4",
                       chunk_text="Thẩm quyền giải quyết ly hôn tòa án"),
        make_candidate(5, 0.78, chunk_id="c5", parent_id="p5", article_id="art5",
                       chunk_text="Tài sản chung vợ chồng hình thành"),
        make_candidate(6, 0.76, chunk_id="c6_gold", parent_id="p6", article_id="art6",
                       chunk_text="Hủy việc kết hôn trái pháp luật xử lý"),
    ]
    artifact = tmp_path / "dev_reranked.json"
    artifact.write_text(json.dumps([{"query_id": "DEV_001", "results": rows}], ensure_ascii=False), encoding="utf-8")
    queries = tmp_path / "dev_queries.json"
    queries.write_text(
        json.dumps([{"id": "DEV_001", "question": "Câu hỏi?", "split": "dev", "as_of_date": "2026-01-01"}]),
        encoding="utf-8",
    )
    gt = tmp_path / "dev_gt.json"
    gt.write_text(
        json.dumps([{
            "id": "DEV_001",
            "review_status": "source_checked",
            "gold_context_ids_confirmed": True,
            "gold_context_ids": ["c1", "c6_gold"],
        }]),
        encoding="utf-8",
    )
    official = tmp_path / "official_ids.txt"
    official.write_text("DEV_999\n", encoding="utf-8")

    out_json = tmp_path / "report.json"
    out_md = tmp_path / "report.md"
    exit_code = evaluate_mmr_dev.main([
        "--artifact", str(artifact),
        "--queries", str(queries),
        "--ground-truth", str(gt),
        "--official-ids", str(official),
        "--corpus", str(tmp_path / "no_corpus.jsonl"),
        "--lambdas", "1.0,0.7,0.5",
        "--output-json", str(out_json),
        "--output-md", str(out_md),
    ])
    assert exit_code == 0
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["query_count"] == 1
    assert report["query_ids"] == ["DEV_001"]
    assert len(report["query_ids_sha256"]) == 64
    assert len(report["artifact_sha256"]) == 64
    by_lam = {entry["lambda"]: entry for entry in report["grid"]}
    assert by_lam[1.0]["strict_match_recall_at_5"] == 0.5
    assert by_lam[0.7]["strict_match_recall_at_5"] == 1.0
    assert by_lam[0.7]["avg_distinct_parents"] > by_lam[1.0]["avg_distinct_parents"]
    assert report["selection"]["recommend_enable"] is True
    assert report["selection"]["selected_lambda"] == 0.7
    assert "DEV_001" in by_lam[0.7]["changed_query_ids"]
    assert out_md.is_file() and "Đánh giá lưới λ" in out_md.read_text(encoding="utf-8")
