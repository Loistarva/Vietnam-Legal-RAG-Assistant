"""Preflight/run/verify/evaluate for Dev 2. No synthetic official results or raw debug logs."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from model_gateway.llm_gateway import DEFAULT_CONFIG_PATH, QwenGateway  # noqa: E402
from model_gateway.run_metadata import (  # noqa: E402
    CONFIG_TO_RUNTIME_FIELD_MAP, _canonical_json_sha256, _compare_runtime_with_model_config,
    collect_git_state, collect_hardware_profile, sha256_file, validate_run_manifest,
)
from orchestration.summarization_service import SummarizationService  # noqa: E402
from schemas.models import SUMMARY_SCHEMA_MODELS  # noqa: E402
from summarization.config import load_config  # noqa: E402
from summarization.errors import SummaryError  # noqa: E402
from summarization.evaluation import evaluate  # noqa: E402
from summarization.manifest import canonical_hash, load_dataset  # noqa: E402
from summarization.runtime import PROFILE_PATH, PROMPT_PATH, PROMPT_VERSION  # noqa: E402
from summarization.parser import sha256  # noqa: E402


def utc():
    return datetime.now(UTC).isoformat()


class CheckFailure(ValueError):
    """Validation details stay internal; CLI prints only controlled actionable hints."""
    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def safe_check_hints(exc):
    if isinstance(exc, FileExistsError):
        return ["OUTPUT_EXISTS: chọn thư mục output mới; dùng --resume cho lượt chưa hoàn tất."]
    if isinstance(exc, OSError):
        return ["FILE_ACCESS: kiểm tra tệp đầu vào tồn tại, quyền đọc và quyền ghi output."]
    if isinstance(exc, json.JSONDecodeError):
        return ["INVALID_JSON: kiểm tra cú pháp JSON của dataset, freeze và artifact."]
    if isinstance(exc, ValueError) and not isinstance(exc, CheckFailure):
        # Pydantic ValueError may contain source payloads. Never print it directly.
        messages = [str(exc)] if type(exc) is ValueError else []
    else:
        messages = exc.errors if isinstance(exc, CheckFailure) else []
    hints = []
    rules = [
        ("hash", "HASH_MISMATCH: đối chiếu SHA-256 của source, dataset, config và artifact với manifest/freeze."),
        ("freeze", "FREEZE_INVALID: kiểm tra --freeze, approved_by, gold_sha256 và cấu hình đã khóa."),
        ("num_ctx", "CONTEXT_UNVERIFIED: đối chiếu server_num_ctx với runtime.num_ctx và token_counter_verified."),
        ("token", "TOKEN_POLICY: kiểm tra ngân sách token và xác nhận cách đếm token trước official."),
        ("temperature", "TEMPERATURE_POLICY: official yêu cầu runtime.temperature=0.0."),
        ("split", "SPLIT_INVALID: dùng đúng split Dev/Test; official yêu cầu 10 Dev và 20 Test."),
        ("ids", "IDS_INVALID: kiểm tra ID duy nhất và đủ bộ ID trong dataset, kết quả và phiếu chấm."),
        ("incomplete", "RUN_INCOMPLETE: hoàn tất các ID còn thiếu bằng --resume trước verify/evaluate."),
        ("immutable", "RUN_IMMUTABLE: lượt hoàn tất không được ghi đè; chọn thư mục output mới."),
        ("configuration", "CONFIG_MISMATCH: resume phải dùng đúng model/config/prompt/schema của lượt gốc."),
        ("identity", "MODEL_IDENTITY: đối chiếu model digest và phiên bản Ollama với manifest."),
        ("path", "DATASET_PATH: đường dẫn source phải nằm trong thư mục dataset và tệp phải tồn tại."),
        ("review", "REVIEW_INVALID: kiểm tra phiếu chấm độc lập, ID, mẫu số và điểm trong thang quy định."),
        ("gold", "GOLD_INVALID: dùng đúng bộ gold đã khóa, đủ ID và mẫu số của source."),
    ]
    for message in messages:
        hints.extend(hint for marker, hint in rules if marker in message.lower())
    return list(dict.fromkeys(hints)) or ["INPUT_INVALID: kiểm tra schema dataset/config/manifest và các tham số theo --help."]


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    target = Path(path)
    temporary = target.with_suffix(target.suffix + ".tmp")
    with temporary.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    temporary.replace(target)


def schema_hash():
    return canonical_hash({k: v.model_json_schema() for k, v in SUMMARY_SCHEMA_MODELS.items()})


def preflight(args):
    dataset_path = Path(args.dataset).resolve()
    dataset, documents = load_dataset(dataset_path, split=args.split)
    cfg = load_config(args.config)
    base = QwenGateway.load_config(args.model_config)
    effective = base.model_copy(update={"num_ctx": cfg.context_tokens, "num_predict": cfg.output_tokens})
    runtime = {runtime_key: effective.model_dump()[key] for key, runtime_key in CONFIG_TO_RUNTIME_FIELD_MAP.items()}
    runtime.update({"model_digest": args.model_digest, "ollama_version": args.ollama_version,
                    "prompt_version": PROMPT_VERSION, "max_repair_attempts": cfg.max_repair_attempts,
                    "allow_model_fallback": False})
    state = collect_git_state(ROOT)
    manifest = {"manifest_version": "summarization.run.v1", "task_type": "legal_judgment_summarization",
                "official": args.official, "schema_version": "week12_v1.0", **state,
                "dataset_version": dataset["dataset_version"], "dataset_sha256": sha256_file(dataset_path),
                "dataset_ids_hash": canonical_hash([r["id"] for r, _ in documents]),
                "dataset_ids": [r["id"] for r, _ in documents],
                "source_hashes": {r["id"]: r["sha256"] for r, _ in documents},
                "split": args.split, "experiment": args.experiment,
                "profile_version": cfg.profile_version, "profile_sha256": sha256_file(PROFILE_PATH),
                "prompt_bundle_sha256": sha256_file(PROMPT_PATH), "schema_sha256": schema_hash(),
                "config_hashes": {"model": sha256_file(args.model_config), "summarization": sha256_file(args.config),
                                  "profile": sha256_file(PROFILE_PATH)},
                "base_model_config": base.model_dump(mode="json"), "base_model_config_hash": _canonical_json_sha256(base.model_dump(mode="json")),
                "effective_model_config_hash": _canonical_json_sha256(effective.model_dump(mode="json")),
                "runtime_overrides": _compare_runtime_with_model_config(runtime, base.model_dump()),
                "runtime": runtime, "hardware": collect_hardware_profile(), "started_at": utc(), "finished_at": utc(),
                "mock": False, "complete": False}
    errors = validate_run_manifest(manifest, official=args.official, model_config_path=args.model_config)
    if args.split == "Test" and args.command == "run" and not args.official:
        errors.append("Test execution requires official freeze")
    if args.official:
        if args.split != "Test" or len(documents) != 20 or sum(r["split"] == "Dev" for r in dataset["documents"]) != 10:
            errors.append("Official requires 10 Dev / 20 Test")
        if not args.freeze:
            errors.append("Official requires approved freeze JSON")
        else:
            freeze = read_json(args.freeze)
            expected = freeze_values(manifest)
            if freeze.get("frozen") != expected or not freeze.get("approved_by") or not re.fullmatch(r"[0-9a-f]{64}", str(freeze.get("gold_sha256", ""))):
                errors.append("Freeze/config/gold approval mismatch")
            if freeze.get("server_num_ctx") != cfg.context_tokens or freeze.get("token_counter_verified") is not True:
                errors.append("Model server context/token upper-bound assumption not verified")
            manifest["freeze_sha256"] = sha256_file(args.freeze)
    if errors:
        raise CheckFailure(errors)
    return manifest, documents, cfg, effective


def freeze_values(manifest):
    return {k: manifest[k] for k in ("git_sha", "dataset_sha256", "dataset_ids_hash", "source_hashes", "config_hashes",
                                    "base_model_config_hash", "effective_model_config_hash", "profile_sha256",
                                    "prompt_bundle_sha256", "schema_sha256", "runtime")}


def verify_run(path: Path, *, require_complete=True):
    manifest = read_json(path / "run_manifest.json")
    errors = validate_run_manifest(manifest, official=manifest.get("official") is True)
    checksums = read_json(path / "SHA256SUMS.json")
    expected_files = {"results.jsonl", "errors.jsonl", "run_manifest.json"}
    if manifest.get("official") is True:
        expected_files.add("freeze.json")
        freeze = read_json(path / "freeze.json")
        if (freeze.get("frozen") != freeze_values(manifest) or not freeze.get("approved_by")
                or not re.fullmatch(r"[0-9a-f]{64}", str(freeze.get("gold_sha256", "")))
                or sha256_file(path / "freeze.json") != manifest.get("freeze_sha256")
                or freeze.get("server_num_ctx") != manifest["runtime"]["num_ctx"]
                or freeze.get("token_counter_verified") is not True):
            errors.append("Official freeze mismatch")
        if manifest.get("split") != "Test" or len(manifest.get("dataset_ids", [])) != 20:
            errors.append("Official dataset size/split mismatch")
    if set(checksums) != expected_files:
        errors.append("Unexpected checksum file set")
    for name, expected in checksums.items():
        if name not in expected_files:
            continue
        if sha256_file(path / name) != expected:
            errors.append("Output hash mismatch: " + name)
    if errors:
        raise CheckFailure(errors)
    results = [json.loads(line) for line in (path / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    failed = [json.loads(line) for line in (path / "errors.jsonl").read_text(encoding="utf-8").splitlines()]
    ids = [r["id"] for r in results]
    if canonical_hash(manifest["dataset_ids"]) != manifest["dataset_ids_hash"] or set(manifest["source_hashes"]) != set(manifest["dataset_ids"]):
        errors.append("Manifest input ID/hash mismatch")
    if len(set(ids)) != len(ids) or not set(ids) <= set(manifest["dataset_ids"]):
        errors.append("Result IDs invalid")
    if require_complete and (manifest.get("complete") is not True or set(ids) != set(manifest["dataset_ids"])):
        errors.append("Incomplete run")
    failed_by_id = {r["id"]: r for r in failed}
    if len(failed_by_id) != len(failed):
        errors.append("Duplicate error IDs")
    from schemas.models import SummarizationResponse
    from summarization.evaluation import EvaluationDraft
    for row in results:
        if row.get("source_sha256") != manifest["source_hashes"].get(row["id"]):
            errors.append("Source hash mismatch: " + row["id"])
        if row.get("error_code"):
            if failed_by_id.get(row["id"]) != row:
                errors.append("Error/result mismatch")
            continue
        try:
            cls = SummarizationResponse if manifest["experiment"] == "C" else EvaluationDraft
            response = cls.model_validate(row["response"])
            provenance = response.provenance
            for key in ("model", "model_digest", "ollama_version"):
                if provenance.get(key) != manifest["runtime"][key]:
                    errors.append("Output/runtime mismatch: " + key)
            if provenance.get("mock") is not False or provenance.get("document_sha256") != row["source_sha256"]:
                errors.append("Mock/source mismatch")
            if provenance.get("prompt_bundle_sha256") != manifest["prompt_bundle_sha256"] or provenance.get("profile_sha256") != manifest["profile_sha256"]:
                errors.append("Output/config mismatch")
        except (ValueError, KeyError, TypeError):
            errors.append("Invalid result schema")
    if set(failed_by_id) != {r["id"] for r in results if r.get("error_code")}:
        errors.append("Error IDs mismatch")
    if errors:
        raise CheckFailure(errors)
    return manifest, results


def run(args):
    manifest, documents, cfg, effective = preflight(args)
    output = Path(args.output).resolve()
    if args.resume:
        old, records = verify_run(output, require_complete=False)
        if freeze_values(old) != freeze_values(manifest) or old["experiment"] != args.experiment or old.get("freeze_sha256") != manifest.get("freeze_sha256"):
            raise ValueError("Resume configuration mismatch")
        if old.get("complete"):
            raise ValueError("Completed runs are immutable")
        manifest["started_at"] = old["started_at"]
    else:
        output.mkdir(parents=True, exist_ok=False)
        records = []
        for name in ("results.jsonl", "errors.jsonl"):
            (output / name).touch(exist_ok=False)
        if args.official:
            (output / "freeze.json").write_bytes(Path(args.freeze).read_bytes())
    lock = output / ".run.lock"
    fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    os.close(fd)
    try:
        # Probe real identity; CLI flags are expected identity, never substitutes.
        gateway = QwenGateway(effective)
        if gateway.model_digest != args.model_digest or gateway.ollama_version != args.ollama_version:
            raise ValueError("Live model/server identity mismatch")
        service = SummarizationService(gateway, cfg)
        finished = {r["id"] for r in records}
        def checkpoint():
            manifest["finished_at"] = utc()
            write_json(output / "run_manifest.json", manifest)
            names = ["results.jsonl", "errors.jsonl", "run_manifest.json"] + (["freeze.json"] if args.official else [])
            write_json(output / "SHA256SUMS.json", {name: sha256_file(output / name) for name in names})
        checkpoint()
        for row, file in documents:
            if row["id"] in finished:
                continue
            result = {"id": row["id"], "source_sha256": row["sha256"]}
            try:
                source_bytes = file.read_bytes()
                if sha256(source_bytes) != row["sha256"]:
                    raise ValueError("Source changed after preflight")
                response = service.run(source_bytes, row["media_type"], include_sources=False,
                                       experiment=args.experiment, evaluation_only=True)
                result["response"] = response.model_dump(mode="json")
            except SummaryError as exc:
                result["error_code"] = exc.code
            except Exception:
                result["error_code"] = "INTERNAL_ERROR"
            # Never silently skip errors. They occupy the same denominator/ID.
            if result.get("error_code"):
                with (output / "errors.jsonl").open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(result, ensure_ascii=False) + "\n")
            with (output / "results.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(result, ensure_ascii=False) + "\n")
            checkpoint()
        manifest["complete"] = True
        checkpoint()
        verify_run(output)
    finally:
        lock.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("preflight", "run"):
        sub = commands.add_parser(command)
        sub.add_argument("--dataset", required=True)
        sub.add_argument("--config", default=str(ROOT / "configs/summarization.yaml"))
        sub.add_argument("--model-config", default=str(DEFAULT_CONFIG_PATH))
        sub.add_argument("--model-digest", required=True)
        sub.add_argument("--ollama-version", required=True)
        sub.add_argument("--split", choices=["Dev", "Test"], default="Dev")
        sub.add_argument("--experiment", choices=["A", "B", "C"], default="C")
        sub.add_argument("--official", action="store_true")
        sub.add_argument("--freeze")
        if command == "run":
            sub.add_argument("--output", required=True)
            sub.add_argument("--resume", action="store_true")
    verify = commands.add_parser("verify")
    verify.add_argument("output")
    evaluation = commands.add_parser("evaluate")
    evaluation.add_argument("output")
    evaluation.add_argument("--reviews", required=True)
    evaluation.add_argument("--gold")
    args = parser.parse_args(argv)
    try:
        if args.command == "preflight":
            manifest, _, _, _ = preflight(args)
            print(json.dumps({"status": "INPUTS_VALID_NOT_MODEL_VERIFIED", "freeze_template": {
                "approved_by": None, "gold_sha256": None, "server_num_ctx": None,
                "token_counter_verified": False, "frozen": freeze_values(manifest)}}, indent=2, ensure_ascii=False))
        elif args.command == "run":
            run(args)
            print("VERIFY PASSED")
        elif args.command == "verify":
            verify_run(Path(args.output))
            print("VERIFY PASSED")
        else:
            manifest, records = verify_run(Path(args.output))
            reviews = read_json(args.reviews)
            if manifest["official"]:
                if not args.gold:
                    raise ValueError("Official evaluation requires frozen gold")
                freeze = read_json(Path(args.output) / "freeze.json")
                if sha256_file(args.gold) != freeze["gold_sha256"]:
                    raise ValueError("Gold hash mismatch")
                gold = read_json(args.gold)
                if not isinstance(gold, list) or len(gold) != len(manifest["dataset_ids"]):
                    raise ValueError("Invalid gold records")
                by_id = {g["id"]: g for g in gold}
                if len(by_id) != len(gold) or set(by_id) != set(manifest["dataset_ids"]):
                    raise ValueError("Gold IDs mismatch")
                for review in reviews:
                    item = by_id[review["id"]]
                    if (item.get("source_sha256") != manifest["source_hashes"][review["id"]]
                            or not isinstance(item.get("critical_facts"), list) or not isinstance(item.get("decisions"), list)
                            or review["gold_critical"] != len(item["critical_facts"])
                            or review["gold_decisions"] != len(item["decisions"])):
                        raise ValueError("Gold/source/review denominator mismatch")
            metrics = evaluate(records, reviews, experiment=manifest["experiment"])
            metrics["provenance"] = {"reviews_sha256": sha256_file(args.reviews),
                                      "gold_sha256": sha256_file(args.gold) if args.gold else None,
                                      "run_manifest_sha256": sha256_file(Path(args.output) / "run_manifest.json"),
                                      "evaluator_sha256": sha256_file(ROOT / "summarization/evaluation.py")}
            print(json.dumps(metrics, indent=2, ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        # Error categories only: paths/manifest payload may contain sensitive data.
        print("CHECK FAILED", file=sys.stderr)
        for hint in safe_check_hints(exc):
            print("- " + hint, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
