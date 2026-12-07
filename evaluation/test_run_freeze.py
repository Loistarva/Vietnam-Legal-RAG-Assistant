"""Preflight checks for frozen, committed final Test evaluations."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS_MANIFEST = ROOT / "docs" / "test_questions_freeze.json"
GOLD_MANIFEST = ROOT / "docs" / "test_gold_freeze.json"
RUN_CONFIG_MANIFEST = ROOT / "docs" / "test_run_config_freeze.json"
CONSUMED_TEST_SETS = ROOT / "docs" / "freezes" / "consumed_test_sets.json"
# Read-only copy of the manifests that locked the official Test30 run on the 28-document corpus.
V1_FREEZE_DIR = ROOT / "docs" / "freezes" / "v1_28docs"
RESULTS_DIRS = ("evaluation/results", "retrieval/results")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Không đọc được {path}: {exc}") from exc


def _canonical_sha256(value: Any) -> str:
    serialized = (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        .replace("\r\n", "\n")
        + "\n"
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def load_consumed_test_sets(path: Path | None = None) -> list[dict]:
    registry = _read_json(CONSUMED_TEST_SETS if path is None else path)
    if (
        not isinstance(registry, dict)
        or registry.get("schema") != "consumed_test_sets_v1"
        or not isinstance(registry.get("sets"), list)
    ):
        raise ValueError("Danh sách tập Test đã dùng không đúng định dạng.")
    for entry in registry["sets"]:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("test_set"), str)
            or not entry["test_set"]
            or not isinstance(entry.get("questions_sha256"), str)
            or not entry["questions_sha256"]
            or not isinstance(entry.get("test_ids"), list)
            or not all(isinstance(qid, str) and qid for qid in entry["test_ids"])
        ):
            raise ValueError("Bản ghi tập Test đã dùng không đúng định dạng.")
    return registry["sets"]


def require_test_set_not_consumed(question_sha256: str, query_ids: Iterable[str] = ()) -> None:
    requested_ids = set(query_ids)
    for entry in load_consumed_test_sets():
        matches = [qid for qid in entry["test_ids"] if qid in requested_ids]
        if question_sha256 == entry["questions_sha256"] or matches:
            detail = f" (ID trùng: {', '.join(matches[:5])})" if matches else ""
            raise ValueError(f"D-12: Tập {entry['test_set']} đã dùng cho lượt official{detail}.")


def require_queries_not_consumed(rows: Sequence[Any]) -> None:
    """D-12 guard for every entry point that runs retrieval or a model on benchmark rows.

    Checks the canonical hash of the whole file and each row ID (``id`` or ``query_id``),
    whatever the file name or ``split`` label says.
    """
    ids = []
    for row in rows:
        if isinstance(row, dict):
            qid = row.get("id") or row.get("query_id")
            if isinstance(qid, str) and qid.strip():
                ids.append(qid.strip())
    require_test_set_not_consumed(_canonical_sha256(list(rows)), ids)


def _file_sha256(path: Path) -> str:
    try:
        content = path.read_bytes().replace(b"\r\n", b"\n")
        return hashlib.sha256(content).hexdigest()
    except OSError as exc:
        raise ValueError(f"Không đọc được đầu vào Test {path}: {exc}") from exc


def _git_blob_sha256(commit: str, relative_path: str) -> str:
    blob = subprocess.run(
        ["git", "-C", str(ROOT), "show", f"{commit}:{relative_path}"],
        capture_output=True,
        check=False,
    )
    if blob.returncode:
        raise ValueError(f"Không đọc được {relative_path} tại commit {commit}.")
    return hashlib.sha256(blob.stdout.replace(b"\r\n", b"\n")).hexdigest()


def _last_commit(path: Path) -> str:
    relative = path.resolve().relative_to(ROOT).as_posix()
    log = subprocess.run(
        ["git", "-C", str(ROOT), "log", "-1", "--format=%H", "--", relative],
        capture_output=True,
        text=True,
        check=False,
    )
    if log.returncode or not log.stdout.strip():
        raise ValueError(f"Kết quả Test phải được commit trước khi chấm: {relative}")
    return log.stdout.strip()


def _require_clean_worktree_except_results() -> None:
    status = subprocess.run(
        [
            "git",
            "-C",
            str(ROOT),
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
        check=False,
    )
    if status.returncode:
        raise RuntimeError(f"Không xác minh được thay đổi trong worktree: {status.stderr}")

    entries = status.stdout.split("\0")
    changed_paths = []
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if not entry:
            continue
        state, path = entry[:2], entry[3:]
        changed_paths.append(path)
        if "R" in state or "C" in state:
            if index < len(entries) and entries[index]:
                changed_paths.append(entries[index])
                index += 1

    outside_results = [
        path
        for path in changed_paths
        if not any(
            path == directory or path.startswith(f"{directory}/")
            for directory in RESULTS_DIRS
        )
    ]
    if outside_results:
        raise ValueError(
            "Có thay đổi chưa commit ngoài thư mục kết quả; hãy commit hoặc loại bỏ "
            "các thay đổi trước khi chạy Test: "
            + ", ".join(outside_results)
        )


def _require_committed(paths: Sequence[Path]) -> str:
    relative_paths = [path.resolve().relative_to(ROOT).as_posix() for path in paths]
    tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "--error-unmatch", *relative_paths],
        capture_output=True,
        text=True,
        check=False,
    )
    if tracked.returncode:
        raise ValueError(
            "Các manifest và cấu hình Test phải được git add/commit trước khi chạy: "
            + ", ".join(relative_paths)
        )

    changed = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--quiet", "HEAD", "--", *relative_paths],
        capture_output=True,
        text=True,
        check=False,
    )
    if changed.returncode == 1:
        raise ValueError(
            "Manifest hoặc cấu hình Test có thay đổi chưa commit: "
            + ", ".join(relative_paths)
        )
    if changed.returncode:
        raise RuntimeError(
            f"Không xác minh được trạng thái commit của cấu hình Test: {changed.stderr}"
        )

    _require_clean_worktree_except_results()

    head = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if head.returncode:
        raise RuntimeError(f"Không đọc được commit hiện tại: {head.stderr}")
    return head.stdout.strip()


def check_test_freeze_hashes(
    queries_path: Path,
    ground_truth_path: Path,
    chunks_path: Path,
    retrieval_config_path: Path,
    reranking_config_path: Path,
    top_k: int,
    methods: Sequence[str],
    *,
    manifest_dir: Path | None = None,
    config_sha256: dict[str, str] | None = None,
) -> str:
    """Validate the freeze manifests and return the canonical question hash.

    ``manifest_dir`` reads the three manifests from an archived freeze instead of ``docs/``.
    ``config_sha256`` supplies the retrieval/reranking config hashes instead of hashing the
    working-tree files (used when scoring results saved under an earlier config).
    """
    questions_manifest, gold_manifest_path, run_config_manifest = _manifest_paths(manifest_dir)
    queries = _read_json(queries_path)
    ground_truth = _read_json(ground_truth_path)
    if not isinstance(queries, list) or not queries:
        raise ValueError("Tập Test phải là JSON array không rỗng.")
    if not isinstance(ground_truth, list):
        raise ValueError("Ground truth phải là JSON array.")

    question_manifest = _read_json(questions_manifest)
    question_hash = _canonical_sha256(queries)
    query_ids = [row.get("id") for row in queries if isinstance(row, dict)]
    if (
        question_manifest.get("sha256") != question_hash
        or question_manifest.get("test_ids") != query_ids
        or question_manifest.get("question_count") != len(queries)
    ):
        raise ValueError("Test questions không khớp manifest SHA-256 đã khóa.")

    gold_by_id = {
        row.get("id"): row for row in ground_truth if isinstance(row, dict)
    }
    if len(gold_by_id) != len(ground_truth):
        raise ValueError("Ground truth có ID thiếu hoặc trùng.")
    test_gold = []
    for query in queries:
        query_id = query.get("id") if isinstance(query, dict) else None
        if not isinstance(query_id, str) or query.get("split") != "test":
            raise ValueError(f"Query Test không hợp lệ: {query_id!r}")
        label = gold_by_id.get(query_id)
        if label is None:
            raise ValueError(f"{query_id}: thiếu bản ghi trong ground truth.")
        if label.get("split") != "test":
            raise ValueError(f"{query_id}: ground truth không thuộc Test split.")
        if (
            label.get("gold_context_ids_confirmed") is not True
            or not isinstance(label.get("gold_context_ids"), list)
            or not label["gold_context_ids"]
        ):
            raise ValueError(
                f"{query_id}: Test gold_context_ids thiếu hoặc chưa xác nhận; dừng chấm."
            )
        test_gold.append(label)

    gold_manifest = _read_json(gold_manifest_path)
    gold_payload = {"questions": queries, "test_ground_truth": test_gold}
    if (
        gold_manifest.get("sha256") != _canonical_sha256(gold_payload)
        or gold_manifest.get("test_ids") != query_ids
        or gold_manifest.get("test_question_count") != len(queries)
    ):
        raise ValueError("Test questions/gold không khớp manifest SHA-256 đã khóa.")

    run_manifest = _read_json(run_config_manifest)
    expected_hashes = run_manifest.get("sha256", {})
    actual_hashes = {"corpus": _file_sha256(chunks_path)}
    if config_sha256 is None:
        actual_hashes["retrieval_config"] = _file_sha256(retrieval_config_path)
        actual_hashes["reranking_config"] = _file_sha256(reranking_config_path)
    else:
        actual_hashes["retrieval_config"] = config_sha256["retrieval_config"]
        actual_hashes["reranking_config"] = config_sha256["reranking_config"]
    for name, actual in actual_hashes.items():
        if expected_hashes.get(name) != actual:
            raise ValueError(f"{name} không khớp cấu hình/hash Test đã khóa.")
    if run_manifest.get("top_k") != top_k or run_manifest.get("methods") != list(methods):
        raise ValueError("top_k hoặc danh sách phương pháp khác cấu hình Test đã khóa.")

    return question_hash


def _manifest_paths(manifest_dir: Path | None) -> tuple[Path, Path, Path]:
    if manifest_dir is None:
        return QUESTIONS_MANIFEST, GOLD_MANIFEST, RUN_CONFIG_MANIFEST
    return tuple(  # type: ignore[return-value]
        manifest_dir / path.name for path in (QUESTIONS_MANIFEST, GOLD_MANIFEST, RUN_CONFIG_MANIFEST)
    )


def verify_test_run(
    queries_path: Path,
    ground_truth_path: Path,
    chunks_path: Path,
    retrieval_config_path: Path,
    reranking_config_path: Path,
    top_k: int,
    methods: Sequence[str],
    *,
    require_unconsumed: bool = True,
) -> str:
    """Verify a frozen Test set and return the commit that locks it.

    ``require_unconsumed=False`` is only for read-only scoring of saved results: it keeps
    the hash and commit checks but does not apply the D-12 rerun block.
    """
    if require_unconsumed and Path(queries_path).is_file():
        # D-12 first: a consumed set is refused whatever the corpus and config are now.
        queries = _read_json(queries_path)
        if isinstance(queries, list):
            require_queries_not_consumed(queries)
    question_hash = check_test_freeze_hashes(
        queries_path, ground_truth_path, chunks_path, retrieval_config_path,
        reranking_config_path, top_k, methods,
    )
    if require_unconsumed:
        require_test_set_not_consumed(question_hash, _read_json(QUESTIONS_MANIFEST)["test_ids"])
    return _require_committed((
        QUESTIONS_MANIFEST,
        GOLD_MANIFEST,
        RUN_CONFIG_MANIFEST,
        queries_path,
        ground_truth_path,
        chunks_path,
        retrieval_config_path,
        reranking_config_path,
    ))


def verify_saved_test_results(
    queries_path: Path,
    ground_truth_path: Path,
    chunks_path: Path,
    results_path: Path,
    top_k: int,
    methods: Sequence[str],
    *,
    freeze_dir: Path = V1_FREEZE_DIR,
) -> str:
    """Check saved Test results against the freeze that produced them; return their commit.

    Read-only scoring: no D-12 block, since nothing is retrieved or generated. The
    retrieval/reranking config hashes come from the commit that saved ``results_path``, not
    from the working tree, so results made under an earlier config (rerank Top-5, freeze v1)
    are never reported as matching a later freeze, and vice versa.
    """
    results_commit = _last_commit(results_path)
    check_test_freeze_hashes(
        queries_path, ground_truth_path, chunks_path, Path(), Path(), top_k, methods,
        manifest_dir=freeze_dir,
        config_sha256={
            "retrieval_config": _git_blob_sha256(results_commit, "retrieval/config.yaml"),
            "reranking_config": _git_blob_sha256(results_commit, "reranking/config.yaml"),
        },
    )
    _require_committed((
        *_manifest_paths(freeze_dir),
        queries_path,
        ground_truth_path,
        chunks_path,
        results_path,
    ))
    return results_commit


def validate_test_gold(
    queries: Sequence[dict[str, Any]],
    ground_truth: Sequence[dict[str, Any]],
) -> None:
    """Reject missing or unconfirmed labels instead of silently skipping Test rows."""
    gold_by_id = {row.get("id"): row for row in ground_truth}
    for query in queries:
        query_id = query.get("id")
        label = gold_by_id.get(query_id)
        if label is None:
            raise ValueError(f"{query_id}: thiếu bản ghi trong ground truth.")
        if (
            label.get("gold_context_ids_confirmed") is not True
            or not isinstance(label.get("gold_context_ids"), list)
            or not label["gold_context_ids"]
        ):
            raise ValueError(
                f"{query_id}: Test gold_context_ids thiếu hoặc chưa xác nhận; dừng chấm."
            )
