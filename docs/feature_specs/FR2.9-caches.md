# Feature spec: cache truy xuất/rerank, cache câu trả lời và cache prompt

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR2.9, FR6.5, NFR2.2; phần "xóa cache liên quan" của FR8.9; ràng buộc FR6.7, NFR4.1 |
| Khối trên sơ đồ | Fast API Gateway → **Semantic Query & Reranker Cache (Redis)** → Cache Hit / Miss; OpenAI-Compatible Interface → **Semantic Prompt & KV Cache (Redis)** → Model Router |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | Ready (bản gọn exact-match, bỏ Semantic Retrieval Cache) |
| Sprint dự kiến | GĐ3 (01–13/12), đợt 2 (05–07/12/2026) |
| Owner code | Dev 5 (`caching/` mới, `orchestration/`, `model_gateway/` phần bọc generator) |

## 1. Mục tiêu

Một câu hỏi qua pipeline live mất p50 38 s, p95 103 s trên máy dev (`reports/week12/nfr21_ttfb.md`), gần như toàn bộ là truy xuất + rerank + sinh. Câu hỏi lặp lại (demo, người dùng hỏi lại, câu hỏi phổ biến) không cần chạy lại. FR2.9 yêu cầu cache kết quả truy xuất/rerank và câu trả lời đã qua Gate; FR6.5 cache đầu ra model nhưng bắt buộc đi lại qua Gate; NFR2.2 yêu cầu cache hit < 200 ms. Ràng buộc quan trọng nhất: **cache không được trả câu trả lời sai cho một câu hỏi khác nghĩa** và không được mở đường vòng qua Gate hay bộ lọc hiệu lực.

## 2. Phạm vi

- **Làm:** ba tầng cache khớp chính xác sau chuẩn hóa (mục 3.2), khóa đầy đủ phiên bản, backend bộ nhớ in-memory LRU+TTL (mặc định, D-16) kèm Protocol `CacheBackend` sạch để mở rộng Redis sau, log hit/miss, xóa theo phiên bản kho.
- **Không làm:** **Semantic Retrieval Cache** (chính thực nghiệm BGE-M3 mục 3.1 cho thấy rủi ro chồng lấn ngữ nghĩa pháp lý, đồng thời tránh chạm vào encoder BGE-M3 của Dev 4 cho một tính năng tắt mặc định); KV cache bên trong runtime model (Ollama tự quản lý `keep_alive`); cache cho chạy lô official (luôn tắt); chia sẻ cache giữa các máy.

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

Cặp diễn đạt lại đúng (0,968) và cặp khác nghĩa pháp lý (0,961) chồng lên nhau, nên không có ngưỡng cosine nào vừa có hit vừa an toàn cho lĩnh vực pháp luật. Kết luận: **cả ba tầng cache (Answer, Retrieval, Prompt) đều chỉ khớp chính xác sau chuẩn hóa**; bỏ phần Semantic Retrieval Cache khỏi phạm vi GĐ3 (SRS 2.3.0 sửa câu FR2.9 ghi rõ cache ngữ nghĩa là tùy chọn, không bắt buộc bật).

### 3.2. Ba tầng

| Tầng | Vị trí | Khóa (SHA-256 của JSON chuẩn hóa, `sort_keys`) | Giá trị | Khi hit |
| --- | --- | --- | --- | --- |
| **Answer cache** | `AskService.run`, sau router và metadata extraction, trước `pipeline.run` | `normalized_query`, `as_of_date`, `metadata_filters`, `corpus_version`, `retrieval_config_version`, hash `reranking/config.yaml`, `threshold_config_version`, `prompt_version`, `model`, `model_digest` (`null` nếu qua LiteLLM Proxy), tham số sinh (`temperature`, `num_predict`, `num_ctx`, `repeat_penalty`), `gate_version`, `cache_schema` | Phần hiển thị của `AskResponse` **sau Gate** (giống `TurnRecord.display` của spec FR7) + `versions` | Trả phản hồi dựng từ giá trị: `query_id`, `request_id`, `session_id`, `timings` mới; `timings.cache_lookup_ms`; gắn `AskOutcome.versions = cached.versions` (để `FR7` lưu đủ `versions_json`); không gọi retrieval, model |
| **Retrieval cache** | Bọc `CandidateSource` (`CachedCandidateSource`) ở `orchestration/rag_pipeline.py`, chỉ đường live | `normalized_query`, `as_of_date`, `metadata_filters`, `corpus_version`, `retrieval_config_version`, hash `reranking/config.yaml`, `rerank_output_k`, `cache_schema` | `envelope` (Top-`rerank_output_k` đã rerank, chưa gắn parent) | Bỏ qua Hybrid + Cross-Encoder; vẫn chạy Confidence Filter, MMR, Parent-Context, sinh, Gate |
| **Prompt cache** (FR6.5) | Bọc `Generator` (`CachingGenerator`) ở `model_gateway/` | `sha256(prompt)`, `model`, `model_digest` (`null` nếu qua LiteLLM Proxy), tham số sinh, `structured_output_schema_version`, `cache_schema` | `LLMResponse` thô (trước Gate) | Không gọi model; **Gate chạy lại như đầu ra mới** (FR6.5); `token_usage` giữ giá trị gốc, `llm.cache_hit = true` |

- Chỉ lưu answer cache khi `status = SUCCESS`, `grounding_status = PASS`, route `LEGAL_IN_SCOPE` hoặc `MIXED_REVIEW`, **và `fallback_status == "none"`** (câu trả lời đến từ tầng model fallback của LiteLLM Proxy không ghi đè vào Answer Cache để tránh giữ lâu chất lượng tầng dự phòng). Không lưu ABSTAIN/ERROR/NEEDS_CLARIFICATION, không lưu nhánh xã giao.
- Không lưu và không đọc answer cache cho lượt trả lời làm rõ (FR3.5, spec FR7): câu ghép phụ thuộc phiên.
- Lượt có sinh lại (FR5.6) chỉ lưu answer cache nếu kết quả cuối PASS và `fallback_status == "none"`; prompt của lần sinh lại khác prompt đầu nên tự có khóa riêng ở prompt cache.
- `as_of_date` khác → khóa khác (FR2.9, SRS 2.2 nguyên tắc 2). `as_of_date_source = system_today` làm khóa đổi theo ngày, chấp nhận được.

### 3.3. Chuẩn hóa câu hỏi (`caching/normalize.py`)

`normalized_query = re.sub(r"\s+", " ", unicodedata.normalize("NFC", q).casefold()).strip().rstrip(" ?.!…")`. **Giữ dấu tiếng Việt** (không bỏ dấu: "nam"/"nàm", "con"/"cón" là từ khác nhau), giữ chữ số và ký tự "/" của số hiệu văn bản. Test: chuẩn hóa không làm trùng hai câu trong bảng mục 3.1 khác nghĩa.

### 3.4. Backend (D-16)

- `CacheBackend` Protocol (`caching/backend.py`): `get(key) -> bytes | None`, `set(key, value, ttl_seconds)`, `delete_prefix(prefix)`, `clear()`, `stats()`.
- `MemoryCacheBackend`: LRU có TTL, giới hạn `max_entries`, an toàn luồng (`threading.Lock`). Mặc định; đủ cho API một tiến trình (`uvicorn` một worker) và đạt NFR2.2.
- `RedisCacheBackend` (khối sơ đồ): chỉ khi TL duyệt dependency `redis>=5` và service `redis` trong `docker-compose.yml`; khóa có tiền tố `legal_rag:<tầng>:<corpus_version_short>:`, để `delete_prefix` xóa theo phiên bản kho. Giá trị chứa văn bản câu trả lời → che PII (`PIIMasker.mask_text`) trước khi ghi Redis (dữ liệu ra khỏi tiến trình).
- Khóa không chứa câu hỏi gốc: chỉ chứa SHA-256; câu hỏi gốc không lưu ở đâu trong cache.

### 3.5. Lượt chạy official và đánh giá

- `scripts/run_rag_batch.py`: không bao giờ dựng cache, bất kể `configs/cache.yaml` (file đó là cấu hình của API/CLI, mặc định bật, và chạy lô không đọc nó). Lượt `--allow-test-split` hoặc `official=True` chỉ báo lỗi trước khi đọc input khi người chạy **yêu cầu bật cache cho chính lượt đó**: biến môi trường `LEGAL_RAG_CACHE=on`, hoặc `LEGAL_RAG_CACHE_CONFIG` trỏ tới file cấu hình có ít nhất một tầng `enabled: true` (`caching/backend.py::check_official_cache`). Không đặt hai biến này (hoặc `LEGAL_RAG_CACHE=off`) thì lượt official chạy bình thường. Manifest ghi `cache_enabled = false` (đã có kiểm tra trong `model_gateway/run_metadata.py`), thêm `answer_cache_enabled`, `retrieval_cache_enabled`, `prompt_cache_enabled` (đều `false`).
- API/CLI: bật theo `configs/cache.yaml` (hoặc file trong `LEGAL_RAG_CACHE_CONFIG`); `LEGAL_RAG_CACHE=off` tắt cả ba tầng.

### 3.6. Xóa cache (FR8.9)

- Khóa chứa `corpus_version` và hash cấu hình, nên đổi kho/cấu hình thì tự miss.
- GĐ3 chỉ có backend bộ nhớ, sống trong tiến trình API. Một CLI riêng không chạm được bộ nhớ đó, nên **xóa cache = khởi động lại API**. API đọc `retrieval/config.yaml` lúc khởi động, nên kho mới chỉ được phục vụ sau khi restart; restart dựng lại ba backend rỗng (`orchestration/wiring.py::build_ask_service`), và FR2.6-AC1 kiểm collection khớp hash corpus của config ngay lúc khởi động. `scripts/corpus_release.py activate --confirm` không gọi flush; nó ghi `cache_invalidation = "api_restart_required"` và in bước restart (spec FR8.9-FR8.10 mục 3.4a). Endpoint flush nội bộ: không làm trong GĐ3.
- `python scripts/cache_admin.py flush --corpus-version <sha>` / `--all` chỉ dùng cho backend được truyền vào (test, hoặc backend ngoài sau này). Chạy từ dòng lệnh khi không có backend ngoài thì **trả mã 2** và in rằng cache bộ nhớ nằm trong tiến trình API, cần restart; không được trả 0 như thể đã xóa.
- TTL mặc định 24 giờ cho cả ba tầng.

### 3.7. Log, trace và SSE

- `EventStage` mới `cache` (`week14_v1.0`): `events.emit("cache", "answer_cache_lookup", "hit"|"miss", duration_ms=…, cache_layer="answer", cache_backend="memory")`; tương tự `retrieval_cache_lookup`, `prompt_cache_lookup`. Không ghi khóa đầy đủ (ghi 12 ký tự đầu của hash: `cache_key_prefix`).
- `retrieval_trace.cache = {"answer": "hit"|"miss"|"disabled", "retrieval": …, "prompt": …}`; với answer hit, trace là bản lưu kèm `cache.served_from_query_id` (query_id của lượt gốc).
- `AskTimings.cache_lookup_ms` (contract mới).
- SSE (`api/routes/ask_stream.py::PHASES`): không map stage `cache` sang phase mới (giữ nguyên `sse_v2`); khi answer hit, SSE phát `status(accepted)` → `status(routing)` → `final` hợp lệ theo `IR2.4-AC1`.

## 4. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `answer.enabled` | `true` | `configs/cache.yaml` | |
| `retrieval.enabled` | `true` | như trên | |
| `prompt.enabled` | `true` | như trên | |
| `backend` | `memory` | như trên | D-16 |
| `ttl_seconds` | 86400 | như trên | Một ngày; khóa đã có phiên bản nên TTL chỉ để giới hạn bộ nhớ |
| `max_entries` | 2000 mỗi tầng | như trên | Mỗi answer ~10–20 KB → < 50 MB |
| `cache_schema` | `cache_v1` | hằng trong `caching/` | Đổi cấu trúc giá trị thì đổi để miss toàn bộ |
| `gate_version` | hằng mới trong `orchestration/rag_pipeline.py` (`gate_v1`) | code | Đổi logic Gate thì đổi để answer cache cũ miss |

## 5. Tiêu chí chấp nhận

- **FR2.9-AC1** Given answer cache bật, When cùng câu hỏi (khác hoa/thường, khoảng trắng, dấu "?" cuối) và cùng `as_of_date` được hỏi lần hai, Then lần hai không gọi retrieval và Model Gateway (đếm = 0), phản hồi có cùng `answer`, `citations`, `evidence`, `grounding_status = PASS`, `query_id` mới, `AskOutcome.versions` giữ đúng bộ phiên bản gốc, log `cache/answer_cache_lookup` trạng thái `hit`.
- **FR2.9-AC2** Given cùng câu nhưng `as_of_date` khác, hoặc `corpus_version`, `retrieval_config_version`, `threshold_config_version`, `prompt_version`, `model`, `metadata_filters` khác (mỗi trường một test), Then miss.
- **FR2.9-AC3** Given các cặp câu khác nghĩa ở bảng mục 3.1 (Vợ/Chồng, trước/sau, Nam/Nữ), Then cả ba tầng đều miss.
- **FR2.9-AC4** Given lượt trả ABSTAIN, ERROR, NEEDS_CLARIFICATION, Gate FAIL, hoặc `fallback_status != "none"`, Then không ghi answer cache (lần sau vẫn chạy pipeline).
- **FR2.9-AC5** Given retrieval cache hit, Then Confidence Filter, MMR, Parent-Context, sinh và Gate vẫn chạy (đếm lời gọi generator = 1), và kết quả Gate quyết định phản hồi.
- **FR2.9-AC6** Given `scripts/run_rag_batch.py` chạy official và người chạy yêu cầu bật cache cho lượt đó (`LEGAL_RAG_CACHE=on`, hoặc `LEGAL_RAG_CACHE_CONFIG` trỏ tới cấu hình có một tầng bật), Then lượt chạy dừng trước khi đọc input với lỗi nêu khóa cache (ví dụ `answer_cache_enabled`); Given không đặt hai biến đó (dù `configs/cache.yaml` của API đang bật), Then lượt official chạy, không dựng cache nào, và manifest official ghi ba cờ cache `false`.
- **FR2.9-AC7** Given lượt trả lời làm rõ (spec FR7), Then answer cache không đọc, không ghi.
- **FR6.5-AC1** Given prompt cache hit với `LLMResponse` đã lưu mà Gate hiện tại kết luận FAIL (ví dụ đổi `gate_version` để Gate chặt hơn, hoặc evidence giả khác), Then phản hồi là ABSTAIN theo Gate, không trả nội dung đã lưu.
- **FR6.5-AC2** Given prompt khác một byte, hoặc `model`/tham số sinh khác, Then prompt cache miss.
- **NFR2.2-AC1** Given answer cache hit (backend bộ nhớ, API qua `TestClient`, 200 lần), Then p95 thời gian xử lý ở server (`timings.total_ms`) < 200 ms; với API live trên máy dev, p95 thời gian ở client < 200 ms cho 30 câu Dev30 hỏi lần hai (báo cáo ghi máy, D-10).
- **FR2.9-AC8** Cache không lưu câu hỏi gốc: quét toàn bộ khóa và giá trị của backend sau 10 câu, không thấy nguyên văn câu hỏi; với backend ngoài (Redis giả), không thấy email/số điện thoại có trong câu trả lời giả.
- **FR2.9-AC9** Given `scripts/cache_admin.py flush --corpus-version X` với backend giả hỗ trợ tiền tố, Then mọi khóa có tiền tố phiên bản X bị xóa, khóa phiên bản khác giữ nguyên (đáp ứng phần xóa cache của FR8.9; tách mã riêng để không trùng `FR8.9-AC3` của spec Corpus Release).
- **FR2.9-AC10** Given `scripts/cache_admin.py flush --corpus-version X` (hoặc `--all`) chạy không có backend truyền vào, Then mã thoát 2 và stderr nêu cần khởi động lại API; không backend nào bị tạo rồi "xóa".
- **FR2.9-AC11** Given `AskService` dựng bằng `build_ask_service` (mode mock, ba tầng bật) đã có mục trong answer, retrieval, prompt cache sau một câu SUCCESS, When dựng lại service như lúc API khởi động lại, Then ba backend của service mới rỗng và cùng câu hỏi đó là `miss` ở answer cache (pipeline chạy lại, đếm lời gọi generator = 1).

## 6. Cách đo

| Chỉ số | Tập dữ liệu | Cách tính | Ngưỡng đạt |
| --- | --- | --- | --- |
| NFR2.2 | Dev30 hỏi hai lần qua API live, máy dev | p95 lần hai (client) | < 200 ms |
| An toàn khớp chính xác | Bộ cặp câu `test/fixtures/cache/contrast_pairs_v1.jsonl` (≥ 40 cặp khác nghĩa do người viết, gồm bảng mục 3.1) | số cặp bị coi là cùng khóa | 0 |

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
| Khớp ngữ nghĩa | Bỏ (cả 3 tầng chỉ khớp chính xác sau chuẩn hóa, mục 3.1) | **Đã chốt** |
| D-16 (cache) | Bộ nhớ trong tiến trình; Redis mở rộng sau | **Đã chốt** |
| Stage `cache` mới trong `EventStage` và thứ tự FR9.9 | Có | **Đã chốt** |

## 10. Bằng chứng khi xong

> Điền khi khối hoàn thành: `test/caching/test_keys.py`, `test/caching/test_answer_cache.py`, `test/caching/test_prompt_cache.py`, `test/api/test_cache_latency.py`, báo cáo `reports/sprint14/cache_dev.md`, commit, dòng ma trận FR2.9, FR6.5, NFR2.2.
