"""Build, run and compare precomputed Run B on Corpus v3 / Dev v2 Positive."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from fractions import Fraction
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from embedding.vector_store import chunk_file_sha256
from evaluation.metrics import evaluate_answer_run
from orchestration.rag_pipeline import PrecomputedRerankedSource, build_pipeline
from reranking.parent_context import load_parent_context_config
from reranking.pipeline import load_retrieval_settings
from reranking.reranker import load_reranker_config
from scripts.evaluate_mmr_dev import _canonical_sha256, _git_commit, _normalized_file_sha256
from scripts.evaluate_mmr_dev_v2 import DEFAULT_DEV_POS

REPORT = ROOT / "reports/retrieval/mmr_dev_v2"
RUN_B = REPORT / "run_b"
CONFIGS = RUN_B / "configs"
ARTIFACT = RUN_B / "dev_v2_precomputed_top10.json"
SELECTION = REPORT / "mmr_dev_v2_selection.json"


def dev_path(path: Path) -> Path:
    for candidate in (path, path.resolve()):
        if candidate.name.casefold().startswith("test_") or any(
            part.casefold() == "test" for part in candidate.parts
        ):
            raise ValueError(f"Refusing Test input: {path}")
    return path


def positive_id(value: str) -> str:
    if not isinstance(value, str) or not value.startswith("V2_DEV_POS_"):
        raise ValueError(f"Expected V2_DEV_POS_ query ID, got {value!r}")
    return value


def jsonl(path):
    with dev_path(path).open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def index_rows(rows, key):
    indexed = {}
    for row in rows:
        qid = positive_id(row[key])
        if qid in indexed:
            raise ValueError(f"Duplicate query ID: {qid}")
        indexed[qid] = row
    return indexed


def _git_dirty_paths(output_dir: Path) -> list[str] | None:
    """Tracked files that differ from HEAD, other than run outputs and reports.

    Report files (including the other lambda's results) do not change what is measured;
    the configs read from ``reports/`` are hashed separately in the manifest.
    """
    try:
        status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                                check=True, capture_output=True, text=True, encoding="utf-8").stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    skip = ["reports/"]
    try:
        skip.append(output_dir.resolve().relative_to(ROOT.resolve()).as_posix() + "/")
    except ValueError:
        pass
    paths = sorted(line[3:] for line in status.splitlines() if line.strip())
    return [path for path in paths if not path.startswith(tuple(skip))]


def read_json(path):
    return json.loads(dev_path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value, *, lines=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".tmp")
    with pending.open("w", encoding="utf-8", newline="\n") as stream:
        if lines:
            for row in value:
                stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        else:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
    pending.replace(path)


def build_artifact(args):
    if args.artifact.suffix.lower() != ".json":
        raise ValueError("--artifact must be a .json file for the precomputed envelope array")
    selection = read_json(args.selection)
    if _normalized_file_sha256(dev_path(args.dump)) != selection["dump_sha256"]:
        raise ValueError("Rerank dump SHA-256 differs from selection.dump_sha256")
    dump = index_rows(jsonl(args.dump), "query_id")
    gold = index_rows(jsonl(args.dev_pos), "id")
    if not dump or dump.keys() != gold.keys():
        raise ValueError(f"Dev v2 dump/Gold ID mismatch: {sorted(dump.keys() ^ gold.keys())}")
    settings = load_retrieval_settings(dev_path(args.retrieval_config))
    reranker = load_reranker_config(dev_path(args.rerank_config))
    corpus = dev_path(settings["corpus_path"])
    chunks = dev_path(args.chunks) if args.chunks else corpus
    digest = chunk_file_sha256(chunks)
    if chunks.resolve() != corpus.resolve() and digest != chunk_file_sha256(corpus):
        raise ValueError("Chunk SHA-256 differs from configured retrieval.corpus_path")

    wanted = {hit["chunk_id"] for row in dump.values() for hit in row["rows"]}
    by_chunk = {}
    for chunk in jsonl(chunks):
        cid = chunk["chunk_id"]
        if cid in wanted:
            if cid in by_chunk:
                raise ValueError(f"Duplicate corpus chunk_id: {cid}")
            by_chunk[cid] = chunk
    retriever = {key: settings[key] for key in ("retrieval_top_k", "rrf_k", "dense_model")}
    retriever["corpus_sha256"] = digest
    config = {"retriever": retriever, "reranker": vars(reranker)}
    envelopes = []
    for qid, row in dump.items():
        if row["as_of_date"] != gold[qid]["as_of_date"]:
            raise ValueError(f"{qid}: dump and Gold as_of_date differ")
        results = []
        for rank, hit in enumerate(row["rows"], 1):
            cid = hit["chunk_id"]
            if cid not in by_chunk:
                raise ValueError(f"{qid}: missing corpus chunk_id {cid}")
            chunk = by_chunk[cid]
            if hit["rank"] != rank or not chunk["chunk_text"].strip():
                raise ValueError(f"{qid}: invalid rank or empty chunk_text for {cid}")
            fields = ("chunk_id", "chunk_text", "parent_clause_id", "document_id", "validity_status")
            result = {key: chunk[key] for key in fields}
            for key in ("parent_id", "article_id", "clause_id", "rank", "reranker_score"):
                result[key] = hit[key]
            meta = {**chunk["metadata"], **hit["metadata"]}
            for key in ("breadcrumb", "effective_from", "effective_to"):
                if key in chunk:
                    meta[key] = chunk[key]
            result["metadata"] = meta
            results.append(result)
        envelopes.append({"query_id": qid, "query": gold[qid]["question"], "as_of_date": row["as_of_date"],
                          "config": config, "results": results})
    PrecomputedRerankedSource(envelopes, expected_corpus_sha256=digest,
                              expected_candidate_text=reranker.candidate_text, rerank_output_k=reranker.rerank_output_k)
    write_json(args.artifact, envelopes)


def select_ids(args, gold):
    if args.ids is None:
        grid = read_json(args.selection)["grid"]
        matches = [row["changed_query_ids"] for row in grid if row["lambda"] == 0.8]
        if len(matches) != 1:
            raise ValueError("Expected exactly one lambda=0.8 row in the selection grid")
        ids = matches[0]
    else:
        ids = args.ids
    ids = [positive_id(qid) for qid in ids]
    if not ids or len(set(ids)) != len(ids) or set(ids) - gold.keys():
        raise ValueError("Expected unique, nonempty IDs present in Dev v2 Positive Gold")
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be positive")
    return ids[:args.limit]


def clause_gold(corpus, gold, ids):
    """Resolve benchmark doc_key against the entire corpus, independently of retrieval hits."""
    documents = {}
    for chunk in jsonl(corpus):
        key, doc = chunk["doc_key"], chunk["document_id"]
        if documents.setdefault(key, doc) != doc:
            raise ValueError(f"Ambiguous corpus doc_key: {key}")
    truth = {}
    for qid in ids:
        clauses = []
        citations = gold[qid]["gold_citations"]
        if not citations:
            raise ValueError(f"{qid}: empty gold_citations")
        for citation in citations:
            doc = documents.get(citation["doc_key"])
            if doc is None:
                raise ValueError(f"{qid}: unknown Gold doc_key {citation['doc_key']!r}")
            article, clause = citation["article"], citation["clause"]
            if clause:
                if not all(re.fullmatch(r"\d+[a-z]?", str(label)) for label in (article, clause)):
                    raise ValueError(f"{qid}: unsupported Gold article/clause {article!r}/{clause!r}")
                clauses.append(f"{doc}_art_{article}_clause_{clause}")
        # The shared scorer has a clause-level denominator. Partially scoring a
        # mixed question would silently discard some of its annotated targets.
        truth[qid] = {"id": qid, "gold_clause_ids": clauses if len(clauses) == len(citations) else []}
    return truth


def article_gold(corpus, gold, ids):
    """Gold (document, article) targets for every Gold citation, clause-level or not (secondary metric)."""
    documents = {chunk["doc_key"]: chunk["document_id"] for chunk in jsonl(corpus)}
    truth = {}
    for qid in ids:
        targets = set()
        for citation in gold[qid]["gold_citations"]:
            doc = documents.get(citation["doc_key"])
            if doc is None or not re.fullmatch(r"\d+[a-z]?", str(citation["article"])):
                raise ValueError(f"{qid}: unsupported Gold citation {citation!r}")
            targets.add(f"{doc}_art_{citation['article']}")
        truth[qid] = targets
    return truth


def article_recall(row, targets):
    """Share of Gold articles cited in the final answer (citations of a non-PASS answer are not shown)."""
    cited = {c["article_id"] for c in row["citations"]} if row["grounding_status"] == "PASS" else set()
    return Fraction(len(cited & targets), len(targets))


def run_query(pipeline, item, truth):
    qid = item["id"]
    started = time.perf_counter()
    try:
        run = pipeline.run(query_id=qid, query=item["question"], as_of_date=item["as_of_date"],
                           as_of_date_source="benchmark")
    except Exception as exc:
        return {"query_id": qid, "status": "ERROR", "error_type": type(exc).__name__, "error": str(exc),
                "grounding_status": None, "citations": [], "evidence_chunk_ids": [],
                "latency_ms": (time.perf_counter() - started) * 1000}
    record = run.record.model_dump(mode="json")
    # Score the complete trace so the shared Run B evaluator can recover Gate-rejected attempts.
    [score] = evaluate_answer_run([record], [truth], run="B")["per_question"]
    return {"query_id": qid, "status": "SUCCESS", "grounding_status": record["grounding_status"],
            "citations": record["citations"], "latency_ms": record["latency_ms"],
            "evidence_chunk_ids": [e.chunk_id for e in run.payload.evidence_items] if run.payload else [],
            "citation_scores": score if "citation_recall" in score else None}


def summarize(rows):
    scores = [row["citation_scores"] for row in rows if row["citation_scores"] is not None]
    passes = sum(row["grounding_status"] == "PASS" for row in rows)
    return {"citation_scored": len(scores),
            "citation_recall": mean(s["citation_recall"] for s in scores) if scores else None,
            "citation_precision": mean(s["citation_precision"] for s in scores) if scores else None,
            "gate_pass": passes, "gate_total": len(rows), "gate_pass_rate": passes / len(rows) if rows else None}


def run_batch(args):
    gold = index_rows(jsonl(args.dev_pos), "id")
    ids = select_ids(args, gold)
    settings = load_retrieval_settings(dev_path(args.retrieval_config))
    corpus = dev_path(settings["corpus_path"])
    corpus_sha256 = chunk_file_sha256(corpus)
    truth = clause_gold(corpus, gold, ids)
    parent = load_parent_context_config(dev_path(args.rerank_config))
    if parent.enabled:
        dev_path(parent.parents_file)
    pipeline = build_pipeline(precomputed=dev_path(args.artifact), retrieval_config=args.retrieval_config,
                              rerank_config=args.rerank_config, confidence_config=dev_path(args.confidence_config))
    if pipeline.versions.corpus_version != f"sha256:{corpus_sha256}":
        raise ValueError(f"{corpus} changed while the run was starting; start it again")
    for qid in pipeline.source.envelopes:
        positive_id(qid)
    for qid in ids:
        pipeline.source.fetch(query_id=qid, query=gold[qid]["question"], as_of_date=gold[qid]["as_of_date"])
    digest = pipeline.generator.model_digest
    commit = _git_commit()
    dirty = _git_dirty_paths(args.output_dir)
    if not digest or commit == "unknown" or dirty is None:
        raise ValueError("Run provenance requires a model digest, git commit and git status")
    manifest = {key + "_sha256": _normalized_file_sha256(getattr(args, key))
                for key in ("artifact", "retrieval_config", "rerank_config", "confidence_config", "dev_pos")}
    # git_commit names the pipeline code; the script and any uncommitted tracked files are
    # recorded separately so the measurement can be reproduced exactly. corpus_sha256 is the
    # corpus the Gold doc_keys were resolved against (clause Gold here, article Gold in compare).
    manifest.update(git_commit=commit, git_dirty_paths=dirty, corpus_sha256=corpus_sha256,
                    measurement_script_sha256=_normalized_file_sha256(Path(__file__)),
                    model=pipeline.generator.config.model, model_digest=digest,
                    mmr=pipeline.mmr.describe(), effective_lambda=pipeline.mmr.lambda_ if pipeline.mmr.enabled else 1.0,
                    rerank_output_k=pipeline.rerank_output_k, max_evidence=pipeline.max_evidence,
                    confidence=pipeline.confidence.describe(), query_ids=ids, query_ids_sha256=_canonical_sha256(ids))
    dest = args.output_dir
    path, results = dest / "manifest.json", dest / "results.jsonl"
    if path.exists():
        if read_json(path) != manifest:
            raise ValueError("Cannot resume: manifest differs from current run")
    elif results.exists():
        raise ValueError("Cannot resume results without a manifest")
    else:
        write_json(path, manifest)
    rows = index_rows(jsonl(results), "query_id") if results.exists() else {}
    if rows.keys() - set(ids):
        raise ValueError("Unexpected query IDs in existing results")
    for qid in ids:
        if qid not in rows:
            rows[qid] = run_query(pipeline, gold[qid], truth[qid])
            # At most 300 compact rows. Atomic replacement keeps the previous
            # checkpoint readable if interrupted in the middle of a write.
            write_json(results, rows.values(), lines=True)
    completed = [row for row in rows.values() if row["status"] == "SUCCESS"]
    summary = summarize(completed)
    summary.update(errors=len(rows) - len(completed),
                   unscored_gold_ids=[qid for qid in ids if not truth[qid]["gold_clause_ids"]])
    write_json(dest / "summary.json", summary)


def recorded_corpus_sha256(manifests, artifact: Path | None) -> tuple[str, str]:
    """The corpus the runs were scored against, and where that digest comes from.

    Manifests written before ``corpus_sha256`` existed do not record it. For those the digest is read
    from the precomputed artifact the runs used, and only after the artifact matches their
    ``artifact_sha256``; it is never assumed from the corpus on disk.
    """
    recorded = {manifest.get("corpus_sha256") for manifest in manifests}
    if len(recorded) != 1:
        raise ValueError("Cannot compare runs with different corpus_sha256")
    [digest] = recorded
    if digest:
        return digest, "manifest"
    if artifact is None or not artifact.is_file():
        raise ValueError("The runs' manifests lack corpus_sha256: pass --artifact with the precomputed "
                         "artifact they used, or rerun both lambdas")
    if _normalized_file_sha256(dev_path(artifact)) != manifests[0]["artifact_sha256"]:
        raise ValueError(f"{artifact} is not the runs' artifact: artifact_sha256 differs from the manifests")
    digests = {(envelope.get("config") or {}).get("retriever", {}).get("corpus_sha256")
               for envelope in read_json(artifact)}
    if len(digests) != 1 or None in digests:
        raise ValueError(f"{artifact}: expected one corpus_sha256 across envelopes, found {sorted(map(str, digests))}")
    return digests.pop(), "artifact"


def compare(args):
    runs = []
    manifests = []
    for directory, lam in ((args.baseline, 1.0), (args.candidate, 0.8)):
        manifest = read_json(directory / "manifest.json")
        if manifest["effective_lambda"] != lam:
            raise ValueError(f"{directory}: expected effective lambda {lam}")
        rows = index_rows(jsonl(directory / "results.jsonl"), "query_id")
        if rows.keys() - set(manifest["query_ids"]):
            raise ValueError(f"{directory}: results outside manifest")
        manifests.append(manifest)
        runs.append(rows)
    for key in ("git_commit", "artifact_sha256", "dev_pos_sha256", "retrieval_config_sha256",
                "rerank_config_sha256", "model", "model_digest", "confidence"):
        if manifests[0][key] != manifests[1][key]:
            raise ValueError(f"Cannot compare runs with different {key}")
    # Manifests written before these fields existed lack both; they compare equal as None.
    for key in ("measurement_script_sha256", "git_dirty_paths"):
        if manifests[0].get(key) != manifests[1].get(key):
            raise ValueError(f"Cannot compare runs with different {key}")
    # Stored citation scores were computed against the Gold and corpus the runs recorded.
    # Rescoring them against other files would mix old and new scores, so refuse instead.
    for key, path in (("dev_pos_sha256", args.dev_pos), ("retrieval_config_sha256", args.retrieval_config)):
        if _normalized_file_sha256(dev_path(path)) != manifests[0][key]:
            raise ValueError(f"{path} differs from the runs' {key}; rerun both lambdas on the current file")
    # The same config path can hold a rebuilt corpus, which would remap doc_key -> document_id
    # for the article Gold below; check the content, not only the YAML.
    corpus_sha256, corpus_source = recorded_corpus_sha256(manifests, args.artifact)
    settings = load_retrieval_settings(dev_path(args.retrieval_config))
    corpus = dev_path(settings["corpus_path"])
    if chunk_file_sha256(corpus) != corpus_sha256:
        raise ValueError(f"{corpus} differs from the runs' corpus_sha256; rerun both lambdas on the current corpus")
    locked = manifests[0]["query_ids"]
    if sorted(locked) != sorted(manifests[1]["query_ids"]):
        raise ValueError("Cannot compare runs with different locked query_ids")
    left, right = runs
    requested = set(locked)
    paired = sorted(qid for qid in left.keys() & right.keys() if left[qid]["status"] == right[qid]["status"] == "SUCCESS")
    summaries = [summarize([rows[qid] for qid in paired]) for rows in runs]
    diffs = []
    unscored = []
    for qid in paired:
        a, b = left[qid]["citation_scores"], right[qid]["citation_scores"]
        if (a is None) != (b is None):
            raise ValueError(f"{qid}: inconsistent Gold scoring coverage")
        if a is None:
            unscored.append(qid)
        else:
            diffs.append(Fraction(b["gold_clauses_cited"], b["gold_clauses"])
                         - Fraction(a["gold_clauses_cited"], a["gold_clauses"]))
    delta = mean(diffs) if diffs else None
    gold = index_rows(jsonl(args.dev_pos), "id")
    articles = article_gold(corpus, gold, paired)
    article_diffs = [article_recall(right[qid], articles[qid]) - article_recall(left[qid], articles[qid])
                     for qid in paired]
    for summary, rows in zip(summaries, runs, strict=True):
        values = [article_recall(rows[qid], articles[qid]) for qid in paired]
        summary["article_recall"] = float(mean(values)) if values else None
    for summary, rows in zip(summaries, runs, strict=True):
        summary["errors"] = sum(row["status"] == "ERROR" for row in rows.values())
    excluded = sorted(requested - set(paired))
    # Acceptance is decided on the whole locked population: a missing or ERROR row in either
    # run leaves the result incomplete, never a pass computed on the remaining queries.
    gaps = {name: {"missing_ids": [qid for qid in locked if qid not in rows],
                   "error_ids": [qid for qid in locked if qid in rows and rows[qid]["status"] != "SUCCESS"]}
            for name, rows in zip(("baseline", "candidate"), runs, strict=True)}
    if excluded:
        verdict = "incomplete"
    elif not diffs:
        verdict = "no_scored_queries"
    else:
        verdict = "pass" if delta >= Fraction(-2, 100) else "fail"
    acceptance = {"status": verdict, "locked_ids": len(locked), **gaps,
                  "rule": "Every locked query ID is SUCCESS in both runs, and the paired Citation Recall "
                          "delta over clause-scored queries is at least -0.02"}
    report = {"acceptance": acceptance, "pass": verdict == "pass",
              "provenance": {**{key: manifests[0].get(key) for key in
                                ("git_commit", "git_dirty_paths", "measurement_script_sha256", "dev_pos_sha256",
                                 "retrieval_config_sha256", "artifact_sha256")},
                             "corpus_sha256": corpus_sha256, "corpus_sha256_source": corpus_source},
              "baseline": summaries[0], "candidate": summaries[1], "paired_ids": paired,
              "excluded_ids": excluded, "unscored_gold_ids": unscored,
              "citation_population": "Paired successful queries with all Gold targets annotated at clause level",
              "recall_increased": sum(d > 0 for d in diffs), "recall_decreased": sum(d < 0 for d in diffs),
              "delta_citation_recall": float(delta) if diffs else None,
              "article_population": "Paired successful queries, every Gold citation at article level; "
                                    "only citations of Gate PASS answers count",
              "delta_article_recall": float(mean(article_diffs)) if article_diffs else None,
              "article_recall_increased": sum(d > 0 for d in article_diffs),
              "article_recall_decreased": sum(d < 0 for d in article_diffs)}
    write_json(args.output, report)
    print("lambda  Citation Recall  Citation Precision  Scored  Gate PASS  ERROR")
    for lam, s in zip((1.0, 0.8), summaries, strict=True):
        print(f"{lam:6}  {str(s['citation_recall']):15}  {str(s['citation_precision']):18}  "
              f"{s['citation_scored']:6}  {s['gate_pass']}/{s['gate_total']}        {s['errors']}")
    print(f"Paired: {len(paired)}, excluded (missing/error): {len(excluded)}, "
          f"unscored Gold: {len(unscored)}, increased: {report['recall_increased']}, "
          f"decreased: {report['recall_decreased']}, delta: {report['delta_citation_recall']}")
    print(f"Acceptance: {verdict} ({len(locked)} locked IDs, pass: {report['pass']})")
    print(f"Article recall (secondary, all paired): {summaries[0]['article_recall']} -> "
          f"{summaries[1]['article_recall']}, delta: {report['delta_article_recall']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    build = subs.add_parser("build-artifact")
    run = subs.add_parser("run")
    for sub in (build, run):
        sub.add_argument("--artifact", type=Path, default=ARTIFACT)
        sub.add_argument("--dev-pos", type=Path, default=DEFAULT_DEV_POS)
        sub.add_argument("--selection", type=Path, default=SELECTION)
        sub.add_argument("--retrieval-config", type=Path, default=CONFIGS / "retrieval_v3.yaml")
        sub.add_argument("--rerank-config", type=Path, default=CONFIGS / "rerank_v3.yaml")
    build.add_argument("--dump", type=Path, default=REPORT / "dev_v2_rerank_top10.jsonl")
    build.add_argument("--chunks", type=Path, help="Defaults to retrieval.corpus_path")
    run.add_argument("--confidence-config", type=Path, required=True)
    run.add_argument("--output-dir", type=Path, required=True)
    run.add_argument("--ids", nargs="+", metavar="V2_DEV_POS_ID")
    run.add_argument("--limit", type=int)
    comp = subs.add_parser("compare")
    comp.add_argument("--baseline", type=Path, default=RUN_B / "l10")
    comp.add_argument("--candidate", type=Path, default=RUN_B / "l08")
    comp.add_argument("--output", type=Path, default=RUN_B / "comparison.json")
    comp.add_argument("--dev-pos", type=Path, default=DEFAULT_DEV_POS)
    comp.add_argument("--retrieval-config", type=Path, default=CONFIGS / "retrieval_v3.yaml")
    comp.add_argument("--artifact", type=Path, default=ARTIFACT,
                      help="Read only for manifests without corpus_sha256: the precomputed artifact the runs used")
    args = parser.parse_args(argv)
    {"build-artifact": build_artifact, "run": run_batch, "compare": compare}[args.command](args)


if __name__ == "__main__":
    main()
