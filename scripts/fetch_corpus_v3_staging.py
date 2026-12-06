"""Download and verify the Corpus v3 staging snapshot (GitHub Release asset), then extract it (D-23, FR8.9).

The raw staging files (txt/, appendix/, local/, precedents/, relationships.csv, working CSV/JSON) are kept out of
git after the TL review of PR #88. `staging_asset.json` (tracked) pins the zip by size and SHA-256; the files it
lists under `keep_in_git` stay tracked and are never part of the zip.

    python scripts/fetch_corpus_v3_staging.py                 # download from the release URL
    python scripts/fetch_corpus_v3_staging.py --zip local.zip # verify and extract a local copy
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

REPO = Path(__file__).resolve().parents[1]
DEFAULT_DESCRIPTOR = REPO / "data/staging/corpus_v3_20261130/staging_asset.json"
REQUIRED_KEYS = ("asset_name", "url", "sha256", "size_bytes", "file_count", "keep_in_git", "source_commit")
CHUNK = 1 << 20


class FetchError(Exception):
    """A check failed; nothing was extracted."""


def load_descriptor(path: Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    missing = [key for key in REQUIRED_KEYS if key not in data]
    if missing:
        raise FetchError(f"{path}: thiếu khóa {', '.join(missing)}")
    return data


def download(url: str, target: Path) -> None:
    """Stream `url` into `target`."""
    with urllib.request.urlopen(url, timeout=60) as response, target.open("wb") as fh:
        while block := response.read(CHUNK):
            fh.write(block)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def verify_archive(zip_path: Path, descriptor: dict[str, Any]) -> None:
    size, sha = zip_path.stat().st_size, file_sha256(zip_path)
    if size != descriptor["size_bytes"]:
        raise FetchError(f"Kích thước không khớp: {size} byte, cần {descriptor['size_bytes']} byte")
    if sha != descriptor["sha256"]:
        raise FetchError(f"SHA-256 không khớp: {sha}, cần {descriptor['sha256']}")


def safe_members(archive: zipfile.ZipFile, descriptor: dict[str, Any]) -> list[zipfile.ZipInfo]:
    """Zip members as files to extract; refuses traversal, absolute paths and tracked files."""
    keep = set(descriptor["keep_in_git"])
    members = [info for info in archive.infolist() if not info.is_dir()]
    if len(members) != descriptor["file_count"]:
        raise FetchError(f"Số file trong zip là {len(members)}, cần {descriptor['file_count']}")
    for info in members:
        name = info.filename
        parts = PurePosixPath(name).parts
        if (not name or "\\" in name or name.startswith("/") or ":" in name or ".." in parts
                or any(part in ("", ".") for part in name.split("/"))):
            raise FetchError(f"Đường dẫn không hợp lệ trong zip: {name!r}")
        if name in keep:
            raise FetchError(f"Zip chứa file được giữ trên git: {name}")
    return members


def extract(archive: zipfile.ZipFile, members: list[zipfile.ZipInfo], staging_dir: Path,
            force: bool) -> tuple[int, int]:
    """Write members under `staging_dir`; identical files are skipped, different ones need `force`."""
    plan: list[tuple[zipfile.ZipInfo, Path, bytes]] = []
    skipped = 0
    for info in members:
        target = staging_dir / Path(*PurePosixPath(info.filename).parts)
        data = archive.read(info)
        if target.is_file():
            if target.read_bytes() == data:
                skipped += 1
                continue
            if not force:
                raise FetchError(f"File đã có và khác nội dung: {target} (dùng --force để ghi đè)")
        plan.append((info, target, data))
    for _info, target, data in plan:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return len(plan), skipped


def fetch(descriptor_path: Path, staging_dir: Path | None = None, zip_path: Path | None = None,
          force: bool = False) -> dict[str, Any]:
    descriptor = load_descriptor(descriptor_path)
    staging_dir = Path(staging_dir or Path(descriptor_path).parent)
    downloaded: Path | None = None
    if zip_path is None:
        staging_dir.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".fetch_", suffix=".zip", dir=staging_dir.parent)
        os.close(fd)
        downloaded = zip_path = Path(name)
    try:
        if downloaded is not None:
            download(descriptor["url"], downloaded)
        verify_archive(zip_path, descriptor)
        with zipfile.ZipFile(zip_path) as archive:
            members = safe_members(archive, descriptor)
            extracted, skipped = extract(archive, members, staging_dir, force)
    finally:
        if downloaded is not None:
            downloaded.unlink(missing_ok=True)
    return {"extracted": extracted, "skipped": skipped, "sha256": descriptor["sha256"],
            "staging_dir": str(staging_dir)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--descriptor", type=Path, default=DEFAULT_DESCRIPTOR)
    ap.add_argument("--staging-dir", type=Path, default=None, help="Default: the descriptor's folder")
    ap.add_argument("--zip", type=Path, default=None, help="Local copy of the asset instead of downloading it")
    ap.add_argument("--force", action="store_true", help="Overwrite staging files whose bytes differ")
    args = ap.parse_args(argv)
    try:
        result = fetch(args.descriptor, args.staging_dir, args.zip, args.force)
    except (FetchError, OSError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 2
    print(f"extracted {result['extracted']}, skipped {result['skipped']} (identical), "
          f"sha256 OK ({result['sha256'][:12]}) -> {result['staging_dir']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
