"""Requirement marker checks for NFR6.2."""

from pathlib import Path

import pytest

from scripts.check_req_markers import check_repo, main, uncovered_requirements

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


@pytest.mark.req("NFR6.2-AC1")
def test_mandatory_coverage_by_marker(tmp_path):
    write_file(
        tmp_path,
        "docs/SRS.md",
        "| Mã | Yêu cầu | Khối | GĐ | Phụ thuộc | Trạng thái | KC |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        "| FR1.1 | Hệ thống phải phân loại câu hỏi. | Router | GĐ1 | — | Approved | T |\n"
        "| FR1.2 | Hệ thống phải trả lời kịch bản tĩnh. | Chat | GĐ2 | — | Approved | T |\n"
        "| FR1.20 | Hệ thống phải kiểm tra biên. | API | GĐ2 | — | Approved | T |\n"
        "\n"
        "- **FR1.1-AC1** Criterion.\n"
        "- **FR1.20-AC1** Criterion.\n",
    )
    assert uncovered_requirements(tmp_path) == ["FR1.1", "FR1.2", "FR1.20"]

    write_file(
        tmp_path,
        "test/test_sample.py",
        'import pytest\n@pytest.mark.req("FR1.1-AC1", "FR1.20-AC1")\ndef test_ok(): pass\n',
    )
    assert uncovered_requirements(tmp_path) == ["FR1.2"]


@pytest.mark.req("NFR6.2-AC1")
def test_mandatory_coverage_by_matrix_artifact(tmp_path):
    write_file(
        tmp_path,
        "docs/SRS.md",
        "| Mã | Yêu cầu | Khối | GĐ | Phụ thuộc | Trạng thái | KC |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        "| FR1.1 | Hệ thống phải thực hiện A. | K | GĐ1 | — | Approved | T |\n"
        "| FR1.2 | Hệ thống phải thực hiện B. | K | GĐ1 | — | Approved | A |\n"
        "| FR1.3 | Hệ thống phải thực hiện C. | K | GĐ1 | — | Approved | T |\n"
        "| FR1.4 | Hệ thống phải thực hiện D. | K | GĐ1 | — | Approved | T |\n"
        "| FR1.5 | Hệ thống phải thực hiện E. | K | GĐ1 | — | Approved | T |\n",
    )
    write_file(
        tmp_path,
        "docs/requirements_traceability.md",
        "| Mã | Trạng thái | Bằng chứng | Ghi chú |\n"
        "| --- | --- | --- | --- |\n"
        "| FR1.1 | Có | `test/test_a.py` | done |\n"
        "| FR1.2 | Một phần | reports/eval.json | partial |\n"
        "| FR1.3 | Chưa | `test/test_c.py` | not yet |\n"
        "| FR1.4 | Có | — | missing evidence |\n"
        "| FR1.5 | Một phần | - | dash evidence |\n",
    )
    assert uncovered_requirements(tmp_path) == ["FR1.3", "FR1.4", "FR1.5"]


@pytest.mark.req("NFR6.2-AC1")
def test_non_mandatory_filters_and_table_layouts(tmp_path):
    write_file(
        tmp_path,
        "docs/SRS.md",
        "| Mã | Yêu cầu | Khối | GĐ | Phụ thuộc | Trạng thái | KC |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        "| FR2.1 | Hệ thống phải xác định ngày. | Filter | GĐ1 / GĐ3 (Deferred) | — | Approved GĐ1 / Deferred GĐ3 | T |\n"
        "| FR2.3 | Hệ thống nên viết lại câu hỏi. | HyDE | GĐ3 | — | Approved | T |\n"
        "| FR2.9 | Hệ thống phải lưu cache. | Cache | GĐ3 | — | Approved | T |\n"
        "| FR10.1 | Hệ thống phải tiếp nhận tệp. | Parser | GĐ3 | — | Proposed | T |\n"
        "| FR10.2 | Hệ thống phải phân tách mục. | Parser | Sprint 12 | — | Approved | T |\n"
        "\n"
        "| Mã | Yêu cầu | GĐ | Phụ thuộc | Trạng thái | KC |\n"
        "| --- | --- | --- | --- | --- | --- |\n"
        "| **NFR1** | **Độ chính xác** | | | | |\n"
        "| IR1.8 | Thanh bên phải liệt kê phiên. | GĐ3 (Deferred) | — | Approved | T |\n"
        "| NFR1.2 | Không dùng evidence hết hiệu lực. | GĐ1 | — | Approved | T |\n"
        "| IR1.9 | Thanh bên phải nên hiển thị số lượt. | GĐ3 | — | Approved | T |\n"
        "| IR1.10 | Nút ở phía phải phải hiển thị nhãn. | GĐ3 | — | Approved | T |\n",
    )
    assert uncovered_requirements(tmp_path) == ["FR2.1", "FR2.9", "IR1.10", "NFR1.2"]
    assert uncovered_requirements(tmp_path, phase="GĐ2") == ["FR2.1", "NFR1.2"]


@pytest.mark.req("NFR6.2-AC1")
def test_report_output_and_strict_coverage_exit_code(tmp_path, capsys):
    write_file(
        tmp_path,
        "docs/SRS.md",
        "| Mã | Yêu cầu | GĐ | Phụ thuộc | Trạng thái | KC |\n"
        "| --- | --- | --- | --- | --- | --- |\n"
        "| FR2.10 | Hệ thống phải kiểm tra artifact. | GĐ1 | — | Approved | T |\n"
        "| FR2.2 | Hệ thống phải trích bộ lọc. | GĐ3 | — | Approved | T |\n"
        "| IR1.1 | Ô nhập câu hỏi hỗ trợ Enter. | GĐ2 | — | Approved | T |\n"
        "| NFR1.1 | Hallucination Rate phải giảm. | GĐ1 | — | Approved | A |\n",
    )
    write_file(
        tmp_path,
        "test/test_ir.py",
        'import pytest\n@pytest.mark.req("IR1.1")\ndef test_ir(): pass\n',
    )
    assert main(["--root", str(tmp_path), "--report"]) == 0
    output = capsys.readouterr().out
    expected_tail = (
        "Matched 1 of 1 requirement marker arguments.\n"
        "Mandatory requirements without test or artifact: 3\n"
        "  FR2.2\n"
        "  FR2.10\n"
        "  NFR1.1\n"
    )
    assert output.endswith(expected_tail)

    assert main(["--root", str(tmp_path), "--report", "--strict-coverage"]) == 1
    capsys.readouterr()
    assert main(["--root", str(tmp_path), "--strict-coverage"]) == 1
    assert capsys.readouterr().out == expected_tail.split("\n", 1)[1]

    write_file(
        tmp_path,
        "docs/requirements_traceability.md",
        "| FR2.2 | Có | `test/test_f.py` |\n"
        "| FR2.10 | Có | `test/test_f.py` |\n"
        "| NFR1.1 | Một phần | `docs/report.md` |\n",
    )
    assert main(["--root", str(tmp_path), "--strict-coverage"]) == 0
