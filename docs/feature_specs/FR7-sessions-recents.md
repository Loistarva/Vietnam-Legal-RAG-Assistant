# Feature spec: phiên hội thoại, lịch sử và làm rõ nhiều lượt

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR7.2, FR7.3, FR7.4, FR7.5 (API phiên), FR3.5, NFR7.1; quyết định D-14, D-05 (số vòng); sửa FR7.1-AC1 *(IR1.8 thanh bên Recents JS UI: Deferred trong SRS 2.3.0)* |
| Khối trên sơ đồ | Session & History Manager (SQLite / mở rộng PostgreSQL); Rate Limiter → Session & History Manager → Heuristic Fast-Path; Active Clarification (Fallback) |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | Ready (bản gọn: giữ SQLite + Multi-turn 2 vòng + API phiên; hoãn custom JS `browser_store/` `IR1.8`) |
| Sprint dự kiến | GĐ3 (01–13/12), đợt 3 (08–10/12/2026) |
| Owner code | Session store, API phiên, nối AskService: Dev 5 (`sessions/` mới, `api/`, `orchestration/`). Contract: Dev 3. Thay đổi tối giản ở `frontend/` (Dev 2): chỉ giữ `session_id` do server cấp và nút "Cuộc trò chuyện mới" |

## 1. Mục tiêu

Hiện mỗi câu hỏi là một lượt độc lập: `AskRequest.session_id` chỉ được ghi vào log (FR7.1, PR #78), không có lưu trữ, không đọc lại được, và FR3.4 chỉ hỏi lại một lần rồi dừng (người dùng trả lời câu hỏi làm rõ thì hệ thống coi là câu hỏi mới, mất ngữ cảnh). Spec này thêm:

1. Lưu từng lượt hỏi đáp của phiên, đã che PII (FR7.2), có thời hạn và xóa được (FR7.4, NFR7.1).
2. API liệt kê, đọc lại, xóa phiên (FR7.5) phục vụ client (và cho UI mở rộng sau).
3. Làm rõ nhiều lượt: câu trả lời của người dùng cho câu hỏi làm rõ được **ghép tích lũy** với câu hỏi trước rồi chạy lại từ router, tối đa 2 vòng (FR3.5, D-05).

Gắn với BRD BO-04 (nhóm `insufficient_facts`: hỏi lại xong phải trả lời được) và độ hoàn thiện của lõi RAG.

## 2. Phạm vi

- **Làm:** session store (interface + bộ nhớ + SQLite bật `PRAGMA foreign_keys = ON`), API `/api/v1/sessions/*`, lưu lượt trong `/ask` và `/ask/stream`, làm rõ nhiều lượt tích lũy 2 vòng, xóa theo hạn (lúc startup + CLI `scripts/purge_expired.py`), giữ `session_id` server cấp tối giản trên Streamlit, contract `week14_v1.0`.
- **Không làm:** thanh bên Recents với custom HTML/JS component `browser_store/` (`IR1.8` hoãn ở SRS 2.3.0 để tránh rủi ro rerun loop và không xâm lấn code Dev 2); luồng nền dọn rác trong lifespan; tài khoản người dùng (D-14 phương án B); đồng bộ nhiều thiết bị; tìm kiếm/đổi tên/xuất phiên; dùng lịch sử làm căn cứ pháp lý (cấm theo FR7.3); CLI và chạy lô (không tạo phiên).

## 3. Quyết định nền (D-14 phương án A, chi tiết hóa theo SRS mục 11)

| Điểm SRS mục 11 yêu cầu feature spec chốt | Chốt trong spec này |
| --- | --- |
| Phiên thuộc về ai | Ai giữ `session_id` (do server sinh) và API key hợp lệ thì đọc được phiên. Trình duyệt giữ danh sách `session_id` của mình (chỉ mã, không nội dung) |
| Mã phiên | Server sinh: `s_` + `secrets.token_urlsafe(24)` (192 bit ngẫu nhiên). Client không tự đặt mã cho phiên được lưu |
| Mã phiên trong URL | Không bao giờ. Mọi endpoint phiên nhận `session_id` trong body JSON (POST) |
| Request gửi `session_id` server chưa sinh, hết hạn hoặc đã xóa | Không lưu lượt đó; phản hồi `session_id = null`; log sự kiện `session/session_unknown`. Request vẫn được trả lời bình thường. UI thấy `session_id = null` thì bỏ mã đó khỏi danh sách và lượt sau không gửi mã (tạo phiên mới) |
| Ý nghĩa của `session_id = null` trong `AskResponse` | Chỉ có một nghĩa: client bỏ mã đang giữ, bất kể `status` (kể cả `ERROR`). Lỗi tạm thời của store không làm phiên mất: phản hồi trả lại đúng `session_id` client đã gửi, hoặc `null` nếu là lượt đầu và phiên chưa được tạo. Phản hồi không có trường này (`ApiError` 401/422/429/500, lỗi SSE) hoặc request bị timeout thì client giữ mã hiện tại |
| Request không gửi `session_id` | API tạo phiên mới (nếu `sessions.enabled`), lưu lượt, trả `session_id` mới |
| Phiên mở lại hiển thị theo kho và cấu hình tại lúc hỏi | Lượt lưu nguyên phần đã hiển thị (mục 3.3) và các phiên bản cấu hình; đọc lại không chạy pipeline, không gọi model |
| UI ghi thời điểm hỏi và `as_of_date` | Có (IR1.8-AC2); kèm ghi chú "Câu trả lời theo kho văn bản tại thời điểm hỏi" |
| Độ dài tiêu đề | Câu hỏi đầu tiên đã che PII, cắt 80 ký tự (cắt theo ký tự Unicode, thêm "…") |
| Số phiên tối đa trong danh sách | Client giữ tối đa 50 mã (mới nhất); server nhận tối đa 50 mã mỗi lần tra |
| Mã trong danh sách client đã hết hạn hoặc bị xóa | Server bỏ qua trong kết quả tra (không báo lỗi, không tiết lộ mã từng tồn tại); client xóa mã không còn trả về |
| Xóa phiên có xóa log mang `session_id` không | Không. Log chỉ ghi bản băm của `session_id` và không có nội dung câu hỏi/câu trả lời (NFR7.2); log tự hết hạn theo NFR7.1 |
| Ai được đọc log; log ghi bản băm hay giá trị gốc | Log ghi `session_hash = "sh_" + HMAC-SHA256(khóa server, session_id)[:16 hex]`, không ghi giá trị gốc. Khóa HMAC lấy từ biến môi trường `LEGAL_RAG_SESSION_HASH_KEY` (bắt buộc khi `sessions.enabled`). Đổi FR7.1-AC1 trong SRS 2.3.0: "mọi sự kiện log của request mang cùng một giá trị nhận diện phiên (bản băm khi Session Manager bật)". PR #78 đang ghi giá trị gốc: spec này thay bằng bản băm |

## 4. Thiết kế

### 4.1. Thành phần

```
sessions/                       (mới, Dev 5)
  store.py        SessionStore (Protocol), SessionRecord, TurnRecord, InMemorySessionStore, SqliteSessionStore
  manager.py      SessionManager: begin_turn(), record_turn(), lookup(), turns(), delete(), purge_expired()
  hashing.py      session_hash(session_id, key)
  config.py       SessionConfig (đọc configs/sessions.yaml)
api/routes/sessions.py          (mới) POST /api/v1/sessions/lookup, /turns, /delete
orchestration/ask_service.py    nhận SessionManager tùy chọn; ghép câu làm rõ tích lũy (mục 4.5)
frontend/streamlit_app.py       chỉnh tối giản: nhận session_id từ phản hồi, thêm nút "Cuộc trò chuyện mới"
```

`SessionStore` (Protocol trong `sessions/store.py`, mô tả ở SRS 5.5 mục mới "Session Manager"):

```python
class SessionStore(Protocol):
    def create(self, session: SessionRecord) -> None: ...
    def get(self, session_id: str, *, now: datetime) -> SessionRecord | None   # None nếu không có/hết hạn/đã xóa
    def append_turn(self, turn: TurnRecord, *, now: datetime) -> None: ...      # cập nhật last_turn_at, turn_count, expires_at
    def list_summaries(self, session_ids: Sequence[str], *, now: datetime) -> list[SessionRecord]: ...
    def list_turns(self, session_id: str, *, now: datetime) -> list[TurnRecord] | None: ...
    def delete(self, session_id: str) -> bool: ...
    def purge_expired(self, *, now: datetime) -> int: ...
```

### 4.2. Lưu trữ (D-16)

- Bản giao trong đợt GĐ3 (01–13/12): `SqliteSessionStore` (thư viện chuẩn `sqlite3`, không thêm dependency), file theo `LEGAL_RAG_SESSION_DB` (mặc định `data/runtime/sessions.sqlite3`; thêm `/data/runtime/` vào `.gitignore` trong cùng PR), bật **`PRAGMA foreign_keys = ON`** trên **mỗi kết nối** (bắt buộc để `ON DELETE CASCADE` có hiệu lực trong SQLite), `PRAGMA journal_mode = WAL`, một kết nối + khóa (`threading.Lock`) hoặc kết nối theo luồng.
- `InMemorySessionStore` cho test.
- PostgreSQL (khối sơ đồ): SQL viết theo cú pháp chung; adapter `PostgresSessionStore` là phần mở rộng khi duyệt thêm dependency `psycopg`.
- Lược đồ (SQL chung):

```sql
CREATE TABLE sessions (
  session_id     TEXT PRIMARY KEY,
  created_at     TEXT NOT NULL,      -- ISO 8601 UTC
  last_turn_at   TEXT NOT NULL,
  expires_at     TEXT NOT NULL,
  title          TEXT NOT NULL,      -- câu hỏi đầu đã che PII, ≤ 80 ký tự
  turn_count     INTEGER NOT NULL,
  store_version  TEXT NOT NULL       -- "session_store_v1"
);
CREATE TABLE turns (
  session_id       TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
  turn_index       INTEGER NOT NULL,           -- 1..n
  query_id         TEXT NOT NULL,
  asked_at         TEXT NOT NULL,
  question_masked  TEXT NOT NULL,              -- câu người dùng gõ ở lượt này, đã che PII
  effective_query_masked TEXT,                 -- câu ghép tích lũy khi là lượt trả lời làm rõ (FR3.5), đã che PII
  clarification_round INTEGER NOT NULL DEFAULT 0,
  clarification_root  INTEGER,                 -- turn_index của câu hỏi gốc trong chuỗi làm rõ
  status           TEXT NOT NULL,
  response_json    TEXT NOT NULL,              -- SessionTurn.display (mục 4.3), JSON
  versions_json    TEXT NOT NULL,              -- prompt_version, corpus_version, retrieval_config_version, threshold_config_version, model
  PRIMARY KEY (session_id, turn_index)
);
CREATE INDEX idx_sessions_expires_at ON sessions(expires_at);
```

### 4.3. Nội dung một lượt (FR7.2 + FR7.5)

`TurnRecord.display` là bản đã hiển thị cho người dùng, lấy từ `AskResponse` **sau Gate**, gồm: `status`, `route`, `answer`, `clarification`, `abstention_message`, `error.message`, `error_code`, `citations`, `evidence`, `as_of_date`, `as_of_date_source`, `grounding_status`, `disclaimer`. Không lưu `retrieval_trace`, prompt, bản nháp trước Gate, `timings`.

Che PII trước khi lưu: `monitoring/pii_masker.py::PIIMasker.mask_text` áp cho **văn bản người dùng nhập và đầu ra sinh/thông báo**: câu hỏi, câu ghép, `answer`, `clarification`, `abstention_message`, `error.message`. **Không** chạy `PIIMasker` lên `evidence.content` (nguyên văn điều luật công khai từ corpus, không chứa PII người dùng; tránh che nhầm số hiệu/số tiền/mẫu biểu trong điều luật). Trường ID, mã, ngày không che.

`versions_json` (FR7.2 "phiên bản cấu hình"): đọc từ `AskOutcome.versions` (mới — được điền từ `RAGRunResult.record` khi chạy pipeline, **hoặc từ `cached.versions` khi Answer Cache hit** ở spec FR2.9); nhánh không chạy RAG (xã giao, ngoài phạm vi) ghi `null` cho các trường không có.

### 4.4. Luồng `/api/v1/ask` và `/api/v1/ask/stream`

```
validated AskRequest
  → session = manager.begin_turn(request.session_id)
        None nếu sessions tắt
        "unknown" nếu request có session_id mà store không có/hết hạn  → không lưu, response.session_id = null
        SessionRecord (có sẵn) hoặc phiên mới (chưa ghi tới khi lượt xong)
  → AskService.run(request, session_context=…)        # mục 4.5 cho làm rõ
  → response = outcome.response.model_copy(update={"session_id": <id hoặc None>})
  → manager.record_turn(session, request, outcome)    # tạo phiên nếu mới, append_turn
        lỗi store (đọc ở begin_turn hoặc ghi) → log session/store_failed, response.session_id = request.session_id
            (null nếu lượt đầu), KHÔNG đổi phần còn lại của phản hồi
  → trả response
```

- Lượt được lưu cho mọi `status` (SUCCESS, ABSTAIN, NEEDS_CLARIFICATION, ERROR) có `AskResponse`. Lỗi chặn trước pipeline (401, 422, 429) không tạo phiên, không lưu lượt.
- SSE: lưu lượt khi đã có `final`/`error`; client ngắt giữa chừng (`client_disconnected`) thì không lưu (người dùng chưa thấy câu trả lời).
- Log: stage `session` (EventStage mới): `session_created`, `turn_recorded`, `session_unknown`, `store_failed`; metadata `session_hash`, `turn_index`, `clarification_round`. `StageEmitter.context` (PR #78) mang `session_hash` thay cho `session_id`.

### 4.5. Làm rõ nhiều lượt (FR3.5, FR7.3)

Trạng thái chờ làm rõ = lượt cuối của phiên có `status = NEEDS_CLARIFICATION`.

```
Lượt mới trong phiên có trạng thái chờ làm rõ, round_hiện_tại = clarification_round của lượt cuối (≥ 1):
  1. Router chạy trên câu mới đứng riêng.
     Nếu action = GENERAL_CHAT (cảm ơn, chào…) hoặc POLICY_ABSTENTION (ngoài phạm vi):
        xử lý như câu độc lập, KẾT THÚC chuỗi làm rõ (lượt này clarification_round = 0).
  2. Ngược lại **ghép tích lũy**:
        base_query = prev_turn.effective_query_masked hoặc prev_turn.question_masked (giữ đủ cả câu gốc lẫn thông tin bổ sung ở các vòng trước, tránh mất dữ kiện ở vòng 2)
        effective_query = f"{base_query}\nThông tin bổ sung: {reply}"
        nếu len(effective_query) > max_query_chars (2.000, FR1.7):
            không ghép; xử lý câu mới như câu độc lập; trace clarification.compose_skipped = "too_long";
            lượt này vẫn thuộc chuỗi làm rõ: bước 5 vẫn tính round từ lượt đang chờ và giữ clarification_root
            (không thì người dùng gửi câu trả lời dài sẽ bị hỏi lại vô hạn)
  3. as_of_date, theo thứ tự (cùng thứ tự `query_text → user_input` của FR2.1 và `resolve_interactive_as_of_date`: ngày viết trong hội thoại trước, ngày chọn trên UI sau; trong hội thoại, ngày mới nhất thắng):
       a. extract_question_as_of_date(reply) — câu trả lời đứng riêng (query_text);
       b. as_of_date của lượt liền trước nếu nguồn = query_text (ngày đã resolve gần nhất);
       c. request.as_of_date nếu có, qua normalize_as_of_date (user_input);
       d. as_of_date của lượt liền trước nếu nguồn = user_input;
       e. ngày hệ thống (system_today).
     Không trích lại ngày từ base_query: lượt gốc đã trích ngày của câu gốc theo FR2.1 và ngày đó đi tiếp qua bước b;
     trích lại sẽ đưa ngày của câu gốc đè lên ngày người dùng đã đính chính ở vòng sau.
     Ví dụ: lượt 1 hỏi "... năm 2010 ..." khi UI đang chọn hôm nay thì dùng 2010; câu trả lời làm rõ ở lượt 2 vẫn dùng 2010 dù UI gửi lại ngày hôm nay.
     Lượt 1 "Năm 2011 …", lượt 2 bổ sung "Năm 2012 chúng tôi đăng ký kết hôn" (2012), lượt 3 "Có đăng ký kết hôn tại UBND" không nêu ngày: lượt 3 vẫn dùng 2012.
     Lý do tách (a) khỏi câu ghép: mẫu năm `^\s*năm\s+YYYY` trong `retrieval/temporal.py::_YEAR_CONTEXTS`
     chỉ khớp ở đầu chuỗi, nên "Năm 2012 chúng tôi đăng ký kết hôn" nằm ở dòng 2 của câu ghép sẽ không được đọc
     (đã kiểm 30/11). Không sửa mẫu của FR2.1 trong spec này.
  4. Chạy AskService từ router trên effective_query (FR3.5 "chạy lại từ SuperRouter").
  5. Nếu kết quả lại là NEEDS_CLARIFICATION:
        round mới = round_hiện_tại + 1
        nếu round mới > max_clarification_rounds (2):
            ở lớp AskService, đổi AskResponse thành ABSTAIN, error_code = CLARIFICATION_LIMIT,
            abstention_reason = "CLARIFICATION_ROUNDS_EXCEEDED" (mã chi tiết, bảng 5.3.5),
            grounding_status = NOT_RUN, abstention_message = CLARIFICATION_LIMIT_MESSAGE, disclaimer giữ nguyên
            (RAGOutputRecord của lượt pipeline giữ nguyên NEEDS_CLARIFICATION / model / llm_calls >= 1 để không phá invariant contract).
        ngược lại: lưu lượt với clarification_round = round mới.
     Nếu kết quả là trạng thái khác: chuỗi kết thúc.
```

- Lượt NEEDS_CLARIFICATION đầu tiên (không nằm trong chuỗi) có `clarification_round = 1`, `clarification_root = turn_index` của chính nó.
- `CLARIFICATION_LIMIT_MESSAGE` (tiếng Việt, cố định trong `orchestration/response_builder.py`): "Sau hai lần hỏi lại, hệ thống vẫn chưa đủ dữ kiện để trả lời câu hỏi này. Vui lòng đặt lại câu hỏi đầy đủ, nêu rõ các tình tiết như thời điểm, có đăng ký kết hôn hay không và tài sản liên quan."
- **FR7.3**: chỉ câu hỏi gốc (văn bản người dùng gõ) được ghép. Câu trả lời, evidence, trích dẫn của lượt trước **không bao giờ** vào prompt hay vào truy xuất. Evidence chỉ đến từ retrieval của lượt hiện tại.
- Phiên không bật (`sessions.enabled = false`) hoặc request không có phiên hợp lệ: không có làm rõ nhiều lượt; hành vi như FR3.4 hiện nay.

### 4.6. API phiên (`api/routes/sessions.py`, cần API key như `/ask`)

| Endpoint | Body | Trả về | Lỗi |
| --- | --- | --- | --- |
| `POST /api/v1/sessions/lookup` | `SessionLookupRequest{session_ids: list[str] (1–50, không trùng)}` | `200 {sessions: [SessionSummary]}`: chỉ phiên còn hạn, sắp `last_turn_at` giảm dần; `SessionSummary{session_id, title, created_at, last_turn_at, turn_count}` | 422 `INVALID_REQUEST` (danh sách rỗng, > 50, mã sai mẫu) |
| `POST /api/v1/sessions/turns` | `SessionTurnsRequest{session_id}` | `200 SessionTurnsResponse{session_id, title, turns: [SessionTurn{turn_index, query_id, asked_at, question, display, clarification_round, versions}]}`; `versions: SessionTurnVersions{prompt_version, corpus_version, retrieval_config_version, threshold_config_version, model}` (đều `str | None`, `extra="forbid"`), đọc từ cột `versions_json` | 404 `SESSION_NOT_FOUND` (không có, hết hạn, đã xóa — cùng một phản hồi) |
| `POST /api/v1/sessions/delete` | `SessionDeleteRequest{session_id}` | `204` (kể cả khi mã không tồn tại, để không lộ sự tồn tại) | 422 nếu mã sai mẫu |

- Đọc lại không chạy pipeline, không gọi Model Gateway (FR7.5; test đếm lời gọi = 0).
- Mẫu mã hợp lệ: `^s_[A-Za-z0-9_-]{32}$`.
- `api/openapi.json` sinh lại (`python -m api.export_openapi`), test snapshot cập nhật.

### 4.7. Hạn lưu (NFR7.1, FR7.4)

- Phiên: `expires_at = last_turn_at + session_ttl_days` (mặc định 30 ngày). Hết hạn → không trả về ở mọi endpoint; `purge_expired` xóa cứng.
- `purge_expired` chạy một lần khi API khởi động (trong lifespan của `api/main.py`, không tạo luồng nền định kỳ) và bằng lệnh `python scripts/purge_expired.py` (cũng xóa file log quá `log_retention_days`: chỉ đúng file `LEGAL_RAG_EVENT_LOG` và các bản xoay vòng cùng thư mục tên `<stem>.<YYYY-MM-DD>[.N]<đuôi>`, ví dụ `api_events.2026-12-01.jsonl`; không xóa file JSONL khác; `LEGAL_RAG_EVENT_LOG` là thư mục thì không xóa gì).
- Xóa phiên (FR7.4): xóa cứng ngay (`PRAGMA foreign_keys = ON` bảo đảm `ON DELETE CASCADE` xóa sạch các dòng `turns`).

### 4.8. Thay đổi tối giản ở Streamlit UI (`frontend/` — `IR1.8` Recents JS UI: Deferred)

- Bỏ custom component HTML/JS `browser_store/` và thanh bên Recents (hoãn `IR1.8` ở SRS 2.3.0 để không xâm lấn code Dev 2 và tránh lỗi rerun loop của Streamlit).
- Chỉnh tối giản ở `frontend/streamlit_app.py`:
  - Bỏ việc UI tự sinh `session_id` (`_new_id("session")`): lượt đầu không gửi `session_id`; lưu `session_id` nhận từ `AskResponse` vào `st.session_state["session_id"]` và gửi lại ở các lượt sau (hỗ trợ làm rõ nhiều lượt `FR3.5`).
  - Nút "Cuộc trò chuyện mới": xóa `st.session_state["session_id"]` và lịch sử hiển thị hiện tại; lượt sau không gửi `session_id`.
  - Phản hồi có `"session_id": null` (bất kể `status`) hoặc lỗi `SESSION_NOT_FOUND`: xóa mã đang giữ. Phản hồi không có trường `session_id` (`ApiError`, ví dụ 429) hoặc timeout: giữ mã để lần gửi lại vẫn nối tiếp phiên. Xóa mã ở UI chỉ đổi request tiếp theo, không xóa phiên trên server.
  - Không bao giờ đặt `session_id` vào URL (`st.query_params`) và giữ nguyên `IR1.6-AC1`.

## 5. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `enabled` | `true` cho API (`LEGAL_RAG_SESSIONS_ENABLED=off` để tắt khi cần); không áp dụng cho CLI/lô | `configs/sessions.yaml` | |
| `backend` | `sqlite` (`memory` trong test) | như trên | D-16 |
| `session_ttl_days` | 30 | như trên | NFR7.1; đủ cho demo, ngắn để giảm dữ liệu giữ lại |
| `log_retention_days` | 30 | như trên | NFR7.1, cùng hạn với phiên |
| `max_clarification_rounds` | 2 | như trên | D-05 |
| `title_max_chars` | 80 | như trên | |
| `max_lookup_ids` | 50 | như trên | |
| `LEGAL_RAG_SESSION_DB` | `data/runtime/sessions.sqlite3` | biến môi trường | |
| `LEGAL_RAG_SESSION_HASH_KEY` | Bắt buộc (≥ 32 ký tự) khi `enabled=true` ở chế độ `live`; ở chế độ `LEGAL_RAG_PIPELINE_MODE=mock` nếu chưa đặt thì tự sinh khóa tạm trong tiến trình để không làm vỡ toàn bộ bộ test `test/api/*` hiện có | biến môi trường | Băm `session_id` trong log (NFR3.3 vẫn đạt vì không có khóa cứng) |

## 6. Contract (`week14_v1.0`)

- `AskResponse.session_id: str | None = None`.
- `ErrorCode` thêm `CLARIFICATION_LIMIT` (ABSTAIN, HTTP 200) và `SESSION_NOT_FOUND` (HTTP 404, chỉ endpoint phiên).
- `_ABSTAIN_ERROR_CODES` thêm `"CLARIFICATION_LIMIT"`; validator `AskResponse`: `status = ABSTAIN` với `error_code = CLARIFICATION_LIMIT` phải có `grounding_status = NOT_RUN` và `abstention_message` khác rỗng.
- `EventStage` thêm `"session"`.
- Model mới: `SessionLookupRequest`, `SessionSummary`, `SessionLookupResponse`, `SessionTurnsRequest`, `SessionTurn`, `SessionTurnsResponse`, `SessionDeleteRequest` (đều `StrictBaseModel`, `extra="forbid"`).
- Không sửa `RAGOutputRecord.AbstentionSource` (giữ nguyên invariant của bản ghi pipeline).
- SRS 5.3.4 thêm hai dòng; SRS 5.5 thêm interface Session Manager; SRS 2.3.0 chuyển `FR7.5` và `D-14` sang `Approved`.

## 7. Tiêu chí chấp nhận

- **FR7.2-AC1** Given phiên bật, request không có `session_id`, When `/ask` trả SUCCESS, Then phản hồi có `session_id` khớp `^s_[A-Za-z0-9_-]{32}$`, store có 1 phiên với 1 lượt chứa câu hỏi đã che PII, `as_of_date`, `route`, `status`, `citations`, `versions_json` có `prompt_version`, `corpus_version`, `retrieval_config_version`, `threshold_config_version`, `model`, và `asked_at`.
- **FR7.2-AC2** Given câu hỏi chứa email, số điện thoại, CMND/CCCD, Then mọi cột văn bản trong store chứa nhãn che (`[REDACTED_EMAIL]`, …) và không chứa giá trị gốc (quét toàn bộ file SQLite).
- **FR7.2-AC3** Given request gửi tiếp `session_id` đó, Then lượt 2 có `turn_index = 2`, `turn_count = 2`, `last_turn_at` tăng, `expires_at` dời theo.
- **FR7.2-AC4** Given request gửi `session_id` server chưa sinh (ví dụ `session_abc`), Then câu hỏi vẫn được trả lời, `response.session_id = null`, store không có bản ghi mới, log có `session/session_unknown`.
- **FR7.2-AC5** Given store ném lỗi khi đọc hoặc ghi, Then phản hồi giống hệt trường hợp store hoạt động trừ `session_id`: bằng `session_id` của request nếu client đã gửi, `null` nếu là lượt đầu (phiên chưa tạo); log có `session/store_failed` (tương tự FR9.10). (Sửa 05/12/2026: trước đây luôn trả `null`, trùng nghĩa với FR7.2-AC4 nên UI có thể bỏ nhầm một phiên còn hiệu lực.)
- **FR7.2-AC6** Given 401, 422 hoặc 429, Then không tạo phiên, không lưu lượt.
- **FR7.3-AC1** Given lượt trước SUCCESS có answer và evidence, When hỏi lượt sau trong cùng phiên, Then prompt và truy vấn retrieval của lượt sau không chứa nội dung answer, evidence hay citation của lượt trước (kiểm bằng generator và source giả ghi lại đầu vào).
- **FR3.5-AC1** Given lượt 1 trả NEEDS_CLARIFICATION (`clarification_round = 1`), When người dùng gửi "Năm 2012 chúng tôi đăng ký kết hôn" trong cùng phiên, Then router và retrieval nhận `"<câu gốc>\nThông tin bổ sung: Năm 2012 chúng tôi đăng ký kết hôn"`, `as_of_date = 2012-12-31` với nguồn `query_text` (trích từ câu trả lời đứng riêng, mục 4.5 bước 3a), và lượt 2 được lưu với `effective_query_masked`.
- **FR3.5-AC2** Given lượt 1 trả NEEDS_CLARIFICATION (`clarification_round = 1`), lượt 2 người dùng bổ sung "Kết hôn năm 2012" và lại nhận NEEDS_CLARIFICATION (`clarification_round = 2`), When lượt 3 người dùng bổ sung "Có đăng ký kết hôn tại UBND", Then câu ghép gửi vào router chứa **cả** câu gốc, "Kết hôn năm 2012" và "Có đăng ký kết hôn tại UBND" (ghép tích lũy, không mất dữ kiện vòng 1); nếu lượt 3 vẫn là NEEDS_CLARIFICATION thì phản hồi đổi thành `status = ABSTAIN`, `error_code = CLARIFICATION_LIMIT`, `grounding_status = NOT_RUN`, `abstention_message = CLARIFICATION_LIMIT_MESSAGE`, có disclaimer; số câu làm rõ người dùng nhận được trong chuỗi = 2.
- **FR3.5-AC3** Given đang chờ làm rõ, When người dùng gửi "Cảm ơn bạn", Then trả lời xã giao (FR1.2), chuỗi kết thúc, lượt sau là câu độc lập.
- **FR3.5-AC4** Given câu ghép dài hơn 2.000 ký tự, Then không ghép, câu mới xử lý độc lập, trace `clarification.compose_skipped = "too_long"`; nếu kết quả lại là NEEDS_CLARIFICATION thì `clarification_round` = vòng đang chờ + 1 và vượt `max_clarification_rounds` vẫn ra `CLARIFICATION_LIMIT`.
- **FR3.5-AC5** Given đang chờ làm rõ và lượt gốc có `as_of_date_source = user_input` `2015-06-01`, When câu trả lời không nêu ngày và request không gửi `as_of_date`, Then lượt mới dùng `2015-06-01` với nguồn `user_input`.
- **FR3.5-AC6** Given lượt 1 "... năm 2010 ..." trả NEEDS_CLARIFICATION và request ở cả hai lượt gửi `as_of_date` = ngày hôm nay, When câu trả lời làm rõ không nêu ngày, Then lượt 2 dùng `2010-12-31` với nguồn `query_text` (mục 4.5 bước 3b đứng trước 3c).
- **FR3.5-AC7** Given lượt 1 "Năm 2011 …" trả NEEDS_CLARIFICATION, lượt 2 bổ sung "Năm 2012 chúng tôi đăng ký kết hôn" và lại trả NEEDS_CLARIFICATION, When lượt 3 bổ sung "Có đăng ký kết hôn tại UBND" (không nêu ngày, request không gửi `as_of_date`), Then lượt 3 dùng `2012-12-31` với nguồn `query_text`, không quay về `2011-12-31`. Given đang chờ làm rõ và request gửi `as_of_date = 2016-01-01` từ UI, When câu trả lời nêu "năm 2012", Then lượt mới dùng `2012-12-31` với nguồn `query_text` (mục 4.5 bước 3a đứng trước 3c).
- **FR7.4-AC1** Given `POST /sessions/delete` với một mã đang có trên `SqliteSessionStore`, Then 204; sau đó `lookup` không trả mã đó, `turns` trả 404 `SESSION_NOT_FOUND`, truy vấn trực tiếp bảng `turns` trong SQLite trả 0 dòng cho phiên đó (`PRAGMA foreign_keys = ON` + `ON DELETE CASCADE`).
- **FR7.4-AC2** Given mã không tồn tại, Then `delete` vẫn 204.
- **FR7.5-AC1** Given 3 mã (1 còn hạn, 1 hết hạn, 1 chưa từng có), When `lookup`, Then trả đúng 1 `SessionSummary`; thứ tự theo `last_turn_at` giảm dần khi có nhiều phiên.
- **FR7.5-AC2** Given `turns` của một phiên 3 lượt (SUCCESS, NEEDS_CLARIFICATION, ABSTAIN) kể cả lượt hit Answer Cache, Then trả 3 lượt theo `turn_index`, mỗi `display` chứa đúng các trường IR1.3 theo `status`, evidence nguyên văn, `as_of_date`, `as_of_date_source`, `disclaimer`; mỗi lượt có `versions` đủ năm khóa `SessionTurnVersions` với giá trị bằng cột `versions_json` đã lưu (lượt hit Answer Cache mang phiên bản của lượt gốc); `api/openapi.json` có `SessionTurnVersions` và `SessionTurn.versions` là bắt buộc; số lời gọi pipeline và Model Gateway = 0.
- **FR7.5-AC3** Mọi endpoint phiên trả 401 `AUTH_REQUIRED` khi thiếu/sai API key; không endpoint nào nhận `session_id` trong path hoặc query string (kiểm `api/openapi.json`).
- **NFR7.1-AC1** Given phiên có `last_turn_at` cách hiện tại > `session_ttl_days` (đồng hồ giả), Then mọi endpoint coi như không tồn tại và `purge_expired` xóa cứng phiên và lượt; Given file log cũ hơn `log_retention_days`, Then `scripts/purge_expired.py` xóa file đó và không đụng file mới hơn; Given file JSONL quá hạn khác tên (ví dụ `benchmark.jsonl`, `<stem>_backup.jsonl`) cùng thư mục, Then file đó được giữ nguyên.
- **FR7.1-AC3** Given phiên bật, Then mọi sự kiện log của một request mang cùng `session_hash`, không sự kiện nào chứa `session_id` gốc (quét JSONL).
- **FR7.2-AC7** (AppTest với API giả) Lượt đầu trên Streamlit không gửi `session_id`, lưu mã từ phản hồi cho lượt tiếp theo; bấm "Cuộc trò chuyện mới" thì lượt sau không gửi `session_id`; mã nguồn UI không đặt `session_id` vào `st.query_params` và không import module backend (`IR1.6-AC1`).

## 8. Cách đo

| Chỉ số | Tập dữ liệu | Cách tính | Ngưỡng đạt |
| --- | --- | --- | --- |
| BO-04 nhóm `insufficient_facts` sau hỏi lại | 6 câu `insufficient_facts` của tập câu âm v2, mỗi câu kèm 1 câu trả lời làm rõ viết tay (fixture mới `evaluation/negative_set/clarification_replies_v1.jsonl`, người duyệt nhãn) | chạy live hai lượt trong một phiên; đếm câu lượt 2 có `status = SUCCESS` và Gate PASS | ghi lại (chưa có ngưỡng BRD; đề xuất ≥ 4/6) |
| Latency thêm của Session Manager | 30 câu Dev30 qua API live | p95(thời gian `/ask` có phiên) − p95(không phiên) | < 50 ms |
| Đọc lại phiên | 50 phiên giả, 10 lượt mỗi phiên | p95 `turns` | < 200 ms |

## 9. Ảnh hưởng tới phần đã có

- FR7.1 (PR #78): `session_id` gốc trong log đổi thành `session_hash` khi phiên bật; test `test/api/test_logging_integration.py::test_session_id_on_every_logged_event_and_request_id_echoed` và `test/orchestration/test_ask_service.py` FR7.1 cập nhật theo AC FR7.1-AC3. Khi phiên tắt, giữ hành vi PR #78.
- FR3.4, FR3.6: lượt đầu không đổi; chỉ thêm hành vi khi có phiên.
- IR1.1–IR1.6: UI đổi cách giữ `session_id`; test Streamlit cập nhật.
- `api/openapi.json`: thêm 3 endpoint, `AskResponse.session_id`.
- NFR3.4, NFR7.2: thêm nơi lưu dữ liệu người dùng → cập nhật `docs/privacy/logging_policy.md` (dữ liệu phiên, hạn lưu, cách xóa).
- NFR7.3: dữ liệu phiên là dữ liệu cá nhân → cần người duyệt pháp lý trước khi mở cho người dùng thật (ghi trong báo cáo, không chặn demo).

## 10. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Người dùng gửi câu hỏi mới không liên quan khi đang chờ làm rõ, bị ghép nhầm | Bước 1 mục 4.5 (xã giao/ngoài phạm vi ngắt chuỗi); giới hạn 2 vòng; UI hiện rõ "Đang trả lời câu hỏi làm rõ" và nút "Cuộc trò chuyện mới". Không giải quyết hết: ghi trong báo cáo |
| Ghép từ câu đã che PII làm mất dữ kiện (ví dụ số điện thoại không quan trọng về pháp lý) | Chấp nhận; dữ kiện pháp lý (ngày, đăng ký kết hôn, tài sản) không bị che |
| SQLite khóa khi nhiều luồng ghi | WAL + một khóa ghi + `PRAGMA foreign_keys = ON`; số luồng API mặc định 1 (`LEGAL_RAG_MAX_CONCURRENCY`) |
| Reload trình duyệt mất `session_id` hiện tại trên Streamlit | Chấp nhận cho bản tối giản (đã hoãn `IR1.8` Recents JS); API `/sessions/*` vẫn lưu và đọc lại đầy đủ theo TTL |
| Lộ `session_id` qua log | Log chỉ có HMAC; khóa ngoài repo (`live`), khóa tạm chỉ cho `mock` |

## 11. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| D-14 | Phương án A như mục 3; hoãn `IR1.8` Recents JS UI ở SRS 2.3.0 | **Đã chốt** |
| D-16 (phiên) | SQLite (`PRAGMA foreign_keys = ON`, WAL) trong đợt GĐ3 (01–13/12); PostgreSQL mở rộng sau | **Đã chốt** |
| Băm `session_id` trong log, đổi FR7.1-AC1 | Có (HMAC; tự sinh khóa tạm ở chế độ `mock`) | **Đã chốt** |
| `SESSION_NOT_FOUND` HTTP 404 và `CLARIFICATION_LIMIT` | Thêm vào `ErrorCode` `week14_v1.0` | **Đã chốt** |
| Hạn lưu | 30 ngày cho phiên và log (dọn lúc startup + CLI) | **Đã chốt** |

## 12. Bằng chứng khi xong

> Điền khi khối hoàn thành: `test/sessions/test_store.py`, `test/sessions/test_manager.py`, `test/api/test_sessions_api.py`, `test/orchestration/test_multi_turn_clarification.py`, `test/frontend/test_session_state.py`, báo cáo đo mục 8, commit, dòng ma trận FR7.2–FR7.5, FR3.5, NFR7.1 (và IR1.8 ghi `Deferred`).
