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
    TEXT_VERSIONS_FILE,
    apply_procedure_versions,
    apply_text_versions,
    build_structured_v3_doc,
    drop_core_documents,
    extract_precedent_date,
    load_text_versions,
    map_validity_status,
    parse_keep_articles,
    parse_vn_date,
    sanitize_doc_id,
    validate_union_output,
    repo_relative,
    require_build_inputs,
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



def _rec(doc_id: str, chunk_id: str, eff_from: str, eff_to: str | None = None) -> dict:
    return {
        "document_id": doc_id,
        "chunk_id": chunk_id,
        "effective_date": eff_from,
        "metadata": {"effective_from": eff_from, "effective_to": eff_to, "effective_date": eff_from},
    }


def _summary(doc_id: str, doc_key: str, eff: str) -> dict:
    return {"document_id": doc_id, "doc_key": doc_key, "effective_date": eff, "expiry_date": None}


@pytest.mark.req("FR8.9")
def test_apply_text_versions_makes_vbhn_and_base_disjoint():
    children = [
        _rec("l_52", "l_52_a", "2015-01-01"),
        _rec("l_52", "l_52_b", "2015-01-01", "2020-01-01"),  # provision already ended earlier
        _rec("v121", "v121_a", "2015-01-01"),
    ]
    parents = [{"doc_id": "l_52", "metadata": {"effective_from": "2015-01-01"}},
               {"doc_id": "v121", "metadata": {"effective_from": "2015-01-01"}}]
    summaries = [_summary("l_52", "522014qh13", "2015-01-01"), _summary("v121", "121vbhnvpqh", "2015-01-01")]
    applied = apply_text_versions(
        parents, children, summaries, [{"vbhn": "121vbhnvpqh", "base": "522014qh13", "text_from": "2025-08-27"}]
    )
    assert applied == [{"vbhn": "121vbhnvpqh", "base": "522014qh13", "text_from": "2025-08-27"}]
    base_a, base_b, vb = children
    assert base_a["metadata"]["effective_to"] == "2025-08-27"
    assert base_b["metadata"]["effective_to"] == "2020-01-01"  # min(existing, text_from)
    assert base_a["metadata"]["superseded_text_by"] == "121vbhnvpqh"
    assert vb["metadata"]["effective_from"] == "2025-08-27"
    assert vb["metadata"]["text_version_of"] == "522014qh13"
    # legal fields untouched
    assert vb["effective_date"] == "2015-01-01" and vb["metadata"]["effective_date"] == "2015-01-01"
    assert parents[0]["metadata"]["effective_to"] == "2025-08-27"
    assert parents[1]["metadata"]["effective_from"] == "2025-08-27"
    assert summaries[0]["superseded_text_by"] == "121vbhnvpqh"
    assert summaries[1]["text_effective_from"] == "2025-08-27"

    from retrieval.temporal import is_effective_at

    for as_of in ("2016-01-01", "2025-08-26", "2025-08-27", "2026-12-01"):
        live = [c["chunk_id"] for c in children if is_effective_at(c["metadata"], as_of)]
        assert not ({"l_52_a", "v121_a"} <= set(live)), as_of


@pytest.mark.req("FR8.9")
@pytest.mark.parametrize(
    "pair, message",
    [
        ({"vbhn": "missing", "base": "522014qh13", "text_from": "2025-08-27"}, "not in union"),
        ({"vbhn": "121vbhnvpqh", "base": "522014qh13", "text_from": "2014-01-01"}, "must be after base"),
    ],
)
def test_apply_text_versions_rejects_bad_pairs(pair, message):
    children = [_rec("l_52", "l_52_a", "2015-01-01"), _rec("v121", "v121_a", "2015-01-01")]
    summaries = [_summary("l_52", "522014qh13", "2015-01-01"), _summary("v121", "121vbhnvpqh", "2015-01-01")]
    with pytest.raises(ValueError, match=message):
        apply_text_versions([], children, summaries, [pair])


@pytest.mark.req("FR8.9")
def test_apply_text_versions_rejects_vbhn_ending_before_its_text_date():
    children = [_rec("l_52", "l_52_a", "2015-01-01"), _rec("v121", "v121_a", "2015-01-01", "2020-01-01")]
    summaries = [_summary("l_52", "522014qh13", "2015-01-01"), _summary("v121", "121vbhnvpqh", "2015-01-01")]
    with pytest.raises(ValueError, match="not before effective_to"):
        apply_text_versions([], children, summaries, [{"vbhn": "121vbhnvpqh", "base": "522014qh13", "text_from": "2025-08-27"}])


@pytest.mark.req("FR8.9")
def test_drop_core_documents_and_load_text_versions(tmp_path: Path):
    parents = [{"doc_id": "a"}, {"doc_id": "b"}]
    chunks = [{"document_id": "a"}, {"document_id": "b"}]
    summaries = [_summary("a", "ka", "2015-01-01"), _summary("b", "kb", "2015-01-01")]
    p2, c2, s2, dropped = drop_core_documents(parents, chunks, summaries, {"kb"})
    assert dropped == ["kb"]
    assert [p["doc_id"] for p in p2] == ["a"] and [c["document_id"] for c in c2] == ["a"]
    assert [s["doc_key"] for s in s2] == ["ka"]
    with pytest.raises(ValueError, match="not found in core"):
        drop_core_documents(parents, chunks, summaries, {"zz"})

    assert load_text_versions(tmp_path) == {"vbhn_text_versions": [], "union_drops": []}
    (tmp_path / TEXT_VERSIONS_FILE).write_text(
        json.dumps({"union_drops": [{"doc_key": "x"}, {"doc_key": "x"}]}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Duplicate doc_key"):
        load_text_versions(tmp_path)


@pytest.mark.req("FR8.9")
def test_staged_text_versions_config_is_consistent():
    """The committed staging config must reference active staging rows or core keys, without duplicates."""
    staging = REPO / "data/staging/corpus_v3_20261130"
    cfg = load_text_versions(staging)
    pairs = cfg["vbhn_text_versions"]
    keys = [p["vbhn"] for p in pairs] + [p["base"] for p in pairs]
    assert len(keys) == len(set(keys))
    assert all(parse_vn_date(p["text_from"]) == p["text_from"] for p in pairs)
    manifest = {r["doc_key"]: r for r in csv.DictReader((staging / "corpus_final_manifest.csv").open(encoding="utf-8-sig"))}
    for p in pairs:
        row = manifest[p["vbhn"]]
        assert "VBHN" in row["so_ky_hieu"].upper()
        assert parse_vn_date(row["ngay_ban_hanh"]) == p["text_from"]
    for d in cfg["union_drops"]:
        assert d["corpus_source"] in {"core_85", "corpus_v3"} and d["keep"] and d["reason"]
    for rule in cfg.get("procedure_versions", []):
        assert rule["evidence"]
        succ, base = manifest[rule["successor"]], manifest[rule["base"]]
        assert parse_vn_date(succ["hieu_luc_tu"]) == rule["text_from"]
        assert parse_vn_date(base["hieu_luc_tu"]) < rule["text_from"]
        if base["het_hieu_luc"]:
            assert parse_vn_date(base["het_hieu_luc"]) >= rule["text_from"]
        if rule.get("base_articles"):
            assert len(rule["base_articles"]) == len(set(rule["base_articles"]))
            assert base["tinh_trang"] != "Hết hiệu lực toàn bộ" or base["het_hieu_luc"]


def _proc_rec(doc_id: str, chunk_id: str, article: str, eff_from: str, eff_to: str | None = None) -> dict:
    return {**_rec(doc_id, chunk_id, eff_from, eff_to), "article_ref": f"Điều {article}"}


def _proc_union():
    children = [
        _proc_rec("q169", "q169_pl3", "PL3", "2021-02-04", "2025-07-01"),
        _proc_rec("q2687", "q2687_pl3", "PL3", "2023-11-30", "2025-07-01"),
        _proc_rec("q1848", "q1848_pl6", "PL6", "2025-07-01"),
        _proc_rec("q1848", "q1848_pl31", "PL31", "2025-07-01"),
        _proc_rec("q1848", "q1848_pl32", "PL32", "2025-07-01"),
        _proc_rec("q3671", "q3671_pl3", "PL3", "2026-01-01"),
    ]
    parents = [{"doc_id": "q1848", "article_ref": "Điều PL31", "metadata": {"effective_from": "2025-07-01"}}]
    summaries = [
        _summary("q169", "169qdbtp", "2021-02-04"),
        _summary("q2687", "2687qdbtp", "2023-11-30"),
        _summary("q1848", "1848qdbtp", "2025-07-01"),
        _summary("q3671", "3671qdbtp", "2026-01-01"),
    ]
    return parents, children, summaries


@pytest.mark.req("FR8.9")
def test_apply_procedure_versions_chains_whole_and_partial_supersession():
    parents, children, summaries = _proc_union()
    rules = [
        {"successor": "2687qdbtp", "base": "169qdbtp", "text_from": "2023-11-30"},
        {"successor": "3671qdbtp", "base": "1848qdbtp", "text_from": "2026-01-01", "base_articles": ["PL31", "PL32"]},
    ]
    applied = apply_procedure_versions(parents, children, summaries, rules)
    assert [a["records_ended"] for a in applied] == [1, 3]
    assert applied[0]["base_articles"] == "all"
    meta = {c["chunk_id"]: c["metadata"] for c in children}
    assert meta["q169_pl3"]["effective_to"] == "2023-11-30"  # min(2025-07-01 repeal, republication)
    assert meta["q169_pl3"]["superseded_text_by"] == "2687qdbtp"
    assert meta["q2687_pl3"]["text_version_of"] == "169qdbtp"
    assert meta["q1848_pl31"]["effective_to"] == meta["q1848_pl32"]["effective_to"] == "2026-01-01"
    assert meta["q1848_pl6"].get("effective_to") is None  # procedure not republished stays in force
    assert "superseded_text_by" not in meta["q1848_pl6"]
    assert parents[0]["metadata"]["effective_to"] == "2026-01-01"
    by_key = {s["doc_key"]: s for s in summaries}
    assert by_key["169qdbtp"]["text_effective_to"] == "2023-11-30"
    assert "text_effective_to" not in by_key["1848qdbtp"]
    assert by_key["1848qdbtp"]["procedure_versions"][0]["base_articles"] == ["PL31", "PL32"]

    from retrieval.temporal import is_effective_at

    live = {as_of: {c["chunk_id"] for c in children if is_effective_at(c["metadata"], as_of)}
            for as_of in ("2022-01-01", "2024-01-01", "2025-12-31", "2026-06-01")}
    assert live["2022-01-01"] == {"q169_pl3"}
    assert live["2024-01-01"] == {"q2687_pl3"}
    assert live["2025-12-31"] == {"q1848_pl6", "q1848_pl31", "q1848_pl32"}
    assert live["2026-06-01"] == {"q1848_pl6", "q3671_pl3"}


@pytest.mark.req("FR8.9")
@pytest.mark.parametrize(
    "rule, message",
    [
        ({"successor": "missing", "base": "169qdbtp", "text_from": "2023-11-30"}, "not in union"),
        ({"successor": "2687qdbtp", "base": "169qdbtp", "text_from": "2020-01-01"}, "must be after base"),
        ({"successor": "2687qdbtp", "base": "169qdbtp", "text_from": "2024-01-01"}, "must equal its effective_date"),
        ({"successor": "3671qdbtp", "base": "1848qdbtp", "text_from": "2026-01-01", "base_articles": ["PL99"]},
         "not found"),
        ({"successor": "3671qdbtp", "base": "1848qdbtp", "text_from": "2026-01-01", "base_articles": ["PL31", "PL31"]},
         "duplicate base_articles"),
        ({"successor": "169qdbtp", "base": "169qdbtp", "text_from": "2021-02-04"}, "self"),
    ],
)
def test_apply_procedure_versions_rejects_bad_rules(rule, message):
    parents, children, summaries = _proc_union()
    with pytest.raises(ValueError, match=message):
        apply_procedure_versions(parents, children, summaries, [rule])


@pytest.mark.req("FR8.9")
def test_report_path_is_repo_relative_for_relative_and_absolute_inputs(tmp_path, monkeypatch):
    """TL review of PR #88: a relative --output-dir used to raise ValueError in relative_to."""
    repo = tmp_path / "repo"
    (repo / "data/out").mkdir(parents=True)
    monkeypatch.chdir(repo)
    assert repo_relative(Path("data/out/chunks_v3.jsonl"), repo) == "data/out/chunks_v3.jsonl"
    assert repo_relative(repo / "data/out/chunks_v3.jsonl", repo) == "data/out/chunks_v3.jsonl"
    outside = tmp_path / "elsewhere" / "chunks_v3.jsonl"
    assert repo_relative(outside, repo) == str(outside.resolve())
    monkeypatch.chdir(tmp_path)
    assert repo_relative(Path("elsewhere/chunks_v3.jsonl"), repo) == str(outside.resolve())


@pytest.mark.req("FR8.9")
def test_build_refuses_missing_staging_snapshot_or_test_drafts(tmp_path):
    staging, bench = tmp_path / "staging", tmp_path / "bench"
    staging.mkdir()
    bench.mkdir()
    (staging / "corpus_final_manifest.csv").write_text("doc_key\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="fetch_corpus_v3_staging"):
        require_build_inputs(staging, bench)
    (staging / "txt").mkdir()
    (bench / "dev_positive.jsonl").write_text("", encoding="utf-8")
    with pytest.raises(SystemExit, match="test_positive.jsonl"):
        require_build_inputs(staging, bench)
    require_build_inputs(staging, None)
    (bench / "test_positive.jsonl").write_text("", encoding="utf-8")
    require_build_inputs(staging, bench)
