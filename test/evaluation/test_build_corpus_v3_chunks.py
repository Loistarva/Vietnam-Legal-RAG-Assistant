"""Unit tests for Corpus v3 union chunk builder and Benchmark v2 coverage cross-check."""
from __future__ import annotations

import csv
import json
from pathlib import Path
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.build_corpus_v3_chunks import (  # noqa: E402
    build_structured_v3_doc,
    extract_precedent_date,
    map_validity_status,
    parse_keep_articles,
    parse_vn_date,
    sanitize_doc_id,
    validate_union_output,
    verify_benchmark_v2_coverage,
)
from chunking.chunking_rules import chunk_legal_document  # noqa: E402


@pytest.mark.req("FR8.9")
def test_validity_status_and_date_mapping():
    assert map_validity_status("Còn hiệu lực", None) == "Còn hiệu lực"
    assert map_validity_status("Hết hiệu lực toàn bộ", "2020-01-01") == "Hết hiệu lực"
    assert map_validity_status("Hết hiệu lực một phần", None) == "Sửa đổi bổ sung"
    assert map_validity_status("Chưa có hiệu lực", None) == "Sắp có hiệu lực"
    assert map_validity_status("Ngưng hiệu lực", None) == "Không xác định"
    assert map_validity_status("Ngưng hiệu lực", "2010-01-01") == "Hết hiệu lực"

    assert parse_vn_date("01/07/2021") == "2021-07-01"
    assert parse_vn_date("2025-12-01") == "2025-12-01"
    assert parse_vn_date("") is None
    assert sanitize_doc_id("vbpl:32801") == "vbpl_32801"
    assert parse_keep_articles("181-183, 187") == {"181", "182", "183", "187"}


@pytest.mark.req("FR8.9")
def test_precedent_date_extraction():
    txt = "Án lệ số 41/2021/AL được công bố theo Quyết định ngày 18 tháng 03 năm 2021."
    assert extract_precedent_date("41/2021/AL", txt) == "2021-03-18"
    txt_older = "Quyết định giám đốc thẩm ngày 13/01/2022 về tranh chấp ly hôn."
    assert extract_precedent_date("82/2025/AL", txt_older) == "2025-01-01"


@pytest.mark.req("FR8.9")
def test_build_and_validate_no_articles_and_precedent(tmp_path: Path):
    staging = tmp_path / "staging"
    (staging / "txt").mkdir(parents=True)
    (staging / "precedents").mkdir(parents=True)

    (staging / "txt/doc_a.txt").write_text(
        "Phần I. Quy định chung về hộ tịch.\n"
        "Việc đăng ký khai sinh, kết hôn, khai tử phải thực hiện đúng thẩm quyền theo quy định pháp luật.\n",
        encoding="utf-8",
    )
    (staging / "precedents/anle_03.txt").write_text(
        "Án lệ số 03/2016/AL được công bố ngày 06 tháng 4 năm 2016.\n"
        "Khái quát nội dung án lệ: Cha mẹ cho vợ chồng đất làm nhà ở ổn định lâu dài.\n",
        encoding="utf-8",
    )

    row_no_art = {
        "doc_key": "5ttbnv13",
        "kind": "legal_doc",
        "group": "G1_hngd_hotich",
        "source": "vbpl",
        "source_ref": "hf:th1nhng0#2348",
        "so_ky_hieu": "5/TT-BNV(13)",
        "title": "Thông tư hướng dẫn hộ tịch",
        "loai": "Thông tư",
        "co_quan": "Bộ Nội vụ",
        "ngay_ban_hanh": "04/06/1988",
        "hieu_luc_tu": "04/06/1988",
        "het_hieu_luc": "",
        "tinh_trang": "Còn hiệu lực",
        "structure": "no_articles",
        "keep_articles": "",
        "txt_path": "txt/doc_a.txt",
    }
    row_prec = {
        "doc_key": "anle032016al",
        "kind": "precedent",
        "group": "G1_hngd_hotich",
        "source": "tapchitoaan.vn",
        "source_ref": "https://tapchitoaan.vn/an-le-so-03-2016-al",
        "so_ky_hieu": "03/2016/AL",
        "title": "Án lệ số 03/2016/AL",
        "loai": "Án lệ",
        "co_quan": "Hội đồng Thẩm phán TANDTC",
        "ngay_ban_hanh": "",
        "hieu_luc_tu": "",
        "het_hieu_luc": "",
        "tinh_trang": "Còn hiệu lực",
        "structure": "precedent",
        "keep_articles": "",
        "txt_path": "precedents/anle_03.txt",
    }

    parents, children, catalog = [], [], []
    for row in (row_no_art, row_prec):
        doc = build_structured_v3_doc(row, staging)
        res = chunk_legal_document(doc)
        for p in res.parents:
            pd = p.to_store_dict()
            pd["metadata"]["doc_key"] = row["doc_key"]
            parents.append(pd)
        for c in res.children:
            payload = c.to_qdrant_payload()
            payload["metadata"]["doc_key"] = row["doc_key"]
            payload["doc_key"] = row["doc_key"]
            children.append(payload)
        catalog.append({"document_id": doc["document_id"], "source_url": doc["metadata"]["source_url"]})

    validate_union_output(parents, children, catalog)

    # Verify Benchmark v2 cross-check passes on valid item and catches missing/temporal errors.
    with (staging / "corpus_final_manifest.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["doc_key", "structure"])
        w.writeheader()
        w.writerow({"doc_key": "5ttbnv13", "structure": "no_articles"})
        w.writerow({"doc_key": "anle032016al", "structure": "precedent"})

    bench_dir = tmp_path / "bench"
    bench_dir.mkdir()
    (bench_dir / "dev_positive.jsonl").write_text(
        json.dumps(
            {
                "id": "DEV_1",
                "as_of_date": "2026-12-01",
                "gold_citations": [{"doc_key": "anle032016al", "article": "Nội dung án lệ"}],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (bench_dir / "test_positive.jsonl").write_text(
        json.dumps(
            {
                "id": "TEST_1",
                "as_of_date": "2026-12-01",
                "gold_citations": [{"doc_key": "5ttbnv13", "article": "Toàn văn"}],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    cov_ok = verify_benchmark_v2_coverage(children, bench_dir, staging)
    assert cov_ok["missing_count"] == 0
    assert cov_ok["temporal_mismatch_count"] == 0
    assert cov_ok["coverage_rate"] == 1.0

    # Temporal mismatch (asking about 2016 precedent in 2015) and missing doc must be caught.
    (bench_dir / "test_positive.jsonl").write_text(
        json.dumps(
            {
                "id": "TEST_BAD",
                "as_of_date": "2015-01-01",
                "gold_citations": [
                    {"doc_key": "anle032016al", "article": "Nội dung án lệ"},
                    {"doc_key": "missing_doc", "article": "1"},
                ],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    cov_bad = verify_benchmark_v2_coverage(children, bench_dir, staging)
    assert cov_bad["missing_count"] == 1
    assert cov_bad["temporal_mismatch_count"] == 1


@pytest.mark.req("FR8.9")
def test_long_single_sentence_clause_keeps_number_marker_attached():
    long_body = "2. " + " ".join(["nghị định quy định chi tiết thi hành"] * 35) + "."
    doc = {
        "document_id": "test_long_clause",
        "metadata": {
            "title": "Nghị định mẫu",
            "document_type": "Nghị định",
            "document_number": "99/2025/NĐ-CP",
            "issue_date": "2025-01-01",
            "effective_date": "2025-01-01",
            "expiry_date": None,
            "issuing_body": "Chính phủ",
            "validity_status": "Còn hiệu lực",
            "source_url": "https://example.com",
            "source_status": "Còn hiệu lực",
            "provision_status": "document_level_only",
        },
        "articles": [
            {
                "article_id": "test_long_clause_art_1",
                "article_number": "1",
                "article_title": "Hiệu lực thi hành",
                "chapter": None,
                "section": None,
                "intro": None,
                "clauses": [
                    {
                        "clause_id": "test_long_clause_art_1_clause_2",
                        "parent_article_id": "test_long_clause_art_1",
                        "clause_number": "2",
                        "clause_text": long_body,
                        "chunks": None,
                    }
                ],
            }
        ],
    }
    res = chunk_legal_document(doc)
    assert len(res.children) >= 2
    assert all(len(c.text) >= 10 for c in res.children)
    assert all(len(p.text) <= 1500 for p in res.parents)

