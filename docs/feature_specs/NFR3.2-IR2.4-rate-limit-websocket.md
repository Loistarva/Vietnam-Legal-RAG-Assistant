# Feature spec: Rate Limiter và kênh WebSocket

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | NFR3.2; IR2.4 (phần GĐ3: WebSocket); ràng buộc FR5.1, IR2.2, IR2.5, FR9.9 |
| Khối trên sơ đồ | Security & API Key Guard → **Rate Limiter (Redis)** → Session & History Manager; **Fast API Gateway (SSE Streaming / WebSocket Controller)** |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | Draft |
| Sprint dự kiến | Sprint 14, đợt 1 (01–04/12/2026) |
| Owner code | Dev 5 (`api/`) |

## 1. Mục tiêu

- **Rate limit (NFR3.2).** API hiện chỉ có API Key Guard và hàng đợi `LEGAL_RAG_MAX_CONCURRENCY` (mặc định 1 câu xử lý cùng lúc, `api/settings.py`). Một client có key có thể gửi liên tục và chiếm GPU của mọi người. NFR3.2 yêu cầu giới hạn theo IP và theo phiên, có cấu hình, vượt thì 429 `RATE_LIMITED`.
- **WebSocket (IR2.4).** SSE (`POST /api/v1/ask/stream`, `sse_v2`, `docs/api/sse_events.md`) đã có. IR2.4 cho phép WebSocket là phương án thay thế "với cùng loại event". Spec này thêm `GET /api/v1/ask/ws` (WebSocket) phát đúng các event `status`/`final`/`error` của SSE, cho client không đọc được SSE qua POST (ví dụ front-end ReactJS ở spec IR1.7).

## 2. Phạm vi

- **Làm:** dependency rate limit cho `/ask`, `/ask/stream`, `/ask/ws`, `/sessions/*`; backend bộ nhớ (mặc định) và Redis (tùy chọn, D-16); endpoint WebSocket; contract `RATE_LIMITED`; OpenAPI và tài liệu event.
- **Không làm:** rate limit theo API key riêng từng tenant; chặn IP vĩnh viễn; nhiều câu hỏi song song trên một kết nối WebSocket; stream token câu trả lời (cấm theo FR5.1).

## 3. Thiết kế: Rate Limiter

### 3.1. Vị trí và thứ tự

Theo sơ đồ: API Key Guard → Rate Limiter → Session Manager. Cụ thể ở FastAPI:

```
request → CORS → (dependency) require_api_key → (dependency) validated_ask_request → (dependency) enforce_rate_limit → handler
```

- Đặt **sau** API Key Guard: request không có key/sai key bị 401 và không tốn hạn mức (không cho kẻ lạ làm hết hạn mức của client thật theo IP chung).
- Đặt **sau** validation body: cần `session_id` để đếm theo phiên. Request 422 không tốn hạn mức.
- `GET /api/v1/health` không giới hạn.

### 3.2. Thuật toán

Cửa sổ trượt xấp xỉ bằng hai cửa sổ cố định (sliding window counter): với mỗi khóa và cửa sổ `W` giây, `count = curr + prev × (1 − elapsed/W)`; vượt `limit` thì từ chối. Hai phạm vi kiểm độc lập, request phải qua cả hai:

| Phạm vi | Khóa | Mặc định |
| --- | --- | --- |
| IP | `ip:<địa chỉ client>` | `/ask*`: 20 request / 60 s; `/sessions/*`: 120 / 60 s |
| Phiên | `session:<session_hash>` (spec FR7; nếu phiên tắt thì dùng `session_id` request gửi) | `/ask*`: 10 / 60 s |

- Địa chỉ client: `request.client.host`. Chỉ đọc `X-Forwarded-For` khi IP kết nối nằm trong `trusted_proxies` (cấu hình); không thì bỏ qua header (chống giả IP).
- Request không có `session_id` chỉ bị giới hạn theo IP.
- `Retry-After` = số giây (làm tròn lên) tới khi `count` xuống dưới `limit`.

### 3.3. Phản hồi khi vượt

- HTTP 429, body `ApiError` (5.3.4): `schema_version`, `query_id` (header `X-Query-ID` như 401/422), `error_code = RATE_LIMITED`, `message = "Bạn gửi quá nhiều yêu cầu. Vui lòng thử lại sau ít phút."`, `details = [{"type": "rate_limited", "scope": "ip"|"session", "retry_after_seconds": n}]`; header `Retry-After: n`.
- `/ask/stream`: kiểm trước khi mở stream → 429 JSON như trên (giống 401/422 hiện nay). WebSocket: mục 4.4.
- Không chạy pipeline, không tạo phiên, không lưu lượt (spec FR7, FR7.2-AC6).
- Log stage `api`: `events.emit("api", "rate_limited", "rejected", error_code="RATE_LIMITED", rate_limit_scope=…, http_status=429)`. Không ghi IP gốc: ghi `client_hash` (HMAC như `session_hash`, khóa `LEGAL_RAG_SESSION_HASH_KEY`; nếu phiên tắt thì SHA-256 + muối khởi tạo ngẫu nhiên mỗi lần chạy).

### 3.4. Backend (D-16)

- `RateLimitBackend` Protocol (`api/rate_limit.py`): `hit(key, window_seconds, now) -> (curr, prev, window_start)`.
- `MemoryRateLimitBackend`: dict + khóa, dọn khóa cũ mỗi 1.000 lượt gọi; đúng cho API một tiến trình.
- `RedisRateLimitBackend` (khối sơ đồ): `INCR` + `EXPIRE` theo khóa `legal_rag:rl:<scope>:<id>:<window_start>`; chỉ khi TL duyệt dependency `redis` (chung với spec FR2.9). Redis không kết nối được → **cho qua** (fail-open) và log `rate_limit_backend_unavailable` mỗi phút một lần; lý do: rate limit bảo vệ tài nguyên, không phải kiểm soát truy cập (đã có API key). Ghi rõ lựa chọn này trong chính sách.

## 4. Thiết kế: WebSocket

### 4.1. Endpoint và xác thực

- `GET /api/v1/ask/ws` (nâng cấp WebSocket). Mỗi kết nối xử lý **đúng một** câu hỏi rồi đóng.
- Xác thực, theo thứ tự:
  1. Header `X-API-Key` lúc bắt tay (client không phải trình duyệt: Python, CLI, test).
  2. Nếu không có header: tin nhắn đầu tiên của client phải là `{"type": "auth", "api_key": "<key>"}` trong 5 giây.
  - Không nhận key qua query string (key lộ trong log của proxy/trình duyệt).
  - Sai/thiếu key: server gửi event `error` với body `ApiError` `AUTH_REQUIRED` rồi đóng mã 1008; không chạy pipeline (IR2.2-AC1 tương đương).
- Kiểm `Origin` theo `LEGAL_RAG_CORS_ORIGINS` như CORS hiện tại (WebSocket không qua CORS middleware): Origin không nằm trong danh sách (khi danh sách khác rỗng) → đóng 1008 trước khi nhận tin.

### 4.2. Tin nhắn

Client → server (sau xác thực): `{"type": "ask", "request": <AskRequest JSON>}`. `AskRequest` validate bằng đúng model (`extra="forbid"`); sai → event `error` với `ApiError` `INVALID_REQUEST` (giống 422) rồi đóng 1008. Giới hạn 2.000 ký tự (FR1.7) áp như HTTP.

Server → client: mỗi tin là một JSON `{"event": "status"|"final"|"error", "id": <seq>, "data": <payload>}`, trong đó `event`, `id`, `data` **trùng từng trường** với khung SSE tương ứng (`format_sse` ở `api/routes/ask_stream.py`): cùng `sse_version`, cùng `phase` (`accepted`, `routing`, `retrieving`, `reranking`, `generating`, `validating`), cùng payload `final` (= `AskResponse` JSON) và `error`.

### 4.3. Hiện thực

- Tách phần sinh chuỗi event của `ask_stream` (hàng đợi `_QueueSink`, ánh xạ `PHASES`, dựng payload `final`/`error`) thành một async generator dùng chung `stream_events(body, service, query_id, log) -> AsyncIterator[tuple[event, seq, data]]` trong `api/routes/ask_stream.py`; SSE bọc bằng `format_sse`, WebSocket bọc bằng `websocket.send_json`. Không viết logic thứ hai.
- Pipeline chạy trong executor như SSE (`loop.run_in_executor`), dùng chung `slots` (`LEGAL_RAG_MAX_CONCURRENCY`).
- Client ngắt kết nối giữa chừng: log `client_disconnected` như SSE; không lưu lượt (spec FR7).
- Sau `final`/`error`: đóng mã 1000.

### 4.4. Rate limit trên WebSocket

Kiểm khi nhận tin `ask` (sau xác thực và validate). Vượt → event `error` với `ApiError` `RATE_LIMITED` (body như 3.3, `details[0].retry_after_seconds`) rồi đóng 1008.

## 5. Contract (`week14_v1.0`)

- `ErrorCode` thêm `RATE_LIMITED`; SRS 5.3.4 thêm dòng: `RATE_LIMITED` → HTTP 429, không có `AskResponse`, body `ApiError`.
- `api/openapi.json`: 429 trong `responses` của `/ask`, `/ask/stream`, `/sessions/*`. OpenAPI không mô tả WebSocket; mô tả trong `docs/api/sse_events.md` (đổi tên mục thành "Sự kiện SSE và WebSocket") và một dòng trong `info.description`.
- Không đổi `sse_version` (`sse_v2`): payload không đổi.

## 6. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `rate_limit.enabled` | `true` | `configs/api_limits.yaml` (mới) | |
| `rate_limit.backend` | `memory` | như trên | D-16 |
| `rate_limit.ask_per_ip` | 20 / 60 s | như trên | Mỗi câu live 20–100 s; 20/phút đã vượt năng lực một GPU, chặn được lặp vòng |
| `rate_limit.ask_per_session` | 10 / 60 s | như trên | Một người gõ tay không quá 10 câu/phút |
| `rate_limit.sessions_per_ip` | 120 / 60 s | như trên | Endpoint đọc rẻ |
| `rate_limit.trusted_proxies` | `[]` | như trên | Không tin `X-Forwarded-For` mặc định |
| `websocket.enabled` | `true` | như trên | |
| `websocket.auth_timeout_seconds` | 5 | như trên | |
| `websocket.max_message_bytes` | 16384 | như trên | Câu hỏi ≤ 2.000 ký tự (≤ ~8 KB UTF-8) + trường khác |

## 7. Tiêu chí chấp nhận

- **NFR3.2-AC1** Given `ask_per_ip = 3/60 s` (cấu hình test, đồng hồ giả), When cùng IP gửi 4 request hợp lệ trong 60 s, Then 3 request đầu 200 và request thứ 4 là 429 với body `ApiError` `error_code = RATE_LIMITED`, `details[0].scope = "ip"`, header `Retry-After` là số nguyên dương, và pipeline được gọi đúng 3 lần.
- **NFR3.2-AC2** Given `ask_per_session = 2`, When một phiên gửi 3 request từ hai IP khác nhau, Then request thứ 3 là 429 `scope = "session"`.
- **NFR3.2-AC3** Given request sai/thiếu API key hoặc body 422, Then không tính vào hạn mức (sau 10 request 401, request hợp lệ đầu tiên vẫn 200).
- **NFR3.2-AC4** Given `X-Forwarded-For: 1.2.3.4` từ IP không thuộc `trusted_proxies`, Then khóa đếm dùng IP kết nối, không dùng 1.2.3.4.
- **NFR3.2-AC5** Given `/api/v1/health`, Then không bao giờ 429.
- **NFR3.2-AC6** Given backend Redis giả ném lỗi kết nối, Then request được cho qua và log có `rate_limit_backend_unavailable`.
- **NFR3.2-AC7** Log sự kiện `rate_limited` không chứa IP gốc hay `session_id` gốc.
- **IR2.4-AC4** Given WebSocket với header `X-API-Key` hợp lệ và tin `ask` hợp lệ, Then server gửi ≥ 1 event `status` rồi đúng 1 event `final`, không event `status` nào chứa nội dung câu trả lời, rồi đóng 1000; `data` của `final` bằng phản hồi JSON của `/ask` cho cùng request (trừ `query_id`, `timings`), giống IR2.4-AC2.
- **IR2.4-AC5** Given cùng request qua SSE và WebSocket, Then danh sách `(event, data.phase)` của hai kênh trùng nhau.
- **IR2.4-AC6** Given không có header và tin đầu là `{"type": "auth", "api_key": <đúng>}`, Then được phục vụ như AC4; Given key sai hoặc quá 5 s không gửi auth, Then event `error` `AUTH_REQUIRED`, đóng 1008, pipeline không chạy.
- **IR2.4-AC7** Given Gate Ungrounded (fixture `[mock:gate_fail]`), Then event `final` chứa thông báo từ chối, không chứa bản nháp (IR2.4-AC3, FR5.1-AC1).
- **IR2.4-AC8** Given tin `ask` có trường lạ hoặc `query` 2.001 ký tự, Then event `error` với `ApiError` `INVALID_REQUEST`, đóng 1008.
- **IR2.4-AC9** Given `Origin` không nằm trong `LEGAL_RAG_CORS_ORIGINS` (danh sách khác rỗng), Then kết nối bị đóng 1008 trước khi xử lý tin.

Test dùng `fastapi.testclient.TestClient.websocket_connect` với pipeline giả (`LEGAL_RAG_PIPELINE_MODE=mock`), không cần dịch vụ thật.

## 8. Cách đo

| Chỉ số | Cách đo | Ngưỡng đạt |
| --- | --- | --- |
| Độ trễ thêm của rate limiter | 1.000 request mock qua `TestClient`, so bật/tắt | p95 thêm < 2 ms |
| NFR2.1 qua WebSocket | `scripts/measure_sse_ttfb.py` thêm chế độ `--transport ws`, Dev30 live, máy dev | p95 tới event `status` đầu < 2 s (như SSE) |

## 9. Ảnh hưởng tới phần đã có

- Chạy lại: IR2.1, IR2.2, IR2.4, IR2.5 (bảng 5.3.4 có dòng mới → thêm test), NFR3.1, FR9.9 (sự kiện `api` mới), `test/api/`, `test/test_measure_sse_ttfb.py`.
- `test/api/test_openapi_contract.py::test_paths_methods_and_security` đang khẳng định tập mã HTTP của `/ask` là `{200, 401, 422, 500, 503, 504}`: cập nhật thêm `429` cùng snapshot mới.
- Streamlit (`frontend/api_client.py`): xử lý 429 bằng thông báo thân thiện (IR1.3-AC2), đọc `Retry-After`.

## 10. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Nhiều người sau cùng một NAT bị chặn chung | Giới hạn theo IP đủ rộng (20/phút); giới hạn chính theo phiên |
| Backend bộ nhớ không chia sẻ giữa nhiều worker uvicorn | Hiện chạy một worker; nhiều worker thì cần Redis (ghi trong README triển khai) |
| WebSocket qua proxy bị cắt do chờ lâu (câu trả lời > 60 s) | Event `status` theo từng giai đoạn giữ kết nối hoạt động; thêm ping/pong của Starlette mặc định |
| Lộ key qua tin `auth` trong log | Không log nội dung tin client; `PIIMasker(secret_values=keys)` vẫn che nếu có |

## 11. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| D-16 (rate limit) | Bộ nhớ; Redis khi duyệt dependency | |
| Fail-open khi Redis lỗi | Có | |
| Xác thực WebSocket | Header hoặc tin `auth` đầu tiên; không query string | |
| Hạn mức mặc định | 20/phút/IP, 10/phút/phiên cho `/ask*` | |

## 12. Bằng chứng khi xong

> Điền khi khối hoàn thành: `test/api/test_rate_limit.py`, `test/api/test_ask_ws.py`, `docs/api/sse_events.md`, `api/openapi.json`, commit, dòng ma trận NFR3.2, IR2.4.
