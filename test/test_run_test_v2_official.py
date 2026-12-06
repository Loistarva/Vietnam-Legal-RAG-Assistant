"""Offline tests for the D-22 runner and D-12 consumption guard."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from evaluation import test_run_freeze
from scripts import run_test_v2_official as runner

pytestmark = pytest.mark.req("FR9.6-AC1")

QUESTION = "Điều kiện kết hôn là gì?"
POLICIES = {
    "legal_out_of_scope": "policy_abstention",
    "insufficient_facts": "clarification",
    "temporal_gap_or_repealed_trap": "insufficient_evidence_abstention",
    "false_premise_or_missing_evidence": "insufficient_evidence_abstention",
}


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def benchmark(tmp_path, monkeypatch, request):
    official_size = getattr(request, "param", False)
    corpus = tmp_path / "chunks.jsonl"
    write(corpus, {"doc_key": "fixture", "document_id": "mock_hngd"})
    monkeypatch.setattr(runner, "load_retrieval_settings", lambda: {"corpus_path": corpus})
    freeze = dict(schema="test_v2_freeze_v1", test_set="test_v2",
                  config_sha256={"configs/metadata_extraction.yaml": runner._file_sha256(runner.METADATA)},
                  router_version=runner.CLASSIFIER_VERSION, prompt_version=runner.OFFICIAL_PROMPT_B_VERSION,
                  metadata_extraction="off", corpus_sha256=runner._file_sha256(corpus),
                  frozen_at="2026-12-01T00:00:00Z", note="synthetic fixture")
    questions = []
    for kind, prefix, count in (("positive", "POS", 150), ("negative", "NEG", 60)):
        records = []
        for i in range(count if official_size else 3):
            qid = f"V2_TEST_{prefix}_{i + 1:03d}"
            item = dict(id=qid, question=QUESTION, as_of_date="2026-12-01")
            if kind == "positive":
                item["gold_citations"] = [dict(doc_key="fixture", article="1", clause="1" if i != 1 else None)]
            else:
                category = list(POLICIES)[i % 4]
                item.update(negative_category=category, expected_policy=POLICIES[category])
                item["question"] += (" [mock:abstain]", " [mock:clarify]", " [mock:empty]")[i % 3]
            questions.append({key: item[key] for key in ("id", "question", "as_of_date")})
            records.append(json.dumps(item, ensure_ascii=False))
        path = tmp_path / f"{kind}.jsonl"
        path.write_bytes(("\r\n".join(records) + "\r\n").encode("utf-8"))
        freeze[f"{kind}_file"] = str(path)
        freeze[f"{kind}_sha256"] = runner._file_sha256(path)
    freeze.update(questions_sha256=runner._canonical_sha256(questions), test_ids=[row["id"] for row in questions])
    path = tmp_path / "freeze.json"
    write(path, freeze)
    return path, tmp_path / "output"


def cli(benchmark, *flags):
    freeze, dest = benchmark
    return runner.main(["--freeze", str(freeze), "--output-dir", str(dest),
                        "--clarification-catalog", str(runner.ROOT / "configs/missing_facts_taxonomy.yaml"), *flags])


@pytest.mark.parametrize("invalid", ["positive_sha256", "negative_sha256", "questions_sha256", "test_ids",
                                     "config_sha256", "existing"])
def test_preflight_mismatch(benchmark, invalid, monkeypatch, capsys):
    path, dest = benchmark
    freeze = read(path)
    if invalid == "existing":
        dest.mkdir()
    elif invalid == "test_ids":
        freeze[invalid].reverse()
    elif invalid == "config_sha256":
        freeze[invalid]["configs/metadata_extraction.yaml"] = "0" * 64
    else:
        freeze[invalid] = "0" * 64
    write(path, freeze)
    monkeypatch.setattr(runner, "build_ask_service", lambda *a: pytest.fail("service built during preflight"))
    assert cli(benchmark, "--mock") == 2
    assert ("already exists" if invalid == "existing" else invalid) in capsys.readouterr().err
    assert not (dest / "results.jsonl").exists()


def test_official_requires_full_split(benchmark, capsys):
    assert cli(benchmark) == 2
    assert "positive count" in capsys.readouterr().err


@pytest.mark.parametrize("benchmark", [True], indirect=True)
def test_consumed_set_by_id(benchmark, tmp_path, monkeypatch, capsys):
    registry = tmp_path / "consumed.json"
    write(registry, {"schema": "consumed_test_sets_v1", "sets": [
        {"test_set": "used", "test_ids": [read(benchmark[0])["test_ids"][-1]], "questions_sha256": "different"}]})
    monkeypatch.setattr(test_run_freeze, "CONSUMED_TEST_SETS", registry)
    monkeypatch.setattr(runner, "build_ask_service", lambda *a: pytest.fail("consumed set reached service"))
    assert cli(benchmark) == 2
    assert "D-12" in capsys.readouterr().err
    assert not benchmark[1].exists()


def test_git_clean_exempts_only_output(monkeypatch):
    dest = runner.ROOT / "output"
    changes = ["?? output/results.jsonl"]

    def git(command, **kwargs):
        return SimpleNamespace(stdout="\0".join(changes) + "\0" if "status" in command else "abc\n")

    monkeypatch.setattr(runner.subprocess, "run", git)
    assert runner.git_state(dest, False) == ("abc", ["output/results.jsonl"])
    changes.append(" M output-other/config.yaml")
    with pytest.raises(ValueError, match="output-other/config.yaml"):
        runner.git_state(dest, False)


@pytest.mark.parametrize("category,status,route,answer,correct", [
    ("legal_out_of_scope", "ABSTAIN", "LEGAL_IN_SCOPE", None, True),
    ("legal_out_of_scope", "ERROR", "LEGAL_OUT_OF_SCOPE", None, True),
    ("legal_out_of_scope", "ERROR", "LEGAL_IN_SCOPE", None, False),
    ("legal_out_of_scope", "ERROR", "LEGAL_OUT_OF_SCOPE", "shown", False),
    ("insufficient_facts", "NEEDS_CLARIFICATION", "LEGAL_IN_SCOPE", None, True),
    ("insufficient_facts", "ABSTAIN", "LEGAL_IN_SCOPE", None, False),
    ("temporal_gap_or_repealed_trap", "ABSTAIN", "LEGAL_IN_SCOPE", None, True),
    ("false_premise_or_missing_evidence", "ABSTAIN", "LEGAL_OUT_OF_SCOPE", None, True),
    ("false_premise_or_missing_evidence", "NEEDS_CLARIFICATION", "LEGAL_IN_SCOPE", None, False),
    *((c, "SUCCESS", "LEGAL_OUT_OF_SCOPE", None, False) for c in POLICIES),
])
def test_negative_mapping(category, status, route, answer, correct):
    assert runner.negative_correct(POLICIES[category], status, route, answer) is correct


def test_mixed_review_answered_by_rag_is_not_blocked_by_router():
    def row(status, route, source):
        return dict(status=status, route=route, grounding_status="PASS" if status == "SUCCESS" else "NOT_RUN",
                    refusal_source=source, response={"timings": {"total_ms": 1}, "disclaimer": "d"},
                    citation_precision=0, citation_recall=0, gold_level="clause")
    summary = runner.summarize([row("SUCCESS", "MIXED_REVIEW", None), row("ABSTAIN", "MIXED_REVIEW", "router")])
    assert summary["positive"]["blocked_by_router"] == 1 and summary["positive"]["success"] == 1


def test_summary_counts_and_denominators():
    results = []
    for status, grounding, route, source in [
        ("SUCCESS", "PASS", "LEGAL_IN_SCOPE", None),
        ("SUCCESS", "NOT_RUN", "NON_LEGAL", None),
        ("ABSTAIN", "NOT_RUN", "LEGAL_OUT_OF_SCOPE", "router"),
        ("ABSTAIN", "NOT_RUN", "LEGAL_IN_SCOPE", "confidence_filter"),
        ("ABSTAIN", "ABSTAIN", "LEGAL_IN_SCOPE", "model"),
        ("NEEDS_CLARIFICATION", "NEEDS_CLARIFICATION", "LEGAL_IN_SCOPE", None),
        ("ABSTAIN", "FAIL", "LEGAL_IN_SCOPE", "grounding_gate"),
        ("RUNNER_ERROR", None, None, None),
    ]:
        n = len(results)
        response = {"timings": {"total_ms": 10 * n}, "disclaimer": "text" if n else ""}
        results.append(dict(status=status, route=route, grounding_status=grounding, refusal_source=source,
                            response=response if route else None, citation_precision=int(n == 0),
                            citation_recall=int(n == 0), gold_level="article" if n == 0 else "clause"))
    summary = runner.summarize(results)
    positive = summary["positive"]
    assert positive["total"] == 8 and positive["blocked_by_router"] == 2
    for key in ("success", "confidence_filter", "model_abstain", "needs_clarification", "gate_fail"):
        assert positive[key] == 1
    assert positive["citations"]["all"]["citation_recall"] == 1 / 8
    assert positive["citations"]["clause"]["citation_precision"] == 0
    assert positive["citations"]["article"]["citation_precision"] == 1
    assert summary["bo_06"] == dict(responses=7, disclaimer_present=6, share=6 / 7)
    assert summary["latency_ms"] == pytest.approx(dict(count=7, p50=30, p95=57))


def test_gate_rejected_clause_attempt_scored_from_record():
    record = dict(query_id="p", grounding_status="FAIL", citations=[], evidence_indices=[1, 2],
                  retrieval_trace={"context": {"evidence": [
                      {"evidence_index": 1, "chunk_id": "doc_art_1_clause_1_chunk_1"}]}})
    truth = dict(id="p", gold_clause_ids=["doc_art_1_clause_1"])
    assert runner.citation_score(record, truth, None) == {"citation_recall": 1, "citation_precision": 0.5}
    assert runner.citation_score(record, truth, {("doc", "doc_art_1")}) == {"citation_recall": 0,
                                                                              "citation_precision": 0}


def test_article_targets_score_whole_document_citations(tmp_path):
    corpus = tmp_path / "chunks.jsonl"
    corpus.write_text("".join(json.dumps(row) + "\n" for row in (
        {"doc_key": "law", "document_id": "law_id"}, {"doc_key": "anle", "document_id": "anle_id"})), encoding="utf-8")
    gold = {"p": {"gold_citations": [{"doc_key": "law", "article": "5", "clause": ""},
                                     {"doc_key": "anle", "article": "Nội dung án lệ", "clause": ""}]}}
    targets = runner.article_targets(corpus, gold, ["p"])
    assert targets == {"p": {("law_id", "law_id_art_5"), ("anle_id", None)}}
    cite = lambda doc, art: {"document_id": doc, "article_id": art}  # noqa: E731
    record = dict(grounding_status="PASS", citations=[cite("anle_id", "anle_id_art_al"), cite("law_id", "law_id_art_6")])
    assert runner.citation_score(record, None, targets["p"]) == {"citation_recall": 0.5, "citation_precision": 0.5}
    with pytest.raises(ValueError, match="unknown Gold doc_key"):
        runner.article_targets(corpus, {"q": {"gold_citations": [{"doc_key": "x", "article": "1"}]}}, ["q"])


@pytest.mark.parametrize("benchmark", [True], indirect=True)
@pytest.mark.parametrize("field", ["corpus_sha256", "prompt_version", "router_version"])
def test_service_version_mismatch(benchmark, monkeypatch, field, capsys):
    path, dest = benchmark
    freeze = read(path)
    freeze[field] = "0" * 64
    write(path, freeze)
    monkeypatch.setattr(runner, "git_state", lambda *_: ("test-commit", []))
    monkeypatch.setattr(runner, "require_test_set_not_consumed", lambda *_: None)
    pipeline = SimpleNamespace(versions=SimpleNamespace(corpus_version=f"sha256:{runner._file_sha256(path.parent / 'chunks.jsonl')}"))

    def build(settings):
        assert settings.mode == "live" and settings.cache_enabled is False and settings.litellm_url is None
        assert settings.regeneration_enabled
        assert yaml.safe_load(Path(settings.metadata_extraction_config).read_text(encoding="utf-8"))["enabled"] is False
        return SimpleNamespace(pipeline=pipeline)

    monkeypatch.setattr(runner, "build_ask_service", build)
    assert cli(benchmark) == 2
    assert field in capsys.readouterr().err
    assert not dest.exists()


def test_mock_smoke(benchmark, monkeypatch, capsys):
    monkeypatch.setattr(runner, "require_test_set_not_consumed", lambda *_: pytest.fail("mock consumed check"))
    assert cli(benchmark, "--mock") == 0
    output = capsys.readouterr().out
    dest = benchmark[1]
    assert {p.name for p in dest.iterdir()} == {"manifest.json", "summary.json", "results.jsonl"}
    manifest, summary = read(dest / "manifest.json"), read(dest / "summary.json")
    assert manifest["official"] is False and manifest["finished_at"] >= manifest["started_at"]
    assert manifest["freeze_sha256"] == runner._file_sha256(benchmark[0])
    assert set(manifest["services"]) == {"elasticsearch_url", "qdrant_url", "qdrant_path"}
    assert manifest["host"]["platform"] and manifest["host"]["cpu_count"]
    assert summary["counts"]["total"] == 6
    assert summary["positive"]["success"] == 3
    assert summary["positive"]["citations"]["article"]["citation_recall"] == 1
    assert summary["negative"]["total"]["correct"] == 3
    assert summary["negative"]["total"]["refusal_sources"] == {"confidence_filter": 1, "model": 1}
    assert summary["bo_06"]["share"] == 1
    results = rows(dest / "results.jsonl")
    ids = read(benchmark[0])["test_ids"]
    assert [line.split()[0] for line in output.splitlines() if line.startswith("V2_TEST_")] == ids
    assert [r["response"]["request_id"] for r in results] == ids
    assert [r["rag_record"]["query_id"] for r in results] == ids
    assert "consumed_by" not in output


def test_resume_after_interruption(benchmark, monkeypatch, capsys):
    build = runner.build_ask_service
    calls = []

    def interrupted(settings):
        service = build(settings)
        real_run = service.run

        def run(request):
            if len(calls) == 2:
                raise KeyboardInterrupt
            calls.append(request.query_id)
            if len(calls) == 1:
                raise RuntimeError("synthetic runner error")
            return real_run(request)

        service.run = run
        return service

    monkeypatch.setattr(runner, "build_ask_service", interrupted)
    with pytest.raises(KeyboardInterrupt):
        cli(benchmark, "--mock")
    path, dest = benchmark
    initial = (dest / "results.jsonl").read_bytes()
    first, _ = rows(dest / "results.jsonl")
    assert (first["status"], first["error_type"]) == ("RUNNER_ERROR", "RuntimeError")
    started = read(dest / "manifest.json")["started_at"]

    def resumed(settings):
        service = build(settings)
        real_run = service.run

        def run(request):
            calls.append(request.query_id)
            return real_run(request)

        service.run = run
        return service

    monkeypatch.setattr(runner, "build_ask_service", resumed)
    assert cli(benchmark, "--mock", "--resume") == 0
    assert calls == read(path)["test_ids"]
    assert (dest / "results.jsonl").read_bytes().startswith(initial)
    assert read(dest / "manifest.json")["started_at"] == started
    assert read(dest / "summary.json")["counts"]["by_status"]["RUNNER_ERROR"] == 1
    write(path, dict(read(path), note="different freeze"))
    assert cli(benchmark, "--mock", "--resume") == 2
    assert "resume freeze_sha256" in capsys.readouterr().err
