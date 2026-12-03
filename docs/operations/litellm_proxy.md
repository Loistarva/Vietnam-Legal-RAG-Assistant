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
