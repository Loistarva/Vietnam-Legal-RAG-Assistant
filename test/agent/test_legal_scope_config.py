"""configs/legal_scope.yaml structure and loader (SRS 2.4.0 section 1.2, D-21 spec section 3)."""
from __future__ import annotations

import csv
from pathlib import Path

import pytest
import yaml

from agent.router.legal_scope import DEFAULT_SCOPE_PATH, LegalScope

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data/staging/corpus_v3_20261130/corpus_final_manifest.csv"
# Ids change only together with the SRS (D-21 spec section 3); 24 excluded fields of SRS section 1.2.
SRS_GROUP_IDS = ("G1", "G2", "G3")
SRS_EXCLUDED_FIELD_IDS = (
    "criminal", "transport", "maritime_telecom_commerce", "tax", "land_administration", "labour",
    "business", "securities", "banking", "health", "environment", "construction", "procurement",
    "education", "civil_service", "fire_safety", "cyber_data", "postal", "fisheries", "veterinary",
    "sports", "intellectual_property", "immigration", "consumer_protection",
)


def test_group_and_field_ids_match_the_srs_lists():
    scope = LegalScope.load()
    assert scope.in_scope_group_ids == SRS_GROUP_IDS
    assert scope.excluded_field_ids == SRS_EXCLUDED_FIELD_IDS


def test_no_term_is_both_in_scope_and_excluded():
    scope = LegalScope.load()
    assert not set(scope.in_scope_terms) & set(scope.excluded_terms)


def test_every_corpus_group_exists_in_the_corpus_v3_manifest():
    with MANIFEST.open(encoding="utf-8-sig", newline="") as handle:
        manifest_groups = {row["group"] for row in csv.DictReader(handle)}
    assert set(LegalScope.load().corpus_groups) <= manifest_groups


def _write(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / "legal_scope.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def _base() -> dict:
    return yaml.safe_load(DEFAULT_SCOPE_PATH.read_text(encoding="utf-8"))


def test_loader_rejects_a_term_listed_on_both_sides(tmp_path):
    data = _base()
    data["excluded_fields"][0]["terms"].append(data["in_scope_groups"][0]["terms"][0].upper())
    with pytest.raises(ValueError, match="both in scope and excluded"):
        LegalScope.load(_write(tmp_path, data))


def test_loader_rejects_duplicate_ids(tmp_path):
    data = _base()
    data["excluded_fields"][1]["id"] = data["excluded_fields"][0]["id"]
    with pytest.raises(ValueError, match="duplicate id"):
        LegalScope.load(_write(tmp_path, data))


@pytest.mark.parametrize(("section", "key"), [
    ("in_scope_groups", "corpus_group"),
    ("in_scope_groups", "terms"),
    ("excluded_fields", "router_v5_groups"),
    ("excluded_fields", "label"),
])
def test_loader_rejects_missing_entry_fields(tmp_path, section, key):
    data = _base()
    del data[section][0][key]
    with pytest.raises(ValueError, match=key):
        LegalScope.load(_write(tmp_path, data))


def test_loader_rejects_a_non_mapping_file(tmp_path):
    path = tmp_path / "legal_scope.yaml"
    path.write_text("- G1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="expected a mapping"):
        LegalScope.load(path)
