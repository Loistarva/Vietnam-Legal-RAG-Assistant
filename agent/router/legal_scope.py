"""Load and validate the D-21 legal scope (``configs/legal_scope.yaml``) for Router v6.

The file is the single source of the Q&A scope (SRS 2.4.0, section 1.2, table 1.2.1 and the
excluded-field list). A missing or malformed file is an error: the router never falls back to
the Router v5 term lists.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

DEFAULT_SCOPE_PATH = Path(__file__).resolve().parents[2] / "configs" / "legal_scope.yaml"


def _text(mapping: dict, key: str, where: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: '{key}' must be a non-empty string")
    return value.strip()


def _strings(mapping: dict, key: str, where: str) -> list[str]:
    values = mapping.get(key)
    if not isinstance(values, list) or not values or not all(isinstance(v, str) and v.strip() for v in values):
        raise ValueError(f"{where}: '{key}' must be a non-empty list of non-empty strings")
    return values


def _term(value: str) -> str:
    return " ".join(value.casefold().split())


@dataclass(frozen=True)
class LegalScope:
    version: str
    in_scope_group_ids: tuple[str, ...]
    excluded_field_ids: tuple[str, ...]
    corpus_groups: tuple[str, ...]
    in_scope_terms: tuple[str, ...]
    excluded_terms: tuple[str, ...]

    @classmethod
    def load(cls, path: Path | str = DEFAULT_SCOPE_PATH) -> LegalScope:
        path = Path(path)
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError) as exc:
            raise ValueError(f"Cannot read legal scope file {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"{path}: expected a mapping")
        version = _text(data, "scope_version", str(path))
        for key in ("srs_version", "refusal_scope_router", "refusal_scope_text", "refusal_scope_text_before_rollout"):
            _text(data, key, str(path))
        _strings(data, "refusal_scope_routers_before_rollout", str(path))

        seen_ids: set[str] = set()
        ids: dict[str, list[str]] = {}
        terms: dict[str, dict[str, str]] = {}
        corpus_groups: list[str] = []
        for section in ("in_scope_groups", "excluded_fields"):
            entries = data.get(section)
            if not isinstance(entries, list) or not entries:
                raise ValueError(f"{path}: '{section}' must be a non-empty list")
            ids[section], terms[section] = [], {}
            for index, entry in enumerate(entries):
                where = f"{path}: {section}[{index}]"
                if not isinstance(entry, dict):
                    raise ValueError(f"{where}: expected a mapping")
                identifier = _text(entry, "id", where)
                if identifier in seen_ids:
                    raise ValueError(f"{where}: duplicate id '{identifier}'")
                seen_ids.add(identifier)
                ids[section].append(identifier)
                _text(entry, "label", where)
                if section == "in_scope_groups":
                    corpus_groups.append(_text(entry, "corpus_group", where))
                else:
                    _strings(entry, "router_v5_groups", where)
                for raw in _strings(entry, "terms", f"{where} ({identifier})"):
                    terms[section].setdefault(_term(raw), identifier)
        overlap = terms["in_scope_groups"].keys() & terms["excluded_fields"].keys()
        if overlap:
            details = ", ".join(
                f"'{term}' ({terms['in_scope_groups'][term]} / {terms['excluded_fields'][term]})" for term in sorted(overlap)
            )
            raise ValueError(f"{path}: terms listed both in scope and excluded: {details}")
        return cls(
            version=version,
            in_scope_group_ids=tuple(ids["in_scope_groups"]),
            excluded_field_ids=tuple(ids["excluded_fields"]),
            corpus_groups=tuple(corpus_groups),
            in_scope_terms=tuple(terms["in_scope_groups"]),
            excluded_terms=tuple(terms["excluded_fields"]),
        )


@lru_cache(maxsize=1)
def default_scope_version() -> str:
    """Scope version of the deployed configuration, read once per process."""
    return LegalScope.load(DEFAULT_SCOPE_PATH).version
