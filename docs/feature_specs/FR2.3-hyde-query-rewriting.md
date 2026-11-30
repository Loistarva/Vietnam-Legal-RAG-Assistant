# Feature spec: viết lại truy vấn bằng HyDE

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR2.3; ràng buộc FR4.4 (prompt dùng câu gốc), FR5.x (Gate dùng câu gốc), NFR7.2 (log), FR3.3-AC1 (đếm lời gọi) |
| Khối trên sơ đồ | SuperRouter (Intent Routing · **HyDE Query Rewriting** · Metadata Filters Extraction) → Metadata & Temporal Pre-filter → BM25 ∥ Dense (phần Retrieval, chuẩn bắt buộc) |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | **Deferred (SRS 2.3.0 — D-20)** |
| Sprint dự kiến | Sau 13/12/2026 (đánh giá lại sau khi có LiteLLM Proxy + số đo Corpus v3) |
| Owner code | `agent/router/hyde.py` (Dev 4), `retrieval/hybrid_retriever.py` (Dev 4), `generation/prompts/` (Dev 3) |

> **Ghi chú hoãn (SRS 2.3.0):** Giữ kiến trúc **1 LLM call/câu** cho đường Q&A chính để ổn định trên GPU 4 GB (tránh swap VRAM giữa Qwen 7B ↔ BGE-M3/Reranker) và không xâm lấn sâu vào module của Dev 3/Dev 4 cho tính năng tắt mặc định (`FR2.3` là "nên"). Nếu sau này kích hoạt lại qua LiteLLM Proxy (cloud/model nhẹ), cần mở rộng `ModelGateway.generate` nhận per-call options (`num_predict`, `temperature`, `timeout_seconds`) và đưa cờ `hyde.*` vào cả khóa Answer Cache lẫn Retrieval Cache. Nội dung dưới đây giữ làm đặc tả tham khảo.

## 1. Mục tiêu

Câu hỏi của người dùng thường ngắn và dùng từ đời thường ("vợ bỏ đi lâu rồi có ly hôn được không"), trong khi văn bản luật dùng thuật ngữ ("tuyên bố mất tích", "ly hôn với người bị tuyên bố mất tích"). HyDE (Hypothetical Document Embeddings) cho model viết một đoạn văn bản giả định kiểu điều luật trả lời câu hỏi, rồi dùng đoạn đó để tìm bằng vector; đoạn giả gần văn bản thật về từ vựng hơn câu hỏi. FR2.3 là "nên": làm nếu tăng độ phủ mà không phá ràng buộc. Gắn với BO-01 (Recall@5).

## 2. Phạm vi

- **Làm:** sinh đoạn giả định qua Model Gateway (spec FR6.3), dùng cho **nhánh Dense**; nhánh BM25 và reranker vẫn dùng câu gốc; ghi trace/log theo NFR7.2; cờ tắt mặc định; đo trên Dev-45.
- **Không làm:** dùng đoạn giả định trong prompt, trong Gate, hay hiển thị cho người dùng; sinh nhiều đoạn (multi-HyDE); viết lại câu hỏi dạng khác (query expansion bằng từ đồng nghĩa); bật cho chạy lô official.

## 3. Thiết kế

### 3.1. Luồng

```
AskService (action = LEGAL_RETRIEVAL, hyde.enabled)
  → hypo = HydeRewriter.rewrite(query, as_of_date)             # agent/router/hyde.py; 1 lời gọi model
        lỗi/timeout/đầu ra rỗng → hypo = None, ghi hyde.status = "failed:<lý do>"
  → pipeline.run(query, …, dense_query = f"{query}\n{hypo}" nếu hypo else None)
       → RetrievalPipeline.run(query, dense_query=…)
            BM25: query gốc
            Dense: dense_query nếu có, không thì query
            RRF như cũ
            Cross-Encoder: chấm (query gốc, candidate_text)      # bắt buộc câu gốc
  → Confidence, MMR, Parent, Prompt (câu gốc), Gate (câu gốc)
```

- Dense dùng **câu gốc nối đoạn giả định** (không chỉ đoạn giả định): giữ thông tin gốc khi đoạn giả định lệch chủ đề.
- Reranker luôn chấm theo câu gốc: đoạn giả định chỉ mở rộng tập ứng viên, không được quyết định thứ hạng cuối (đoạn giả định có thể "bịa" điều luật).
- Lỗi HyDE không làm hỏng request: tiếp tục với câu gốc. Đây không phải fallback im lặng: trace `hyde.status` và log `hyde_failed` ghi rõ.

### 3.2. Prompt HyDE (`generation/prompts/hyde_v1.md`, mới)

Nội dung (tiếng Việt), ý chính:
- "Viết một đoạn ngắn (tối đa 120 từ) theo văn phong điều luật Việt Nam về hôn nhân và gia đình, có thể trả lời câu hỏi dưới đây. Chỉ viết nội dung, không ghi số hiệu văn bản, không ghi số Điều, không giải thích."
- Câu hỏi; không đưa `as_of_date` vào (đoạn giả định chỉ phục vụ tìm kiếm; bộ lọc hiệu lực lo thời gian).
- Không ghi số hiệu/số Điều để đoạn giả định không kéo truy xuất về văn bản sai (một số hiệu bịa có thể khớp mạnh với BM25 nếu sau này dùng cho BM25).

Gọi `ModelGateway.generate(prompt, query_id, run_mode="C_production_rag", prompt_version="hyde_v1", structured_output=False)`; tham số sinh riêng: `num_predict = 200`, `temperature = 0`, `timeout_seconds = 30` (cấu hình HyDE, không dùng `local_qwen.yaml` cho các giá trị này). Đầu ra: `LLMResponse.answer` cắt khoảng trắng; rỗng hoặc chứa ký tự CJK (cùng hàm Gate dùng: `orchestration/rag_pipeline.py::count_cjk_chars`) → coi là lỗi `failed:invalid_output`.

Hash prompt HyDE và phiên bản ghi vào trace (`hyde.prompt_version`, `hyde.prompt_sha256`); kiểm toàn vẹn template như FR4.6-AC2 (`verify_prompt_template_integrity`).

### 3.3. Thay đổi interface

- `RetrievalPipeline.run(..., dense_query: str | None = None)` (`reranking/pipeline.py`); `HybridRetriever.search(..., dense_query=None)` (`retrieval/hybrid_retriever.py`) chuyển `dense_query or query` cho nhánh dense, `query` cho BM25. Retriever nhánh không nhận tham số mới (Protocol cũ không đổi).
- `CandidateSource.fetch(..., dense_query=None)`; `PrecomputedRerankedSource` gặp `dense_query` khác `None` → lỗi rõ ràng "HyDE không áp dụng cho chế độ precomputed" (artifact đã truy xuất sẵn, không thể đổi truy vấn dense).
- Contract `schemas/models.py` không đổi (`RetrievalBundle` ghi truy vấn dense dưới dạng hash trong `retrieval_trace`, không thêm trường).

### 3.4. Log, trace, đếm lời gọi

- NFR7.2 cấm ghi nguyên văn câu hỏi/prompt khi chưa bật debug; FR2.3 ghi "câu viết lại được ghi log". Cách hiểu đề xuất (sửa câu chữ FR2.3 ở SRS 2.3.0): log luôn ghi `hyde_sha256` và `hyde_chars`; nguyên văn đoạn giả định chỉ ghi khi bật debug (`PIIMasker(debug=True)`, `monitoring/structured_logger.py::_DEBUG_KEYS` thêm `hyde_text`).
- Sự kiện stage `router`: `hyde_generated` (`ok`/`failed`), metadata `hyde_status`, `hyde_sha256`, `hyde_chars`, `duration_ms`, `llm_model`. Không dùng event type `generation_started` (để `llm_calls` chỉ đếm lời gọi sinh câu trả lời, README mục 5.2).
- `retrieval_trace.hyde = {"enabled", "status", "prompt_version", "prompt_sha256", "text_sha256", "chars", "latency_ms", "model"}`; `retrieval_trace.hyde_calls = 0|1`.
- Cache truy xuất (spec FR2.9): khóa thêm `hyde.enabled`, `hyde.prompt_version`, `model` của HyDE.

## 4. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `enabled` | `false` | `configs/hyde.yaml` (mới) | Tầng B; bật chỉ khi đạt mục 6 |
| `prompt_version` | `hyde_v1` | như trên | |
| `num_predict` | 200 | như trên | ~120 từ tiếng Việt |
| `timeout_seconds` | 30 | như trên | Giới hạn latency thêm |
| `dense_query_mode` | `original_plus_hypothesis` | như trên | Mục 3.1 |

## 5. Tiêu chí chấp nhận

- **FR2.3-AC1** Given HyDE bật và generator giả trả đoạn "Người bị tuyên bố mất tích…", When pipeline live (retriever giả ghi đầu vào) chạy, Then nhánh BM25 nhận câu gốc, nhánh Dense nhận `"<câu gốc>\n<đoạn giả định>"`, Cross-Encoder nhận câu gốc.
- **FR2.3-AC2** Prompt sinh câu trả lời và đầu vào Gate chứa câu gốc, **không** chứa đoạn giả định (kiểm bằng generator giả ghi prompt).
- **FR2.3-AC3** Given HyDE lỗi (`LLM_TIMEOUT` giả, đầu ra rỗng, hoặc có ký tự Hán), Then request vẫn chạy với câu gốc cho cả hai nhánh, `retrieval_trace.hyde.status` bắt đầu bằng `failed:`, log có `hyde_generated` trạng thái `failed`.
- **FR2.3-AC4** Given HyDE bật và Confidence Filter từ chối, Then `llm_calls = 0` (FR3.3-AC1 giữ nguyên), `hyde_calls = 1`.
- **FR2.3-AC5** Log mặc định không chứa nguyên văn đoạn giả định, chỉ `hyde_sha256`, `hyde_chars`; với debug bật thì có `hyde_text`.
- **FR2.3-AC6** Given câu xã giao, ngoài phạm vi, hoặc chế độ precomputed (lỗi rõ ràng nếu cố truyền `dense_query`), Then HyDE không chạy.
- **FR2.3-AC7** Given manifest official, Then HyDE tắt bắt buộc; `scripts/run_rag_batch.py` ghi `hyde_enabled = false` (đã có khóa này, giữ nguyên).
- **FR2.3-AC8** Template `hyde_v1` bị sửa mà không đổi `prompt_version` → test toàn vẹn prompt báo lỗi.

## 6. Cách đo

| Chỉ số | Tập dữ liệu | Cách tính | Ngưỡng đạt để bật `enabled = true` |
| --- | --- | --- | --- |
| Recall@5, MRR@5 sau rerank | Dev-45, live (ES + Qdrant + reranker + Qwen cho HyDE) | `evaluation/metrics.py`, có/không HyDE | Recall@5 tăng ≥ 0,02 và không câu nào mất Gold đang có trong Top-5 không HyDE |
| Recall@50 trước rerank (độ phủ) | như trên | | ghi lại |
| Latency thêm | như trên, máy dev | p50/p95 của `hyde.latency_ms` | ghi lại; báo TL nếu p95 > 20 s |
| Tỷ lệ HyDE lỗi | như trên | `status = failed:*` | ghi lại |

Kỳ vọng thực tế: Qwen 7B trên GPU 4 GB thêm khoảng 5–15 s mỗi câu, nên HyDE nhiều khả năng giữ tắt cho demo; spec vẫn yêu cầu code và test để có thể bật khi có phần cứng tốt hơn. Báo cáo `reports/sprint14/hyde_dev.md`.

## 7. Ảnh hưởng tới phần đã có

- Khi tắt: không đổi gì (kiểm bằng toàn bộ test hiện có).
- Khi bật: thêm latency; BO-01 có thể đổi; cache truy xuất có khóa khác.
- Chạy lại: FR2.4 (bộ lọc hiệu lực vẫn áp cho nhánh Dense với truy vấn mới), FR2.5–FR2.8, FR4.4, FR4.6, FR1.9.

## 8. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Đoạn giả định bịa nội dung, kéo về chunk sai | Reranker chấm theo câu gốc; Dense dùng câu gốc + đoạn giả định; đo "không mất Gold" |
| Lộ nội dung qua log | Hash mặc định, nguyên văn chỉ khi debug |
| Latency | Tắt mặc định; timeout 30 s |
| Model trả tiếng Trung | Kiểm CJK, coi là lỗi, dùng câu gốc |

## 9. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| HyDE cho nhánh nào | Chỉ Dense; BM25 và reranker dùng câu gốc | |
| Cách hiểu "câu viết lại được ghi log" | Hash mặc định, nguyên văn khi debug; sửa câu FR2.3 | |
| Đếm lời gọi | `hyde_calls` riêng, `llm_calls` giữ nghĩa | |

## 10. Bằng chứng khi xong

> Điền khi khối hoàn thành: `test/agent/test_hyde.py`, `test/orchestration/test_hyde_pipeline.py`, báo cáo `reports/sprint14/hyde_dev.md`, commit, dòng ma trận FR2.3.
