"""Check pytest requirement markers against the SRS and feature specs."""

import argparse
import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TEST_PATHS = ("parser", "test", "retrieval/test")
BASE_CODE = r"(?:FR|IR|NFR)\d+(?:\.\d+)?"
BASE_CODE_EXACT = re.compile(rf"^({BASE_CODE})$")
BASE_CODE_PARTS = re.compile(r"^(FR|IR|NFR)(\d+(?:\.\d+)?)$")
BASE_ROW = re.compile(rf"^\s*\|\s*({BASE_CODE})\s*\|")
AC_BULLET = re.compile(rf"^\s*-\s+\*\*({BASE_CODE}-AC\d+)\*\*")
WORD_PHAI = re.compile(r"(?<![^\W_])phải(?![^\W_])", re.IGNORECASE)
WORD_NEN = re.compile(r"(?<![^\W_])nên(?![^\W_])", re.IGNORECASE)
# "bên phải" / "phía phải" / "tay phải" mean "right side", not "must".
SIDE_PHAI = re.compile(r"(?<![^\W_])(?:bên|phía|tay)\s+phải(?![^\W_])", re.IGNORECASE)
PHASE_EXACT = re.compile(r"^GĐ(\d+)$")
PHASE_TOKEN = re.compile(r"GĐ(\d+)")
DEFERRED_FOLLOW = re.compile(r"\(\s*Deferred", re.IGNORECASE)


def collect_valid_codes(root: Path) -> tuple[set[str], list[str]]:
    """Return defined codes and diagnostics for repeated AC definitions."""
    srs = root / "docs/SRS.md"
    specs = sorted((root / "docs/feature_specs").glob("*.md"))
    sources = [srs, *(p for p in specs if p.name not in {"README.md", "TEMPLATE.md"})]
    codes = set()
    first_definition = {}
    errors = []
    for path in sources:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        for number, line in enumerate(lines, start=1):
            if path == srs and (row := BASE_ROW.match(line)):
                codes.add(row[1])
            if bullet := AC_BULLET.match(line):
                code = bullet[1]
                codes.add(code)
                location = f"{path.relative_to(root).as_posix()}:{number}"
                if code in first_definition:
                    errors.append(
                        f"{location}: duplicate AC {code} (first defined at {first_definition[code]})"
                    )
                else:
                    first_definition[code] = location
    return codes, errors


def collect_test_markers(root: Path) -> list[tuple[str, int, str | None]]:
    """Return (relative path, line, code) for each argument; None flags a missing or nonliteral code."""
    markers = []
    for directory in TEST_PATHS:
        for path in sorted((root / directory).rglob("*.py")):
            relative = path.relative_to(root).as_posix()
            tree = ast.parse(path.read_bytes(), filename=relative)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                match node.func:
                    case ast.Attribute(attr="req", value=ast.Attribute(attr="mark", value=ast.Name(id="pytest"))):
                        pass
                    case _:
                        continue
                if not node.args or node.keywords:
                    markers.append((relative, node.lineno, None))
                for arg in node.args:
                    code = arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else None
                    markers.append((relative, arg.lineno, code))
    return markers


def _check(root: Path) -> tuple[list[str], int, int]:
    codes, errors = collect_valid_codes(root)
    markers = collect_test_markers(root)
    matched = 0
    for path, line, code in markers:
        if code is None:
            errors.append(f"{path}:{line}: pytest.mark.req expects literal string arguments")
        elif code not in codes:
            errors.append(f"{path}:{line}: unknown requirement code {code!r}")
        else:
            matched += 1
    return errors, matched, len(markers)


def check_repo(root: Path) -> list[str]:
    """Return all duplicate AC and invalid marker diagnostics."""
    errors, _, _ = _check(root)
    return errors


def _parse_phase(phase: str) -> int:
    match = PHASE_EXACT.match(phase.strip())
    if not match:
        raise ValueError(f"Invalid phase {phase!r}; expected 'GĐ<n>'")
    return int(match[1])


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip().removeprefix("|").removesuffix("|")
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", stripped)]


def _has_active_phase(gd_cell: str, max_phase: int) -> bool:
    matches = list(PHASE_TOKEN.finditer(gd_cell))
    for idx, match in enumerate(matches):
        next_pos = matches[idx + 1].start() if idx + 1 < len(matches) else len(gd_cell)
        tail = gd_cell[match.end() : next_pos].split("/", 1)[0]
        if int(match[1]) <= max_phase and not DEFERRED_FOLLOW.search(tail):
            return True
    return False


def _collect_mandatory_codes(root: Path, phase: str) -> set[str]:
    max_phase = _parse_phase(phase)
    lines = (root / "docs/SRS.md").read_text(encoding="utf-8-sig").splitlines()
    mandatory: set[str] = set()
    columns: tuple[int, int, int] | None = None
    for line in lines:
        if not line.lstrip().startswith("|"):
            columns = None
            continue
        cells = _split_table_row(line)
        if len(cells) >= 2 and cells[0] == "Mã" and cells[1] == "Yêu cầu":
            if {"Yêu cầu", "GĐ", "Trạng thái"}.issubset(cells):
                columns = (cells.index("Yêu cầu"), cells.index("GĐ"), cells.index("Trạng thái"))
            else:
                columns = None
            continue
        if columns is None or len(cells) <= max(columns):
            continue
        code = cells[0]
        if not BASE_CODE_EXACT.match(code):
            continue
        req_text, gd_text, status_text = cells[columns[0]], cells[columns[1]], cells[columns[2]]
        if "Approved" not in status_text:
            continue
        obligation_text = SIDE_PHAI.sub(" ", req_text)
        if not (WORD_PHAI.search(obligation_text) or not WORD_NEN.search(obligation_text)):
            continue
        if _has_active_phase(gd_text, max_phase):
            mandatory.add(code)
    return mandatory


def _collect_matrix_covered(root: Path) -> set[str]:
    matrix = root / "docs/requirements_traceability.md"
    if not matrix.is_file():
        return set()
    covered: set[str] = set()
    for line in matrix.read_text(encoding="utf-8-sig").splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = _split_table_row(line)
        if len(cells) < 3 or not BASE_CODE_EXACT.match(cells[0]):
            continue
        status, evidence = cells[1], cells[2]
        if status in {"Có", "Một phần"} and evidence and evidence not in {"—", "-"}:
            covered.add(cells[0])
    return covered


def _code_sort_key(code: str) -> tuple[str, tuple[int, ...]]:
    match = BASE_CODE_PARTS.match(code)
    assert match is not None
    return match[1], tuple(int(part) for part in match[2].split("."))


def uncovered_requirements(root: Path, phase: str = "GĐ3") -> list[str]:
    """Return mandatory requirements for `phase` lacking both a test marker and a matrix artifact."""
    mandatory = _collect_mandatory_codes(root, phase)
    if not mandatory:
        return []
    marker_codes = [code for _, _, code in collect_test_markers(root) if code is not None]
    covered = _collect_matrix_covered(root)
    uncovered = [
        code
        for code in mandatory
        if code not in covered
        and not any(m == code or m.startswith(f"{code}-AC") for m in marker_codes)
    ]
    return sorted(uncovered, key=_code_sort_key)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository root")
    parser.add_argument("--report", action="store_true", help="print matched marker counts and coverage gaps")
    parser.add_argument("--phase", default="GĐ3", help="target phase for mandatory coverage (default: GĐ3)")
    parser.add_argument(
        "--strict-coverage",
        action="store_true",
        help="return non-zero exit code when mandatory requirements lack coverage",
    )
    args = parser.parse_args(argv)
    errors, matched, total = _check(args.root)
    uncovered = uncovered_requirements(args.root, args.phase) if (args.report or args.strict_coverage) else []
    for error in errors:
        print(error)
    if args.report:
        print(f"Matched {matched} of {total} requirement marker arguments.")
    if args.report or (args.strict_coverage and uncovered):
        print(f"Mandatory requirements without test or artifact: {len(uncovered)}")
        for code in uncovered:
            print(f"  {code}")
    return int(bool(errors) or (args.strict_coverage and bool(uncovered)))


if __name__ == "__main__":
    raise SystemExit(main())
