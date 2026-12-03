"""Synthetic-only FR9.6 regressions; never open official answers or score them."""
import copy
import csv
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from scripts import prepare_test30_blind_scoring as packet

pytestmark = pytest.mark.req("FR9.6")


@pytest.fixture
def inputs():
    queries = [{"id": "SYNTHETIC", "question": "Synthetic?", "as_of_date": "2020-01-01"}]
    gold = {"SYNTHETIC": {"id": "SYNTHETIC", "answer": "Gold", "explanation": "Source reason", "gold_context_ids": ["C1"],
                          "citations": [{"document_id": "DOC", "article": "1", "source_url": "https://example.org"}]}}
    chunks = {"C1": {"document_id": "DOC", "chunk_text": "Nguồn giả lập <>&\nDòng hai"}}
    run_a = {"SYNTHETIC": {"answer": "=Literal answer A\r\nLine 2\nDòng ba"}}
    run_b = {"SYNTHETIC": {"answer": "Câu trả lời B", "citations": [{"chunk_id": "C1", "evidence_index": 1}]}}
    return queries, gold, chunks, run_a, run_b


def test_form_has_no_structured_citations_or_run_metadata(inputs):
    original = copy.deepcopy(inputs)
    forms, key = packet.make_forms(*inputs, 42)
    assert inputs == original
    assert len(forms) == len(key) == len({r["Blind ID"] for r in forms}) == 2
    assert {r["Answer"] for r in forms} == {r["SYNTHETIC"]["answer"] for r in inputs[3:]}
    assert all(list(r) == packet.FIELDS and all(r[f] == "" for f in packet.SCORE_FIELDS) for r in forms)
    assert all(not ({"run", "query_id", "model", "seed", "Citations", "answer_sha256"} & set(r)) for r in forms)
    assert {r["run"] for r in key} == {"A", "B"}
    assert forms[0]["Gold Sources"] == forms[1]["Gold Sources"]
    assert all(r["As of Date"] == "2020-01-01" for r in forms)


def test_seed_recreates_packet_and_new_seed_changes_ids(inputs):
    assert packet.make_forms(*inputs, 42) == packet.make_forms(*inputs, 42)
    assert packet.make_forms(*inputs, 42) != packet.make_forms(*inputs, 43)


def test_duplicate_id_raises_even_without_assertions(inputs, monkeypatch):
    monkeypatch.setattr(packet.random.Random, "getrandbits", lambda self, n: 1)
    with pytest.raises(ValueError, match="DUPLICATE_BLIND_ID"):
        packet.make_forms(*inputs, 42)


def make_csv(path, matrix):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream, delimiter=";", lineterminator="\n").writerows(matrix)


def test_xlsx_has_all_columns_dates_and_exact_unicode_newlines_blanks(tmp_path, inputs):
    forms, _ = packet.make_forms(*inputs, 42)
    matrix = [packet.FIELDS, *[[r[f] for f in packet.FIELDS] for r in forms]]
    csv_path, xlsx = tmp_path / "packet.csv", tmp_path / "packet.xlsx"
    make_csv(csv_path, matrix)
    packet.write_xlsx(xlsx, matrix)
    assert packet.verify_csv_xlsx(csv_path, xlsx)
    with ZipFile(xlsx) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
        assert 'r="C1"' in sheet and 'r="C2"' in sheet
        assert "As of Date" in sheet and "2020-01-01" in sheet
        assert "<f>" not in sheet  # Leading '=' remains text.
        assert "sharedStrings" not in " ".join(archive.namelist())


@pytest.mark.parametrize("corrupt", ["date", "header", "missing_column", "answer", "blank"])
def test_parity_rejects_any_changed_cell_or_missing_date_column(tmp_path, inputs, corrupt):
    forms, _ = packet.make_forms(*inputs, 42)
    matrix = [list(packet.FIELDS), *[[r[f] for f in packet.FIELDS] for r in forms]]
    csv_path, xlsx = tmp_path / "packet.csv", tmp_path / "packet.xlsx"
    make_csv(csv_path, matrix)
    if corrupt == "missing_column":
        matrix = [row[:2] + row[3:] for row in matrix]
    elif corrupt == "header":
        matrix[0][2] = "Wrong header"
    else:
        matrix[1][{"date": 2, "answer": 7, "blank": 8}[corrupt]] = "WRONG"
    packet.write_xlsx(xlsx, matrix)
    with pytest.raises(ValueError, match="CSV_XLSX_MISMATCH"):
        packet.verify_csv_xlsx(csv_path, xlsx)


def test_excel_cell_limit_is_not_silently_truncated(tmp_path):
    with pytest.raises(ValueError, match="XLSX_CELL_TOO_LONG"):
        packet.write_xlsx(tmp_path / "too_long.xlsx", [["Header"], ["x" * 32768]])


def test_paths_must_be_ignored_and_not_tracked(tmp_path, monkeypatch):
    monkeypatch.setattr(packet.subprocess, "check_output", lambda *a, **k: b"")
    monkeypatch.setattr(packet.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1))
    with pytest.raises(ValueError, match="PACKET_PATH_MUST_BE_IGNORED"):
        packet.require_ignored_directory(tmp_path, tmp_path / "public")
    monkeypatch.setattr(packet.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0))
    assert packet.require_ignored_directory(tmp_path, tmp_path / ".local/key") == tmp_path / ".local/key"
    monkeypatch.setattr(packet.subprocess, "check_output", lambda *a, **k: b"tracked-file")
    with pytest.raises(ValueError, match="PACKET_PATH_MUST_BE_IGNORED"):
        packet.require_ignored_directory(tmp_path, tmp_path / ".local/key")
    with pytest.raises(ValueError, match="PACKET_PATH_MUST_BE_IGNORED"):
        packet.require_ignored_directory(tmp_path, tmp_path.parent / "outside")


def test_prepare_writes_both_files_manifest_and_private_key(tmp_path, inputs, monkeypatch):
    queries, gold, chunks, run_a, run_b = inputs
    documents = {
        "queries_test.json": queries, "ground_truth.json": list(gold.values()),
        "test_gold_freeze.json": {"sha256": packet._canonical_sha256({"questions": queries, "test_ground_truth": list(gold.values())})},
    }
    monkeypatch.setattr(packet, "read_json", lambda p: documents[p.name])
    monkeypatch.setattr(packet, "verify", lambda root: {"checksums": {"synthetic": "a" * 64}})
    monkeypatch.setattr(packet, "reconstruct_contexts", lambda *a: {"SYNTHETIC": {"synthetic_context": True}})
    monkeypatch.setattr(packet, "require_ignored_directory", lambda root, path: path)
    monkeypatch.setattr(packet.subprocess, "check_output", lambda *a, **k: "f" * 40)
    for path, rows in [
        ("data/chunking_output/chunks.jsonl", [{"chunk_id": "C1", **chunks["C1"]}]),
        (packet.RUN_A + "/20261128_zero_shot_qwen25_test30.jsonl", [{"query_id": "SYNTHETIC", **run_a["SYNTHETIC"]}]),
        (packet.RUN_B + "/results.jsonl", [{"query_id": "SYNTHETIC", "result": run_b["SYNTHETIC"]}]),
    ]:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    output, private = tmp_path / "packet", tmp_path / "key"
    manifest = packet.prepare(tmp_path, output, private, preparer="Synthetic coordinator", independent=True)
    assert manifest["preparer"] == "Synthetic coordinator" and manifest["independent_preparer"] is True
    assert manifest["columns"] == packet.FIELDS and manifest["csv_xlsx_values_verified"] is True
    assert manifest["xlsx_sha256"] == packet.digest(output / "test30_blind_scoring_v2.xlsx")
    assert manifest["csv_sha256"] == packet.digest(output / "test30_blind_scoring_v2.csv")
    assert manifest["official_scoring_complete"] is False
    key = json.loads((private / "mapping.json").read_text(encoding="utf-8"))
    assert len(key["mapping"]) == 2 and "contexts" in key and "structured_citations_b" in key
    assert "seed" not in manifest and "mapping" not in manifest and "contexts" not in manifest
    before = (private / "mapping.json").read_bytes()
    with pytest.raises(FileExistsError, match="REFUSE_OVERWRITE"):
        packet.prepare(tmp_path, output, private, preparer="Other")
    assert (private / "mapping.json").read_bytes() == before


def test_overlap_and_missing_preparer_fail_before_reading_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(packet, "require_ignored_directory", lambda root, path: path)
    with pytest.raises(ValueError, match="PREPARER_REQUIRED"):
        packet.prepare(tmp_path, tmp_path / "packet", tmp_path / "key", preparer=" ")
    with pytest.raises(ValueError, match="PRIVATE_AND_PACKET_PATHS_OVERLAP"):
        packet.prepare(tmp_path, tmp_path / "packet", tmp_path / "packet/key", preparer="Coordinator")


@pytest.mark.parametrize("mode", ["match", "mismatch", "missing", "gateway"])
def test_reconstruct_contexts_requires_original_hash_and_never_generates(tmp_path, monkeypatch, mode):
    from generation import prompt_builder
    from orchestration import rag_pipeline

    monkeypatch.setattr(prompt_builder, "build_controlled_rag_prompt", lambda payload: "synthetic prompt")
    monkeypatch.setattr(prompt_builder, "get_prompt_hash", lambda text: "expected")
    payload = SimpleNamespace(query_id="Q1", model_dump=lambda **k: {"query_id": "Q1"})

    class Pipeline:
        def run(self, query_id, **kwargs):
            if mode == "gateway":
                self.generator.generate()
            if query_id == "Q1" and mode != "missing":
                self.prompt_builder(payload)
            return SimpleNamespace(record=SimpleNamespace(llm_calls=0))

    pipeline = Pipeline()

    def build(**kwargs):
        pipeline.generator = kwargs["generator"]
        return pipeline

    monkeypatch.setattr(rag_pipeline, "build_pipeline", build)
    queries = [{"id": name, "question": "Synthetic?", "as_of_date": "2020-01-01"} for name in ("Q1", "Q2")]
    run_b = {"Q1": {"llm_calls": 1, "retrieval_trace": {"prompt_sha256": "wrong" if mode == "mismatch" else "expected"}},
             "Q2": {"llm_calls": 0}}
    if mode == "match":
        contexts = packet.reconstruct_contexts(tmp_path, queries, run_b)
        assert set(contexts) == {"Q1"} and contexts["Q1"]["prompt_hash_verified"] is True
    else:
        error, code = (AssertionError, "MODEL_CALL_FORBIDDEN") if mode == "gateway" else (
            ValueError, "RECONSTRUCTED_PROMPT_HASH_MISMATCH" if mode == "mismatch" else "MISSING_RECONSTRUCTED_CONTEXT")
        with pytest.raises(error, match=code):
            packet.reconstruct_contexts(tmp_path, queries, run_b)


def test_main_parameters_and_sanitized_failures(monkeypatch, capsys):
    seen = {}

    def prepare(root, output, private, **kwargs):
        seen.update(output=output, private=private, **kwargs)
        return {"rows": 2, "reconstructed_contexts": 1}

    monkeypatch.setattr(packet, "prepare", prepare)
    assert packet.main(["--preparer", "Coordinator", "--independent"]) == 0
    assert seen["preparer"] == "Coordinator" and seen["independent"] is True
    assert seen["private"] == packet.ROOT / ".local/blind_keys/test30_v2"
    assert json.loads(capsys.readouterr().out)["model_calls"] == 0

    def broken(*args, **kwargs):
        raise ValueError("PRIVATE_MAPPING_OR_ANSWER")

    monkeypatch.setattr(packet, "prepare", broken)
    assert packet.main(["--preparer", "Coordinator"]) == 1
    assert "PRIVATE_MAPPING_OR_ANSWER" not in capsys.readouterr().err
    with pytest.raises(SystemExit) as exc:
        packet.main([])
    assert exc.value.code == 2
