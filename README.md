# Vietnam Legal RAG Assistant

Hệ thống hỏi đáp và tóm tắt bản án dựa trên văn bản quy phạm pháp luật Việt Nam (trọng tâm Hôn nhân & Gia đình và các lĩnh vực liên quan nhóm G1–G3). Mọi câu trả lời đều lọc theo hiệu lực tại `as_of_date`, trích dẫn tới cấp Điều/Khoản/Điểm và phải vượt qua **Grounding Gate** trước khi hiển thị.

## Tính năng chính

- **Kho luật có cấu trúc & hiệu lực theo ngày (`as_of_date`)**: Corpus v3 (`corpus_20261207_0490d2d4744a`, 592 văn bản, 46.915 đoạn cha–con) lưu siêu dữ liệu hiệu lực để tránh trích nhầm văn bản đã hết hiệu lực.
- **Truy hồi lai + Reranking**: Kết hợp BM25 (Elasticsearch) và Dense `BAAI/bge-m3` (Qdrant) bằng RRF (`k = 60`), chấm lại bằng `BAAI/bge-reranker-v2-m3`, lọc ngưỡng tin cậy (`conf_v3_20261204`) và đa dạng hóa MMR (`λ = 0.8`).
- **Định tuyến & Grounding Gate**: Router v6.1 tách câu trong/ngoài phạm vi và trò chuyện thường; tự chuẩn bị câu hỏi (cắt lệnh chèn, vế phép tính), thử lại khi điểm thấp; **Grounding Gate** chặn câu trả lời thiếu căn cứ và trả rõ trạng thái `SUCCESS` / `NEEDS_CLARIFICATION` / `ABSTAIN`.
- **LLM linh hoạt & Tóm tắt bản án**: Hỗ trợ chạy nội bộ qua Ollama (`qwen2.5:7b`) hoặc tầng cloud dự phòng qua LiteLLM (Gemini → Qwen 7B → Qwen 3B); kèm tính năng tóm tắt bản án HNGĐ có kiểm chứng nguồn (`/api/v1/summarize`).

## Kiến trúc hệ thống

Pipeline gồm 4 tầng (chi tiết ở [sơ đồ kiến trúc](architecture/system_architecture.drawio)):

```text
1. Offline Build      Parser → Chunking (cha–con) → BM25 (Elasticsearch) + Dense (Qdrant)
2. Retrieval          Hybrid RRF (Top-50) → bge-reranker-v2-m3 → Confidence Filter + MMR → Parent Context
3. Online Serving     FastAPI → Router v6.1 → RAG Pipeline → Ollama / LiteLLM → Grounding Gate (Session, Cache, Rate Limit)
4. UI & Tóm tắt       Streamlit (Hỏi đáp có đối chiếu nguồn + Tab tóm tắt bản án chạy nền)
```

## Cấu trúc dự án

```text
├── api/                 # FastAPI (/api/v1/ask, /ask/stream, /summarize, /sessions, /health)
├── frontend/            # Giao diện Streamlit (Hỏi đáp pháp luật & Tóm tắt bản án)
├── orchestration/       # Pipeline RAG dùng chung, quản lý phiên, làm rõ, bộ nhớ đệm
├── agent/               # Router v6.1, chuẩn bị câu hỏi, general chat
├── retrieval/           # BM25 (Elasticsearch), RRF, HybridRetriever
├── embedding/           # Dense retriever (BGE-M3) và adapter Qdrant
├── reranking/           # Cross-encoder bge-reranker-v2-m3, Confidence Filter, MMR
├── generation/          # Prompt builder & các phiên bản prompt (v1.4_controlled_rag)
├── grounding/           # Grounding Gate kiểm định trích dẫn
├── model_gateway/       # Kết nối Ollama (Qwen) và LiteLLM proxy (Gemini → Qwen)
├── summarization/       # Tóm tắt bản án HNGĐ và kiểm chứng đối chiếu nguồn
├── parser/ chunking/    # Bóc tách văn bản pháp luật và chia chunk cha–con
├── schemas/ configs/    # Contract Pydantic (week14_v1.0) và cấu hình YAML
├── evaluation/ test/    # Bộ đánh giá benchmark (Dev/Test v2) và kiểm thử pytest
├── scripts/             # CLI hỏi đáp, dựng index, tải corpus, chạy thực nghiệm
├── architecture/        # Sơ đồ kiến trúc (system_architecture.drawio)
└── docs/ reports/       # Đặc tả (SRS, BRD), runbook demo, báo cáo đánh giá
```

## Chạy nhanh (Quickstart)

Yêu cầu Python 3.12+ (CI dùng Python 3.14).

### 1. Cài đặt

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Dùng thử ngay ở chế độ giả lập (không cần Elasticsearch / Qdrant / Ollama)

```powershell
# CLI (thêm [mock:low], [mock:gate_fail], [mock:clarify] để thử từng nhánh)
python scripts/run_rag_cli.py --mock "Nam phải đủ bao nhiêu tuổi thì được kết hôn?"

# API giả lập (Swagger ở http://127.0.0.1:8000/docs)
$env:LEGAL_RAG_API_KEYS = "local-demo-key-123456"
$env:LEGAL_RAG_PIPELINE_MODE = "mock"
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000

# Giao diện Streamlit (mặc định "Demo (mock)"; chuyển sang API → Local khi nối backend)
python -m streamlit run frontend/streamlit_app.py
```

### 3. Chạy đầy đủ (Live / Demo) & Kiểm thử

Dữ liệu Corpus v3 không lưu trong Git; tải chunk và parent trước khi chạy live hoặc chạy đủ bộ test:

```powershell
python scripts/fetch_corpus_v3_staging.py --descriptor data/chunking_output_v3/release_20261207/chunks_asset.json
python -m pytest
```

Hướng dẫn khởi động đầy đủ Elasticsearch, Qdrant server, Ollama, LiteLLM proxy, API và Streamlit xem tại [docs/demo_runbook.md](docs/demo_runbook.md).

## Kết quả hiện tại

Cập nhật 07/12/2026 (bảng đầy đủ và nguồn từng số: [ma trận truy vết](docs/requirements_traceability.md#kpi)).
Số liệu Test v2 official chạy một lần ngày 06/12/2026 (150 câu có căn cứ + 60 câu âm, đóng băng tại `docs/freezes/test_v2/test_v2_freeze.json`) với Router v6, gọi thẳng `qwen2.5:7b` trên kho trước bản vá `corpus_20261204_4ae872b21b54`; demo sử dụng kho vá `corpus_20261207_0490d2d4744a`, Router v6.1 và chuỗi cloud Gemini → Qwen 7B → Qwen 3B ([so sánh trên Dev v2](reports/litellm_cloud_dev_v2/README.md)).

### Test v2 official (số dùng để kết luận)

| KPI (BRD 2.4.0) | Kết quả | Mục tiêu | Trạng thái |
| --- | --- | --- | --- |
| Câu có căn cứ trả lời thành công (SUCCESS, Gate PASS) | 136/150 (90,7%) | — | — |
| BO-01 Recall@5 / MRR@5 sau rerank (cấp Điều, chấm từ log) | 0,778 / 0,755 | ≥ 0,85 / ≥ 0,80 | Chưa đạt |
| BO-03 Citation Recall / Precision | 0,631 / 0,641 | ≥ 0,80 / ≥ 0,80 | Chưa đạt |
| BO-04 Từ chối câu ngoài phạm vi / không có căn cứ / hỏi lại thiếu dữ kiện | 19/20 · 12/25 · 4/15 | ≥ 90% · ≥ 80% · ≥ 70% | Đạt · Chưa · Chưa |
| BO-06 Phản hồi có câu khuyến cáo · Tiếng Việt | 210/210 · 0 lỗi | 100% · 0 | Đạt |
| Độ trễ p50 / p95 (Kaggle Tesla T4) | 16,8 s / 22,1 s | — | — |

> Lưu ý: Gold Test v2 chưa có rà chéo độc lập (không tính Cohen's κ); BO-01 đo cấp Điều từ log lượt official (bỏ 6 câu không tới retrieval thì Recall@5 = 0,810, MRR@5 = 0,786). Chi tiết và phân tích lỗi: [báo cáo Test v2 official](reports/benchmark_v2/test_v2_official/README.md).

### Dev v2 (tập chỉnh tham số & Run B)

| Hạng mục | Kết quả | Nguồn |
| --- | --- | --- |
| Truy hồi: Cit-Recall@5 / Doc-Recall@5 sau rerank + MMR (300 câu) | 0,851 / 0,914 | [MMR Dev v2](reports/retrieval/mmr_dev_v2/README.md) |
| Run B Citation Recall (103 câu có Gold cấp Khoản) | 0,781 | [Run B](reports/retrieval/mmr_dev_v2/run_b/README.md) |
| Router chặn nhầm câu hợp lệ · Chặn ngoài phạm vi trước LLM | 0/300 · 19/20 | [Router v6](reports/router_v6/router_v6_dev_v2.md), [FR1.4-AC3](reports/router_v6/fr1_4_ac3_dev_v2_conf_v3.md) |
| BO-04 toàn hệ thống (ngoài phạm vi / không căn cứ / thiếu dữ kiện) | 19/20 · 20/25 · 1/15 | [BO-04 Dev v2](reports/sprint14/bo04_dev_v2_prompt_v1_4.md) |
| Cache hit qua API, p95 (Dev30) | 95 ms | [đo cache](reports/sprint14/cache_dev.md) |

**Điểm còn mở:** cải thiện truy hồi cấp Điều (BO-01, thấp nhất nhóm G1), Citation Precision/Recall (BO-03), tỷ lệ hỏi lại khi thiếu dữ kiện ở `qwen2.5:7b` (BO-04), và chấm mù độc lập BO-02 trên Test 30. Mốc so sánh trên Corpus v1 (28 văn bản): [docs/baseline_report.md](docs/baseline_report.md).

## Tài liệu

- **Vận hành & Demo:** [Runbook demo](docs/demo_runbook.md) · [LiteLLM Proxy & tầng cloud](docs/operations/litellm_proxy.md) · [Qdrant Server](docs/operations/qdrant_server.md)
- **API & Tích hợp:** [Tài liệu API](docs/api.md) · [SSE Events](docs/api/sse_events.md) · [Cấu hình Frontend (`frontend/config.py`)](frontend/config.py)
- **Đặc tả & Đánh giá:** [SRS](docs/SRS.md) · [BRD](docs/BRD.md) · [Ma trận truy vết](docs/requirements_traceability.md) · [Đối chiếu yêu cầu môn học](docs/course_checklist.md)
- **Báo cáo thực nghiệm:** [Test v2 official](reports/benchmark_v2/test_v2_official/README.md) · [So sánh tầng cloud Dev v2](reports/litellm_cloud_dev_v2/README.md) · [Ghi chú Corpus v3 đã vá](reports/corpus_releases/corpus_20261207_0490d2d4744a_known_issues.md)
