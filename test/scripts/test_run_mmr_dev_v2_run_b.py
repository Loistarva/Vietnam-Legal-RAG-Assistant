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

    job.main(["compare", "--baseline", str(files / "l10"), "--candidate", str(files / "l08"),
              "--output", str(files / "comparison.json"), "--dev-pos", str(files / "gold.jsonl"),
              "--retrieval-config", str(files / "retrieval.yaml")])
    report = job.read_json(files / "comparison.json")
    assert report["paired_ids"] == IDS[:1] and report["excluded_ids"] == IDS[1:]
    assert report["delta_citation_recall"] == 1 and report["pass"] is True
    assert report["candidate"]["citation_precision"] == 1 and report["baseline"]["citation_precision"] == 0
    assert report["recall_increased"] == 1 and report["recall_decreased"] == 0
    assert report["baseline"]["gate_pass"] == report["candidate"]["gate_pass"] == 1
    assert report["baseline"]["errors"] == report["candidate"]["errors"] == 1


@pytest.mark.req("FR3.2")
@pytest.mark.parametrize(("hits", "passed"), [(49, True), (48, False)])
def test_compare_threshold_is_inclusive(files, hits, passed):
    for mode, lam, cited in [("l10", 1., 50), ("l08", .8, hits)]:
        path = files / mode
        manifest = dict.fromkeys(("git_commit", "artifact_sha256", "dev_pos_sha256", "retrieval_config_sha256",
                                  "rerank_config_sha256", "model", "model_digest", "confidence"), "fixture")
        job.write_json(path / "manifest.json", dict(manifest, effective_lambda=lam, query_ids=IDS[:1]))
        citations = [{"article_id": "legal_art_2"}] if mode == "l10" else []
        write_lines(path / "results.jsonl", [{"query_id": IDS[0], "status": "SUCCESS", "grounding_status": "PASS",
                    "citations": citations, "citation_scores": {"gold_clauses": 50, "gold_clauses_cited": cited,
                    "citation_recall": cited / 50, "citation_precision": 1}}])
    job.main(["compare", "--baseline", str(files / "l10"), "--candidate", str(files / "l08"),
              "--output", str(files / "comparison.json"), "--dev-pos", str(files / "gold.jsonl"),
              "--retrieval-config", str(files / "retrieval.yaml")])
    report = job.read_json(files / "comparison.json")
    assert (report["baseline"]["article_recall"], report["candidate"]["article_recall"]) == (1.0, 0.0)
    assert report["delta_article_recall"] == -1.0 and report["article_recall_decreased"] == 1
    assert report["pass"] is passed and report["recall_decreased"] == 1
    assert report["delta_citation_recall"] == (hits - 50) / 50
