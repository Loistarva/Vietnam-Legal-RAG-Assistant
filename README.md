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
python -m api --host 127.0.0.1 --port 8000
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

Cập nhật 07/12/2026 (PR #98). Bảng đầy đủ và nguồn từng số: [ma trận truy vết, mục KPI](docs/requirements_traceability.md#kpi).

Cấu hình đang chạy: Corpus v3 `corpus_20261207_0490d2d4744a` (592 văn bản, 46.915 đoạn; nhóm lĩnh vực G1–G3, D-21;
bản vá hiệu lực Nghị quyết 02/2000/NQ-HĐTP, xem [ghi chú release](reports/corpus_releases/corpus_20261207_0490d2d4744a_known_issues.md)),
Router v6.1, Hybrid BM25 + BGE-M3 → RRF → bge-reranker-v2-m3, Confidence Filter `conf_v3_20261204` (ngưỡng top-1 0,3,
MMR λ = 0,8), Prompt B `v1.4_controlled_rag`, `qwen2.5:7b` chạy local qua Ollama, Grounding Gate. API có thêm hai bước
từ ngày 07/12: chuẩn bị câu hỏi (cắt lệnh chèn và vế phép tính) và thử lại khi điểm thấp. Demo sinh câu trả lời qua
chuỗi LiteLLM Gemini → Qwen 7B → Qwen 3B (PR #100) ([runbook demo](docs/demo_runbook.md)). Test v2 official chạy trước
các thay đổi này: Router v6, không có hai bước trên, gọi thẳng Qwen 7B, kho trước bản vá.

### Test v2 official (số dùng để kết luận)

Chạy một lần ngày 06/12/2026 trên 150 câu có căn cứ và 60 câu âm (D-22, D-12); chi tiết ở
[báo cáo Test v2 official](reports/benchmark_v2/test_v2_official/README.md).

| KPI (BRD 2.4.0) | Kết quả | Mục tiêu | Đạt |
| --- | --- | --- | --- |
| Câu có căn cứ được trả lời (SUCCESS, Gate PASS) | 136/150 (90,7%) | — | — |
| BO-01 Recall@5 sau rerank (cấp Điều, chấm sau từ log) | 0,778 | ≥ 0,85 | Chưa |
| BO-01 MRR@5 sau rerank (cấp Điều, chấm sau từ log) | 0,755 | ≥ 0,80 | Chưa |
| BO-03 Citation Recall / Precision | 0,631 / 0,641 | ≥ 0,80 / ≥ 0,80 | Chưa |
| BO-04 Câu ngoài phạm vi bị từ chối | 19/20 | ≥ 90% | Đạt |
| BO-04 Câu kho không có căn cứ bị từ chối | 12/25 | ≥ 80% | Chưa |
| BO-04 Câu thiếu dữ kiện được hỏi lại | 4/15 | ≥ 70% | Chưa |
| BO-06 Phản hồi có câu khuyến cáo | 210/210 | 100% | Đạt |
| BO-03 Câu trả lời không phải tiếng Việt | 0 | 0 | Đạt |
| Thời gian trả lời p50 / p95 (Kaggle Tesla T4) | 16,8 s / 22,1 s | chưa đặt | — |

Cần đọc kèm: Gold Test v2 do Claude rà và Dev 5 xác nhận, không có rà chéo độc lập và không tính Cohen's κ; lượt
official tắt trích metadata từ câu hỏi (FR2.2); độ trễ đo trên Kaggle, không phải máy demo; lượt này chạy trên
kho trước bản vá, `corpus_20261204_4ae872b21b54`, có
[các lỗi đã biết](reports/corpus_releases/corpus_20261204_4ae872b21b54_known_issues.md).

BO-01 được chấm ngày 07/12 từ Top-10 sau rerank đã ghi trong log lượt official, không chạy lại tập Test. Gold Test v2
không có nhãn chunk nên chỉ so được ở cấp Điều, không phải cấp chunk như BRD. 6 câu không tới retrieval (router chặn
5, lỗi 1) tính 0; bỏ 6 câu này thì Recall@5 0,810, MRR@5 0,786
([mục Truy hồi của báo cáo](reports/benchmark_v2/test_v2_official/README.md), kèm phân tích lỗi: văn bản hướng
dẫn và điều ước bị luật chính lấn át, nhiều đoạn cùng một Điều chiếm Top-5, router chặn nhầm 5 câu).

### Dev v2 (tập chỉnh tham số, chỉ để theo dõi)

| Hạng mục | Kết quả | Nguồn |
| --- | --- | --- |
| Truy hồi: Cit-Recall@5 / Doc-Recall@5 sau rerank, Confidence Filter và MMR (300 câu) | 0,851 / 0,914 | [chọn λ cho MMR](reports/retrieval/mmr_dev_v2/README.md) |
| Citation Recall của câu trả lời, Run B (103 câu có Gold cấp Khoản) | 0,781 | [Run B](reports/retrieval/mmr_dev_v2/run_b/README.md) |
| Router chặn nhầm câu có căn cứ (FR1.3-AC2) | 0/300 | [Router v6](reports/router_v6/router_v6_dev_v2.md) |
| Câu ngoài phạm vi bị từ chối trước khi sinh câu trả lời (FR1.4-AC3) | 19/20 | [FR1.4-AC3](reports/router_v6/fr1_4_ac3_dev_v2_conf_v3.md) |
| BO-04 toàn hệ thống: ngoài phạm vi / không có căn cứ / thiếu dữ kiện hỏi lại | 19/20 · 20/25 · 1/15 | [BO-04 Dev v2](reports/sprint14/bo04_dev_v2_prompt_v1_4.md) |
| Cache hit qua API, p95 (NFR2.2; Dev30, Corpus v1) | 95 ms | [đo cache](reports/sprint14/cache_dev.md) |

Trên máy demo (16 GB RAM, GPU 4 GB) mỗi câu mất 24–43 s sau khi làm nóng ([runbook demo](docs/demo_runbook.md)).

### Còn mở

- Hỏi lại khi thiếu dữ kiện (BO-04) chưa đạt: `qwen2.5:7b` thường trả lời kèm các trường hợp thay vì hỏi lại.
- Truy hồi (BO-01) chưa đạt trên Test v2: Recall@5 0,778 và MRR@5 0,755 ở cấp Điều; thấp nhất ở nhóm G1
  (Recall@5 0,720).
- Citation Precision / Recall (BO-03) chưa đạt 0,80 trên Test v2.
- BO-02 (độ đúng luật so với model chạy một mình) cần hai người chấm mù độc lập trên Test 30; chưa có số.
- Chưa chốt máy tham chiếu cho mục tiêu thời gian trả lời (BO-05).

Mốc trên Corpus v1 (28 văn bản), giữ để so sánh: Test 30 Recall@5 sau rerank 0,8978, MRR@5 0,8694
([baseline](docs/baseline_report.md)). Kết quả truy hồi Task 4 tháng 11: [báo cáo Task 4](docs/retrieval_report.md).

## Đối chiếu yêu cầu môn học

Đối chiếu với yêu cầu của Project 1 (Legal RAG) và các slide 14–20 (yêu cầu chung cho mọi project) trong tài liệu
"Presentation 3 — 10 Projects" của môn Legal AI. Cập nhật 07/12/2026.

| Yêu cầu | Trạng thái | Bằng chứng |
| --- | --- | --- |
| Project 1: Top-K retrieval recall ≥ 85% | **Chưa đạt**: Recall@5 0,778 trên Test v2, cấp Điều | [Test v2 official, mục Truy hồi](reports/benchmark_v2/test_v2_official/README.md) |
| Project 1: Citation correctness | **Chưa đạt**: Citation Recall / Precision 0,631 / 0,641, mục tiêu BRD ≥ 0,80 | [Test v2 official](reports/benchmark_v2/test_v2_official/README.md) |
| Project 1: Recall@5 · MRR | Đã đo: Recall@5 0,778, MRR@5 0,755 | [Test v2 official, mục Truy hồi](reports/benchmark_v2/test_v2_official/README.md) |
| Project 1: Answer quality ≥ baseline, expert answer score, hallucination rate | **Chưa đo** trên Corpus v3: cần hai người chấm mù độc lập (BO-02) | [ma trận truy vết, FR9.5–FR9.6](docs/requirements_traceability.md) |
| Slide 14 Tech stack | Đạt: Streamlit thay React; FastAPI; Qwen 2.5 7B qua Ollama và Gemini qua LiteLLM (PR #100); Elasticsearch và Qdrant | `frontend/streamlit_app.py`, `api/main.py`, `retrieval/config.yaml` |
| Slide 15 Kiến trúc tối thiểu | Đạt: Web UI → API → Router → Retrieval → kho văn bản → LLM → Grounding Gate, log có cấu trúc | [sơ đồ kiến trúc](architecture/system_architecture.drawio), `monitoring/structured_logger.py` |
| Slide 16 Mô tả, nguồn, khối lượng, chất lượng dữ liệu | Đạt: Corpus v3 592 văn bản, 46.915 đoạn; nguồn chính vbpl.vn (408 văn bản), thuvienphapluat.vn (106), cổng thông tin Chính phủ, Tạp chí Tòa án; lỗi đã biết ghi theo từng bản phát hành | [release Corpus v3 đã vá](reports/corpus_releases/corpus_20261207_0490d2d4744a.md) |
| Slide 16 Tách tập, ground truth, không chỉnh trên tập Test | Đạt: Dev v2 (300 câu có căn cứ, 60 câu âm) để chỉnh; Test v2 (150 + 60) đóng băng bằng hash và chỉ chạy một lần | `docs/freezes/test_v2/test_v2_freeze.json`, `docs/freezes/consumed_test_sets.json` |
| Slide 16 Annotation methodology | **Một phần**: Gold do Claude rà theo quy trình ghi trong báo cáo rà, Dev 5 xác nhận; không có người rà chéo độc lập, không tính Cohen's κ | [rà Gold Dev v2](reports/benchmark_v2/dev_v2_gold_review/README.md), [rà Gold Test v2](reports/benchmark_v2/test_v2_gold_review/README.md) |
| Slide 17 Baseline | Đạt: BM25, Dense, Hybrid, Hybrid + Reranker; LLM không RAG (zero-shot) so với RAG. So sánh câu trả lời với baseline chỉ có trên Corpus v1 (28 văn bản) | [baseline](docs/baseline_report.md), `evaluation/results/metrics_A_B_results/` |
| Slide 18 Evaluation plan viết trước | Đạt: KPI và mục tiêu trong BRD, định nghĩa metric (13/11), quy trình Test v2 (SRS D-22, 03/12) có trước lượt chạy 06/12 | [BRD](docs/BRD.md), [định nghĩa metric](evaluation/metric_definitions_v1.md), [SRS](docs/SRS.md) |
| Slide 18 Error analysis | Đạt: nguyên nhân từng trích dẫn trượt, Recall theo loại văn bản, router chặn nhầm, hướng sửa | [Test v2 official, mục Phân tích lỗi truy hồi](reports/benchmark_v2/test_v2_official/README.md) |
| Slide 19 Demo có failure case | Đạt: câu hỏi thật (Dev v2) → xử lý → kết quả → trích dẫn → failure case (câu thừa kế bị từ chối nhầm) → kết quả đo | [runbook demo, mục 3](docs/demo_runbook.md) |
| Slide 20 Checklist 7 yếu tố | Đủ 7 yếu tố có bằng chứng; Evaluation có số định lượng nhưng KPI truy hồi và trích dẫn chưa đạt | các dòng trên |
| Tóm tắt bản án (Project 5) | Có chức năng và có trong demo; chưa đo theo mục tiêu đánh giá của Project 5 | [runbook demo, mục 3](docs/demo_runbook.md) |
