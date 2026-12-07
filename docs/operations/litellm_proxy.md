# LiteLLM Proxy (FR6.3, NFR3.5)

Proxy tùy chọn cho Production API. Lượt chạy official không đi qua proxy (`FR6.3-AC5`). Spec: `docs/feature_specs/FR6.3-model-router-fallback.md`.

## Chạy proxy

Cần Docker Desktop và Ollama trên máy host, có `qwen2.5:7b` (primary) và `qwen2.5:3b` (fallback). Ollama nghe ở `127.0.0.1:11434` là đủ; container gọi qua `host.docker.internal`.

Image `ghcr.io/berriai/litellm:v1.111.1` **từ chối khởi động khi `LITELLM_MASTER_KEY` rỗng**. Tạo key cho mỗi máy, không commit:

```powershell
$env:LITELLM_MASTER_KEY = "sk-" + -join ((1..32) | ForEach-Object { '{0:x2}' -f (Get-Random -Max 256) })
docker compose --profile litellm up -d litellm
curl.exe http://127.0.0.1:4000/health/liveliness   # 200 sau khoảng 40 s
```

`docker compose up -d` không có `--profile litellm` chỉ chạy Elasticsearch và không cần key.

## Nối API vào proxy

```powershell
$env:LEGAL_RAG_LITELLM_URL = "http://127.0.0.1:4000"
$env:LEGAL_RAG_LITELLM_API_KEY = $env:LITELLM_MASTER_KEY
```

Proxy trả alias (`legal-rag-primary`) trong body. Model thật nằm ở header `x-litellm-model-name`, số lần chuyển tầng ở `x-litellm-attempted-fallbacks`; `OpenAICompatibleGateway` đọc hai header này để gán `fallback_status` (`FR6.3-AC1`).

## Bài test live

Đặt thêm `$env:LEGAL_RAG_LITELLM_LIVE_TEST = "1"`.

- `FR6.3-AC8` (proxy bình thường ở cổng 4000): `python -m pytest -m live test/api/test_fallback_e2e.py::test_live_litellm_matches_native_qwen_on_dev30`. Khoảng 20–30 phút trên GPU 4 GB.
- `NFR3.5-AC1` cần proxy có primary hỏng. Chép `configs/litellm_config.yaml` ra ngoài repo, đổi `api_base` của `legal-rag-primary` thành một cổng đóng (ví dụ `http://host.docker.internal:11999`), rồi chạy container thứ hai ở cổng 4001:

  ```powershell
  docker run -d --name litellm-broken-primary -p 127.0.0.1:4001:4000 `
    -e LITELLM_MASTER_KEY=$env:LITELLM_MASTER_KEY -e OLLAMA_BASE_URL=http://host.docker.internal:11434 `
    -v <đường dẫn config đã sửa>:/app/config.yaml:ro ghcr.io/berriai/litellm:v1.111.1 --config /app/config.yaml --port 4000
  $env:LEGAL_RAG_LITELLM_URL = "http://127.0.0.1:4001"
  python -m pytest -m live test/api/test_fallback_e2e.py::test_live_litellm_proxy_fallback_returns_http_200_non_error
  ```

  Test đòi câu trả lời được gắn `fallback_status = "fallback"`. Chạy với proxy bình thường thì test này đỏ.

Không chạy hai bài cùng lúc: primary và fallback dùng chung một Ollama và một GPU.

## Tầng cloud (production và demo)

Đúng khối External Foundation Models trong `architecture/system_architecture.drawio`: Gemini (cloud chính) → Qwen 2.5 7B → Qwen 2.5 3B (offline). Cấu hình: `configs/litellm_config_cloud.yaml` (proxy) và `configs/litellm_client_cloud.yaml` (client). Lượt official không dùng tầng này: chúng gọi thẳng Qwen (`FR6.3-AC5`). Số liệu Run B và Test v2 vì vậy là số của Qwen.

Đo trên Dev v2 ngày 07/12 (`reports/litellm_cloud_dev_v2/README.md`): cùng bằng chứng trên 103 câu Positive, chuỗi cloud có Citation Recall 0,838 so với 0,790 của Qwen gọi thẳng (Gate PASS 102/103 so với 103/103), BO-04 đúng 47/60 so với 39/60, và sinh mỗi câu khoảng 1,4 s thay vì 33 s. Tech lead quyết định dùng chuỗi này cho API production và demo; không đặt ba biến `LEGAL_RAG_LITELLM_*` thì API vẫn gọi thẳng Qwen.

**Key.** Lấy key Gemini miễn phí ở Google AI Studio (`aistudio.google.com/apikey`), không bật billing. Đặt vào biến môi trường User, không ghi vào repo:

```powershell
[Environment]::SetEnvironmentVariable('GEMINI_API_KEY', '<key>', 'User')
```

**Chạy proxy không cần Docker.** Cài một lần vào `C:\tools\litellm` (Python 3.12, cùng phiên bản với image):

```powershell
py -3.12 -m venv C:\tools\litellm\venv
C:\tools\litellm\venv\Scripts\python.exe -m pip install "litellm[proxy]==1.111.1"
powershell -NoProfile -File deployment\litellm\start_proxy.ps1 -Config configs\litellm_config_cloud.yaml
```

Script nạp `GEMINI_API_KEY` từ biến User vào tiến trình proxy, đặt `OLLAMA_BASE_URL=http://127.0.0.1:11434`, và tạo master key một lần ở `C:\tools\litellm\master_key.txt`. Proxy sẵn sàng sau khoảng 30 s.

**Nối API vào proxy:**

```powershell
$env:LEGAL_RAG_LITELLM_URL = "http://127.0.0.1:4000"
$env:LEGAL_RAG_LITELLM_API_KEY = (Get-Content C:\tools\litellm\master_key.txt -Raw).Trim()
$env:LEGAL_RAG_LITELLM_CLIENT_CONFIG = "configs/litellm_client_cloud.yaml"
```

**Hành vi:**
- Prompt được che email, số điện thoại, số CCCD trước khi rời máy (`external_fallback_enabled: true`, FR6.7). Ở gói miễn phí, Google được dùng dữ liệu gửi lên; khi demo không nhập dữ liệu cá nhân thật.
- Gemini lỗi (503 quá tải, 429 hết hạn mức, quá 45 s) thì proxy chuyển sang Qwen 7B, rồi Qwen 3B. Bản ghi RAG và log sự kiện ghi `fallback_status = "fallback"` cùng tên model thật (`ollama_chat/qwen2.5:7b`); response `/ask` không có hai trường này.
- Model: `gemini-3.5-flash-lite`. Ngày 07/12, key mới không còn dùng được `gemini-2.5-flash`, còn `gemini-3.5-flash` và `gemini-3.8-flash` báo 503 quá tải.
- Tầng cloud bỏ `temperature` (`drop_params`): LiteLLM không cho gửi `temperature` tới Gemini 3.x, nên tầng này không tất định. Hai tầng Qwen vẫn dùng `temperature` 0.
- Header `x-litellm-response-cost` ghi giá niêm yết của Gemini; gói miễn phí không tính tiền.
