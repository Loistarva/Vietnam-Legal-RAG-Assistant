"""Regressions from PR #72; synthetic sources, no model download or live calls."""
import json

import jsonschema
import pytest

from orchestration.summarization_service import SummarizationService
from schemas.models import SourceRef, StructuredSummary, SummaryField
from summarization.checklist_qa import numeric_values, party_roles, legal_citations, valid_ref
from summarization.config import SummaryConfig, load_profile
from summarization.context_planner import plan_context, token_upper_bound
from summarization.errors import SummaryError
from summarization.parser import parse_document
from summarization.runtime import Budget, ModelCaller
from summarization.section_identifier import SectionLabels, identify_sections
from test.summarization.fakes import FakeJsonGateway
from test.summarization.test_pipeline import FIXTURE

pytestmark = pytest.mark.req("FR10.7")


def test_source_interval_union_accepts_contiguous_but_rejects_gap_and_other_document():
    doc = parse_document(b"First sentence. Second sentence.", "text/plain", SummaryConfig())
    text = doc.paragraphs[0].text
    def ref(start, end, document_id=doc.document_id):
        return SourceRef(document_id=document_id, paragraph_id=doc.paragraphs[0].paragraph_id,
                         start=start, end=end, quote=text[start:end])
    whole = ref(0, len(text))
    assert valid_ref(whole, doc, [ref(0, 16), ref(16, len(text))])
    assert not valid_ref(whole, doc, [ref(0, 15), ref(16, len(text))])
    assert not valid_ref(whole, doc, [ref(0, 16), ref(16, len(text), "foreign")])


def test_fallback_cannot_erase_rule_decision():
    raw = FIXTURE.read_text(encoding="utf-8").replace("NHẬN ĐỊNH CỦA TÒA ÁN", "Xét nội dung")
    doc = parse_document(raw.encode(), "text/plain", SummaryConfig())
    def fallback(document):
        return SectionLabels(labels=[{"paragraph_id": p.paragraph_id, "section": "COURT_REASONING"}
                                     for p in document.paragraphs])
    result = identify_sections(doc, fallback)
    assert all(p.protected and p.section == "DECISION" for p in result.paragraphs[-3:])


@pytest.mark.req("FR10.2")
@pytest.mark.parametrize("variant", ["missing_reasoning_heading", "nonstandard_decision_heading"])
def test_fallback_recovers_regions_provisionally_labelled_case_content(variant):
    raw = FIXTURE.read_text(encoding="utf-8")
    if variant == "missing_reasoning_heading":
        raw = raw.replace("NHẬN ĐỊNH CỦA TÒA ÁN\n", "")
    else:
        raw = raw.replace("QUYẾT ĐỊNH", "TUYÊN XỬ:")
    calls = []

    def fallback(document):
        calls.append(1)
        labels = []
        for p in document.paragraphs:
            section = "HEADER"
            if p.text.startswith(("NỘI DUNG", "Nguyên đơn")):
                section = "CASE_CONTENT"
            elif p.text.startswith(("NHẬN ĐỊNH", "Hội đồng")):
                section = "COURT_REASONING"
            elif p.text.startswith(("QUYẾT ĐỊNH", "TUYÊN XỬ", "Chấp nhận", "Buộc")):
                section = "DECISION"
            labels.append({"paragraph_id": p.paragraph_id, "section": section})
        return SectionLabels(labels=labels)

    source = parse_document(raw.encode(), "text/plain", SummaryConfig())
    doc = identify_sections(source, fallback)
    assert len(calls) == 1
    assert next(p for p in doc.paragraphs if p.text.startswith("Hội đồng")).section == "COURT_REASONING"
    assert all(p.section == "DECISION" and p.protected for p in doc.paragraphs if p.text.startswith(("Chấp nhận", "Buộc")))
    assert [(p.paragraph_id, p.text) for p in doc.paragraphs] == [(p.paragraph_id, p.text) for p in source.paragraphs]


def test_nonjudgment_rejected_before_fallback_model():
    gateway = FakeJsonGateway()
    with pytest.raises(SummaryError, match="UNSUPPORTED_DOCUMENT_TYPE"):
        SummarizationService(gateway).run(b"Unrelated user document", "text/plain")
    assert gateway.tasks == []


def test_fast_boundary_uses_context_not_long_batch_cap():
    cfg = SummaryConfig(batch_bytes=128)
    doc = parse_document(FIXTURE.read_bytes(), "text/plain", cfg)
    refs = [SourceRef(document_id=doc.document_id, paragraph_id=p.paragraph_id,
                      start=0, end=len(p.text), quote=p.text) for p in doc.paragraphs]
    cost = token_upper_bound(json.dumps([r.model_dump() for r in refs], ensure_ascii=False))
    overhead = cfg.context_tokens - cfg.output_tokens - cfg.safety_tokens - cost
    assert plan_context(doc, cfg, fixed_prompt_bytes=overhead).path == "FAST_PATH"
    assert plan_context(doc, cfg, fixed_prompt_bytes=overhead + 1).path == "LONG_PATH"


def test_twenty_thousand_character_document_does_not_prematurely_exhaust_calls():
    raw = FIXTURE.read_text(encoding="utf-8").replace("NỘI DUNG VỤ ÁN", "NỘI DUNG VỤ ÁN\n" + "Một tình tiết được ghi nhận. " * 750)
    cfg = SummaryConfig()
    doc = identify_sections(parse_document(raw.encode(), "text/plain", cfg))
    caller = ModelCaller(FakeJsonGateway(), cfg, Budget(cfg))
    assert caller.planning_overhead() > 0
    plan = plan_context(doc, cfg, fixed_prompt_bytes=caller.planning_overhead())
    assert plan.path == "LONG_PATH" and plan.estimated_calls <= cfg.max_llm_calls
    for paragraph in doc.paragraphs:
        refs = [r for b in plan.batches for r in b.sources if r.paragraph_id == paragraph.paragraph_id]
        assert "".join(r.quote for r in refs) == paragraph.text
    response = SummarizationService(FakeJsonGateway(), cfg).run(raw.encode(), "text/plain")
    assert response.status == "PASS" and response.provenance["path"] == "LONG_PATH"


@pytest.mark.parametrize("stage", ["repair", "reverify"])
@pytest.mark.parametrize("code", ["LLM_UNAVAILABLE", "LLM_TIMEOUT", "DOCUMENT_LIMIT_EXCEEDED"])
def test_repair_infrastructure_errors_propagate_and_emit_safe_error(stage, code):
    class BrokenGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            task = prompt.rsplit("\nTASK ", 1)[1].split("\nDATA\n", 1)[0]
            if task == stage or (stage == "reverify" and task == "verify" and "repair" in self.tasks):
                raise SummaryError(code)
            return super().generate_json(prompt, schema, before_attempt=before_attempt)
    events = []
    with pytest.raises(SummaryError, match=code):
        SummarizationService(BrokenGateway(defect="number")).run(FIXTURE.read_bytes(), "text/plain", sink=events.append)
    assert events[-1]["error_code"] == code
    assert events[-1]["duration_ms"] >= 0 and events[-1]["status"] == "error"
    assert "Nguyên đơn" not in str(events)


def test_summary_schema_excludes_live_invalid_status_items_combination():
    gateway = FakeJsonGateway()
    response = SummarizationService(gateway).run(FIXTURE.read_bytes(), "text/plain")
    payload = response.summary.model_dump()
    # Same failure shape as the reviewed live response: nonempty UNRESOLVED.
    payload["decision"]["status"] = "UNRESOLVED"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(payload, StructuredSummary.model_json_schema())
    with pytest.raises(ValueError):
        StructuredSummary.model_validate(payload)
    jsonschema.validate({"status": "UNRESOLVED", "items": []}, SummaryField.model_json_schema())
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"status": "PRESENT", "items": []}, SummaryField.model_json_schema())


@pytest.mark.req("FR10.5")
@pytest.mark.parametrize("model", [SummaryField, StructuredSummary])
def test_summary_field_grammar_alternatives_are_self_contained(model):
    schema = model.model_json_schema()
    field = schema if model is SummaryField else schema["$defs"]["SummaryField"]
    assert "properties" not in field and "required" not in field
    assert len(field["anyOf"]) == 2
    for branch in field["anyOf"]:
        assert branch["type"] == "object" and branch["additionalProperties"] is False
        assert set(branch["required"]) == {"status", "items"}
        properties = branch["properties"]
        assert properties["status"]["type"] == "string"
        assert properties["items"]["type"] == "array"
        assert properties["items"]["items"]["$ref"] == "#/$defs/SummaryItem"
        if properties["status"]["enum"] == ["PRESENT"]:
            assert properties["items"]["minItems"] == 1
        else:
            assert set(properties["status"]["enum"]) == {"NOT_STATED", "NOT_APPLICABLE", "UNRESOLVED"}
            assert properties["items"]["maxItems"] == 0
    with pytest.raises(jsonschema.ValidationError):
        # This shape escaped the old Ollama grammar: source_refs is an object.
        jsonschema.validate({"status": "PRESENT", "items": [{"item_id": "I1", "text": "Synthetic",
                            "fact_ids": [], "source_refs": {}}]}, SummaryField.model_json_schema())


def test_config_mismatch_fails_before_model_invocation():
    gateway = FakeJsonGateway()
    gateway.config.num_predict = 256
    with pytest.raises(ValueError, match="SUMMARIZATION_MODEL_CONFIG_MISMATCH"):
        SummarizationService(gateway).run(FIXTURE.read_bytes(), "text/plain")
    assert gateway.tasks == []


def test_profile_repair_policy_is_loaded_and_validated(tmp_path):
    profile = load_profile().model_dump()
    profile["repairable_issue_types"] = []
    import yaml
    path = tmp_path / "profile.yaml"
    path.write_text(yaml.safe_dump(profile), encoding="utf-8")
    assert load_profile(path).repairable_issue_types == []
    profile["repairable_issue_types"] = ["SOURCE_INVALID"]
    path.write_text(yaml.safe_dump(profile), encoding="utf-8")
    with pytest.raises(ValueError):
        load_profile(path)


def test_profile_cache_avoids_yaml_reads_and_does_not_share_mutable_policy(tmp_path, monkeypatch):
    import yaml
    from pathlib import Path

    path = tmp_path / "profile.yaml"
    path.write_text(yaml.safe_dump(load_profile().model_dump()), encoding="utf-8")
    original = Path.read_text
    reads = []

    def read(target, *args, **kwargs):
        if target == path:
            reads.append(1)
        return original(target, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    one = load_profile(path)
    one.repairable_issue_types.clear()
    assert load_profile(path).repairable_issue_types
    assert len(reads) == 1


def test_profile_policy_controls_deterministic_repairs(tmp_path, monkeypatch):
    import yaml
    import summarization.runtime as runtime
    profile = load_profile().model_dump()
    profile["repairable_issue_types"] = []
    path = tmp_path / "profile.yaml"
    path.write_text(yaml.safe_dump(profile), encoding="utf-8")
    monkeypatch.setattr(runtime, "PROFILE_PATH", path)
    gateway = FakeJsonGateway(defect="number")
    response = SummarizationService(gateway).run(FIXTURE.read_bytes(), "text/plain")
    assert response.status == "QA_FAILED" and "repair" not in gateway.tasks
    class NoSupport(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if self.tasks[-1] == "verify":
                result["data"]["supported_item_ids"] = []
            return result
    gateway = NoSupport()
    response = SummarizationService(gateway).run(FIXTURE.read_bytes(), "text/plain")
    assert response.status == "QA_FAILED" and "repair" not in gateway.tasks
    assert not any(i.repairable for i in response.verification_report.issues)


def test_cli_hints_are_actionable_without_echoing_sensitive_inputs():
    from scripts.run_judgment_summarization import CheckFailure, safe_check_hints
    hints = safe_check_hints(CheckFailure(["Source hash mismatch: PRIVATE_PERSON", "Freeze/config/gold approval mismatch"]))
    assert any("HASH_MISMATCH" in h for h in hints) and any("FREEZE_INVALID" in h for h in hints)
    assert "PRIVATE_PERSON" not in str(hints)
    assert "FILE_ACCESS" in safe_check_hints(FileNotFoundError("PRIVATE_PATH"))[0]


def test_explicit_number_dates_roles_and_citations():
    assert numeric_values("5 triệu đồng ngày 1 tháng 2 năm 2020") == numeric_values("5.000.000 đồng ngày 01/02/2020")
    assert numeric_values("6 triệu") != numeric_values("5.000.000")
    assert party_roles("Nguyên đơn Ông A yêu cầu ly hôn.") == {("nguyên đơn", "ông a")}
    assert party_roles("Bị đơn Ông A yêu cầu ly hôn.") != party_roles("Nguyên đơn Ông A yêu cầu ly hôn.")
    assert legal_citations("khoản 2 Điều 81") == {("khoản", "2"), ("điều", "81")}
    assert legal_citations("Điều 82") != legal_citations("Điều 81")


@pytest.mark.parametrize("mutation", ["role", "citation"])
def test_deterministic_qa_blocks_changed_roles_and_added_law_with_existing_number(mutation):
    class ChangedClaim(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if self.tasks[-1] == "generate":
                item = result["data"]["decision"]["items"][-1]
                if mutation == "role":
                    item["text"] = item["text"].replace("nguyên đơn", "bị đơn")
                else:
                    item["text"] += " Theo Điều 81."
            return result
    raw = FIXTURE.read_text(encoding="utf-8").replace(
        "Buộc Ông A cấp dưỡng cho Cháu C 3000000 đồng mỗi tháng.",
        "Buộc nguyên đơn Ông A phải cấp dưỡng cho Cháu C 81 đồng mỗi tháng.")
    response = SummarizationService(ChangedClaim(), SummaryConfig(max_repair_attempts=0)).run(raw.encode(), "text/plain")
    assert response.status == "QA_FAILED" and response.summary is None
    assert any(p.issue_type == "SEMANTIC_ERROR" for p in response.verification_report.issues)


def test_pdf_small_logo_allowed_but_large_raster_region_rejected():
    fitz = pytest.importorskip("fitz")
    for large in (False, True):
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_text((50, 100), "Judgment with a decorative logo")
            pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 10, 10), False)
            page.insert_image(page.rect if large else fitz.Rect(50, 20, 75, 45), pixmap=pix)
            if large:
                with pytest.raises(SummaryError, match="OCR_REQUIRED"):
                    parse_document(pdf.tobytes(), "application/pdf", SummaryConfig())
            else:
                assert parse_document(pdf.tobytes(), "application/pdf", SummaryConfig()).paragraphs


def test_mime_parameters_do_not_change_utf8_acceptance():
    assert parse_document(FIXTURE.read_bytes(), "text/plain; charset=utf-8", SummaryConfig()).paragraphs


def test_claim_with_sources_from_different_batches_gets_full_verification(monkeypatch):
    from schemas.models import ContextBatch, ContextPlan
    from summarization.context_planner import plan_context as real_plan
    import orchestration.summarization_service as module
    def split_plan(doc, cfg, **kwargs):
        sources = real_plan(doc, cfg, **kwargs).batches[0].sources
        return ContextPlan(path="LONG_PATH", source_coverage_status="COMPLETE", estimated_calls=10,
                           batches=[ContextBatch(batch_id="B0000", sources=sources[:-1]),
                                    ContextBatch(batch_id="B0001", sources=sources[-1:])])
    monkeypatch.setattr(module, "plan_context", split_plan)
    class CrossBatchGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if self.tasks[-1] == "generate":
                items = result["data"]["decision"]["items"]
                items[0]["source_refs"].extend(items[1]["source_refs"])
                items[0]["fact_ids"].extend(items[1]["fact_ids"])
                items[0]["text"] += " " + items[1]["text"]
                del items[1]
            return result
    response = SummarizationService(CrossBatchGateway()).run(FIXTURE.read_bytes(), "text/plain")
    assert response.status == "PASS"
    assert response.verification_report.verified_batch_ids == ["B0000", "B0001"]


def test_extract_can_return_one_reference_across_planner_sentence_spans(monkeypatch):
    from schemas.models import ContextBatch, ContextPlan
    import orchestration.summarization_service as module
    def split_sentences(doc, cfg, **kwargs):
        sources = []
        for p in doc.paragraphs:
            split = p.text.find(". ") + 2 if ". " in p.text else len(p.text)
            for start, end in ((0, split), (split, len(p.text))):
                if start < end:
                    sources.append(SourceRef(document_id=doc.document_id, paragraph_id=p.paragraph_id,
                                             start=start, end=end, quote=p.text[start:end]))
        return ContextPlan(path="FAST_PATH", source_coverage_status="COMPLETE", estimated_calls=6,
                           batches=[ContextBatch(batch_id="B0000", sources=sources)])
    monkeypatch.setattr(module, "plan_context", split_sentences)
    class JoiningGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            task, serialized = prompt.rsplit("\nTASK ", 1)[1].split("\nDATA\n", 1)
            data = json.loads(serialized)
            if task in {"extract", "inventory"}:
                refs = data["sources"][-2:]
                joined = {**refs[0], "quote": "".join(r["quote"] for r in refs), "end": refs[-1]["end"]}
                before_attempt()
                self.tasks.append(task)
                result = {"facts": [{"fact_id": "F1", "text": joined["quote"], "source_refs": [joined],
                                     "assertion_type": "COURT_DECISION", "importance": "CRITICAL"}]}
                if task == "inventory":
                    result["complete"] = True
                return {"data": result}
            return super().generate_json(prompt, schema, before_attempt=before_attempt)
    raw = "TÒA ÁN HÔN NHÂN\nNHẬN ĐỊNH CỦA TÒA ÁN\nLy hôn có căn cứ.\nQUYẾT ĐỊNH\nBuộc A cấp dưỡng. Chấp nhận ly hôn."
    assert SummarizationService(JoiningGateway()).run(raw.encode(), "text/plain").status == "PASS"


def test_malformed_reverification_is_not_converted_to_business_failure():
    class BrokenVerifier(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            if "\nTASK verify\n" in prompt and "repair" in self.tasks:
                raise SummaryError("SUMMARY_GENERATION_FAILED")
            return super().generate_json(prompt, schema, before_attempt=before_attempt)
    with pytest.raises(SummaryError, match="SUMMARY_GENERATION_FAILED"):
        SummarizationService(BrokenVerifier(defect="number")).run(FIXTURE.read_bytes(), "text/plain")
