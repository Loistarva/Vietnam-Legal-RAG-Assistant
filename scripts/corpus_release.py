"""Stage, index, verify and review versioned legal corpora."""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from embedding.vector_store import chunk_file_sha256, normalize_chunk_record, read_index_metadata
from retrieval.settings import load_settings

REFERENCE = ROOT / "data/reference"
BENCHMARK = ROOT / "data/benchmark"
FAST = ["test/test_chunking.py", "test/schema_test.py", "test/test_provision_periods.py",
        "test/test_corpus_scope.py"]
TEMPORAL = ("validity_status", "effective_to")


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def dump(value):
    return json.dumps(value, indent=2, ensure_ascii=False)


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8",
                                     delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(content + "\n")
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode("utf-8").strip()


def git_user() -> str:
    try:
        name = git("config", "user.name")
        if name:
            return name
    except (OSError, subprocess.CalledProcessError):
        pass
    return (
        os.getenv("GIT_AUTHOR_NAME")
        or os.getenv("GITHUB_ACTOR")
        or os.getenv("USER")
        or os.getenv("USERNAME")
        or "unknown"
    )


def location(path):
    path = path.resolve()
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)


def chunks(path):
    with path.open(encoding="utf-8-sig") as source:
        return [json.loads(line) for line in source if line.strip()]


@contextmanager
def corpus_path(record):
    """Recover tracked previous input from its staged commit if the worktree moved on."""
    path = ROOT / record["chunks_path"]
    if path.is_file() and chunk_file_sha256(path) == record["corpus_sha256"]:
        yield path
        return
    if not path.is_relative_to(ROOT):
        raise ValueError(f"Kho đã thay đổi: {path}")
    with tempfile.TemporaryDirectory() as directory:
        restored = Path(directory) / "chunks.jsonl"
        ref = record["source"]["git_sha"] + ":" + path.relative_to(ROOT).as_posix()
        restored.write_bytes(subprocess.check_output(["git", "show", ref], cwd=ROOT))
        if chunk_file_sha256(restored) != record["corpus_sha256"]:
            raise ValueError(f"Không khôi phục được kho {record['release_id']}")
        yield restored


def validate(rows, parents, catalog):
    parent_ids = set()
    for parent in parents:
        pid = parent["parent_id"]
        if not pid or pid in parent_ids or not 0 < len(parent["text"]) <= 1500:
            raise ValueError(f"Parent không hợp lệ: {pid}")
        parent_ids.add(pid)
    seen = set()
    for raw in rows:
        doc = raw["document_id"]
        if not (catalog.get(doc, {}).get("source_url") or "").strip():
            raise ValueError(f"Thiếu văn bản hoặc source_url: {doc}")
        row = normalize_chunk_record(raw)
        cid, clause = row["chunk_id"], row["clause_id"]
        if (cid in seen or not re.fullmatch(re.escape(clause) + r"_chunk_\d+", cid)
                or clause != row["parent_clause_id"] or row["parent_id"] not in parent_ids
                or len(row["chunk_text"].split()) > 256):
            raise ValueError(f"Child không hợp lệ: {cid}")
        seen.add(cid)
        meta = {**raw.get("metadata", {}), **{k: v for k, v in raw.items() if k != "metadata"}}
        for key in ("document_number", "document_type", "issuing_body", "issue_date",
                    "effective_from", "validity_status", "provision_status", "article_number"):
            if not str(meta.get(key) or "").strip():
                raise ValueError(f"{cid}: thiếu {key}")
        date.fromisoformat(meta["issue_date"])
        if "effective_to" not in meta or (row["effective_to"] and row["effective_to"] <= row["effective_from"]):
            raise ValueError(f"{cid}: effective_to không hợp lệ")
    if not seen:
        raise ValueError("Kho không có child")


def difference(previous, current):
    old, new = ({r["chunk_id"]: r for r in rows} for rows in (previous, current))
    old_docs, new_docs = ({r["document_id"] for r in rows} for rows in (previous, current))
    added, removed = new.keys() - old, old.keys() - new
    changed = [cid for cid in new.keys() & old if new[cid] != old[cid]]
    affected = {new[c]["document_id"] for c in [*added, *changed]}
    affected.update(old[c]["document_id"] for c in [*removed, *changed])
    counts, documents = {}, {}
    for field in TEMPORAL:
        def value(row):
            return row.get(field, row.get("metadata", {}).get(field))
        edits = [c for c in changed if value(old[c]) != value(new[c])]
        counts[field] = len(edits)
        documents[field] = sorted({new[c]["document_id"] for c in edits})
    return dict(documents_added=sorted(new_docs - old_docs), documents_removed=sorted(old_docs - new_docs),
                documents_changed=sorted(affected & old_docs & new_docs), children_added=len(added),
                children_removed=len(removed), children_changed=len(changed), metadata_changed_fields=counts,
                metadata_changed_documents=documents)


def stage(args, config, active, records):
    path = args.chunks.resolve()
    parents = args.parents or path.with_name("parents.json")
    digest = chunk_file_sha256(path)
    if any(r["corpus_sha256"] == digest for r in records):
        raise ValueError("đã có phiên bản này")
    if args.baseline and records:
        raise ValueError("Chỉ tạo baseline khi sổ phát hành còn trống")
    versions = args.document_versions
    catalog = {r["document_id"]: r for r in read(versions)}
    rows, parent_rows = chunks(path), read(parents)
    validate(rows, parent_rows, catalog)
    previous = []
    if active:
        with corpus_path(active) as prior:
            previous = chunks(prior)
    diff = difference(previous, rows)
    titles = {r["document_id"]: f"{r.get('document_number', '')} {r.get('title', '')}".strip()
              for r in [*previous, *rows]}
    release_id = f"corpus_{now()[:10].replace('-', '')}_{digest[:12]}"
    settings = load_settings()
    es = settings["bm25"]["index"] if args.baseline else config["es_index_prefix"] + digest[:12]
    dense = settings["dense"]
    collection = dense["collection"] if args.baseline else config["qdrant_collection_prefix"] + digest[:12]
    source = {"git_sha": git("rev-parse", "HEAD"), "document_versions_sha256": chunk_file_sha256(versions)}
    for name, source_path in [("provision_periods", versions.with_name("provision_periods.json")),
                              ("chunking_report", path.with_name("chunking_report.json"))]:
        source[name + "_sha256"] = chunk_file_sha256(source_path) if source_path.exists() else None
    return dict(release_id=release_id, corpus_sha256=digest, parents_sha256=chunk_file_sha256(parents),
                chunks_path=location(path), parents_path=location(parents), source=source,
                documents=len({r["document_id"] for r in rows}), parents=len(parent_rows), children=len(rows),
                previous_release_id=active["release_id"] if active else None, diff=diff, titles=titles,
                index=dict(es_index=es, qdrant_collection=collection, dense_model=dense["model"],
                           dimension=dense["supported_models"][dense["model"]]["dimension"],
                           index_dir=dense["index_dir"]),
                regression={}, review={"status": "pending"}, history=[],
                status="active" if args.baseline else "staged")


def require(record, *statuses):
    if record["status"] not in statuses:
        raise ValueError(f"Trạng thái {record['status']} không cho phép bước này (cần {', '.join(statuses)})")


def run(*args, **kwargs):
    return subprocess.run([sys.executable, *map(str, args)], cwd=ROOT, check=True,
                          env={**os.environ, "PYTHONUTF8": "1", **kwargs.pop("env", {})}, **kwargs)


def es_client():
    from elasticsearch import Elasticsearch
    return Elasticsearch(os.environ.get("ELASTICSEARCH_URL", "http://localhost:9200"))


def build_indexes(record):
    path, parents = (ROOT / record[key] for key in ("chunks_path", "parents_path"))
    if chunk_file_sha256(path) != record["corpus_sha256"] or chunk_file_sha256(parents) != record["parents_sha256"]:
        raise ValueError("Đầu vào đã thay đổi sau khi stage")
    if parents == path.with_name("parents.json"):
        return build_from_directory(record, path)
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / path.name
        shutil.copyfile(path, target)
        shutil.copyfile(parents, target.with_name("parents.json"))
        provenance = path.with_name("chunking_report.json")
        if provenance.exists():
            shutil.copyfile(provenance, target.with_name(provenance.name))
        return build_from_directory(record, target)


def build_from_directory(record, path):
    from qdrant_client import QdrantClient
    from qdrant_client.models import Distance, VectorParams
    from retrieval.build_bm25_index import build_bm25_index

    index, sha = record["index"], record["corpus_sha256"]
    storage = ROOT / index["index_dir"] / "qdrant_storage"
    name, collection = index["es_index"], index["qdrant_collection"]
    with es_client() as es:
        # The builder writes _meta.corpus_sha256 only after a complete bulk load, so an index
        # without it is this release's interrupted build: rerun the upserting builder on it.
        built = False
        if es.indices.exists(index=name):
            metadata = es.indices.get_mapping(index=name)[name]["mappings"].get("_meta", {})
            if metadata.get("corpus_sha256") not in (None, sha):
                raise ValueError(f"Index đã tồn tại: {name}")
            built = metadata.get("corpus_sha256") == sha
        else:
            # Atomically reserve the name before the upserting builder opens it.
            es.indices.create(index=name)
        if built:
            es_count = es.count(index=name)["count"]
        else:
            es_count = build_bm25_index(path, index_name=name, expected_corpus_sha256=sha, client=es)["index_count"]
    storage.parent.mkdir(parents=True, exist_ok=True)
    with closing(QdrantClient(path=str(storage))) as client:
        exists = client.collection_exists(collection)
        if not exists:
            client.create_collection(collection, vectors_config=VectorParams(size=index["dimension"],
                                                                            distance=Distance.COSINE))
    # Metadata is written last too: a collection without it is a partial build of this staged
    # release and is rebuilt from scratch; one with metadata must match the reviewed release.
    partial = exists and _qdrant_metadata(storage, collection) is None
    if exists and not partial and collection_mismatches(record):
        raise ValueError(f"Collection đã tồn tại với metadata khác bản duyệt: {collection}")
    if not exists or partial:
        run("scripts/build_index.py", "--input", path, "--collection", collection,
            "--index-dir", storage.parent, "--model", index["dense_model"], "--expected-corpus-sha256", sha,
            *(["--recreate"] if partial else []))
    if collection_mismatches(record):
        raise ValueError(f"Metadata collection không khớp: {collection}")
    with closing(QdrantClient(path=str(storage))) as client:
        return es_count, client.count(collection, exact=True).count


def _qdrant_metadata(storage, collection):
    try:
        metadata = read_index_metadata(storage, collection)
    except (OSError, ValueError):
        return None
    return metadata if isinstance(metadata, dict) else None


def collection_mismatches(record):
    index = record["index"]
    collection = index["qdrant_collection"]
    try:
        metadata = read_index_metadata(ROOT / index["index_dir"] / "qdrant_storage", collection)
    except (OSError, ValueError) as exc:
        return [f"Không đọc được metadata Qdrant của {collection}: {exc}"]
    if not isinstance(metadata, dict):
        return [f"Thiếu metadata Qdrant hợp lệ cho {collection}"]
    expected = dict(corpus_sha256=record["corpus_sha256"], collection_name=collection,
                    model_name=index["dense_model"], dimension=index["dimension"], mock_mode=False)
    return [f"Metadata Qdrant của {collection}: {key} không khớp bản duyệt"
            for key, value in expected.items()
            if type(metadata.get(key)) is not type(value) or metadata[key] != value]


def anchor_owners(path, aliases):
    owners = {}
    for row in chunks(path):
        doc = row["document_id"]
        ids = [row[k] for k in ("chunk_id", "clause_id", "article_id")]
        number = str(row.get("metadata", {}).get("article_number", row.get("article_number")))
        ids.extend(aliases.get((doc, number), ()))
        for anchor in ids:
            if owners.setdefault(anchor, doc) != doc:
                raise ValueError(f"Anchor thuộc nhiều văn bản: {anchor}")
    return owners


def broken_anchors(old_path, new_path, gold):
    catalog = {r["document_number"]: r["document_id"] for r in read(REFERENCE / "document_versions.json")}
    aliases = {}
    for article in read(REFERENCE / "article_index.json"):
        key = catalog.get(article["document_number"]), str(article["article_number"])
        aliases.setdefault(key, []).append(article["article_id"])
    old, new = (anchor_owners(p, aliases) for p in (old_path, new_path))
    broken = {"dev": [], "test": []}
    for row in gold:
        for key in ("gold_context_ids", "gold_chunk_ids", "gold_clause_ids", "gold_article_ids"):
            for anchor in row.get(key, []):
                if anchor not in new or new[anchor] != old.get(anchor):
                    broken[row["split"]].append({"id": row["id"], "anchor": anchor})
    return broken


def dev_queries(gold):
    official = (ROOT / "evaluation/rubrics/dev_gold_30_ids_v1.txt").read_text(encoding="utf-8-sig")
    eligible = {r["id"] for r in gold if r["split"] == "dev" and r["review_status"] == "source_checked"
                and r.get("gold_context_ids_confirmed") and r.get("gold_context_ids")}
    eligible.difference_update(line.strip() for line in official.splitlines())
    selected = [q for q in read(BENCHMARK / "queries_dev.json") if q["id"] in eligible and q["split"] == "dev"]
    if len(selected) != 45 or len({q["id"] for q in selected}) != 45:
        raise ValueError("Không xác định được đúng 45 câu Dev")
    return selected


def retrieval_metrics(record, path, gold):
    from evaluation.metrics import evaluate
    from reranking.confidence import apply_confidence_threshold, load_confidence_config, load_mmr_config
    from reranking.mmr import select_evidence
    from reranking.reranker import load_reranker_config

    index = record["index"]
    settings = load_settings()
    settings["retrieval"]["corpus_path"] = str(path)
    settings["bm25"]["index"] = index["es_index"]
    settings["dense"].update(collection=index["qdrant_collection"], index_dir=index["index_dir"],
                             model=index["dense_model"])
    with tempfile.TemporaryDirectory() as work:
        directory = Path(work)
        queries, config = directory / "queries.json", directory / "retrieval.yaml"
        write(queries, dump(dev_queries(gold)))
        write(config, yaml.safe_dump(settings))
        reranking = load_reranking()
        reranking["parent_context"]["parents_file"] = str(ROOT / record["parents_path"])
        rerank_config = directory / "reranking.yaml"
        write(rerank_config, yaml.safe_dump(reranking))
        env = {"ELASTICSEARCH_INDEX": index["es_index"], "QDRANT_URL": "",
               "QDRANT_PATH": str(ROOT / index["index_dir"] / "qdrant_storage")}
        es_url = os.getenv("ELASTICSEARCH_URL", "http://localhost:9200")
        run("retrieval/run_dev_retrieval.py", "--config", config, "--queries", queries, "--chunks", path,
            "--elasticsearch-index", index["es_index"], "--collection", index["qdrant_collection"],
            "--elasticsearch-url", es_url, "--output-dir", directory, env=env)
        run("scripts/run_reranker_dev.py", "--queries", queries, "--chunks", path, "--retrieval-config", config,
            "--reranking-config", rerank_config, "--results-dir", directory, "--metrics-dir", directory,
            "--elasticsearch-url", es_url, "--ground-truth", BENCHMARK / "ground_truth.json", env=env)
        confidence, mmr, cfg = load_confidence_config(), load_mmr_config(), load_reranker_config()
        ranked = []
        for item in read(directory / "dev_hybrid_reranker.json"):
            decision = apply_confidence_threshold(item["results"][:cfg.rerank_output_k], confidence)
            selected = select_evidence(decision.kept, mmr, max_evidence=cfg.max_evidence).selected if decision.status == "ok" else []
            ranked.append(dict(query_id=item["query_id"], retrieved_chunk_ids=[r["chunk_id"] for r in selected]))
        results = directory / "selected.json"
        write(results, dump(ranked))
        metrics = evaluate(results, BENCHMARK / "ground_truth.json", ks=(5,))
        if metrics["num_scored_questions"] != 45:
            raise ValueError("Kết quả thiếu câu Dev")
        return {"recall@5": metrics["average"]["strict_match_recall@5"], "mrr@5": metrics["average"]["mrr@5"],
                "ci": metrics["confidence_intervals"]["average"]}


def jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def doc_keys(path):
    keys = set()
    for row in chunks(path):
        key = row.get("doc_key") or row.get("metadata", {}).get("doc_key")
        if key:
            keys.add(str(key).strip())
    return keys


def missing_gold_documents(path, bench):
    """Benchmark v2 gold documents absent from the candidate corpus; Test v2 is only checked, never run."""
    present = doc_keys(path)
    missing = {}
    for split, key in (("dev", "positive"), ("test", "test_positive")):
        if not (ROOT / bench[key]).is_file():
            # Test v2 drafts are not in git (TL review of PR #88); the anchor check still needs them.
            raise ValueError(f"Thiếu {bench[key]}: lấy bản nháp Test v2 từ nhánh data/corpus-v3-staging (PR #77)")
        missing[split] = [{"id": row["id"], "anchor": cit["doc_key"]}
                          for row in jsonl(ROOT / bench[key]) for cit in row.get("gold_citations", [])
                          if str(cit.get("doc_key") or "").strip() not in present]
    return missing


def dev_v2_metrics(record, path, bench):
    """Run the Dev v2 retrieval regression (300 Positive + 60 Negative) on the release's own indexes."""
    index = record["index"]
    out = ROOT / (Path(record["report"]).with_suffix("").as_posix() + "_dev_v2")
    run("scripts/run_corpus_v3_dev_regression.py", "--chunks", path, "--es-index", index["es_index"],
        "--es-url", os.getenv("ELASTICSEARCH_URL", "http://localhost:9200"),
        "--qdrant-dir", ROOT / index["index_dir"] / "qdrant_storage", "--qdrant-collection",
        index["qdrant_collection"], "--staging-dir", ROOT / bench["staging_dir"],
        "--dev-pos", ROOT / bench["positive"], "--dev-neg", ROOT / bench["negative"], "--out-dir", out)
    summary = read(out / "summary.json")
    if summary.get("corpus_sha256") != record["corpus_sha256"]:
        raise ValueError("Kết quả hồi quy Dev v2 không thuộc kho này")
    counts = (summary.get("dev_positive_count"), summary.get("dev_negative_count"))
    if counts != (bench["expected_positive"], bench["expected_negative"]):
        raise ValueError(f"Dev v2 sai số câu: {counts}")
    positive, negative = summary["dev_positive"], summary["dev_negative"]
    return {"recall@5": positive["post_rerank"]["cit_recall@5"],
            "doc_recall@5": positive["post_rerank"]["doc_recall@5"],
            "cit_mrr@10": positive["post_rerank"]["cit_mrr@10"],
            "tvr": min(positive["tvr"], negative["tvr"]),
            "confidence_pass_rate": positive["confidence_pass_rate"],
            "negative_reject_rate": negative["combined_reject_rate"],
            "summary": location(out / "summary.json")}


def regress_dev_v2(record, active, fast, config):
    bench = config["dev_v2"]
    tests = run_pytest(fast)
    retrieval = {}
    with corpus_path(record) as new:
        anchors = missing_gold_documents(new, bench)
        try:
            retrieval["candidate"] = dev_v2_metrics(record, new, bench)
        except subprocess.CalledProcessError as exc:
            retrieval["error"] = str(exc)
    failed = tests["returncode"] != 0 or bool(anchors["dev"]) or "error" in retrieval
    if "candidate" in retrieval:
        candidate = retrieval["candidate"]
        failed |= candidate["tvr"] < bench["min_tvr"]
        previous = ((active or {}).get("regression", {}).get("retrieval_dev_v2", {}).get("candidate"))
        if previous:
            drop = Decimal(str(previous["recall@5"])) - Decimal(str(candidate["recall@5"]))
            retrieval["recall_drop"] = float(drop)
            failed |= drop > Decimal(str(config["max_recall_drop"]))
        else:
            # First release measured on Dev v2: no comparable baseline; the reviewer judges the numbers.
            retrieval["baseline"] = None
    result = dict(status="fail" if failed else "pass", benchmark="dev_v2", pytest=tests, gold_anchor=anchors,
                  retrieval_dev_v2=retrieval)
    if anchors["test"]:
        result["warning"] = "Test v2 cần khóa lại"
        print(result["warning"])
        if not failed:
            result["status"] = "fail_test_anchor"
    return result


def run_pytest(fast):
    args = ["-m", "pytest", "-q", *(FAST if fast else [])]
    result = subprocess.run([sys.executable, *args], cwd=ROOT)
    return {"command": args, "returncode": result.returncode}


def regress(record, active, fast, config):
    gold = read(BENCHMARK / "ground_truth.json")
    tests = run_pytest(fast)
    with corpus_path(active) as old, corpus_path(record) as new:
        anchors = broken_anchors(old, new, gold)
        retrieval = {}
        try:
            retrieval["active"] = retrieval_metrics(active, old, gold)
            retrieval["candidate"] = retrieval_metrics(record, new, gold)
        except subprocess.CalledProcessError as exc:
            retrieval["error"] = str(exc)
    failed = tests["returncode"] != 0 or bool(anchors["dev"]) or "error" in retrieval
    if "candidate" in retrieval:
        drop = Decimal(str(retrieval["active"]["recall@5"])) - Decimal(str(retrieval["candidate"]["recall@5"]))
        retrieval["recall_drop"] = float(drop)
        failed |= drop > Decimal(str(config["max_recall_drop"]))
    result = dict(status="fail" if failed else "pass", pytest=tests, gold_anchor=anchors, retrieval_dev=retrieval)
    if anchors["test"]:
        result["warning"] = "Test v2 cần khóa lại"
        print(result["warning"])
        if not failed:
            result["status"] = "fail_test_anchor"
    return result


def patch_for(record):
    index = record["index"]
    return ("Cập nhật retrieval/config.yaml qua PR:\n\n```yaml\n"
            + yaml.safe_dump({"bm25": {"index": index["es_index"]},
                              "dense": {"collection": index["qdrant_collection"], "model": index["dense_model"],
                                        "index_dir": index["index_dir"]},
                              "retrieval": {"corpus_path": record["chunks_path"]}}, sort_keys=False)
            + "```\n\nCập nhật reranking/config.yaml trong cùng PR:\n\n```yaml\n"
            + yaml.safe_dump({"parent_context": {"parents_file": record["parents_path"]}})
            + "```\n\nCập nhật configs/metadata_extraction.yaml trong cùng PR. "
            + f"Đặt corpus_path thành {record['chunks_path']}, registry_path trỏ tới tệp document_versions "
            + "đã dùng ở bước stage và alias_map_path trỏ tới bảng bí danh tạo từ danh mục đó "
            + "(scripts/build_document_aliases.py). Đặt ambiguous_document_filter theo kết quả đo FR2.2 "
            + "trên Dev của kho mới (feature spec FR2.2 mục 3.2). "
            + "Hoặc đặt enabled: false và ghi rõ lý do trong PR.\n\n"
            + "Lưu bản freeze cũ vào docs/freezes/ và cập nhật docs/test_run_config_freeze.json.")


def load_yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_reranking():
    return load_yaml(ROOT / "reranking/config.yaml")


def settings_mismatches(settings, reranking, metadata, record):
    def field(config, *keys):
        for key in keys:
            if not isinstance(config, dict) or not isinstance(key, str):
                return None
            config = config.get(key)
        return config

    index = record["index"]
    model = field(settings, "dense", "model")
    dimension = field(settings, "dense", "supported_models", model, "dimension")
    errors = []
    for key, actual, expected in (
        ("bm25.index", field(settings, "bm25", "index"), index["es_index"]),
        ("dense.collection", field(settings, "dense", "collection"), index["qdrant_collection"]),
        ("dense.model", model, index["dense_model"]),
        ("dense.supported_models[dense.model].dimension", dimension, index["dimension"]),
    ):
        if type(actual) is not type(expected) or actual != expected:
            errors.append(f"{key} không khớp bản duyệt")
    paths = [
        ("retrieval.corpus_path", field(settings, "retrieval", "corpus_path"), record["chunks_path"]),
        ("dense.index_dir", field(settings, "dense", "index_dir"), index["index_dir"]),
        ("parent_context.parents_file", field(reranking, "parent_context", "parents_file"), record["parents_path"]),
    ]
    enabled = field(metadata, "enabled")
    if enabled is True:
        paths.append(("metadata_extraction.corpus_path", metadata.get("corpus_path"), record["chunks_path"]))
        try:
            registry_sha = chunk_file_sha256(ROOT / metadata.get("registry_path"))
            if registry_sha != record["source"]["document_versions_sha256"]:
                errors.append("metadata_extraction.registry_path: document_versions_sha256 không khớp bản duyệt")
        except (TypeError, ValueError, OSError) as exc:
            errors.append(f"Không đọc được metadata_extraction.registry_path để kiểm tra document_versions_sha256: {exc}")
    elif enabled is not False:
        errors.append("metadata_extraction.enabled phải là true hoặc false")

    for key, actual, expected in paths:
        try:
            if isinstance(actual, str) and actual and (ROOT / actual).resolve() == (ROOT / expected).resolve():
                continue
        except (ValueError, OSError, RuntimeError):
            pass
        errors.append(f"{key} không trỏ tới đường dẫn đã duyệt")
    return errors


def activation_mismatches(record):
    errors = []
    for source in ("HEAD", "đĩa"):
        configs = []
        for path, load in (("retrieval/config.yaml", load_settings), ("reranking/config.yaml", load_yaml),
                           ("configs/metadata_extraction.yaml", load_yaml)):
            try:
                config = yaml.safe_load(git("show", f"HEAD:{path}")) if source == "HEAD" else load(ROOT / path)
            except (ValueError, TypeError, OSError, yaml.YAMLError, subprocess.CalledProcessError) as exc:
                errors.append(f"{source}: không đọc được {path}: {exc}")
                config = {}
            configs.append(config)
        errors.extend(f"{source}: {msg}" for msg in settings_mismatches(*configs, record))
    for path_key, hash_key in (("chunks_path", "corpus_sha256"), ("parents_path", "parents_sha256")):
        try:
            if chunk_file_sha256(ROOT / record[path_key]) != record[hash_key]:
                errors.append(f"{path_key}: {hash_key} không khớp bản duyệt")
        except OSError as exc:
            errors.append(f"Không đọc được {path_key} để kiểm tra {hash_key}: {exc}")
    errors.extend(collection_mismatches(record))
    return errors


def prune(record):
    from scripts.build_index import drop_local_collection
    from embedding.vector_store import index_metadata_path

    index = record["index"]
    settings = load_settings()
    es, collection = index["es_index"], index["qdrant_collection"]
    if es == settings["bm25"]["index"] or collection == settings["dense"]["collection"]:
        raise ValueError("Cấu hình đang dùng chỉ mục này")
    storage = ROOT / index["index_dir"] / "qdrant_storage"
    if Path(collection).name != collection or collection in (".", "..") or not re.fullmatch(r"[\w-]+", es):
        raise ValueError("Tên chỉ mục không hợp lệ")
    with es_client() as client:
        if client.indices.exists(index=es):
            client.indices.delete(index=es)
    drop_local_collection(storage, collection)
    index_metadata_path(storage, collection).unlink(missing_ok=True)


def transition(args, record, active, config):
    step = args.command
    if step == "index":
        require(record, "staged")
        es, dense = build_indexes(record)
        if es != dense or es != record["children"]:
            raise ValueError(f"Số lượng không khớp: ES={es}, Qdrant={dense}, child={record['children']}")
        record["index"].update(es_count=es, qdrant_count=dense, built_at=now())
        record["status"] = "indexed"
    elif step == "regress":
        # A failed or outdated measurement may be rerun; approve reads the latest result.
        require(record, "indexed", "regressed")
        # Void the previous result before measuring again: an error or an interrupted
        # run leaves the release indexed, so approve waits for a completed measurement.
        started = now()
        record["regression"] = dict(status="running", started_at=started, report=record["report"])
        record["status"] = "indexed"
        try:
            if not active or record["previous_release_id"] != active["release_id"]:
                raise ValueError("Phiên bản active đã thay đổi hoặc còn thiếu")
            fast = args.fast or config["regression_mode"] == "fast"
            benchmark = config.get("regression_benchmark", "dev45")
            if benchmark not in ("dev45", "dev_v2"):
                raise ValueError(f"regression_benchmark không hợp lệ: {benchmark}")
            run_regression = regress_dev_v2 if benchmark == "dev_v2" else regress
            result = run_regression(record, active, fast, config)
        except Exception as exc:
            record["regression"] = dict(status="error", error=str(exc), started_at=started, report=record["report"])
            raise
        record["regression"] = {**result, "report": record["report"]}
        record["status"] = "regressed"
    elif step == "approve":
        require(record, "regressed")
        if not args.reviewer.strip() or not args.scope.strip():
            raise ValueError("Cần tên người duyệt và phạm vi")
        # Rejecting a failed release needs no override; only approving one does.
        if not args.reject and record["regression"]["status"] not in ("pass", "fail_test_anchor"):
            if not args.allow_failed_regression or not args.notes.strip():
                raise ValueError("Hồi quy thất bại, cần --allow-failed-regression và --notes")
        status = "rejected" if args.reject else "approved"
        record["review"] = dict(status=status, legal_reviewer=args.reviewer.strip(), scope=args.scope.strip(),
                                notes=args.notes, reviewed_at=now())
        record["status"] = status
    elif step == "activate":
        require(record, "approved")
        if not active or record["previous_release_id"] != active["release_id"]:
            raise ValueError("Phiên bản active đã thay đổi")
        record["activation_patch"] = patch_for(record)
        print(record["activation_patch"])
        if args.confirm:
            mismatches = activation_mismatches(record)
            if mismatches:
                raise ValueError("\n".join(mismatches))
            active["status"], record["status"] = "superseded", "active"
            record["cache_invalidation"] = "api_restart_required"
            print("Hãy khởi động lại API để xóa bộ nhớ đệm trong tiến trình API.")
    elif step == "prune":
        require(record, "superseded", "rejected")
        if not args.yes:
            raise ValueError("Cần --yes để dọn chỉ mục")
        prune(record)
        record["index"]["pruned_at"] = now()


def report(record, previous):
    lines = [f"# {record['release_id']}", "", f"Commit: `{record['source']['git_sha']}`",
             "", "## Thay đổi", "", "| Số lượng | Trước | Sau |", "|---|---:|---:|"]
    for key, label in [("documents", "Văn bản"), ("parents", "Parent"), ("children", "Child")]:
        lines.append(f"| {label} | {(previous or {}).get(key, 0)} | {record[key]} |")
    diff = record["diff"]
    for key, label in [("added", "Thêm"), ("removed", "Bớt"), ("changed", "Đổi")]:
        docs = [f"{d} {record['titles'][d]}" for d in diff["documents_" + key]]
        lines.extend(["", f"- {label}: {diff['children_' + key]} child. Văn bản: " + (", ".join(docs) or "∅")])
    for field in TEMPORAL:
        docs = diff["metadata_changed_documents"][field]
        lines.append(f"- {field}: {diff['metadata_changed_fields'][field]} ({', '.join(docs) or '∅'})")
    for key, title in [("regression", "Hồi quy"), ("review", "Xác nhận pháp lý"), ("history", "Lịch sử")]:
        lines.extend(["", "## " + title, "", "```json", dump(record[key]), "```"])
    if "activation_patch" in record:
        lines.extend(["", record["activation_patch"]])
    write(ROOT / record["report"], "\n".join(lines))


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for step in ("stage", "index", "regress", "approve", "activate", "prune"):
        cmd = commands.add_parser(step)
        cmd.add_argument("--registry", type=Path)
        cmd.add_argument("--reports-dir", type=Path)
        if step == "stage":
            cmd.add_argument("--chunks", type=Path, required=True)
            cmd.add_argument("--parents", type=Path)
            cmd.add_argument("--document-versions", type=Path, default=REFERENCE / "document_versions.json")
            cmd.add_argument("--baseline", action="store_true")
        else:
            cmd.add_argument("--release-id", required=True)
        if step == "regress":
            cmd.add_argument("--fast", action="store_true")
        elif step == "approve":
            cmd.add_argument("--reviewer", required=True)
            cmd.add_argument("--scope", required=True)
            cmd.add_argument("--notes", default="")
            cmd.add_argument("--reject", action="store_true")
            cmd.add_argument("--allow-failed-regression", action="store_true")
        elif step == "activate":
            cmd.add_argument("--confirm", action="store_true")
        elif step == "prune":
            cmd.add_argument("--yes", action="store_true")
    return parser.parse_args(argv)


def load_config():
    return yaml.safe_load((ROOT / "configs/corpus_release.yaml").read_text(encoding="utf-8"))


def execute(args, argv):
    config = load_config()
    registry = args.registry or ROOT / config["registry_path"]
    registry.parent.mkdir(parents=True, exist_ok=True)
    lock = registry.with_suffix(registry.suffix + ".lock")
    lock.touch(exist_ok=False)
    try:
        records = read(registry) if registry.exists() else []
        releases = {r["release_id"]: r for r in records}
        active = next((r for r in records if r["status"] == "active"), None)
        entry = dict(step=args.command, at=now(), by=git_user(), command=argv, result="ok")
        if args.command == "stage":
            record = stage(args, config, active, records)
            directory = args.reports_dir or ROOT / config["reports_dir"]
            record["report"] = location(directory / (record["release_id"] + ".md"))
            records.append(record)
        else:
            record = releases.get(args.release_id)
            if not record:
                raise ValueError(f"Không tìm thấy phiên bản {args.release_id}")
            try:
                transition(args, record, active, config)
            except Exception as exc:
                entry.update(result="error", error=str(exc))
                raise
            finally:
                if not (args.command == "activate" and args.confirm and entry["result"] == "error"):
                    record["history"].append(entry)
                    if args.command == "activate" and active and active["status"] == "superseded":
                        active["history"].append({**entry, "result": "superseded"})
                    write(registry, dump(records))
                    report(record, releases.get(record["previous_release_id"]))
                    if active and active["status"] == "superseded":
                        report(active, releases.get(active["previous_release_id"]))
        if args.command == "stage":
            record["history"].append(entry)
            report(record, active)
            write(registry, dump(records))
        print(f"{record['release_id']} {record['status']}")
        if args.command == "regress":
            print(record["regression"]["status"])
            return int(record["regression"]["status"] == "fail")
        return 0
    finally:
        lock.unlink()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parse(argv)
    try:
        return execute(args, argv)
    except (ValueError, OSError, KeyError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
