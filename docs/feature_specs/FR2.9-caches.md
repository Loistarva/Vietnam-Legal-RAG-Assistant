# Feature spec: cache truy xuất/rerank, cache câu trả lời và cache prompt

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR2.9, FR6.5, NFR2.2; phần "xóa cache liên quan" của FR8.9; ràng buộc FR6.7, NFR4.1 |
| Khối trên sơ đồ | Fast API Gateway → **Semantic Query & Reranker Cache (Redis)** → Cache Hit / Miss; OpenAI-Compatible Interface → **Semantic Prompt & KV Cache (Redis)** → Model Router |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | Draft |
| Sprint dự kiến | Sprint 14, đợt 2 (04–08/12/2026) |
| Owner code | Dev 5 (`caching/` mới, `orchestration/`, `model_gateway/` phần bọc generator) |

## 1. Mục tiêu

Một câu hỏi qua pipeline live mất p50 38 s, p95 103 s trên máy dev (`reports/week12/nfr21_ttfb.md`), gần như toàn bộ là truy xuất + rerank + sinh. Câu hỏi lặp lại (demo, người dùng hỏi lại, câu hỏi phổ biến) không cần chạy lại. FR2.9 yêu cầu cache kết quả truy xuất/rerank và câu trả lời đã qua Gate; FR6.5 cache đầu ra model nhưng bắt buộc đi lại qua Gate; NFR2.2 yêu cầu cache hit < 200 ms. Ràng buộc quan trọng nhất: **cache không được trả câu trả lời sai cho một câu hỏi khác nghĩa** và không được mở đường vòng qua Gate hay bộ lọc hiệu lực.

## 2. Phạm vi

- **Làm:** ba tầng cache (mục 3.2), khóa đầy đủ phiên bản, chỉ khớp chính xác sau chuẩn hóa cho câu trả lời, cache ngữ nghĩa cho tầng truy xuất ở dạng tùy chọn có lớp bảo vệ (tắt mặc định), backend bộ nhớ (mặc định) và Redis (tùy chọn), log hit/miss, xóa theo phiên bản kho.
- **Không làm:** KV cache bên trong runtime model (Ollama tự quản lý `keep_alive`, ngoài phạm vi ứng dụng); cache cho chạy lô official (luôn tắt); chia sẻ cache giữa các máy.

## 3. Thiết kế

### 3.1. Vì sao câu trả lời không dùng khớp ngữ nghĩa

Đo bằng BGE-M3 (model dense đang dùng, `normalize_embeddings=True`, cosine) ngày 30/11/2026:

| Cặp câu | Cosine | Cùng câu trả lời? |
| --- | ---: | --- |
| "Nam phải đủ bao nhiêu tuổi để kết hôn?" / "nam phải đủ bao nhiêu tuổi để kết hôn" | 0,9805 | Có |
| "Nam phải đủ bao nhiêu tuổi để kết hôn?" / "Nam giới bao nhiêu tuổi thì được kết hôn?" | 0,9679 | Có |
| "Vợ có quyền yêu cầu ly hôn khi đang mang thai không?" / "Chồng có quyền yêu cầu ly hôn khi vợ đang mang thai không?" | 0,9606 | **Không** (Điều 51 khoản 3 Luật HNGĐ 2014 hạn chế quyền của chồng) |
| "Tài sản có trước khi kết hôn…" / "Tài sản có sau khi kết hôn…" | 0,9432 | **Không** |
| "Nam phải đủ…" / "Nữ phải đủ…" | 0,8500 | **Không** |

Cặp diễn đạt lại đúng (0,968) và cặp khác nghĩa pháp lý (0,961) chồng lên nhau, nên không có ngưỡng cosine nào vừa có hit vừa an toàn. Kết luận: cache câu trả lời và cache prompt chỉ khớp **chính xác sau chuẩn hóa**. Khớp ngữ nghĩa chỉ được phép ở tầng truy xuất (đầu ra là ứng viên, vẫn qua Confidence Filter, sinh và Gate), tắt mặc định, và có lớp bảo vệ từ tương phản (mục 3.4). Câu "Cache hit theo ngữ nghĩa phải có ngưỡng tương đồng" của FR2.9 được đáp ứng ở tầng truy xuất.

### 3.2. Ba tầng

| Tầng | Vị trí | Khóa (SHA-256 của JSON chuẩn hóa, `sort_keys`) | Giá trị | Khi hit |
| --- | --- | --- | --- | --- |
| **Answer cache** | `AskService.run`, sau router và metadata extraction, trước `pipeline.run` | `normalized_query`, `as_of_date`, `metadata_filters`, `corpus_version`, `retrieval_config_version`, hash `reranking/config.yaml`, `threshold_config_version`, `prompt_version`, `model`, `model_digest` (nếu có), tham số sinh (`temperature`, `num_predict`, `num_ctx`, `repeat_penalty`), `gate_version`, `cache_schema` | Phần hiển thị của `AskResponse` **sau Gate** (giống `TurnRecord.display` của spec FR7) + `versions` | Trả phản hồi dựng từ giá trị: `query_id`, `request_id`, `session_id`, `timings` mới; `timings.cache_lookup_ms`; không gọi retrieval, model |
| **Retrieval cache** | Bọc `CandidateSource` (`CachedCandidateSource`) ở `orchestration/rag_pipeline.py`, chỉ đường live | `normalized_query`, `as_of_date`, `metadata_filters`, `corpus_version`, `retrieval_config_version`, hash `reranking/config.yaml`, `rerank_output_k`, `cache_schema` | `envelope` (Top-`rerank_output_k` đã rerank, chưa gắn parent) | Bỏ qua Hybrid + Cross-Encoder; vẫn chạy Confidence Filter, MMR, Parent-Context, sinh, Gate |
| **Prompt cache** (FR6.5) | Bọc `Generator` (`CachingGenerator`) ở `model_gateway/` | `sha256(prompt)`, `model`, `model_digest`, tham số sinh, `structured_output_schema_version`, `cache_schema` | `LLMResponse` thô (trước Gate) | Không gọi Ollama; **Gate chạy lại như đầu ra mới** (FR6.5); `token_usage` giữ giá trị gốc, `llm.cache_hit = true` |

- Chỉ lưu answer cache khi `status = SUCCESS` và `grounding_status = PASS`, route `LEGAL_IN_SCOPE` hoặc `MIXED_REVIEW`. Không lưu ABSTAIN/ERROR/NEEDS_CLARIFICATION (rẻ hoặc phụ thuộc phiên), không lưu nhánh xã giao (không gọi model).
- Không lưu và không đọc answer cache cho lượt trả lời làm rõ (FR3.5, spec FR7): câu ghép phụ thuộc phiên.
- Lượt có sinh lại (FR5.6) chỉ lưu answer cache nếu kết quả cuối PASS; prompt của lần sinh lại khác prompt đầu nên tự có khóa riêng ở prompt cache.
- `as_of_date` khác → khóa khác (FR2.9, SRS 2.2 nguyên tắc 2). `as_of_date_source = system_today` làm khóa đổi theo ngày, chấp nhận được.

### 3.3. Chuẩn hóa câu hỏi (`caching/normalize.py`)

`normalized_query = re.sub(r"\s+", " ", unicodedata.normalize("NFC", q).casefold()).strip().rstrip(" ?.!…")`. **Giữ dấu tiếng Việt** (không bỏ dấu: "nam"/"nàm", "con"/"cón" là từ khác nhau), giữ chữ số và ký tự "/" của số hiệu văn bản. Test: chuẩn hóa không làm trùng hai câu trong bảng mục 3.1 khác nghĩa.

### 3.4. Cache ngữ nghĩa ở tầng truy xuất (tùy chọn, `semantic.enabled = false`)

- Khi exact miss và `semantic.enabled`: mã hóa câu hỏi bằng encoder BGE-M3 đã nạp cho Dense (không nạp model thứ hai), tìm hàng có cosine ≥ `semantic.min_cosine` **trong cùng nhóm khóa phiên bản** (mọi trường của khóa trừ `normalized_query` phải bằng nhau, gồm `as_of_date` và `metadata_filters`).
- Lớp bảo vệ từ tương phản: hit chỉ hợp lệ nếu hai câu có cùng tập "token tương phản" sau chuẩn hóa: chữ số; và các từ trong `semantic.contrast_terms` (mặc định: nam, nữ, vợ, chồng, cha, mẹ, con, trước, sau, không, chưa, đã, được, cấm, đơn phương, thuận tình, trên, dưới). Khác một token → miss.
- Bật chỉ khi đạt mục 6 (tập cặp câu có nhãn). Nếu không đạt, giữ tắt; FR2.9 vẫn được coi là xong với exact match.

### 3.5. Backend (D-16)

- `CacheBackend` Protocol (`caching/backend.py`): `get(key) -> bytes | None`, `set(key, value, ttl_seconds)`, `delete_prefix(prefix)`, `clear()`, `stats()`.
- `MemoryCacheBackend`: LRU có TTL, giới hạn `max_entries`, an toàn luồng (`threading.Lock`). Mặc định; đủ cho API một tiến trình (`uvicorn` một worker) và đạt NFR2.2.
- `RedisCacheBackend` (khối sơ đồ): chỉ khi TL duyệt dependency `redis>=5` và service `redis` trong `docker-compose.yml`; khóa có tiền tố `legal_rag:<tầng>:<corpus_version_short>:`, để `delete_prefix` xóa theo phiên bản kho. Giá trị chứa văn bản câu trả lời → che PII (`PIIMasker.mask_text`) trước khi ghi Redis (dữ liệu ra khỏi tiến trình).
- Khóa không chứa câu hỏi gốc: chỉ chứa SHA-256; câu hỏi gốc không lưu ở đâu trong cache.

### 3.6. Lượt chạy official và đánh giá

- `scripts/run_rag_batch.py`: cache luôn tắt; `--allow-test-split` hoặc `official=True` mà cấu hình cache bật → lỗi trước khi chạy. Manifest ghi `cache_enabled = false` (đã có kiểm tra trong `model_gateway/run_metadata.py`), thêm `answer_cache_enabled`, `retrieval_cache_enabled`, `prompt_cache_enabled` (đều `false`).
- API/CLI: bật theo `configs/cache.yaml`.

### 3.7. Xóa cache (FR8.9)

- Khóa chứa `corpus_version` và hash cấu hình, nên đổi kho/cấu hình thì tự miss.
- Thêm `python scripts/cache_admin.py flush --corpus-version <sha>` / `--all`; `scripts/corpus_release.py` (spec FR8.9-FR8.10) gọi `flush` cho phiên bản kho cũ. Với backend bộ nhớ, flush = khởi động lại API hoặc endpoint nội bộ không mở ra ngoài (không làm trong Sprint 14).
- TTL mặc định 24 giờ cho cả ba tầng.

### 3.8. Log và trace

- `EventStage` mới `cache` (`week14_v1.0`): `events.emit("cache", "answer_cache_lookup", "hit"|"miss", duration_ms=…, cache_layer="answer", cache_backend="memory")`; tương tự `retrieval_cache_lookup`, `prompt_cache_lookup`. Không ghi khóa đầy đủ (ghi 12 ký tự đầu của hash: `cache_key_prefix`).
- `retrieval_trace.cache = {"answer": "hit"|"miss"|"disabled", "retrieval": …, "prompt": …}`; với answer hit, trace là bản lưu kèm `cache.served_from_query_id` (query_id của lượt gốc).
- `AskTimings.cache_lookup_ms` (contract mới).

## 4. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `answer.enabled` | `true` | `configs/cache.yaml` | |
| `retrieval.enabled` | `true` | như trên | |
| `prompt.enabled` | `true` | như trên | |
| `backend` | `memory` | như trên | D-16 |
| `ttl_seconds` | 86400 | như trên | Một ngày; khóa đã có phiên bản nên TTL chỉ để giới hạn bộ nhớ |
| `max_entries` | 2000 mỗi tầng | như trên | Mỗi answer ~10–20 KB → < 50 MB |
| `semantic.enabled` | `false` | như trên | Mục 3.1, 3.4 |
| `semantic.min_cosine` | 0.97 (chỉ khi bật) | như trên | Trên cặp diễn đạt lại đo được (0,968) là không có hit; chọn lại theo mục 6 |
| `semantic.contrast_terms` | danh sách mục 3.4 | như trên | |
| `cache_schema` | `cache_v1` | hằng trong `caching/` | Đổi cấu trúc giá trị thì đổi để miss toàn bộ |
| `gate_version` | hằng mới trong `orchestration/rag_pipeline.py` (`gate_v1`) | code | Đổi logic Gate thì đổi để answer cache cũ miss |

## 5. Tiêu chí chấp nhận

- **FR2.9-AC1** Given answer cache bật, When cùng câu hỏi (khác hoa/thường, khoảng trắng, dấu "?" cuối) và cùng `as_of_date` được hỏi lần hai, Then lần hai không gọi retrieval và Model Gateway (đếm = 0), phản hồi có cùng `answer`, `citations`, `evidence`, `grounding_status = PASS`, `query_id` mới, log `cache/answer_cache_lookup` trạng thái `hit`.
- **FR2.9-AC2** Given cùng câu nhưng `as_of_date` khác, hoặc `corpus_version`, `retrieval_config_version`, `threshold_config_version`, `prompt_version`, `model`, `metadata_filters` khác (mỗi trường một test), Then miss.
- **FR2.9-AC3** Given các cặp câu khác nghĩa ở bảng mục 3.1 (Vợ/Chồng, trước/sau, Nam/Nữ), Then cả ba tầng đều miss với cấu hình mặc định, kể cả khi bật `semantic.enabled` (lớp bảo vệ từ tương phản).
- **FR2.9-AC4** Given lượt trả ABSTAIN, ERROR, NEEDS_CLARIFICATION hoặc Gate FAIL, Then không ghi answer cache (lần sau vẫn chạy pipeline).
- **FR2.9-AC5** Given retrieval cache hit, Then Confidence Filter, MMR, Parent-Context, sinh và Gate vẫn chạy (đếm lời gọi generator = 1), và kết quả Gate quyết định phản hồi.
- **FR2.9-AC6** Given `scripts/run_rag_batch.py` với manifest official và cấu hình cache bật, Then lượt chạy dừng trước câu đầu tiên với lỗi nêu khóa cache; manifest official ghi ba cờ cache `false`.
- **FR2.9-AC7** Given lượt trả lời làm rõ (spec FR7), Then answer cache không đọc, không ghi.
- **FR6.5-AC1** Given prompt cache hit với `LLMResponse` đã lưu mà Gate hiện tại kết luận FAIL (ví dụ đổi `gate_version` để Gate chặt hơn, hoặc evidence giả khác), Then phản hồi là ABSTAIN theo Gate, không trả nội dung đã lưu.
- **FR6.5-AC2** Given prompt khác một byte, hoặc `model`/tham số sinh khác, Then prompt cache miss.
- **NFR2.2-AC1** Given answer cache hit (backend bộ nhớ, API qua `TestClient`, 200 lần), Then p95 thời gian xử lý ở server (`timings.total_ms`) < 200 ms; với API live trên máy dev, p95 thời gian ở client < 200 ms cho 30 câu Dev30 hỏi lần hai (báo cáo ghi máy, D-10).
- **FR8.9-AC3** Given `scripts/cache_admin.py flush --corpus-version X` với backend Redis giả, Then mọi khóa có tiền tố phiên bản X bị xóa, khóa phiên bản khác giữ nguyên.
- **FR2.9-AC8** Cache không lưu câu hỏi gốc: quét toàn bộ khóa và giá trị của backend sau 10 câu, không thấy nguyên văn câu hỏi; với Redis giả, không thấy email/số điện thoại có trong câu trả lời giả.

## 6. Cách đo

| Chỉ số | Tập dữ liệu | Cách tính | Ngưỡng đạt |
| --- | --- | --- | --- |
| NFR2.2 | Dev30 hỏi hai lần qua API live, máy dev | p95 lần hai (client) | < 200 ms |
| An toàn khớp chính xác | Bộ cặp câu `test/fixtures/cache/contrast_pairs_v1.jsonl` (≥ 40 cặp khác nghĩa do người viết, gồm bảng mục 3.1) | số cặp bị coi là cùng khóa | 0 |
| Cache ngữ nghĩa (chỉ khi muốn bật) | cùng bộ + ≥ 40 cặp diễn đạt lại cùng nghĩa (nhãn người duyệt) | hit sai trên cặp khác nghĩa; tỷ lệ hit trên cặp cùng nghĩa | 0 hit sai; tỷ lệ hit ghi lại. Có hit sai → giữ tắt |

Báo cáo `reports/sprint14/cache_dev.md`.

## 7. Ảnh hưởng tới phần đã có

- KPI: BO-05 latency (cải thiện khi lặp câu), không đổi BO-01–BO-03 (cache không đổi nội dung trả lời so với lần đầu).
- Chạy lại: FR5.1, FR5.2 (Gate vẫn quyết định), FR6.7/NFR4.1 (official), FR9.9 (thêm stage `cache` vào thứ tự sự kiện: khi answer hit, chuỗi là `api`, `router`, `cache`, `response`; khi miss, `cache` đứng sau `router` và trước `retrieval`). Cập nhật FR9.9-AC1 trong SRS 2.3.0 để cho phép stage `cache`.
- Đánh chỉ mục lại: không.

## 8. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Trả câu trả lời của câu khác nghĩa | Answer/prompt chỉ khớp chính xác; AC3; bộ cặp tương phản |
| Câu trả lời cũ sau khi đổi kho hoặc cấu hình | Khóa có `corpus_version` + hash cấu hình + `gate_version`; TTL |
| Cache che lỗi (ví dụ Ollama sập nhưng câu cũ vẫn trả) | Chấp nhận có chủ đích (câu đã qua Gate với đúng phiên bản); `/health` vẫn báo trạng thái model; log ghi `hit` |
| Bộ nhớ tăng | `max_entries`, TTL |
| Đo chất lượng bị nhiễm cache | Chạy lô luôn tắt cache (AC6) |

## 9. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| Khớp ngữ nghĩa cho câu trả lời | Không (mục 3.1) | |
| D-16 (cache) | Bộ nhớ trong Sprint 14; Redis khi TL duyệt dependency | |
| Stage `cache` mới trong `EventStage` và thứ tự FR9.9 | Có | |

## 10. Bằng chứng khi xong

> Điền khi khối hoàn thành: `test/caching/test_keys.py`, `test/caching/test_answer_cache.py`, `test/caching/test_prompt_cache.py`, `test/api/test_cache_latency.py`, báo cáo `reports/sprint14/cache_dev.md`, commit, dòng ma trận FR2.9, FR6.5, NFR2.2.
