"""Build clarification messages from versioned, fixed question templates."""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

import yaml

from orchestration.rag_pipeline import CLARIFY_MESSAGE

ROOT = Path(__file__).resolve().parents[1]


def _require_text(value: object, key: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} phải là chuỗi không rỗng")


@dataclass(frozen=True)
class ClarificationCatalog:
    version: str
    questions: Mapping[str, str]
    generic_message: str = CLARIFY_MESSAGE

    def __post_init__(self) -> None:
        _require_text(self.version, "version")
        _require_text(self.generic_message, "generic_message")
        for code, question in self.questions.items():
            _require_text(code, f"facts[{code!r}]")
            _require_text(question, f"facts[{code!r}].question")
        object.__setattr__(self, "questions", MappingProxyType(dict(self.questions)))

    @classmethod
    def from_mapping(cls, data: Mapping) -> "ClarificationCatalog":
        if not isinstance(data, Mapping):
            raise ValueError("Danh mục làm rõ phải là một bảng ánh xạ (YAML mapping)")
        if "taxonomy_version" in data:
            version = data["taxonomy_version"]
        elif "version" in data:
            version = data["version"]
        else:
            raise ValueError("Thiếu khóa version / taxonomy_version")

        questions: dict[object, object] = {}
        if "categories" in data:
            entries = data["categories"]
            if not isinstance(entries, Mapping):
                raise ValueError("categories phải là một bảng ánh xạ")
            for code, entry in entries.items():
                if isinstance(entry, str):
                    questions[code] = entry
                elif isinstance(entry, Mapping) and "clarification_template" in entry:
                    questions[code] = entry["clarification_template"]
                elif isinstance(entry, Mapping) and "question" in entry:
                    questions[code] = entry["question"]
                else:
                    raise ValueError(f"Thiếu khóa categories[{code!r}].clarification_template")
        elif "facts" in data:
            entries = data["facts"]
            if not isinstance(entries, Mapping):
                raise ValueError("facts phải là một bảng ánh xạ")
            for code, entry in entries.items():
                if isinstance(entry, str):
                    questions[code] = entry
                elif isinstance(entry, Mapping) and "question" in entry:
                    questions[code] = entry["question"]
                elif isinstance(entry, Mapping) and "clarification_template" in entry:
                    questions[code] = entry["clarification_template"]
                else:
                    raise ValueError(f"Thiếu khóa facts[{code!r}].question")
        else:
            raise ValueError("Thiếu khóa facts / categories")

        if "generic_clarification_message" in data:
            generic_message = data["generic_clarification_message"]
        elif "generic_message" in data:
            generic_message = data["generic_message"]
        elif "fallback_message" in data:
            generic_message = data["fallback_message"]
        else:
            generic_message = CLARIFY_MESSAGE
        return cls(version, questions, generic_message)


def load_clarification_catalog(path: str | Path) -> ClarificationCatalog:
    target = Path(path)
    if not target.is_absolute() and not target.exists():
        candidate = ROOT / target
        if candidate.exists():
            target = candidate
    try:
        with target.open(encoding="utf-8") as stream:
            data = yaml.safe_load(stream)
    except yaml.YAMLError as exc:
        raise ValueError(f"YAML danh mục làm rõ không hợp lệ ({target}): {exc}") from exc
    return ClarificationCatalog.from_mapping(data)


@dataclass(frozen=True)
class Clarification:
    message: str
    kept: tuple[str, ...]
    dropped_count: int
    catalog_version: str | None
    generic: bool


def build_clarification(missing_facts: Sequence[str], catalog: ClarificationCatalog | None) -> Clarification:
    codes = dict.fromkeys(missing_facts)
    if catalog is None:
        return Clarification(CLARIFY_MESSAGE, (), len(codes), None, generic=True)
    kept = tuple(code for code in codes if code in catalog.questions)
    message = catalog.generic_message
    if kept:
        header = "Để xác định quy định áp dụng, vui lòng cho biết thêm:"
        message = "\n".join([header, *(f"- {catalog.questions[code]}" for code in kept)])
    return Clarification(message, kept, len(codes) - len(kept), catalog.version, generic=not kept)
