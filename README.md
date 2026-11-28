# Vietnam Legal RAG Assistant

Dự án RAG hỗ trợ truy xuất và hỏi đáp trên văn bản pháp luật Hôn nhân và Gia đình Việt Nam. Pipeline gồm: Parser → Chunking → BM25 (Elasticsearch) và Dense (Qdrant) → Hybrid RRF → Reranker.

## Cấu trúc repo

| Thư mục / file | Nội dung | Owner Sprint 6 |
| --- | --- | --- |
| `parser/`, `chunking/` | Bóc tách văn bản và chia chunk cha–con (Sprint 5, giữ nguyên) | — |
| `schemas/`, `data/benchmark/` | Schema dùng chung, câu hỏi Dev/Test, ground truth | Dev 1 |
| `evaluation/` | BM25 baseline, Zero-shot LLM, metric Recall/MRR/NDCG | Dev 2 |
| `embedding/`, `scripts/build_index.py` | Dense retriever, vector store Qdrant, tạo index | Dev 3 |
| `retrieval/` | BM25 Elasticsearch, RRF, `HybridRetriever` | Dev 4 |
| `reranking/`, `scripts/run_retrieval.py` | Reranker, pipeline Hybrid + Reranker, CLI | Dev 5 |
| `orchestration/`, `api/`, `scripts/run_rag_cli.py` | Pipeline RAG + Grounding Gate dùng chung, FastAPI, CLI hỏi đáp (Sprint 10) | Dev 5 |
| `test/` | Unit test và integration test | Từng owner |
| `docs/` | Báo cáo và hướng dẫn | Từng owner |

## Cài đặt

Dùng Python 3.12. Mỗi thành viên tự tạo môi trường ảo; thư mục `.venv*` không được đưa lên Git.

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
```

Tất cả dependency được gom vào `requirements.txt`. Các lệnh bên dưới dùng `python`, giả định môi trường ảo đã được kích hoạt bằng `.\.venv312\Scripts\Activate.ps1`.

## Chạy nhanh Hybrid + Reranker

```powershell
# Mặc định theo sơ đồ kiến trúc: Elasticsearch BM25 + Qdrant + RRF, rồi Cross-Encoder bge-reranker-v2-m3
python scripts/run_retrieval.py --query "Điều kiện kết hôn theo quy định pháp luật là gì?" --top-k 5 `
  --elasticsearch-url http://localhost:9200
# Offline, không cần dịch vụ hay model (thứ hạng không có ý nghĩa ngữ nghĩa)
python scripts/run_retrieval.py --query "Điều kiện kết hôn theo quy định pháp luật là gì?" --top-k 5 `
  --retriever mock --reranker mock
```

Lệnh in JSON theo contract Retrieval result (`query_id`, `retriever`, `results` có `chunk_id`, `rank`, `score`, `chunk_text`, `parent_clause_id`, `document_id`, `metadata.validity_status`, …). Lần chạy dùng mock scorer mang nhãn `<retriever>_mock_reranker`. Cách chạy hai bước khi máy không đủ bộ nhớ cho cả model dense và reranker: xem [docs/sprint6_integration.md](docs/sprint6_integration.md).

## Hỏi đáp qua CLI và API (Sprint 10)

CLI và API gọi cùng một pipeline: Router → Hybrid + Reranker → Confidence → Context → Qwen → Grounding Gate. Câu trả lời chỉ được trả khi Gate PASS.

```powershell
# CLI, không cần dịch vụ (pipeline giả lập; thêm [mock:low], [mock:gate_fail]... để thử từng nhánh)
python scripts/run_rag_cli.py --mock "Nam phải đủ bao nhiêu tuổi thì được kết hôn?"
# CLI live: cần Elasticsearch, Qdrant và Ollama (qwen2.5:7b)
$env:ELASTICSEARCH_URL = "http://localhost:9200"; $env:QDRANT_PATH = "data/indexes/qdrant_storage"
python scripts/run_rag_cli.py --as-of-date 2026-11-16 "Nam phải đủ bao nhiêu tuổi thì được kết hôn?"
# Exit code: 0 SUCCESS, 3 NEEDS_CLARIFICATION/ABSTAIN, 1 ERROR, 2 input sai; --json in AskResponse

# API: POST /api/v1/ask, POST /api/v1/ask/stream (SSE), GET /api/v1/health; Swagger ở /docs
$env:LEGAL_RAG_API_KEYS = "<key>"; $env:LEGAL_RAG_PIPELINE_MODE = "mock"   # bỏ mock để chạy live
uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Chi tiết request/response, mã lỗi, curl mẫu và mock server cho UI: [docs/api.md](docs/api.md). SSE: [docs/api/sse_events.md](docs/api/sse_events.md). Kết quả E2E và known issues: [reports/week10/e2e_report.md](reports/week10/e2e_report.md).

## Quy trình đầy đủ

| Bước | Lệnh | Hướng dẫn chi tiết |
| --- | --- | --- |
| 1. Khởi chạy Elasticsearch | `docker compose up -d` | [retrieval/retrieval.md](retrieval/retrieval.md) |
| 2. Tạo BM25 index | `python -c "from retrieval.build_bm25_index import build_bm25_index; build_bm25_index(chunks_file='data/chunking_output/chunks.jsonl')"` | [retrieval/retrieval.md](retrieval/retrieval.md) |
| 3. Tạo vector index | `python scripts/build_index.py --input data/chunking_output/chunks.jsonl` | [docs/embedding_experiment.md](docs/embedding_experiment.md) |
| 4. Baseline trên Dev | `python scripts/run_baselines.py` | `evaluation/` |
| 5. So sánh BM25 / Dense / Hybrid trên Dev | `python -m retrieval.run_dev_retrieval --elasticsearch-url http://localhost:9200 ...` | [docs/retrieval_report.md](docs/retrieval_report.md) |
| 6. Hybrid + Reranker | `python scripts/run_retrieval.py --query "..." --elasticsearch-url http://localhost:9200` | [docs/sprint6_integration.md](docs/sprint6_integration.md) |
| 7. Kiểm thử | `python -m pytest test/` (chạy từ thư mục gốc repo) | — |
| 8. Test chính thức: BM25, Dense, Hybrid, Hybrid + Reranker (sau khi khóa dữ liệu, model, tham số và commit) | `python scripts/run_final_test.py` | `retrieval/results/test/`, `evaluation/results/` |

Để chỉ chấm lại các kết quả Dev đã lưu, dùng `python scripts/run_baselines_metrics.py`. `evaluation/run_evaluation.py` là module helper dùng chung cho Dev và Test, không phải CLI độc lập.

Tham số chỉ được tuning trên Dev set. Test runner xác minh manifest câu hỏi/gold, SHA-256 corpus và config đã commit trong `docs/test_run_config_freeze.json` trước khi chạy; Test set đã đóng băng và chỉ dùng cho một lần đánh giá chính thức. `scripts/run_retrieval.py` từ chối chạy trên Test set nếu không có `--allow-test-split`.

## Cấu hình

### Frontend Streamlit

Frontend đọc cấu hình từ biến môi trường trong `frontend/config.py`:

- `LEGAL_RAG_API_URL`: endpoint API Local. Nếu để trống, UI dùng `LEGAL_RAG_LOCAL_API_URL` hoặc mặc định `http://127.0.0.1:8000/api/v1/ask`.
- `LEGAL_RAG_CLOUD_API_URL`: endpoint API Cloud cần đặt để dùng lựa chọn Cloud.
- `LEGAL_RAG_MOCK_URL`: endpoint mock tùy chọn. Khi được đặt, chế độ **Demo (mock)** gửi request HTTP POST đến URL này theo contract Ask; nếu bỏ trống, frontend dùng mock nội bộ.
- `LEGAL_RAG_API_KEY`: API key tùy chọn cho API thật.
- `LEGAL_RAG_REQUEST_TIMEOUT_SECONDS`: timeout HTTP dùng cho request (mặc định 180 giây), áp dụng cả API thật và mock URL.
  Để thử `[mock:network_timeout]` với mock URL, đặt timeout 1 giây. Mock server chờ 3 giây trước khi phản hồi.

Mock URL nhận JSON gồm `query` và các trường tùy chọn `as_of_date`, `session_id`, `request_id`, và trả về JSON theo AskResponse (hoặc SSE theo contract API).

- `retrieval/config.yaml` (Dev 4): `retrieval.retrieval_top_k` (50), `rrf_k` (60), index và dense model.
- `reranking/config.yaml` (Dev 5): `rerank_top_k` (5), `max_candidates` (50), `backend` (`cross_encoder` mặc định | `mock` cho test), `model` (`BAAI/bge-reranker-v2-m3`), `dtype` (`auto`: float16 trên GPU), `candidate_text` (`document_breadcrumb_chunk_text`: tên, số hiệu văn bản và breadcrumb ghép trước `chunk_text`).

`rrf_k` và `candidate_text` đã chọn trên 75 câu Dev có Gold đã duyệt ([rrf_k](retrieval/evaluation/rrf_k_comparison_dev_75.md), [candidate_text](reranking/evaluation/candidate_text_comparison_dev_75.md)); các giá trị khác là giá trị khởi đầu, chưa tuning.

## Kết quả hiện tại

Task 4 đã chạy lại trên 285 câu Dev với corpus 1.159 chunk, dùng `gold_id_proposals_300.json` làm nhãn tạm (file này đã xóa ở 074eb94, proposal được gộp vào `candidate_context_ids` của `data/benchmark/ground_truth.json`). Ở cấp chunk, Hybrid dẫn đầu (Recall@10 0.7407); ở cấp Điều, Dense dẫn đầu (Recall@10 0.7846). Phần lớn nhãn proposal chưa được xác minh, nên các số này chỉ mang tính thử nghiệm. Xem [báo cáo Task 4](docs/retrieval_report.md). Hybrid + Reranker chưa có số đo trên Dev set với model thật.
