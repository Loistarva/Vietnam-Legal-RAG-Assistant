# Hướng dẫn cài đặt và chạy hệ thống trên máy mới (Windows)

Tài liệu này hướng dẫn dựng đầy đủ **Vietnam Legal RAG Assistant** trên bất kỳ máy Windows nào sau khi `git clone`, không phụ thuộc đường dẫn cố định theo máy (khác với [docs/demo_runbook.md](demo_runbook.md) vốn viết riêng cho máy demo).

Hệ thống hỗ trợ 3 chế độ chạy:
- **`cloud` (khuyên dùng):** Truy hồi cục bộ (Elasticsearch + Qdrant Server + BGE-M3 + Reranker) và sinh câu trả lời Hỏi đáp qua **LiteLLM Proxy → Gemini (`gemini-3.5-flash-lite`)**, tự dự phòng về Ollama (`qwen2.5:7b` → `qwen2.5:3b`) khi mất mạng hoặc hết hạn mức. Tùy chọn bật Gemini cho cả tab Tóm tắt bản án (`-CloudSummary`).
- **`local` (offline hoàn toàn):** Toàn bộ Hỏi đáp và Tóm tắt chạy cục bộ bằng Ollama (`qwen2.5:7b`).
- **`mock` (giả lập):** Không cần Docker, Elasticsearch, Qdrant hay LLM; dùng để kiểm tra giao diện và luồng API.

---

## 1. Yêu cầu cài sẵn

- **Git** và **Python 3.12+**
- **Docker Desktop** (để chạy Elasticsearch, Qdrant Server và LiteLLM Proxy)
- **Gemini API Key** miễn phí tại [Google AI Studio](https://aistudio.google.com/apikey) (cần cho chế độ `cloud` hoặc `-CloudSummary`)
- **Ollama** (tùy chọn cho chế độ `cloud`, bắt buộc cho chế độ `local` hoặc tóm tắt bản án offline): cài Ollama rồi kéo sẵn model dự phòng:
  ```powershell
  ollama pull qwen2.5:7b
  ollama pull qwen2.5:3b
  ```

> [!NOTE]
> Khuyến nghị **RAM ≥ 16 GB**. Nếu máy có GPU < 8 GB VRAM (ví dụ 4 GB), giữ mặc định `-EmbeddingDevice cpu` để tránh lỗi `CUDA out of memory` khi chạy song song BGE-M3 và Reranker.

---

## 2. Clone repo và cài thư viện Python

Chạy từ thư mục bạn muốn đặt dự án:

```powershell
git clone https://github.com/Loistarva/Vietnam-Legal-RAG-Assistant.git
cd Vietnam-Legal-RAG-Assistant

py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -r requirements-summarization.txt
```

---

## 3. Thiết lập dữ liệu & chỉ mục (chạy một lần)

Dữ liệu **Corpus v3** (`corpus_20261207_0490d2d4744a`, 592 văn bản / 46.915 đoạn) và snapshot Qdrant không lưu trực tiếp trong Git mà được phát hành trên GitHub Release [`corpus-v3-chunks-0490d2d4744a`](https://github.com/Loistarva/Vietnam-Legal-RAG-Assistant/releases/tag/corpus-v3-chunks-0490d2d4744a).

### Cách A (mặc định, nhanh ~2–3 phút, khuyên dùng): Tự động tải snapshot từ GitHub Release

Chỉ cần chạy đúng một lệnh — [scripts/setup_live.ps1](../scripts/setup_live.ps1) sẽ tự tải `chunks_v3.jsonl`, `parents.json`, `vietnam_legal_chunks_0490d2d4744a.snapshot` (~656 MB) và `vietnam_legal_chunks_0490d2d4744a_metadata.json` (kiểm tra SHA-256), bật Docker Elasticsearch + Qdrant Server, khôi phục Qdrant và dựng chỉ mục BM25:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\setup_live.ps1
```

*(Nếu đã tải sẵn 2 file Qdrant ở máy cục bộ, có thể truyền `-QdrantSnapshotPath <đường-dẫn>` và `-QdrantMetadataPath <đường-dẫn>` để không tải lại.)*

### Cách B (tự dựng hoàn toàn từ đầu, không dùng snapshot)

Nếu muốn tự embed lại 46.915 đoạn bằng `BAAI/bge-m3` rồi đồng bộ sang Qdrant Server (tốn khoảng 15–60 phút tùy CPU/GPU):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\setup_live.ps1 -BuildQdrantIndex
```

### Làm thủ công từng bước (nếu không dùng `setup_live.ps1`)

```powershell
# 1. Tải chunks_v3.jsonl và parents.json từ GitHub Release
python scripts/fetch_corpus_v3_staging.py --descriptor data/chunking_output_v3/release_20261207/chunks_asset.json

# 2. Khởi chạy Elasticsearch và Qdrant Server bằng Docker
docker compose up -d
docker compose -f deployment\qdrant\docker-compose.qdrant.yml up -d

# 3. Dựng chỉ mục BM25 (tự đọc retrieval/config.yaml -> bm25-0490d2d4744a)
python -c "from retrieval.build_bm25_index import build_bm25_index; print(build_bm25_index())"

# 4a. Tải snapshot + metadata từ GitHub Release và khôi phục vào Qdrant Server
curl.exe --fail --location -o data/indexes/snapshots/vietnam_legal_chunks_0490d2d4744a.snapshot `
  "https://github.com/Loistarva/Vietnam-Legal-RAG-Assistant/releases/download/corpus-v3-chunks-0490d2d4744a/vietnam_legal_chunks_0490d2d4744a.snapshot"
curl.exe --fail --location -o data/indexes/vietnam_legal_chunks_0490d2d4744a_metadata.json `
  "https://github.com/Loistarva/Vietnam-Legal-RAG-Assistant/releases/download/corpus-v3-chunks-0490d2d4744a/vietnam_legal_chunks_0490d2d4744a_metadata.json"
curl.exe --fail -X POST "http://127.0.0.1:6333/collections/vietnam_legal_chunks_0490d2d4744a/snapshots/upload?priority=snapshot" `
  -F "snapshot=@data/indexes/snapshots/vietnam_legal_chunks_0490d2d4744a.snapshot"

# 4b. Hoặc tự build + migrate sang Qdrant Server
python scripts/build_index.py --recreate
python deployment\qdrant\migrate_local_to_server.py `
  --source-path data/indexes/qdrant_storage `
  --url http://127.0.0.1:6333 `
  --collection vietnam_legal_chunks_0490d2d4744a `
  --expected-count 46915
```

---

## 4. Đặt `GEMINI_API_KEY` và khởi chạy Web + API

Lưu `GEMINI_API_KEY` vào biến môi trường User của Windows (chỉ làm một lần, **không** ghi vào file trong Git):

```powershell
[Environment]::SetEnvironmentVariable('GEMINI_API_KEY', '<your-gemini-api-key>', 'User')
```

Mở terminal mới (hoặc đặt `$env:GEMINI_API_KEY = "<your-gemini-api-key>"` trong phiên hiện tại), sau đó chạy [scripts/start_web.ps1](../scripts/start_web.ps1):

```powershell
# Chế độ chuẩn: Hỏi đáp qua Gemini Cloud (LiteLLM) + Tóm tắt bản án bằng Ollama local
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_web.ps1 -Mode cloud

# Chế độ nhanh nhẹ RAM: dùng Gemini Cloud cho CẢ Hỏi đáp lẫn Tóm tắt bản án (không cần Ollama 32k context)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_web.ps1 -Mode cloud -CloudSummary

# Chế độ offline 100%: chỉ dùng Ollama local (qwen2.5:7b)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_web.ps1 -Mode local

# Chế độ giả lập (mock): không cần Docker hay LLM
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_web.ps1 -Mode mock
```

Script `start_web.ps1` tự động:
- Sinh khóa nội bộ ngẫu nhiên (`LEGAL_RAG_API_KEYS`, `LEGAL_RAG_SESSION_HASH_KEY`, `LITELLM_MASTER_KEY`) trong bộ nhớ tiến trình nếu bạn chưa đặt sẵn — không lưu khóa xuống đĩa.
- Khởi động container Docker **LiteLLM Proxy** (`configs/litellm_config_cloud.yaml`, cổng `4000`) ở chế độ `cloud`.
- Mở **FastAPI** (`http://127.0.0.1:8000`, Swagger ở `/docs`) và **Streamlit** (`http://localhost:8501`) với cùng một API key nội bộ.

---

## 5. Thao tác trên giao diện Web

1. Mở trình duyệt tại **http://localhost:8501**.
2. Ở thanh bên mục **Kết nối**, đổi **Nguồn phản hồi** từ `Demo (mock)` sang **`API`** và giữ **Môi trường API = `Local`**.
   - `Local` là địa chỉ backend FastAPI đang chạy trên máy bạn (`http://127.0.0.1:8000`). Dù chọn `Local`, khi chạy `-Mode cloud` thì backend vẫn tự gọi **Gemini Cloud** qua LiteLLM Proxy.
   - Mục `Cloud` trên thanh bên chỉ dùng khi bạn trỏ UI tới một server FastAPI deploy từ xa (`LEGAL_RAG_CLOUD_API_URL`).
3. Câu hỏi đầu tiên sẽ mất thêm ~10–30 giây để nạp `BAAI/bge-m3` và `BAAI/bge-reranker-v2-m3`; các câu tiếp theo ở chế độ `cloud` thường trả về trong **2–5 giây**.

> [!WARNING]
> **Dữ liệu cá nhân & chế độ cloud:** Khi bật `-Mode cloud`, hệ thống tự che email, số điện thoại và số CCCD trước khi gửi prompt ra ngoài (`FR6.7`), nhưng bạn vẫn chỉ nên dùng câu hỏi và bản án mẫu (không tải bản án chứa thông tin cá nhân thật chưa ẩn danh).

---

## 6. Chạy nhanh Mock Mode thủ công (không dùng script)

Nếu chỉ muốn chạy chế độ giả lập bằng tay:
1. Tải trước `chunks_v3.jsonl` bằng bước 1 ở mục 3 (vì `MetadataFilterExtractor` đọc danh mục điều luật ngay cả ở chế độ `mock`).
2. Mở 2 terminal trong `.venv` và đặt **cùng một khóa nội bộ dài ≥ 16 ký tự**:

```powershell
# Terminal 1: API giả lập
$env:LEGAL_RAG_API_KEYS = "<your-api-key-min-16-chars>"
$env:LEGAL_RAG_PIPELINE_MODE = "mock"
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000

# Terminal 2: Streamlit nối vào API Local
$env:LEGAL_RAG_API_KEY = "<your-api-key-min-16-chars>"
python -m streamlit run frontend/streamlit_app.py
```

*(Nếu chỉ mở Streamlit ở chế độ **Demo (mock)** nội bộ mà không nối backend API thì không cần tải `chunks_v3.jsonl` và không cần đặt `LEGAL_RAG_API_KEY`.)*

---

## 7. Dừng dịch vụ và xử lý sự cố thường gặp

```powershell
# Dừng các container Docker khi không dùng nữa
docker rm -f vlra-litellm
docker compose down
docker compose -f deployment\qdrant\docker-compose.qdrant.yml down
```

| Hiện tượng | Nguyên nhân & cách xử lý |
|---|---|
| `Collection 'vietnam_legal_chunks_0490d2d4744a' không có file metadata` | Thiếu `data/indexes/vietnam_legal_chunks_0490d2d4744a_metadata.json`. Chép đúng file sidecar vào `data/indexes/` hoặc chạy `setup_live.ps1 -BuildQdrantIndex`. |
| `HTTP 401 AUTH_REQUIRED` khi hỏi trên Streamlit | `LEGAL_RAG_API_KEY` ở terminal Streamlit chưa khớp `LEGAL_RAG_API_KEYS` ở FastAPI (hoặc để trống). Dùng `scripts\start_web.ps1` để tự khớp hai khóa. |
| `CUDA error: out of memory` | Giữ `-EmbeddingDevice cpu` (mặc định của `start_web.ps1`). |
| Tóm tắt bản án báo `504 Gateway Timeout` | Tóm tắt bằng Ollama local dùng context 32.768 (~6,8 GB RAM) dễ bị swap trên máy 16 GB RAM. Đóng bớt ứng dụng nặng hoặc chạy lại với `scripts\start_web.ps1 -Mode cloud -CloudSummary`. |
| `LLM_UNAVAILABLE` ngay khi gửi câu hỏi | Container `vlra-litellm` chưa sẵn sàng hoặc `GEMINI_API_KEY` sai/chưa đặt. Kiểm tra `docker logs vlra-litellm` và `http://127.0.0.1:4000/health/liveliness`. |
