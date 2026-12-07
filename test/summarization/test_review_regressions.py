"""Regressions from PR #72; synthetic sources, no model download or live calls."""
import json

import jsonschema
import pytest

from orchestration.summarization_service import SummarizationService
from schemas.models import FactLedger, JudgmentFact, SourceRef, StructuredSummary, SummaryField, SummaryItem
from summarization.checklist_qa import deterministic_qa, legal_citations, numeric_values, party_roles, valid_ref
from summarization.config import SummaryConfig, load_profile
from summarization.context_planner import plan_context, source_payload, token_upper_bound
from summarization.errors import SummaryError
from summarization.parser import parse_document
from summarization.runtime import Budget, ModelCaller, PROMPT_PATH, PROMPT_VERSION, extract_task_instructions
from summarization.section_identifier import SectionLabels, identify_sections
from test.summarization.fakes import FakeJsonGateway
from test.summarization.test_pipeline import FIXTURE

pytestmark = pytest.mark.req("FR10.7")


@pytest.mark.req("FR10.3")
@pytest.mark.req("FR10.3-AC1")
@pytest.mark.req("FR10.3-AC2")
@pytest.mark.parametrize("line", [
    "Nội dung trình bày về hôn nhân và gia đình.",
    'Lời khai: "hôn nhân", đường dẫn \\ và ký tự tab\tđược giữ nguyên.',
])
def test_long_path_many_short_paragraphs_fit_real_model_envelopes(line):
    lines = FIXTURE.read_text(encoding="utf-8").splitlines()
    position = next(i for i, text in enumerate(lines) if "NỘI DUNG" in text) + 1
    data = "\n".join(lines[:position] + [line] * 160 + lines[position:]).encode()
    cfg = SummaryConfig()
    gateway = FakeJsonGateway()
    caller = ModelCaller(gateway, cfg, Budget(cfg))
    doc = identify_sections(parse_document(data, "text/plain", cfg))
    overhead = caller.planning_overhead()
    plan = plan_context(doc, cfg, fixed_prompt_bytes=overhead)
    assert plan.path == "LONG_PATH"
    sections = {p.paragraph_id: p.section for p in doc.paragraphs}
    for batch in plan.batches:
        payload = source_payload(batch.sources, sections)
        cost = token_upper_bound(json.dumps(payload, ensure_ascii=False))
        assert cost + overhead + cfg.output_tokens + cfg.safety_tokens <= cfg.context_tokens
        caller.call("extract", payload, FactLedger)
    for paragraph in doc.paragraphs:
        refs = [r for b in plan.batches for r in b.sources if r.paragraph_id == paragraph.paragraph_id]
        assert "".join(r.quote for r in refs) == paragraph.text
        assert refs[0].start == 0 and refs[-1].end == len(paragraph.text)
        assert all(a.end == b.start for a, b in zip(refs, refs[1:]))
    response = SummarizationService(FakeJsonGateway(), cfg).run(data, "text/plain")
    assert response.status == "PASS"
    assert response.provenance["path"] == "LONG_PATH"
    assert response.provenance["source_coverage_status"] == "COMPLETE"


@pytest.mark.req("FR10.3")
@pytest.mark.req("FR10.3-AC3")
def test_long_path_splits_for_json_escaping_and_rejects_unfittable_source():
    cfg = SummaryConfig()
    doc = parse_document(('"\\\tế' * 300).encode(), "text/plain", cfg)
    available = 512
    overhead = cfg.context_tokens - cfg.output_tokens - cfg.safety_tokens - available
    plan = plan_context(doc, cfg, fixed_prompt_bytes=overhead)
    assert plan.path == "LONG_PATH" and len(plan.batches) > 1
    sections = {p.paragraph_id: p.section for p in doc.paragraphs}
    refs = [r for b in plan.batches for r in b.sources]
    assert "".join(r.quote for r in refs) == doc.paragraphs[0].text
    assert all(a.end == b.start for a, b in zip(refs, refs[1:]))
    for batch in plan.batches:
        assert token_upper_bound(json.dumps(source_payload(batch.sources, sections), ensure_ascii=False)) <= available
    with pytest.raises(SummaryError, match="DOCUMENT_LIMIT_EXCEEDED"):
        plan_context(doc, cfg, fixed_prompt_bytes=overhead + available - 1)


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


@pytest.mark.req("FR10.3-AC1")
def test_fast_boundary_uses_context_not_long_batch_cap():
    cfg = SummaryConfig(batch_bytes=128)
    doc = parse_document(FIXTURE.read_bytes(), "text/plain", cfg)
    refs = [SourceRef(document_id=doc.document_id, paragraph_id=p.paragraph_id,
                      start=0, end=len(p.text), quote=p.text) for p in doc.paragraphs]
    sections = {p.paragraph_id: p.section for p in doc.paragraphs}
    cost = token_upper_bound(json.dumps(source_payload(refs, sections), ensure_ascii=False))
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


@pytest.mark.req("FR10.5")
def test_generate_payload_includes_sections_and_field_assignments_and_routes_misplaced_facts():
    generate_payloads = []
    generate_schemas = []

    class MisplacingGenerateGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            task, serialized = prompt.rsplit("\nTASK ", 1)[1].split("\nDATA\n", 1)
            data = json.loads(serialized)
            if task in {"extract", "inventory"}:
                before_attempt()
                self.tasks.append(task)
                facts = []
                for i, ref in enumerate(data["sources"]):
                    quote = ref["quote"]
                    if "Nguyên đơn" in quote:
                        facts.append({"fact_id": f"F{i}", "text": quote, "source_refs": [ref],
                                      "assertion_type": "PLAINTIFF_STATEMENT", "importance": "IMPORTANT"})
                    elif "Hội đồng" in quote:
                        facts.append({"fact_id": f"F{i}", "text": quote, "source_refs": [ref],
                                      "assertion_type": "COURT_FINDING", "importance": "IMPORTANT"})
                    elif "Chấp nhận" in quote or "Buộc" in quote:
                        facts.append({"fact_id": f"F{i}", "text": quote, "source_refs": [ref],
                                      "assertion_type": "COURT_DECISION", "importance": "CRITICAL"})
                result = {"facts": facts}
                if task == "inventory":
                    result["complete"] = True
                return {"data": result}
            if task == "generate":
                before_attempt()
                self.tasks.append(task)
                generate_payloads.append(data)
                generate_schemas.append(schema)
                facts = data["ledger"]["facts"]
                items = [{"item_id": f"S{i}", "text": f["text"], "fact_ids": [f["fact_id"]], "source_refs": f["source_refs"]}
                         for i, f in enumerate(facts)]
                return {"data": {
                    "facts": {"status": "PRESENT", "items": items},
                    "legal_issues": {"status": "NOT_STATED", "items": []},
                    "arguments": {"status": "NOT_STATED", "items": []},
                    "court_reasoning": {"status": "NOT_STATED", "items": []},
                    "decision": {"status": "UNRESOLVED", "items": []},
                }}
            return super().generate_json(prompt, schema, before_attempt=before_attempt)

    response = SummarizationService(MisplacingGenerateGateway()).run(FIXTURE.read_bytes(), "text/plain")
    assert len(generate_payloads) == 1
    item_def = generate_schemas[0]["$defs"]["SummaryItem"]
    assert "fact_ids" in item_def["required"]
    assert item_def["properties"]["fact_ids"]["minItems"] == 1
    assert "fact_ids" not in StructuredSummary.model_json_schema()["$defs"]["SummaryItem"].get("required", [])
    payload = generate_payloads[0]
    assert "sections" in payload and "field_assignments" in payload
    assert len(payload["field_assignments"]["arguments"]) == 1
    assert len(payload["field_assignments"]["court_reasoning"]) == 1
    assert len(payload["field_assignments"]["decision"]) == 2
    assert response.status == "PASS"
    assert response.summary is not None
    assert response.summary.facts.status == "NOT_STATED" and response.summary.facts.items == []
    assert len(response.summary.arguments.items) == 1
    assert len(response.summary.court_reasoning.items) == 1
    assert len(response.summary.decision.items) == 2
    assert response.provenance["reassigned_item_count"] == 4
    assert response.provenance["prompt_version"] == "judgment_summary_v3"


@pytest.mark.req("FR10.6")
def test_deterministic_qa_flags_court_decision_fact_outside_decision_field():
    doc = identify_sections(parse_document(FIXTURE.read_bytes(), "text/plain", SummaryConfig()))
    p_reason = next(p for p in doc.paragraphs if p.text.startswith("Hội đồng"))
    p_dec = next(p for p in doc.paragraphs if p.text.startswith("Buộc"))
    ref_reason = SourceRef(document_id=doc.document_id, paragraph_id=p_reason.paragraph_id,
                           start=0, end=len(p_reason.text), quote=p_reason.text)
    ref_dec = SourceRef(document_id=doc.document_id, paragraph_id=p_dec.paragraph_id,
                        start=0, end=len(p_dec.text), quote=p_dec.text)
    ledger = FactLedger(facts=[
        JudgmentFact(fact_id="F_REASON", text=p_reason.text, assertion_type="COURT_FINDING",
                     importance="IMPORTANT", source_refs=[ref_reason]),
        JudgmentFact(fact_id="F_DEC", text=p_dec.text, assertion_type="COURT_DECISION",
                     importance="CRITICAL", source_refs=[ref_dec]),
    ])
    summary = StructuredSummary(
        facts=SummaryField(status="PRESENT", items=[
            SummaryItem(item_id="S_BAD", text=p_dec.text, fact_ids=["F_DEC"], source_refs=[ref_dec]),
        ]),
        legal_issues=SummaryField(status="NOT_STATED", items=[]),
        arguments=SummaryField(status="NOT_STATED", items=[]),
        court_reasoning=SummaryField(status="PRESENT", items=[
            SummaryItem(item_id="S_OK", text=p_reason.text, fact_ids=["F_REASON"], source_refs=[ref_reason]),
        ]),
        decision=SummaryField(status="PRESENT", items=[
            SummaryItem(item_id="S_DEC", text=p_dec.text, fact_ids=["F_DEC"], source_refs=[ref_dec]),
        ]),
    )
    issues = deterministic_qa(summary, ledger, doc)
    misplaced = [i for i in issues if i.target_id == "S_BAD" and i.issue_type == "SEMANTIC_ERROR"]
    assert len(misplaced) == 1
    assert misplaced[0].severity == "MAJOR" and misplaced[0].repairable is True


@pytest.mark.req("FR10.6")
def test_field_routing_never_hides_missing_or_invalid_decision_items():
    class OmittingGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if self.tasks[-1] == "generate":
                result["data"]["decision"] = {"status": "UNRESOLVED", "items": []}
            return result

    omitted = SummarizationService(OmittingGateway()).run(FIXTURE.read_bytes(), "text/plain")
    assert omitted.status == "QA_FAILED" and omitted.summary is None
    assert any(i.issue_type == "DECISION_MISSING" and i.severity == "CRITICAL"
               for i in omitted.verification_report.issues)

    class WrongFactInDecisionGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            task, serialized = prompt.rsplit("\nTASK ", 1)[1].split("\nDATA\n", 1)
            data = json.loads(serialized)
            if task == "extract":
                before_attempt()
                self.tasks.append(task)
                ref_reason = next(r for r in data["sources"] if "Hội đồng" in r["quote"])
                ref_dec = next(r for r in data["sources"] if "Buộc" in r["quote"])
                return {"data": {"facts": [
                    {"fact_id": "F0", "text": ref_reason["quote"], "source_refs": [ref_reason],
                     "assertion_type": "COURT_FINDING", "importance": "IMPORTANT"},
                    {"fact_id": "F1", "text": ref_dec["quote"], "source_refs": [ref_dec],
                     "assertion_type": "COURT_DECISION", "importance": "CRITICAL"},
                ]}}
            if task == "generate":
                before_attempt()
                self.tasks.append(task)
                ledger_facts = data["ledger"]["facts"]
                bad_fact = next(f for f in ledger_facts if f["assertion_type"] == "COURT_FINDING")
                dec_fact = next(f for f in ledger_facts if f["assertion_type"] == "COURT_DECISION")
                return {"data": {
                    "facts": {"status": "NOT_STATED", "items": []},
                    "legal_issues": {"status": "NOT_STATED", "items": []},
                    "arguments": {"status": "NOT_STATED", "items": []},
                    "court_reasoning": {"status": "NOT_STATED", "items": []},
                    "decision": {"status": "PRESENT", "items": [
                        {"item_id": "S_WRONG", "text": bad_fact["text"],
                         "fact_ids": [bad_fact["fact_id"]], "source_refs": dec_fact["source_refs"]},
                    ]},
                }}
            return super().generate_json(prompt, schema, before_attempt=before_attempt)

    invalid_dec = SummarizationService(WrongFactInDecisionGateway()).run(FIXTURE.read_bytes(), "text/plain")
    assert invalid_dec.status == "QA_FAILED" and invalid_dec.summary is None
    assert any(i.target_id == "S_WRONG" and i.issue_type == "FACT_INVALID" and i.severity == "CRITICAL"
               for i in invalid_dec.verification_report.issues)


@pytest.mark.req("FR10.6")
def test_contradictory_verifier_verdict_is_fail_closed_and_traced():
    class ContradictoryVerifierGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if self.tasks[-1] == "verify" and result["data"]["supported_item_ids"]:
                target = result["data"]["supported_item_ids"][0]
                result["data"]["issues"].append({
                    "issue_type": "CLAIM_UNSUPPORTED",
                    "severity": "MAJOR",
                    "target_id": target,
                    "repairable": True,
                })
            return result

    response = SummarizationService(
        ContradictoryVerifierGateway(),
        SummaryConfig(max_repair_attempts=0),
    ).run(FIXTURE.read_bytes(), "text/plain")
    assert response.status == "QA_FAILED" and response.summary is None
    assert response.provenance["contradictory_verdict_count"] >= 1
    unsupported_targets = [i.target_id for i in response.verification_report.issues if i.issue_type == "CLAIM_UNSUPPORTED"]
    assert len(unsupported_targets) == len(set(unsupported_targets))


def test_summarization_prompt_bumped_to_v3_while_v1_and_v2_archived():
    assert PROMPT_VERSION == "judgment_summary_v3"
    assert PROMPT_PATH.name == "judgment_summary_v3.md"
    assert PROMPT_PATH.is_file()
    assert (PROMPT_PATH.parent / "judgment_summary_v1.md").is_file()
    assert (PROMPT_PATH.parent / "judgment_summary_v2.md").is_file()


@pytest.mark.req("FR10.6")
def test_field_routing_deduplicates_exact_cross_field_echo_but_preserves_real_id_duplicates():
    class EchoingGenerateGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            task, serialized = prompt.rsplit("\nTASK ", 1)[1].split("\nDATA\n", 1)
            data = json.loads(serialized)
            if task in {"extract", "inventory"}:
                before_attempt()
                self.tasks.append(task)
                facts = []
                for i, ref in enumerate(data["sources"]):
                    quote = ref["quote"]
                    if "Nguyên đơn" in quote:
                        facts.append({"fact_id": f"F{i}", "text": quote, "source_refs": [ref],
                                      "assertion_type": "PLAINTIFF_STATEMENT", "importance": "CRITICAL"})
                    elif "Hội đồng" in quote:
                        facts.append({"fact_id": f"F{i}", "text": quote, "source_refs": [ref],
                                      "assertion_type": "COURT_FINDING", "importance": "CRITICAL"})
                    elif "Chấp nhận" in quote or "Buộc" in quote:
                        facts.append({"fact_id": f"F{i}", "text": quote, "source_refs": [ref],
                                      "assertion_type": "COURT_DECISION", "importance": "CRITICAL"})
                result = {"facts": facts}
                if task == "inventory":
                    result["complete"] = True
                return {"data": result}
            if task == "generate":
                before_attempt()
                self.tasks.append(task)
                facts = data["ledger"]["facts"]
                items = [{"item_id": f["fact_id"], "text": f["text"], "fact_ids": [f["fact_id"]], "source_refs": f["source_refs"]}
                         for f in facts]
                return {"data": {
                    "facts": {"status": "PRESENT", "items": items},
                    "legal_issues": {"status": "NOT_STATED", "items": []},
                    "arguments": {"status": "PRESENT", "items": [items[0]]},
                    "court_reasoning": {"status": "PRESENT", "items": [items[1]]},
                    "decision": {"status": "PRESENT", "items": items[2:]},
                }}
            return super().generate_json(prompt, schema, before_attempt=before_attempt)

    echo_resp = SummarizationService(EchoingGenerateGateway()).run(FIXTURE.read_bytes(), "text/plain")
    assert echo_resp.status == "PASS" and echo_resp.summary is not None
    assert echo_resp.summary.facts.status == "NOT_STATED" and echo_resp.summary.facts.items == []
    assert len(echo_resp.summary.arguments.items) == 1
    assert len(echo_resp.summary.court_reasoning.items) == 1
    assert len(echo_resp.summary.decision.items) == 2
    assert echo_resp.provenance["reassigned_item_count"] == 4

    class RealDupIdGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if self.tasks[-1] == "generate":
                dec_items = result["data"]["decision"]["items"]
                dec_items[0]["item_id"] = "S_DUP"
                dec_items[1]["item_id"] = "S_DUP"
            return result

    dup_resp = SummarizationService(RealDupIdGateway(), SummaryConfig(max_repair_attempts=0)).run(
        FIXTURE.read_bytes(), "text/plain"
    )
    assert dup_resp.status == "QA_FAILED" and dup_resp.summary is None
    assert any(i.issue_type == "ID_DUPLICATE" for i in dup_resp.verification_report.issues)


def test_extract_task_instructions_isolates_active_task_and_keeps_preamble():
    bundle = PROMPT_PATH.read_text(encoding="utf-8")
    inv_prompt = extract_task_instructions(bundle, "inventory")
    assert "Chỉ dùng dữ liệu nguồn được cung cấp." in inv_prompt
    assert "inventory:" in inv_prompt
    assert "generate:" not in inv_prompt and "repair:" not in inv_prompt
    assert extract_task_instructions(bundle, "unknown_task") == bundle


@pytest.mark.req("FR10.6")
def test_repair_schema_requires_nonempty_fact_ids_in_ledger_mode():
    from schemas.models import SummaryPatch

    repair_schemas = []

    class CapturingRepairGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            if "\nTASK repair\n" in prompt:
                repair_schemas.append(schema)
            return super().generate_json(prompt, schema, before_attempt=before_attempt)

    response = SummarizationService(CapturingRepairGateway(defect="number")).run(FIXTURE.read_bytes(), "text/plain")
    assert response.status == "PASS"
    assert len(repair_schemas) == 1
    item_def = repair_schemas[0]["$defs"]["SummaryItem"]
    assert "fact_ids" in item_def["required"]
    assert item_def["properties"]["fact_ids"]["minItems"] == 1
    assert "fact_ids" not in SummaryPatch.model_json_schema()["$defs"]["SummaryItem"].get("required", [])


@pytest.mark.req("FR10.6")
def test_long_path_verify_ignores_out_of_batch_claim_unsupported(monkeypatch):
    from schemas.models import ContextBatch, ContextPlan
    from summarization.context_planner import plan_context as real_plan
    import orchestration.summarization_service as module

    def split_plan(doc, cfg, **kwargs):
        sources = real_plan(doc, cfg, **kwargs).batches[0].sources
        return ContextPlan(
            path="LONG_PATH",
            source_coverage_status="COMPLETE",
            estimated_calls=10,
            batches=[
                ContextBatch(batch_id="B0000", sources=sources[:-1]),
                ContextBatch(batch_id="B0001", sources=sources[-1:]),
            ],
        )

    monkeypatch.setattr(module, "plan_context", split_plan)

    class CrossBatchUnsupportedNoiseGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if self.tasks[-1] == "verify":
                data = json.loads(prompt.rsplit("\nTASK verify\nDATA\n", 1)[1])
                all_ids = [i["item_id"] for f in data["summary"].values() for i in f["items"]]
                out_of_batch_ids = [iid for iid in all_ids if iid not in data["support_candidate_ids"]]
                if out_of_batch_ids:
                    result["data"]["issues"].append({
                        "issue_type": "CLAIM_UNSUPPORTED",
                        "severity": "MAJOR",
                        "target_id": out_of_batch_ids[0],
                        "repairable": True,
                    })
            return result

    response = SummarizationService(CrossBatchUnsupportedNoiseGateway()).run(FIXTURE.read_bytes(), "text/plain")
    assert response.status == "PASS"
    assert response.summary is not None
    assert not any(i.issue_type == "CLAIM_UNSUPPORTED" for i in response.verification_report.issues)


def test_section_identifier_recognizes_old_tone_toaa_heading_without_fallback():
    raw = (
        "TÒA ÁN NHÂN DÂN HUYỆN X\n"
        "Tranh chấp ly hôn.\n"
        "NHẬN ĐỊNH CỦA TOÀ ÁN:\n"
        "Hội đồng xét thấy có căn cứ.\n"
        "QUYẾT ĐỊNH:\n"
        "Chấp nhận yêu cầu ly hôn."
    )
    called = False

    def unexpected_fallback(_doc):
        nonlocal called
        called = True
        raise AssertionError("fallback should not be called")

    doc = identify_sections(parse_document(raw.encode(), "text/plain", SummaryConfig()), unexpected_fallback)
    assert not called
    assert any(p.section == "COURT_REASONING" and p.text == "NHẬN ĐỊNH CỦA TOÀ ÁN:" for p in doc.paragraphs)


@pytest.mark.req("FR10.6")
def test_field_routing_preserves_same_field_identical_duplicates_when_moved():
    from schemas.models import SummaryField
    from summarization.field_routing import route_summary_items_by_ledger

    doc = identify_sections(parse_document(FIXTURE.read_bytes(), "text/plain", SummaryConfig()))
    p_plaintiff = next(p for p in doc.paragraphs if "Nguyên đơn" in p.text)
    ref = SourceRef(
        document_id=doc.document_id,
        paragraph_id=p_plaintiff.paragraph_id,
        start=0,
        end=len(p_plaintiff.text),
        quote=p_plaintiff.text,
    )
    ledger = FactLedger(facts=[
        JudgmentFact(
            fact_id="F_PL",
            text=p_plaintiff.text,
            assertion_type="PLAINTIFF_STATEMENT",
            importance="IMPORTANT",
            source_refs=[ref],
        )
    ])
    dup = SummaryItem(item_id="S_SAME", text=p_plaintiff.text, fact_ids=["F_PL"], source_refs=[ref])
    summary = StructuredSummary(
        facts=SummaryField(status="PRESENT", items=[dup, dup.model_copy(deep=True)]),
        legal_issues=SummaryField(status="NOT_STATED", items=[]),
        arguments=SummaryField(status="NOT_STATED", items=[]),
        court_reasoning=SummaryField(status="NOT_STATED", items=[]),
        decision=SummaryField(status="NOT_STATED", items=[]),
    )
    routed, count = route_summary_items_by_ledger(summary, ledger, doc)
    assert count == 2
    assert len(routed.arguments.items) == 2
    assert any(i.issue_type == "ID_DUPLICATE" for i in deterministic_qa(routed, ledger, doc))


@pytest.mark.req("FR10.6")
def test_deterministic_qa_rejects_summary_ref_cutting_an_amount():
    doc = identify_sections(parse_document(FIXTURE.read_bytes(), "text/plain", SummaryConfig()))
    p_dec = next(p for p in doc.paragraphs if p.text.startswith("Buộc"))
    full = SourceRef(document_id=doc.document_id, paragraph_id=p_dec.paragraph_id,
                     start=0, end=len(p_dec.text), quote=p_dec.text)
    cut_end = p_dec.text.index("3000000") + len("300000")  # 3000000 -> 300000
    cut = SourceRef(document_id=doc.document_id, paragraph_id=p_dec.paragraph_id,
                    start=0, end=cut_end, quote=p_dec.text[:cut_end])
    ledger = FactLedger(facts=[JudgmentFact(fact_id="F_DEC", text=p_dec.text, assertion_type="COURT_DECISION",
                                            importance="CRITICAL", source_refs=[full])])
    summary = StructuredSummary(
        facts=SummaryField(status="NOT_STATED", items=[]),
        legal_issues=SummaryField(status="NOT_STATED", items=[]),
        arguments=SummaryField(status="NOT_STATED", items=[]),
        court_reasoning=SummaryField(status="NOT_STATED", items=[]),
        decision=SummaryField(status="PRESENT", items=[
            SummaryItem(item_id="S_DEC", text="Buộc Ông A cấp dưỡng cho Cháu C 300000 đồng.",
                        fact_ids=["F_DEC"], source_refs=[cut]),
        ]),
    )
    issues = deterministic_qa(summary, ledger, doc)
    assert any(i.issue_type == "SOURCE_INVALID" and i.target_id == "S_DEC" for i in issues)


def test_long_path_batch_retry_recovers_on_second_attempt_and_fails_closed_if_exhausted():
    from summarization.errors import SummaryError

    raw = (
        FIXTURE.read_text(encoding="utf-8")
        .replace("NỘI DUNG VỤ ÁN", "NỘI DUNG VỤ ÁN\n" + "Một tình tiết được ghi nhận. " * 750)
        .encode("utf-8")
    )

    class RecoveringLongPathGateway(FakeJsonGateway):
        def __init__(self):
            super().__init__()
            self.extract_calls = 0
            self.saw_retry_reminder = False

        def generate_json(self, prompt, schema, *, before_attempt):
            task, serialized = prompt.rsplit("\nTASK ", 1)[1].split("\nDATA\n", 1)
            payload = json.loads(serialized)
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if task == "extract":
                self.extract_calls += 1
                if self.extract_calls == 2:
                    result["data"]["facts"][0]["source_refs"][0]["quote"] = "Nội dung bịa đặt để kích hoạt retry"
                elif self.extract_calls == 3:
                    self.saw_retry_reminder = "retry_reminder" in payload
            return result

    gw = RecoveringLongPathGateway()
    response = SummarizationService(gw, SummaryConfig()).run(raw, "text/plain")
    assert response.status == "PASS"
    assert response.provenance["path"] == "LONG_PATH"
    assert response.provenance["batch_retry_count"] == 1
    assert gw.saw_retry_reminder is True

    class AlwaysBadSecondBatchGateway(FakeJsonGateway):
        def generate_json(self, prompt, schema, *, before_attempt):
            task, serialized = prompt.rsplit("\nTASK ", 1)[1].split("\nDATA\n", 1)
            payload = json.loads(serialized)
            result = super().generate_json(prompt, schema, before_attempt=before_attempt)
            if task == "extract" and len(payload["sources"]) > 2:
                result["data"]["facts"][0]["source_refs"][0]["quote"] = "Luôn sai ở cả 2 lần"
            return result

    with pytest.raises(SummaryError, match="SUMMARY_GENERATION_FAILED"):
        SummarizationService(AlwaysBadSecondBatchGateway(), SummaryConfig()).run(raw, "text/plain")
