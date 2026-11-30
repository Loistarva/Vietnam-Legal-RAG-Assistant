# Feature spec: Model Router, giao diện tương thích OpenAI, fallback nhiều tầng và chi phí

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR6.1 (phần GĐ3: nhiều provider, giao diện tương thích OpenAI), FR6.3, NFR3.5, NFR8.1; ràng buộc FR6.4, FR6.7, NFR3.4, NFR4.1 |
| Khối trên sơ đồ | Model Gateway (LiteLLM Proxy) → OpenAI-Compatible Interface → Semantic Prompt & KV Cache → **Model Router** → Primary Models → **Cascading Fallback Matrix & Retry** → Fallback Models / Local Offline Models / Exception Detector & User Notifier; Model Gateway → Latency & Token Cost Metrics |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | Draft |
| Sprint dự kiến | Sprint 14, đợt 2 (04–08/12/2026) |
| Owner code | `model_gateway/` (Dev 3); đợt gấp: Dev 5 hiện thực, mời Dev 3 review |

## 1. Mục tiêu

Hiện mọi lời gọi model đi qua `model_gateway/llm_gateway.py::QwenGateway` tới đúng một model (`qwen2.5:7b` qua Ollama `/api/generate`), `fallback_locked = true`. Khi Ollama chậm hoặc sập, người dùng nhận `LLM_TIMEOUT`/`LLM_UNAVAILABLE` (FR6.4). Sơ đồ yêu cầu Model Router chọn model theo ma trận Primary → Fallback → Local Offline, thử lại có giới hạn, và ghi chi phí theo model thực sự dùng. Gắn với NFR3.5 (vẫn trả lời được khi model chính lỗi), BRD BO-05 (latency), BO-07 (chi phí/câu).

## 2. Phạm vi

- **Làm:**
  - `ModelRouter` hiện thực Protocol `ModelGateway` (`orchestration/interfaces.py`), chứa danh sách tầng có thứ tự; mỗi tầng là một provider.
  - Provider: `OllamaNativeProvider` (bọc `QwenGateway` hiện có, giữ nguyên hành vi official) và `OpenAICompatibleProvider` (HTTP `POST {base_url}/v1/chat/completions`, dùng được với Ollama `/v1`, LiteLLM Proxy, hoặc provider trả phí có API tương thích OpenAI).
  - Ma trận fallback có cấu hình: điều kiện chuyển tầng, số lần thử, tổng thời gian.
  - Che PII trong prompt trước khi gửi provider bên ngoài (FR6.7, NFR3.4).
  - Ghi model thực dùng, tầng, số lần thử, chi phí; ngân sách theo ngày cho provider trả phí (NFR8.1).
- **Không làm:**
  - Cài LiteLLM vào repo (LiteLLM Proxy, nếu dùng, chạy như dịch vụ riêng; ứng dụng chỉ nói giao thức OpenAI với nó).
  - Đổi model hoặc tham số của lượt official (Primary = `qwen2.5:7b` như cũ, fallback khóa ở official).
  - Stream token từ provider (Gate vẫn nhận đầu ra đầy đủ, FR5.1).

## 3. Thiết kế

### 3.1. Luồng

```
RAGPipeline._generate(prompt, …)
  → ModelRouter.generate(prompt, query_id, run_mode, prompt_version, structured_output, schema, max_evidence_index, allowed_missing_facts)
      for tier in tiers (primary, fallback, local_offline):          # bỏ tầng bị tắt / hết ngân sách / fallback_locked
          for attempt in 1..tier.max_attempts:
              if còn_thời_gian(total_deadline) is False: break ra ngoài
              try:
                  resp = tier.provider.generate(...)                  # trả LLMResponse như QwenGateway
                  resp.fallback_status = tier.status_label            # "none" | "fallback" | "local_offline"
                  ghi attempts, cost → trả resp
              except GatewayExecutionError as e:
                  if e.error_code not in tier.fallback_on: raise      # lỗi không phải vận chuyển → không fallback
                  ghi lỗi, thử lại hoặc sang tầng sau
      tất cả tầng lỗi → raise GatewayExecutionError(<mã lỗi của tầng cuối>, retryable=True)   # FR6.4: LLM_UNAVAILABLE / LLM_TIMEOUT
```

- Chỉ lỗi vận chuyển chuyển tầng: `LLM_UNAVAILABLE`, `LLM_TIMEOUT` (theo `GatewayExecutionError.error_code`, `model_gateway/llm_gateway.py`). Lỗi nội dung (JSON hỏng, cắt cụt, câu trả lời không phải tiếng Việt) **không** chuyển tầng: Gate xử lý theo FR5.2, sinh lại theo FR5.6. Lý do: đổi model vì nội dung làm kết quả khó kiểm soát và che lỗi prompt.
- `INTERNAL_ERROR` (HTTP 4xx của provider, sai cấu hình) không chuyển tầng và không thử lại.
- Sinh lại (FR5.6) gọi `ModelRouter.generate` lần hai; lần này bắt đầu lại từ tầng đầu.

### 3.2. Provider

| Provider | Giao thức | Dùng cho | Đầu ra có cấu trúc |
| --- | --- | --- | --- |
| `OllamaNativeProvider` | bọc nguyên `QwenGateway` (`/api/generate`, `format` = JSON schema) | Primary và Local Offline mặc định | như hiện nay |
| `OpenAICompatibleProvider` | `POST /v1/chat/completions`, `messages=[{"role":"user","content":prompt}]`, `temperature`, `max_tokens = num_predict`, `response_format = {"type":"json_schema","json_schema":{"name":"structured_rag_output","schema":<schema>,"strict":true}}`; header `Authorization: Bearer <key>` lấy từ biến môi trường do cấu hình chỉ định | Fallback; provider ngoài; LiteLLM Proxy | dùng chung hàm phân tích đầu ra với `QwenGateway` (tách hàm parse hiện có trong `llm_gateway.py` thành hàm dùng chung, không viết parser thứ hai); provider không hỗ trợ `json_schema` → cấu hình `structured_output_mode: json_object`, kiểm schema sau khi nhận |

- Cả hai trả `schemas.models.LLMResponse` (không model mới), điền `model` = tên model thực, `done_reason`, `token_usage`, `latency_ms`, `truncated`, `parse_status` như hiện nay.
- Dùng `requests` (đã có trong `requirements.txt`) như `QwenGateway`; không thêm dependency.

### 3.3. Ma trận fallback (`model_gateway/config/model_router.yaml`, mới)

```yaml
config_version: model_router_v1
total_timeout_seconds: 240          # trần cho cả chuỗi thử; quá thì LLM_TIMEOUT
tiers:
  - name: primary
    provider: ollama_native
    config: model_gateway/config/local_qwen.yaml      # qwen2.5:7b, giữ nguyên
    max_attempts: 2                                    # = 1 + max_retries hiện tại
    fallback_on: [LLM_UNAVAILABLE, LLM_TIMEOUT]
    status_label: none
  - name: fallback
    provider: ollama_native
    config: model_gateway/config/local_qwen_3b.yaml   # qwen2.5:3b, cùng tham số sinh
    max_attempts: 1
    fallback_on: [LLM_UNAVAILABLE, LLM_TIMEOUT]
    status_label: fallback
  - name: external_paid                                # tắt mặc định
    enabled: false
    provider: openai_compatible
    base_url: https://<provider>/v1
    model: <tên model>
    api_key_env: LEGAL_RAG_EXTERNAL_LLM_KEY
    external: true                                     # bật che PII prompt, tính chi phí
    price_per_1k_input_usd: <số>
    price_per_1k_output_usd: <số>
    daily_budget_usd: 2.0
    status_label: fallback
```

- **Local Offline** của sơ đồ = tầng chạy hoàn toàn trên máy (Ollama). Primary hiện tại đã là local, nên tầng `fallback` (`qwen2.5:3b` cùng Ollama) vừa là Fallback vừa là Local Offline. Nếu Ollama tiến trình sập thì cả hai tầng cùng lỗi: đây là giới hạn đã biết (mục 8); tầng `external_paid` là đường duy nhất khi Ollama sập.
- Thứ tự tầng = thứ tự trong file. `enabled: false` hoặc thiếu biến môi trường key → tầng bị bỏ qua, ghi `skipped_reason`.
- `fallback_locked = true` (manifest official, `local_qwen.yaml`) → `ModelRouter` chỉ dùng tầng đầu, như hiện nay (FR6.7, NFR4.1). `scripts/run_rag_batch.py` official kiểm điều này trước khi chạy.

### 3.4. Che PII cho provider bên ngoài

Tầng có `external: true`: trước khi gửi, `prompt = PIIMasker(secret_values=…).mask_text(prompt)` (`monitoring/pii_masker.py`). Câu trả lời trả về không bỏ che. Ghi `llm.pii_masked = true` trong trace. Tầng local không che (dữ liệu không rời máy).

### 3.5. Chi phí và ngân sách (NFR8.1)

- Chi phí một lời gọi = `input_tokens/1000 × price_in + output_tokens/1000 × price_out` của **tầng đã trả lời** (cộng cả các lần thử thất bại nếu provider tính phí lần lỗi: không, chỉ tính lần có `token_usage`). Tầng local: 0.
- Ghi `retrieval_trace.llm.cost_usd`, `retrieval_trace.llm.tier`, `retrieval_trace.llm.attempts` (danh sách `{tier, model, error_code|null, latency_ms}`); log stage `llm` sự kiện `generation_finished` thêm `llm_tier`, `llm_model`, `llm_attempts`, `cost_usd`.
- Ngân sách: bộ đếm theo ngày (UTC+7) trong bộ nhớ tiến trình (và Redis nếu backend cache là Redis, spec FR2.9); vượt `daily_budget_usd` → tầng đó bị bỏ qua tới hết ngày, log `budget_exceeded`.
- Báo cáo BO-07: `scripts/run_rag_batch.py` tổng hợp `cost_usd` trung bình mỗi câu theo model thực dùng.

## 4. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `total_timeout_seconds` | 240 | `model_gateway/config/model_router.yaml` | 2 × `timeout_seconds` (120) của primary; p95 hiện tại 103 s |
| Tầng `primary` | `qwen2.5:7b`, `max_attempts: 2` | như trên + `local_qwen.yaml` | Giữ hành vi hiện tại (`max_retries: 1`) |
| Tầng `fallback` | `qwen2.5:3b`, `max_attempts: 1`, `timeout_seconds: 90` | `model_gateway/config/local_qwen_3b.yaml` (mới) | D-19; vừa GPU 4 GB, nhanh hơn 7B |
| Tầng `external_paid` | tắt | như trên | Không có ngân sách/khóa trong đồ án; bật khi TL duyệt |
| `daily_budget_usd` | 2.0 | như trên | NFR8.1 |

## 5. Tiêu chí chấp nhận

- **FR6.1-AC2** Given `OpenAICompatibleProvider` với máy chủ giả trả JSON đúng chuẩn `/v1/chat/completions`, When `generate` với `structured_output = True`, Then request có `response_format.type = json_schema` với schema `StructuredRAGOutput` của `schema_version` hiện hành, và trả `LLMResponse` với `answer`, `evidence_indices`, `token_usage`, `model`, `done_reason` đúng; ngoài `model_gateway/` không module nào gọi HTTP tới provider (FR6.1-AC1 vẫn đạt, `test/model_gateway/test_provider_isolation.py`).
- **FR6.3-AC1** Given primary ném `LLM_UNAVAILABLE` ở cả 2 lần thử và fallback trả lời được, Then `LLMResponse.model = qwen2.5:3b`, `fallback_status = "fallback"`, `retrieval_trace.llm.attempts` có 3 phần tử theo thứ tự (primary lỗi, primary lỗi, fallback ok), phản hồi đi qua Gate như bình thường.
- **FR6.3-AC2** Given primary trả JSON hỏng (`parse_status = invalid_json`), Then **không** chuyển tầng; Gate kết luận theo FR5.2.
- **FR6.3-AC3** Given primary ném `INTERNAL_ERROR`, Then không thử lại, không chuyển tầng, lỗi lên `AskService` như FR6.4.
- **FR6.3-AC4** Given mọi tầng lỗi `LLM_TIMEOUT`/`LLM_UNAVAILABLE`, Then `status = ERROR`, `error_code` = mã của tầng cuối, `error.retryable = true`, HTTP 503/504 (FR6.4-AC1), thông báo cho người dùng là thông báo cố định hiện có (không lộ tên tầng/model); log có đủ các lần thử.
- **FR6.3-AC5** Given tổng thời gian đã dùng vượt `total_timeout_seconds` giữa chừng, Then không thử tầng tiếp theo, trả `LLM_TIMEOUT` (đồng hồ giả).
- **FR6.3-AC6** Given `fallback_locked = true` (official), Then chỉ tầng `primary` được gọi, kể cả khi lỗi; manifest ghi `fallback_locked = true`, `model_router.config_version`.
- **FR6.7-AC2** Given tầng `external: true` và câu hỏi chứa email + số điện thoại, Then prompt gửi đi (máy chủ giả ghi lại) chứa `[REDACTED_EMAIL]`, `[REDACTED_PHONE]` và không chứa giá trị gốc; tầng local nhận prompt nguyên văn.
- **NFR3.5-AC1** Given Ollama primary không phản hồi (máy chủ giả đóng kết nối) và fallback hoạt động, When gọi `/api/v1/ask`, Then HTTP 200, `status` theo Gate (SUCCESS/ABSTAIN), không phải ERROR.
- **NFR3.5-AC2** Given mọi tầng lỗi, Then người dùng nhận `error.message` cố định tiếng Việt của FR6.4 và `error.retryable = true`.
- **NFR8.1-AC1** Given tầng external trả `token_usage = {input: 2000, output: 500}` với giá 0,5 / 1,5 USD mỗi 1.000 token, Then `cost_usd = 1.75`; tầng local cho `cost_usd = 0`.
- **NFR8.1-AC2** Given tổng chi phí trong ngày đã đạt `daily_budget_usd`, Then tầng external bị bỏ qua (`skipped_reason = "budget_exceeded"`), các tầng còn lại vẫn chạy.

## 6. Cách đo

| Chỉ số | Tập dữ liệu | Cách tính | Ngưỡng đạt |
| --- | --- | --- | --- |
| NFR3.5 thực | 10 câu Dev30, live, tắt dịch vụ primary bằng cách trỏ `local_qwen.yaml` của primary sang cổng không có Ollama | số câu trả lời (không ERROR) | 10/10 qua tầng fallback |
| Chất lượng tầng fallback | Dev-45 với `qwen2.5:3b` (Run B, precomputed) | Gate PASS rate, câu không phải tiếng Việt, Citation Precision | ghi lại; nếu Gate PASS < 60% hoặc có câu chữ Hán → báo TL trước khi bật tầng |
| Latency tầng fallback | như trên | p50/p95 | ghi lại (D-10) |

Báo cáo `reports/sprint14/model_router_dev.md`. Pull `qwen2.5:3b` là bước triển khai (`ollama pull qwen2.5:3b`, ghi digest vào báo cáo), không chạy trong test.

## 7. Ảnh hưởng tới phần đã có

- KPI: BO-02/BO-03 không đổi khi primary hoạt động; câu đi qua fallback có chất lượng khác (ghi `fallback_status` để tách khi báo cáo).
- Chạy lại: FR6.1-AC1, FR6.2, FR6.4, FR6.6, FR6.7, NFR4.1, NFR4.2 (manifest thêm `model_router`), `test/model_gateway/`, `test/api/test_error_mapping.py`.
- `orchestration/wiring.py::build_ask_service` và `orchestration/rag_pipeline.py::build_pipeline`: generator mặc định là `ModelRouter` khi `model_router.yaml` tồn tại và không official; chạy lô official vẫn dùng `QwenGateway` trực tiếp (hoặc `ModelRouter` với `fallback_locked`), manifest như cũ.
- Cache prompt (spec FR2.9): khóa gồm `model` thực dùng; đầu ra từ tầng fallback được cache với `model = qwen2.5:3b`, không lẫn với primary.

## 8. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Primary và fallback cùng một tiến trình Ollama → sập cùng nhau | Ghi rõ trong báo cáo; NFR3.5 chỉ đạt đầy đủ khi bật tầng external hoặc Ollama thứ hai (cấu hình được: `base_url` riêng cho tầng fallback) |
| GPU 4 GB không giữ cả 7B và 3B → nạp model mỗi lần chuyển tầng (chậm) | Đo latency tầng fallback; `keep_alive` mặc định của Ollama; chấp nhận vì chỉ dùng khi primary lỗi |
| Model 3B trả lời kém, lẫn chữ Hán | Gate chặn câu không phải tiếng Việt (FR5.2-AC2); đo trước khi bật (mục 6) |
| Provider OpenAI-compatible khác nhau về `json_schema` | `structured_output_mode` theo tầng; kiểm schema sau khi nhận |
| Lộ API key provider | Key chỉ từ biến môi trường; `PIIMasker(secret_values=…)` che key trong log như API key hiện nay |

## 9. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| D-19 model dự phòng | `qwen2.5:3b` local; external tắt | |
| Chuyển tầng khi lỗi nội dung | Không (chỉ lỗi vận chuyển) | |
| LiteLLM | Không đưa vào repo; dùng giao thức OpenAI để trỏ tới LiteLLM Proxy nếu có | |

## 10. Bằng chứng khi xong

> Điền khi khối hoàn thành: `test/model_gateway/test_model_router.py`, `test/model_gateway/test_openai_compatible.py`, `test/api/test_fallback_e2e.py`, báo cáo `reports/sprint14/model_router_dev.md`, commit, dòng ma trận FR6.1, FR6.3, NFR3.5, NFR8.1.
