"""Shared exact-match metadata filter semantics for BM25 and Dense retrieval."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from schemas.models import MAX_METADATA_FILTER_IDS

ID_LIST_FIELDS = {"document_ids": "document_id", "article_ids": "article_id", "clause_ids": "clause_id"}

FILTER_FIELDS = (
    "document_type", "document_number", "document_id", "article_id", "clause_id", "validity_status",
    *ID_LIST_FIELDS,
)


def normalize_metadata_filters(filters: Mapping[str, Any] | Any | None) -> dict[str, str | tuple[str, ...]]:
    if filters is None:
        return {}
    if hasattr(filters, "model_dump"):
        filters = filters.model_dump(exclude_none=True)
    if not isinstance(filters, Mapping):
        raise TypeError("metadata_filters phải là object MetadataFilters hoặc mapping")
    unknown = set(filters) - set(FILTER_FIELDS)
    if unknown:
        raise ValueError(f"Metadata filters không hỗ trợ các trường: {sorted(unknown)}")
    normalized: dict[str, str | tuple[str, ...]] = {}
    for key, value in filters.items():
        if value is None:
            continue
        if key in ID_LIST_FIELDS:
            single = ID_LIST_FIELDS[key]
            if filters.get(single) is not None:
                raise ValueError(f"Conflicting metadata filters: {key} and {single}")
            if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= MAX_METADATA_FILTER_IDS:
                raise ValueError(f"{key} must contain 1 to {MAX_METADATA_FILTER_IDS} IDs")
            if any(not isinstance(item, str) or not item.strip() for item in value):
                raise ValueError(f"{key} must contain non-empty string IDs")
            normalized[key] = tuple(sorted({item.strip() for item in value}))
            continue
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"metadata_filters.{key} phải là chuỗi không rỗng")
        normalized[key] = value.strip()
    return normalized


def metadata_matches(record: Mapping[str, Any], filters: Mapping[str, Any]) -> bool:
    metadata = record.get("metadata")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    for key, expected in filters.items():
        field = ID_LIST_FIELDS.get(key, key)
        actual = record.get(field)
        if actual is None:
            actual = metadata.get(field)
        if key in ID_LIST_FIELDS:
            if actual not in expected:
                return False
        elif actual != expected:
            return False
    return True
