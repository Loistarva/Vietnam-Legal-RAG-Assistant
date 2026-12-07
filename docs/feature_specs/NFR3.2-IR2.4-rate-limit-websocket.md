# Feature spec: Rate Limiter (`NFR3.2`) — và quyết định hoãn WebSocket (`IR2.4`)

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | **NFR3.2** (triển khai); **IR2.4 (WebSocket): Deferred (SRS 2.3.0)** — giữ SSE `sse_v2` làm kênh streaming chuẩn; ràng buộc IR2.2, IR2.5, FR9.9 |
| Khối trên sơ đồ | Security & API Key Guard → **Rate Limiter** → Session & History Manager; Fast API Gateway (SSE Streaming Controller) |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | Ready (đã sửa P0-3 `ApiError.details` và P1-6) |
| Sprint dự kiến | GĐ3 (01–13/12), đợt 2 (05–07/12/2026) |
| Owner code | Dev 5 (`api/rate_limit.py`, `api/routes/`, `api/errors.py`, `frontend/api_client.py` phần thông báo 429) |

## 1. Mục tiêu

- **Rate limit (NFR3.2):** API hiện chỉ có API Key Guard và hàng đợi `LEGAL_RAG_MAX_CONCURRENCY` (mặc định 1 câu xử lý cùng lúc, `api/settings.py`). Một client có key có thể gửi liên tục và chiếm GPU của mọi người. NFR3.2 yêu cầu giới hạn theo IP và theo phiên, có cấu hình, vượt thì trả HTTP 429 `RATE_LIMITED`.
- **WebSocket (`IR2.4` phần GĐ3 — `Deferred`):** Hệ thống đã có SSE (`POST /api/v1/ask/stream`, `sse_v2`, `docs/api/sse_events.md`) hoạt động ổn định và được Streamlit sử dụng. SRS `IR2.4` ghi WebSocket chỉ là *"phương án thay thế với cùng loại event"*, không bắt buộc có song song. Vì vậy **hoãn WebSocket** trong SRS 2.3.0 để tránh thêm handshake xác thực, kiểm `Origin` và khung đóng 1008 không có client sử dụng.

## 2. Phạm vi

- **Làm:** dependency rate limit cho `/api/v1/ask`, `/api/v1/ask/stream`, `/api/v1/sessions/*`; backend bộ nhớ in-memory (mặc định, D-16) kèm Protocol `RateLimitBackend` sạch để cắm Redis sau; contract `RATE_LIMITED` (HTTP 429); cập nhật OpenAPI và xử lý thông báo 429 trên `frontend/api_client.py`.
- **Bổ sung 05/12/2026 (sau khi hợp nhất PR #72):** giới hạn theo IP cho `POST /api/v1/summarize` (bộ đếm riêng) và thông báo 429 trên tab Tóm tắt (`frontend/components/summary_panel.py`).
- **Không làm:** WebSocket `GET /api/v1/ask/ws` (`Deferred`); rate limit theo từng API key/tenant; chặn IP vĩnh viễn; cài dependency `redis` trong đợt GĐ3 (01–13/12) (D-16).

## 3. Thiết kế: Rate Limiter (`api/rate_limit.py`, mới)

### 3.1. Vị trí và thứ tự dependency trong FastAPI

Theo sơ đồ: API Key Guard → Validation → Rate Limiter → Session Manager.

```text
/ask, /ask/stream:
  request → CORS → route dependency: require_api_key (401)
          → parameter dependency: validated_ask_request (422)
          → parameter dependency: enforce_ask_rate_limit(request, body=Depends(validated_ask_request)) (429)
          → handler

/sessions/*:
  request → CORS → route dependency: require_api_key (401)
          → body validation (422)
          → parameter dependency: enforce_session_rate_limit(request) (429, chỉ giới hạn theo IP)
          → handler

/summarize:
  request → CORS → route dependency: require_api_key (401)
          → route dependency: enforce_summarize_rate_limit(request) (429, chỉ theo IP; gán query_id "sum_<hex>")
          → handler: đọc multipart (408/413/415/422) → chờ slot tóm tắt → xử lý
```

- **Bắt buộc** đặt `enforce_ask_rate_limit` phụ thuộc vào `validated_ask_request` (không đặt chung danh sách route `dependencies=[...]` với `require_api_key`): bảo đảm FastAPI kiểm 401 và 422 **trước** khi kiểm hạn mức, để request 401/422 không bao giờ tốn hạn mức (`NFR3.2-AC3`).
- `/summarize` kiểm hạn mức **trước khi đọc tệp tải lên** (tới 10 MB), để request vượt hạn mức không tốn băng thông và bộ nhớ. Vì vậy request bị 408/413/415/422 do tệp vẫn tính vào hạn mức; request 401 thì không.
- `GET /api/v1/health` không giới hạn (`NFR3.2-AC5`).

### 3.2. Thuật toán (check-before-increment)

Cửa sổ trượt xấp xỉ bằng hai cửa sổ cố định (sliding window counter) trong cùng một khóa đồng bộ (`threading.Lock`):

- Với mỗi khóa và cửa sổ `W` giây, tính `elapsed = now - window_start` (`0 <= elapsed < W`), trọng số cửa sổ trước `w = 1 - elapsed / W`, và `estimated = curr + prev * w`.
- **Kiểm trước khi tăng (check-before-increment):**
  - Nếu `estimated >= limit`: **từ chối ngay (429), KHÔNG tăng `curr`** (tránh client retry sớm tự kéo dài thời gian bị chặn mãi mãi).
  - Nếu qua cả 2 phạm vi (IP và Phiên): mới tăng `curr += 1` cho cả 2 khóa.
- **`Retry-After` (số nguyên dương `≥ 1`):** số giây nguyên nhỏ nhất `r ≥ 1` sao cho, nếu không có request nào thêm, ước lượng tại `now + r` **nhỏ hơn hẳn** `limit`. Khi `now + r` sang cửa sổ mới thì bộ đếm hiện tại thành `prev` của cửa sổ mới với trọng số `1 - elapsed'/W` (mô phỏng đúng lúc chuyển cửa sổ). Không dùng `ceil(W - elapsed)`: đúng lúc chuyển cửa sổ, `prev` còn trọng số 1 nên request thử lại vẫn bị 429.
  - Khi cả IP và Phiên cùng vượt: lấy `max(retry_after_ip, retry_after_session)` và báo `scope` có `retry_after` lớn hơn.

| Phạm vi | Khóa | Mặc định |
| --- | --- | --- |
| IP | `ip:<nhóm endpoint>:<client_hash>` (mỗi nhóm `ask`, `sessions`, `summarize` một bộ đếm) | `/ask*`: 20 request / 60 s; `/sessions/*`: 120 / 60 s; `/summarize`: 5 / 60 s |
| Phiên | `session:<session_hash>` (spec FR7; nếu phiên tắt thì dùng `session_id` request gửi) | `/ask*`: 10 / 60 s |

- Địa chỉ client: `request.client.host`. Chỉ đọc `X-Forwarded-For` khi IP kết nối nằm trong `trusted_proxies`; không thì bỏ qua header (chống giả IP). Khi đọc, duyệt danh sách từ **phải sang trái**, bỏ qua các hop thuộc `trusted_proxies` và lấy IP hợp lệ đầu tiên không thuộc `trusted_proxies`. Không lấy phần tử đầu (trái cùng), vì client tự ghi được phần đó. Header rỗng, gặp hop không phải IP hợp lệ, hoặc mọi hop đều thuộc `trusted_proxies` thì dùng IP kết nối.
- `request.client.host` phải là IP kết nối thật: API chạy bằng `python -m api` (tắt proxy header của Uvicorn); chạy thẳng `uvicorn` thì thêm `--no-proxy-headers`. Mặc định Uvicorn tin `X-Forwarded-For` từ 127.0.0.1 và thay `client.host` trước khi tới ứng dụng, nên client cục bộ tự chọn được IP.
- Request không có `session_id` chỉ bị giới hạn theo IP.

### 3.3. Phản hồi HTTP 429 (khớp `api/errors.py::ApiError` và `ValidationDetail`)

- HTTP **429**, header **`Retry-After: <n>`** (số nguyên dương), header `X-Query-ID`.
- Body **`ApiError`** giữ nguyên `details: list[ValidationDetail]` hiện hành (`extra="forbid"`, 3 trường `loc`, `msg`, `type` trong `api/errors.py`, không phá schema `ValidationDetail`):
  - `schema_version`: `SCHEMA_VERSION`
  - `query_id`: `request.state.query_id`
  - `error_code`: `"RATE_LIMITED"`
  - `message`: `"Bạn gửi quá nhiều yêu cầu. Vui lòng thử lại sau ít phút."`
  - `details`: `[ValidationDetail(loc=["rate_limit", scope], msg=f"Vượt giới hạn theo {scope}; thử lại sau {n} giây", type="rate_limited")]` (với `scope` ∈ `{"ip", "session"}`).
- `/ask/stream`: kiểm trước khi mở stream → trả 429 JSON như trên (giống 401/422 hiện nay).
- `/summarize`: 429 dùng envelope chung `ApiError` như trên (không có `retryable`, giống lỗi guard 401 của endpoint này); `query_id` dạng `sum_<hex>`. Tab Tóm tắt hiển thị thời gian chờ đọc từ `Retry-After`.
- Không chạy pipeline, không tạo phiên, không lưu lượt (`FR7.2-AC6`).
- Log stage `api`: `events.emit("api", "rate_limited", "rejected", error_code="RATE_LIMITED", rate_limit_scope=scope, retry_after_seconds=n, client_hash=client_hash, http_status=429)`. Không ghi IP gốc hay `session_id` gốc (`client_hash` dùng HMAC với `LEGAL_RAG_SESSION_HASH_KEY`, hoặc SHA-256 + muối ngẫu nhiên khởi tạo mỗi lần chạy nếu phiên tắt).

### 3.4. Backend (D-16)

- `RateLimitBackend` Protocol (`api/rate_limit.py`): `check_and_hit(keys: Sequence[tuple[str, int, int]], *, now: float) -> RateLimitDecision` (nhận danh sách `(key, limit, window_seconds)` để kiểm nguyên tử tất cả phạm vi trước khi tăng).
- `MemoryRateLimitBackend`: dict + `threading.Lock`, dọn khóa hết hạn mỗi 1.000 lượt gọi; mặc định cho API một tiến trình.
- Backend ngoài (Redis, mở rộng sau khi duyệt dependency `redis`): lỗi kết nối → **fail-open** (cho request đi qua) và log `rate_limit_backend_unavailable` tối đa mỗi phút 1 lần.

## 4. Contract (`week14_v1.0`)

- `ErrorCode` thêm `"RATE_LIMITED"`; SRS 5.3.4 thêm dòng: `RATE_LIMITED` → HTTP 429, body `ApiError` + header `Retry-After`.
- `api/openapi.json`: thêm response `429` (`ApiError`) cho `/api/v1/ask`, `/api/v1/ask/stream`, `/api/v1/sessions/*`; bổ sung 05/12/2026 cho `/api/v1/summarize` (SRS mục 5.3.4b, Bảng 2 thêm dòng `RATE_LIMITED`). Không đổi schema.

## 5. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `rate_limit.enabled` | `true` | `configs/api_limits.yaml` (mới) | |
| `rate_limit.backend` | `memory` | như trên | D-16 |
| `rate_limit.ask_per_ip` | 20 / 60 s | như trên | Mỗi câu live 30–100 s; 20/phút chặn được lặp vòng |
| `rate_limit.ask_per_session` | 10 / 60 s | như trên | Một người gõ tay không quá 10 câu/phút |
| `rate_limit.sessions_per_ip` | 120 / 60 s | như trên | Endpoint đọc rẻ |
| `rate_limit.summarize_per_ip` | 5 / 60 s | như trên | Mỗi bản án chạy vài phút trên 1 slot (`LEGAL_RAG_SUMMARY_MAX_CONCURRENCY=1`); 5/phút đủ để gửi lại thủ công, chặn gửi dồn |
| `rate_limit.trusted_proxies` | `[]` | như trên | Không tin `X-Forwarded-For` mặc định |

## 6. Tiêu chí chấp nhận

- **NFR3.2-AC1** Given `ask_per_ip = 3/60 s` (cấu hình test, đồng hồ giả), When cùng IP gửi 4 request hợp lệ trong 60 s, Then 3 request đầu 200 và request thứ 4 là 429 với body `ApiError` `error_code = RATE_LIMITED`, `details[0].type == "rate_limited"`, `details[0].loc == ["rate_limit", "ip"]`, header `Retry-After` là số nguyên dương (`>= 1`), và pipeline được gọi đúng 3 lần. Gửi thêm 2 request bị 429 nữa không làm tăng bộ đếm (chờ đúng `Retry-After` giây thì request tiếp theo được 200, chờ ít hơn 1 giây vẫn 429, kể cả khi 3 request dồn đúng đầu cửa sổ và lần thử lại rơi đúng lúc chuyển cửa sổ).
- **NFR3.2-AC2** Given `ask_per_session = 2`, When một phiên gửi 3 request từ hai IP khác nhau, Then request thứ 3 là 429 với `details[0].loc == ["rate_limit", "session"]`.
- **NFR3.2-AC3** Given request sai/thiếu API key (401) hoặc body không hợp lệ (422), Then không tính vào hạn mức (sau 10 request 401 hoặc 422, request hợp lệ đầu tiên vẫn 200).
- **NFR3.2-AC4** Given `X-Forwarded-For: 1.2.3.4` từ IP không thuộc `trusted_proxies`, Then khóa đếm dùng IP kết nối, không dùng 1.2.3.4. Given IP kết nối thuộc `trusted_proxies` và `X-Forwarded-For: <IP tự ghi>, <IP client thật>[, <proxy tin cậy>]`, Then khóa đếm dùng `<IP client thật>` (đổi `<IP tự ghi>` không vượt được hạn mức). Given header rỗng, có hop không hợp lệ, hoặc toàn hop tin cậy, Then dùng IP kết nối. Given API chạy bằng `python -m api`, client kết nối từ 127.0.0.1 gửi `X-Forwarded-For` khác nhau mỗi lần, Then vẫn đếm chung một khóa IP kết nối.
- **NFR3.2-AC5** Given `/api/v1/health`, Then không bao giờ 429.
- **NFR3.2-AC6** Given backend giả ném lỗi kết nối, Then request được cho qua (fail-open) và log có `rate_limit_backend_unavailable`.
- **NFR3.2-AC7** Log sự kiện `rate_limited` không chứa IP gốc hay `session_id` gốc (chỉ có `client_hash` / `session_hash`).
- **NFR3.2-AC8** (bổ sung 05/12/2026) Given `summarize_per_ip = 1/60 s`, When cùng IP gửi 2 upload hợp lệ tới `/api/v1/summarize`, Then upload thứ 2 là 429 `RATE_LIMITED` (`details[0].loc == ["rate_limit", "ip"]`, có `Retry-After`, `query_id` dạng `sum_<hex>` trùng header `X-Query-ID`) và tệp không được đọc. Request thiếu API key vẫn 401 và không tính vào hạn mức; hạn mức `/summarize` độc lập với `/ask`.

## 7. Cách đo

| Chỉ số | Cách đo | Ngưỡng đạt |
| --- | --- | --- |
| Độ trễ thêm của rate limiter | 1.000 request mock qua `TestClient`, so bật/tắt | p95 thêm < 2 ms |

## 8. Ảnh hưởng tới phần đã có

- Chạy lại: IR2.1, IR2.2, IR2.4 (SSE), IR2.5, NFR3.1, FR9.9, `test/api/`.
- `test/api/test_openapi_contract.py::test_paths_methods_and_security`: cập nhật tập mã HTTP của `/ask` thêm `429` cùng snapshot `api/openapi.json` mới.
- Streamlit (`frontend/api_client.py`): xử lý 429 bằng thông báo thân thiện đọc `Retry-After` (IR1.3-AC2).
- `/summarize` (FR10.8, sửa 05/12/2026): request chờ slot tóm tắt ngay trong event loop, không giữ worker thread. Trước đây mỗi request chờ giữ một thread của threadpool chung (40 thread), nên 45 upload xếp hàng làm `/health` treo quá 60 s và `/ask` mất khoảng 57 s. Hết `deadline_seconds` khi đang chờ slot vẫn trả 504 `LLM_TIMEOUT` (`retryable=true`) như cũ.
- `/ask`, `/ask/stream` (hàng đợi `LEGAL_RAG_MAX_CONCURRENCY`, sửa 05/12/2026): lỗi cùng loại. `/ask` là route đồng bộ, chờ slot trong thread của threadpool chung; `/ask/stream` chờ trong thread executor. Rate limit không chặn hết, vì một IP được 20 câu/phút còn mỗi câu chạy 30–100 s. Với 45 câu `/ask` xếp hàng, `/health` treo quá 60 s và cả request thiếu API key cũng mất 57 s mới nhận 401. Nay cả ba endpoint chờ bằng `api/slots.py::FairSlots`: chờ trong event loop, theo thứ tự đến như semaphore cũ, chỉ lấy thread khi đã giữ slot. Đo lại cùng tải: `/health` 27 ms, 401 trong 24 ms.

## 9. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Nhiều người sau cùng một NAT bị chặn chung | Giới hạn theo IP đủ rộng (20/phút); giới hạn chính theo phiên (10/phút) |
| Backend bộ nhớ không chia sẻ giữa nhiều worker uvicorn | Hiện chạy một worker; nhiều worker thì cắm Redis qua `RateLimitBackend` |

## 10. Quyết định đã chốt

| Câu hỏi | Phương án chốt | Kết quả |
| --- | --- | --- |
| D-16 (rate limit) | Bộ nhớ in-memory trong đợt GĐ3 (01–13/12); Redis mở rộng sau | **Đã chốt** |
| Body 429 `ApiError.details` | Dùng `ValidationDetail(loc=["rate_limit", scope], msg=..., type="rate_limited")` + header `Retry-After` | **Đã chốt** |
| `IR2.4` WebSocket | **Hoãn (`Deferred` trong SRS 2.3.0)** — giữ SSE `sse_v2` | **Đã chốt** |
| Fail-open khi backend lỗi | Có | **Đã chốt** |

## 11. Bằng chứng khi xong

> Điền khi khối hoàn thành: `api/rate_limit.py`, `configs/api_limits.yaml`, `test/api/test_rate_limit.py`, `api/openapi.json`, commit, dòng ma trận NFR3.2 (và IR2.4 ghi rõ giữ SSE, hoãn WebSocket).
