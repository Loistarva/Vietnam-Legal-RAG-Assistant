"""Check pytest requirement markers against the SRS and feature specs."""

import argparse
import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TEST_PATHS = ("parser", "test", "retrieval/test")
BASE_CODE = r"(?:FR|IR|NFR)\d+(?:\.\d+)?"
BASE_ROW = re.compile(rf"^\s*\|\s*({BASE_CODE})\s*\|")
AC_BULLET = re.compile(rf"^\s*-\s+\*\*({BASE_CODE}-AC\d+)\*\*")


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository root")
    parser.add_argument("--report", action="store_true", help="print matched marker counts")
    args = parser.parse_args(argv)
    errors, matched, total = _check(args.root)
    for error in errors:
        print(error)
    if args.report:
        print(f"Matched {matched} of {total} requirement marker arguments.")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
