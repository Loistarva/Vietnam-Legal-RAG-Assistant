"""Independent structural acceptance must reject bad Gold and duplicate identities."""
import csv
import json

import pytest

from scripts.check_dev4_corpus_v3 import inspect_corpus
from scripts import check_dev4_corpus_v3 as checker

pytestmark = pytest.mark.req("FR8.9")


def fixture():
    chunk = dict(chunk_id="c", doc_key="law", document_id="law", article_id="a", article_number="1",
                 clause_id="cl", parent_id="p", parent_clause_id="cl", chunk_text="Synthetic", embed_text="Synthetic",
                 metadata={"effective_from": "2020-01-01", "effective_to": "2025-01-01", "domain_group": "G1"})
    manifest = {"law": {"readiness": "ready", "structure": "ok"}}
    query = {"id": "Q", "as_of_date": "2024-12-31", "gold_citations": [{"doc_key": "law", "article": "1"}]}
    return chunk, manifest, query


def test_article_mapping_is_not_claimed_as_clause_or_legal_validation():
    chunk, manifest, query = fixture()
    query["gold_citations"][0]["clause"] = "99"
    report = inspect_corpus([chunk], manifest, [query])
    assert report["status"] == "PASS"
    assert report["citation_mapping"][0]["document_slug"] == "law"
    assert "doc_key" not in report["citation_mapping"][0]
    assert report["citation_mapping"][0]["clause_point_semantics"] == "REQUIRES_REVIEW"


@pytest.mark.parametrize("fault", ["date", "article", "duplicate_chunk", "empty_gold", "duplicate_query", "excluded"])
def test_acceptance_rejects_mismatch(fault):
    chunk, manifest, query = fixture()
    chunks, queries = [chunk], [query]
    if fault == "date":
        query["as_of_date"] = "2025-01-01"
    elif fault == "article":
        query["gold_citations"][0]["article"] = "2"
    elif fault == "duplicate_chunk":
        chunks.append(chunk.copy())
    elif fault == "empty_gold":
        query["gold_citations"] = []
    elif fault == "duplicate_query":
        queries.append(query.copy())
    else:
        manifest["law"]["status_provenance"] = "vbhn_superseded_by_newer"
    assert inspect_corpus(chunks, manifest, queries)["status"] == "FAIL"


@pytest.mark.parametrize("fault", [None, "hash", "date", "release_config"])
def test_cli_checks_hash_dates_and_release_counts_on_synthetic_fixture(tmp_path, monkeypatch, fault):
    source = tmp_path / "source"
    staging = source / "data/staging/corpus_v3_20261130"
    benchmark = source / "data/staging/benchmark_v2_20261201/drafts"
    release_dir = source / "data/chunking_output_v3"
    for path in (staging, benchmark, release_dir):
        path.mkdir(parents=True)
    chunk, _, query = fixture()
    chunks = tmp_path / "chunks.jsonl"
    chunks.write_text(json.dumps(chunk) + "\n", encoding="utf-8")
    manifest = staging / "corpus_final_manifest.csv"
    with manifest.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["doc_key", "structure", "readiness"])
        writer.writeheader()
        writer.writerow({"doc_key": "law", "structure": "ok", "readiness": "ready"})
    release = {"chunks_sha256": checker.sha256(chunks), "parents_sha256": "a" * 64,
               "staging_manifest_sha256": checker.sha256(manifest), "num_children": 1, "num_documents": 1}
    if fault == "release_config":
        release["num_children"] = 2
    (release_dir / "chunking_report.json").write_text(json.dumps(release), encoding="utf-8")
    for split, size in (("dev", 300), ("test", 150)):
        items = [{**query, "id": f"{split}_{i}"} for i in range(size)]
        if fault == "date":
            items[0]["as_of_date"] = "2025-01-01"
        (benchmark / f"{split}_positive.jsonl").write_text(
            "".join(json.dumps(q) + "\n" for q in items), encoding="utf-8")
    if fault == "hash":
        chunks.write_text(chunks.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    monkeypatch.setattr(checker.subprocess, "check_output", lambda *a, **k: "f" * 40)
    output = tmp_path / "acceptance.json"
    args = ["--source-root", str(source), "--chunks", str(chunks), "--output", str(output)]
    assert checker.main(args) == (0 if fault is None else 1)
    with pytest.raises(FileExistsError):
        checker.main(args)
