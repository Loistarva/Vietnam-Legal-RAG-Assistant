"""Deterministic extraction of explicit document and provision filters (FR2.2)."""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from embedding.vector_store import chunk_file_sha256
from evaluation.citation_parser import find_alias_mentions, parse_provisions
from evaluation.document_aliases import load_alias_map
from retrieval.temporal import extract_question_as_of_date
from schemas.models import MAX_METADATA_FILTER_IDS, MetadataFilters

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "configs/metadata_extraction.yaml"


class MetadataExtractionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: bool
    registry_path: str = Field(min_length=1)
    alias_map_path: str = Field(min_length=1)
    corpus_path: str = Field(min_length=1)
    extraction_version: str = Field(min_length=1)
    max_ids_per_field: int = Field(ge=1, le=MAX_METADATA_FILTER_IDS)
    fallback_on_empty: bool
    document_type_keywords: dict[str, str]
    issuing_body_keywords: dict[str, str]
    # Rule 2 (one ambiguous name, e.g. "Luật hôn nhân và gia đình"). Off on Corpus v3, where the
    # text in force is often a VBHN or an implementing document, not one of the named versions.
    ambiguous_document_filter: bool = True


def load_metadata_extraction_config(path: str | Path = DEFAULT_CONFIG) -> MetadataExtractionConfig:
    return MetadataExtractionConfig.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


@dataclass(frozen=True)
class MetadataExtractionResult:
    metadata_filters: MetadataFilters | None
    trace: dict[str, Any]


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


_TONES = {"a": "àáảãạ", "e": "èéẻẽẹ", "y": "ỳýỷỹỵ"}
_TONE_CARRIER = {"a": ("o", "òóỏõọ"), "e": ("o", "òóỏõọ"), "y": ("u", "ùúủũụ")}
_TONE_SHIFT = {
    first + toned: carrier_toned[i] + vowel
    for vowel, toned_forms in _TONES.items()
    for first, carrier_toned in (_TONE_CARRIER[vowel],)
    for i, toned in enumerate(toned_forms)
}
_TONE_PATTERN = re.compile("|".join(_TONE_SHIFT))


def _fold_keywords(text: str) -> str:
    """``_fold`` plus one tone placement for oa/oe/uy ("toà" and "tòa" both become "tòa")."""
    return _TONE_PATTERN.sub(lambda match: _TONE_SHIFT[match.group(0)], _fold(text))


def _alternatives(keywords: dict[str, str]) -> str:
    if not keywords:
        return r"(?!x)x"
    return "|".join(re.escape(word) for word in sorted(keywords, key=len, reverse=True))


class MetadataFilterExtractor:
    def __init__(self, config: MetadataExtractionConfig, *,
                 registry_path: Path | None = None, alias_map_path: Path | None = None,
                 corpus_path: Path | None = None):
        self.config = config
        if registry_path is None:
            registry_path = ROOT / config.registry_path
        if alias_map_path is None:
            alias_map_path = ROOT / config.alias_map_path
        if corpus_path is None:
            corpus_path = ROOT / config.corpus_path
        self.alias_map = load_alias_map(alias_map_path, registry_path)
        self.catalog = json.loads(registry_path.read_text(encoding="utf-8-sig"))
        # Corpus v3: a text replaced by a consolidated text (VBHN) or a newer decision.
        self.successors = {doc["document_id"]: doc["superseded_text_by"]
                           for doc in self.catalog if doc.get("superseded_text_by")}
        unknown = sorted(set(self.successors.values()) - {doc["document_id"] for doc in self.catalog})
        if unknown:
            raise ValueError(f"superseded_text_by trỏ tới văn bản không có trong danh mục: {unknown}")
        types = {_fold_keywords(k): v for k, v in config.document_type_keywords.items()}
        bodies = {_fold_keywords(k): _fold_keywords(v) for k, v in config.issuing_body_keywords.items()}
        self.types = types
        self.bodies = bodies
        type_words, body_words = _alternatives(types), _alternatives(bodies)
        self.keywords = re.compile(rf"\b(?:{_alternatives(types | bodies)})\b")
        # A named issuer may qualify the type before its issue year (FR2.2-AC5).
        self.issue_year = re.compile(
            rf"\b(?:(?:{type_words})(?:\s+(?:của\s+)?(?:{body_words}))*\s+(?:năm\s+)?"
            rf"|ban hành năm\s+)(?P<year>(?:19|20)\d{{2}})\b"
        )
        self.corpus_sha256 = chunk_file_sha256(corpus_path)
        self.articles: dict[tuple[str, str], str] = {}
        self.clauses: dict[tuple[str, str], str] = {}
        with corpus_path.open(encoding="utf-8-sig") as stream:
            for line in stream:
                if not line.strip():
                    continue
                chunk = json.loads(line)
                article_id = chunk.get("article_id")
                if article_id and chunk.get("article_number") is not None:
                    self.articles[chunk["document_id"], str(chunk["article_number"]).casefold()] = article_id
                    ref = re.fullmatch(r"(?:khoản\s+)?(\d+[a-z]?)", _fold(str(chunk.get("clause_ref") or "")))
                    if ref and chunk.get("clause_id"):
                        self.clauses[article_id, ref[1]] = chunk["clause_id"]

    def _catalog_documents(self, query: str) -> tuple[int | None, list[str], str | None]:
        query = _fold_keywords(query)
        words = set(self.keywords.findall(query))
        types = {self.types[word] for word in words if word in self.types}
        bodies = {self.bodies[word] for word in words if word in self.bodies}
        years = set()
        for line in query.splitlines():
            for match in self.issue_year.finditer(line):
                # Only discard this occurrence if it supplies the temporal parser's date.
                before = extract_question_as_of_date(line[:match.start("year")])
                through = extract_question_as_of_date(line[:match.end("year")])
                if before == through:
                    years.add(match["year"])
        if not (types or bodies or years):
            generic = re.search(r"\b(?:luật|theo quy định)\b", query)
            return 5 if generic else None, [], None
        ids = sorted(doc["document_id"] for doc in self.catalog
                     if types <= {doc["document_type"]} and years <= {doc["issue_date"][:4]}
                     and all(body in _fold_keywords(doc["issuing_body"]) for body in bodies))
        return 4, ids, None if ids else "no_catalog_match"

    def _document_ids(self, query: str, mentions: list[dict[str, Any]]) -> tuple[int | None, list[str], str | None]:
        if not mentions:
            return self._catalog_documents(query)
        resolutions = [mention["resolution"] for mention in mentions]
        if all(item["status"] == "resolved" for item in resolutions):
            ids = {item["document_id"] for item in resolutions}
            if len(ids) == 1:
                return 1, sorted(ids), None
        if len(resolutions) == 1 and resolutions[0]["status"] == "ambiguous":
            return 2, sorted(resolutions[0]["candidates"]), None
        return 3, [], "multiple_documents"

    def _with_text_versions(self, ids: list[str]) -> list[str]:
        """Add, transitively, the texts that supersede each document; the validity filter then
        keeps the one in force at ``as_of_date``."""
        found, todo = set(ids), list(ids)
        while todo:
            successor = self.successors.get(todo.pop())
            if successor and successor not in found:
                found.add(successor)
                todo.append(successor)
        return sorted(found)

    def extract(self, query: str) -> MetadataExtractionResult:
        query = _fold(query)
        mentions = find_alias_mentions(query, self.alias_map)
        rule, named, skipped = self._document_ids(query, mentions)
        if rule == 2 and not self.config.ambiguous_document_filter:
            named, skipped = [], "ambiguous_document"
        ids = self._with_text_versions(named)
        limit = self.config.max_ids_per_field
        fields = {}
        if len(ids) > limit:
            skipped = "filter_too_broad"
        elif ids:
            fields["document_ids"] = ids
        if len(named) == 1 and rule in (1, 4) and "document_ids" in fields:
            articles, clauses = set(), set()
            provisions = parse_provisions(query)
            all_clauses_known = True
            for provision in provisions:
                # The same article number in each text version (a VBHN keeps the numbering).
                found = [self.articles[key] for key in ((doc, provision["article_number"]) for doc in ids)
                         if key in self.articles]
                if not found:
                    skipped = "article_not_in_corpus"
                    break
                for article in found:
                    articles.add(article)
                    clause = self.clauses.get((article, provision["clause_number"]))
                    if clause:
                        clauses.add(clause)
                    else:
                        all_clauses_known = False
            else:
                if len(articles) > limit or len(clauses) > limit:
                    skipped = "filter_too_broad"
                elif articles:
                    fields["article_ids"] = sorted(articles)
                    if all_clauses_known:
                        fields["clause_ids"] = sorted(clauses)
        return MetadataExtractionResult(MetadataFilters.model_validate(fields) if fields else None, {
            "version": self.config.extraction_version,
            "rules": [rule] if rule else [],
            "skipped": skipped,
            "document_mentions": len(mentions),
            "text_versions_added": len(ids) - len(named),
            "corpus_sha256": self.corpus_sha256,
        })
