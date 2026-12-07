"""Alias rules v2 on the Corpus v3 registry (FR2.2 option a); v1 behaviour is covered by test_document_aliases.py."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from embedding.vector_store import chunk_file_sha256
from evaluation.citation_parser import find_alias_mentions
from evaluation.document_aliases import (
    SOURCE_REVIEW_V2,
    VERSION,
    VERSION_V2,
    build_alias_map,
    load_alias_map,
    resolve_document_alias,
    validate_alias_map,
)
from scripts.build_document_aliases import main as build_main

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data/chunking_output_v3/release_20261207/document_versions_v3.json"
ALIASES = ROOT / "data/reference/document_aliases_v3.json"


@pytest.fixture(scope="module")
def registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8-sig"))


@pytest.fixture(scope="module")
def aliases(registry):
    return build_alias_map(registry, VERSION_V2)


def _doc(did, number, document_type="Thông tư", issue="2020-01-02", effective="2020-02-01"):
    return {"document_id": did, "doc_key": did, "document_number": number,
            "title": f"{document_type} {number}", "document_type": document_type,
            "issue_date": issue, "effective_date": effective, "expiry_date": None}


def test_generated_file_is_current_and_built_from_a_released_registry(registry, aliases):
    assert load_alias_map(ALIASES, REGISTRY) == aliases
    assert aliases["version"] == VERSION_V2 and len(aliases["documents"]) == len(registry) == 592
    releases = json.loads((ROOT / "data/reference/corpus_releases.json").read_text(encoding="utf-8"))
    records = releases if isinstance(releases, list) else releases.get("releases", releases)
    records = records if isinstance(records, list) else list(records.values())
    assert chunk_file_sha256(REGISTRY) in {r["source"]["document_versions_sha256"] for r in records}
    assert build_main(["--registry", str(REGISTRY), "--output", str(ALIASES), "--check"]) == 0


def test_v1_rules_still_reject_the_corpus_v3_registry(registry):
    with pytest.raises(ValueError, match="file_code"):
        build_alias_map(registry)
    with pytest.raises(ValueError, match="document_type"):
        build_alias_map([{**doc, "file_code": doc["doc_key"]} for doc in registry])


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Hiến pháp 2013", "vbpl_32801"),
        ("Hiến pháp năm 2013", "vbpl_32801"),
        ("BLDS 2015", "bl_91_2015_qh13"),
        ("Bộ luật dân sự năm 2005", "332005qh11"),
        ("BLHS", "1002015qh13"),
        ("Luật HNGĐ 2014", "l_52_2014_qh13"),
        ("Luật Căn cước 2023", "262023qh15"),
        ("Nghị định Đăng ký hộ tịch", "nd_83_1998_nd_cp"),
        ("Án lệ số 41/2021/AL", "anle412021al"),
        ("Sắc lệnh số 25", "25"),
        ("Nghị định 126/2014", "nd_126_2014_nd_cp"),
        ("02/VBHN-BYT", "02vbhnbyt"),
        ("Hiệp định tương trợ tư pháp về dân sự và hình sự giữa Việt Nam - Lào", "tvpl_153635"),
    ],
)
def test_corpus_v3_citations_resolve(aliases, text, expected):
    result = resolve_document_alias(text, aliases)
    assert (result["status"], result["document_id"]) == ("resolved", expected)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Bộ luật Dân sự", {"44lctn", "332005qh11", "bl_91_2015_qh13"}),
        ("Luật Hôn nhân và gia đình", {"2sl", "vbpl_2798", "l_22_2000_qh10", "l_52_2014_qh13"}),
        ("Luật Quốc tịch Việt Nam", {"vbpl_2558", "071998qh10", "l_24_2008_qh12"}),
    ],
)
def test_names_shared_by_versions_stay_ambiguous(aliases, text, expected):
    result = resolve_document_alias(text, aliases)
    assert result["status"] == "ambiguous" and set(result["candidates"]) == expected


@pytest.mark.parametrize("text", ["25", "3/2016", "Căn cước", "Đăng ký hộ tịch", "Án lệ", "Hiến pháp", "Không số"])
def test_bare_numbers_type_names_and_untyped_titles_are_not_aliases(aliases, text):
    assert resolve_document_alias(text, aliases)["status"] == "not_found"


def test_every_strong_alias_has_a_letter_and_ordinary_questions_have_no_mention(aliases):
    strong = [key for key, entry in aliases["aliases"].items() if not entry["requires_identity_context"]]
    assert strong and not [key for key in strong if key.replace(" ", "").isdigit()]
    question = "Tôi 25 tuổi, tháng 3/2016 đăng ký hộ tịch thì có cần căn cước và án lệ nào áp dụng?"
    assert find_alias_mentions(question, aliases) == []
    assert resolve_document_alias("Án lệ 2016", aliases)["status"] == "ambiguous"
    assert aliases["aliases"]["an le 2016"]["requires_identity_context"] is True


def test_documents_without_a_number_get_no_number_alias(registry, aliases):
    numberless = {doc["document_id"] for doc in registry
                  if doc["document_number"].casefold().replace(" ", "").startswith(("khôngsố", "khongso"))}
    assert len(numberless) == 23
    for key in ("khong so", "khongso", "luat khong so", "luat so khong so"):
        assert key not in aliases["aliases"]
    # "Khongso01" is also the canonical id of that protocol: only id aliases, no number alias.
    assert set(aliases["aliases"]["khongso01"]["kinds"]) == {"canonical_id", "file_code"}
    assert resolve_document_alias("Luật Quốc tịch Việt Nam năm 1988", aliases)["document_id"] == "vbpl_2558"


def test_type_hint_accepts_v2_types_only_for_v2_maps(aliases):
    result = resolve_document_alias("Án lệ 2016", aliases, document_type="Án lệ")
    assert result["status"] == "ambiguous" and len(result["candidates"]) == 4
    assert resolve_document_alias("Án lệ 41", aliases, year=2021)["document_id"] == "anle412021al"


def test_source_review_flags_are_recorded(aliases):
    flagged = {did: doc["source_review"] for did, doc in aliases["documents"].items() if doc["source_review"]}
    assert flagged == SOURCE_REVIEW_V2


def test_consolidated_texts_and_treaty_numbers_are_accepted():
    registry = [
        _doc("vbhn", "01/VBHN-BTP", "Văn bản hợp nhất", issue="2020-01-02", effective="2015-01-01"),
        _doc("treaty", "24/2006/LPQT", "Điều ước quốc tế", issue="2005-12-20", effective="2006-01-01"),
        _doc("none_a", "Không số", "Luật"),
        _doc("none_b", "Không số", "Hiến pháp"),
    ]
    artifact = build_alias_map(registry, VERSION_V2)
    assert all(doc["source_review"] is None for doc in artifact["documents"].values())


@pytest.mark.parametrize(
    "doc,message",
    [
        (_doc("x", "01/2020/TT-BTP", effective="2019-12-01"), "explicit source review"),
        (_doc("1122000ttbtc", "112/2000/TT-BTC", issue="2000-11-21", effective="2000-12-06"), "no longer applies"),
        (_doc("x", "24/2006/TT-BTP", issue="2005-12-20"), "year differs"),
    ],
)
def test_unreviewed_date_issues_still_fail(doc, message):
    with pytest.raises(ValueError, match=message):
        build_alias_map([doc], VERSION_V2)


@pytest.mark.parametrize("mode", ["missing_flag", "bad_flag", "v2_type_in_v1_map"])
def test_corrupted_v2_map_rejected(aliases, mode):
    artifact = deepcopy(aliases)
    doc = artifact["documents"]["anle412021al"]
    if mode == "missing_flag":
        del doc["source_review"]
    elif mode == "bad_flag":
        doc["source_review"] = "looks_fine"
    else:
        artifact["version"] = VERSION
    with pytest.raises(ValueError):
        validate_alias_map(artifact)


def test_loader_rebuilds_with_the_artifact_rule_version(registry, aliases, tmp_path):
    tampered = deepcopy(aliases)
    tampered["aliases"]["blds 2015"]["document_ids"] = ["332005qh11"]
    path = tmp_path / "aliases.json"
    path.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="stale"):
        load_alias_map(path, REGISTRY)


def test_builder_refuses_to_overwrite_without_force(tmp_path):
    output = tmp_path / "aliases.json"
    output.write_text("{}", encoding="utf-8")
    assert build_main(["--registry", str(REGISTRY), "--output", str(output)]) == 2
    assert build_main(["--registry", str(REGISTRY), "--output", str(output), "--check"]) == 1
    assert build_main(["--registry", str(REGISTRY), "--output", str(output), "--force"]) == 0
    assert build_main(["--registry", str(REGISTRY), "--output", str(output), "--check"]) == 0
