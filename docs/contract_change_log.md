# Contract Change Log — Q&A, Sprint 12 fixtures và Legal Judgment Summarization

Tài liệu theo dõi thay đổi canonical contracts hỏi đáp (`week10_v1.0` -> `week10_v1.1` -> `week14_v1.0`), cấu hình danh mục đóng `missing_facts`, khóa hash prompt, bộ fixture bàn giao theo SRS mục 5.6 (`S12-D3.1`, `S12-D3.2` và Giai đoạn 3 SRS 2.3.0) và contract Summarization `week12_v1.0`. Kiểm nhận kỹ thuật không thay phê duyệt phạm vi SRS hoặc nghiệm thu chất lượng model.

---

## 1. Lịch sử phiên bản Contract Schema (`schemas/models.py`)

| Phiên bản | Nguồn / PR | Trạng thái trên `testing` | Nội dung thay đổi | Tương thích ngược |
| --- | --- | --- | --- | --- |
| `week10_v1.0` | Sprint 10 Baseline | Đã hợp nhất | 10 Pydantic models gốc (`AskRequest`, `AskResponse`, `RouteDecision`, `CandidateChunk`, `RetrievalBundle`, `EvidenceItem`, `ContextPayload`, `LLMResponse`, `GroundingResult`, `LogEvent`) | Nền |
| `week10_v1.1` | PR #56 + PR #63 (D-11 A, SRS 5.6) | Đã hợp nhất (`origin/testing`) | 1) `ErrorCode` thêm `LLM_UNAVAILABLE` (HTTP 503).<br>2) `EventStage` thêm `confidence`.<br>3) `EvidenceItem.point_ref` (optional) + `source_map` giữ tương thích ngược nếu thiếu `point_ref`.<br>4) `RetrievalBundle.metadata_filters` (`MetadataFilters \| None`) và `RetrievalBundle.latency_breakdown` (`RetrievalLatencyBreakdown \| None`).<br>5) `RAGOutputRecord.route: RouteType \| None = None`.<br>6) `StructuredRAGOutput.missing_facts` và `LLMResponse.missing_facts: list[str] = []`.<br>7) `RouteDecision.action: RouteAction \| None = None`. | Có (`SchemaVersionType` chấp nhận cả `week10_v1.0` và `week10_v1.1`; các trường mới đều optional) |
| `week12_v1.0` | Legal Judgment Summarization (PR #72) | Tech Lead đã duyệt (04/12/2026); đã hợp nhất (`testing`, PR #72, sau GĐ3 PR #80–#83) | Bổ sung 5 schema tóm tắt bản án, invariant `SummaryField`, `ErrorCode.UPLOAD_TIMEOUT` (408), `SummaryApiError.retryable`, mở rộng `EventStage` (`summarization_*`), provenance `generate_json()` và manifest `task_type=legal_judgment_summarization` | Có (schema tóm tắt mang `schema_version = "week12_v1.0"` riêng, không đổi `SCHEMA_VERSION` của hỏi đáp; endpoint `/api/v1/ask` không đổi) |
| `week14_v1.0` | PR #80 (GD3 Wave 0, SRS 2.3.0 mục 5.6) | Đã hợp nhất (`testing`, PR #80) | 1) Nâng `SCHEMA_VERSION = "week14_v1.0"` (`SchemaVersionType` chấp nhận `week10_v1.0`, `week10_v1.1`, `week14_v1.0`).<br>2) `EventStage` thêm `session`, `cache`.<br>3) `ErrorCode` thêm `RATE_LIMITED` (HTTP 429), `SESSION_NOT_FOUND` (HTTP 404), `CLARIFICATION_LIMIT` (HTTP 200 `ABSTAIN`).<br>4) `AskResponse.session_id: str \| None = None` và `AskTimings.cache_lookup_ms: float \| None = None`.<br>5) `MetadataFilters` bổ sung bộ lọc danh sách `document_ids`, `article_ids`, `clause_ids` (1–30 phần tử duy nhất, loại trừ lẫn nhau với trường đơn tương ứng); JSON Schema xuất cùng ràng buộc (`minItems`, `maxItems`, `uniqueItems`, phần tử và trường đơn không rỗng `pattern: \S`, `allOf`/`not` cho cặp trường đơn/danh sách).<br>6) Thêm 8 model API phiên (`SessionLookupRequest`, `SessionSummary`, `SessionLookupResponse`, `SessionTurnsRequest`, `SessionTurn`, `SessionTurnsResponse`, `SessionDeleteRequest`) và `SessionTurnVersions`; `SessionTurn.versions` bắt buộc (5 khóa `str \| None`, đọc từ `versions_json`); JSON Schema/OpenAPI xuất mẫu mã phiên `^s_[A-Za-z0-9_-]{32}$` cho mọi `session_id` và `session_ids` (1–50 phần tử, không trùng); `title`, `query_id`, `question` không rỗng (`pattern: \S`); `created_at`, `last_turn_at`, `asked_at` theo mẫu `YYYY-MM-DDTHH:MM:SS[.ffffff][Z\|±HH:MM]`, mỗi thành phần trong khoảng hợp lệ (tháng 01–12, ngày 01–31, giờ 00–23, phút/giây 00–59); validator kiểm cùng mẫu và thêm kiểm tra ngày có thật trên lịch.<br>8) JSON Schema của `AskResponse` xuất `session_id` không rỗng và quy tắc `if`/`then` cho `ABSTAIN` + `CLARIFICATION_LIMIT` (bắt buộc `grounding_status = NOT_RUN` và `abstention_message` không rỗng), và chặn `CLARIFICATION_LIMIT` khi `status = ERROR` (mã này chỉ đi với `ABSTAIN`); các quy tắc status cũ của `week10` vẫn chỉ nằm trong validator.<br>7) Đồng bộ toàn bộ `schemas/generated/*.schema.json` và `api/openapi.json`. | Có (`SchemaVersionType` giữ `week10_v1.0` và `week10_v1.1`; mọi trường bổ sung trên model cũ đều optional) |

Ghi chú về `RouteDecision.router_route` (SRS mục 5.6 & 9): hiện giữ `str | None = None` trên `testing` (chưa thu hẹp thành `Literal` để giữ tương thích); toàn bộ thay đổi trên đã đồng bộ vào `schemas/generated/*.schema.json` và `api/openapi.json`.

Ghi chú đồng bộ với `week12_v1.0` (PR #72 — Tóm tắt bản án): nhánh `feature/Legal-Judgment-Summarization` (PR #72) bổ sung nhóm schema riêng cho phân hệ tóm tắt bản án (`SummarizationResponse`, `schema_version = "week12_v1.0"`). `week14_v1.0` mở rộng hợp đồng hỏi đáp từ nền `week10_v1.1` độc lập với nhóm model tóm tắt bản án. PR #72 hợp nhất vào `testing` sau GĐ3 (PR #80–#83); `schemas/models.py` và `schemas/generated/` giữ cả hai nhóm schema (`week14_v1.0` cho hỏi đáp qua `SCHEMA_VERSION`, `week12_v1.0` cho tóm tắt bản án), `ErrorCode` và `EventStage` là hợp của hai nhóm giá trị.

---

## 2. Cấu hình danh mục `missing_facts` (`configs/missing_facts_taxonomy.yaml`)

| Thuộc tính | Giá trị |
| --- | --- |
| Đường dẫn | `configs/missing_facts_taxonomy.yaml` |
| `taxonomy_version` | `missing_facts_v1.0` |
| SHA-256 (LF normalized) | `4bd94364cf1f6d5e7b7e0a36143d7286583f184eeb2c9487d6f66ee9832bebf8` |
| Số nhóm hợp lệ | 10 nhóm đóng (`ngay_su_kien`, `tinh_trang_dang_ky_ket_hon`, `tuoi_cac_ben`, `quan_he_giua_cac_ben`, `tinh_trang_hon_nhan`, `nguon_goc_thoi_diem_tai_san`, `thoa_thuan_che_do_tai_san`, `dieu_kien_nuoi_con`, `yeu_to_nuoc_ngoai`, `giay_to_xac_nhan_chuyen_mon`) |
| Yêu cầu SRS áp dụng | `FR3.4`, `FR3.6`, `FR4.4`, `NFR4.3`, `NFR5.1` (`D-11` phương án A) |

### Quy ước Active Clarification & Fail-fast

- `generation/prompt_builder.py` nạp cấu hình từ `configs/missing_facts_taxonomy.yaml` qua `load_missing_facts_config()`; nếu thiếu file, lỗi UTF-8/YAML hoặc thiếu một trong các khóa bắt buộc (`taxonomy_version`, `categories`, `generic_clarification_message`, `description`, `clarification_template`), hệ thống ném `MissingFactsConfigError` (`ValueError`, `NFR5.1`) và dừng ngay, không fallback âm thầm.
- Helper `filter_missing_facts()` lọc danh sách `missing_facts` thô từ model: giữ nguyên thứ tự, khử trùng lặp các mã thuộc danh mục đóng, loại bỏ giá trị ngoài danh mục (`FR3.4-AC4`).
- Helper `build_clarification_message()` dựng câu hỏi làm rõ từ `clarification_template` cố định trong YAML; nếu danh sách sau lọc rỗng, trả về `generic_clarification_message` (`FR3.6`).
- Nội dung prompt `v1.2_zero_shot`, `v1.2_controlled_rag` và `v1.3_controlled_rag` không thay đổi từng byte sau khi chuyển danh mục sang YAML.

---

## 3. Bộ fixture bàn giao Sprint 12 (`test/fixtures/sprint12/`)

| Tệp fixture | Model / Schema | `status` / `grounding_status` / `error_code` | Đối tượng nhận bàn giao |
| --- | --- | --- | --- |
| `test/fixtures/sprint12/ask_response_success_v1.1.json` | `AskResponse` (`week10_v1.1`) | `SUCCESS` / `PASS` / `null` | Dev 2, Dev 5 |
| `test/fixtures/sprint12/ask_response_needs_clarification_v1.1.json` | `AskResponse` (`week10_v1.1`) | `NEEDS_CLARIFICATION` / `NEEDS_CLARIFICATION` / `null` | Dev 2, Dev 5 |
| `test/fixtures/sprint12/ask_response_abstain_v1.1.json` | `AskResponse` (`week10_v1.1`) | `ABSTAIN` / `NOT_RUN` / `LOW_CONFIDENCE` | Dev 2, Dev 5 |
| `test/fixtures/sprint12/api_error_llm_unavailable_v1.1.json` | `ApiError` (`week10_v1.1`) | Error payload chuẩn / `LLM_UNAVAILABLE` (HTTP 503) | Dev 2, Dev 5 |
| `test/fixtures/sprint12/ask_response_error_llm_unavailable_v1.1.json` | `AskResponse` (`week10_v1.1`) | `ERROR` / `NOT_RUN` / `LLM_UNAVAILABLE` (`retryable=true`, HTTP 503) | Dev 2, Dev 5 |

## 4. Chi tiết `week12_v1.0` — Legal Judgment Summarization (`FR10.1`–`FR10.8`, `NFR10.1`–`NFR10.4`)

### 4.1. Canonical Models & JSON Schemas (`schemas/generated/`)

5 JSON Schema mới được sinh từ `SUMMARY_SCHEMA_MODELS` qua `python -m schemas.models`:
- `schemas/generated/summarization_response.schema.json` (`SummarizationResponse`)
- `schemas/generated/structured_summary.schema.json` (`StructuredSummary`)
- `schemas/generated/fact_ledger.schema.json` (`FactLedger`)
- `schemas/generated/verification_report.schema.json` (`VerificationReport`)
- `schemas/generated/summary_patch.schema.json` (`SummaryPatch`)

Các models hỗ trợ nội bộ cùng strict contract (`SummaryBase` giữ nguyên khoảng trắng cho offset `[start, end)` Unicode code point): `SourceRef`, `JudgmentParagraph`, `ParsedDocument`, `ContextBatch`, `ContextPlan`, `JudgmentFact`, `SummaryItem`, `SummaryField`, `SummaryGeneration`, `InventoryResult`, `VerificationIssue`, `SemanticVerdict`, `GateDecision`, `ItemReplacement`, `SummarySource`.

### 4.2. Ràng buộc `SummaryField` (Pydantic & JSON Schema Grammar)

Validator Python (`SummaryField.consistent`) và JSON Schema mô tả các ràng buộc:
- Khi `status == "PRESENT"`: bắt buộc `len(items) >= 1` (`minItems: 1`).
- Khi `status in {"NOT_STATED", "NOT_APPLICABLE", "UNRESOLVED"}`: bắt buộc `items == []` (`maxItems: 0`).

Bản tại `f013bc55` đặt `anyOf` cạnh `properties`, các nhánh thiếu kiểu đầy đủ. Test `jsonschema.validate()` pass không chứng minh grammar Ollama thực thi đúng; review đã tái hiện output sai kiểu/invariant trên Ollama 0.40.19. Bản sửa ở `da436b9b` dùng callback `_summary_field_json_schema`, chỉ giữ `anyOf` với hai object tự đủ: mỗi nhánh có `type`, `additionalProperties=false`, `required=[status, items]`, `status` kiểu string/enum, `items` kiểu array và `$ref` tới `SummaryItem`, không có `properties` ở cấp ngoài. Lượt live của `@Tuna-ble` trên Ollama 0.40.19 (`qwen2.5:7b`, digest `845dbda0…`) tại `da436b9b` đã xác nhận `SummaryField` và `StructuredSummary` vượt qua ràng buộc grammar và hợp lệ Pydantic. Prompt tóm tắt bản án sau đó được nâng lên `judgment_summary_v2` (`generation/prompts/summarization/judgment_summary_v2.md`, giữ nguyên `judgment_summary_v1.md` cho provenance lịch sử), tách hướng dẫn theo từng task trong `ModelCaller` và siết `fact_ids` (`minItems: 1`) trên schema runtime khi sinh từ `FactLedger` (không thay đổi canonical `schemas/models.py` hay `schemas/generated/*`); lượt chạy live lại trên `short_judgment.txt` ngày 01/12/2026 đạt `status=PASS`.

### 4.3. Error Contract `POST /api/v1/summarize` (SRS mục 5.3.4b) & `EventStage`

- **Trạng thái phê duyệt:** Error Contract (`UPLOAD_TIMEOUT` HTTP 408, `INVALID_REQUEST`, `SummaryApiError.retryable`) và schema `week12_v1.0` — **Tech Lead đã duyệt (04/12/2026)**.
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

### 4.4. Gateway `generate_json()` Provenance & Official Run Manifest (`JS-D3-2`, `JS-D3-4`)

- `QwenGateway.generate_json()` trả về đầy đủ: `data`, `input_tokens`, `output_tokens`, `model`, `model_digest`, `ollama_version`, `num_ctx`, `num_predict`, `done_reason`, `truncated`, `attempts`, `retry_attempts`, `duration_ms` và breakdown thời gian Ollama (`load_duration_ms`, `prompt_eval_duration_ms`, `eval_duration_ms`, `total_duration_ms`, `ttft_model_ms`).
- `summarization/runtime.py::ModelCaller.call()` lưu `logical_call_id`, `schema_sha256`, `model`, `model_digest`, `ollama_version`, `done_reason`, `truncated`, `retry_attempts`, `gateway_duration_ms`, token và đủ năm trường breakdown Ollama vào `budget.calls`; thiếu số đo vẫn là null. Gateway kiểm provider envelope/model trước khi nhận JSON, từ chối envelope có lỗi hoặc model không khớp bằng lỗi task đã lọc nội dung.
- `model_gateway/run_metadata.py::validate_run_manifest` phân nhánh `task_type == "legal_judgment_summarization"` sang `summarization/manifest.py::validate_summary_manifest(..., official=True)`: kiểm chặt `base_model_config` lẫn `effective` config qua `validate_runtime_config(..., official=official)`, chặn `bool`/`NaN` trên `temperature`/`max_retries`/`max_repair_attempts`, ép `cache_enabled == False`, `fallback_locked == True`, `allow_model_fallback == False`, `working_tree_clean == True`, `mock == False` và đủ các hash/checksum SHA-256.

---


## 5. Đồng bộ testing sau PR #71

Đã tích hợp testing tại 0e1bb3d6, giữ taxonomy YAML, CLARIFICATION_HEADER, LLMResponse.dropped_missing_facts_count và trace AskService của Sprint 12 cùng toàn bộ schema/gateway summarization. JSON Schema được tái sinh từ models; hash prompt Q&A phải giữ nguyên đủ 5 giá trị. Error Contract và schema week12_v1.0 đã được Tech Lead duyệt (04/12/2026); không tự thay thế nghiệm thu chất lượng live.
