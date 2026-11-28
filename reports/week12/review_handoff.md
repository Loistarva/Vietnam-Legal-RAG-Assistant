# Sprint 12 — Bàn giao nhánh review

Cập nhật ngày 28/11/2026 (Asia/Saigon): nhánh `integration/sprint12-review` đã được đồng bộ lên đỉnh `origin/testing` tại `4b56f3c` (gồm PR #68 SRS 2.1.3, PR #66 SRS/BRD `2.2.0` và PR #67 tích hợp Sprint 12 Dev 4 + Dev 5, giữ nguyên 8 tệp artifact Test 30 tại `evaluation/results/precompute/test30_s12_001/` và 6 tệp frozen).

## Kiểm chứng trên bản tích hợp

- Full pytest (`pytest -q`, gồm `test/api/` và `test/e2e/`): **2.059 passed, 2 skipped, 512 subtests passed** (118,31 s).
- Req-marked pytest (`pytest -q -m req`): **420 passed, 1 skipped, 1.640 deselected** (19,89 s).
- Lint (`ruff check .`): **All checks passed!**.
- Schema & OpenAPI (`python -m schemas.models`, `python -m api.export_openapi --check`): **đạt** (không sai lệch snapshot).
- Checker artifact Test 30 (`scripts/precompute_test30_retrieval.py verify --output-dir evaluation/results/precompute/test30_s12_001`): **`VERIFY PASSED`**.

## Các hạng mục đã đóng & gia cố trên nhánh review

- **FR6.4-AC1 (`model_gateway/llm_gateway.py`):** phân loại chuẩn `requests.HTTPError` (502/503 → `LLM_UNAVAILABLE`, 504 → `LLM_TIMEOUT`, 4xx/500 → `INTERNAL_ERROR`) và `ConnectTimeout` → `LLM_TIMEOUT`.
- **FR6.1-AC1 (`model_gateway/llm_gateway.py`, `parser/cleaner.py`, `scripts/run_rag_batch.py`):** định tuyến Ollama preflight/warm-up và parser vision OCR qua `model_gateway`; giữ `"regeneration_enabled": False` trong `run_rag_batch.py`; bổ sung cấu hình `host`/`timeout` qua `QwenGatewayConfig` → `ollama.Client`, bọc lỗi sang `GatewayExecutionError` và che `userinfo` (`user:pass@`) trong URL/thông báo lỗi.
- **FR2.11-AC1 (`orchestration/rag_pipeline.py`, `reranking/pipeline.py`):** ghi nhận `corpus_version`, `retrieval_config_version`, `candidates` (7 trường) và luôn ghi `trace["filters"]` (`as_of_date`, `temporal_filter`, `metadata_filters`) kể cả khi thiếu `envelope["config"]`; giữ nguyên `regeneration`, `attempt` logging (`1`/`2`) và fallback `parent_resolver` từ `testing`.
- **FR4.3-AC2 (`retrieval/temporal.py`, `generation/prompt_builder.py`, `frontend/components/evidence_panel.py`):** dùng chung hàm `classify_effectivity_at` theo khoảng nửa mở `[effective_from, effective_to)` giữa prompt và UI (bao gồm biên `effective_from=None`), đồng thời khôi phục hiển thị khoảng ngày `Hiệu lực: ... → ...` trên UI.
- **FR2.1-AC1–AC3, NFR3.4-AC1, NFR7.2-AC1:** gắn `@pytest.mark.req` cho kiểm ngày tương tác (`AskService`) và kiểm log JSONL/che PII; bổ sung giới hạn masking trong `docs/privacy/logging_policy.md`.
- **NFR3.3-AC1 (`.github/workflows/tests.yml`, `.gitleaks.toml`):** thêm `--retry 3 --retry-delay 2` và pin cứng SHA-256 `gitleaks v8.24.2` (`fa0500f6b7e41d28791ebc680f5dd9899cd42b58629218a5f041efa899151a8e`); bổ sung allowlist hẹp cho `test/test_measure_sse_ttfb.py` (`^private-api-key$`). Lưu ý: máy Windows local không cài sẵn binary `gitleaks` (đã quét tĩnh 57 file mới trên `testing`), nên bước xác nhận chạy thật Gitleaks trên GitHub Actions sẽ kiểm trực tiếp trên CI của PR.
- **Còn chờ các cổng nghiệm thu ngoài phạm vi PR code:** reviewer độc lập kết luận cặp `W16RH_011` (`FR1.8-AC1`), chạy A/B Test 30 chính thức với Qwen & chấm mù (`NFR1.1`, `BO-02`), và kích hoạt CI GitHub trên nhánh này.
