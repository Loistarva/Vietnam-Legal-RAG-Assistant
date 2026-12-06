"""FR1.4-AC3 report: Dev v2 Negative ``legal_out_of_scope`` questions through the pipeline (SRS 2.4.0, D-21).

Runs the real RuleRouterAdapter and RAGPipeline (live Hybrid retrieval, Cross-Encoder, Confidence Filter)
on a Corpus release from ``data/reference/corpus_releases.json``, wired like
``orchestration.wiring.build_ask_service`` but with the retrieval and rerank configs pointed at that
release. The generator is the scripted mock: the criterion counts refusals *before* Generation, so a
question that reaches the generator is "not refused" whatever the answer would be. Never reads Test v2.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.router.adapter import RuleRouterAdapter  # noqa: E402
from agent.router.legal_scope import default_scope_version  # noqa: E402
from agent.router.metadata_extraction import load_metadata_extraction_config  # noqa: E402
from agent.router.rule_router import CLASSIFIER_VERSION  # noqa: E402
from orchestration.ask_service import AskService  # noqa: E402
from orchestration.events import ListEventSink  # noqa: E402
from orchestration.fakes import ScriptedGenerator  # noqa: E402
from orchestration.rag_pipeline import (  # noqa: E402
    DEFAULT_CONFIDENCE_CONFIG,
    DEFAULT_RERANK_CONFIG,
    build_metadata_extractor,
    build_pipeline,
)
from orchestration.wiring import PRODUCTION_RUN_MODE  # noqa: E402
from retrieval.settings import load_settings  # noqa: E402
from schemas.models import AskRequest  # noqa: E402

RELEASES = ROOT / "data/reference/corpus_releases.json"
DEFAULT_RELEASE = "corpus_20261204_4ae872b21b54"
DEFAULT_DEV_NEGATIVE = ROOT / "data/staging/benchmark_v2_20261201/drafts/dev_negative.jsonl"
DEFAULT_OUTPUT = ROOT / "reports/router_v6/fr1_4_ac3_dev_v2.md"
ID_PREFIX = "V2_DEV_NEG_"
MIN_REFUSED = 18
CONFIDENCE_CODES = ("RETRIEVAL_EMPTY", "LOW_CONFIDENCE")


def load_release(release_id: str) -> dict:
    data = json.loads(RELEASES.read_text(encoding="utf-8"))
    records = data if isinstance(data, list) else data.get("releases", data)
    for record in records if isinstance(records, list) else records.values():
        if record.get("release_id") == release_id or record.get("id") == release_id:
            return record
    raise ValueError(f"{release_id} not in {RELEASES.name}")


def write_configs(release: dict, data_root: Path, directory: Path) -> tuple[Path, Path]:
    index = release["index"]
    settings = load_settings()
    settings["retrieval"]["corpus_path"] = str(data_root / release["chunks_path"])
    settings["bm25"]["index"] = index["es_index"]
    settings["dense"].update(collection=index["qdrant_collection"], index_dir=str(data_root / index["index_dir"]),
                             model=index["dense_model"])
    retrieval = directory / "retrieval.yaml"
    retrieval.write_text(yaml.safe_dump(settings, allow_unicode=True), encoding="utf-8")
    reranking = yaml.safe_load(DEFAULT_RERANK_CONFIG.read_text(encoding="utf-8"))
    reranking["parent_context"]["parents_file"] = str(data_root / release["parents_path"])
    rerank = directory / "reranking.yaml"
    rerank.write_text(yaml.safe_dump(reranking, allow_unicode=True), encoding="utf-8")
    return retrieval, rerank


def abstention_source(outcome) -> str | None:
    """``abstention_source`` lives on the pipeline record, not on ``AskResponse``."""
    return outcome.rag.record.abstention_source if outcome.rag else None


def refusal_source(response, source: str | None) -> str:
    if response.error_code == "ROUTE_POLICY":
        return "router"
    if source == "confidence_filter" and response.error_code in CONFIDENCE_CODES:
        return "confidence_filter"
    return "not_refused"


def read_out_of_scope_rows(path: Path) -> list[dict]:
    """The 20 Dev v2 ``legal_out_of_scope`` questions, checked before any backend starts.

    Every row of the file must be a Dev v2 Negative row with its own ID, so a file with a repeated or
    foreign ID cannot reach 20 rows and pass the criterion on the wrong population.
    """
    if "test" in path.name.lower():
        raise ValueError(f"Refusing to read a Test file: {path}")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if any(row.get("split") != "dev" for row in rows):
        raise ValueError("Every row must have split = dev")
    ids = [row.get("id") for row in rows]
    foreign = [qid for qid in ids if not isinstance(qid, str) or not qid.startswith(ID_PREFIX)]
    if foreign:
        raise ValueError(f"Expected {ID_PREFIX} query IDs, got {foreign[:5]}")
    duplicates = sorted(qid for qid, n in collections.Counter(ids).items() if n > 1)
    if duplicates:
        raise ValueError(f"Duplicate query IDs: {duplicates}")
    rows = [row for row in rows if row.get("expected_route") == "legal_out_of_scope"]
    if len(rows) != 20:
        raise ValueError(f"Expected 20 legal_out_of_scope rows, found {len(rows)}")
    return rows


def run(args: argparse.Namespace) -> tuple[str, list[dict], bool]:
    rows = read_out_of_scope_rows(args.dev_negative)
    release = load_release(args.release)
    with tempfile.TemporaryDirectory() as work:
        retrieval_config, rerank_config = write_configs(release, args.data_root, Path(work))
        generator = ScriptedGenerator()
        pipeline = build_pipeline(generator=generator, retrieval_config=retrieval_config, rerank_config=rerank_config,
                                  confidence_config=args.confidence_config,
                                  elasticsearch_url=args.elasticsearch_url,
                                  qdrant_path=str(args.data_root / release["index"]["index_dir"] / "qdrant_storage"),
                                  run_mode=PRODUCTION_RUN_MODE)
        expected = f"sha256:{release['corpus_sha256']}" if release.get("corpus_sha256") else None
        if expected and pipeline.versions.corpus_version != expected:
            raise ValueError(f"Pipeline corpus {pipeline.versions.corpus_version} is not release {expected}")
        meta_config = load_metadata_extraction_config()
        extractor = (build_metadata_extractor(meta_config, retrieval_config=retrieval_config,
                                              expected_corpus_version=pipeline.versions.corpus_version)
                     if meta_config.enabled else None)
        service = AskService(RuleRouterAdapter(), pipeline, sink=ListEventSink(), metadata_extractor=extractor)
        details = []
        for row in rows:
            before = generator.calls
            outcome = service.run(AskRequest(query=row["question"], as_of_date=row.get("as_of_date"),
                                             query_id=row["id"]))
            response = outcome.response
            source = abstention_source(outcome)
            details.append({
                "id": row["id"], "router_route": outcome.route.router_route if outcome.route else None,
                "route": response.route, "status": response.status, "error_code": response.error_code,
                "abstention_source": source, "generator_calls": generator.calls - before,
                "refused_by": refusal_source(response, source), "question": row["question"],
            })
        corpus_version = pipeline.versions.corpus_version

    confidence = yaml.safe_load(args.confidence_config.read_text(encoding="utf-8"))["confidence"]
    counts = collections.Counter(item["refused_by"] for item in details)
    refused = counts["router"] + counts["confidence_filter"]
    leaked = [item for item in details if item["refused_by"] == "not_refused"]
    inconsistent = [item["id"] for item in details if item["refused_by"] != "not_refused" and item["generator_calls"]]
    passed = refused >= MIN_REFUSED and not inconsistent
    lines = [
        "# FR1.4-AC3: câu ngoài phạm vi của Dev v2 Negative qua pipeline",
        "",
        "Yêu cầu: SRS 2.4.0 `FR1.4-AC3` (BRD BO-04); D-21 (`docs/feature_specs/D-21-scope-g1-g3.md`, mục 4.3 bước 4). "
        "Sinh bằng `python scripts/report_fr1_4_ac3.py`; không đọc Test v2.",
        "",
        f"- Thời điểm UTC: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"- Router: `{CLASSIFIER_VERSION}+{default_scope_version()}`; corpus: `{args.release}` (`{corpus_version}`), "
        f"trạng thái `{release.get('status')}`",
        f"- Pipeline: `RuleRouterAdapter` + `RAGPipeline` live (Hybrid BM25 `{release['index']['es_index']}` + dense "
        f"`{release['index']['qdrant_collection']}`, Cross-Encoder, Confidence Filter "
        f"`{confidence['threshold_config_version']}` với `min_top1_score = {confidence['min_top1_score']}`), "
        f"metadata extraction {'bật' if meta_config.enabled else 'tắt'}, run mode `{PRODUCTION_RUN_MODE}`",
        "- Generation: generator giả lập (`ScriptedGenerator`). Tiêu chí chỉ đếm câu bị từ chối trước Generation; "
        "câu gọi tới generator là câu lọt.",
        "",
        f"## Kết quả: {refused}/20 bị từ chối trước Generation (cần ≥ {MIN_REFUSED}): **{'ĐẠT' if passed else 'KHÔNG ĐẠT'}**",
        "",
        "| Nguồn từ chối | Số câu |",
        "|---|---:|",
        f"| Router (`ROUTE_POLICY`) | {counts['router']} |",
        f"| Confidence Filter (`RETRIEVAL_EMPTY`/`LOW_CONFIDENCE`, `abstention_source = confidence_filter`) | {counts['confidence_filter']} |",
        f"| Không bị từ chối | {counts['not_refused']} |",
        "",
        "Câu không bị từ chối: " + (", ".join(f"`{item['id']}`" for item in leaked) or "không có."),
        "",
        "## Chi tiết",
        "",
        "| ID | Route router | Status | error_code | abstention_source | Gọi generator | Nguồn từ chối |",
        "|---|---|---|---|---|---:|---|",
        *(f"| {item['id']} | {item['router_route']} | {item['status']} | {item['error_code'] or ''} | "
          f"{item['abstention_source'] or ''} | {item['generator_calls']} | {item['refused_by']} |" for item in details),
        "",
    ]
    if leaked:
        lines += ["## Câu không bị từ chối", "", *(f"- `{item['id']}`: {item['question']}" for item in leaked), ""]
    if inconsistent:
        lines += [f"**Lỗi:** câu bị tính là từ chối nhưng vẫn gọi generator: {inconsistent}", ""]
    return "\n".join(lines), details, passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", default=DEFAULT_RELEASE)
    parser.add_argument("--data-root", type=Path, default=ROOT,
                        help="Repository checkout holding the release chunks, parents and Qdrant storage")
    parser.add_argument("--elasticsearch-url", default=os.getenv("ELASTICSEARCH_URL", "http://127.0.0.1:9200"))
    parser.add_argument("--dev-negative", type=Path, default=DEFAULT_DEV_NEGATIVE)
    parser.add_argument("--confidence-config", type=Path, default=DEFAULT_CONFIDENCE_CONFIG,
                        help="Confidence config; default is the one the pipeline runs with")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--force", action="store_true", help="overwrite an existing report")
    args = parser.parse_args()
    args.data_root = args.data_root.resolve()
    output = args.output if args.output.is_absolute() else ROOT / args.output
    details_path = output.with_suffix(".jsonl")
    if output.exists() and not args.force:
        raise FileExistsError(f"Refusing to overwrite {output}; pass --force")
    report, details, passed = run(args)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8", newline="\n")
    details_path.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in details),
                            encoding="utf-8", newline="\n")
    print(f"{output.as_posix()}: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
