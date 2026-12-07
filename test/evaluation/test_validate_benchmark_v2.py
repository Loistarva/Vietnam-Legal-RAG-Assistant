"""Unit tests for Benchmark v2 & Gold v2 validator gates."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_ROOT = REPO_ROOT / "data" / "staging" / "benchmark_v2_20261201"
VALIDATOR_PATH = BENCH_ROOT / "scripts" / "validate_benchmark_v2.py"


def _load_validator():
    spec = importlib.util.spec_from_file_location("validate_benchmark_v2", VALIDATOR_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


V = _load_validator()


def _mini_corpus(tmp_path: Path) -> tuple[dict[str, dict], Path]:
    txt_dir = tmp_path / "txt"
    txt_dir.mkdir(parents=True, exist_ok=True)
    docs = {
        "doc_a": ("G1_hngd_hotich", "01/01/2015", "", "legal_doc", "ok", "vbpl_metadata", "Điều 1. Nội dung A1.\nĐiều 2. Nội dung A2.\n"),
        "doc_b": ("G2_hanh_chinh_tu_phap", "01/01/2020", "", "legal_doc", "ok", "vbpl_metadata", "Điều 10. Nội dung B10.\n"),
        "doc_c": ("G3_dan_su_lien_quan", "01/01/2018", "", "legal_doc", "ok", "vbpl_metadata", "Điều 5. Nội dung C5.\n"),
        "doc_old": ("G1_hngd_hotich", "01/01/1960", "03/01/1987", "legal_doc", "ok", "vbpl_metadata", "Điều 6. Luật cũ.\n"),
        "doc_sup": ("G3_dan_su_lien_quan", "01/01/2019", "26/08/2025", "legal_doc", "ok", "vbhn_superseded_by_newer", "Điều 1. VBHN cũ.\n"),
        "anle_x": ("G1_hngd_hotich", "", "", "precedent", "precedent", "precedent_default", "Án lệ mẫu.\n"),
    }
    corpus = {}
    for k, (grp, hfrom, hto, kind, struct, prov, body) in docs.items():
        p = txt_dir / f"{k}.txt"
        p.write_text(body, encoding="utf-8")
        corpus[k] = {
            "doc_key": k,
            "group": grp,
            "hieu_luc_tu": hfrom,
            "het_hieu_luc": hto,
            "kind": kind,
            "structure": struct,
            "status_provenance": prov,
            "readiness": "ready",
            "txt_path": f"txt/{k}.txt",
        }
    return corpus, tmp_path


def _base_config() -> dict:
    return json.loads((BENCH_ROOT / "benchmark_v2_config.json").read_text(encoding="utf-8-sig"))


def _pos(qid: str, split: str, cluster: str, domain: str, rtype: str, question: str, citations: list[dict], as_of: str = "2026-12-01") -> dict:
    return {
        "id": qid,
        "split": split,
        "cluster_id": cluster,
        "domain_group": domain,
        "reasoning_type": rtype,
        "difficulty": "medium",
        "as_of_date": as_of,
        "question": question,
        "gold_citations": citations,
        "reference_answer": "Câu trả lời mẫu có căn cứ pháp lý.",
        "gold_verified": True,
        "annotation": {
            "annotator_a": "Dev1",
            "annotator_b": "Dev2",
            "agreement_label_a": "in_scope_answer",
            "agreement_label_b": "in_scope_answer",
            "adjudicator": "",
        },
    }


def _neg(qid: str, split: str, cluster: str, cat: str, route: str, policy: str, question: str) -> dict:
    return {
        "id": qid,
        "split": split,
        "cluster_id": cluster,
        "negative_category": cat,
        "expected_route": route,
        "expected_policy": policy,
        "as_of_date": "2026-12-01",
        "question": question,
        "rationale": "Lý do phân loại negative.",
        "gold_verified": True,
        "annotation": {
            "annotator_a": "Dev1",
            "annotator_b": "Dev2",
            "agreement_label_a": policy,
            "agreement_label_b": policy,
            "adjudicator": "",
        },
    }


LOCAL_ONLY_INPUTS = (BENCH_ROOT / "templates" / "test_positive.jsonl", BENCH_ROOT / "templates" / "test_negative.jsonl",
                     REPO_ROOT / "data" / "staging" / "corpus_v3_20261130" / "txt")


@pytest.mark.req("FR8.5")
@pytest.mark.skipif(not all(p.exists() for p in LOCAL_ONLY_INPUTS),
                    reason="Test v2 templates and the Corpus v3 staging texts are not in git (TL review of PR #88); "
                           "run locally after scripts/fetch_corpus_v3_staging.py and copying the Test drafts "
                           "from branch data/corpus-v3-staging")
def test_templates_pass_draft_against_real_corpus_v3():
    rc = V.main(["--data-dir", str(BENCH_ROOT / "templates"), "--mode", "draft"])
    assert rc == 0


@pytest.mark.req("FR2.4")
def test_temporal_and_grounding_gates_reject_invalid_citations(tmp_path):
    corpus, root = _mini_corpus(tmp_path)
    cfg = _base_config()
    bad_expired = _pos(
        "Q1", "test", "C_T1", "G1_hngd_hotich", "single_doc_lookup",
        "Độ tuổi kết hôn hiện hành quy định ra sao?",
        [{"doc_key": "doc_old", "article": "6"}],
        as_of="2026-12-01",
    )
    bad_early = _pos(
        "Q2", "test", "C_T2", "G2_hanh_chinh_tu_phap", "single_doc_lookup",
        "Thủ tục công chứng hợp đồng năm 2018 yêu cầu giấy tờ nào?",
        [{"doc_key": "doc_b", "article": "10"}],
        as_of="2018-05-01",
    )
    bad_art = _pos(
        "Q3", "test", "C_T3", "G1_hngd_hotich", "single_doc_lookup",
        "Quy định xử lý tranh chấp tài sản tại điều không tồn tại?",
        [{"doc_key": "doc_a", "article": "999"}],
    )
    bad_sup = _pos(
        "Q4", "test", "C_T4", "G3_dan_su_lien_quan", "single_doc_lookup",
        "Trình tự khởi kiện dân sự tại tòa án nhân dân?",
        [{"doc_key": "doc_sup", "article": "1"}],
        as_of="2020-01-01",
    )
    issues, _ = V.validate_benchmark_v2([], [bad_expired, bad_early, bad_art, bad_sup], [], [], corpus, root, cfg, final=False)
    joined = "\n".join(issues)
    assert "temporal violation on 'doc_old'" in joined
    assert "temporal violation on 'doc_b'" in joined
    assert "Điều 999" in joined
    assert "superseded VBHN 'doc_sup'" in joined


@pytest.mark.req("NFR6.1")
def test_anti_leakage_gates_catch_cluster_jaccard_and_article_overlap(tmp_path):
    corpus, root = _mini_corpus(tmp_path)
    cfg = _base_config()
    dev_item = _pos(
        "D1", "dev", "SHARED_CLUSTER", "G1_hngd_hotich", "single_doc_lookup",
        "Người dân muốn làm thủ tục đăng ký kết hôn tại xã cần nộp hồ sơ gì?",
        [{"doc_key": "doc_a", "article": "1"}],
    )
    test_item = _pos(
        "T1", "test", "SHARED_CLUSTER", "G1_hngd_hotich", "single_doc_lookup",
        "Người dân muốn làm thủ tục đăng ký kết hôn tại xã cần nộp hồ sơ nào?",
        [{"doc_key": "doc_a", "article": "1"}],
    )
    issues, metrics = V.validate_benchmark_v2([dev_item], [test_item], [], [], corpus, root, cfg, final=False)
    joined = "\n".join(issues)
    assert "Cluster leakage" in joined
    assert "Lexical leakage" in joined
    assert "article overlap rate" in joined
    assert metrics["shared_clusters"] == 1
    assert metrics["max_dev_test_jaccard"] >= 0.55


@pytest.mark.req("FR1.4")
def test_negative_policy_and_shortcut_and_kappa_gates(tmp_path):
    corpus, root = _mini_corpus(tmp_path)
    cfg = copy.deepcopy(_base_config())
    # Relax quotas to small size to test shortcut + dual-annotator + kappa gates cleanly
    for sp in ("dev_positive", "test_positive"):
        cfg["splits"][sp]["target_count"] = 1
        cfg["splits"][sp]["min_distinct_docs"] = 1
        cfg["splits"][sp]["max_single_doc_share"] = 1.0
        cfg["splits"][sp]["min_multi_doc_items"] = 0
        cfg["splits"][sp]["min_precedent_items"] = 0
        cfg["splits"][sp]["min_historical_as_of_items"] = 0
        for b in cfg["splits"][sp]["domain_quotas"].values():
            b["min"], b["max"] = 0, 1
        for b in cfg["splits"][sp]["reasoning_quotas"].values():
            b["min"], b["max"] = 0, 1
    for sp in ("dev_negative", "test_negative"):
        cfg["splits"][sp]["target_count"] = 1
        for b in cfg["splits"][sp]["category_quotas"].values():
            b["min"], b["max"] = 0, 1

    dev_p = _pos("D1", "dev", "CD1", "G1_hngd_hotich", "single_doc_lookup", "Theo Nghị định 126/2014/NĐ-CP thủ tục kết hôn nước ngoài ra sao?", [{"doc_key": "doc_a", "article": "1"}])
    test_p = _pos("T1", "test", "CT1", "G2_hanh_chinh_tu_phap", "single_doc_lookup", "Theo Thông tư 04/2020/TT-BTP thủ tục trích lục hộ tịch thế nào?", [{"doc_key": "doc_b", "article": "10"}])
    test_p["annotation"]["annotator_b"] = "Dev1"  # violates distinct dual annotator
    test_p["annotation"]["agreement_label_b"] = "clarification"  # disagrees with no adjudicator
    dev_n = _neg("DN1", "dev", "CND1", "legal_out_of_scope", "legal_out_of_scope", "policy_abstention", "Mức phạt vượt đèn đỏ ô tô năm nay là bao nhiêu?")
    test_n = _neg("TN1", "test", "CNT1", "insufficient_facts", "legal_out_of_scope", "policy_abstention", "Muốn xin nhận con nuôi thì nộp ở đâu?")

    issues, _ = V.validate_benchmark_v2([dev_p], [test_p], [dev_n], [test_n], corpus, root, cfg, final=True)
    joined = "\n".join(issues)
    assert "shortcut rate" in joined
    assert "two distinct annotators" in joined
    assert "requires non-empty annotation.adjudicator" in joined
    assert "expected_route" in joined
    assert "Cohen's kappa" in joined


@pytest.mark.req("NFR6.1")
def test_compute_cohen_kappa_exact_values():
    assert V.compute_cohen_kappa(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == 1.0
    assert V.compute_cohen_kappa(["a", "a", "b", "b"], ["b", "b", "a", "a"]) < 0.0
    assert V.has_doc_shortcut("Theo Nghị định 126/2014/NĐ-CP thì xử lý thế nào?") is True
    assert V.has_doc_shortcut("Vợ chồng ly hôn có con nhỏ dưới 36 tháng ai được quyền nuôi?") is False


@pytest.mark.req("FR8.5")
def test_member_sheets_export_and_import_roundtrip(tmp_path):
    import csv

    exp_spec = importlib.util.spec_from_file_location("export_member_sheets", BENCH_ROOT / "scripts" / "export_member_sheets.py")
    exp_mod = importlib.util.module_from_spec(exp_spec)
    exp_spec.loader.exec_module(exp_mod)

    imp_spec = importlib.util.spec_from_file_location("import_review_sheet", BENCH_ROOT / "scripts" / "import_review_sheet.py")
    imp_mod = importlib.util.module_from_spec(imp_spec)
    imp_spec.loader.exec_module(imp_mod)

    data_dir = tmp_path / "data"
    sheets_dir = tmp_path / "sheets"
    out_dir = tmp_path / "out"
    data_dir.mkdir()

    test_pos = _pos("T1", "test", "G1_TEST_01", "G1_hngd_hotich", "single_doc_lookup", "Câu hỏi ly hôn?", [{"doc_key": "doc_a", "article": "1"}])
    test_pos["gold_verified"] = False
    test_pos["annotation"] = {"annotator_a": "Dev1", "annotator_b": "Dev2", "agreement_label_a": "", "agreement_label_b": "", "adjudicator": ""}

    test_neg = _neg("TN1", "test", "NEG_TEST_OOS", "legal_out_of_scope", "legal_out_of_scope", "policy_abstention", "Mức phạt vượt đèn đỏ?")
    test_neg["gold_verified"] = False
    test_neg["annotation"] = {"annotator_a": "Dev2", "annotator_b": "Dev1", "agreement_label_a": "", "agreement_label_b": "", "adjudicator": ""}

    (data_dir / "dev_positive.jsonl").write_text("", encoding="utf-8")
    (data_dir / "dev_negative.jsonl").write_text("", encoding="utf-8")
    (data_dir / "test_positive.jsonl").write_text(json.dumps(test_pos, ensure_ascii=False) + "\n", encoding="utf-8")
    (data_dir / "test_negative.jsonl").write_text(json.dumps(test_neg, ensure_ascii=False) + "\n", encoding="utf-8")

    manifest_path = tmp_path / "manifest.csv"
    with manifest_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["doc_key", "so_ky_hieu", "title"])
        w.writeheader()
        w.writerow({"doc_key": "doc_a", "so_ky_hieu": "52/2014/QH13", "title": "Luật HNGĐ"})

    backlog_path = tmp_path / "backlog.csv"
    with backlog_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["cluster_id", "topic_scope"])
        w.writeheader()
        w.writerow({"cluster_id": "G1_TEST_01", "topic_scope": "Ly hôn"})
        w.writerow({"cluster_id": "NEG_TEST_OOS", "topic_scope": "Ngoài phạm vi"})

    summary = exp_mod.export_member_sheets(data_dir, sheets_dir, manifest_path, backlog_path)
    assert summary["Dev1"]["primary"] == 1
    assert summary["Dev1"]["cross_check_test"] == 1
    assert (sheets_dir / "HUONG_DAN_NHOM.md").is_file()

    # Simulate both Dev1 and Dev2 marking every row as "Đúng"
    for member in ("Dev1", "Dev2"):
        p = sheets_dir / f"phan_cong_{member}.csv"
        rows = list(csv.DictReader(p.open(encoding="utf-8-sig")))
        for r in rows:
            r["Kết quả duyệt (Điền: Đúng / Sửa)"] = "Đúng"
        with p.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=exp_mod.SHEET_COLUMNS)
            w.writeheader()
            w.writerows(rows)

    res = imp_mod.import_member_sheets(sheets_dir, data_dir, out_dir)
    assert res["verified"]["test_positive.jsonl"] == 1
    assert res["verified"]["test_negative.jsonl"] == 1
    assert res["test_cohen_kappa"] == 1.0
    assert res["flagged_needs_edit"] == 0
