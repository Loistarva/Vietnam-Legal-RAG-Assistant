# Feature spec: giao diện ReactJS

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | IR1.7 (phần GĐ3: ReactJS); phải giữ IR1.1–IR1.6, IR1.8 (spec FR7), FR5.1 |
| Khối trên sơ đồ | Chatbot Interface (ReactJS), Citations & Evidence Panel |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | **Deferred — chốt D-20 Phương án A (SRS 2.3.0)** |
| Sprint dự kiến | Sau 13/12/2026 |
| Owner code | UI (Dev 2) |

> **Kết quả chốt D-20:** Chọn **Phương án A** — giữ Streamlit (`frontend/`) làm giao diện duy nhất của đợt nghiệm thu, không tạo thêm toolchain Node/TypeScript song song với code Dev 2. Nội dung dưới đây giữ làm đặc tả tham khảo cho giai đoạn sau.

## 1. Bối cảnh và câu hỏi cần quyết định

IR1.7: "Giao diện production dùng ReactJS theo sơ đồ; bản prototype có thể dùng framework khác nếu giữ nguyên contract API." UI hiện tại là Streamlit (`frontend/`, PR #51, #57, #65): đã có chat, bộ chọn ngày, Evidence Panel, SSE, mock API, test `streamlit.testing`. Câu hỏi D-20: trước hạn 13/12/2026, có làm bản ReactJS không?

| Phương án | Nội dung | Công ước tính | Ưu | Nhược |
| --- | --- | --- | --- | --- |
| **A (đề xuất)** | Không làm ReactJS trước 13/12. Streamlit là bản giao diện của đợt nghiệm thu (vẫn là "prototype" theo câu chữ IR1.7, vì hệ thống chưa phục vụ người dùng thật: NFR7.3 chưa có người duyệt pháp lý). Ghi IR1.7 phần GĐ3 là "Chưa, hoãn sau 13/12" trong ma trận và SRS 2.3.0 | 0 | Dồn công cho các khối GĐ3 có giá trị đo được (MMR, phiên, cache, fallback); không chia đôi bộ test UI | IR1.7 GĐ3 không đạt trong đồ án |
| B | Bản ReactJS tối thiểu (mục 2–5) song song với Streamlit, cùng API | 4–5 ngày một người (với AI hỗ trợ), cộng thời gian Dev 2 review | Đúng sơ đồ; localStorage và WebSocket/SSE tự nhiên trên trình duyệt (thuận cho IR1.8) | Hai UI phải giữ đồng bộ; thêm toolchain Node vào repo và CI; rủi ro trễ các khối khác |

Lý do đề xuất A: đồ án đánh giá trên câu trả lời đúng và có kiểm duyệt (BO-01…BO-04), không trên framework UI; Streamlit đã đạt IR1.1–IR1.6; hạn còn 13 ngày cho 10 spec khác.

Phần còn lại của spec mô tả phương án B, để nếu TL chọn B thì đủ thông tin làm ngay; nếu chọn A thì phần này là đặc tả cho sau 13/12.

## 2. Phạm vi (phương án B)

- **Làm:** ứng dụng một trang (SPA) trong `web/` (React 18 + TypeScript + Vite), gọi đúng API hiện có (`/api/v1/ask/stream` qua `fetch` đọc `text/event-stream`, hoặc `/api/v1/ask/ws` khi spec NFR3.2-IR2.4 xong; `/api/v1/sessions/*` khi spec FR7 xong); các màn hình tương đương Streamlit + thanh bên "Gần đây".
- **Không làm:** đổi API hay contract; SSR; đăng nhập; triển khai cloud; bỏ Streamlit.

## 3. Thiết kế (phương án B)

- `web/src/api/client.ts`: client duy nhất (IR1.6-AC1); kiểu TypeScript sinh từ `api/openapi.json` bằng `openapi-typescript` (devDependency) để không viết tay contract; đọc SSE theo `docs/api/sse_events.md` (`status` → cập nhật trạng thái, `final`/`error` → kết thúc); không hiển thị gì từ `status` ngoài nhãn giai đoạn (FR5.1).
- Màn hình: khung chat (Enter gửi, Shift+Enter xuống dòng, IR1.1); bộ chọn ngày áp dụng (IR1.2); hiển thị theo `status` (IR1.3: `answer` / `clarification` / `abstention_message` / `error.message`, không suy từ trường rỗng); Evidence Panel (IR1.4: bấm `[n]` mở mục n; không có citation → "không có căn cứ trích dẫn"); disclaimer từ trường `disclaimer` (IR1.5); thanh bên "Gần đây" theo spec FR7 mục 4.8, lưu mã phiên ở `localStorage`.
- API key: ứng dụng dành cho máy demo, key nhập vào ô cấu hình và giữ trong `sessionStorage` (không build cứng vào bundle, không đặt trong URL); CORS đã có (`LEGAL_RAG_CORS_ORIGINS`).
- Chuỗi tiếng Việt có dấu, file UTF-8.
- Test: Vitest + Testing Library với `fetch` giả; Playwright không dùng (thêm trình duyệt tải về).
- CI: thêm job `web` (Node 20: `npm ci`, `npm run lint`, `npm test`, `npm run build`) chỉ chạy khi `web/**` đổi. `package.json`/`package-lock.json` đặt trong `web/` (file `package-lock.json` rỗng ở gốc repo, commit `72c854c`, xóa trong cùng PR).

## 4. Tham số (phương án B)

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `VITE_API_BASE_URL` | `http://localhost:8000` | `web/.env.example` | Giống `LEGAL_RAG_LOCAL_API_URL` của Streamlit |
| `VITE_TRANSPORT` | `sse` | như trên | WebSocket khi có |
| Thời gian chờ | 180 s | như trên | Giống `LEGAL_RAG_REQUEST_TIMEOUT_SECONDS` mặc định ở `frontend/config.py` |

## 5. Tiêu chí chấp nhận (phương án B)

- **IR1.7-AC2** Thay `VITE_API_BASE_URL` từ API giả sang API thật là đủ để dùng API thật; không sửa backend (IR1.7-AC1).
- **IR1.7-AC3** Với mỗi `status` (SUCCESS, ABSTAIN, NEEDS_CLARIFICATION, ERROR), UI hiển thị đúng trường như bảng IR1.3-AC1; test Vitest dùng các fixture `test/fixtures/sprint12/ask_response_*.json` có sẵn.
- **IR1.7-AC4** Không có token câu trả lời nào được hiển thị trước event `final` (FR5.1-AC2): test với luồng SSE giả gửi `status` rồi `final`.
- **IR1.7-AC5** Evidence Panel: phản hồi 3 evidence → 3 mục đủ trường; bấm `[2]` mở mục 2; không citation → "không có căn cứ trích dẫn" (IR1.4).
- **IR1.7-AC6** Mã nguồn `web/src` không chứa API key cố định, không đưa `session_id` hay key vào URL (quét bằng test).
- **IR1.7-AC7** Job CI `web` xanh.

## 6. Cách đo

Không có KPI. Kiểm tay theo `reports/week11/demo_checklist.md` trên cả hai UI, ghi ảnh chụp.

## 7. Ảnh hưởng tới phần đã có

- Phương án A: không đổi code; sửa ma trận và SRS 2.3.0 (IR1.7 GĐ3 hoãn).
- Phương án B: thêm thư mục `web/`, job CI; không đổi API.

## 8. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| (B) Hai UI lệch hành vi | Dùng chung fixture phản hồi; test cùng bảng IR1.3 |
| (B) Trễ các khối GĐ3 khác | Làm sau cùng (đợt 3), dừng nếu đợt 1–2 trễ |
| (A) IR1.7 GĐ3 không đạt | Ghi rõ lý do và kế hoạch sau 13/12 |

## 9. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| D-20 | A: không làm ReactJS trước 13/12 | |

## 10. Bằng chứng khi xong

> A: dòng ma trận IR1.7 ghi "Hoãn" kèm D-20. B: `web/`, test Vitest, job CI, ảnh chụp, commit.
