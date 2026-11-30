# Feature spec GĐ3 — tổng quan và kế hoạch tới 13/12/2026

Thư mục này chứa feature spec cho các yêu cầu GĐ3 của SRS (mục 11). Mỗi spec được duyệt qua PR trước khi code; sau khi duyệt, các tiêu chí chấp nhận trong spec có hiệu lực như tiêu chí của SRS (Definition of Ready, SRS mục 10.1). File này gom những gì dùng chung cho mọi spec: danh sách khối triển khai vs hoãn, thứ tự làm, thay đổi contract `week14_v1.0` và SRS 2.3.0, chính sách đo, và ranh giới module nhằm **giữ hệ thống RAG chuẩn, ổn định (1 LLM call/câu trên GPU 4 GB, sẵn sàng cho Corpus v3 580+ văn bản) và ít xâm lấn nhất vào code của 4 dev còn lại**.

Căn cứ: SRS 2.2.0 trên `testing` `0e1bb3d` (phần Q&A kế thừa 2.1.3), BRD 2.2.0, sơ đồ `architecture/system_architecture.drawio`, code trên `testing` `0e1bb3d` và PR #78 (coi như nền bắt buộc trước Đợt 0).

## 1. Danh sách spec (phạm vi chốt cho SRS 2.3.0)

### 1.1. Các khối triển khai (7 khối lõi RAG GĐ3)

| File | Yêu cầu SRS | Khối trên sơ đồ | Trạng thái spec | Phụ thuộc |
| --- | --- | --- | --- | --- |
| [FR3.2-mmr-top10.md](FR3.2-mmr-top10.md) | FR3.2, FR2.8 (Top-10), D-04, D-13 | Cross-Encoder → Top-10 → Confidence Threshold Filter (MMR) | Ready | Đợt 0 (freeze v1 → v2) |
| [FR2.2-metadata-filter-extraction.md](FR2.2-metadata-filter-extraction.md) | FR2.2 | SuperRouter / Metadata Filters Extraction → Metadata & Temporal Pre-filter | Ready | Contract `week14_v1.0` (`MetadataFilters`) |
| [FR6.3-model-router-fallback.md](FR6.3-model-router-fallback.md) | FR6.1 (GĐ3), FR6.3, NFR3.5, NFR8.1 | Model Gateway (**LiteLLM Proxy gốc**, Docker), Model Router, Cascading Fallback Matrix & Retry | Ready | — |
| [FR2.9-caches.md](FR2.9-caches.md) | FR2.9, FR6.5, NFR2.2, phần cache của FR8.9 | Query & Reranker Cache, Prompt Cache (exact-match in-memory; bỏ Semantic Retrieval Cache) | Ready | Contract `week14_v1.0`, FR3.2 |
| [NFR3.2-IR2.4-rate-limit-websocket.md](NFR3.2-IR2.4-rate-limit-websocket.md) | NFR3.2 *(IR2.4 WebSocket: Deferred, giữ SSE)* | Rate Limiter | Ready | Contract `week14_v1.0` (`RATE_LIMITED`) |
| [FR7-sessions-recents.md](FR7-sessions-recents.md) | FR7.2, FR7.3, FR7.4, FR7.5 (API), FR3.5, NFR7.1, D-14 *(IR1.8 Recents JS UI: Deferred)* | Session & History Manager (SQLite), Active Clarification nhiều lượt | Ready | PR #78, contract `week14_v1.0` |
| [FR8.9-FR8.10-corpus-release.md](FR8.9-FR8.10-corpus-release.md) | FR8.9 (tự động), FR8.10 | Knowledge Base (phục vụ nạp Corpus v3 ~580+ văn bản) | Ready | FR2.9 (xóa cache), FR3.2 |

### 1.2. Các khối hoãn (`Deferred` trong SRS 2.3.0 — giữ lại spec làm tham khảo sau 13/12)

| File | Yêu cầu SRS | Lý do hoãn |
| --- | --- | --- |
| [FR2.3-hyde-query-rewriting.md](FR2.3-hyde-query-rewriting.md) | FR2.3 ("nên") | Thêm 1 LLM call trước Retrieval gây swap VRAM trên GPU 4 GB (Qwen ↔ BGE-M3/Reranker) và tăng latency; giữ kiến trúc 1 LLM call/câu, chỉ đánh giá lại sau khi có LiteLLM Proxy + số đo Corpus v3 |
| [FR3.1-FR5.3-llm-judge-semantic-gate.md](FR3.1-FR5.3-llm-judge-semantic-gate.md) | FR3.1 (LLM Judge), FR5.3 ("nên") | Thêm 1–2 LLM call/câu (đẩy p95 > 120 s trên GPU 4 GB), Qwen 7B tự chấm dễ self-bias/false-fail, đòi gán nhãn tay từng claim, và đụng sâu `grounding/` (Dev 1) + `QwenGateway` (Dev 3). Prompt `v1.3` (`abstained` + `missing_facts`) + Deterministic Gate + MMR đã đạt chuẩn RAG |
| [IR1.7-reactjs.md](IR1.7-reactjs.md) | IR1.7 (ReactJS) | D-20 Phương án A: giữ 1 UI Streamlit duy nhất, không nhân đôi toolchain Node/TS song song với code Dev 2 |
| [FR9.11-dashboard.md](FR9.11-dashboard.md) | FR9.11 ("nên") | Công cụ phụ trợ, không ảnh hưởng chất lượng RAG; báo cáo Markdown + metrics JSON hiện đã đủ |
| *(trong NFR3.2-IR2.4)* | IR2.4 (WebSocket) | SRS ghi WebSocket chỉ là phương án thay thế cho SSE; SSE `sse_v2` đã hoàn chỉnh và đang dùng |
| *(trong FR7)* | IR1.8 (Recents JS `localStorage`) | Tránh viết custom HTML/JS component `postMessage` dễ lỗi rerun trong `frontend/` của Dev 2; chỉ giữ API phiên backend + luồng hội thoại nhiều lượt tối giản trên Streamlit |

## 2. Thứ tự làm (01/12–13/12)

| Đợt | Ngày | Việc | Điều kiện bắt đầu |
| --- | --- | --- | --- |
| 0 | 01/12 | Merge PR #78 vào `testing` (nền `StageEmitter.context`, FR7.1); duyệt PR #79 này; SRS 2.3.0 (mục 5.2); contract `week14_v1.0` (kế thừa từ `week10_v1.1`, không chờ PR #72) vào `schemas/models.py`, `schemas/generated/`, `api/openapi.json`; hợp nhất `SAFE_METADATA_KEYS`; lưu bản freeze v1 (`docs/freezes/v1_28docs/`); thêm script kiểm marker NFR6.2 + đăng ký marker `live` trong `pytest.ini` | PR #78 & PR #79 sẵn sàng |
| 1 | 02–04/12 | `FR3.2` MMR + Top-10 (cập nhật `reranking/config.yaml`, 4 script, freeze manifest); `FR2.2` Metadata Filter Extraction; `FR6.3` LiteLLM Proxy (Docker) + `OpenAICompatibleGateway` | Đợt 0 xong |
| 2 | 05–07/12 | `NFR3.2` Rate Limiter; `FR2.9` + `FR6.5` Exact-match Caches | Đợt 1 xong (`FR3.2` + `FR6.3` đã merge) |
| 3 | 08–10/12 | `FR7` + `FR3.5` SQLite Sessions & Multi-turn Clarification 2 vòng; `FR8.9`/`FR8.10` Corpus Release CLI | Đợt 2 xong (nối 1 lần với Cache & Rate Limit) |
| 4 | 11–13/12 | Nạp Corpus v3 (580+ văn bản) qua `corpus_release.py`, cập nhật Test v2 freeze, đo Dev-45/Dev30, live E2E, cập nhật ma trận truy vết & báo cáo | Đợt 1–3 xong |

Mỗi khối ra PR riêng base `testing`. Một khối xong khi đạt mục *Bằng chứng khi xong* của spec đó.

## 3. Quy ước chung cho mọi spec

1. **Không trả lời nào tới người dùng mà chưa qua Grounding Gate** (SRS 2.2 nguyên tắc 1). Cache, LiteLLM fallback, phiên đều không được mở đường vòng qua Gate. Câu trả lời lấy từ Answer Cache chỉ hợp lệ nếu lúc lưu nó đã qua Gate với đúng khóa phiên bản hiện hành và không đến từ tầng fallback.
2. **`as_of_date` là một phần của câu hỏi** (SRS 2.2 nguyên tắc 2): mọi khóa cache, mọi bộ lọc, mọi bản ghi phiên đều mang `as_of_date`. Bộ lọc hiệu lực theo thời gian không bao giờ bị bỏ, kể cả khi bỏ bộ lọc metadata (`FR2.2`) hoặc khi chuyển tầng model (`FR6.3`).
3. **Kiến trúc 1 LLM call/câu trên đường Q&A chính:** Chỉ bước Generation gọi LLM (thêm tối đa 1 lần Regeneration khi Gate FAIL lỗi sửa được theo `FR5.6`). Không thêm LLM call phụ trước Retrieval hay sau Gate ở đợt này.
4. **Lượt chạy official không đổi:** `scripts/run_rag_batch.py` với `--allow-test-split` hoặc manifest `official=True` luôn dùng `QwenGateway` (Ollama native, giữ trọn `model_digest`, `ollama_version`, duration metrics), cache tắt, fallback khóa (`fallback_locked=true`), metadata extraction tắt mặc định. `model_gateway/run_metadata.py::validate_run_manifest` kiểm các cờ mới; manifest cũ thiếu cờ được đọc là "tắt".
5. **Quản lý cấu hình đã khóa (Freeze v1 → v2, SRS 12.1):**
   - Bản freeze Test 30 (28 văn bản, `7105c484…`) được sao lưu chỉ đọc vào `docs/freezes/v1_28docs/` làm hồ sơ tái lập cho kết quả official `evaluation/results/test/20261128_*` (không bao giờ ghi đè kết quả cũ).
   - `docs/test_run_config_freeze.json` là manifest của cấu hình Test hiện hành: được cập nhật kèm commit riêng khi `FR3.2` đổi `reranking/config.yaml`, và cập nhật tiếp cùng `test_questions_freeze.json` + `test_gold_freeze.json` khi lên Corpus v3 / Test v2. Nhờ đó `test/test_run_final_test.py::test_committed_freeze_manifests_match_current_test_inputs` luôn xanh trên CI.
6. **Test không cần dịch vụ thật** (NFR6.3): LiteLLM Proxy, Ollama, ES, Qdrant đều có bản giả trong bộ nhớ / HTTP mock; SQLite dùng `InMemorySessionStore` hoặc `tmp_path`. Test cần dịch vụ thật đánh dấu `@pytest.mark.live` (đăng ký trong `pytest.ini` ở Đợt 0) và không chạy trong CI mặc định (`HF_HUB_OFFLINE=1`).
7. **Marker yêu cầu (NFR6.2):** mỗi tiêu chí trong spec có ít nhất một test gắn `@pytest.mark.req("<mã>-ACk")`. Mã AC tiếp nối AC đã có trong SRS và **duy nhất trên toàn bộ thư mục `docs/feature_specs/`**. Đợt 0 tạo `scripts/check_req_markers.py` (quét `docs/SRS.md` + `docs/feature_specs/*.md` đối chiếu `test/`) để CI kiểm NFR6.2.
8. **Log & `SAFE_METADATA_KEYS`:** Dùng `orchestration/events.py::StageEmitter` và `monitoring/structured_logger.py`. Đợt 0 **hợp nhất một nguồn `SAFE_METADATA_KEYS` duy nhất** (import từ `orchestration/events.py` hoặc test bắt buộc `events.SAFE_METADATA_KEYS <= structured_logger.SAFE_METADATA_KEYS`) để tránh `sanitize_event` âm thầm xóa khóa metadata mới của GĐ3. Không ghi nguyên văn câu hỏi, prompt hay câu trả lời khi chưa bật debug (`NFR7.2`).
9. **Ranh giới code của 4 dev còn lại:** ~90% code mới đặt trong thư mục mới hoặc thư mục của Dev 5 (`reranking/mmr.py`, `caching/`, `sessions/`, `api/`, `model_gateway/openai_compatible.py`, `scripts/corpus_release.py`, `configs/`). Không sửa `grounding/` (Dev 1), không sửa `generation/prompts/` (Dev 3), không sửa logic `QwenGateway` (Dev 3), không sửa `rule_router.py` (Dev 4), và giữ thay đổi trong `frontend/` (Dev 2) ở mức tối thiểu.

## 4. Chính sách đo khi chuyển sang Corpus v3 / Test v2

Test 30 v1 (28 văn bản) đã đóng băng và không chạy lại trên cấu hình mới (D-12). Khi hiệu chỉnh tham số GĐ3 (λ của MMR, quy tắc metadata extraction…):

- Trước khi Corpus v3 merge: chọn tham số trên **tập chỉnh Dev-45** (45 câu `source_checked` trong `data/benchmark/queries_dev.json` trừ 30 ID official `evaluation/manifests/dev_gold_30_manifest.json`, cộng tập câu âm v2 `evaluation/negative_set/dev_negative_queries_v2.jsonl`). Ghi SHA-256 danh sách ID vào báo cáo.
- Sau khi Corpus v3 (580+ văn bản) merge: chạy lại `scripts/corpus_release.py regress` trên Dev-45, kiểm tra Gold anchor, rồi khóa Test v2 mới cho đánh giá KPI cuối.
- Dev30 chỉ để theo dõi, không dùng chọn tham số. Báo cáo ghi rõ cấu hình máy chạy (`D-10`; máy dev: Windows 11, RTX 3050 Ti 4 GB, Qwen 2.5 7B qua Ollama).

## 5. Thay đổi contract và SRS cần làm ở Đợt 0

### 5.1. Contract `week14_v1.0` (`schemas/models.py`, kế thừa trực tiếp `week10_v1.1`)

*(Không phụ thuộc PR #72 `week12_v1.0` Summarization; nếu PR #72 merge trước hoặc sau sẽ ghép độc lập các trường của phân hệ tóm tắt.)*

| Thay đổi | Spec | Tương thích ngược |
| --- | --- | --- |
| `SchemaVersionType` thêm `"week14_v1.0"`; `SCHEMA_VERSION = "week14_v1.0"` | tất cả | Bản ghi `week10_v1.0`/`v1.1` vẫn hợp lệ |
| `AskResponse.session_id: str \| None = None` | FR7 | Trường mới, mặc định `None` |
| `EventStage` thêm `"session"` và `"cache"` | FR7, FR2.9 | Thêm giá trị `Literal` |
| `ErrorCode` thêm `"RATE_LIMITED"` (HTTP 429, body `ApiError` dùng `ValidationDetail` hiện có + header `Retry-After`) | NFR3.2 | Thêm giá trị |
| `ErrorCode` thêm `"CLARIFICATION_LIMIT"` (ABSTAIN, HTTP 200) và `"SESSION_NOT_FOUND"` (HTTP 404, chỉ endpoint phiên) | FR7 (FR3.5, FR7.5) | Thêm giá trị |
| `_ABSTAIN_ERROR_CODES` thêm `"CLARIFICATION_LIMIT"`; validator `AskResponse` kiểm `CLARIFICATION_LIMIT` bắt buộc `grounding_status = "NOT_RUN"` và `abstention_message` không rỗng | FR7 (FR3.5) | Giữ nguyên các nhánh cũ |
| `MetadataFilters` thêm `document_ids`, `article_ids`, `clause_ids` (`list[str] \| None`, 1–30 phần tử, không trùng; cấm đặt đồng thời `document_id` và `document_ids`, tương tự `article_id`/`clause_id`) | FR2.2 | Trường mới, mặc định `None`; trường cũ giữ nguyên |
| Model mới cho API phiên (`StrictBaseModel`, `extra="forbid"`): `SessionLookupRequest`, `SessionSummary`, `SessionLookupResponse`, `SessionTurnsRequest`, `SessionTurn`, `SessionTurnsResponse`, `SessionDeleteRequest` | FR7 | Model mới |
| `AskTimings` thêm `cache_lookup_ms: float \| None = None` | FR2.9 | Trường mới, mặc định `None` |

*(Ghi chú: Không thêm `JudgeVerdict`/`ClaimVerdicts` vì `FR3.1` Judge và `FR5.3` đã hoãn. Không thêm `"session"` vào `RAGOutputRecord.AbstentionSource` vì `CLARIFICATION_LIMIT` được xử lý ở lớp `AskService` / `AskResponse` — `RAGOutputRecord` của lượt cuối vẫn ghi đúng đầu ra thực của `RAGPipeline` với `grounding_status = "NEEDS_CLARIFICATION"`, `abstention_source = "model"`, `llm_calls >= 1`, không phá invariant của `RAGOutputRecord.check_abstention_fields`.)*

### 5.2. SRS 2.3.0 (bản sửa cùng Đợt 0)

| Chỗ sửa | Nội dung |
| --- | --- |
| Lịch sử phiên bản | Thêm 2.3.0: duyệt các feature spec GĐ3 (7 khối lõi), hoãn 7 mục ngoài trọng tâm/quá tải GPU 4 GB, chốt contract `week14_v1.0` |
| FR7.5, D-14 | Chuyển trạng thái `FR7.5` (API phiên) và `D-14` từ `Proposed (2.1.3)` sang `Approved` để đạt DoR (SRS 10.1 #1) |
| Các mục `Deferred` | Đánh dấu `Deferred (SRS 2.3.0)` kèm lý do cho: `FR2.3` (HyDE), `FR3.1` (phần LLM Judge), `FR5.3` (Semantic Gate), `FR9.11` (Dashboard), `IR1.7` (ReactJS, D-20 A), `IR1.8` (Recents JS UI), `IR2.4` (phần WebSocket — giữ SSE) |
| FR2.2 | Ghi rõ cơ quan ban hành và năm ban hành được quy về tập `document_ids` qua danh mục văn bản, và bỏ lọc khi số văn bản khớp vượt trần (`filter_too_broad`) |
| FR2.8, D-04, D-13 | Ghi `rerank_output_k = 10` và `max_evidence = 5` trong `reranking/config.yaml`, có hiệu lực cùng MMR (`FR3.2`), kèm chính sách lưu trữ freeze v1 và cập nhật freeze v2 |
| FR2.9 | Làm rõ: cache câu trả lời và cache truy xuất dùng **khớp chính xác sau chuẩn hóa** để bảo đảm an toàn ngữ nghĩa pháp lý; cache ngữ nghĩa là tùy chọn (không bật trong GĐ3) |
| FR6.1, FR6.3 | Ghi rõ triển khai **LiteLLM Proxy (Docker)** làm tầng Model Router + Cascading Fallback + OpenAI-Compatible Interface cho Production API; giữ `QwenGateway` (Ollama native) cho Official Run |
| FR7.1-AC1 | Đổi thành: mọi sự kiện log của request mang cùng một giá trị nhận diện phiên (`session_hash` HMAC khi Session Manager bật); sửa mục 5.6 bỏ trường top-level `LogEvent.session_id` (lưu `session_hash` trong `masked_metadata`) |
| FR9.9-AC1 | Cho phép stage `cache` (sau `router`, trước `retrieval`; khi answer hit thì chuỗi là `api`, `router`, `cache`, `response`) và stage `session` |
| 5.3.4 & 5.3.5 | 5.3.4 thêm: `RATE_LIMITED` → HTTP 429 (`ApiError` + header `Retry-After`); `SESSION_NOT_FOUND` → HTTP 404 (chỉ endpoint phiên); `CLARIFICATION_LIMIT` → `status = ABSTAIN`, HTTP 200, `grounding_status = NOT_RUN`. 5.3.5 thêm: `CLARIFICATION_ROUNDS_EXCEEDED` → `CLARIFICATION_LIMIT` |
| 5.5 & 5.6 | 5.5 thêm Protocol: `SessionStore`, `CacheBackend`; `CandidateSource.fetch` thêm `metadata_filters` tùy chọn. 5.6 chuyển các dòng `week14_v1.0` ở bảng 5.1 |
| 8 (mới D-16 … D-20) | Ghi kết quả chốt theo mục 6 dưới đây |
| 2.3 | Thêm thư mục/file mới: `sessions/`, `caching/`, `api/routes/sessions.py`, `api/rate_limit.py`, `model_gateway/openai_compatible.py`, `agent/router/metadata_extraction.py`, `reranking/mmr.py`, `scripts/corpus_release.py`, `scripts/cache_admin.py`, `scripts/purge_expired.py`, `scripts/check_req_markers.py`, `configs/{metadata_extraction,sessions,cache,api_limits,corpus_release,litellm_config}.yaml`, `docs/freezes/v1_28docs/` |

## 6. Quyết định đã chốt

| Mã | Câu hỏi | Kết quả chốt | Spec |
| --- | --- | --- | --- |
| D-14 | Phiên thuộc về ai khi chưa có tài khoản | **Phương án A:** client giữ `session_id` do server sinh (`s_<32 chars>`), không đặt trong URL; bản Streamlit giữ tối giản trong phiên làm việc (hoãn custom JS `localStorage` `IR1.8`) | FR7 |
| D-16 | Backend lưu phiên, cache, rate limit | **SQLite** (thư viện chuẩn, `PRAGMA foreign_keys = ON`, WAL) cho phiên; **in-memory** cho cache và rate limit (có Protocol sạch để cắm Redis/Postgres sau). Không thêm dependency `redis`/`psycopg` vào `requirements.txt` | FR7, FR2.9, NFR3.2 |
| D-17 | Tên phiên bản contract | `week14_v1.0` (kế thừa trực tiếp `week10_v1.1`) | README |
| D-18 | Độ đo tương đồng cho MMR | `struct_jaccard_v1` (kết hợp cùng parent/Điều và Jaccard trên `chunk_text`), không cần model | FR3.2 |
| D-19 | Kiến trúc Model Router & Fallback | **LiteLLM Proxy gốc (Docker `ghcr.io/berriai/litellm`)** trong `docker-compose.yml` + `model_gateway/openai_compatible.py` (~100 dòng, có `PIIMasker`); giữ nguyên `QwenGateway` cho Official Run & chế độ local không Docker | FR6.3 |
| D-20 | Các mục hoãn ngoài lõi RAG chuẩn | **Hoãn (`Deferred`):** `IR1.7` (ReactJS), `IR2.4` (WebSocket), `FR9.11` (Dashboard), `IR1.8` (Recents JS UI), `FR2.3` (HyDE), `FR3.1` (LLM Judge), `FR5.3` (Semantic Gate) | README |

## 7. Hướng dẫn cho người hiện thực (kể cả AI)

- Đọc README này, rồi đúng một spec đang làm, rồi các file code mà spec dẫn. Không suy diễn yêu cầu ngoài spec; thiếu thông tin thì dừng và hỏi (`AGENTS.md`).
- Trước khi code từng khối, kiểm lại tên hàm/khóa trên nhánh `testing` mới nhất (`git grep`).
- Không tự sửa contract, SRS, dữ liệu đóng băng hay kết quả official ngoài phạm vi Đợt 0 (hoặc bước cập nhật freeze có chủ đích của `FR3.2` / Corpus v3).
- Mỗi PR: ghi mã yêu cầu và mã AC trong mô tả; chạy `ruff` (`--select E9,F63,F7,F82` + file đã đổi), `pytest` xanh và `scripts/check_req_markers.py` xanh; cập nhật ma trận truy vết và mục *Bằng chứng khi xong* của spec.
