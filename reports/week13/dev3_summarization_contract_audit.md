# Báo cáo kiểm nhận kỹ thuật Dev 3 — Legal Judgment Summarization (PR #72)

## Xác nhận lại của Dev 3 sau `da436b9b` và bản sửa Mục C (`judgment_summary_v2`)

Dev 3 đã kiểm tra lại trạng thái sau commit `da436b9b` và bổ sung sửa Mục C:
- **Schema `SummaryField` (`anyOf`):** đã được `@Tuna-ble` kiểm live đạt trên Ollama 0.40.19 (`qwen2.5:7b`, digest `845dbda0…`) tại `da436b9b` (grammar ép `items: []` khi `UNRESOLVED`, đúng kiểu list cho `items`/`source_refs` khi `PRESENT`).
- **Gateway & Provenance (`P1`, `P2`):** `QwenGateway.generate_json()` kiểm tra provider envelope/model qua `_validate_provider_envelope(..., expected_model=self.config.model)` và từ chối ẩn chi tiết provider; `ModelCaller.call()` ghi đủ `ollama_version` và 5 trường duration breakdown vào `provenance.calls`.
- **Tích hợp `testing@0e1bb3d6` (PR #71) & nâng prompt Mục C:** giữ nguyên `configs/missing_facts_taxonomy.yaml`, `LLMResponse.dropped_missing_facts_count`, `filter_missing_facts()`, `CLARIFICATION_HEADER`, 5 fixture Sprint 12 và đủ 5 hash prompt Q&A. Prompt tóm tắt được nâng phiên bản sang `judgment_summary_v2` (`generation/prompts/summarization/judgment_summary_v2.md`), giữ nguyên `judgment_summary_v1.md` cho provenance lịch sử; `ModelCaller` tách hướng dẫn theo từng task (`extract_task_instructions`) và `SummarizationService` ràng buộc `fact_ids` (`minItems: 1`) trên schema runtime khi sinh từ `FactLedger` (giữ nguyên `schemas/models.py`, `schemas/generated/*` và `api/openapi.json`).
- **Kết quả chạy live fixture ngắn sau sửa Mục C (01/12/2026):** đã chạy trực tiếp `test/fixtures/summarization/short_judgment.txt` trên Ollama `0.40.19` (`qwen2.5:7b`, digest `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e`, `num_ctx=32768`, `num_predict=2048`, `temperature=0.0`, nới `timeout_seconds=600`/`deadline_seconds=1800` in-memory cho máy laptop). Kết quả đạt **`status=PASS`** (`verification_complete=true`, `verified_batch_ids=["B0000"]`, `issues=[]`, `reassigned_item_count=0`, `contradictory_verdict_count=0`, `repair_attempts=0`, 4 calls `FAST_PATH` trong 49,72s, `done_reason="stop"`, `truncated=false`; 5 trường: `facts=NOT_STATED`, `legal_issues=NOT_STATED`, `arguments=PRESENT (1)`, `court_reasoning=PRESENT (1)`, `decision=PRESENT (2)`). Đây là bằng chứng smoke test live trên fixture ngắn, chưa thay thế đánh giá bản án dài 10–15 trang, benchmark/Gold hoặc phê duyệt phạm vi SRS của Tech Lead.

## Cập nhật xử lý review ngày 29/11/2026 (lịch sử commit `da436b9b`)

Phần bên dưới ghi nhận kiểm nhận lịch sử tại `f013bc55`; không phải chữ ký mới của Dev 3 cho bản sửa. Đã tích hợp `testing@0e1bb3d6` sau PR #71, giải add/add ở `docs/contract_change_log.md` bằng cách giữ cả contract Q&A/taxonomy/fixture và Summarization. Giữ `dropped_missing_facts_count`, lọc taxonomy trong `generate()` và đủ schema mới; không còn coi PR #71 là chưa merge.

- Fallback chỉ bảo vệ vùng rule đã gán DECISION, cho phép khôi phục reasoning/decision khi thiếu heading chuẩn; có regression cho mất heading nhận định, TUYÊN XỬ và chống hạ nhãn DECISION.
- Thay schema SummaryField bằng hai nhánh anyOf tự đủ, không có properties ở cấp ngoài. Test JSON Schema trước đây không chứng minh grammar Ollama; đã sửa diễn giải trong change log và thêm test cấu trúc/type của từng nhánh.
- Gateway kiểm provider envelope/model trước nhận kết quả, từ chối error/model khác mà không lộ nội dung provider. ModelCaller lưu Ollama version và năm trường duration vào provenance.calls, giữ null khi không có số đo.
- Cache profile theo path/mtime/size, trả bản sao riêng cho caller. Handoff yêu cầu Dev 2 đo chi phí đổi num_ctx giữa Q&A và summary, hoặc dùng server riêng.
- Live sau sửa **chưa thực hiện được**: probe local ngày 29/11 trả Ollama `0.40.19`, `/api/tags` có `models=[]`; không có `qwen2.5:7b` để chạy fixture. Không pull model/cài thêm dependencies hoặc thay cấu hình freeze. Dev 2 cần chạy short fixture sau sửa trên máy có model và lưu model digest, version, cấu hình, status/done_reason, latency/provenance. Không dùng kết quả unit test để đánh dấu live PASS.

Kiểm chứng bản sửa: suite `test/summarization`, `test/schemas`, `test/api`, `test/model_gateway`: **439 passed, 1 skipped**. Full pytest: **2220 passed, 2 skipped, 512 subtests passed** (180,08 giây), HF_HUB_OFFLINE=1, dùng Streamlit đã có ở Python hệ thống; không cài thêm dependencies. `ruff check .`, OpenAPI `--check`, `git diff --check` và đủ 5 hash prompt Q&A: PASS. Schema/OpenAPI đã tái sinh. Không còn file unmerged; không thay benchmark, freeze hoặc artifact kết quả official. Trạng thái: code/regression đã sửa, còn chờ live sau sửa và reviewer kiểm nhận lại, chưa tự approve PR.

## Kiểm nhận lịch sử tại f013bc55

- **Nhánh kiểm nhận:** `feature/Legal-Judgment-Summarization` (đồng bộ `origin/testing` tại commit `e7c4ac7` qua merge commit `a1b2e41`).
- **Vai trò thực hiện:** Dev 3 (Canonical Contract, Model Gateway & Provenance).
- **Trạng thái nhánh Dev 3 Sprint 12:** `origin/feature/sprint12-dev3-config-and-fixtures` (`d731119`) hiện **chưa** merge vào `origin/testing` (`e7c4ac7`). Không gộp nhầm nhánh chưa merge vào PR #72; phạm vi chồng lấn tiềm tàng (`schemas/models.py`, `schemas/generated/llm_response.schema.json`, `model_gateway/llm_gateway.py`) chỉ là bổ sung cộng thêm (`LLMResponse.dropped_missing_facts_count` và `filter_missing_facts` trong `generate()`) nên hoàn toàn tương thích hai chiều khi merge sau.

---

## 1. Kết quả kiểm nhận Schema, Error Contract 5.3.4b & OpenAPI

1. **Canonical Schemas (`week12_v1.0`) & JSON Schemas (`schemas/generated/`):**
   - `schemas/models.py` giữ nguyên `SCHEMA_VERSION = "week10_v1.1"` cho luồng Q&A (`10` models trong `CANONICAL_SCHEMA_MODELS`), đồng thời xuất đầy đủ `5` JSON Schema riêng cho Summarization trong `SUMMARY_SCHEMA_MODELS` (`summarization_response.schema.json`, `structured_summary.schema.json`, `fact_ledger.schema.json`, `verification_report.schema.json`, `summary_patch.schema.json`).
   - Kiểm chứng cả Pydantic `SummaryField.consistent` lẫn raw JSON Schema (`anyOf`) qua `test/summarization/test_schema_contract_audit.py`:
     - `status == "PRESENT"` với `items == []` bị từ chối ở cả Pydantic lẫn raw JSON Schema.
     - `status in {"NOT_STATED", "NOT_APPLICABLE", "UNRESOLVED"}` với `items` khác rỗng bị từ chối ở cả Pydantic lẫn raw JSON Schema.
   - Đã kiểm tra tương thích ngược Q&A (`week10_v1.0` và `week10_v1.1`) trên `schemas/examples/ask_response_ok.json`.
2. **Error Contract `POST /api/v1/summarize` & `api/openapi.json`:**
   - `ErrorCode.UPLOAD_TIMEOUT` ánh xạ đúng HTTP `408` trong `summarization/errors.py`, trả về `SummaryApiError` kèm `retryable=true` trong `api/routes/summarize.py`.
   - `LLM_UNAVAILABLE` (`503`, `retryable=true`), `LLM_TIMEOUT` (`504`, `retryable=true`), `SUMMARY_GENERATION_FAILED` (`502`, `retryable=false`), `FILE_TOO_LARGE` (`413`, `retryable=false`), `UNSUPPORTED_FILE_TYPE` (`415`, `retryable=false`), các mã `422` (`retryable=false`) và business failure `SUMMARY_QA_FAILED` (`HTTP 200`, `summary=null`) khớp SRS mục `5.3.4b`.
   - `python -m schemas.models` và `python -m api.export_openapi --check` đều hoàn tất với exit code `0`.

---

## 2. Rà soát Provenance `generate_json()` & Validator `official=True` (`JS-D3-2`, `JS-D3-4`)

1. **`model_gateway/llm_gateway.py::QwenGateway.generate_json()` & `summarization/runtime.py`:**
   - Bổ sung đo thời gian tổng `duration_ms`, phân giải `ollama_durations_ms(result)` (`load_duration_ms`, `prompt_eval_duration_ms`, `eval_duration_ms`, `total_duration_ms`, `ttft_model_ms`), đếm số lần gọi vật lý `attempts` / `retry_attempts = max(0, attempts - 1)`, cùng metadata cấu hình/runtime (`model`, `model_digest`, `ollama_version`, `num_ctx`, `num_predict`, `done_reason`, `truncated`).
   - `ModelCaller.call()` ghi nhận thêm `logical_call_id`, `schema_sha256`, `gateway_duration_ms`, `model`, `model_digest`, `done_reason`, `truncated`, `retry_attempts`, `num_ctx`, `num_predict` vào `budget.calls` nhưng vẫn giữ tương thích đầy đủ với `FakeJsonGateway` trong unit test.
   - Xác nhận cô lập HTTP (`FR6.1`): mọi request tới provider đều đi qua `QwenGateway._execute_http_post`.
2. **`model_gateway/run_metadata.py` -> `summarization/manifest.py::validate_summary_manifest()`:**
   - Đã khắc phục lỗ hổng kiểm kiểu `bool`/`NaN` trên `runtime.temperature == 0.0` và siết kiểm tra `validate_runtime_config(..., official=official)` cho **cả** `base_model_config` lẫn `effective` model config (chặn cấu hình nền chưa duyệt dù có `runtime_overrides`).
   - Kiểm tra thêm định dạng `output_checksums` (nếu khai báo trong manifest) phải là ánh xạ non-empty tới SHA-256 64 ký tự hex.
   - Đã bổ sung unit test âm tính trong `test/summarization/test_manifest.py` và provenance/retry test trong `test/summarization/test_gateway.py`.

---

## 3. Bảo toàn Hash Prompt Q&A (`FR4.6`) & Trạng thái sẵn sàng merge

- `verify_prompt_template_integrity()` trên `feature/Legal-Judgment-Summarization` xác nhận các bản prompt/template Q&A không đổi từng byte:
  - `v1.0_spec`: `4e8e9bae20447b5b01caebeb7be0dbe994f137b52f4f4f5620b4fa6f83997669`
  - `v1.2_zero_shot`: `c5c45e90894e9d58984f4c2b71a2fdaad75cf090a0323be1cde16bf2f918893b`
  - `v1.2_controlled_rag`: `5a19fe70f42efbb101945888d1f4cec8548f78a9a8b704bd31b68acfb4b75940`
  - `v1.3_controlled_rag` (template): `fca5e25399b63c8734e7d5a5be8a30d4dd18a80c9240679bbc776c82e881a211`
  - `v1.3_controlled_rag` (rendered canonical `CANONICAL_V12`): `f301d91b716354abbbf49cb95a8a2d493f648f524ae2f18dc34b18f5a49a1efb`
- Kết luận Dev 3: Đủ điều kiện kỹ thuật về contract, OpenAPI, gateway provenance và manifest provenance để hợp nhất PR #72 vào `testing` (chất lượng pháp lý/model thực tế trên Qwen thật vẫn thuộc cổng nghiệm thu live ở `docs/legal_summarization_dev2_handoff.md`).
