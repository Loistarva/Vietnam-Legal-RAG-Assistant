"""Check pytest requirement markers against the SRS and report traceability gaps."""

from __future__ import annotations

import ast
import configparser
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = r"(?:NFR|FR|IR)\d+\.\d+"
REQUIREMENT = re.compile(rf"^\|\s*({CODE})\s*\|", re.MULTILINE)
CRITERION = re.compile(rf"^\s*-\s+\*\*({CODE}-AC\d+)\*\*", re.MULTILINE)


def audit(root: Path) -> tuple[list[str], list[str]]:
    srs = (root / "docs/SRS.md").read_text(encoding="utf-8")
    requirements = set(REQUIREMENT.findall(srs))
    valid = requirements | set(CRITERION.findall(srs))
    if not requirements:
        raise ValueError("No requirement IDs found in docs/SRS.md")
    required = {
        match[1]
        for line in srs.splitlines()
        if (match := REQUIREMENT.match(line))
        and re.search(r"\|\s*GĐ[12]\b", line)
        and re.search(r"\|\s*Approved\b", line)
    }
    config = configparser.ConfigParser()
    config.read(root / "pytest.ini", encoding="utf-8")
    errors, tested = [], set()
    for directory in config["pytest"]["testpaths"].split():
        for path in sorted((root / directory).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or ast.unparse(node.func) != "pytest.mark.req":
                    continue
                location = f"{path.relative_to(root).as_posix()}:{node.lineno}"
                arg = node.args[0] if len(node.args) == 1 and not node.keywords else None
                if not isinstance(arg, ast.Constant) or not isinstance(arg.value, str):
                    errors.append(f"{location}: req expects one literal SRS code")
                elif arg.value not in valid:
                    errors.append(f"{location}: unknown SRS code {arg.value!r}")
                else:
                    tested.add(arg.value.split("-AC", 1)[0])

    trace = (root / "docs/requirements_traceability.md").read_text(encoding="utf-8")
    artifacts = {
        match[1]
        for line in trace.splitlines()
        if (match := REQUIREMENT.match(line))
        and len(cells := line.split("|")) >= 5
        and cells[3].strip() not in {"", "—", "-", "–", "như trên", "Như trên"}
    }
    return errors, sorted(required - tested - artifacts)


def main() -> int:
    errors, missing = audit(ROOT)
    for error in errors:
        print(error)
    print(f"Approved phase 1/2 requirements without tracked evidence: {len(missing)}")
    for code in missing:
        print(f"- {code}")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
