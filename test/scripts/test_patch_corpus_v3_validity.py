"""Corpus v3 validity patch: only the overridden documents' temporal fields change (FR8.9)."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

import scripts.patch_corpus_v3_validity as patcher

pytestmark = pytest.mark.req("FR8.9")
HEADER = ["doc_key", "het_hieu_luc", "tinh_trang", "status_provenance", "status_evidence", "title"]


def chunk(doc_key: str, cid: str, effective_to=None, status="Còn hiệu lực") -> dict:
    return {"chunk_id": cid, "doc_id": doc_key, "doc_key": doc_key, "validity_status": status,
            "source_status": status, "metadata": {"doc_key": doc_key, "effective_from": "2001-01-10",
                                                  "effective_to": effective_to, "validity_status": status,
                                                  "source_status": status}}


def build(tmp_path: Path, *, effective_to: str = "2015-01-01") -> tuple[Path, Path, Path]:
    source = tmp_path / "v3"
    source.mkdir()
    rows = [chunk("old_nq", "old_nq_c1"), chunk("law", "law_c1"), chunk("old_nq", "old_nq_c2")]
    (source / patcher.CHUNKS).write_text("\r\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\r\n",
                                         encoding="utf-8", newline="")
    parents = [{"parent_id": "old_nq_p1", "doc_id": "old_nq", "metadata": dict(rows[0]["metadata"])},
               {"parent_id": "law_p1", "doc_id": "law", "metadata": dict(rows[1]["metadata"])}]
    (source / patcher.PARENTS).write_text(json.dumps(parents, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    registry = [{"document_id": "old_nq", "effective_date": "2001-01-10", "expiry_date": None,
                 "validity_status": "Còn hiệu lực", "source_status": "Còn hiệu lực"},
                {"document_id": "law", "effective_date": "2015-01-01", "expiry_date": None,
                 "validity_status": "Còn hiệu lực", "source_status": "Còn hiệu lực"}]
    (source / patcher.REGISTRY).write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {"chunks_path": "v3/chunks_v3.jsonl", "chunks_sha256": "old", "tokenization_backend": "underthesea",
              "tokenization_version": "9.5.0", "validity_status_counts": {"Còn hiệu lực": 2},
              "documents": [{**registry[0], "doc_key": "old_nq"}, {**registry[1], "doc_key": "law"}]}
    (source / patcher.REPORT).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = tmp_path / "manifest.csv"
    with manifest.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\r\n")
        writer.writerow(HEADER)
        writer.writerow(["old_nq", "", "Còn hiệu lực", "vbpl_metadata_by_number", "vbpl:1", "Nghị quyết, cũ"])
        writer.writerow(["law", "", "Còn hiệu lực", "vbpl_metadata", "", "Luật"])
    overrides = tmp_path / "overrides.json"
    overrides.write_text(json.dumps({"overrides": [{
        "doc_key": "old_nq", "effective_to": effective_to, "source_status": "Hết hiệu lực toàn bộ",
        "status_provenance": "tl_status_override", "status_evidence": "Luật mới, Điều 132"}]},
        ensure_ascii=False), encoding="utf-8")
    return source, manifest, overrides


def run(tmp_path: Path, source: Path, manifest: Path, overrides: Path) -> Path:
    out = tmp_path / "out"
    assert patcher.main(["--source-dir", str(source), "--out-dir", str(out), "--overrides", str(overrides),
                         "--manifest", str(manifest)]) == 0
    return out


def test_patch_expires_only_the_overridden_document(tmp_path):
    source, manifest, overrides = build(tmp_path)
    source_bytes = {name: (source / name).read_bytes() for name in (patcher.CHUNKS, patcher.PARENTS)}
    out = run(tmp_path, source, manifest, overrides)

    rows = [json.loads(line) for line in (out / patcher.CHUNKS).read_text(encoding="utf-8").splitlines()]
    old = [r for r in rows if r["doc_key"] == "old_nq"]
    assert len(old) == 2
    for row in old:
        assert row["validity_status"] == "Hết hiệu lực" and row["source_status"] == "Hết hiệu lực toàn bộ"
        assert row["metadata"]["effective_to"] == "2015-01-01"
        assert row["metadata"]["validity_status"] == "Hết hiệu lực"
    law_line = (out / patcher.CHUNKS).read_text(encoding="utf-8").splitlines()[1]
    assert law_line == (source / patcher.CHUNKS).read_text(encoding="utf-8").splitlines()[1]

    parents = json.loads((out / patcher.PARENTS).read_text(encoding="utf-8"))
    assert parents[0]["metadata"]["effective_to"] == "2015-01-01"
    assert parents[1]["metadata"]["effective_to"] is None
    registry = json.loads((out / patcher.REGISTRY).read_text(encoding="utf-8"))
    assert registry[0]["expiry_date"] == "2015-01-01" and registry[1]["expiry_date"] is None

    manifest_rows = list(csv.DictReader(manifest.open(encoding="utf-8-sig")))
    assert manifest_rows[0]["het_hieu_luc"] == "01/01/2015"
    assert manifest_rows[0]["tinh_trang"] == "Hết hiệu lực toàn bộ"
    assert manifest_rows[0]["status_provenance"] == "tl_status_override"
    assert manifest_rows[1] == {"doc_key": "law", "het_hieu_luc": "", "tinh_trang": "Còn hiệu lực",
                                "status_provenance": "vbpl_metadata", "status_evidence": "", "title": "Luật"}
    assert manifest.read_bytes().count(b"\r\n") == 3

    report = json.loads((out / "validity_patch_report.json").read_text(encoding="utf-8"))
    assert report["patched"] == {"old_nq": {"chunks": 2, "parents": 1}}
    assert report["chunks_sha256"] != report["source_chunks_sha256"]

    chunking = json.loads((out / patcher.REPORT).read_text(encoding="utf-8"))
    assert (chunking["tokenization_backend"], chunking["tokenization_version"]) == ("underthesea", "9.5.0")
    assert chunking["chunks_sha256"] == report["chunks_sha256"]
    assert chunking["validity_status_counts"] == {"Còn hiệu lực": 1, "Hết hiệu lực": 1}
    assert chunking["documents"][0]["expiry_date"] == "2015-01-01"
    assert chunking["documents"][1]["expiry_date"] is None
    assert chunking["validity_patch"]["source_chunks_sha256"] == report["source_chunks_sha256"]
    assert {name: (source / name).read_bytes() for name in source_bytes} == source_bytes


def test_patch_refuses_to_overwrite_the_source_release(tmp_path):
    source, manifest, overrides = build(tmp_path)
    with pytest.raises(SystemExit):
        patcher.main(["--source-dir", str(source), "--out-dir", str(source), "--overrides", str(overrides),
                      "--manifest", str(manifest)])


def test_patch_rejects_expiry_before_effective_date(tmp_path):
    source, manifest, overrides = build(tmp_path, effective_to="2000-01-01")
    with pytest.raises(ValueError, match="không sau ngày hiệu lực"):
        run(tmp_path, source, manifest, overrides)
    assert not (tmp_path / "out").exists()


def test_patch_stops_when_a_record_would_not_roundtrip(tmp_path):
    source, manifest, overrides = build(tmp_path)
    path = source / patcher.CHUNKS
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[0] = lines[0].replace('", "', '","', 1)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="không giữ nguyên byte"):
        run(tmp_path, source, manifest, overrides)


def test_patch_requires_every_overridden_document_to_exist(tmp_path):
    source, manifest, overrides = build(tmp_path)
    data = json.loads(overrides.read_text(encoding="utf-8"))
    data["overrides"][0]["doc_key"] = "missing"
    overrides.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="không tìm thấy đủ bản ghi"):
        run(tmp_path, source, manifest, overrides)
