import pytest

from scripts import check_requirement_markers as checker


@pytest.mark.req("NFR6.2-AC1")
def test_marker_checker_rejects_unknown_criteria_and_reports_missing_evidence(tmp_path, monkeypatch, capsys):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "SRS.md").write_text(
        "| FR1.1 | Text | Router | GĐ2 | — | Approved | T |\n"
        "| FR1.2 | Text | Router | GĐ1 | — | Approved | A |\n"
        "| FR1.3 | Text | Router | GĐ2 | — | Approved | T |\n"
        "| FR1.4 | Text | Router | GĐ3 | — | Approved | T |\n"
        "- **FR1.1-AC1** Criterion.\n",
        encoding="utf-8",
    )
    (docs / "requirements_traceability.md").write_text(
        "| FR1.2 | Có | reports/fixture.md | Evidence |\n", encoding="utf-8"
    )
    (tmp_path / "pytest.ini").write_text("[pytest]\ntestpaths = test\n", encoding="utf-8")
    tests = tmp_path / "test"
    tests.mkdir()
    fixture = tests / "test_router.py"
    fixture.write_text(
        'pytestmark = [pytest.mark.req("FR1.1-AC1"), pytest.mark.req("FR1.1-AC7")]\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(checker, "ROOT", tmp_path)

    assert checker.main() == 1
    report = capsys.readouterr().out
    assert "test/test_router.py:1: unknown SRS code 'FR1.1-AC7'" in report
    assert "- FR1.3" in report
    assert "- FR1.2" not in report and "- FR1.4" not in report

    fixture.write_text('pytestmark = pytest.mark.req("FR1.1-AC1")\n', encoding="utf-8")
    assert checker.main() == 0
