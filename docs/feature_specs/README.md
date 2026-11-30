# Feature spec GĐ3 — tổng quan và kế hoạch tới 13/12/2026

Thư mục này chứa feature spec cho các yêu cầu GĐ3 của SRS (mục 11). Mỗi spec phải được Tech Lead duyệt qua PR trước khi code; sau khi duyệt, các tiêu chí chấp nhận trong spec có hiệu lực như tiêu chí của SRS (Definition of Ready, SRS mục 10.1). File này gom những gì dùng chung cho mọi spec: danh sách, thứ tự làm, thay đổi contract và SRS, chính sách đo, quy ước cho người (và AI) hiện thực.

Căn cứ: SRS 2.2.0 trên `testing` `0e1bb3d` (phần Q&A giữ nguyên 2.1.3), BRD 2.2.0, sơ đồ `architecture/system_architecture.drawio`, code trên `testing` `0e1bb3d` và PR #78.

## 1. Danh sách spec

| File | Yêu cầu SRS | Khối trên sơ đồ | Tầng | Phụ thuộc |
| --- | --- | --- | --- | --- |
| [FR3.2-mmr-top10.md](FR3.2-mmr-top10.md) | FR3.2, FR2.8 (Top-10), D-04, D-13 | Cross-Encoder → Top-10 → Confidence Threshold Filter (MMR) | A | — |
| [FR2.2-metadata-filter-extraction.md](FR2.2-metadata-filter-extraction.md) | FR2.2 | SuperRouter / Metadata Filters Extraction → Metadata & Temporal Pre-filter | A | — |
| [FR2.9-caches.md](FR2.9-caches.md) | FR2.9, FR6.5, NFR2.2, phần cache của FR8.9 | Semantic Query & Reranker Cache (Redis), Semantic Prompt & KV Cache (Redis) | A | FR3.2 (khóa cache gồm cấu hình mới) |
| [FR7-sessions-recents.md](FR7-sessions-recents.md) | FR7.2, FR7.3, FR7.4, FR7.5, FR3.5, IR1.8, NFR7.1, D-14 | Session & History Manager (PostgreSQL), Chatbot Interface | A | Contract `week14_v1.0` |
| [FR6.3-model-router-fallback.md](FR6.3-model-router-fallback.md) | FR6.1 (GĐ3), FR6.3, NFR3.5, NFR8.1 | Model Gateway (LiteLLM Proxy), Model Router, Cascading Fallback Matrix & Retry | A | — |
| [NFR3.2-IR2.4-rate-limit-websocket.md](NFR3.2-IR2.4-rate-limit-websocket.md) | NFR3.2, IR2.4 (WebSocket) | Rate Limiter (Redis), Fast API Gateway (SSE / WebSocket Controller) | A | Contract `week14_v1.0` (`RATE_LIMITED`) |
| [FR9.11-dashboard.md](FR9.11-dashboard.md) | FR9.11 | Evaluation & Logging | A | — |
| [FR8.9-FR8.10-corpus-release.md](FR8.9-FR8.10-corpus-release.md) | FR8.9 (tự động), FR8.10 | Knowledge Base | A (FR8.9) / B (FR8.10) | FR2.9 (xóa cache) |
| [FR2.3-hyde-query-rewriting.md](FR2.3-hyde-query-rewriting.md) | FR2.3 | SuperRouter / HyDE Query Rewriting | B | FR6.3 (gọi model qua gateway) |
| [FR3.1-FR5.3-llm-judge-semantic-gate.md](FR3.1-FR5.3-llm-judge-semantic-gate.md) | FR3.1 (LLM Judge), FR5.3 | Confidence Threshold Filter (LLM Judge), Grounding Gate | B | FR3.2, FR6.3, contract `week14_v1.0` |
| [IR1.7-reactjs.md](IR1.7-reactjs.md) | IR1.7 (ReactJS) | Chatbot Interface (ReactJS) | B / quyết định | FR7 spec (API phiên) |

**Tầng A** = làm tới Definition of Done (SRS 10.2) trước 13/12: code, test có marker `req`, ma trận truy vết. **Tầng B** = hiện thực sau cờ tắt mặc định, có test bằng mock; ma trận ghi "Một phần: chưa đo trên tập có nhãn" cho tới khi đo xong. Lý do của tầng B nằm ở mục *Rủi ro* của từng spec (latency model local, thiếu tập có nhãn, cần người duyệt pháp lý).

## 2. Thứ tự làm (01/12–13/12)

| Đợt | Ngày | Việc | Điều kiện bắt đầu |
| --- | --- | --- | --- |
| 0 | 01/12 | TL duyệt các spec này; SRS 2.3.0 (mục 5 dưới đây); contract `week14_v1.0` vào `schemas/models.py`, `schemas/generated/`, `api/openapi.json` | PR spec được duyệt |
| 1 | 01–04/12 | FR3.2 MMR + Top-10; FR2.2; NFR3.2 + WebSocket; FR9.11 | Đợt 0 xong (FR3.2, FR2.2, FR9.11 không cần contract mới, bắt đầu được ngay sau khi spec duyệt) |
| 2 | 04–08/12 | FR7 (phiên, Recents, làm rõ nhiều lượt); FR2.9 cache; FR6.3 fallback | Contract `week14_v1.0` đã merge; FR3.2 đã merge (khóa cache dùng cấu hình mới) |
| 3 | 08–11/12 | FR8.9/FR8.10; FR2.3 HyDE; FR3.1 Judge + FR5.3 (tầng B); IR1.7 theo quyết định | FR6.3 đã merge (HyDE và Judge gọi model qua gateway) |
| 4 | 11–13/12 | Đo trên Dev theo mục 4; live E2E toàn bộ nhánh; cập nhật ma trận truy vết; báo cáo | Đợt 1–3 xong |

Mỗi đợt ra PR riêng theo khối (không gộp nhiều khối vào một PR), base `testing`. Một khối xong khi đạt mục *Bằng chứng khi xong* của spec đó.

## 3. Quy ước chung cho mọi spec

1. **Không trả lời nào tới người dùng mà chưa qua Grounding Gate** (SRS 2.2 nguyên tắc 1). Cache, fallback, WebSocket, phiên đều không được mở đường vòng qua Gate. Câu trả lời lấy từ cache chỉ hợp lệ nếu lúc lưu nó đã qua Gate với đúng khóa phiên bản hiện hành.
2. **`as_of_date` là một phần của câu hỏi** (SRS 2.2 nguyên tắc 2): mọi khóa cache, mọi bộ lọc, mọi bản ghi phiên đều mang `as_of_date`. Bộ lọc hiệu lực theo thời gian không bao giờ bị bỏ, kể cả khi bỏ bộ lọc metadata (FR2.2) hoặc khi fallback model (FR6.3).
3. **Lượt chạy official không đổi**: `scripts/run_rag_batch.py` với `--allow-test-split` hoặc manifest `official=True` phải có cache tắt, fallback khóa, HyDE tắt, Judge tắt, kiểm tra ngữ nghĩa tắt (NFR4.1, FR6.7). `model_gateway/run_metadata.py::validate_run_manifest` kiểm thêm các cờ mới; manifest cũ thiếu cờ được đọc là "tắt".
4. **Cờ tắt mặc định cho tầng B**: cờ nằm trong file cấu hình của khối (không phải biến môi trường rời rạc), có trong `retrieval_trace`, và ghi vào manifest.
5. **Cấu hình đã khóa** (SRS 12.1): `docs/test_run_config_freeze.json` khóa SHA-256 của corpus, `retrieval/config.yaml` và `reranking/config.yaml` cho lượt Test; `reranking/confidence.yaml` và `model_gateway/config/local_qwen.yaml` được khóa qua hash trong manifest của từng lượt chạy (NFR4.3, `config_hashes` trong `model_gateway/run_metadata.py`). Spec nào đổi các file này phải tăng phiên bản cấu hình (`threshold_config_version`, `config_version`…) và, nếu là file trong freeze, tạo bản freeze mới cho lượt Test v2 (file mới, ví dụ `docs/test_run_config_freeze_v2.json`); bản freeze cũ và kết quả official Test 30 giữ nguyên, không ghi đè. Hệ quả cần biết: `evaluation/test_run_freeze.py::verify_test_run` (dùng bởi `scripts/run_final_test.py`, `scripts/run_final_test_metrics.py`) so hash file hiện hành với `docs/test_run_config_freeze.json`, nên sau khi đổi `reranking/config.yaml` thì lượt Test cũ không chạy lại được trên HEAD mới. Đây là hành vi đúng (Test 30 không được chạy lại); lượt Test v2 sẽ có freeze riêng do TL duyệt.
6. **Test không cần dịch vụ thật** (NFR6.3): Redis, PostgreSQL, Ollama, ES, Qdrant đều có bản giả trong bộ nhớ. Test cần dịch vụ thật đánh dấu `@pytest.mark.live` (đăng ký marker trong `pytest.ini` ở đợt 0) và không chạy trong CI mặc định.
7. **Marker yêu cầu**: mỗi tiêu chí trong spec có ít nhất một test gắn `@pytest.mark.req("<mã>-ACk")`. Mã AC của feature spec dùng tiền tố mã SRS và hậu tố `-ACk` tiếp nối AC đã có trong SRS (ví dụ FR2.8 đã có AC1, AC2 thì spec thêm từ `FR2.8-AC3`). Script kiểm marker (NFR6.2) đọc thêm `docs/feature_specs/*.md` để biết các mã này.
8. **Log**: dùng `orchestration/events.py::StageEmitter` và `monitoring/structured_logger.py`; khóa metadata mới phải thêm vào `SAFE_METADATA_KEYS` (`orchestration/events.py`) và danh sách của StructuredLogger trong cùng PR. Không ghi nguyên văn câu hỏi, câu viết lại, prompt hay câu trả lời khi chưa bật debug (NFR7.2).
9. **Owner**: spec ghi khối và thư mục theo SRS 2.3. Khi Dev 5 hiện thực trong module của dev khác (đã được nhóm đồng ý cho đợt gấp này), PR phải ghi rõ và mời owner review.

## 4. Chính sách đo khi chưa có Test v2

Test 30 đã dùng cho cấu hình hiện hành (D-12) và không được chạy lại; Test v2 (D-15) chưa có. Vì vậy:

- Mọi tham số mới (λ của MMR, ngưỡng tương đồng của cache, ngưỡng Judge…) chỉ được chọn trên **tập chỉnh Dev-45**: 45 câu `source_checked` trong `data/benchmark/queries_dev.json` (270 câu) trừ 30 ID official trong `evaluation/manifests/dev_gold_30_manifest.json`, đúng tập đã dùng để chọn ngưỡng tin cậy (`reports/retrieval/confidence_threshold_dev_calibration.md`), cộng tập câu âm v2 (`evaluation/negative_set/dev_negative_queries_v2.jsonl`, 26 câu) khi liên quan. Script đo phải tái tạo danh sách 45 ID theo đúng cách của báo cáo đó và ghi SHA-256 danh sách vào báo cáo.
- Dev30 dùng để theo dõi, không để chọn tham số.
- Báo cáo ghi rõ "số đo trên Dev, không phải kết luận KPI". Kết luận BO-01/02/03 cho cấu hình GĐ3 chờ Test v2.
- Số đo latency ghi máy chạy (D-10); máy dev hiện tại: Windows 11, RTX 3050 Ti 4 GB, Qwen 2.5 7B qua Ollama.

## 5. Thay đổi contract và SRS cần làm ở đợt 0

### 5.1. Contract `week14_v1.0` (owner contract: Dev 3; `schemas/models.py`)

| Thay đổi | Spec | Tương thích ngược |
| --- | --- | --- |
| `SchemaVersionType` thêm `"week14_v1.0"`; `SCHEMA_VERSION = "week14_v1.0"` | tất cả | Bản ghi `week10_v1.0`/`v1.1` vẫn hợp lệ |
| `AskResponse.session_id: str \| None = None` (SRS 5.6 dòng "khi FR7.2") | FR7 | Trường mới, mặc định `None` |
| `EventStage` thêm `"session"` và `"cache"` | FR7, FR2.9 | Thêm giá trị Literal |
| `ErrorCode` thêm `"RATE_LIMITED"` (HTTP 429, SRS 5.6 dòng "khi NFR3.2") | NFR3.2 | Thêm giá trị |
| `ErrorCode` thêm `"CLARIFICATION_LIMIT"` (ABSTAIN, HTTP 200) và `"SESSION_NOT_FOUND"` (HTTP 404, chỉ endpoint phiên) | FR7 (FR3.5, FR7.5) | Thêm giá trị |
| `MetadataFilters` thêm `document_ids`, `article_ids`, `clause_ids` (`list[str] \| None`, so khớp "thuộc danh sách") | FR2.2 | Trường mới, mặc định `None`; trường cũ giữ nguyên |
| `AbstentionSource` thêm `"session"` (từ chối vì quá số vòng làm rõ) | FR7 (FR3.5) | Thêm giá trị |
| Model mới cho API phiên: `SessionLookupRequest`, `SessionSummary`, `SessionTurn`, `SessionTurnsRequest`, `SessionTurnsResponse`, `SessionDeleteRequest` | FR7 | Model mới |
| `AskTimings` thêm `cache_lookup_ms: float \| None = None` | FR2.9 | Trường mới, mặc định `None` |
| Schema đầu ra model mới: `JudgeVerdict` (LLM Judge), `ClaimVerdicts` (kiểm tra ngữ nghĩa) | FR3.1-FR5.3 | Model mới, chỉ dùng nội bộ |

Nếu PR #72 (Summarization) merge `week12_v1.0` trước, `week14_v1.0` kế thừa mọi thay đổi của `week12_v1.0`.

### 5.2. SRS 2.3.0 (bản sửa cùng đợt 0)

| Chỗ sửa | Nội dung |
| --- | --- |
| Lịch sử phiên bản | Thêm 2.3.0: duyệt các feature spec GĐ3, contract `week14_v1.0` |
| FR2.3 | Làm rõ "câu viết lại được ghi log" theo NFR7.2: mặc định ghi SHA-256 và độ dài; nguyên văn chỉ khi bật debug |
| FR2.8, D-04, D-13 | Ghi `rerank_output_k = 10` và `max_evidence = 5` là hai tham số riêng, có hiệu lực khi bật MMR theo spec FR3.2 |
| 1.3 (quy ước đếm lời gọi), FR3.3-AC1 | Làm rõ: `llm_calls` chỉ đếm lời gọi **sinh câu trả lời** (sự kiện `generation_started`). Lời gọi model phụ trợ trước bước sinh được đếm riêng: `hyde_calls` (FR2.3), `judge_calls` (FR3.1 LLM Judge), `semantic_check_calls` (FR5.3), ghi ở trace và log. Nhờ vậy FR3.3-AC1 (`llm_calls = 0` khi Confidence Filter từ chối) và FR1.9-AC2 giữ nguyên nghĩa khi bật HyDE/Judge; mã chi tiết mới `JUDGE_REJECTED` → `error_code = LOW_CONFIDENCE`, `CLAIM_NOT_SUPPORTED` → `GROUNDING_FAIL` (bảng 5.3.5) |
| 5.3.4 | Dòng mới: `RATE_LIMITED` → HTTP 429 (body `ApiError`); `SESSION_NOT_FOUND` → HTTP 404 (chỉ endpoint phiên); `CLARIFICATION_LIMIT` → `status = ABSTAIN`, HTTP 200, `grounding_status = NOT_RUN` |
| 5.3.5 | Mã chi tiết mới: `JUDGE_REJECTED` → `LOW_CONFIDENCE`; `CLAIM_NOT_SUPPORTED`, `SEMANTIC_CHECK_UNAVAILABLE` → `GROUNDING_FAIL`; `CLARIFICATION_ROUNDS_EXCEEDED` → `CLARIFICATION_LIMIT` |
| 5.5 | Interface mới: Session Manager (`SessionStore`), cache (`CacheBackend`), Model Router (hiện thực `ModelGateway`); `CandidateSource.fetch` thêm `metadata_filters`, `dense_query` tùy chọn |
| 5.6 | Chuyển các dòng "khi FR7.2", "khi NFR3.2" sang `week14_v1.0`; thêm các dòng ở 5.1 trên |
| FR2.2 | Ghi rõ cơ quan ban hành và năm ban hành được quy về tập `document_ids` qua danh mục văn bản (spec FR2.2 mục 3.3) |
| FR7.1-AC1 | "Mọi sự kiện log của request mang cùng một giá trị nhận diện phiên (bản băm HMAC khi Session Manager bật)" (spec FR7 mục 3) |
| FR9.9-AC1 | Cho phép stage `cache` (sau `router`, trước `retrieval`; khi answer cache hit thì chuỗi là `api`, `router`, `cache`, `response`) và stage `session` (spec FR2.9, FR7) |
| 8 (D-14) | Ghi kết quả duyệt (đề xuất: phương án A) |
| 8 (mới D-16 … D-20) | Theo bảng mục 6 dưới đây |
| IR1.7 | Theo quyết định D-20 ở spec IR1.7 |
| 2.3 | Thêm thư mục/file mới: `sessions/`, `caching/`, `api/routes/sessions.py`, `api/routes/ask_ws.py`, `api/rate_limit.py`, `model_gateway/router.py`, `model_gateway/config/model_router.yaml`, `agent/router/metadata_extraction.py`, `agent/router/hyde.py`, `reranking/mmr.py`, `reranking/judge.py`, `grounding/semantic_check.py`, `scripts/corpus_release.py`, `scripts/cache_admin.py`, `scripts/purge_expired.py`, `dashboard/`, `frontend/components/recents.py`, `frontend/components/browser_store/`, `configs/{metadata_extraction,sessions,cache,hyde,semantic_gate,api_limits,corpus_release}.yaml`; `web/` nếu D-20 chọn B |

## 6. Quyết định cần Tech Lead chốt

| Mã | Câu hỏi | Đề xuất | Spec |
| --- | --- | --- | --- |
| D-14 | Phiên thuộc về ai khi chưa có tài khoản | Phương án A của SRS: client giữ danh sách `session_id`; mã phiên do server sinh, không đặt trong URL | FR7 |
| D-16 | Backend lưu phiên, cache, rate limit | Interface chung. Sprint 14 giao: SQLite (thư viện chuẩn) cho phiên, bộ nhớ trong tiến trình cho cache và rate limit; không thêm dependency. Adapter PostgreSQL (`psycopg`) và Redis (`redis`) theo sơ đồ chỉ làm khi TL duyệt thêm dependency và service trong `docker-compose.yml` (máy dev có Docker). Ghi chênh lệch với sơ đồ trong SRS 2.3 (các khối này nằm ngoài phần sơ đồ bắt buộc) | FR7, FR2.9, NFR3.2 |
| D-17 | Tên phiên bản contract | `week14_v1.0` | README |
| D-18 | Độ đo tương đồng cho MMR | Kết hợp cấu trúc (cùng parent/Điều) và Jaccard trên `seg_text`; không cần model | FR3.2 |
| D-19 | Model dự phòng | Primary và Local Offline dùng Ollama local; Fallback `qwen2.5:3b` local; provider trả phí chỉ khi có key và đã che PII | FR6.3 |
| D-20 | IR1.7 ReactJS trước 13/12 | Xem spec IR1.7 | IR1.7 |

Mỗi spec có bảng *Quyết định cần chốt* chi tiết hơn; bảng này chỉ liệt kê các quyết định ảnh hưởng nhiều spec.

## 7. Hướng dẫn cho người hiện thực (kể cả AI)

- Đọc README này, rồi đúng một spec, rồi các file code mà spec dẫn. Không suy diễn yêu cầu ngoài spec; thiếu thông tin thì dừng và hỏi (AGENTS.md).
- Spec dẫn code theo `testing` `0e1bb3d` + PR #78. Trước khi code, kiểm lại tên hàm/khóa vẫn còn (`git grep`).
- Không sửa contract, dữ liệu đóng băng, kết quả official ngoài phạm vi đợt 0 ở mục 5.
- Mỗi PR: ghi mã yêu cầu và mã AC trong mô tả; ruff (`--select E9,F63,F7,F82` + file đã đổi) và full pytest xanh; cập nhật ma trận truy vết (dòng của khối) và mục *Bằng chứng khi xong* của spec.
