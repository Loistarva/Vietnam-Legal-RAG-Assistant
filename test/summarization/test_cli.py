"""Exercise the handoff CLI offline; fixtures are never live model evidence."""
import json
import re

import pytest

from scripts import run_judgment_summarization as cli
from summarization.parser import sha256
from test.summarization.test_checker import package

pytestmark = pytest.mark.req("NFR10.4")


def test_summary_requirement_markers_reference_srs_ids(request):
    """The full CI collection must reject invented FR10/NFR10 requirement IDs."""
    source = (cli.ROOT / "docs/SRS.md").read_text(encoding="utf-8")
    known = set(re.findall(r"\b(?:FR10|NFR10)\.\d+(?:-AC\d+)?\b", source))
    invalid = []
    for item in request.session.items:
        for marker in item.iter_markers("req"):
            for code in marker.args:
                if isinstance(code, str) and code.startswith(("FR10", "NFR10")) and code not in known:
                    invalid.append((item.nodeid, code))
    assert not invalid, f"Unknown summary requirement markers: {invalid}"


def dataset(tmp_path):
    documents = []
    for split in ("Dev", "Test"):
        source = tmp_path / f"{split}.txt"
        source.write_text(f"Synthetic {split} input, not benchmark data", encoding="utf-8")
        documents.append({"id": split.upper() + "_001", "split": split,
                          "path": source.name, "media_type": "text/plain",
                          "sha256": sha256(source.read_bytes())})
    target = tmp_path / "dataset.json"
    target.write_text(json.dumps({"dataset_version": "synthetic_cli_v1", "documents": documents}),
                      encoding="utf-8")
    return target


def arguments(path):
    return ["--dataset", str(path), "--model-digest", "synthetic-expected-digest",
            "--ollama-version", "synthetic-version"]


def forbid_gateway(*args, **kwargs):
    pytest.fail("Offline preflight must not construct/probe a live gateway")


def test_preflight_produces_unapproved_template_without_model(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.QwenGateway, "__init__", forbid_gateway)
    assert cli.main(["preflight", *arguments(dataset(tmp_path))]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "INPUTS_VALID_NOT_MODEL_VERIFIED"
    template = output["freeze_template"]
    assert template["approved_by"] is None and template["gold_sha256"] is None
    assert template["server_num_ctx"] is None and template["token_counter_verified"] is False
    assert set(template["frozen"]["source_hashes"]) == {"DEV_001"}


def test_test_execution_requires_official_before_creating_output(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.QwenGateway, "__init__", forbid_gateway)
    output = tmp_path / "not_created"
    assert cli.main(["run", *arguments(dataset(tmp_path)), "--split", "Test",
                     "--output", str(output)]) == 1
    assert not output.exists()
    assert "FREEZE_INVALID" in capsys.readouterr().err


def test_official_preflight_does_not_approve_incomplete_dataset(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.QwenGateway, "__init__", forbid_gateway)
    assert cli.main(["preflight", *arguments(dataset(tmp_path)), "--split", "Test", "--official"]) == 1
    output = capsys.readouterr()
    assert "FREEZE_INVALID" in output.err and "INPUTS_VALID" not in output.out


def test_verify_and_evaluate_cli_preserve_failed_document_denominator(tmp_path, capsys):
    package(tmp_path)
    assert cli.main(["verify", str(tmp_path)]) == 0
    assert "VERIFY PASSED" in capsys.readouterr().out
    review = {"id": "SYNTHETIC_1", "total_claims": 0, "supported_claims": 0,
              "gold_critical": 2, "omitted_critical": 2, "gold_decisions": 1,
              "covered_decisions": 0, "all_decisions_exact": False, "expert_scores": [1] * 5}
    reviews = tmp_path / "reviews.json"
    reviews.write_text(json.dumps([review]), encoding="utf-8")
    assert cli.main(["evaluate", str(tmp_path), "--reviews", str(reviews)]) == 0
    metrics = json.loads(capsys.readouterr().out)
    assert metrics["total_documents"] == 1 and metrics["acceptance_rate"] == 0
    assert metrics["critical_omission_all_test"] == 100
    assert metrics["quality_target_met"] is False
    assert metrics["provenance"]["gold_sha256"] is None


def test_cli_rejects_corruption_without_printing_source(tmp_path, capsys):
    package(tmp_path)
    with (tmp_path / "results.jsonl").open("a", encoding="utf-8") as stream:
        stream.write("PRIVATE_SYNTHETIC_SOURCE")
    assert cli.main(["verify", str(tmp_path)]) == 1
    output = capsys.readouterr()
    assert "HASH_MISMATCH" in output.err
    assert "PRIVATE_SYNTHETIC_SOURCE" not in output.err + output.out
