"""Dev v2 regression input guard: every row is checked before any config, corpus or backend is read."""
import json
import sys

import pytest

from scripts import run_corpus_v3_dev_regression as job

POS = [{"id": f"V2_DEV_POS_{i:03}", "split": "dev"} for i in (1, 2)]
NEG = [{"id": "V2_DEV_NEG_001", "split": "dev"}]


class _BackendReached(Exception):
    pass


def _write(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def _run(tmp_path, monkeypatch, pos, neg=NEG):
    def reached(*args, **kwargs):
        raise _BackendReached
    monkeypatch.setattr(job, "load_settings", reached)
    monkeypatch.setattr(job, "chunk_file_sha256", reached)
    # The file name looks like Dev; only the rows tell what the data is.
    argv = ["run_corpus_v3_dev_regression.py", "--dev-pos", str(_write(tmp_path / "dev_renamed.jsonl", pos)),
            "--dev-neg", str(_write(tmp_path / "dev_neg.jsonl", neg)), "--out-dir", str(tmp_path / "out"),
            "--limit-pos", "1", "--limit-neg", "1"]
    monkeypatch.setattr(sys, "argv", argv)
    return job.main()


@pytest.mark.req("FR8.9-AC10")
def test_dev_rows_reach_backend(tmp_path, monkeypatch):
    with pytest.raises(_BackendReached):
        _run(tmp_path, monkeypatch, POS)


@pytest.mark.req("FR8.9-AC10")
@pytest.mark.parametrize(("pos", "neg", "message"), [
    ([POS[0], {"id": "V2_TEST_POS_SYNTHETIC", "split": "test"}], NEG, "split 'test'"),
    ([POS[0], {"id": "V2_DEV_POS_002", "split": "test"}], NEG, "split 'test'"),
    ([POS[0], {"id": "V2_DEV_POS_002"}], NEG, "split None"),
    ([POS[0], {"id": "V2_TEST_POS_001", "split": "dev"}], NEG, "V2_DEV_POS_"),
    ([POS[0], dict(POS[0])], NEG, "Duplicate query ID: V2_DEV_POS_001"),
    (POS, [NEG[0], {"id": "V2_DEV_POS_009", "split": "dev"}], "V2_DEV_NEG_"),
], ids=["renamed-test-file", "split-changed", "split-missing", "test-id", "duplicate-id", "pos-in-neg"])
def test_non_dev_rows_refused_before_backend(tmp_path, monkeypatch, pos, neg, message):
    # The bad row sits after --limit-pos/--limit-neg 1, so limits cannot hide it.
    with pytest.raises(ValueError, match=message):
        _run(tmp_path, monkeypatch, pos, neg)
