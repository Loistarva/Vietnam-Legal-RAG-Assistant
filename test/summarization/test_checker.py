"""Synthetic artifact mutations, never overwrite or alter the real Test inputs."""
import json

import pytest

from scripts.run_judgment_summarization import verify_run
from summarization.manifest import canonical_hash
from model_gateway.run_metadata import sha256_file
from test.summarization.test_manifest import manifest

pytestmark = pytest.mark.req("NFR10.4")


def package(tmp_path):
    # Fixture contains an error-only Dev record: it cannot be used as model evidence.
    m = manifest()
    m.update(official=False, complete=True, split="Dev", experiment="C", dataset_ids=["SYNTHETIC_1"],
             dataset_ids_hash=canonical_hash(["SYNTHETIC_1"]), source_hashes={"SYNTHETIC_1": "a" * 64})
    row = {"id": "SYNTHETIC_1", "source_sha256": "a" * 64, "error_code": "LLM_TIMEOUT"}
    (tmp_path / "run_manifest.json").write_text(json.dumps(m), encoding="utf-8")
    for name in ("results.jsonl", "errors.jsonl"):
        (tmp_path / name).write_text(json.dumps(row) + "\n", encoding="utf-8")
    checksums = {name: sha256_file(tmp_path / name) for name in ("run_manifest.json", "results.jsonl", "errors.jsonl")}
    (tmp_path / "SHA256SUMS.json").write_text(json.dumps(checksums), encoding="utf-8")
    return m


def test_checker_accepts_valid_error_record_and_keeps_denominator(tmp_path):
    package(tmp_path)
    _, records = verify_run(tmp_path)
    assert records[0]["id"] == "SYNTHETIC_1"


@pytest.mark.parametrize("name", ["run_manifest.json", "results.jsonl", "errors.jsonl"])
def test_checker_rejects_output_hash_drift(tmp_path, name):
    package(tmp_path)
    with (tmp_path / name).open("a", encoding="utf-8") as f:
        f.write(" ")
    with pytest.raises(ValueError, match="hash"):
        verify_run(tmp_path)


def test_checker_rejects_incomplete_id_set_even_with_fresh_checksums(tmp_path):
    m = package(tmp_path)
    m["dataset_ids"] = ["SYNTHETIC_1", "SYNTHETIC_2"]
    m["dataset_ids_hash"] = canonical_hash(m["dataset_ids"])
    m["source_hashes"]["SYNTHETIC_2"] = "b" * 64
    (tmp_path / "run_manifest.json").write_text(json.dumps(m), encoding="utf-8")
    checksums = {name: sha256_file(tmp_path / name) for name in ("run_manifest.json", "results.jsonl", "errors.jsonl")}
    (tmp_path / "SHA256SUMS.json").write_text(json.dumps(checksums), encoding="utf-8")
    with pytest.raises(ValueError, match="Incomplete"):
        verify_run(tmp_path)
