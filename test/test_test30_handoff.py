"""Synthetic-only handoff checks. Never open official answers or assign reviewer scores."""
import copy
import hashlib
from pathlib import Path
import subprocess

import pytest

from scripts import check_test30_handoff as checker

pytestmark = pytest.mark.req("FR2.10-AC1")


def rows(controlled=True):
    queries = [{"id": "SYNTHETIC_1", "question": "Synthetic question", "as_of_date": "2020-01-01"}]
    result = {"query_id": queries[0]["id"], "as_of_date": queries[0]["as_of_date"],
              "query" if controlled else "question": queries[0]["question"],
              "answer": "SYNTHETIC_PRIVATE_ANSWER", "model": "qwen2.5:7b",
              "prompt_version": "v1.2_controlled_rag" if controlled else "v1.2_zero_shot",
              "truncated": False}
    if controlled:
        result.update(grounding_status="PASS", retrieval_trace={"rerank_top_k": 5,
            "candidates": [{"chunk_id": f"C{i}", "rank": i, "reranker_score": 0.5} for i in range(1, 6)]})
        return queries, [{"query_id": result["query_id"], "as_of_date": result["as_of_date"], "status": "SUCCESS", "result": result}]
    return queries, [result]


def test_acceptance_reports_trace_gaps_without_claiming_quality():
    queries, records = rows()
    report = checker.verify_rows(records, queries, controlled=True)
    assert report["records"] == 1 and report["gate"] == {"PASS": 1}
    assert report["trace_field_gaps"] == {"corpus_version": 1, "retrieval_config_version": 1, "filters": 1}
    assert report["candidate_trace_rows_missing_contract_fields"] == 5
    assert "SYNTHETIC_PRIVATE_ANSWER" not in str(report)


@pytest.mark.parametrize("field,value,error", [
    ("as_of_date", "2021-01-01", "QUERY_DATE_MISMATCH"),
    ("query", "Changed question", "QUERY_TEXT_MISMATCH"),
    ("truncated", True, "TRUNCATED_OUTPUT"),
    ("model", "wrong-model", "MODEL_MISMATCH"),
    ("prompt_version", "v1.3", "PROMPT_MISMATCH"),
    ("mock", True, "MOCK_OUTPUT"),
    ("answer", "", "ANSWER_MISSING"),
])
def test_rejects_mismatch_instead_of_fixing_input(field, value, error):
    queries, records = rows()
    records[0]["result"][field] = value
    original = copy.deepcopy(records)
    with pytest.raises(ValueError, match=error):
        checker.verify_rows(records, queries, controlled=True)
    assert records == original


def test_rejects_missing_duplicate_and_failed_records():
    queries, records = rows()
    for broken in ([], records + records):
        with pytest.raises(ValueError, match="QUERY_IDS_MISMATCH"):
            checker.verify_rows(broken, queries, controlled=True)
    records[0]["status"] = "ERROR"
    with pytest.raises(ValueError, match="RUN_B_TECHNICAL_ERROR"):
        checker.verify_rows(records, queries, controlled=True)


def test_zero_shot_does_not_claim_gate_pass():
    queries, records = rows(controlled=False)
    report = checker.verify_rows(records, queries, controlled=False)
    assert "gate" not in report


def test_checksums_require_exact_eol_and_complete_file_set(tmp_path):
    checksums = []
    for name in sorted(checker.FILES):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'{"synthetic":true}\r\n' if name.endswith("/run_manifest.json") else b'{"synthetic":true}\n')
        checksums.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + Path(name).relative_to("evaluation/results/test").as_posix())
    source = tmp_path / "reports/week12/test30/checksums.sha256"
    source.parent.mkdir(parents=True)
    source.write_text("\n".join(checksums) + "\n", encoding="utf-8")
    assert len(checker.verify_checksums(tmp_path)) == 5
    target = tmp_path / checker.RUN_B / "run_manifest.json"
    original = target.read_bytes()
    target.write_bytes(original.replace(b"\r\n", b"\n"))
    with pytest.raises(ValueError, match="CHECKSUM_MISMATCH_CHECK_EOL_ATTRIBUTES"):
        checker.verify_checksums(tmp_path)
    assert target.read_bytes() != original  # Checker must never repair artifact bytes.
    target.write_bytes(original)
    source.write_text("\n".join(checksums[:-1]), encoding="utf-8")
    with pytest.raises(ValueError, match="CHECKSUM_FILE_SET_INCOMPLETE"):
        checker.verify_checksums(tmp_path)


def test_report_refuses_overwrite_and_never_prints_exception_details(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(checker, "verify", lambda root: {"status": "SYNTHETIC"})
    report = tmp_path / "receipt.json"
    assert checker.main(["--report", str(report)]) == 0
    original = report.read_bytes()
    assert checker.main(["--report", str(report)]) == 1
    assert report.read_bytes() == original
    def broken(root):
        raise ValueError("SYNTHETIC_PRIVATE_ANSWER")
    monkeypatch.setattr(checker, "verify", broken)
    assert checker.main([]) == 1
    assert "SYNTHETIC_PRIVATE_ANSWER" not in capsys.readouterr().err


@pytest.mark.parametrize("candidates", [None, "12345", {str(i): {} for i in range(5)}, [1] * 5])
def test_candidates_must_be_a_list_of_objects(candidates):
    queries, records = rows()
    records[0]["result"]["retrieval_trace"]["candidates"] = candidates
    with pytest.raises(ValueError, match="TOP5_TRACE_MISMATCH"):
        checker.verify_rows(records, queries, controlled=True)


def test_shallow_history_fails_closed_without_printing_git_errors(tmp_path, monkeypatch, capsys):
    def unavailable(*args, **kwargs):
        assert kwargs["stderr"] == subprocess.DEVNULL
        raise subprocess.CalledProcessError(128, args[0], stderr=b"PRIVATE_SOURCE_TEXT")

    monkeypatch.setattr(checker.subprocess, "check_output", unavailable)
    with pytest.raises(ValueError, match="RUN_HISTORY_UNAVAILABLE_FETCH_FULL_HISTORY"):
        checker.historical_input(tmp_path, "a" * 40, "synthetic.json")
    monkeypatch.setattr(checker, "verify", lambda root: checker.historical_input(root, "a" * 40, "synthetic.json"))
    assert checker.main([]) == 1
    err = capsys.readouterr().err
    assert "RUN_HISTORY_UNAVAILABLE_FETCH_FULL_HISTORY" in err
    assert "PRIVATE_SOURCE_TEXT" not in err


def test_main_only_prints_allowlisted_codes(monkeypatch, capsys):
    def mismatch(root):
        raise ValueError("QUERY_DATE_MISMATCH")

    monkeypatch.setattr(checker, "verify", mismatch)
    assert checker.main([]) == 1
    assert capsys.readouterr().err.strip() == "HANDOFF CHECK FAILED: QUERY_DATE_MISMATCH"
