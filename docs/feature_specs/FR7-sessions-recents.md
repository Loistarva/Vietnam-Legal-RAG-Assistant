# Feature spec: phiên hội thoại, lịch sử, "Gần đây" và làm rõ nhiều lượt

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR7.2, FR7.3, FR7.4, FR7.5, FR3.5, IR1.8, NFR7.1; quyết định D-14, D-05 (số vòng); sửa FR7.1-AC1 |
| Khối trên sơ đồ | Session & History Manager (PostgreSQL); Rate Limiter → Session & History Manager → Heuristic Fast-Path; Active Clarification (Fallback); Chatbot Interface |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | Draft |
| Sprint dự kiến | Sprint 14, đợt 2 (04–08/12/2026) |
| Owner code | Session store, API phiên, nối AskService: Dev 5 (`sessions/` mới, `api/`, `orchestration/`). Contract: Dev 3. UI: Dev 2 (`frontend/`). Đợt gấp: Dev 5 hiện thực, mời owner review |

## 1. Mục tiêu

Hiện mỗi câu hỏi là một lượt độc lập: `AskRequest.session_id` chỉ được ghi vào log (FR7.1, PR #78), không có lưu trữ, không đọc lại được, và FR3.4 chỉ hỏi lại một lần rồi dừng (người dùng trả lời câu hỏi làm rõ thì hệ thống coi là câu hỏi mới, mất ngữ cảnh). Spec này thêm:

1. Lưu từng lượt hỏi đáp của phiên, đã che PII (FR7.2), có thời hạn và xóa được (FR7.4, NFR7.1).
2. API liệt kê, đọc lại, xóa phiên (FR7.5) và thanh bên "Gần đây" trên UI (IR1.8).
3. Làm rõ nhiều lượt: câu trả lời của người dùng cho câu hỏi làm rõ được ghép với câu hỏi gốc rồi chạy lại từ router, tối đa 2 vòng (FR3.5, D-05).

Gắn với BRD BO-04 (nhóm `insufficient_facts`: hỏi lại xong phải trả lời được) và trải nghiệm demo.

## 2. Phạm vi

- **Làm:** session store (interface + bộ nhớ + SQLite), API `/api/v1/sessions/*`, lưu lượt trong `/ask` và `/ask/stream` (và WebSocket, spec NFR3.2-IR2.4), làm rõ nhiều lượt, xóa theo hạn, thanh bên Streamlit, contract `week14_v1.0`.
- **Không làm:** tài khoản người dùng (D-14 phương án B), đồng bộ nhiều thiết bị, tìm kiếm trong lịch sử, đổi tên phiên, xuất phiên, dùng lịch sử làm căn cứ pháp lý (cấm theo FR7.3), CLI và chạy lô (không tạo phiên).

## 3. Quyết định nền (D-14 phương án A, chi tiết hóa theo SRS mục 11)

| Điểm SRS mục 11 yêu cầu feature spec chốt | Chốt trong spec này |
| --- | --- |
| Phiên thuộc về ai | Ai giữ `session_id` (do server sinh) và API key hợp lệ thì đọc được phiên. Trình duyệt giữ danh sách `session_id` của mình (chỉ mã, không nội dung) |
| Mã phiên | Server sinh: `s_` + `secrets.token_urlsafe(24)` (192 bit ngẫu nhiên). Client không tự đặt mã cho phiên được lưu |
| Mã phiên trong URL | Không bao giờ. Mọi endpoint phiên nhận `session_id` trong body JSON (POST) |
| Request gửi `session_id` server chưa sinh, hết hạn hoặc đã xóa | Không lưu lượt đó; phản hồi `session_id = null`; log sự kiện `session/session_unknown`. Request vẫn được trả lời bình thường. UI thấy `session_id = null` thì bỏ mã đó khỏi danh sách và lượt sau không gửi mã (tạo phiên mới) |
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
orchestration/ask_service.py    nhận SessionManager tùy chọn; ghép câu làm rõ (mục 4.5)
frontend/components/recents.py  (mới) thanh bên "Gần đây"
frontend/components/browser_store/  (mới) custom component đọc/ghi localStorage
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

- Bản giao trong Sprint 14: `SqliteSessionStore` (thư viện chuẩn `sqlite3`, không thêm dependency), file theo `LEGAL_RAG_SESSION_DB` (mặc định `data/runtime/sessions.sqlite3`; thêm `/data/runtime/` vào `.gitignore` trong cùng PR, hiện chưa có), `journal_mode=WAL`, một kết nối mỗi luồng hoặc một kết nối + khóa (`threading.Lock`), vì API chạy pipeline trong thread pool (`api/routes/ask.py`, `LEGAL_RAG_MAX_CONCURRENCY`).
- `InMemorySessionStore` cho test.
- PostgreSQL (khối sơ đồ): SQL viết theo cú pháp chung (không dùng hàm riêng của SQLite); adapter `PostgresSessionStore` là phần mở rộng, chỉ làm khi TL duyệt thêm dependency `psycopg` và service `postgres` trong `docker-compose.yml`. Ghi chênh lệch này trong SRS 2.3 (khối Session nằm ngoài phần sơ đồ bắt buộc).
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
  effective_query_masked TEXT,                 -- câu đã ghép khi là lượt trả lời làm rõ (FR3.5), đã che PII
  clarification_round INTEGER NOT NULL DEFAULT 0,
  clarification_root  INTEGER,                 -- turn_index của câu hỏi gốc trong chuỗi làm rõ
  status           TEXT NOT NULL,
  response_json    TEXT NOT NULL,              -- SessionTurn.display (mục 4.3), JSON
  versions_json    TEXT NOT NULL,              -- prompt_version, corpus_version, retrieval_config_version, threshold_config_version, model
  PRIMARY KEY (session_id, turn_index)
);
CREATE INDEX turns_expires ON sessions(expires_at);
```

### 4.3. Nội dung một lượt (FR7.2 + FR7.5)

`TurnRecord.display` là bản đã hiển thị cho người dùng, lấy từ `AskResponse` **sau Gate**, gồm: `status`, `route`, `answer`, `clarification`, `abstention_message`, `error.message`, `error_code`, `citations`, `evidence`, `as_of_date`, `as_of_date_source`, `grounding_status`, `disclaimer`. Không lưu `retrieval_trace`, prompt, bản nháp trước Gate, `timings`.

Che PII trước khi lưu: `monitoring/pii_masker.py::PIIMasker.mask_text` áp cho câu hỏi, câu ghép, `answer`, `clarification`, `abstention_message`, `error.message`, và `content` của evidence (FR7.5 "tất cả đã che PII"). Trường ID, mã, ngày không che. Che nhầm số trong văn bản luật được ghi vào chính sách log (NFR3.4-AC2, `docs/privacy/logging_policy.md`).

`versions_json` (FR7.2 "phiên bản cấu hình"): lấy từ `RAGRunResult.record` (`prompt_version`, `corpus_version`, `retrieval_config_version`, `threshold_config_version`, `model`); nhánh không chạy RAG ghi `null` cho các trường không có.

### 4.4. Luồng `/api/v1/ask` (và `/ask/stream`, WebSocket)

```
validated AskRequest
  → session = manager.begin_turn(request.session_id)
        None nếu sessions tắt
        "unknown" nếu request có session_id mà store không có/hết hạn  → không lưu, response.session_id = null
        SessionRecord (có sẵn) hoặc phiên mới (chưa ghi tới khi lượt xong)
  → AskService.run(request, session_context=…)        # mục 4.5 cho làm rõ
  → response = outcome.response.model_copy(update={"session_id": <id hoặc None>})
  → manager.record_turn(session, request, outcome)    # tạo phiên nếu mới, append_turn
        lỗi store → log session/store_failed, response.session_id = null, KHÔNG đổi phần còn lại của phản hồi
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
  2. Ngược lại ghép:  effective_query = f"{root_question}\nThông tin bổ sung: {reply}"
        root_question = question_masked của lượt gốc (clarification_root); câu đã che PII là chấp nhận được
        nếu len(effective_query) > max_query_chars (2.000, FR1.7):
            không ghép; xử lý câu mới như câu độc lập; trace clarification.compose_skipped = "too_long"
  3. as_of_date, theo thứ tự:
       a. request.as_of_date nếu có (user_input);
       b. extract_question_as_of_date(reply) — câu trả lời đứng riêng (query_text);
       c. extract_question_as_of_date(root_question) (query_text);
       d. as_of_date và nguồn của lượt gốc nếu nguồn ∈ {query_text, user_input};
       e. ngày hệ thống (system_today).
     Lý do tách (b) khỏi câu ghép: mẫu năm `^\s*năm\s+YYYY` trong `retrieval/temporal.py::_YEAR_CONTEXTS`
     chỉ khớp ở đầu chuỗi, nên "Năm 2012 chúng tôi đăng ký kết hôn" nằm ở dòng 2 của câu ghép sẽ không được đọc
     (đã kiểm 30/11). Không sửa mẫu của FR2.1 trong spec này.
  4. Chạy AskService từ router trên effective_query (FR3.5 "chạy lại từ SuperRouter").
  5. Nếu kết quả lại là NEEDS_CLARIFICATION:
        round mới = round_hiện_tại + 1
        nếu round mới > max_clarification_rounds (2):
            đổi phản hồi thành ABSTAIN, error_code = CLARIFICATION_LIMIT,
            abstention_reason = "CLARIFICATION_ROUNDS_EXCEEDED" (mã chi tiết, bảng 5.3.5), abstention_source = "session",
            grounding_status = NOT_RUN, abstention_message = CLARIFICATION_LIMIT_MESSAGE, disclaimer giữ nguyên.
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
| `POST /api/v1/sessions/turns` | `SessionTurnsRequest{session_id}` | `200 SessionTurnsResponse{session_id, title, turns: [SessionTurn{turn_index, query_id, asked_at, question, display, clarification_round}]}` | 404 `SESSION_NOT_FOUND` (không có, hết hạn, đã xóa — cùng một phản hồi) |
| `POST /api/v1/sessions/delete` | `SessionDeleteRequest{session_id}` | `204` (kể cả khi mã không tồn tại, để không lộ sự tồn tại) | 422 nếu mã sai mẫu |

- Đọc lại không chạy pipeline, không gọi Model Gateway (FR7.5; test đếm lời gọi = 0).
- Mẫu mã hợp lệ: `^s_[A-Za-z0-9_-]{32}$`.
- `api/openapi.json` sinh lại (`python -m api.export_openapi`), test snapshot cập nhật.

### 4.7. Hạn lưu (NFR7.1, FR7.4)

- Phiên: `expires_at = last_turn_at + session_ttl_days` (mặc định 30 ngày). Hết hạn → không trả về ở mọi endpoint; `purge_expired` xóa cứng.
- `purge_expired` chạy khi API khởi động và mỗi `purge_interval_minutes` (luồng nền trong lifespan của `api/main.py`), và bằng lệnh `python scripts/purge_expired.py` (cũng xóa file log JSONL quá `log_retention_days` trong thư mục `LEGAL_RAG_EVENT_LOG`).
- Xóa phiên (FR7.4): xóa cứng ngay (`ON DELETE CASCADE` xóa lượt).

### 4.8. UI (IR1.8, `frontend/`)

- Lưu danh sách mã: custom component hai chiều `frontend/components/browser_store/` (`streamlit.components.v1.declare_component(path=…)` với một file `index.html` + JS đọc/ghi `window.localStorage["legal_rag_sessions"]`), không thêm dependency. Không dùng `st.query_params` (mã lên URL, trái D-14).
- Bỏ việc UI tự sinh `session_id` (`frontend/streamlit_app.py`, `_new_id("session")`): lượt đầu không gửi mã; nhận `session_id` từ phản hồi rồi thêm vào danh sách (đầu danh sách, giữ ≤ 50).
- Thanh bên "Gần đây" (`frontend/components/recents.py`): gọi `lookup` khi tải trang; mỗi mục: tiêu đề + thời điểm lượt cuối (giờ Việt Nam, `dd/mm/yyyy HH:MM`), mới nhất ở trên; mã không còn trả về thì xóa khỏi localStorage.
- Chọn phiên → `turns` → hiển thị lại từng lượt bằng đúng `render_result` hiện có (IR1.3 theo `status`, IR1.4 evidence, IR1.5 disclaimer), không có trạng thái xử lý SSE; dưới mỗi câu hỏi ghi "Hỏi lúc … · Áp dụng pháp luật tại …" và ghi chú cố định "Câu trả lời theo kho văn bản tại thời điểm hỏi; văn bản có thể đã được cập nhật sau đó." Người dùng hỏi tiếp trong phiên đó (gửi `session_id` đã chọn).
- Nút "Cuộc trò chuyện mới": xóa lịch sử hiển thị, lượt sau không gửi `session_id`.
- Nút xóa (biểu tượng thùng rác cạnh mỗi mục, có xác nhận "Xóa cuộc trò chuyện này?"): gọi `delete`, xóa mã khỏi danh sách; nếu đang mở phiên đó thì chuyển sang cuộc trò chuyện mới.
- Chế độ Demo (mock): `frontend/mock_api.py` có bản giả của 3 endpoint để chạy UI không cần API thật.

## 5. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `enabled` | `true` cho API; không áp dụng cho CLI/lô | `configs/sessions.yaml` | |
| `backend` | `sqlite` (`memory` trong test) | như trên | D-16 |
| `session_ttl_days` | 30 | như trên | NFR7.1; đủ cho demo, ngắn để giảm dữ liệu giữ lại |
| `log_retention_days` | 30 | như trên | NFR7.1, cùng hạn với phiên |
| `purge_interval_minutes` | 60 | như trên | |
| `max_clarification_rounds` | 2 | như trên | D-05 |
| `title_max_chars` | 80 | như trên | Vừa một dòng thanh bên |
| `max_lookup_ids` | 50 | như trên | Bằng số mã client giữ |
| `LEGAL_RAG_SESSION_DB` | `data/runtime/sessions.sqlite3` | biến môi trường | |
| `LEGAL_RAG_SESSION_HASH_KEY` | bắt buộc khi `enabled`, ≥ 32 ký tự; thiếu thì API không khởi động (giống `LEGAL_RAG_API_KEYS`) | biến môi trường | Băm `session_id` trong log |

## 6. Contract (`week14_v1.0`, owner contract duyệt)

- `AskResponse.session_id: str | None = None`.
- `ErrorCode` thêm `CLARIFICATION_LIMIT` (ABSTAIN, HTTP 200) và `SESSION_NOT_FOUND` (HTTP 404, chỉ endpoint phiên).
- `AbstentionSource` thêm `"session"`.
- `EventStage` thêm `"session"`.
- Model mới: `SessionLookupRequest`, `SessionSummary`, `SessionLookupResponse`, `SessionTurnsRequest`, `SessionTurn`, `SessionTurnsResponse`, `SessionDeleteRequest` (đều `StrictBaseModel`, `extra="forbid"`).
- Validator `AskResponse`: `status = ABSTAIN` với `error_code = CLARIFICATION_LIMIT` phải có `grounding_status = NOT_RUN` và `abstention_message` khác rỗng.
- SRS 5.3.4 thêm hai dòng; SRS 5.5 thêm interface Session Manager; README mục 5 đã liệt kê.

## 7. Tiêu chí chấp nhận

- **FR7.2-AC1** Given phiên bật, request không có `session_id`, When `/ask` trả SUCCESS, Then phản hồi có `session_id` khớp `^s_[A-Za-z0-9_-]{32}$`, store có 1 phiên với 1 lượt chứa câu hỏi đã che PII, `as_of_date`, `route`, `status`, `citations`, `versions_json` có `prompt_version`, `corpus_version`, `retrieval_config_version`, `threshold_config_version`, `model`, và `asked_at`.
- **FR7.2-AC2** Given câu hỏi chứa email, số điện thoại, CMND/CCCD, Then mọi cột văn bản trong store chứa nhãn che (`[REDACTED_EMAIL]`, …) và không chứa giá trị gốc (quét toàn bộ file SQLite).
- **FR7.2-AC3** Given request gửi tiếp `session_id` đó, Then lượt 2 có `turn_index = 2`, `turn_count = 2`, `last_turn_at` tăng, `expires_at` dời theo.
- **FR7.2-AC4** Given request gửi `session_id` server chưa sinh (ví dụ `session_abc`), Then câu hỏi vẫn được trả lời, `response.session_id = null`, store không có bản ghi mới, log có `session/session_unknown`.
- **FR7.2-AC5** Given store ném lỗi khi ghi, Then phản hồi giống hệt trường hợp store hoạt động trừ `session_id = null`; log có `session/store_failed` (tương tự FR9.10).
- **FR7.2-AC6** Given 401, 422 hoặc 429, Then không tạo phiên, không lưu lượt.
- **FR7.3-AC1** Given lượt trước SUCCESS có answer và evidence, When hỏi lượt sau trong cùng phiên, Then prompt và truy vấn retrieval của lượt sau không chứa nội dung answer, evidence hay citation của lượt trước (kiểm bằng generator và source giả ghi lại đầu vào).
- **FR3.5-AC1** Given lượt 1 trả NEEDS_CLARIFICATION (`clarification_round = 1`), When người dùng gửi "Năm 2012 chúng tôi đăng ký kết hôn" trong cùng phiên, Then router và retrieval nhận `"<câu gốc>\nThông tin bổ sung: Năm 2012 chúng tôi đăng ký kết hôn"`, `as_of_date = 2012-12-31` với nguồn `query_text` (trích từ câu trả lời đứng riêng, mục 4.5 bước 3b), và lượt 2 được lưu với `effective_query_masked`.
- **FR3.5-AC2** Given chuỗi đã có 2 vòng làm rõ, When lượt trả lời thứ 2 lại cho NEEDS_CLARIFICATION, Then `status = ABSTAIN`, `error_code = CLARIFICATION_LIMIT`, `grounding_status = NOT_RUN`, `abstention_message = CLARIFICATION_LIMIT_MESSAGE`, có disclaimer; số câu làm rõ người dùng nhận được trong chuỗi = 2.
- **FR3.5-AC3** Given đang chờ làm rõ, When người dùng gửi "Cảm ơn bạn", Then trả lời xã giao (FR1.2), chuỗi kết thúc, lượt sau là câu độc lập.
- **FR3.5-AC4** Given câu ghép dài hơn 2.000 ký tự, Then không ghép, câu mới xử lý độc lập, trace `clarification.compose_skipped = "too_long"`.
- **FR3.5-AC5** Given đang chờ làm rõ và lượt gốc có `as_of_date_source = user_input` `2015-06-01`, When câu trả lời không nêu ngày và request không gửi `as_of_date`, Then lượt mới dùng `2015-06-01` với nguồn `user_input`.
- **FR7.4-AC1** Given `POST /sessions/delete` với một mã đang có, Then 204; sau đó `lookup` không trả mã đó, `turns` trả 404 `SESSION_NOT_FOUND`, store không còn dòng `turns` nào của phiên.
- **FR7.4-AC2** Given mã không tồn tại, Then `delete` vẫn 204.
- **FR7.5-AC1** Given 3 mã (1 còn hạn, 1 hết hạn, 1 chưa từng có), When `lookup`, Then trả đúng 1 `SessionSummary`; thứ tự theo `last_turn_at` giảm dần khi có nhiều phiên.
- **FR7.5-AC2** Given `turns` của một phiên 3 lượt (SUCCESS, NEEDS_CLARIFICATION, ABSTAIN), Then trả 3 lượt theo `turn_index`, mỗi `display` chứa đúng các trường IR1.3 theo `status`, evidence, `as_of_date`, `as_of_date_source`, `disclaimer`; số lời gọi pipeline và Model Gateway = 0.
- **FR7.5-AC3** Mọi endpoint phiên trả 401 `AUTH_REQUIRED` khi thiếu/sai API key; không endpoint nào nhận `session_id` trong path hoặc query string (kiểm `api/openapi.json`).
- **NFR7.1-AC2** Given phiên có `last_turn_at` cách hiện tại > `session_ttl_days` (đồng hồ giả), Then mọi endpoint coi như không tồn tại và `purge_expired` xóa cứng phiên và lượt; Given file log cũ hơn `log_retention_days`, Then `scripts/purge_expired.py` xóa file đó và không đụng file mới hơn.
- **FR7.1-AC3** Given phiên bật, Then mọi sự kiện log của một request mang cùng `session_hash`, không sự kiện nào chứa `session_id` gốc (quét JSONL).
- **IR1.8-AC1** (AppTest với API giả) Given localStorage giả có 3 mã, Then thanh bên "Gần đây" hiện các phiên còn hạn với tiêu đề và thời điểm lượt cuối, mới nhất ở trên; mã không còn trả về bị xóa khỏi localStorage giả.
- **IR1.8-AC2** Given chọn một phiên, Then UI hiển thị lại các lượt bằng `render_result`, mỗi lượt có "Hỏi lúc …" và "Áp dụng pháp luật tại …", không có khối trạng thái SSE; câu hỏi tiếp theo gửi đúng `session_id` đã chọn.
- **IR1.8-AC3** Given bấm "Cuộc trò chuyện mới", Then request tiếp theo không có `session_id`; Given bấm xóa và xác nhận, Then gọi `delete` và mục biến khỏi danh sách.
- **IR1.8-AC4** Mã nguồn UI không đặt `session_id` vào URL (`st.query_params`) và không import module backend (IR1.6-AC1 vẫn đạt).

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
| SQLite khóa khi nhiều luồng ghi | WAL + một khóa ghi; số luồng API mặc định 1 (`LEGAL_RAG_MAX_CONCURRENCY`) |
| localStorage bị xóa → mất danh sách | Đúng D-14 A; dữ liệu server hết hạn theo NFR7.1 |
| Lộ `session_id` qua log | Log chỉ có HMAC; khóa ngoài repo |
| Custom component Streamlit không chạy trong `AppTest` | Tách logic danh sách (thêm, cắt 50, xóa mã không còn) thành hàm thuần có test; component chỉ đọc/ghi chuỗi JSON |

## 11. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| D-14 | Phương án A như mục 3 | |
| D-16 (phiên) | SQLite trong Sprint 14; PostgreSQL adapter khi TL duyệt dependency | |
| Băm `session_id` trong log, đổi FR7.1-AC1 | Có (HMAC) | |
| `SESSION_NOT_FOUND` HTTP 404 và `CLARIFICATION_LIMIT` | Thêm vào `ErrorCode` `week14_v1.0` | |
| Hạn lưu | 30 ngày cho phiên và log | |

## 12. Bằng chứng khi xong

> Điền khi khối hoàn thành: `test/sessions/test_store.py`, `test/sessions/test_manager.py`, `test/api/test_sessions_api.py`, `test/orchestration/test_multi_turn_clarification.py`, `test/frontend/test_recents.py`, báo cáo đo mục 8, commit, dòng ma trận FR7.2–FR7.5, FR3.5, IR1.8, NFR7.1.
