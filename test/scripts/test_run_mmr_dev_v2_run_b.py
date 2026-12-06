import json
from types import SimpleNamespace

import pytest
import yaml

from schemas.models import LLMResponse
from scripts import run_mmr_dev_v2_run_b as job


IDS = [f"V2_DEV_POS_{i:03}" for i in (1, 2, 3)]
DATE = "2026-12-01"


def write_lines(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


@pytest.fixture
def files(tmp_path):
    p = tmp_path
    chunks = []
    hits = []
    for rank, (article, clause, text, score) in enumerate(
        [(1, 1, "Thứ nhất", .95), (1, 2, "Thứ hai", .85), (2, 1, "Chuyển giao", .80)], 1
    ):
        aid = f"legal_art_{article}"
        cid = f"{aid}_clause_{clause}"
        hit = {"chunk_id": f"{cid}_chunk_1", "parent_id": aid, "article_id": aid, "clause_id": cid}
        chunks.append({**hit, "doc_key": "source", "document_id": "legal", "parent_clause_id": cid,
                       "chunk_text": text, "validity_status": "Còn hiệu lực",
                       "metadata": {"article_number": str(article), "clause_number": str(clause)}})
        hits.append({**hit, "metadata": {"doc_key": "source"}, "rank": rank, "reranker_score": score})
    write_lines(p / "chunks.jsonl", chunks)
    write_lines(p / "gold.jsonl", [{"id": qid, "question": "Quy định nào áp dụng?", "as_of_date": DATE,
                "gold_citations": [{"doc_key": "source", "article": "2", "clause": "1", "point": ""}]}
                for qid in IDS])
    write_lines(p / "dump.jsonl", [{"query_id": qid, "as_of_date": DATE, "rows": hits} for qid in IDS])
    job.write_json(p / "selection.json", {"dump_sha256": job._normalized_file_sha256(p / "dump.jsonl"),
                                          "grid": [{"lambda": .8, "changed_query_ids": IDS}]})
    settings = yaml.safe_load((job.ROOT / "retrieval/config.yaml").read_text(encoding="utf-8"))
    settings["retrieval"]["corpus_path"] = str(p / "chunks.jsonl")
    job.write_json(p / "retrieval.yaml", settings)
    job.write_json(p / "rerank.yaml", {"reranker": {"backend": "cross_encoder", "rerank_output_k": 3,
                   "max_evidence": 2}, "parent_context": {"enabled": False}})
    for mode in ("l10", "l08"):
        job.write_json(p / f"{mode}.yaml", {"confidence": {"enabled": True, "min_top1_score": .3},
                                           "mmr": {"enabled": mode == "l08", "lambda": .8}})
    return p


def common(p):
    return ["--artifact", str(p / "artifact.json"), "--dev-pos", str(p / "gold.jsonl"),
            "--selection", str(p / "selection.json"), "--retrieval-config", str(p / "retrieval.yaml"),
            "--rerank-config", str(p / "rerank.yaml")]


def build(p, *options):
    job.main(["build-artifact", *common(p), "--dump", str(p / "dump.jsonl"), *options])


@pytest.mark.req("FR3.2")
def test_artifact_loads_with_configured_provenance(files):
    build(files)
    settings = job.load_retrieval_settings(files / "retrieval.yaml")
    cfg = job.load_reranker_config(files / "rerank.yaml")
    source = job.PrecomputedRerankedSource.from_file(
        files / "artifact.json", expected_corpus_sha256=job.chunk_file_sha256(files / "chunks.jsonl"),
        expected_candidate_text=cfg.candidate_text, rerank_output_k=3, expected_settings={
            "retriever": {key: settings[key] for key in ("retrieval_top_k", "rrf_k", "dense_model")},
            "reranker": {"model": cfg.model, "max_candidates": cfg.max_candidates}})
    assert list(source.envelopes) == IDS
    env = source.fetch(query_id=IDS[0], query="Quy định nào áp dụng?", as_of_date=DATE)
    assert [r["chunk_text"] for r in env["results"]] == ["Thứ nhất", "Thứ hai", "Chuyển giao"]
    assert env["results"][0]["metadata"] == {"doc_key": "source", "article_number": "1", "clause_number": "1"}


@pytest.mark.req("FR3.2")
def test_missing_chunk_names_query_and_chunk(files):
    path = files / "chunks.jsonl"
    chunks = list(job.jsonl(path))
    write_lines(path, chunks[1:])
    with pytest.raises(ValueError, match=f"{IDS[0]}.*{chunks[0]['chunk_id']}"):
        build(files)


@pytest.mark.req("FR3.2")
def test_wrong_hashes_rejected(files):
    other = files / "other.jsonl"
    write_lines(other, [])
    with pytest.raises(ValueError, match="corpus_path"):
        build(files, "--chunks", str(other))
    write_lines(files / "dump.jsonl", [])
    with pytest.raises(ValueError, match="dump_sha256"):
        build(files)
    assert not (files / "artifact.json").exists()


@pytest.mark.req("FR3.2")
def test_only_positive_dev_ids_and_paths(files):
    with pytest.raises(ValueError, match="Test input"):
        build(files, "--dev-pos", str(files / "test_anything.jsonl"))
    gold = list(job.jsonl(files / "gold.jsonl"))
    gold[1]["id"] = "V2_DEV_NEG_001"
    write_lines(files / "gold.jsonl", gold)
    with pytest.raises(ValueError, match="V2_DEV_POS_"):
        build(files)


class FakeGateway:
    config = SimpleNamespace(model="fake", num_ctx=8192, num_predict=100)
    model_digest = "fixture-digest"

    def __init__(self):
        self.calls = []

    def generate(self, prompt, query_id, run_mode, prompt_version, structured_output=False):
        self.calls.append(query_id)
        if query_id == IDS[1]:
            raise TimeoutError("fixture timeout")
        return LLMResponse(query_id=query_id, run_mode=run_mode, prompt_version=prompt_version,
                           model="fake", answer="Áp dụng quy định [2].", evidence_indices=[2], done_reason="stop")


@pytest.mark.req("FR3.2")
def test_paired_run_with_errors_resume_and_missing_id(files, monkeypatch):
    gold = list(job.jsonl(files / "gold.jsonl"))
    gold[2]["gold_citations"].append({"doc_key": "source", "article": "1", "clause": "", "point": ""})
    write_lines(files / "gold.jsonl", gold)
    build(files)
    gateway = FakeGateway()
    monkeypatch.setattr("model_gateway.llm_gateway.QwenGateway", lambda: gateway)
    monkeypatch.setattr(job, "_git_commit", lambda: "fixture-commit")
    monkeypatch.setattr(job, "_git_dirty_paths", lambda output_dir: ["agent/router/rule_router.py"])

    def run(mode, *options):
        job.main(["run", *common(files), "--output-dir", str(files / mode),
                  "--confidence-config", str(files / f"{mode}.yaml"), *options])

    run("l10")
    run("l08", "--ids", *IDS, "--limit", "2")
    calls = gateway.calls.copy()
    run("l10")
    assert gateway.calls == calls == IDS + IDS[:2]
    with pytest.raises(ValueError, match="Cannot resume"):
        run("l08", "--limit", "1")
    a, b = [list(job.jsonl(files / mode / "results.jsonl")) for mode in ("l10", "l08")]
    assert a[0]["evidence_chunk_ids"][-1] == "legal_art_1_clause_2_chunk_1"
    assert b[0]["evidence_chunk_ids"][-1] == "legal_art_2_clause_1_chunk_1"
    assert a[1]["status"] == "ERROR" and a[1]["latency_ms"] >= 0
    assert a[2]["citation_scores"] is None
    assert job.read_json(files / "l10/summary.json")["unscored_gold_ids"] == IDS[2:]
    assert b[0]["grounding_status"] == "PASS" and b[0]["citations"]
    manifest = job.read_json(files / "l10/manifest.json")
    assert manifest["mmr"]["lambda"] == .8 and not manifest["mmr"]["enabled"]
    assert manifest["effective_lambda"] == 1 and manifest["model_digest"] == gateway.model_digest
    assert manifest["query_ids_sha256"] == job._canonical_sha256(IDS)
    assert manifest["git_dirty_paths"] == ["agent/router/rule_router.py"]
    assert manifest["measurement_script_sha256"] == job._normalized_file_sha256(job.Path(job.__file__))
    assert manifest["corpus_sha256"] == job.chunk_file_sha256(files / "chunks.jsonl")

    # A run limited to two IDs is a different locked population.
    with pytest.raises(ValueError, match="locked query_ids"):
        compare(files, "l08")
    job.main(["run", *common(files), "--output-dir", str(files / "l08_full"),
              "--confidence-config", str(files / "l08.yaml")])
    report = compare(files, "l08_full")
    assert report["paired_ids"] == [IDS[0], IDS[2]] and report["excluded_ids"] == [IDS[1]]
    assert report["unscored_gold_ids"] == [IDS[2]]
    # The paired statistics still improve, but an ERROR row leaves acceptance incomplete.
    assert report["delta_citation_recall"] == 1 and report["recall_increased"] == 1
    assert report["acceptance"]["status"] == "incomplete" and report["pass"] is False
    for side in ("baseline", "candidate"):
        assert report["acceptance"][side] == {"missing_ids": [], "error_ids": [IDS[1]]}
        assert report[side]["errors"] == 1
    assert report["provenance"]["git_dirty_paths"] == ["agent/router/rule_router.py"]
    assert report["provenance"]["corpus_sha256"] == manifest["corpus_sha256"]
    assert report["provenance"]["corpus_sha256_source"] == "manifest"
    assert report["candidate"]["citation_precision"] == 1 and report["baseline"]["citation_precision"] == 0


def compare(p, candidate="l08", *options):
    job.main(["compare", "--baseline", str(p / "l10"), "--candidate", str(p / candidate),
              "--output", str(p / "comparison.json"), "--dev-pos", str(p / "gold.jsonl"),
              "--retrieval-config", str(p / "retrieval.yaml"), *options])
    return job.read_json(p / "comparison.json")


def write_runs(p, hits=50, ids=IDS[:1], candidate_ids=None, corpus_sha256=True):
    """Stored runs whose manifests match the fixture Gold, retrieval config and corpus.

    ``corpus_sha256=False`` writes manifests from before that field existed.
    """
    manifest = dict.fromkeys(("git_commit", "artifact_sha256", "rerank_config_sha256", "model", "model_digest",
                              "confidence"), "fixture")
    manifest.update(dev_pos_sha256=job._normalized_file_sha256(p / "gold.jsonl"),
                    retrieval_config_sha256=job._normalized_file_sha256(p / "retrieval.yaml"))
    if corpus_sha256:
        manifest["corpus_sha256"] = job.chunk_file_sha256(p / "chunks.jsonl")
    for mode, lam, cited, present in [("l10", 1., 50, ids), ("l08", .8, hits, candidate_ids or ids)]:
        job.write_json(p / mode / "manifest.json", dict(manifest, effective_lambda=lam, query_ids=ids))
        citations = [{"article_id": "legal_art_2"}] if mode == "l10" else []
        write_lines(p / mode / "results.jsonl", [{"query_id": qid, "status": "SUCCESS", "grounding_status": "PASS",
                    "citations": citations, "citation_scores": {"gold_clauses": 50, "gold_clauses_cited": cited,
                    "citation_recall": cited / 50, "citation_precision": 1}} for qid in present])


@pytest.mark.req("FR3.2")
@pytest.mark.parametrize(("hits", "passed"), [(49, True), (48, False)])
def test_compare_threshold_is_inclusive(files, hits, passed):
    write_runs(files, hits)
    report = compare(files)
    assert (report["baseline"]["article_recall"], report["candidate"]["article_recall"]) == (1.0, 0.0)
    assert report["delta_article_recall"] == -1.0 and report["article_recall_decreased"] == 1
    assert report["pass"] is passed and report["recall_decreased"] == 1
    assert report["acceptance"]["status"] == ("pass" if passed else "fail")
    assert report["delta_citation_recall"] == (hits - 50) / 50


@pytest.mark.req("FR3.2")
@pytest.mark.parametrize("changed", ["gold.jsonl", "retrieval.yaml"])
def test_compare_refuses_files_changed_after_the_runs(files, changed):
    """Review of PR #89: stored citation scores must not be mixed with a newer Gold or corpus."""
    write_runs(files)
    if changed == "gold.jsonl":
        gold = list(job.jsonl(files / changed))
        gold[0]["gold_citations"][0]["clause"] = "2"
        write_lines(files / changed, gold)
    else:
        settings = job.read_json(files / changed)
        settings["fixture_edit"] = True
        job.write_json(files / changed, settings)
    with pytest.raises(ValueError, match="rerun both lambdas"):
        compare(files)
    assert not (files / "comparison.json").exists()


@pytest.mark.req("FR3.2")
def test_compare_missing_rows_leave_acceptance_incomplete(files):
    """Review of PR #89: a good delta on the rows present is not a pass for the locked population."""
    write_runs(files, hits=50, ids=IDS, candidate_ids=IDS[:1])
    report = compare(files)
    assert report["delta_citation_recall"] == 0 and report["excluded_ids"] == IDS[1:]
    assert report["acceptance"]["status"] == "incomplete" and report["pass"] is False
    assert report["acceptance"]["candidate"] == {"missing_ids": IDS[1:], "error_ids": []}
    assert report["acceptance"]["baseline"] == {"missing_ids": [], "error_ids": []}


def rebuild_corpus_with_new_ids(p):
    """Same path and doc_key, new canonical document_id: the mapping the article Gold depends on."""
    chunks = list(job.jsonl(p / "chunks.jsonl"))
    write_lines(p / "chunks.jsonl", [{**chunk, "document_id": "legal_rebuilt"} for chunk in chunks])


@pytest.mark.req("FR3.2")
def test_compare_refuses_a_corpus_rebuilt_at_the_same_path(files):
    """Review of PR #89: same Gold and YAML, rebuilt corpus at the same path must not pass."""
    write_runs(files)
    rebuild_corpus_with_new_ids(files)
    with pytest.raises(ValueError, match="corpus_sha256; rerun both lambdas"):
        compare(files)
    assert not (files / "comparison.json").exists()


@pytest.mark.req("FR3.2")
def test_compare_refuses_runs_on_different_corpora(files):
    write_runs(files)
    manifest = job.read_json(files / "l08/manifest.json")
    job.write_json(files / "l08/manifest.json", dict(manifest, corpus_sha256="other"))
    with pytest.raises(ValueError, match="different corpus_sha256"):
        compare(files)


@pytest.mark.req("FR3.2")
def test_manifests_without_corpus_sha256_use_only_their_own_artifact(files):
    build(files)
    artifact = files / "artifact.json"
    write_runs(files, corpus_sha256=False)
    for mode in ("l10", "l08"):
        manifest = job.read_json(files / mode / "manifest.json")
        job.write_json(files / mode / "manifest.json",
                       dict(manifest, artifact_sha256=job._normalized_file_sha256(artifact)))

    with pytest.raises(ValueError, match="lack corpus_sha256"):
        compare(files, "l08", "--artifact", str(files / "missing.json"))
    other = files / "other_artifact.json"
    job.write_json(other, job.read_json(artifact)[:1])
    with pytest.raises(ValueError, match="artifact_sha256 differs"):
        compare(files, "l08", "--artifact", str(other))

    report = compare(files, "l08", "--artifact", str(artifact))
    assert report["provenance"]["corpus_sha256"] == job.chunk_file_sha256(files / "chunks.jsonl")
    assert report["provenance"]["corpus_sha256_source"] == "artifact"

    (files / "comparison.json").unlink()
    rebuild_corpus_with_new_ids(files)
    with pytest.raises(ValueError, match="corpus_sha256; rerun both lambdas"):
        compare(files, "l08", "--artifact", str(artifact))
    assert not (files / "comparison.json").exists()
