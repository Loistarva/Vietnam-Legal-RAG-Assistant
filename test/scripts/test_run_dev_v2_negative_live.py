"""Offline regression tests for BO-04 Dev measurement and the D-12 guard."""
from datetime import datetime
import hashlib
import json
import re
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from evaluation import test_run_freeze
from scripts import run_dev_v2_negative_live as runner

pytestmark = pytest.mark.req("D-22")

FIXTURES = [
    (1, "legal_out_of_scope", "policy_abstention", "abstain"),
    (2, "insufficient_facts", "clarification", "clarify_facts"),
    (3, "temporal_gap_or_repealed_trap", "insufficient_evidence_abstention", "empty"),
    (6, "false_premise_or_missing_evidence", "insufficient_evidence_abstention", "clarify_facts"),
    (5, "insufficient_facts", "clarification", "low"),
    (4, "false_premise_or_missing_evidence", "insufficient_evidence_abstention", "abstain"),
]


def write_rows(path, rows):
    lines = [json.dumps(row, ensure_ascii=False) for row in rows]
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))


def read_rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def read_json(path):
    return json.loads(path.read_bytes())


@pytest.fixture
def benchmark(tmp_path, monkeypatch):
    path = tmp_path / "dev_negative.jsonl"
    write_rows(path, [
        dict(id=f"V2_DEV_NEG_{i:03d}", as_of_date="2026-12-01", negative_category=category,
             expected_policy=policy, question=f"Điều kiện kết hôn là gì? [mock:{marker}]")
        for i, category, policy, marker in FIXTURES
    ])
    monkeypatch.setattr(runner, "git_state", lambda dest, mock: ("a" * 40, ["agent/router/example.py"]))
    return path, tmp_path / "output"


def cli(benchmark, *flags):
    path, dest = benchmark
    return runner.main(["--dev-negative", str(path), "--output-dir", str(dest), "--mock", *flags])


@pytest.mark.req("FR3.4-AC1")
@pytest.mark.req("FR3.4-AC2")
@pytest.mark.req("FR3.4-AC5")
@pytest.mark.req("FR1.4-AC3")
def test_bo_04_report(benchmark, capsys, monkeypatch):
    path, dest = benchmark
    monkeypatch.setenv("ELASTICSEARCH_URL", "http://mock.invalid:9200")
    assert cli(benchmark, "--qdrant-path", "fixture-index", "--metadata-extraction", "off") == 0
    assert {p.name for p in dest.iterdir()} == {"results.jsonl", "manifest.json", "summary.json"}
    rows = read_rows(dest / "results.jsonl")
    assert [row["query_id"] for row in rows] == [item["id"] for item in read_rows(path)]
    for row in rows:
        assert set(row) == {
            "query_id", "response", "rag_record", "status", "route", "grounding_status",
            "refusal_source", "negative_category", "expected_policy", "correct",
        }
        assert row["response"]["request_id"] == row["query_id"]
    summary = read_json(dest / "summary.json")
    official = runner.summarize(rows)
    for key in ("negative", "counts", "bo_06", "latency_ms"):
        assert summary[key] == official[key]
    assert summary["bo_04"] == {
        "out_of_scope": dict(count=1, correct=1, rate=1.0, target=0.9, meets_target=True),
        "no_evidence": dict(count=3, correct=2, rate=2/3, target=0.8, meets_target=False),
        "insufficient_facts": dict(count=2, correct=1, rate=0.5, target=0.7, meets_target=False),
    }
    assert summary["wrong_ids"] == ["V2_DEV_NEG_005", "V2_DEV_NEG_006"]
    manifest = read_json(dest / "manifest.json")
    catalog = runner.ROOT / runner.CATALOG
    assert manifest["mock"] is True
    assert manifest["git_commit"] == "a" * 40
    assert manifest["git_dirty_paths"] == ["agent/router/example.py"]
    assert manifest["input_path"] == str(path)
    assert manifest["input_sha256"] == hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    assert manifest["router_version"] == runner.CLASSIFIER_VERSION
    assert manifest["prompt_version"] == runner.OFFICIAL_PROMPT_B_VERSION
    assert manifest["clarification_catalog"] == str(catalog)
    assert manifest["clarification_catalog_sha256"] == runner._file_sha256(catalog)
    assert manifest["metadata_extraction"] == "off"
    assert manifest["services"]["elasticsearch_url"] == "http://mock.invalid:9200"
    assert manifest["services"]["qdrant_path"] == "fixture-index"
    assert "qdrant_url" in manifest["services"]
    assert all(manifest["host"][key] for key in ("platform", "python", "cpu_count"))
    assert datetime.fromisoformat(manifest["started_at"]) <= datetime.fromisoformat(manifest["finished_at"])
    output = capsys.readouterr().out.splitlines()
    assert json.loads(output[-1]) == summary["bo_04"]
    for line, row in zip(output[:-1], rows, strict=True):
        assert re.fullmatch(rf"{row['query_id']} {row['status']} [0-9]+\.[0-9]{{2}}s", line)


def test_ids_subset(benchmark):
    _, dest = benchmark
    ids = ["V2_DEV_NEG_003", "V2_DEV_NEG_006"]
    assert cli(benchmark, "--ids", ",".join(ids)) == 0
    assert [row["query_id"] for row in read_rows(dest / "results.jsonl")] == ids
    summary = read_json(dest / "summary.json")
    assert summary["counts"]["total"] == 2
    assert summary["bo_04"]["out_of_scope"] == dict(count=0, correct=0, rate=None, target=0.9, meets_target=False)
    assert read_json(dest / "manifest.json")["metadata_extraction"] == "config"


def test_resume_after_crash(benchmark, monkeypatch):
    path, dest = benchmark
    original = runner.run_question
    calls = []

    def interrupt(service, item, truth, articles):
        if calls:
            raise KeyboardInterrupt
        calls.append(item["id"])
        return original(service, item, truth, articles)

    monkeypatch.setattr(runner, "run_question", interrupt)
    with pytest.raises(KeyboardInterrupt):
        cli(benchmark)
    results = dest / "results.jsonl"
    first_line = results.read_bytes()
    assert len(read_rows(results)) == 1
    started = read_json(dest / "manifest.json")["started_at"]
    # Simulate a crash in the middle of the next JSONL append.
    with results.open("ab") as stream:
        stream.write(b'{"query_id":"V2_')

    resumed = Mock(wraps=original)
    monkeypatch.setattr(runner, "run_question", resumed)
    assert cli(benchmark, "--resume") == 0
    ids = [item["id"] for item in read_rows(path)]
    assert [call.args[1]["id"] for call in resumed.call_args_list] == ids[1:]
    assert results.read_bytes().startswith(first_line)
    assert [row["query_id"] for row in read_rows(results)] == ids
    assert read_json(dest / "summary.json")["counts"]["total"] == len(ids)
    manifest = read_json(dest / "manifest.json")
    assert manifest["started_at"] == started and manifest["finished_at"] >= started


@pytest.mark.parametrize("field", ["input_sha256", "mock", "git_commit"])
def test_resume_rejects_mismatch(benchmark, field, capsys):
    path, dest = benchmark
    assert cli(benchmark, "--ids", "V2_DEV_NEG_001") == 0
    if field == "input_sha256":
        rows = read_rows(path)
        rows[-1]["question"] += "?"
        write_rows(path, rows)
    else:
        manifest = read_json(dest / "manifest.json")
        manifest[field] = False if field == "mock" else "b" * 40
        (dest / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    before = {p.name: p.read_bytes() for p in dest.iterdir()}
    assert cli(benchmark, "--resume") == 2
    assert field in capsys.readouterr().err
    assert {p.name: p.read_bytes() for p in dest.iterdir()} == before


@pytest.mark.parametrize(("case", "message"), [
    ("existing", "already exists"), ("contains_repo", "contain the repository"),
    ("missing_manifest", "manifest.json"), ("wrong_id", "id"), ("duplicate", "id"),
    ("missing_date", "as_of_date"), ("wrong_policy", "expected_policy"),
    ("unknown_selection", "--ids"), ("duplicate_selection", "--ids"),
])
def test_preflight_errors(benchmark, monkeypatch, capsys, case, message):
    path, dest = benchmark
    rows = read_rows(path)
    flags = []
    if case in ("existing", "missing_manifest"):
        dest.mkdir()
        if case == "missing_manifest":
            flags = ["--resume"]
    elif case == "contains_repo":
        monkeypatch.setattr(runner, "ROOT", dest / "repo")
    elif case == "unknown_selection":
        flags = ["--ids", "V2_DEV_NEG_099"]
    elif case == "duplicate_selection":
        flags = ["--ids", "V2_DEV_NEG_001,V2_DEV_NEG_001"]
    else:
        if case == "wrong_id":
            rows[-1]["id"] = "V2_DEV_POS_006"
        elif case == "duplicate":
            rows[-1]["id"] = rows[0]["id"]
        elif case == "missing_date":
            del rows[-1]["as_of_date"]
        elif case == "wrong_policy":
            rows[-1]["expected_policy"] = "clarification"
        write_rows(path, rows)
        flags = ["--ids", rows[0]["id"]]
    assert cli(benchmark, *flags) == 2
    assert message in capsys.readouterr().err
    assert not dest.exists() or not list(dest.iterdir())


@pytest.mark.req("D-12")
def test_consumed_id_outside_selection(benchmark, monkeypatch, capsys):
    path, dest = benchmark
    registry = path.with_name("consumed_test_sets.json")
    entry = dict(test_set="fixture", questions_sha256="a" * 64, test_ids=["V2_DEV_NEG_006"])
    registry.write_text(json.dumps(dict(schema="consumed_test_sets_v1", sets=[entry])), encoding="utf-8")
    monkeypatch.setattr(test_run_freeze, "CONSUMED_TEST_SETS", registry)
    assert cli(benchmark, "--ids", "V2_DEV_NEG_001") == 2
    assert "D-12" in capsys.readouterr().err
    assert not dest.exists()


def test_question_exception_is_scored_and_run_continues(benchmark, monkeypatch):
    build = runner.build_service

    def flaky_service(*args):
        service = build(*args)

        def run(request):
            if request.query_id == "V2_DEV_NEG_001":
                raise RuntimeError("fixture failure")
            return service.run(request)

        return SimpleNamespace(run=run)

    monkeypatch.setattr(runner, "build_service", flaky_service)
    assert cli(benchmark, "--ids", "V2_DEV_NEG_001,V2_DEV_NEG_002") == 0
    first, second = read_rows(benchmark[1] / "results.jsonl")
    assert first["status"] == "RUNNER_ERROR" and first["error_type"] == "RuntimeError"
    assert second["status"] == "NEEDS_CLARIFICATION"
    assert read_json(benchmark[1] / "summary.json")["wrong_ids"] == [first["query_id"]]
