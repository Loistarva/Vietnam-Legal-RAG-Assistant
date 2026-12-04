"""Corpus v3 staging snapshot fetch: SHA-256 pinning, safe extraction, no silent overwrite (D-23, FR8.9)."""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

import scripts.fetch_corpus_v3_staging as fetcher

pytestmark = pytest.mark.req("FR8.9")
FILES = {"txt/a.txt": b"Dieu 1. A\n", "appendix/b.json": b"{}", "relationships.csv": b"x,y\n"}


def make_asset(tmp_path: Path, files: dict[str, bytes] = FILES, *, file_count: int | None = None,
               sha: str | None = None) -> tuple[Path, Path, Path]:
    """Zip + descriptor next to a staging dir that already holds the tracked files."""
    zip_path = tmp_path / "asset.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "README.md").write_text("tracked", encoding="utf-8")
    descriptor = staging / "staging_asset.json"
    descriptor.write_text(json.dumps({
        "asset_name": "asset.zip", "url": "https://example.invalid/asset.zip",
        "sha256": sha or hashlib.sha256(zip_path.read_bytes()).hexdigest(), "size_bytes": zip_path.stat().st_size,
        "file_count": len(files) if file_count is None else file_count,
        "keep_in_git": ["README.md", "staging_asset.json"], "source_commit": "abc1234"}), encoding="utf-8")
    return zip_path, staging, descriptor


def no_download(*_):
    raise AssertionError("must not download")


def test_extracts_verified_zip_and_rerun_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(fetcher, "download", no_download)
    zip_path, staging, descriptor = make_asset(tmp_path)
    assert fetcher.main(["--descriptor", str(descriptor), "--zip", str(zip_path)]) == 0
    assert {name: (staging / name).read_bytes() for name in FILES} == FILES
    assert (staging / "README.md").read_text(encoding="utf-8") == "tracked"
    result = fetcher.fetch(descriptor, zip_path=zip_path)
    assert (result["extracted"], result["skipped"]) == (0, len(FILES))
    assert zip_path.is_file()  # a user-supplied zip is never deleted


def test_downloads_when_no_local_zip_and_removes_temp_file(tmp_path, monkeypatch):
    zip_path, staging, descriptor = make_asset(tmp_path)
    seen = []

    def fake_download(url, target):
        seen.append((url, target))
        target.write_bytes(zip_path.read_bytes())

    monkeypatch.setattr(fetcher, "download", fake_download)
    assert fetcher.main(["--descriptor", str(descriptor)]) == 0
    assert seen[0][0] == "https://example.invalid/asset.zip" and not seen[0][1].exists()
    assert (staging / "txt/a.txt").read_bytes() == FILES["txt/a.txt"]


def test_sha_mismatch_extracts_nothing_and_removes_download(tmp_path, monkeypatch, capsys):
    zip_path, staging, descriptor = make_asset(tmp_path, sha="0" * 64)
    targets = []

    def fake_download(url, target):
        targets.append(target)
        target.write_bytes(zip_path.read_bytes())

    monkeypatch.setattr(fetcher, "download", fake_download)
    assert fetcher.main(["--descriptor", str(descriptor)]) == 2
    assert "SHA-256 không khớp" in capsys.readouterr().err
    assert not targets[0].exists() and not (staging / "txt").exists()


def test_size_mismatch_is_refused(tmp_path, monkeypatch, capsys):
    zip_path, staging, descriptor = make_asset(tmp_path)
    data = json.loads(descriptor.read_text(encoding="utf-8"))
    descriptor.write_text(json.dumps({**data, "size_bytes": data["size_bytes"] + 1}), encoding="utf-8")
    assert fetcher.main(["--descriptor", str(descriptor), "--zip", str(zip_path)]) == 2
    assert "Kích thước không khớp" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["../evil.txt", "/abs.txt", "txt/../../evil.txt", "C:/evil.txt"])
def test_unsafe_member_paths_are_refused(tmp_path, capsys, name):
    zip_path, staging, descriptor = make_asset(tmp_path, {**FILES, name: b"x"})
    assert fetcher.main(["--descriptor", str(descriptor), "--zip", str(zip_path)]) == 2
    assert "Đường dẫn không hợp lệ" in capsys.readouterr().err
    assert not (staging / "txt").exists() and not (tmp_path / "evil.txt").exists()


def test_tracked_file_inside_zip_is_refused(tmp_path, capsys):
    zip_path, staging, descriptor = make_asset(tmp_path, {**FILES, "README.md": b"other"})
    assert fetcher.main(["--descriptor", str(descriptor), "--zip", str(zip_path)]) == 2
    assert "giữ trên git" in capsys.readouterr().err
    assert (staging / "README.md").read_text(encoding="utf-8") == "tracked"


def test_wrong_file_count_is_refused(tmp_path, capsys):
    zip_path, _, descriptor = make_asset(tmp_path, file_count=len(FILES) + 1)
    assert fetcher.main(["--descriptor", str(descriptor), "--zip", str(zip_path)]) == 2
    assert "Số file trong zip" in capsys.readouterr().err


def test_different_existing_file_needs_force(tmp_path, capsys):
    zip_path, staging, descriptor = make_asset(tmp_path)
    (staging / "txt").mkdir()
    (staging / "txt/a.txt").write_bytes(b"edited locally")
    args = ["--descriptor", str(descriptor), "--zip", str(zip_path)]
    assert fetcher.main(args) == 2
    assert "--force" in capsys.readouterr().err
    assert (staging / "txt/a.txt").read_bytes() == b"edited locally" and not (staging / "relationships.csv").exists()
    assert fetcher.main([*args, "--force"]) == 0
    assert (staging / "txt/a.txt").read_bytes() == FILES["txt/a.txt"]


def test_descriptor_missing_keys_is_refused(tmp_path, capsys):
    descriptor = tmp_path / "staging_asset.json"
    descriptor.write_text(json.dumps({"url": "x"}), encoding="utf-8")
    assert fetcher.main(["--descriptor", str(descriptor)]) == 2
    assert "thiếu khóa" in capsys.readouterr().err
