# Vietnam Legal RAG Assistant

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)](docs/api.md)
[![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B?logo=streamlit&logoColor=white)](frontend/streamlit_app.py)
[![Retrieval](https://img.shields.io/badge/Retrieval-Elasticsearch%20%2B%20Qdrant-6A5ACD)](retrieval/config.yaml)
[![LLM](https://img.shields.io/badge/LLM-Ollama%20%2F%20LiteLLM-111827)](docs/operations/litellm_proxy.md)
[![Corpus](https://img.shields.io/badge/Corpus%20v3-592%20v%C4%83n%20b%E1%BA%A3n%20%C2%B7%2046.915%20%C4%91o%E1%BA%A1n-2563EB)](reports/corpus_releases/corpus_20261207_0490d2d4744a_known_issues.md)

Hệ thống hỏi đáp và tóm tắt bản án dựa trên văn bản quy phạm pháp luật Việt Nam (trọng tâm **Hôn nhân & Gia đình** và các lĩnh vực liên quan nhóm G1–G3). Hệ thống tích hợp định tuyến ý định, truy hồi lai có lọc hiệu lực theo ngày (`as_of_date`), trích dẫn đến cấp Điều/Khoản/Điểm và chốt chặn **Grounding Gate** kiểm định mọi câu trả lời trước khi hiển thị.

[Tính năng](#tính-năng-chính) · [Kiến trúc 6 tầng](#kiến-trúc-hệ-thống) · [Chạy nhanh](#chạy-nhanh-quickstart) · [Ví dụ sử dụng](#ví-dụ-sử-dụng) · [LLM Backends](#llm-backends-và-mô-hình-vận-hành) · [Kết quả đánh giá](#kết-quả-đánh-giá) · [Cấu trúc dự án](#cấu-trúc-dự-án) · [Tài liệu](#tài-liệu)

---

## Tính năng chính

### Kho văn bản pháp luật có cấu trúc & hiệu lực theo ngày
- Lưu trữ theo cây phân cấp 4 tầng (`Document → Article → Clause → Chunk`), giữ toàn vẹn quan hệ cha–con giữa Điều và Khoản/Điểm.
- **Corpus v3** (`corpus_20261207_0490d2d4744a`): **592 văn bản**, **46.915 đoạn** thuộc nhóm lĩnh vực G1–G3.
- Mọi bước lọc, khóa cache và log đều gắn `as_of_date` nhằm tránh trích dẫn điều luật đã hết hiệu lực hoặc chưa có hiệu lực.

### Truy hồi lai (Hybrid Retrieval) & Neural Reranking
- Tìm kiếm song song từ khóa **BM25** (Elasticsearch) và ngữ nghĩa **Dense `BAAI/bge-m3`** (Qdrant).
- Hợp nhất thứ hạng bằng **RRF** (`k = 60`, Top-50), chấm lại bằng Cross-Encoder **`BAAI/bge-reranker-v2-m3`**.
- Lọc ngưỡng tin cậy (**Confidence Filter** `conf_v3_20261204`), đa dạng hóa bằng **MMR** (`λ = 0.8`) và khôi phục toàn văn điều luật cha (**Parent-Context Resolver**).

### Định tuyến ý định & Chốt chặn Grounding Gate
- **Router v6.1** tách câu trò chuyện thường (Fast-Path), câu trong phạm vi và câu ngoài phạm vi pháp lý trước khi gọi LLM.
- Tự động chuẩn bị câu hỏi (cắt lệnh chèn, tách vế phép tính) và thử lại theo vế khi điểm truy hồi thấp.
- **Grounding Gate** kiểm tra tính hợp lệ của từng trích dẫn và định dạng phản hồi; phân tách rõ 4 trạng thái `SUCCESS`, `NEEDS_CLARIFICATION`, `ABSTAIN`, `ERROR` — câu trả lời không vượt qua Gate không bao giờ được gửi tới người dùng.

### Tóm tắt bản án HNGĐ có kiểm chứng nguồn
- Phân hệ độc lập (`/api/v1/summarize`) hỗ trợ bản án định dạng PDF (có text layer) và TXT UTF-8.
- Tách mục bản án, trích xuất dữ kiện có cấu trúc (`FactLedger`), đối chiếu vị trí trích dẫn gốc, kiểm tra chất lượng đa tầng (**ChecklistQA**) và chốt phát hành (**ReleaseGate**).

### Tầng LLM linh hoạt (Local & Cloud Fallback)
- Chạy hoàn toàn cục bộ với **Ollama** (`qwen2.5:7b` / `qwen2.5:3b`) không yêu cầu API key bên ngoài.
- Hỗ trợ tầng cloud dự phòng qua **LiteLLM Proxy** theo chuỗi `Gemini → Qwen 7B → Qwen 3B`.

---

## Kiến trúc hệ thống

Hệ thống được thiết kế theo **6 tầng kiến trúc chính**, đi kèm phân hệ giám sát xuyên suốt (**Evaluation & Logging**) và phân hệ tóm tắt bản án độc lập (**Summarization**). Chi tiết đầy đủ xem tại [sơ đồ kiến trúc](architecture/system_architecture.drawio) và [SRS mục 2](docs/SRS.md#2-kiến-trúc-tổng-thể).

1. **Web UI** — Giao diện Streamlit cho phép hỏi đáp theo ngày hiệu lực, đối chiếu toàn văn điều luật trích dẫn và chạy tóm tắt bản án nền.
2. **API** — FastAPI Gateway (REST & SSE streaming), API Key Guard, Rate Limiter, Semantic/Reranker Cache và Session & History Manager.
3. **Agent** — Heuristic Fast-Path, General Chat, Router v6.1 (SuperRouter), chuẩn bị câu hỏi, Context Aggregator và Active Clarification.
4. **Retrieval** — Metadata & Temporal Pre-filter (`as_of_date`), Hybrid BM25 + BGE-M3, RRF (Top-50), Cross-Encoder Reranker, Confidence Filter + MMR và Parent-Context Resolver.
5. **Knowledge Base** — Pipeline nạp kho offline: Parser văn bản pháp luật, NLP & Chunking cha–con, đánh chỉ mục song song vào Elasticsearch và Qdrant.
6. **LLM** — Citation & Context Prompt Builder (`v1.4_controlled_rag`), Model Gateway (Ollama / LiteLLM), **Grounding Gate** và Policy Abstention.

```mermaid
flowchart TB
    subgraph L1["1. Web UI"]
        UI["Streamlit UI (Hỏi đáp · Đối chiếu căn cứ · Tóm tắt bản án)"]
    end

    subgraph L2["2. API"]
        GW["FastAPI Gateway · API Key Guard · Rate Limiter"]
        CS["Semantic & Reranker Cache · Session & History"]
        GW --> CS
    end

    subgraph L3["3. Agent"]
        FP["Heuristic Fast-Path & General Chat"]
        RT["Router v6.1 · Query Preparation · Active Clarification"]
        CA["Context Aggregator"]
    end

    subgraph L4["4. Retrieval"]
        PF["Metadata & Temporal Pre-filter (as_of_date)"]
        HYB["BM25 + Dense BGE-M3 → RRF (Top-50)"]
        RR["bge-reranker-v2-m3 → Confidence Filter + MMR"]
        PC["Parent-Context Resolver"]
        PF --> HYB --> RR --> PC
    end

    subgraph L5["5. Knowledge Base (Offline Build)"]
        KB["Parser → Chunking cha–con → Elasticsearch & Qdrant"]
    end

    subgraph L6["6. LLM"]
        PB["Citation & Context Prompt Builder"]
        MG["Model Gateway: Ollama (Qwen) / LiteLLM (Gemini → Qwen)"]
        GG["Grounding Gate & Policy Abstention"]
        PB --> MG --> GG
    end

    subgraph EXT["Mở rộng & Giám sát"]
        SUM["Summarization (/api/v1/summarize · FactLedger → ChecklistQA → ReleaseGate)"]
        EVAL["Evaluation & Logging (StructuredLogger · Recall@5 · MRR · Citation Accuracy)"]
    end

    UI -->|"HTTP Request"| GW
    GW -->|"JSON / SSE"| UI
    CS --> FP
    CS --> RT
    FP -->|"Non-legal"| GW
    RT -->|"Legal in-scope"| PF
    KB -.->|"Index"| HYB
    PC --> CA --> PB
    RR -.->|"Low confidence"| RT
    GG -->|"Verified Answer / Abstain"| GW
    GW -.->|"PDF / TXT"| SUM
    SUM -.-> MG
    EVAL -.->|"Theo dõi xuyên suốt 6 tầng"| L2
```

---

## Chạy nhanh (Quickstart)

Yêu cầu **Python 3.12+** (CI chạy Python 3.14).

### 1. Clone & cài đặt môi trường

```powershell
git clone https://github.com/Loistarva/Vietnam-Legal-RAG-Assistant.git
cd Vietnam-Legal-RAG-Assistant
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Dùng thử ngay ở chế độ giả lập (Mock Mode)

Không cần khởi động Elasticsearch, Qdrant hay Ollama. Lưu ý: CLI `--mock` và API `mock` vẫn đọc danh mục điều luật từ `chunks_v3.jsonl` (tải ở bước 3); riêng chạy giao diện Streamlit ở chế độ **Demo (mock)** nội bộ không cần tải corpus:

```powershell
# Hỏi đáp qua CLI (thêm [mock:low], [mock:gate_fail], [mock:clarify] để thử từng nhánh)
python scripts/run_rag_cli.py --mock "Nam phải đủ bao nhiêu tuổi thì được kết hôn?"

# Khởi chạy API giả lập (Swagger UI tại http://127.0.0.1:8000/docs; key dài >= 16 ký tự)
$env:LEGAL_RAG_API_KEYS = "<your-api-key-min-16-chars>"
$env:LEGAL_RAG_PIPELINE_MODE = "mock"
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000

# Khởi chạy giao diện Streamlit (đặt cùng key nếu chuyển sang API -> Local)
$env:LEGAL_RAG_API_KEY = "<your-api-key-min-16-chars>"
python -m streamlit run frontend/streamlit_app.py
```

### 3. Tải dữ liệu Corpus v3 & chạy kiểm thử

Dữ liệu Corpus v3 không lưu trực tiếp trong Git; tải bộ chunk và parent trước khi chạy CLI/API hoặc chạy đủ bộ kiểm thử:

```powershell
python scripts/fetch_corpus_v3_staging.py --descriptor data/chunking_output_v3/release_20261207/chunks_asset.json
python -m pytest
```

### 4. Chạy đầy đủ (Live / Gemini Cloud)

Để dựng đầy đủ trên máy mới bằng **Docker** (Elasticsearch + Qdrant Server + LiteLLM Proxy nối Gemini, dự phòng Ollama `qwen2.5:7b` → `qwen2.5:3b`), xem hướng dẫn chi tiết tại **[docs/setup_guide.md](docs/setup_guide.md)** và dùng hai script PowerShell đi kèm:

- **[scripts/setup_live.ps1](scripts/setup_live.ps1)** — cài đặt một lần (tự tải Corpus v3 + Qdrant snapshot & metadata từ GitHub Release có kiểm tra SHA-256, bật Docker Elasticsearch/Qdrant, khôi phục Qdrant và build BM25).
- **[scripts/start_web.ps1](scripts/start_web.ps1)** — khởi động LiteLLM Proxy + FastAPI + Streamlit (hỗ trợ `-Mode cloud`, `-Mode cloud -CloudSummary`, `-Mode local`, `-Mode mock`).

```powershell
# Thiết lập một lần (tự tải snapshot Qdrant từ GitHub Release; thêm -BuildQdrantIndex nếu muốn tự dựng)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\setup_live.ps1

# Khởi chạy web + API với Gemini Cloud (cần đặt GEMINI_API_KEY trong biến môi trường)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_web.ps1 -Mode cloud
```

Quy trình trình diễn riêng cho máy demo xem tại [docs/demo_runbook.md](docs/demo_runbook.md).

---

## Ví dụ sử dụng

### Gọi API hỏi đáp (`POST /api/v1/ask`)

```bash
curl -X POST http://127.0.0.1:8000/api/v1/ask \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $LEGAL_RAG_API_KEY" \
  -d '{
    "query": "Nam phải đủ bao nhiêu tuổi thì được kết hôn?",
    "as_of_date": "2026-12-07",
    "session_id": "demo-session-01"
  }'
```

Phản hồi `AskResponse` (minh họa rút gọn, lược bỏ danh sách `evidence` và `timings`):

```json
{
  "schema_version": "week14_v1.0",
  "query_id": "q_20261207T140000Z_a1b2c3",
  "as_of_date": "2026-12-07",
  "as_of_date_source": "user_input",
  "status": "SUCCESS",
  "route": "LEGAL_IN_SCOPE",
  "answer": "Theo điểm a khoản 1 Điều 8 Luật Hôn nhân và Gia đình năm 2014, nam từ đủ 20 tuổi trở lên mới đủ điều kiện kết hôn [1].",
  "citations": [
    {
      "evidence_index": 1,
      "document_id": "52-2014-QH13",
      "article_id": "dieu_8",
      "clause_id": "khoan_1"
    }
  ],
  "grounding_status": "PASS",
  "disclaimer": "Nội dung chỉ mang tính tham khảo pháp lý, không thay thế tư vấn của luật sư hoặc cơ quan có thẩm quyền."
}
```

### Các API endpoint chính

| Method | Endpoint | Xác thực | Chức năng |
| --- | --- | --- | --- |
| `GET` | `/api/v1/health` | Không | Kiểm tra tình trạng dịch vụ API |
| `POST` | `/api/v1/ask` | `X-API-Key` | Hỏi đáp pháp luật, trả về JSON `AskResponse` |
| `POST` | `/api/v1/ask/stream` | `X-API-Key` | Hỏi đáp dạng SSE streaming trạng thái và kết quả sau Gate |
| `POST` | `/api/v1/summarize` | `X-API-Key` | Tóm tắt bản án HNGĐ (multipart PDF/TXT) kèm kiểm chứng nguồn |
| `POST` | `/api/v1/sessions/{lookup,turns,delete}` | `X-API-Key` | Tra cứu, đọc lịch sử lượt hỏi và xóa phiên hội thoại |

Chi tiết hợp đồng request/response và mã lỗi xem tại [docs/api.md](docs/api.md) và [docs/api/sse_events.md](docs/api/sse_events.md).

---

## LLM Backends và Mô hình vận hành

| Chế độ | Mô hình / Công cụ | Đặc điểm |
| --- | --- | --- |
| **Local Offline** | Ollama (`qwen2.5:7b`, dự phòng `qwen2.5:3b`) | Miễn phí, dữ liệu giữ hoàn toàn nội bộ trên máy |
| **Cloud Fallback** | LiteLLM Proxy (`Gemini → Qwen 7B → Qwen 3B`) | Ưu tiên cloud cho tốc độ/chất lượng, tự động hạ tầng về Qwen local khi lỗi hoặc hết hạn mức |
| **Mock Mode** | Pipeline giả lập (`LEGAL_RAG_PIPELINE_MODE=mock`) | Không cần GPU hay dịch vụ ngoài; dùng cho phát triển UI và CI (`HF_HUB_OFFLINE=1`) |

- **Bảo mật khóa & dữ liệu cá nhân:** Toàn bộ khóa (`LEGAL_RAG_API_KEYS`, `GEMINI_API_KEY`, `LEGAL_RAG_LITELLM_API_KEY`, `LEGAL_RAG_SESSION_HASH_KEY`) chỉ đọc từ biến môi trường (xem [.env.example](.env.example)), không lưu trong mã nguồn và không thu thập qua giao diện UI. Khi gửi qua tầng cloud, hệ thống che thông tin định danh cá nhân (PII masking) trước khi gọi nhà cung cấp ngoài.

---

## Kết quả đánh giá

Cập nhật **07/12/2026** (bảng đầy đủ và truy vết từng nguồn số liệu xem tại [ma trận truy vết](docs/requirements_traceability.md#kpi)):

- **Test v2 official:** chạy một lần duy nhất ngày 06/12/2026 trên bộ kiểm tra đóng băng (`150` câu có căn cứ + `60` câu âm, khóa hash tại `docs/freezes/test_v2/test_v2_freeze.json`), dùng Router v6 và gọi thẳng `qwen2.5:7b` trên kho trước bản vá (`corpus_20261204_4ae872b21b54`).
- **Cấu hình demo hiện tại:** sử dụng kho đã vá (`corpus_20261207_0490d2d4744a`), Router v6.1 và chuỗi cloud `Gemini → Qwen 7B → Qwen 3B` ([so sánh trên Dev v2](reports/litellm_cloud_dev_v2/README.md)).

### Test v2 official (số liệu kết luận)

| KPI (BRD 2.4.0) | Kết quả | Mục tiêu | Trạng thái |
| --- | --- | --- | --- |
| Câu có căn cứ trả lời thành công (`SUCCESS`, Gate `PASS`) | 136/150 (90,7%) | — | — |
| BO-01 Recall@5 / MRR@5 sau rerank (cấp Điều, chấm từ log) | 0,778 / 0,755 | ≥ 0,85 / ≥ 0,80 | Chưa đạt |
| BO-03 Citation Recall / Precision | 0,631 / 0,641 | ≥ 0,80 / ≥ 0,80 | Chưa đạt |
| BO-04 Từ chối ngoài phạm vi / không có căn cứ / hỏi lại thiếu dữ kiện | 19/20 · 12/25 · 4/15 | ≥ 90% · ≥ 80% · ≥ 70% | Đạt · Chưa · Chưa |
| BO-06 Phản hồi có câu khuyến cáo · Đúng tiếng Việt | 210/210 · 0 lỗi | 100% · 0 | Đạt |
| Độ trễ p50 / p95 (Kaggle Tesla T4) | 16,8 s / 22,1 s | — | — |

> [!NOTE]
> Gold Test v2 chưa có rà chéo độc lập (không tính Cohen's κ). BO-01 được chấm ở cấp Điều từ log lượt official; nếu loại 6 câu không đi tới bước truy hồi thì Recall@5 đạt `0,810` và MRR@5 đạt `0,786`. Xem phân tích lỗi chi tiết tại [báo cáo Test v2 official](reports/benchmark_v2/test_v2_official/README.md).

### Dev v2 (tập tinh chỉnh tham số & Run B)

| Hạng mục | Kết quả | Nguồn |
| --- | --- | --- |
| Truy hồi: Cit-Recall@5 / Doc-Recall@5 sau rerank + MMR (300 câu) | 0,851 / 0,914 | [MMR Dev v2](reports/retrieval/mmr_dev_v2/README.md) |
| So sánh baseline Retrieval (BM25 / Dense / Hybrid / +Reranker) & Zero-shot (Dev v2) | Cit-R@5: 0,676 / 0,798 / 0,732 / 0,844 · Zero-shot Cit-R: 0,000 | [Baseline v3](docs/baseline_report_v3.md) |
| Run B Citation Recall (103 câu có Gold cấp Khoản) | 0,781 | [Run B](reports/retrieval/mmr_dev_v2/run_b/README.md) |
| Router chặn nhầm câu hợp lệ · Chặn ngoài phạm vi trước LLM | 0/300 · 19/20 | [Router v6](reports/router_v6/router_v6_dev_v2.md), [FR1.4-AC3](reports/router_v6/fr1_4_ac3_dev_v2_conf_v3.md) |
| BO-04 toàn hệ thống (ngoài phạm vi / không căn cứ / thiếu dữ kiện) | 19/20 · 20/25 · 1/15 | [BO-04 Dev v2](reports/sprint14/bo04_dev_v2_prompt_v1_4.md) |
| Cache hit qua API, p95 (Dev30) | 95 ms | [Đo cache](reports/sprint14/cache_dev.md) |

### Hạn chế & điểm còn mở
- Cải thiện truy hồi cấp Điều (BO-01, thấp nhất ở nhóm G1) và tỷ lệ trích dẫn đúng (BO-03).
- Nâng tỷ lệ chủ động hỏi lại khi thiếu dữ kiện ở `qwen2.5:7b` (BO-04).
- Bổ sung chấm mù độc lập bởi chuyên gia cho BO-02 trên tập Test 30.
- Mốc so sánh lịch sử trên Corpus v1 (28 văn bản): [docs/baseline_report.md](docs/baseline_report.md).

---

## Cấu trúc dự án

```text
Vietnam-Legal-RAG-Assistant/
├── frontend/                     # Tầng 1 – Web UI (Streamlit)
│   ├── streamlit_app.py          # Giao diện hỏi đáp pháp luật & tab tóm tắt bản án
│   ├── api_client.py             # Client gọi HTTP / SSE API
│   └── config.py                 # Cấu hình endpoint & timeout
├── api/                          # Tầng 2 – FastAPI Gateway
│   ├── main.py                   # Entrypoint FastAPI, /api/v1/health, OpenAPI
│   ├── routes/                   # ask.py, ask_stream.py, sessions.py, summarize.py
│   ├── rate_limit.py             # Giới hạn tần suất request
│   └── security/                 # Xác thực X-API-Key
├── caching/                      # Bộ nhớ đệm truy hồi & prompt
├── sessions/                     # Quản lý & lưu trữ phiên hội thoại
├── agent/                        # Tầng 3 – Agent & Định tuyến
│   ├── router/                   # Router v6.1, phạm vi pháp lý, trích metadata
│   └── general_chat.py           # Phản hồi nhanh cho câu hỏi ngoài pháp luật
├── orchestration/                # Điều phối pipeline dùng chung (CLI & API)
│   ├── rag_pipeline.py           # Luồng RAG + Grounding Gate thống nhất
│   ├── ask_service.py            # Điều phối API hỏi đáp, chuẩn bị câu hỏi & retry
│   ├── clarification.py          # Hỏi lại khi thiếu dữ kiện
│   └── summarization_service.py  # Điều phối dịch vụ tóm tắt bản án
├── retrieval/                    # Tầng 4 – Truy hồi lai
│   ├── hybrid_retriever.py       # Kết hợp BM25 (Elasticsearch) + Dense + RRF
│   ├── build_bm25_index.py       # Dựng chỉ mục BM25
│   └── temporal.py               # Lọc hiệu lực văn bản theo as_of_date
├── embedding/                    # Dense retriever (BGE-M3) & adapter Qdrant
├── reranking/                    # Chấm lại & chọn ngữ cảnh
│   ├── reranker.py               # Cross-Encoder bge-reranker-v2-m3
│   ├── confidence.py             # Lọc ngưỡng tin cậy
│   ├── mmr.py                    # Đa dạng hóa kết quả (MMR)
│   └── parent_context.py         # Khôi phục toàn văn điều luật cha
├── parser/                       # Tầng 5 – Bóc tách & làm sạch văn bản pháp luật
├── chunking/                     # Chia chunk phân cấp cha–con & kỳ hiệu lực
├── generation/                   # Tầng 6 – Prompt Builder & mẫu prompt (v1.4)
├── grounding/                    # Grounding Gate & kiểm định trích dẫn
├── model_gateway/                # Giao tiếp Ollama (Qwen) & LiteLLM Proxy
├── summarization/                # Tóm tắt bản án (FactLedger, ChecklistQA, ReleaseGate)
├── monitoring/                   # Log có cấu trúc (StructuredLogger) & che PII
├── schemas/                      # Contract Pydantic (week14_v1.0) & JSON Schema
├── configs/                      # Cấu hình YAML (LiteLLM, cache, sessions, scope)
├── evaluation/                   # Bộ đánh giá benchmark (Dev/Test v2)
├── scripts/                      # CLI hỏi đáp, dựng chỉ mục, tải corpus, thực nghiệm
├── architecture/                 # Sơ đồ kiến trúc gốc (system_architecture.drawio)
├── test/                         # Bộ kiểm thử đơn vị & tích hợp (pytest)
├── docs/                         # Đặc tả (SRS, BRD), tài liệu API & runbook demo
└── reports/                      # Báo cáo thực nghiệm & đánh giá chính thức
```

---

## Đối tượng sử dụng & Miễn trừ trách nhiệm

Dự án phù hợp để tham khảo cho:
- Kỹ sư xây dựng hệ thống **RAG pháp lý** có kiểm định trích dẫn và lọc hiệu lực theo mốc thời gian (`as_of_date`).
- Nhóm nghiên cứu NLP tiếng Việt quan tâm đến truy hồi lai (BM25 + Dense + Cross-Encoder + MMR) và bài toán từ chối an toàn (abstention).
- Sinh viên / học viên tìm hiểu kiến trúc phân tầng đầy đủ từ nạp kho văn bản đến đánh giá benchmark đóng băng.

> [!WARNING]
> **Miễn trừ trách nhiệm pháp lý:** Hệ thống chỉ phục vụ mục đích nghiên cứu, học thuật và tham khảo thông tin pháp luật, **không cấu thành tư vấn pháp lý chính thức**. Người dùng không nên sử dụng câu trả lời hoặc bản tóm tắt của hệ thống để thay thế ý kiến của luật sư hay cơ quan có thẩm quyền.

---

## Tài liệu

- **Vận hành & Demo:** [Hướng dẫn cài đặt máy mới (Docker + Gemini)](docs/setup_guide.md) · [Runbook demo](docs/demo_runbook.md) · [LiteLLM Proxy & tầng cloud](docs/operations/litellm_proxy.md) · [Qdrant Server](docs/operations/qdrant_server.md) · [Ollama](docs/operations/ollama.md)
- **API & Tích hợp:** [Tài liệu API](docs/api.md) · [SSE Events](docs/api/sse_events.md) · [Cấu hình Frontend](frontend/config.py) · [Biến môi trường mẫu](.env.example)
- **Đặc tả & Đánh giá:** [SRS](docs/SRS.md) · [BRD](docs/BRD.md) · [Ma trận truy vết](docs/requirements_traceability.md) · [Đối chiếu yêu cầu môn học](docs/course_checklist.md)
- **Báo cáo thực nghiệm:** [Test v2 official](reports/benchmark_v2/test_v2_official/README.md) · [So sánh tầng cloud Dev v2](reports/litellm_cloud_dev_v2/README.md) · [Ghi chú Corpus v3 đã vá](reports/corpus_releases/corpus_20261207_0490d2d4744a_known_issues.md)
