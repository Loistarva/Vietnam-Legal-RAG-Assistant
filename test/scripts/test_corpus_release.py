"""Release CLI acceptance checks with isolated corpus and backend fixtures."""
from copy import deepcopy
import json
import subprocess
from pathlib import Path

import pytest

from scripts import corpus_release as cli


def child(doc):
    article = doc + "_art_1"
    clause = article + "_clause_1"
    return dict(document_id=doc, article_id=article, clause_id=clause, parent_clause_id=clause,
                chunk_id=clause + "_chunk_1", parent_id=article, chunk_text="Child", embed_text="Child",
                title=doc, metadata=dict(document_type="Luật", document_number=doc, issuing_body="Quốc hội",
                issue_date="2020-01-01", effective_from="2020-03-01", effective_to=None,
                validity_status="Còn hiệu lực", provision_status="document_level_only", article_number="1"))


class Registry:
    def __init__(self, root):
        self.root = root
        self.path = root / "registry.json"
        self.versions = root / "document_versions.json"
        cli.write(self.versions, cli.dump([dict(document_id=d, source_url="https://example.org/" + d,
                                               document_number=d) for d in ("a", "b", "c")]))
        cli.write(root / "article_index.json", "[]")
        cli.write(root / "ground_truth.json", "[]")

    @property
    def records(self):
        return cli.read(self.path)

    def stage(self, name, rows, *args):
        path = self.root / name / "chunks.jsonl"
        cli.write(path, "\n".join(json.dumps(r) for r in rows))
        cli.write(path.with_name("parents.json"), cli.dump([dict(parent_id=r["parent_id"], text="Parent",
                  child_ids=[r["chunk_id"]]) for r in rows]))
        return cli.main(["stage", "--chunks", str(path), "--document-versions", str(self.versions),
                         "--registry", str(self.path), "--reports-dir", str(self.root), *args])

    def command(self, step, *flags):
        return cli.main([step, "--registry", str(self.path), "--release-id", self.records[-1]["release_id"], *flags])

    def candidate(self):
        assert self.stage("candidate", [child("b"), child("c")]) == 0

    def indexed(self):
        self.candidate()
        assert self.command("index") == 0

    def regressed(self):
        self.indexed()
        assert self.command("regress") == 0

    def approved(self):
        self.regressed()
        assert self.command("approve", "--reviewer", "Reviewer", "--scope", "Corpus") == 0


@pytest.fixture
def registry(tmp_path, monkeypatch):
    reg = Registry(tmp_path)
    monkeypatch.setattr(cli, "REFERENCE", tmp_path)
    monkeypatch.setattr(cli, "BENCHMARK", tmp_path)
    monkeypatch.setattr(cli, "git", lambda *args: "tester" if args[0] == "config" else "abc")
    monkeypatch.setattr(cli, "build_indexes", lambda record: (2, 2))
    monkeypatch.setattr(cli, "collection_mismatches", lambda record: [])
    monkeypatch.setattr(cli, "load_reranking", lambda: {"parent_context": {"parents_file": reg.records[-1]["parents_path"]}})
    monkeypatch.setattr(cli, "run_pytest", lambda fast: {"returncode": 0, "fast": fast})
    monkeypatch.setattr(cli, "retrieval_metrics", lambda *args: {"recall@5": 1, "mrr@5": 1})
    config = cli.load_config()
    monkeypatch.setattr(cli, "load_config", lambda: {**config, "regression_benchmark": "dev45"})
    assert reg.stage("baseline", [child("a"), child("b")], "--baseline") == 0
    return reg


@pytest.mark.req("FR8.9-AC3")
def test_stage_diff_and_duplicate(registry, capsys):
    row = child("b")
    row["metadata"].update(effective_to="2022-01-01", validity_status="Hết hiệu lực")
    rows = [row, child("c")]
    assert registry.stage("candidate", rows) == 0
    active, staged = registry.records
    assert staged["status"] == "staged" and staged["previous_release_id"] == active["release_id"]
    assert staged["corpus_sha256"] == cli.chunk_file_sha256(registry.root / "candidate/chunks.jsonl")
    assert staged["diff"] == dict(documents_added=["c"], documents_removed=["a"], documents_changed=["b"],
                                  children_added=1, children_removed=1, children_changed=1,
                                  metadata_changed_fields=dict(validity_status=1, effective_to=1),
                                  metadata_changed_documents=dict(validity_status=["b"], effective_to=["b"]))
    assert "Thay đổi" in (registry.root / (staged["release_id"] + ".md")).read_text(encoding="utf-8")
    assert registry.stage("candidate", rows) == 1
    assert "đã có phiên bản này" in capsys.readouterr().err
    assert len(registry.records) == 2


@pytest.mark.req("FR8.9-AC4")
@pytest.mark.parametrize("problem", ["unknown", "empty_url", "period", "status", "issue_date", "oversized"])
def test_stage_invalid(registry, problem, capsys):
    row = child("unknown" if problem == "unknown" else "c")
    if problem == "empty_url":
        cli.write(registry.versions, '[{"document_id":"c","source_url":" "}]')
    elif problem == "period":
        row["metadata"]["effective_to"] = "2019-01-01"
    elif problem == "status":
        row["metadata"]["validity_status"] = "invalid"
    elif problem == "issue_date":
        row["metadata"]["issue_date"] = ""
    elif problem == "oversized":
        row["chunk_text"] = "word " * 257
    assert registry.stage("bad", [row]) == 1
    if problem in ("unknown", "empty_url"):
        assert row["document_id"] in capsys.readouterr().err
    assert len(registry.records) == 1


@pytest.mark.req("FR8.9-AC5")
def test_index_counts_and_names(registry, monkeypatch):
    registry.candidate()
    calls = []
    def build(record):
        calls.append(record["index"])
        return 2, len(calls)
    monkeypatch.setattr(cli, "build_indexes", build)
    assert registry.command("index") == 1
    assert registry.records[-1]["status"] == "staged"
    assert registry.command("index") == 0
    active, indexed = registry.records
    assert active["status"] == "active"
    suffix = indexed["corpus_sha256"][:12]
    assert all(i["es_index"] == "bm25-" + suffix and i["qdrant_collection"] == "vietnam_legal_chunks_" + suffix for i in calls)
    assert indexed["index"]["es_count"] == indexed["index"]["qdrant_count"] == 2
    assert registry.command("index") == 1
    assert len(calls) == 2


@pytest.mark.req("FR8.9-AC6")
@pytest.mark.parametrize("split, status", [("dev", "fail"), ("test", "fail_test_anchor")])
def test_broken_gold(registry, split, status):
    registry.indexed()
    old = child("a")
    cli.write(registry.root / "article_index.json", cli.dump([dict(document_number="a", article_number="1",
                                                                   article_id="L01_D01")]))
    cli.write(registry.root / "ground_truth.json", cli.dump([dict(id="q", split=split,
              gold_context_ids=[old["chunk_id"]], gold_clause_ids=[old["clause_id"]], gold_article_ids=["L01_D01"])]))
    assert registry.command("regress", "--fast") == int(split == "dev")
    record = registry.records[-1]
    result = record["regression"]
    assert record["status"] == "regressed" and result["status"] == status
    assert result["pytest"]["fast"]
    notes = (registry.root / (record["release_id"] + ".md")).read_text(encoding="utf-8")
    for anchor in (old["chunk_id"], old["clause_id"], "L01_D01"):
        assert anchor in notes
    if split == "test":
        assert "Test v2 cần khóa lại" in notes
        assert registry.command("approve", "--reviewer", "R", "--scope", "S") == 0


@pytest.mark.req("FR8.9-AC7")
@pytest.mark.parametrize("recall, expected", [(0.97, "fail"), (0.98, "pass")])
def test_recall_regression(registry, monkeypatch, recall, expected):
    registry.indexed()
    monkeypatch.setattr(cli, "retrieval_metrics", lambda r, *_: {"recall@5": 1 if r["status"] == "active" else recall,
                                                                  "mrr@5": 0.8})
    assert registry.command("regress") == int(expected == "fail")
    assert registry.records[-1]["regression"]["status"] == expected


@pytest.mark.req("FR8.10-AC1")
def test_review(registry):
    registry.regressed()
    for args in (["--scope", "S"], ["--reviewer", "R"]):
        with pytest.raises(SystemExit):
            registry.command("approve", *args)
    assert registry.command("approve", "--scope", " ", "--reviewer", "R") == 1
    assert registry.command("approve", "--scope", "S", "--reviewer", "R") == 0
    review = registry.records[-1]["review"]
    assert review["status"] == "approved" and review["scope"] == "S"
    assert review["legal_reviewer"] == "R" and review["reviewed_at"]


@pytest.mark.req("FR8.10-AC1", "FR8.9-AC7")
def test_failed_review_and_prune(registry, monkeypatch):
    registry.indexed()
    monkeypatch.setattr(cli, "run_pytest", lambda _: {"returncode": 1})
    assert registry.command("regress") == 1
    flags = ["--reviewer", "R", "--scope", "S"]
    assert registry.command("approve", *flags) == 1
    assert registry.command("approve", *flags, "--allow-failed-regression") == 1
    assert registry.records[-1]["status"] == "regressed"
    # Rejecting a failed release is the safe direction and needs no override.
    assert registry.command("approve", *flags, "--reject") == 0
    assert registry.records[-1]["review"]["status"] == "rejected"
    called = []
    monkeypatch.setattr(cli, "prune", lambda r: called.append(r["release_id"]))
    assert registry.command("prune") == 1
    assert registry.command("prune", "--yes") == 0
    assert called == [registry.records[-1]["release_id"]]


@pytest.mark.req("FR8.10-AC2")
def test_unapproved_release_protected(registry):
    registry.candidate()
    assert registry.command("activate", "--confirm") == 1
    assert registry.command("prune", "--yes") == 1
    assert [r["status"] for r in registry.records] == ["active", "staged"]


@pytest.fixture
def activation_configs(registry, monkeypatch):
    registry.approved()
    record = registry.records[-1]
    retrieval = cli.load_settings()
    retrieval["bm25"]["index"] = record["index"]["es_index"]
    retrieval["dense"]["collection"] = record["index"]["qdrant_collection"]
    retrieval["retrieval"]["corpus_path"] = record["chunks_path"]
    disk = {
        "retrieval/config.yaml": retrieval,
        "reranking/config.yaml": cli.load_reranking(),
        "configs/metadata_extraction.yaml": {
            "enabled": True, "corpus_path": record["chunks_path"], "registry_path": str(registry.versions),
        },
    }
    head = deepcopy(disk)

    def git(command, ref):
        if command == "config":
            return "tester"
        assert command == "show" and ref.startswith("HEAD:")
        return cli.yaml.safe_dump(head[ref.removeprefix("HEAD:")])

    monkeypatch.setattr(cli, "git", git)
    monkeypatch.setattr(cli, "load_settings", lambda path: disk["retrieval/config.yaml"])
    monkeypatch.setattr(cli, "load_yaml", lambda path: disk[path.relative_to(cli.ROOT).as_posix()])
    return head, disk


@pytest.mark.req("FR8.10-AC3")
def test_activation_checks_disk_and_head_and_requires_restart(registry, activation_configs, monkeypatch, capsys):
    head, disk = activation_configs
    candidate = registry.records[-1]
    index = candidate["index"]
    monkeypatch.setattr(cli, "run", lambda *args, **kwargs: pytest.fail(f"Unexpected subprocess: {args}"))
    assert registry.command("activate") == 0
    patch = registry.records[-1]["activation_patch"]
    retrieval, reranking = [cli.yaml.safe_load(block.split("```")[0]) for block in patch.split("```yaml")[1:]]
    assert retrieval["dense"] == {"collection": index["qdrant_collection"], "model": index["dense_model"],
                                  "index_dir": index["index_dir"]}
    assert reranking["parent_context"]["parents_file"] == candidate["parents_path"]
    assert "docs/test_run_config_freeze.json" in patch
    assert "configs/metadata_extraction.yaml" in patch
    capsys.readouterr()
    before = registry.path.read_bytes()
    head["retrieval/config.yaml"]["bm25"]["index"] = "old"
    assert registry.command("activate", "--confirm") == 1
    output = capsys.readouterr()
    assert patch in output.out and "HEAD: bm25.index" in output.err
    assert registry.path.read_bytes() == before
    head["retrieval/config.yaml"]["bm25"]["index"] = index["es_index"]
    disk["retrieval/config.yaml"]["dense"]["collection"] = "old"
    assert registry.command("activate", "--confirm") == 1
    assert "đĩa: dense.collection" in capsys.readouterr().err
    assert registry.path.read_bytes() == before
    disk["retrieval/config.yaml"]["dense"]["collection"] = index["qdrant_collection"]
    assert registry.command("activate", "--confirm") == 0
    assert "khởi động lại API" in capsys.readouterr().out
    assert [r["status"] for r in registry.records] == ["superseded", "active"]
    assert registry.records[-1]["cache_invalidation"] == "api_restart_required"


@pytest.mark.req("FR8.10-AC4")
@pytest.mark.parametrize("source", ["HEAD", "đĩa"])
@pytest.mark.parametrize("problem", ["corpus_path", "registry_digest", "missing_registry"])
def test_activation_checks_metadata_paths(registry, activation_configs, source, problem, capsys):
    head, disk = activation_configs
    config = (head if source == "HEAD" else disk)["configs/metadata_extraction.yaml"]
    if problem == "corpus_path":
        config["corpus_path"] = registry.records[0]["chunks_path"]
        expected = "metadata_extraction.corpus_path không trỏ tới đường dẫn đã duyệt"
    elif problem == "registry_digest":
        wrong_registry = registry.root / "other_versions.json"
        cli.write(wrong_registry, "[]")
        config["registry_path"] = str(wrong_registry)
        expected = "metadata_extraction.registry_path: document_versions_sha256 không khớp bản duyệt"
    else:
        config["registry_path"] = str(registry.root / "missing.json")
        expected = "Không đọc được metadata_extraction.registry_path"

    before = registry.path.read_bytes()
    assert registry.command("activate", "--confirm") == 1
    assert f"{source}: {expected}" in capsys.readouterr().err
    assert registry.path.read_bytes() == before


@pytest.mark.req("FR8.10-AC3")
def test_activation_skips_disabled_metadata_paths(registry, activation_configs):
    for config in activation_configs:
        config["configs/metadata_extraction.yaml"].update(enabled=False, corpus_path="old", registry_path="missing")
    assert registry.command("activate", "--confirm") == 0
    assert registry.records[-1]["status"] == "active"


@pytest.mark.req("FR8.10-AC4")
@pytest.mark.parametrize("mismatch", ["parents_sha256", "dense.model", "dimension", "dense.index_dir",
                                      "parent_context.parents_file", "Qdrant"])
def test_activation_refuses_drift(registry, activation_configs, mismatch, monkeypatch, capsys):
    head, disk = activation_configs
    record = registry.records[-1]
    dense = disk["retrieval/config.yaml"]["dense"]
    if mismatch == "parents_sha256":
        cli.write(cli.ROOT / record["parents_path"], "[]")
    elif mismatch == "dense.model":
        dense["supported_models"]["other"] = dense["supported_models"][dense["model"]]
        dense["model"] = "other"
    elif mismatch == "dimension":
        dense["supported_models"][dense["model"]]["dimension"] += 1
    elif mismatch == "dense.index_dir":
        head["retrieval/config.yaml"]["dense"]["index_dir"] = "other"
    elif mismatch == "parent_context.parents_file":
        head["reranking/config.yaml"]["parent_context"]["parents_file"] = "other"
    else:
        monkeypatch.setattr(cli, "collection_mismatches", lambda record: ["Metadata Qdrant đã thay đổi"])

    before = registry.path.read_bytes()
    assert registry.command("activate", "--confirm") == 1
    assert mismatch in capsys.readouterr().err
    assert registry.path.read_bytes() == before
    assert [r["status"] for r in registry.records] == ["active", "approved"]
    assert all("cache_invalidation" not in r for r in registry.records)


@pytest.mark.req("FR8.10-AC4")
def test_activation_reports_all_mismatches(registry, activation_configs, capsys):
    head, disk = activation_configs
    head["retrieval/config.yaml"]["retrieval"]["corpus_path"] = "other"
    disk["reranking/config.yaml"]["parent_context"]["parents_file"] = "other"
    cli.write(cli.ROOT / registry.records[-1]["chunks_path"], "{}")
    before = registry.path.read_bytes()
    assert registry.command("activate", "--confirm") == 1
    errors = capsys.readouterr().err
    assert all(key in errors for key in ("HEAD: retrieval.corpus_path", "đĩa: parent_context.parents_file",
                                         "corpus_sha256"))
    assert registry.path.read_bytes() == before


@pytest.mark.req("FR8.10-AC4")
@pytest.mark.parametrize("changes", [{}, {"model_name": "other"}, {"mock_mode": True}])
def test_collection_mismatches(changes, monkeypatch):
    index = dict(index_dir="release-index", qdrant_collection="collection", dense_model="model", dimension=128)
    record = dict(index=index, corpus_sha256="digest")

    def metadata(storage, collection):
        assert storage == cli.ROOT / "release-index/qdrant_storage"
        assert collection == "collection"
        return dict(corpus_sha256="digest", collection_name=collection, model_name="model",
                    dimension=128, mock_mode=False) | changes

    monkeypatch.setattr(cli, "read_index_metadata", metadata)
    errors = cli.collection_mismatches(record)
    assert len(errors) == len(changes)
    for key in changes:
        assert key in errors[0]


@pytest.mark.req("FR8.9-AC9")
def test_baseline(tmp_path):
    path = tmp_path / "registry.json"
    assert cli.main(["stage", "--baseline", "--chunks", str(cli.ROOT / "data/chunking_output/chunks.jsonl"),
                     "--registry", str(path), "--reports-dir", str(tmp_path)]) == 0
    baseline, = cli.read(path)
    assert baseline["corpus_sha256"].startswith("7105c484")
    assert (baseline["documents"], baseline["parents"], baseline["children"]) == (28, 1079, 2322)
    assert baseline["status"] == "active" and baseline["review"]["status"] == "pending"



# Captured at import, before the registry fixture replaces it with a stub.
_REAL_BUILD_INDEXES = cli.build_indexes
_REAL_COLLECTION_MISMATCHES = cli.collection_mismatches


class _FakeIndices:
    def __init__(self, log):
        self.log = log

    def exists(self, index):
        self.log.append(("es.exists", index))
        return False

    def create(self, index):
        self.log.append(("es.create", index))

    def delete(self, index):
        self.log.append(("es.delete", index))


class _FakeEs:
    def __init__(self, log):
        self.indices = _FakeIndices(log)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeQdrant:
    def __init__(self, log, count):
        self.log, self._count = log, count

    def collection_exists(self, name):
        self.log.append(("qdrant.exists", name))
        return False

    def create_collection(self, name, **_):
        self.log.append(("qdrant.create", name))

    def count(self, name, exact=True):
        self.log.append(("qdrant.count", name))
        return type("Count", (), {"count": self._count})()

    def close(self):
        pass


@pytest.mark.req("FR8.9-AC5")
@pytest.mark.parametrize("es_count, expected_rc, expected_status", [(2, 0, "indexed"), (1, 1, "staged")])
def test_index_writes_only_new_backends_and_rejects_short_es(registry, monkeypatch, tmp_path,
                                                              es_count, expected_rc, expected_status):
    import qdrant_client

    import retrieval.build_bm25_index as bm25

    registry.candidate()
    log = []
    records = registry.records
    records[-1]["index"]["index_dir"] = str(tmp_path / "index")  # keep Qdrant storage out of the repo
    cli.write(registry.path, cli.dump(records))
    monkeypatch.setattr(cli, "build_indexes", _REAL_BUILD_INDEXES)
    monkeypatch.setattr(cli, "collection_mismatches", _REAL_COLLECTION_MISMATCHES)
    monkeypatch.setattr(cli, "es_client", lambda: _FakeEs(log))
    monkeypatch.setattr(qdrant_client, "QdrantClient", lambda path: _FakeQdrant(log, 2))
    monkeypatch.setattr(bm25, "build_bm25_index", lambda path, index_name, expected_corpus_sha256, client:
                        log.append(("es.bulk", index_name)) or {"index_count": es_count})
    monkeypatch.setattr(cli, "run", lambda *args, **kwargs: log.append(("dense.build", args[args.index("--collection") + 1])))
    record = registry.records[-1]
    expected_meta = dict(corpus_sha256=record["corpus_sha256"], collection_name=record["index"]["qdrant_collection"],
                         model_name=record["index"]["dense_model"], dimension=record["index"]["dimension"],
                         mock_mode=False)
    monkeypatch.setattr(cli, "read_index_metadata", lambda storage, collection: expected_meta)

    assert registry.command("index") == expected_rc
    active, candidate = registry.records
    assert candidate["status"] == expected_status
    new_names = {candidate["index"]["es_index"], candidate["index"]["qdrant_collection"]}
    touched = {name for _, name in log}
    assert touched == new_names
    assert not touched & {active["index"]["es_index"], active["index"]["qdrant_collection"]}
    assert not any(action == "es.delete" for action, _ in log)


class _ResumableBackends:
    """ES and Qdrant fakes whose state survives across `index` runs (metadata is written last)."""

    def __init__(self, record, es_count):
        self.record, self.es_count, self.log = record, es_count, []
        self.es_meta = self.qdrant_meta = None
        self.es_exists = self.collection_exists = False
        self.fail_dense = True
        outer = self

        class Indices:
            def exists(self, index):
                return outer.es_exists

            def create(self, index):
                outer.log.append("es.create")
                outer.es_exists = True

            def get_mapping(self, index):
                return {index: {"mappings": {"_meta": outer.es_meta or {}}}}

        class Es:
            indices = Indices()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def count(self, index):
                return {"count": outer.es_count}

        class Qdrant:
            def __init__(self, path):
                pass

            def collection_exists(self, name):
                return outer.collection_exists

            def create_collection(self, name, **_):
                outer.log.append("qdrant.create")
                outer.collection_exists = True

            def count(self, name, exact=True):
                return type("Count", (), {"count": outer.es_count})()

            def close(self):
                pass

        self.es, self.qdrant = Es, Qdrant

    def bm25(self, path, index_name, expected_corpus_sha256, client):
        self.log.append("es.bulk")
        self.es_meta = {"corpus_sha256": expected_corpus_sha256}
        return {"index_count": self.es_count}

    def dense(self, *args, **kwargs):
        self.log.append("dense.build --recreate" if "--recreate" in args else "dense.build")
        if self.fail_dense:
            raise subprocess.CalledProcessError(1, "build_index.py")
        index = self.record["index"]
        self.qdrant_meta = dict(corpus_sha256=self.record["corpus_sha256"], collection_name=index["qdrant_collection"],
                                model_name=index["dense_model"], dimension=index["dimension"], mock_mode=False)


@pytest.mark.req("FR8.9-AC5")
def test_index_resumes_after_interrupted_qdrant_build(registry, monkeypatch, tmp_path):
    import qdrant_client

    import retrieval.build_bm25_index as bm25

    registry.candidate()
    records = registry.records
    records[-1]["index"]["index_dir"] = str(tmp_path / "index")
    cli.write(registry.path, cli.dump(records))
    backends = _ResumableBackends(registry.records[-1], es_count=2)
    monkeypatch.setattr(cli, "build_indexes", _REAL_BUILD_INDEXES)
    monkeypatch.setattr(cli, "collection_mismatches", _REAL_COLLECTION_MISMATCHES)
    monkeypatch.setattr(cli, "es_client", backends.es)
    monkeypatch.setattr(qdrant_client, "QdrantClient", backends.qdrant)
    monkeypatch.setattr(bm25, "build_bm25_index", backends.bm25)
    monkeypatch.setattr(cli, "run", backends.dense)
    monkeypatch.setattr(cli, "read_index_metadata", lambda storage, collection: backends.qdrant_meta)

    assert registry.command("index") == 1
    assert registry.records[-1]["status"] == "staged"
    assert backends.log == ["es.create", "es.bulk", "qdrant.create", "dense.build"]

    backends.fail_dense = False
    assert registry.command("index") == 0
    assert registry.records[-1]["status"] == "indexed"
    # The complete ES index is reused; the half-built collection is rebuilt from scratch.
    assert backends.log[4:] == ["dense.build --recreate"]


@pytest.mark.req("FR8.9-AC5")
def test_index_resumes_interrupted_es_build_and_refuses_foreign_metadata(registry, monkeypatch, tmp_path):
    import qdrant_client

    import retrieval.build_bm25_index as bm25

    registry.candidate()
    records = registry.records
    records[-1]["index"]["index_dir"] = str(tmp_path / "index")
    cli.write(registry.path, cli.dump(records))
    backends = _ResumableBackends(registry.records[-1], es_count=2)
    backends.es_exists, backends.fail_dense = True, False  # reserved, bulk interrupted: no _meta yet
    monkeypatch.setattr(cli, "build_indexes", _REAL_BUILD_INDEXES)
    monkeypatch.setattr(cli, "collection_mismatches", _REAL_COLLECTION_MISMATCHES)
    monkeypatch.setattr(cli, "es_client", backends.es)
    monkeypatch.setattr(qdrant_client, "QdrantClient", backends.qdrant)
    monkeypatch.setattr(bm25, "build_bm25_index", backends.bm25)
    monkeypatch.setattr(cli, "run", backends.dense)
    monkeypatch.setattr(cli, "read_index_metadata", lambda storage, collection: backends.qdrant_meta)

    backends.collection_exists = True
    backends.qdrant_meta = {"corpus_sha256": "other", "collection_name": "x"}
    assert registry.command("index") == 1
    assert backends.log == ["es.bulk"]  # ES resumed; a collection built for another corpus is not rebuilt

    backends.qdrant_meta = None
    assert registry.command("index") == 0
    assert backends.log[1:] == ["dense.build --recreate"]
    assert registry.records[-1]["status"] == "indexed"


def dev_v2(registry, monkeypatch, *, missing=(), recall=0.84, tvr=1.0, benchmark="dev_v2"):
    """Switch the fixture registry to the Dev v2 regression (D-22) with fake Benchmark v2 files."""
    bench = {}
    for key, docs in (("positive", ["b", *(d for d, split in missing if split == "dev")]),
                      ("test_positive", ["c", *(d for d, split in missing if split == "test")]),
                      ("negative", [])):
        path = registry.root / "bench" / f"{key}.jsonl"
        cli.write(path, "\n".join(json.dumps(dict(id=f"{key}_{d}", gold_citations=[dict(doc_key=d)]))
                                  for d in docs))
        bench[key] = str(path)
    bench.update(staging_dir=str(registry.root), expected_positive=300, expected_negative=60, min_tvr=1.0)
    config = {**cli.load_config(), "regression_benchmark": benchmark, "dev_v2": bench}
    monkeypatch.setattr(cli, "load_config", lambda: config)
    monkeypatch.setattr(cli, "doc_keys", lambda path: {row["document_id"] for row in cli.chunks(path)})
    calls = []

    def metrics(record, path, bench):
        calls.append(record["release_id"])
        return {"recall@5": recall, "tvr": tvr, "summary": "x"}
    monkeypatch.setattr(cli, "dev_v2_metrics", metrics)
    return calls


@pytest.mark.req("FR8.9-AC10")
def test_dev_v2_first_release_runs_on_candidate_only_without_baseline(registry, monkeypatch):
    calls = dev_v2(registry, monkeypatch)
    registry.indexed()
    assert registry.command("regress") == 0
    record = registry.records[-1]
    result = record["regression"]
    assert (result["status"], result["benchmark"]) == ("pass", "dev_v2")
    assert result["retrieval_dev_v2"]["baseline"] is None and "recall_drop" not in result["retrieval_dev_v2"]
    assert calls == [record["release_id"]]


@pytest.mark.req("FR8.9-AC10")
@pytest.mark.parametrize("missing, status, code", [((("x", "dev"),), "fail", 1),
                                                   ((("x", "test"),), "fail_test_anchor", 0)])
def test_dev_v2_missing_gold_documents(registry, monkeypatch, missing, status, code):
    dev_v2(registry, monkeypatch, missing=missing)
    registry.indexed()
    assert registry.command("regress") == code
    result = registry.records[-1]["regression"]
    assert result["status"] == status
    split = missing[0][1]
    assert result["gold_anchor"][split] == [{"id": f"{'positive' if split == 'dev' else 'test_positive'}_x",
                                             "anchor": "x"}]


@pytest.mark.req("FR8.9-AC10")
def test_dev_v2_temporal_violation_fails(registry, monkeypatch):
    dev_v2(registry, monkeypatch, tvr=0.999)
    registry.indexed()
    assert registry.command("regress") == 1
    assert registry.records[-1]["regression"]["status"] == "fail"


@pytest.mark.req("FR8.9-AC10")
@pytest.mark.parametrize("recall, expected", [(0.87, "fail"), (0.88, "pass")])
def test_dev_v2_compares_with_active_dev_v2_release(registry, monkeypatch, recall, expected):
    dev_v2(registry, monkeypatch, recall=recall)
    records = registry.records
    records[0]["regression"] = {"retrieval_dev_v2": {"candidate": {"recall@5": 0.9}}}
    cli.write(registry.path, cli.dump(records))
    registry.indexed()
    assert registry.command("regress") == int(expected == "fail")
    result = registry.records[-1]["regression"]
    assert result["status"] == expected and result["retrieval_dev_v2"]["recall_drop"] == pytest.approx(0.9 - recall)


@pytest.mark.req("FR8.9-AC10")
def test_failed_regression_can_be_rerun(registry, monkeypatch):
    dev_v2(registry, monkeypatch, tvr=0.5)
    registry.indexed()
    assert registry.command("regress") == 1
    assert registry.records[-1]["status"] == "regressed"
    dev_v2(registry, monkeypatch)
    assert registry.command("regress") == 0
    assert registry.records[-1]["regression"]["status"] == "pass"
    assert registry.command("approve", "--reviewer", "Reviewer", "--scope", "Corpus") == 0
    assert registry.command("regress") == 1
    assert registry.records[-1]["status"] == "approved"


@pytest.mark.req("FR8.9-AC10", "FR8.10-AC1")
def test_rerun_error_voids_previous_pass(registry, monkeypatch, capsys):
    """Review of PR #88: a rerun that raises must not leave the earlier PASS approvable."""
    dev_v2(registry, monkeypatch)
    registry.indexed()
    assert registry.command("regress") == 0
    assert registry.records[-1]["regression"]["status"] == "pass"

    def mismatch(*args):
        raise ValueError("CORPUS_HASH_MISMATCH")
    monkeypatch.setattr(cli, "dev_v2_metrics", mismatch)
    assert registry.command("regress") == 1
    assert "CORPUS_HASH_MISMATCH" in capsys.readouterr().err
    record = registry.records[-1]
    assert record["status"] == "indexed"
    assert record["regression"]["status"] == "error" and "CORPUS_HASH_MISMATCH" in record["regression"]["error"]
    assert record["history"][-1]["result"] == "error"
    flags = ["--reviewer", "R", "--scope", "S"]
    assert registry.command("approve", *flags) == 1
    assert registry.command("approve", *flags, "--allow-failed-regression", "--notes", "x") == 1
    assert registry.records[-1]["status"] == "indexed"
    dev_v2(registry, monkeypatch)
    assert registry.command("regress") == 0
    assert registry.command("approve", *flags) == 0


def test_unknown_regression_benchmark_is_refused(registry, monkeypatch, capsys):
    dev_v2(registry, monkeypatch, benchmark="dev30")
    registry.indexed()
    assert registry.command("regress") == 1
    assert "regression_benchmark" in capsys.readouterr().err
    assert registry.records[-1]["status"] == "indexed"


@pytest.mark.req("FR8.9-AC10")
def test_dev_v2_regress_refuses_missing_test_v2_drafts(registry, monkeypatch, capsys):
    """Test v2 drafts are not in git (TL review of PR #88): regress names the missing file instead of skipping."""
    calls = dev_v2(registry, monkeypatch)
    Path(cli.load_config()["dev_v2"]["test_positive"]).unlink()
    registry.indexed()
    assert registry.command("regress") == 1
    assert "PR #77" in capsys.readouterr().err
    assert registry.records[-1]["status"] == "indexed" and calls == []
