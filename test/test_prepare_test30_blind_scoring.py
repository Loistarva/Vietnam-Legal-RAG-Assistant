"""Synthetic form integrity; do not score or load official Test answers in CI."""
import copy

import pytest

from scripts.prepare_test30_blind_scoring import FIELDS, make_forms, prepare


def fixture():
    queries=[{"id":"SYNTHETIC","question":"Synthetic?","as_of_date":"2020-01-01"}]
    gold={"SYNTHETIC":{"answer":"Gold","explanation":"Source reason","gold_context_ids":["C1"],
                        "citations":[{"document_id":"DOC","article":"1","source_url":"https://example.org"}]}}
    chunks={"C1":{"document_id":"DOC","article_id":"ART1","clause_id":"CLAUSE1","chunk_text":"Gold source"}}
    run_a={"SYNTHETIC":{"answer":"Exact answer A\nLine 2"}}
    run_b={"SYNTHETIC":{"answer":"Exact answer B","citations":[{"chunk_id":"C1","evidence_index":1}]}}
    return queries,gold,chunks,run_a,run_b


def test_form_has_no_run_metadata_and_preserves_exact_answers():
    inputs=fixture()
    original=copy.deepcopy(inputs)
    forms,key=make_forms(*inputs,42)
    assert inputs==original
    assert len(forms)==len(key)==2
    assert len({r["Blind ID"] for r in forms})==2
    assert {r["Answer"] for r in forms}=={"Exact answer A\nLine 2","Exact answer B"}
    assert all(list(r)==FIELDS and all(r[f]=="" for f in FIELDS[9:]) for r in forms)
    assert all(not ({"run","query_id","model","seed","answer_sha256"}&set(r)) for r in forms)
    assert {r["run"] for r in key}=={"A","B"}
    assert all("evidence_index" not in r["Citations"] for r in forms)


def test_seed_recreates_same_packet_but_different_seed_changes_ids():
    inputs=fixture()
    a=make_forms(*inputs,42)
    assert a==make_forms(*inputs,42)
    assert a!=make_forms(*inputs,43)


def test_private_key_refuses_public_location_before_reading_inputs(tmp_path):
    with pytest.raises(ValueError,match="PRIVATE_KEY_MUST_BE_UNDER_IGNORED_VENV"):
        prepare(tmp_path,tmp_path/"packet",tmp_path/"public_key")


def test_refuses_overwriting_a_packet_before_reading_inputs(tmp_path):
    out=tmp_path/"packet"
    out.mkdir()
    with pytest.raises(FileExistsError,match="REFUSE_OVERWRITE"):
        prepare(tmp_path,out,tmp_path/".venv/key")
