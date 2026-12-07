"""Exact-span document alias lookup for citation consumers; no legal inference."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
# Rule versions. v1 builds the 28-document registry (data/reference/document_versions.json);
# its output must not change. v2 builds the Corpus v3 registry: 16 document types, documents
# without a number, `doc_key` instead of `file_code`. build_alias_map lists the differences.
VERSION = "document_aliases_v1"
VERSION_V2 = "document_aliases_v2"
NORMALIZER = "nfkd_casefold_alnum_v1"
ALIAS_KINDS = {
    "canonical_id",
    "file_code",
    "document_number",
    "title",
    "year",
    "title_without_year",
    "title_with_issue_year",
    "number_variant",
    "type_number",
    "type_year",
    "family_law_short_title",
    "type_number_without_year",
    "short_title",
}
WEAK_KINDS = {"year", "type_year", "type_number_without_year"}
TYPE_FORMS = {
    "Luật": ("Luật", "L"),
    "Nghị định": ("Nghị định", "NĐ", "ND"),
    "Nghị quyết": ("Nghị quyết", "NQ"),
    "Thông tư": ("Thông tư", "TT"),
    "Thông tư liên tịch": ("Thông tư liên tịch", "TTLT"),
    # v2 only (Corpus v3). Abbreviations only where they are in common use.
    "Bộ luật": ("Bộ luật",),
    "Hiến pháp": ("Hiến pháp",),
    "Pháp lệnh": ("Pháp lệnh", "PL"),
    "Sắc lệnh": ("Sắc lệnh",),
    "Quyết định": ("Quyết định", "QĐ", "QD"),
    "Nghị quyết liên tịch": ("Nghị quyết liên tịch", "NQLT"),
    "Văn bản hợp nhất": ("Văn bản hợp nhất", "VBHN"),
    "Án lệ": ("Án lệ",),
    "Điều ước quốc tế": ("Điều ước quốc tế",),
    "Công ước": ("Công ước",),
    "Nghị định thư": ("Nghị định thư",),
}
V1_TYPES = frozenset({"Luật", "Nghị định", "Nghị quyết", "Thông tư", "Thông tư liên tịch"})
TREATY_TYPES = frozenset({"Điều ước quốc tế", "Công ước", "Nghị định thư"})
VERSION_TYPES = {VERSION: V1_TYPES, VERSION_V2: frozenset(TYPE_FORMS)}
FAMILY_LAW_TITLE = "Luật Hôn nhân và gia đình"
FAMILY_LAW_SHORT_TITLES = ("Luật HNGĐ", "Luật HNGD", "Luật HN&GĐ")
# v2: abbreviations of the codes, keyed by the normalized name without year.
SHORT_TITLES_V2 = {
    "bo luat dan su": ("BLDS",),
    "bo luat to tung dan su": ("BLTTDS",),
    "bo luat hinh su": ("BLHS",),
}
# v2: registry rows whose effective date precedes the issue date, waiting for a source check
# by the registry owner. The build fails on any other such row, and on a listed row that no
# longer has the issue, so this list cannot go stale.
SOURCE_REVIEW_V2 = {
    "1122000ttbtc": "effective_before_issue",
    "163qdbtp": "effective_before_issue",
}
SOURCE_REVIEW_CODES = frozenset({"effective_before_issue"})
# v2: "Không số", "Khongso", "Khongso01" mark documents published without a number.
NUMBERLESS = re.compile(r"khong ?so[0-9]*")
NUMBER_PLACEHOLDER = re.compile(r"\s+số\s+Không\s+số\b", re.IGNORECASE)
YEAR_SUFFIX = re.compile(r"\s+(?:năm\s+)?(?:19|20)[0-9]{2}$", re.IGNORECASE)


def normalize_alias(value):
    if not isinstance(value, str):
        raise ValueError("Alias must be a string")
    value = unicodedata.normalize("NFKD", value.casefold().replace("đ", "d"))
    value = "".join(c for c in value if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in value).split())


def canonical_hash(value):
    return hashlib.sha256(
        (
            json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            + "\n"
        ).encode()
    ).hexdigest()


def iso_date(value, label):
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(f"{label}: ISO date string required")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label}: invalid ISO date") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{label}: ISO YYYY-MM-DD required")
    return value


def document_period(document):
    values = []
    for canonical, legacy in [
        ("effective_from", "effective_date"),
        ("effective_to", "expiry_date"),
    ]:
        new = iso_date(document.get(canonical), canonical)
        old = iso_date(document.get(legacy), legacy)
        if new and old and new != old:
            raise ValueError(f"Conflicting {canonical}/{legacy}")
        values.append(new or old)
    if values[0] and values[1] and values[0] >= values[1]:
        raise ValueError("Effective period must have start < end")
    return tuple(values)


def _rules(version):
    if not isinstance(version, str) or version not in VERSION_TYPES:
        raise ValueError("Unsupported alias map/normalizer version")
    return version


def file_code(document, version=VERSION):
    """v1 registries carry `file_code`; the Corpus v3 registry carries `doc_key`."""
    if version == VERSION:
        return document.get("file_code")
    return document.get("file_code", document.get("doc_key"))


def is_numberless(document_number):
    return bool(NUMBERLESS.fullmatch(normalize_alias(document_number)))


def validate_registry(registry, version=VERSION):
    """Raise on an invalid registry; return the v2 source-review flags {document_id: code}."""
    v2 = _rules(version) == VERSION_V2
    if not isinstance(registry, list) or not registry:
        raise ValueError("Registry must be a nonempty document array")
    seen = {field: set() for field in ("document_id", "document_number", "file_code")}
    flags = {}
    for document in registry:
        if not isinstance(document, dict):
            raise ValueError("Document must be an object")
        for field in (
            "document_id",
            "document_number",
            "file_code",
            "title",
            "document_type",
            "issue_date",
        ):
            value = file_code(document, version) if field == "file_code" else document.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Missing/non-string document {field}")
        if not re.fullmatch(r"[a-z0-9_]+", document["document_id"]):
            raise ValueError("Invalid canonical document_id")
        if document["document_type"] not in VERSION_TYPES[version]:
            raise ValueError("Unsupported document_type; review alias generation rules")
        numberless = v2 and is_numberless(document["document_number"])
        for field, values in seen.items():
            if field == "document_number" and numberless:
                continue
            value = file_code(document, version) if field == "file_code" else document[field]
            key = normalize_alias(value)
            if not key or key in values:
                raise ValueError(f"Duplicate/empty document {field}")
            values.add(key)
        issue = iso_date(document["issue_date"], "issue_date")
        year = re.search(r"/(19[0-9]{2}|20[0-9]{2})/", document["document_number"])
        # A treaty's LPQT number carries the year it was published, not the signing year.
        treaty = v2 and document["document_type"] == "Điều ước quốc tế"
        if year and year[1] != issue[:4] and not treaty:
            raise ValueError("Document number year differs from issue_date year")
        start, _ = document_period(document)
        # A consolidated text is issued after the provisions it consolidates took effect.
        consolidated = v2 and document["document_type"] == "Văn bản hợp nhất"
        before_issue = bool(start and start < issue) and not consolidated
        flag = SOURCE_REVIEW_V2.get(document["document_id"]) if v2 else None
        if flag and not before_issue:
            raise ValueError(
                f"{document['document_id']}: source-review flag no longer applies; remove it"
            )
        if before_issue and not flag:
            raise ValueError(
                "Effective start precedes issue date; requires explicit source review"
            )
        if flag:
            flags[document["document_id"]] = flag
    return flags


def _names_v2(doc, numberless, type_keys):
    """Title forms: as registered, without the "số Không số" placeholder, without the number.

    A form that does not start with a type name gets the full type name in front: a bare
    "Đăng ký hộ tịch" or "Căn cước" would match ordinary questions. Treaty titles name the
    instrument ("Hiệp định…", "Công ước…") and stay as they are."""
    title, number = doc["title"], doc["document_number"]
    cleaned = " ".join(NUMBER_PLACEHOLDER.sub("", title).split())
    names = [title, cleaned]
    if not numberless:
        stripped = re.sub(
            rf"(?:\s+số)?\s+{re.escape(number)}(?![\w/-])", "", cleaned, flags=re.IGNORECASE
        )
        names.append(" ".join(stripped.split()))
    typed = []
    for name in names:
        tokens = normalize_alias(name).split()
        if not tokens:
            continue
        if doc["document_type"] not in TREATY_TYPES and not any(
            tokens[: len(key.split())] == key.split() for key in type_keys
        ):
            name = f"{TYPE_FORMS[doc['document_type']][0]} {name}"
        typed.append(name)
    return list(dict.fromkeys(typed))


def build_alias_map(registry, version=VERSION):
    """Build the alias map. v2 differs from v1 as follows:

    - `doc_key` stands in for `file_code`; the 11 Corpus v3 document types are accepted;
    - a document without a number gets no number aliases and may share its number placeholder;
    - a strong alias must contain a letter: bare numbers ("25", "3/2016") occur in dates and ages;
    - titles also count without the "số Không số" placeholder and without the document number,
      and with "<title> <year>"; a title form gets its type name in front when it lacks one
      ("Căn cước" becomes "Luật Căn cước"), except for treaties; a form that is only a type
      name ("Án lệ") is dropped;
    - the codes get their abbreviations (BLDS, BLTTDS, BLHS);
    - a consolidated text (VBHN) may take effect before its issue date and a treaty's LPQT number
      may carry a later year; other date issues need an entry in SOURCE_REVIEW_V2.
    """
    flags = validate_registry(registry, version)
    v2 = version == VERSION_V2
    type_keys = {normalize_alias(form) for forms in TYPE_FORMS.values() for form in forms}
    entries = defaultdict(
        lambda: {"document_ids": set(), "forms": set(), "kinds": set()}
    )
    documents = {}

    def add(form, document_id, kind):
        key = normalize_alias(form)
        if v2 and kind not in WEAK_KINDS and key.replace(" ", "").isdigit():
            return
        if key:
            entry = entries[key]
            entry["document_ids"].add(document_id)
            entry["forms"].add(form)
            entry["kinds"].add(kind)

    for doc in registry:
        did, title, number = doc["document_id"], doc["title"], doc["document_number"]
        year = doc["issue_date"][:4]
        start, end = document_period(doc)
        documents[did] = dict(
            document_number=number,
            title=title,
            document_type=doc["document_type"],
            issue_year=year,
            effective_from=start,
            effective_to=end,
            temporal_scope=doc.get("provision_status", "document_level_only"),
            source_fields={
                "effective_from": "effective_from"
                if "effective_from" in doc
                else "effective_date",
                "effective_to": "effective_to"
                if "effective_to" in doc
                else "expiry_date",
            },
        )
        if v2:
            documents[did]["source_review"] = flags.get(did)
        numberless = v2 and is_numberless(number)
        for form, kind in [
            (did, "canonical_id"),
            (file_code(doc, version), "file_code"),
            *([] if numberless else [(number, "document_number")]),
            (year, "year"),
            (f"năm {year}", "year"),
        ]:
            add(form, did, kind)
        for name in _names_v2(doc, numberless, type_keys) if v2 else [title]:
            if v2 and normalize_alias(name) in type_keys:
                continue
            add(name, did, "title")
            bare_title = YEAR_SUFFIX.sub("", name)
            add(f"{bare_title} năm {year}", did, "title_with_issue_year")
            if v2:
                add(f"{bare_title} {year}", did, "title_with_issue_year")
                # "Hiến pháp năm 2013": the name without its year is only a type name.
                if normalize_alias(bare_title) in type_keys:
                    continue
            add(bare_title, did, "title_without_year")
            family_law = (
                normalize_alias(bare_title) == normalize_alias(FAMILY_LAW_TITLE)
                if v2
                else bare_title == FAMILY_LAW_TITLE
            )
            short_names = [(n, "family_law_short_title") for n in FAMILY_LAW_SHORT_TITLES] if family_law else []
            if v2:
                short_names += [(n, "short_title") for n in SHORT_TITLES_V2.get(normalize_alias(bare_title), ())]
            for short, kind in short_names:
                for spelling in (short, f"{short} {year}", f"{short} năm {year}"):
                    add(spelling, did, kind)
        if numberless:
            continue
        # Shorten only a known number, retaining its year. Never drop authority
        # from an unknown full number during lookup.
        numbers = {number}
        match = re.match(r"([0-9]+)([a-zA-Z]?)/(19[0-9]{2}|20[0-9]{2})/", number)
        if match:
            unpadded = f"{int(match[1])}{match[2]}/{match[3]}"
            suffix = number[match.end() :]
            numbers |= {number[: match.end() - 1], unpadded, f"{unpadded}/{suffix}"}
            for kind in TYPE_FORMS[doc["document_type"]]:
                for spelling in (
                    f"{kind} {int(match[1])}{match[2]}",
                    f"{kind} số {int(match[1])}{match[2]}",
                ):
                    add(spelling, did, "type_number_without_year")
        for form in numbers:
            add(form, did, "number_variant")
            for kind in TYPE_FORMS[doc["document_type"]]:
                for spelling in (
                    f"{kind} {form}",
                    f"{kind} số {form}",
                    f"{kind}{form}",
                ):
                    add(spelling, did, "type_number")
        for kind in TYPE_FORMS[doc["document_type"]]:
            add(f"{kind} {year}", did, "type_year")
    aliases = {
        key: {
            "document_ids": sorted(value["document_ids"]),
            "forms": sorted(value["forms"]),
            "kinds": sorted(value["kinds"]),
            "ambiguous": len(value["document_ids"]) > 1,
            "requires_identity_context": value["kinds"] <= WEAK_KINDS,
        }
        for key, value in sorted(entries.items())
    }
    return dict(
        version=version,
        normalization=NORMALIZER,
        review_status="pending_peer_review",
        registry_canonical_sha256=canonical_hash(registry),
        temporal_policy="Identity only; no newest/effective-date auto-selection; blank end is not proof of provision validity",
        documents=dict(sorted(documents.items())),
        aliases=aliases,
    )


def validate_alias_map(artifact):
    if not isinstance(artifact, dict) or artifact.get("normalization") != NORMALIZER:
        raise ValueError("Unsupported alias map/normalizer version")
    version = _rules(artifact.get("version"))
    docs, entries = artifact.get("documents"), artifact.get("aliases")
    if (
        not isinstance(docs, dict)
        or not docs
        or not isinstance(entries, dict)
        or not entries
    ):
        raise ValueError("Alias map documents/aliases must be nonempty objects")
    fingerprint = artifact.get("registry_canonical_sha256")
    if not isinstance(fingerprint, str) or not re.fullmatch(
        r"[a-f0-9]{64}", fingerprint
    ):
        raise ValueError("Missing registry fingerprint")
    for did, doc in docs.items():
        if (
            not isinstance(did, str)
            or not re.fullmatch(r"[a-z0-9_]+", did)
            or not isinstance(doc, dict)
            or not isinstance(doc.get("issue_year"), str)
            or not re.fullmatch(r"[0-9]{4}", doc["issue_year"])
            or not isinstance(doc.get("document_type"), str)
            or doc["document_type"] not in VERSION_TYPES[version]
        ):
            raise ValueError("Invalid alias document metadata")
        if version == VERSION_V2 and (
            "source_review" not in doc
            or (doc["source_review"] is not None and doc["source_review"] not in SOURCE_REVIEW_CODES)
        ):
            raise ValueError("Invalid source_review flag")
        document_period(doc)
    for key, entry in entries.items():
        if (
            not isinstance(key, str)
            or not key
            or key != normalize_alias(key)
            or not isinstance(entry, dict)
        ):
            raise ValueError("Invalid normalized alias key/entry")
        ids = entry.get("document_ids")
        if (
            not isinstance(ids, list)
            or not ids
            or any(not isinstance(did, str) or did not in docs for did in ids)
            or len(set(ids)) != len(ids)
            or entry.get("ambiguous") is not (len(ids) > 1)
        ):
            raise ValueError("Invalid alias candidates/ambiguity flag")
        kinds = entry.get("kinds")
        if (
            not isinstance(kinds, list)
            or not kinds
            or any(not isinstance(k, str) or k not in ALIAS_KINDS for k in kinds)
            or len(set(kinds)) != len(kinds)
        ):
            raise ValueError("Invalid alias kinds")
        if entry.get("requires_identity_context") is not (set(kinds) <= WEAK_KINDS):
            raise ValueError("Invalid weak-alias context flag")
    return artifact


def load_alias_map(path=None, registry_path=None):
    path = Path(path) if path else ROOT / "data/reference/document_aliases.json"
    registry_path = (
        Path(registry_path)
        if registry_path
        else ROOT / "data/reference/document_versions.json"
    )
    artifact = validate_alias_map(json.loads(path.read_text(encoding="utf-8-sig")))
    registry = json.loads(registry_path.read_text(encoding="utf-8-sig"))
    if artifact != build_alias_map(registry, artifact["version"]):
        raise ValueError(
            "Alias map stale/tampered or registry changed; rebuild and review"
        )
    return artifact


def resolve_document_alias(text, artifact, *, year=None, document_type=None):
    """Resolve an exact citation span. Ambiguity remains unless explicit hints resolve it."""
    validate_alias_map(artifact)
    key = normalize_alias(text)
    if not key:
        raise ValueError("Alias must not be empty")
    if year is not None:
        if (
            isinstance(year, bool)
            or not isinstance(year, (str, int))
            or not re.fullmatch(r"(?:19|20)[0-9]{2}", str(year))
        ):
            raise ValueError("Year hint must have four digits")
        year = str(year)
    canonical_type = None
    if document_type is not None:
        canonical_type = next(
            (
                name
                for name, forms in TYPE_FORMS.items()
                if name in VERSION_TYPES[artifact["version"]]
                and normalize_alias(document_type) in {normalize_alias(f) for f in forms}
            ),
            None,
        )
        if canonical_type is None:
            raise ValueError("Unknown document type hint")
    entry = artifact["aliases"].get(key)
    ids = list(entry["document_ids"]) if entry else []
    if any(did not in artifact["documents"] for did in ids):
        raise ValueError("Alias references unknown canonical document")
    ids = [
        did
        for did in ids
        if (year is None or artifact["documents"][did]["issue_year"] == year)
        and (
            canonical_type is None
            or artifact["documents"][did]["document_type"] == canonical_type
        )
    ]
    weak_identity = entry.get("requires_identity_context", False) if entry else False
    if entry and "type_number_without_year" in entry["kinds"] and year is not None:
        weak_identity = False
    status = (
        "not_found"
        if not ids
        else "ambiguous"
        if len(ids) > 1
        else "insufficient_context"
        if weak_identity
        else "resolved"
    )
    return dict(
        status=status,
        normalized_alias=key,
        document_id=ids[0] if status == "resolved" else None,
        candidates=ids,
    )
