"""Requirement marker checks for NFR6.2."""

from pathlib import Path

import pytest

from scripts.check_req_markers import check_repo, main

REPO_ROOT = Path(__file__).resolve().parents[1]


def write_file(root: Path, name: str, content: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


@pytest.mark.req("NFR6.2-AC1")
def test_real_repo():
    assert check_repo(REPO_ROOT) == []


@pytest.mark.req("NFR6.2-AC1")
def test_unknown_marker(tmp_path, capsys):
    write_file(tmp_path, "docs/SRS.md", "| FR1.1 | See FR99.9 for details. |\n")
    write_file(
        tmp_path, "retrieval/test/test_unknown.py",
        'import pytest\n@pytest.mark.req("FR1.1", "FR99.9")\ndef test_example(): pass\n',
    )
    assert main(["--root", str(tmp_path), "--report"]) == 1
    output = capsys.readouterr().out
    assert "retrieval/test/test_unknown.py:2: unknown requirement code 'FR99.9'" in output
    assert "Matched 1 of 2" in output


@pytest.mark.req("NFR6.2-AC1")
@pytest.mark.parametrize("first", ["docs/feature_specs/a.md", "docs/SRS.md"])
def test_duplicate_ac(tmp_path, first):
    write_file(tmp_path, "docs/SRS.md", "| FR3.2 | Requirement |\n")
    bullet = "- **FR3.2-AC1** Defined here.\n"
    write_file(tmp_path, first, bullet)
    second = "docs/feature_specs/b.md"
    write_file(tmp_path, second, bullet)
    errors = check_repo(tmp_path)
    assert len(errors) == 1
    assert "duplicate AC FR3.2-AC1" in errors[0]
    assert f"{first}:1" in errors[0] and f"{second}:1" in errors[0]


@pytest.mark.req("NFR6.2-AC1")
def test_valid_codes_and_marker_forms(tmp_path, capsys):
    write_file(tmp_path, "docs/SRS.md", "| FR1.1 | Requirement |\n- **IR2.1-AC1** Criterion\n")
    for name in ("feature.md", "README.md", "TEMPLATE.md"):
        write_file(tmp_path, f"docs/feature_specs/{name}", "- **FR3.2-AC1** Criterion\n")
    write_file(
        tmp_path, "parser/nested/example.py",
        'pytestmark = [pytest.mark.req("FR1.1", "FR3.2-AC1")]\n'
        '# pytest.mark.req("UNKNOWN")\n',
    )
    write_file(
        tmp_path, "test/example.py",
        'pytestmark = (pytest.mark.req("IR2.1-AC1"),)\n'
        '''example = 'pytest.mark.req("UNKNOWN")'\n''',
    )
    write_file(
        tmp_path, "retrieval/test/example.py",
        'case = pytest.param(1, marks=pytest.mark.req("FR3.2-AC1"))\n',
    )
    assert main(["--root", str(tmp_path), "--report"]) == 0
    assert "Matched 4 of 4" in capsys.readouterr().out
