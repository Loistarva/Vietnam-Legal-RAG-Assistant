# Contract Change Log (`schemas/`, `model_gateway/`, `api/`)

Tài liệu theo dõi lịch sử thay đổi canonical Pydantic models, JSON Schema (`schemas/generated/`), Error Contract và Model Gateway provenance theo SRS mục 5.3.4b & 5.6.

---

## 1. Lịch sử phiên bản Contract Schema

| Phiên bản | Phạm vi | Trạng thái | Tóm tắt thay đổi | Tương thích ngược |
| --- | --- | --- | --- | --- |
| `week10_v1.0` | Q&A Baseline | Đã hợp nhất | 10 canonical models trong `schemas/models.py` (`AskRequest`, `AskResponse`, `RouteDecision`, `CandidateChunk`, `RetrievalBundle`, `EvidenceItem`, `ContextPayload`, `LLMResponse`, `GroundingResult`, `LogEvent`) | Nền |
| `week10_v1.1` | Q&A Sprint 11 (PR #56 + PR #63) | Đã hợp nhất (`origin/testing`) | Thêm `ErrorCode.LLM_UNAVAILABLE` (503), `EventStage.confidence`, `EvidenceItem.point_ref`, `RetrievalBundle.metadata_filters`/`latency_breakdown`, `RAGOutputRecord.route`, `StructuredRAGOutput.missing_facts`, `LLMResponse.missing_facts`, `RouteDecision.action: RouteAction` | Có (`SchemaVersionType` giữ cả `week10_v1.0` và `week10_v1.1`) |
| `week12_v1.0` | Legal Judgment Summarization (PR #72) | Đang kiểm nhận merge vào `testing` | Bổ sung 5 schema tóm tắt bản án, invariant `SummaryField`, `ErrorCode.UPLOAD_TIMEOUT` (408), `SummaryApiError.retryable`, mở rộng `EventStage` (`summarization_*`), provenance `generate_json()` và manifest `task_type=legal_judgment_summarization` | Có (`SCHEMA_VERSION` của Q&A giữ nguyên `week10_v1.1`; endpoint `/api/v1/ask` không đổi) |

---

## 2. Chi tiết `week12_v1.0` — Legal Judgment Summarization (`FR10.1`–`FR10.8`, `NFR10.1`–`NFR10.4`)

### 2.1. Canonical Models & JSON Schemas (`schemas/generated/`)

5 JSON Schema mới được sinh từ `SUMMARY_SCHEMA_MODELS` qua `python -m schemas.models`:
- `schemas/generated/summarization_response.schema.json` (`SummarizationResponse`)
- `schemas/generated/structured_summary.schema.json` (`StructuredSummary`)
- `schemas/generated/fact_ledger.schema.json` (`FactLedger`)
- `schemas/generated/verification_report.schema.json` (`VerificationReport`)
- `schemas/generated/summary_patch.schema.json` (`SummaryPatch`)

Các models hỗ trợ nội bộ cùng strict contract (`SummaryBase` giữ nguyên khoảng trắng cho offset `[start, end)` Unicode code point): `SourceRef`, `JudgmentParagraph`, `ParsedDocument`, `ContextBatch`, `ContextPlan`, `JudgmentFact`, `SummaryItem`, `SummaryField`, `SummaryGeneration`, `InventoryResult`, `VerificationIssue`, `SemanticVerdict`, `GateDecision`, `ItemReplacement`, `SummarySource`.

### 2.2. Ràng buộc `SummaryField` (Pydantic & JSON Schema Grammar)

Cả validator Python (`SummaryField.consistent`) lẫn `model_config["json_schema_extra"]` (`anyOf` trong JSON Schema gửi Ollama `format`) đều khóa:
- Khi `status == "PRESENT"`: bắt buộc `len(items) >= 1` (`minItems: 1`).
- Khi `status in {"NOT_STATED", "NOT_APPLICABLE", "UNRESOLVED"}`: bắt buộc `items == []` (`maxItems: 0`).

### 2.3. Error Contract `POST /api/v1/summarize` (SRS mục 5.3.4b) & `EventStage`

- **Business Outcomes (`HTTP 200 OK`, `SummarizationResponse`):**
  - `PASS`, `PASS_WITH_WARNINGS`: trả `StructuredSummary`, `VerificationReport`, `error_code = null`.
  - `QA_FAILED`: trả `summary = null`, `error_code = "SUMMARY_QA_FAILED"`.
- **Pipeline / Upload Errors (`SummaryApiError` kế thừa `ApiError` + `retryable: bool`):**
  - `UPLOAD_TIMEOUT` (`408`, `retryable = true`)
  - `FILE_TOO_LARGE` (`413`, `retryable = false`)
  - `UNSUPPORTED_FILE_TYPE` (`415`, `retryable = false`)
  - `INVALID_REQUEST`, `EMPTY_DOCUMENT`, `DOCUMENT_PARSE_FAILED`, `OCR_REQUIRED`, `UNSUPPORTED_DOCUMENT_TYPE`, `DECISION_NOT_FOUND`, `DOCUMENT_LIMIT_EXCEEDED` (`422`, `retryable = false`)
  - `SUMMARY_GENERATION_FAILED` (`502`, `retryable = false`)
  - `LLM_UNAVAILABLE` (`503`, `retryable = true`)
  - `LLM_TIMEOUT` (`504`, `retryable = true`)
  - `AUTH_REQUIRED` (`401`), `INTERNAL_ERROR` (`500`): dùng `ApiError` chung.
- **`EventStage` mở rộng:** bổ sung `summarization_parse`, `summarization_section`, `summarization_plan`, `summarization_generate`, `summarization_verify`, `summarization_repair`, `summarization_gate`, `summarization_response`.

### 2.4. Gateway `generate_json()` Provenance & Official Run Manifest (`JS-D3-2`, `JS-D3-4`)

- `QwenGateway.generate_json()` trả về đầy đủ: `data`, `input_tokens`, `output_tokens`, `model`, `model_digest`, `ollama_version`, `num_ctx`, `num_predict`, `done_reason`, `truncated`, `attempts`, `retry_attempts`, `duration_ms` và breakdown thời gian Ollama (`load_duration_ms`, `prompt_eval_duration_ms`, `eval_duration_ms`, `total_duration_ms`, `ttft_model_ms`).
- `summarization/runtime.py::ModelCaller.call()` ghi đủ `logical_call_id`, `schema_sha256`, `model`, `model_digest`, `done_reason`, `truncated`, `retry_attempts`, `gateway_duration_ms`, token/latency vào `budget.calls`.
- `model_gateway/run_metadata.py::validate_run_manifest` phân nhánh `task_type == "legal_judgment_summarization"` sang `summarization/manifest.py::validate_summary_manifest(..., official=True)`: kiểm chặt `base_model_config` lẫn `effective` config qua `validate_runtime_config(..., official=official)`, chặn `bool`/`NaN` trên `temperature`/`max_retries`/`max_repair_attempts`, ép `cache_enabled == False`, `fallback_locked == True`, `allow_model_fallback == False`, `working_tree_clean == True`, `mock == False` và đủ các hash/checksum SHA-256.

---

## 3. Ghi chú tích hợp với nhánh Dev 3 Sprint 12 (`feature/sprint12-dev3-config-and-fixtures`)

- Nếu nhánh `feature/sprint12-dev3-config-and-fixtures` (chứa `configs/missing_facts_taxonomy.yaml`, `LLMResponse.dropped_missing_facts_count`, `CLARIFICATION_HEADER`, fixtures Sprint 12) được merge trước/sau PR #72, chỉ cần giữ cả `LLMResponse.dropped_missing_facts_count` và nhóm `Summary*` models trong `schemas/models.py`, tái sinh JSON Schema qua `python -m schemas.models` và giữ cả `filter_missing_facts` (trong `generate()`) lẫn `generate_json()` trong `model_gateway/llm_gateway.py`.
