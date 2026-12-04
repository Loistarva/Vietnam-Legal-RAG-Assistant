# Feature spec: Model Gateway qua LiteLLM Proxy (Docker), fallback nhiều tầng và chi phí

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR6.1 (phần GĐ3: nhiều provider, giao diện tương thích OpenAI), FR6.3, NFR3.5, NFR8.1; ràng buộc FR6.4, FR6.6, FR6.7, FR6.8, NFR3.4, NFR4.1 |
| Khối trên sơ đồ | **Model Gateway (LiteLLM Proxy)** → OpenAI-Compatible Interface → Prompt Cache → Model Router → Primary / Fallback / Local Offline → Exception Detector & User Notifier; Latency & Token Cost Metrics |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | Ready (chốt D-19: dùng **LiteLLM Proxy gốc qua Docker**, không tự code router giả) |
| Sprint dự kiến | GĐ3 (01–13/12), đợt 1 (02–04/12/2026) |
| Owner code | `model_gateway/openai_compatible.py` (mới, ~100 dòng, Dev 5; không sửa logic cốt lõi `model_gateway/llm_gateway.py` của Dev 3), `docker-compose.yml` + `configs/litellm_config.yaml` |

## 1. Mục tiêu

Hiện `model_gateway/llm_gateway.py::QwenGateway` của Dev 3 chỉ gọi thẳng Ollama `/api/generate` tới đúng một model (`qwen2.5:7b`, `fallback_locked = true`). Khi Ollama chậm/sập hoặc muốn dùng model cloud làm Primary với `qwen2.5:7b` làm Local Offline Fallback, hệ thống chưa có cơ chế định tuyến và dự phòng.

Thay vì tự viết lại một bộ Model Router + Cascading Fallback + bảng giá token bằng Python ("LiteLLM giả"), spec này dùng **LiteLLM Proxy gốc** (container Docker chính chủ `ghcr.io/berriai/litellm`, đúng khối `Model Gateway (LiteLLM Proxy)` trên sơ đồ) cùng một HTTP client chuẩn OpenAI mỏng (`model_gateway/openai_compatible.py`, ~100 dòng, dùng `requests` có sẵn — **0 Python dependency mới** vào `requirements.txt`). `QwenGateway` của Dev 3 được giữ nguyên cho **Official Benchmark Run** (`NFR4.2`, cần `model_digest`, `ollama_version`, 4 mốc duration của Ollama) và chế độ dev local không bật Docker LiteLLM.

## 2. Phạm vi

- **Làm:**
  - Service `litellm` trong `docker-compose.yml` (cạnh `elasticsearch`) và file cấu hình `configs/litellm_config.yaml` khai báo `model_list` (Primary → Fallback → Local Offline), `fallbacks`, `num_retries`, `request_timeout`, `allowed_fails` / `cooldown_time`.
  - Client mỏng `model_gateway/openai_compatible.py::OpenAICompatibleGateway` hiện thực Protocol `ModelGateway` / `Generator`: gửi `POST {base_url}/v1/chat/completions`, che PII bằng `PIIMasker` trước khi gửi khi `external_fallback_enabled = true`, dùng chung hàm phân tích JSON có cấu trúc từ `model_gateway/llm_gateway.py` (tách helper dùng chung, không viết parser thứ hai), đọc model thực trả về + token usage + chi phí (`x-litellm-response-cost` hoặc đơn giá cấu hình).
  - Wiring trong `orchestration/wiring.py`: khi có biến môi trường `LEGAL_RAG_LITELLM_URL` (Production API) → dùng `OpenAICompatibleGateway`; khi không đặt (hoặc Official Run) → giữ nguyên `QwenGateway` (Ollama native).
- **Không làm:**
  - Cài `litellm` Python SDK vào `requirements.txt` (kéo ~50 package, rủi ro vỡ CI Python 3.14).
  - Tự code vòng lặp cascading fallback, retry backoff nhiều tầng, hay bộ đếm ngân sách phân tán trên Redis trong Python (LiteLLM Proxy tự xử lý).
  - Đổi model hoặc tham số của lượt official (`QwenGateway` giữ nguyên, `fallback_locked = true`).
  - Stream token ra UI (Gate vẫn nhận đầu ra đầy đủ trước khi phát, FR5.1).

## 3. Thiết kế

### 3.1. Kiến trúc và luồng

```text
Production API (LEGAL_RAG_LITELLM_URL đặt)
  RAGPipeline._generate(...)
    → OpenAICompatibleGateway.generate(...)           # model_gateway/openai_compatible.py (~100 dòng)
         1. Nếu external_fallback_enabled=true → PIIMasker.mask_text(prompt)
         2. POST {base_url}/v1/chat/completions
              (model = configured_alias, response_format = json_schema/json_object, temperature, max_tokens)
         3. Parse JSON bằng shared helper từ llm_gateway.py → LLMResponse
              - model = header x-litellm-model-name nếu có (model thực tế LiteLLM đã dùng),
                không thì resp["model"]. LiteLLM 1.111.1 trả alias trong body, model thật trong header.
              - fallback_status: header x-litellm-attempted-fallbacks > 0 → "fallback"; không thì chuẩn hóa
                model (bỏ tiền tố provider "ollama/", "ollama_chat/", …) rồi "none" nếu == primary_model_name,
                "unknown" nếu chỉ có alias (không biết tầng nào đã chạy), còn lại "fallback";
                model rỗng/thiếu → "unknown" (không ghi Answer Cache, như "fallback")
              - cost_usd = header x-litellm-response-cost (hoặc tính theo token_usage × đơn giá cấu hình; local = 0.0)
              - Ollama durations (load/prompt_eval/eval/ttft_model_ms) = None (đúng FR6.6-AC2)
         4. Lỗi vận chuyển (timeout/504 → LLM_TIMEOUT; 429/502/503/connection error → LLM_UNAVAILABLE)
              → raise GatewayExecutionError(..., retryable=True)   # FR6.4

Official Run / Local không dùng Docker LiteLLM (LEGAL_RAG_LITELLM_URL trống)
  RAGPipeline._generate(...) → QwenGateway.generate(...)           # giữ nguyên 100% code Dev 3
```

### 3.2. Cấu hình LiteLLM Proxy (`configs/litellm_config.yaml` + `docker-compose.yml`)

```yaml
# Image: ghcr.io/berriai/litellm:<tag cố định> (không dùng latest); tag + digest ghi trong docker-compose.yml và báo cáo
model_list:
  - model_name: legal-rag-primary
    litellm_params:
      model: ollama_chat/qwen2.5:7b                 # /api/chat, 1 message user: cùng chuỗi token với QwenGateway /api/generate
                                                    # (ollama/ chèn "### User:" vào đầu prompt, xem mục 8)
      api_base: os.environ/OLLAMA_BASE_URL          # mặc định http://host.docker.internal:11434
      timeout: 150
      # Tham số sinh = model_gateway/config/local_qwen.yaml (local_qwen_v1.1); thiếu là Ollama dùng mặc định
      num_ctx: 8192                                 # mặc định của Ollama nhỏ hơn → prompt 5 evidence bị cắt không báo
      num_predict: 1024
      temperature: 0.0
      repeat_penalty: 1.0                           # 1.15 từng gây câu trả lời tiếng Trung (PR #45)
  - model_name: legal-rag-fallback
    litellm_params:
      model: ollama_chat/qwen2.5:3b
      api_base: os.environ/OLLAMA_BASE_URL
      timeout: 90
      num_ctx: 8192
      num_predict: 1024
      temperature: 0.0
      repeat_penalty: 1.0
  # Ví dụ tầng cloud (chỉ kích hoạt khi cung cấp key qua env; khi bật thì đặt external_fallback_enabled=true ở app):
  # - model_name: legal-rag-cloud
  #   litellm_params:
  #     model: gemini/gemini-2.5-flash
  #     api_key: os.environ/GEMINI_API_KEY
  #     timeout: 30

router_settings:
  routing_strategy: simple-shuffle
  num_retries: 0            # lần thử lại duy nhất là chuyển tầng (fallbacks); giữ tổng thời gian có giới hạn (FR6.3)
  allowed_fails: 2
  cooldown_time: 60
  fallbacks:
    - legal-rag-primary: ["legal-rag-fallback"]
```

- **Tránh double-retry:** `OpenAICompatibleGateway` chỉ gọi HTTP **1 lần** (`max_retries = 0` ở client Python) vì LiteLLM Proxy đã điều phối `fallbacks` nội bộ.
- **Ngân sách thời gian:** client phải chờ đủ cho mọi tầng: `timeout_seconds (client) ≥ Σ_tầng timeout × (1 + num_retries) + 15 s`. Với cấu hình trên: 150 + 90 + 15 = 255 → client 260 s. Primary 150 s vì p95 toàn pipeline live hiện là 103 s (`reports/week12/nfr21_ttfb.md`); đặt 120 s sẽ đẩy nhiều câu chậm nhưng bình thường sang fallback. Đổi bất kỳ timeout nào thì tính lại theo công thức (kiểm bằng `FR6.3-AC7`).
- **Tham số sinh ngang `QwenGateway`:** mọi tầng Ollama mang `num_ctx`, `num_predict`, `temperature`, `repeat_penalty` lấy từ `model_gateway/config/local_qwen.yaml`; client gửi `temperature` và `max_tokens` bằng đúng các giá trị đó. Đổi `local_qwen.yaml` thì đổi `litellm_config.yaml` cùng commit (kiểm bằng `FR6.3-AC6`). Đường Production đi qua LiteLLM khác đường đã đo KPI (`QwenGateway`), nên phải có số đo ngang bằng (`FR6.3-AC8`) trước khi bật `LEGAL_RAG_LITELLM_URL` cho demo.
- **Lỗi nội dung không kích hoạt fallback:** JSON hỏng (`parse_status = invalid_json`), bị cắt (`done_reason = length`), hay lẫn ký tự Hán vẫn trả HTTP 200 từ LiteLLM → Grounding Gate xử lý theo FR5.2 và Regeneration theo FR5.6. Chỉ lỗi vận chuyển/provider (HTTP 429, 502, 503, 504, timeout, mất kết nối) mới kích hoạt fallback trên LiteLLM Proxy.
- **Tương thích `response_format`:** Mặc định gửi `{"type": "json_schema", "json_schema": {"name": <schema_name>, "schema": <schema>, "strict": true}}`; cho phép cấu hình `structured_output_mode: json_object` với provider không hỗ trợ `json_schema` (client vẫn validate JSON sau khi nhận bằng `StructuredRAGOutput`).

### 3.3. Che PII khi có provider bên ngoài (FR6.7, NFR3.4)

- Do LiteLLM Proxy tự điều phối chuyển tầng phía sau một alias, `OpenAICompatibleGateway` có cờ cấu hình `external_fallback_enabled` (mặc định `false` khi tất cả tầng trong `litellm_config.yaml` là Ollama local; bắt buộc đặt `true` khi khai báo bất kỳ tầng cloud nào).
- Khi `external_fallback_enabled = true`: **luôn** chạy `prompt = PIIMasker(secret_values=…).mask_text(prompt)` trước khi gửi tới LiteLLM Proxy và ghi `llm.pii_masked = true` trong trace. Câu trả lời pháp lý không cần email/SĐT/CCCD thật của người hỏi nên vừa đơn giản vừa bảo đảm 0 rò rỉ PII.

### 3.4. Chi phí và log (NFR8.1, FR6.6)

- `OpenAICompatibleGateway` đọc chi phí thực từ header `x-litellm-response-cost` của LiteLLM Proxy (nếu có); nếu không có thì tính theo `token_usage` × đơn giá cấu hình (tầng local = `0.0`).
- Ghi `retrieval_trace.llm.cost_usd`, `retrieval_trace.llm.provider = "litellm"`, `retrieval_trace.llm.pii_masked`, `retrieval_trace.llm.fallback_status`; log stage `llm` sự kiện `generation_finished` thêm `cost_usd`, `fallback_status` (thêm vào `SAFE_METADATA_KEYS`).
- Giới hạn ngân sách ngày (`NFR8.1`) khi dùng provider trả phí được cấu hình trực tiếp trên LiteLLM Proxy (`max_budget` / `budget_duration: 1d` trong `litellm_config.yaml`), không tự code bộ đếm phân tán trên Redis trong Python.

## 4. Tham số

| Tham số | Giá trị mặc định | File / Biến môi trường | Lý do chọn |
| --- | --- | --- | --- |
| `LEGAL_RAG_LITELLM_URL` | trống (dùng `QwenGateway` trực tiếp) | biến môi trường | Không buộc 4 dev khác phải bật Docker LiteLLM khi dev local |
| `LEGAL_RAG_LITELLM_API_KEY` | trống (gửi `Bearer` nếu có) | biến môi trường | NFR3.3: không hardcode key. Khi dùng proxy thì bắt buộc, bằng `LITELLM_MASTER_KEY` của container: image 1.111.1 từ chối khởi động khi key rỗng |
| `model_alias` | `legal-rag-primary` | `configs/litellm_client.yaml` (mới) | Khớp `model_name` trong `configs/litellm_config.yaml` |
| `primary_model_name` | `qwen2.5:7b` | như trên | So với model thực tế (header `x-litellm-model-name`, không có thì `resp["model"]`) để gán `fallback_status` |
| `timeout_seconds` | 260 | như trên | Công thức ngân sách thời gian ở mục 3.2 (150 + 90 + 15) |
| `structured_output_mode` | `json_schema` | như trên | Có thể chuyển sang `json_object` tùy provider |
| `external_fallback_enabled` | `false` | như trên | Bật `PIIMasker` trước khi gọi LiteLLM khi có tầng cloud |

## 5. Tiêu chí chấp nhận

- **FR6.1-AC2** Given `OpenAICompatibleGateway` với máy chủ giả trả JSON chuẩn `/v1/chat/completions`, When `generate` với `structured_output = True`, Then request có `response_format.type = json_schema` với schema `StructuredRAGOutput` của `schema_version` hiện hành, trả `LLMResponse` với `answer`, `evidence_indices`, `token_usage`, `model`, `done_reason` đúng, các mốc thời gian Ollama không có để `None` (FR6.6-AC2); ngoài `model_gateway/` không module nào gọi HTTP tới provider (FR6.1-AC1 vẫn đạt, `test/model_gateway/test_provider_isolation.py`).
- **FR6.3-AC1** Given máy chủ LiteLLM giả trả `model = "qwen2.5:3b"` hoặc `"ollama/qwen2.5:3b"` (khác `primary_model_name = "qwen2.5:7b"`), Then `LLMResponse.model` giữ nguyên chuỗi máy chủ trả, `fallback_status = "fallback"`; Given `"ollama/qwen2.5:7b"`, Then `fallback_status = "none"`; Given `model` rỗng hoặc thiếu, Then `fallback_status = "unknown"`. Given body trả alias `"legal-rag-primary"` kèm header `x-litellm-model-name`, Then `LLMResponse.model` lấy theo header và `fallback_status` theo quy tắc trên; header `x-litellm-attempted-fallbacks` > 0 luôn cho `"fallback"`; Given chỉ có alias, không có header, Then `fallback_status = "unknown"`. Với mọi giá trị khác `"none"`, phản hồi vẫn đi qua Grounding Gate như bình thường và **không** được ghi vào Answer Cache (spec FR2.9-AC4).
- **FR6.3-AC2** Given máy chủ giả trả HTTP 200 nhưng nội dung JSON hỏng (`parse_status = invalid_json`), Then client không retry HTTP, Gate kết luận `FAIL` (`JSON_INVALID`) theo FR5.2.
- **FR6.3-AC3** Given máy chủ giả trả HTTP 400/401 (lỗi cấu hình/xác thực), Then ném `GatewayExecutionError(error_code="INTERNAL_ERROR", retryable=False)`; Given HTTP 429/502/503 hoặc lỗi kết nối, Then ném `GatewayExecutionError(error_code="LLM_UNAVAILABLE", retryable=True)`; Given timeout hoặc HTTP 504, Then ném `GatewayExecutionError(error_code="LLM_TIMEOUT", retryable=True)`.
- **FR6.3-AC4** Given mọi tầng lỗi trên LiteLLM Proxy và API nhận `LLM_UNAVAILABLE`/`LLM_TIMEOUT`, Then `status = ERROR`, `error.retryable = true`, HTTP 503/504 (FR6.4-AC1), thông báo cố định tiếng Việt (không lộ URL/key/tên tầng).
- **FR6.3-AC5** Given `scripts/run_rag_batch.py` chạy chế độ official (`official=True` hoặc `--allow-test-split`), Then luôn dùng `QwenGateway` native với `fallback_locked = true` kể cả khi môi trường có đặt `LEGAL_RAG_LITELLM_URL` (FR6.7, NFR4.1).
- **FR6.3-AC6** (test cấu hình, không cần Docker) Mọi tầng Ollama trong `configs/litellm_config.yaml` dùng provider `ollama_chat/…` (không dùng `ollama/…`), có ít nhất 2 tầng, và mỗi tầng có `num_ctx`, `num_predict`, `temperature`, `repeat_penalty` bằng giá trị trong `model_gateway/config/local_qwen.yaml`; `configs/litellm_client.yaml` gửi `temperature` và `max_tokens` bằng cùng giá trị; image LiteLLM trong `docker-compose.yml` có tag cố định (không `latest`, không thiếu tag).
- **FR6.3-AC7** (test cấu hình) `timeout_seconds` của client ≥ Σ_tầng `timeout` × (1 + `num_retries`) + 15 s tính từ `configs/litellm_config.yaml`; đổi một timeout mà không đổi client thì test đỏ.
- **FR6.3-AC8** (`@pytest.mark.live`, đo ngang bằng) Given 10 câu Dev30 cố định, cùng prompt, `temperature = 0`, When sinh qua `QwenGateway` và qua `OpenAICompatibleGateway` → LiteLLM Proxy (primary), Then cùng `status` Gate và cùng `evidence_indices` ở ≥ 9/10 câu, không câu nào bị cắt (`done_reason != "length"` khi đường `QwenGateway` không bị cắt), không câu nào không phải tiếng Việt; chênh lệch câu chữ ghi vào báo cáo. Chưa đạt thì giữ `LEGAL_RAG_LITELLM_URL` trống cho demo và ghi vào báo cáo.
- **FR6.7-AC2** Given `external_fallback_enabled = true` và câu hỏi chứa email + số điện thoại, Then prompt gửi tới máy chủ LiteLLM giả chứa `[REDACTED_EMAIL]`, `[REDACTED_PHONE]` và không chứa giá trị gốc; với `external_fallback_enabled = false`, prompt gửi nguyên văn.
- **NFR3.5-AC1** Given bài test live (`@pytest.mark.live`) với LiteLLM Proxy Docker trỏ primary sang cổng lỗi và fallback sang `ollama_chat/qwen2.5:3b` (hoặc cloud), When gọi `/api/v1/ask`, Then HTTP 200, `status` theo Gate (SUCCESS/ABSTAIN), không phải ERROR, và sự kiện `generation_finished` ghi `fallback_status = "fallback"`. Cách dựng proxy primary hỏng: `docs/operations/litellm_proxy.md`.
- **NFR8.1-AC1** Given máy chủ LiteLLM giả trả header `x-litellm-response-cost: 0.00175`, Then `retrieval_trace.llm.cost_usd == 0.00175`; khi không có header và tầng local, `cost_usd == 0.0`.

## 6. Cách đo

| Chỉ số | Tập dữ liệu | Cách tính | Ngưỡng đạt |
| --- | --- | --- | --- |
| Ngang bằng đường Production (`FR6.3-AC8`) | 10 câu Dev30 cố định (ghi ID vào báo cáo) | so `status`, `evidence_indices`, `done_reason`, ngôn ngữ giữa `QwenGateway` và LiteLLM primary | ≥ 9/10 cùng `status` + `evidence_indices` |
| NFR3.5 thực (`@pytest.mark.live`) | 10 câu Dev30 qua LiteLLM Proxy Docker (tắt primary bằng cách trỏ primary sang cổng đóng) | số câu trả lời (không ERROR) qua tầng fallback | 10/10 |
| NFR3.5 khi primary treo (`@pytest.mark.live`) | 3 câu Dev30, primary trỏ tới máy chủ giả nhận kết nối nhưng không trả lời | thời gian tới phản hồi; phản hồi đến từ fallback, không phải `LLM_TIMEOUT` ở client | 3/3, mỗi câu < `timeout_seconds` client; ghi chuỗi `model` và header của proxy thực tế để xác nhận cách nhận biết fallback ở `FR6.3-AC1` |
| Chất lượng tầng fallback | Dev-45 với `qwen2.5:3b` hoặc tầng cloud | Gate PASS rate, câu không phải tiếng Việt, Citation Precision | ghi lại trong `reports/sprint14/litellm_dev.md` |

## 7. Ảnh hưởng tới phần đã có

- `model_gateway/llm_gateway.py` (Dev 3): chỉ tách hàm parse JSON `StructuredRAGOutput` hiện có thành helper công khai để `openai_compatible.py` tái sử dụng; không thay đổi chữ ký hay hành vi `QwenGateway`.
- `docker-compose.yml`: thêm service `litellm` tùy chọn (hoặc profile `litellm`) cạnh `elasticsearch`.
- Chạy lại: FR6.1-AC1, FR6.2, FR6.4, FR6.6, FR6.7, NFR4.1, NFR4.2, `test/model_gateway/`, `test/api/test_error_mapping.py`.

## 8. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Primary và fallback cùng dùng một tiến trình Ollama trên máy dev → sập cùng nhau | Ghi rõ trong báo cáo; NFR3.5 đầy đủ khi bật tầng cloud (kèm `external_fallback_enabled = true`) hoặc tiến trình Ollama thứ hai |
| Lộ API key trong log hoặc lỗi | Key chỉ truyền qua biến môi trường; `PIIMasker(secret_values=…)` che key; `_sanitize_error_message` lọc credentials |
| Khác biệt `json_schema` giữa các provider sau LiteLLM | Cấu hình `structured_output_mode: json_object` khi cần; client luôn kiểm schema bằng `StructuredRAGOutput` |
| Đường Production (LiteLLM) cho câu trả lời khác đường đã đo KPI (`QwenGateway`): LiteLLM dựng prompt từ `messages`, tham số sinh thiếu hoặc lệch | Tham số sinh ghi tường minh ở mọi tầng (`FR6.3-AC6`); đo ngang bằng `FR6.3-AC8` trước khi bật cho demo; nếu `ollama/` lệch nhiều thì thử `ollama_chat/` và đo lại, ghi lựa chọn vào báo cáo. Đã xảy ra (03/12): `ollama/` chèn `### User:` vào đầu prompt (thêm 3 token), AC8 đạt 8/10; `ollama_chat/` cho đúng số token như `QwenGateway`, nên chốt `ollama_chat/` (`FR6.3-AC6`) |
| Chuỗi `model` proxy trả khác nhau giữa các phiên bản (có/không tiền tố provider, hoặc trả alias) | Chuẩn hóa tiền tố (`FR6.3-AC1`); ghim tag image; bài live "primary treo" ghi giá trị thực tế. Đã xảy ra (03/12): tag 1.111.1 trả alias trong body, nên client đọc header `x-litellm-model-name` và `x-litellm-attempted-fallbacks`, AC1 đã sửa |
| Giới hạn ngân sách (`max_budget`) của proxy có thể cần database để theo dõi chi tiêu (chưa kiểm trên tag đã ghim) | Trong GĐ3 mọi tầng là Ollama local, chi phí 0, nên chưa bật ngân sách. Trước khi thêm tầng cloud: kiểm bằng bài live rằng ngân sách chặn được trên tag đã ghim; không chặn được thì không bật tầng cloud |

## 9. Quyết định đã chốt

| Câu hỏi | Phương án chốt | Kết quả |
| --- | --- | --- |
| D-19: Kiến trúc Model Router | **LiteLLM Proxy gốc (Docker)** + `model_gateway/openai_compatible.py` (~100 dòng); không cài `litellm` Python SDK vào `requirements.txt` | **Đã chốt** |
| Official Run | Giữ nguyên `QwenGateway` (Ollama native) để bảo toàn `model_digest`, `ollama_version`, 4 mốc duration | **Đã chốt** |
| Che PII với LiteLLM | Luôn che bằng `PIIMasker` khi `external_fallback_enabled = true` | **Đã chốt** |

## 10. Bằng chứng khi xong

> Điền khi khối hoàn thành: `model_gateway/openai_compatible.py`, `configs/litellm_config.yaml`, `configs/litellm_client.yaml`, `docker-compose.yml`, `test/model_gateway/test_openai_compatible.py`, `test/api/test_fallback_e2e.py`, báo cáo `reports/sprint14/litellm_dev.md`, commit, dòng ma trận FR6.1, FR6.3, NFR3.5, NFR8.1.
