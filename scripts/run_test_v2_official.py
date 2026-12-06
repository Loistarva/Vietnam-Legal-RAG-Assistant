"""Run the frozen Benchmark v2 Test through the production AskService (D-22, D-12)."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import re
from statistics import mean
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import yaml

from agent.router.rule_router import CLASSIFIER_VERSION
from evaluation.metrics import _percentile_value, evaluate_answer_run
from evaluation.test_run_freeze import _canonical_sha256, _file_sha256, require_test_set_not_consumed
from generation.prompt_builder import OFFICIAL_PROMPT_B_VERSION
from orchestration.wiring import ServiceSettings, build_ask_service
from reranking.pipeline import load_retrieval_settings
from schemas.models import AskRequest
from scripts.run_mmr_dev_v2_run_b import clause_gold, jsonl, write_json

ROOT = Path(__file__).resolve().parents[1]
CATALOG = Path("configs/missing_facts_taxonomy_v1_1.yaml")
BENCHMARK = ROOT / "data/staging/benchmark_v2_20261201/benchmark_v2_config.json"
METADATA = ROOT / "configs/metadata_extraction.yaml"


def read_frozen(path):
    """Hash exactly the bytes that will be parsed, using the freeze's LF normalization."""
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return data.decode("utf-8-sig"), hashlib.sha256(data).hexdigest()


def require_equal(label, actual, expected):
    if actual != expected:
        raise ValueError(f"{label} mismatch: expected {expected!r}, got {actual!r}")


def git_state(dest, mock):
    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True,
                              encoding="utf-8", errors="surrogateescape").stdout

    # Disable rename detection so both the deletion and the addition are checked.
    status = git("status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all")
    dirty = sorted(entry[3:] for entry in status.split("\0") if entry)
    outside = [name for name in dirty if not (ROOT / name).is_relative_to(dest)]
    if outside and not mock:
        raise ValueError(f"Dirty worktree outside output directory: {', '.join(outside)}")
    return git("rev-parse", "HEAD").strip(), dirty


def preflight(args):
    dest = args.output_dir.resolve()
    if ROOT.is_relative_to(dest):
        raise ValueError("Output directory cannot contain the repository")
    if dest.exists() and not args.resume:
        raise ValueError(f"Output directory already exists: {dest}")
    raw, freeze_sha = read_frozen(args.freeze)
    freeze = json.loads(raw)
    require_equal("schema", freeze["schema"], "test_v2_freeze_v1")
    require_equal("test_set", freeze["test_set"], "test_v2")
    for key in ("corpus_sha256", "router_version", "prompt_version", "frozen_at", "note"):
        if not isinstance(freeze[key], str):
            raise ValueError(f"Invalid freeze field {key}")
    if freeze["metadata_extraction"] not in ("config", "off"):
        raise ValueError("metadata_extraction must be config or off")
    if not isinstance(freeze["config_sha256"], dict) or not freeze["config_sha256"]:
        raise ValueError("Expected config_sha256 to contain frozen config paths")
    for name, expected in freeze["config_sha256"].items():
        path = (ROOT / name).resolve()
        if Path(name).is_absolute() or not path.is_relative_to(ROOT):
            raise ValueError(f"Expected repo-relative config_sha256 path: {name}")
        require_equal(f"config_sha256 {name}", _file_sha256(path), expected)

    policies = json.loads(BENCHMARK.read_text(encoding="utf-8"))["negative_policies"]
    questions = []
    positives = {}
    negatives = {}
    for kind, prefix, items, count in (("positive", "POS", positives, 150), ("negative", "NEG", negatives, 60)):
        raw, digest = read_frozen(ROOT / freeze[f"{kind}_file"])
        require_equal(f"{kind}_sha256", digest, freeze[f"{kind}_sha256"])
        for line in raw.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            qid = row["id"]
            if not re.fullmatch(rf"V2_TEST_{prefix}_[0-9]{{3}}", qid) or qid in items:
                raise ValueError(f"Invalid or duplicate {kind} id: {qid}")
            if not row["as_of_date"]:
                raise ValueError(f"{qid}: missing as_of_date")
            ask_request(row)  # Reject an invalid question/date before consuming any IDs.
            if kind == "negative":
                policy = policies[row["negative_category"]]["expected_policy"]
                require_equal(f"{qid} expected_policy", row["expected_policy"], policy)
            items[qid] = row
            questions.append({key: row[key] for key in ("id", "question", "as_of_date")})
        if not args.mock:
            require_equal(f"{kind} count", len(items), count)
    require_equal("questions_sha256", _canonical_sha256(questions), freeze["questions_sha256"])
    ids = [*positives, *negatives]
    require_equal("test_ids", ids, freeze["test_ids"])
    if not args.mock:
        require_test_set_not_consumed(freeze["questions_sha256"], ids)
    commit, dirty = git_state(dest, args.mock)
    manifest = dict(official=not args.mock, freeze_path=str(args.freeze.resolve()), freeze_sha256=freeze_sha,
                    git_commit=commit, git_dirty_paths=dirty, script_sha256=_file_sha256(Path(__file__)),
                    config_sha256=freeze["config_sha256"], metadata_extraction=freeze["metadata_extraction"],
                    # Where the indexes were served from and on what machine: latency depends on both.
                    services=dict(elasticsearch_url=args.elasticsearch_url, qdrant_url=args.qdrant_url,
                                  qdrant_path=args.qdrant_path),
                    host=dict(platform=platform.platform(), python=platform.python_version(),
                              cpu_count=os.cpu_count()))
    previous = None
    if args.resume:
        previous = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
        for key in ("freeze_sha256", "official", "git_commit", "script_sha256"):
            require_equal(f"resume {key}", previous[key], manifest[key])
    return freeze, positives, negatives, manifest, previous


def ask_request(row):
    return AskRequest(query=row["question"], as_of_date=row["as_of_date"], query_id=row["id"], request_id=row["id"])


def build_service(args, freeze, stack):
    metadata = METADATA
    if freeze["metadata_extraction"] == "off":
        config = yaml.safe_load(metadata.read_text(encoding="utf-8"))
        config["enabled"] = False
        metadata = Path(stack.enter_context(TemporaryDirectory())) / "metadata_extraction.yaml"
        metadata.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    return build_ask_service(ServiceSettings(
        mode="mock" if args.mock else "live", cache_enabled=False, regeneration_enabled=True, litellm_url=None,
        metadata_extraction_config=str(metadata), clarification_catalog=str(args.clarification_catalog),
        elasticsearch_url=args.elasticsearch_url, qdrant_url=args.qdrant_url, qdrant_path=args.qdrant_path,
    ))


def article_targets(corpus, gold, ids):
    """(document_id, article_id) targets; article_id is None for a whole-document citation.

    Precedents ("Nội dung án lệ") and documents without articles ("Toàn văn") are cited as a whole,
    so any citation into that document hits the target.
    """
    documents = {chunk["doc_key"]: chunk["document_id"] for chunk in jsonl(corpus)}
    truth = {}
    for qid in ids:
        targets = set()
        for citation in gold[qid]["gold_citations"]:
            doc = documents.get(citation["doc_key"])
            if doc is None:
                raise ValueError(f"{qid}: unknown Gold doc_key {citation['doc_key']!r}")
            article = str(citation["article"])
            targets.add((doc, f"{doc}_art_{article}" if re.fullmatch(r"\d+[a-z]?", article) else None))
        truth[qid] = targets
    return truth


def _hits(target, citation):
    doc, article_id = target
    return citation["article_id"] == article_id if article_id else citation["document_id"] == doc


def citation_score(record, truth, articles):
    if articles is None:
        [score] = evaluate_answer_run([record], [truth], run="B")["per_question"]
        return {key: score[key] for key in ("citation_recall", "citation_precision")}
    # The shared evaluator has a clause denominator. Run B's article metric uses
    # distinct gold articles and only the citations in the Gate-passed answer.
    cited = record["citations"] if record.get("grounding_status") == "PASS" else []
    return {"citation_recall": sum(any(_hits(t, c) for c in cited) for t in articles) / len(articles),
            "citation_precision": (sum(any(_hits(t, c) for t in articles) for c in cited) / len(cited)
                                   if cited else 0.0)}


def negative_correct(policy, status, route, answer):
    if status == "SUCCESS":
        return False
    if policy == "policy_abstention":
        return status == "ABSTAIN" or (route == "LEGAL_OUT_OF_SCOPE" and not answer)
    if policy == "clarification":
        return status == "NEEDS_CLARIFICATION"
    if policy == "insufficient_evidence_abstention":
        return status == "ABSTAIN"
    raise ValueError(f"Unknown negative policy: {policy}")


def run_question(service, item, truth, articles):
    qid = item["id"]
    try:
        outcome = service.run(ask_request(item))
        response = outcome.response.model_dump(mode="json")
        record = outcome.rag.record.model_dump(mode="json") if outcome.rag else None
        status = response["status"]
    except Exception as exc:
        response, record, status = None, None, "RUNNER_ERROR"
        error_type = type(exc).__name__
    display = response or {}
    route = display.get("route")
    source = None
    if status == "ABSTAIN":
        source = record["abstention_source"] if record else "router"
    row = dict(query_id=qid, response=response, rag_record=record, status=status, route=route,
               grounding_status=display.get("grounding_status"), refusal_source=source)
    if status == "RUNNER_ERROR":
        row["error_type"] = error_type
    if truth is not None:
        scoring_record = record or {"query_id": qid, "citations": []}
        row.update(gold_level="clause" if articles is None else "article",
                   **citation_score(scoring_record, truth, articles))
    else:
        policy = item["expected_policy"]
        row.update(negative_category=item["negative_category"], expected_policy=policy,
                   correct=negative_correct(policy, status, route, display.get("answer")))
    return row


def summarize(rows):
    positive = [r for r in rows if "gold_level" in r]
    negative = [r for r in rows if "negative_category" in r]
    responses = [r["response"] for r in rows if r["response"] is not None]
    latencies = [r["timings"]["total_ms"] for r in responses if r["timings"]["total_ms"] is not None]
    citations = {}
    for level in ("clause", "article", "all"):
        subset = [r for r in positive if level == "all" or r["gold_level"] == level]
        citations[level] = {"count": len(subset), **{
            key: mean(r[key] for r in subset) if subset else None for key in ("citation_recall", "citation_precision")}}
    passed = sum(r["status"] == "SUCCESS" and r["grounding_status"] == "PASS" for r in positive)
    sources = Counter(r["refusal_source"] for r in positive)
    pos = dict(total=len(positive), success=passed, success_rate=passed / len(positive) if positive else None,
               # MIXED_REVIEW may still run RAG; only a router refusal or a NON_LEGAL static reply is blocked.
               blocked_by_router=sum(r["refusal_source"] == "router" or r["route"] == "NON_LEGAL" for r in positive),
               confidence_filter=sources["confidence_filter"], model_abstain=sources["model"],
               needs_clarification=sum(r["status"] == "NEEDS_CLARIFICATION" for r in positive),
               gate_fail=sum(r["grounding_status"] == "FAIL" for r in positive), citations=citations)

    def negative_counts(group):
        correct = sum(r["correct"] for r in group)
        return dict(count=len(group), correct=correct, correct_rate=correct / len(group) if group else None,
                    refusal_sources=dict(Counter(r["refusal_source"] for r in group if r["refusal_source"])))

    categories = sorted({r["negative_category"] for r in negative})
    by_category = {c: negative_counts([r for r in negative if r["negative_category"] == c]) for c in categories}
    disclaimers = sum(bool(r["disclaimer"].strip()) for r in responses)
    return dict(positive=pos, negative=dict(total=negative_counts(negative), by_category=by_category),
                bo_06=dict(responses=len(responses), disclaimer_present=disclaimers,
                           share=disclaimers / len(responses) if responses else None),
                latency_ms=dict(count=len(latencies), p50=_percentile_value(latencies, 0.50),
                                p95=_percentile_value(latencies, 0.95)),
                counts=dict(total=len(rows), by_status=dict(Counter(r["status"] for r in rows))))


def lock_results(stream):
    """A process crash releases this lock, so a subsequent resume needs no manual unlock."""
    stream.seek(0)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        raise ValueError("Cannot lock results.jsonl for exclusive use") from exc


def run(args):
    freeze, positives, negatives, manifest, previous = preflight(args)
    catalog_sha = _file_sha256(args.clarification_catalog)
    if CATALOG.as_posix() in freeze["config_sha256"]:
        require_equal("clarification catalog", catalog_sha, freeze["config_sha256"][CATALOG.as_posix()])
    corpus = load_retrieval_settings()["corpus_path"]
    truth = clause_gold(corpus, positives, positives)
    article_ids = [qid for qid, item in truth.items() if not item["gold_clause_ids"]]
    articles = article_targets(corpus, positives, article_ids) if article_ids else {}
    dest = args.output_dir
    with ExitStack() as stack:
        service = build_service(args, freeze, stack)
        pipeline = service.pipeline
        if not args.mock:
            require_equal("corpus_sha256", pipeline.versions.corpus_version.removeprefix("sha256:"), freeze["corpus_sha256"])
        require_equal("router_version", CLASSIFIER_VERSION, freeze["router_version"])
        require_equal("prompt_version", OFFICIAL_PROMPT_B_VERSION, freeze["prompt_version"])
        generator = pipeline.generator
        identity = dict(model=generator.config.model, model_digest=getattr(generator, "model_digest", None),
                        ollama_version=getattr(generator, "ollama_version", None))
        if not args.mock and not all(identity.values()):
            raise ValueError("Incomplete native Ollama model identity (model, model_digest, ollama_version)")
        settings = dict(**identity, corpus_version=pipeline.versions.corpus_version, router_version=CLASSIFIER_VERSION,
                        prompt_version=OFFICIAL_PROMPT_B_VERSION, clarification_catalog_sha256=catalog_sha)
        if previous:
            for key, value in settings.items():
                require_equal(f"resume {key}", previous[key], value)
        else:
            dest.mkdir(parents=True, exist_ok=False)
        results = dest / "results.jsonl"
        stream = stack.enter_context(results.open("r+b" if previous else "x+b"))
        lock_results(stream)
        if previous:
            manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
        else:
            manifest.update(settings, started_at=datetime.now(UTC).isoformat(), finished_at=None)
            write_json(dest / "manifest.json", manifest)

        items = positives | negatives
        done = {}
        for line in stream:
            row = json.loads(line)
            qid = row["query_id"]
            if qid not in items or qid in done:
                raise ValueError(f"Unknown or duplicate result id: {qid}")
            done[qid] = row
        if manifest["finished_at"] and done.keys() != items.keys():
            raise ValueError("Completed manifest has missing results")
        if done and not line.endswith(b"\n"):
            stream.write(b"\n")
        for qid, item in items.items():
            if qid in done:
                continue
            started = time.perf_counter()
            row = run_question(service, item, truth.get(qid), articles.get(qid))
            stream.write((json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
            stream.flush()
            done[qid] = row
            print(f"{qid} {row['status']} {time.perf_counter() - started:.2f}s", flush=True)
        write_json(dest / "summary.json", summarize(list(done.values())))
        if not manifest["finished_at"]:
            manifest["finished_at"] = datetime.now(UTC).isoformat()
            write_json(dest / "manifest.json", manifest)
    if manifest["official"]:
        print(json.dumps(dict(test_set="test_v2", questions_sha256=freeze["questions_sha256"],
                              test_ids=freeze["test_ids"], consumed_by=[dest.as_posix()], decision="D-12",
                              consumed_at=manifest["finished_at"][:10]), ensure_ascii=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--clarification-catalog", type=Path, default=ROOT / CATALOG)
    for name in ("elasticsearch_url", "qdrant_url", "qdrant_path"):
        parser.add_argument("--" + name.replace("_", "-"), default=os.environ.get(name.upper()))
    args = parser.parse_args(argv)
    try:
        run(args)
    except Exception as exc:
        print(f"Test v2 runner: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
