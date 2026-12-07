# QA frontend Sprint 11

**Ngày kiểm tra:** 26/11/2026  
**Task:** D2.5  
**Môi trường:** Streamlit Demo (mock) gọi HTTP POST đến `http://127.0.0.1:8001/api/v1/ask`.

## Kết quả kiểm tra mock ngày 26/11

| Ca kiểm thử | Mã HTTP | Kết quả và bằng chứng |
|---|---:|---|
| `[mock:http401]` | 401 | **PASS.** UI hiển thị thông báo lỗi gọi API và disclaimer. [Ảnh 401/422](screenshots/401_422_error.png) |
| `[mock:http422]` | 422 | **PASS.** UI hiển thị thông báo lỗi và đoạn hội thoại trước đó vẫn còn. [Ảnh 401/422](screenshots/401_422_error.png) |
| `[mock:error]` | 500 | **PASS.** UI báo hệ thống đang bận, hiển thị disclaimer và ẩn Evidence Panel. [Ảnh trạng thái ERROR trên UI hiện tại](screenshots/error.png) |
| `[mock:http503]` | 503 | **PASS.** UI hiển thị “API gặp lỗi” và thông báo “Mô phỏng Qwen không kết nối được.”, kèm disclaimer. Evidence Panel được ẩn. [Ảnh ngày 26/11, trước khi ẩn panel](screenshots/http503.png) |
| `[mock:timeout]` | 504 | **PASS.** UI hiển thị “Mô phỏng Qwen timeout.” và disclaimer. Evidence Panel được ẩn. [Ảnh ngày 26/11, trước khi ẩn panel](screenshots/timeout.png) |
| `[mock:network_timeout]` | — | **PASS.** UI báo API phản hồi quá chậm. Người kiểm thử xác nhận lịch sử chat vẫn còn trong cùng phiên Streamlit. [Ảnh client timeout](screenshots/network_timeout.png) |
| `[mock:gate_fail]` | 200 | **PASS với mock.** Phản hồi có `status=ABSTAIN`, `grounding_status=FAIL` và `answer` rỗng. UI hiển thị thông báo từ chối và Evidence Panel báo không có căn cứ. Việc backend thật loại bỏ bản nháp sẽ được kiểm tra trong live E2E. [Ảnh Gate FAIL](screenshots/gatefail.png) |

Ở bản chụp ngày 26/11, UI dùng chung thông báo cho 401 và 422. Bản sửa hiện tại hiển thị thông báo theo `error_code` và thêm disclaimer ngay trong lượt lỗi phía client.

Các ảnh mock không hiển thị giá trị API key. Kết quả kiểm tra log trong chế độ API nằm ở mục live E2E bên dưới.

Ngày 29/11, Streamlit AppTest qua Mock URL xác nhận cả ba ca HTTP 500, 503 và 504 hiển thị thông báo lỗi và disclaimer, đồng thời ẩn Evidence Panel.

## Kiểm tra điểm trích dẫn trên UI

Hai ca dưới đây được chạy ở chế độ **Demo (mock)** nội bộ.

| Ca kiểm thử | Kết quả | Bằng chứng |
|---|---|---|
| `[mock:success]` với `point_ref` | **PASS.** Evidence Panel hiển thị **Điểm a** sau điều và khoản, đồng thời hiển thị điểm trong đường dẫn căn cứ. | [Ảnh có điểm](screenshots/success-point-ref.png) |
| `[mock:long_evidence]` với `point_ref: null` | **PASS.** Evidence Panel hiển thị điều và khoản, không có nhãn điểm rỗng. Nội dung dài hiển thị trong vùng cuộn. | [Ảnh căn cứ dài](screenshots/long-evidence-no-point-ref.png) |

## Cách chạy lại

Khởi động mock server từ thư mục gốc repo.

```powershell
.\.venv\Scripts\python.exe -m frontend.mock_server
```

Trong PowerShell khác, cấu hình Mock URL và chạy Streamlit.

```powershell
$env:LEGAL_RAG_MOCK_URL = "http://127.0.0.1:8001/api/v1/ask"
.\.venv\Scripts\python.exe -m streamlit run frontend/streamlit_app.py
```

Chọn **Demo (mock)**. Gửi từng marker trong bảng và đối chiếu mã HTTP ở terminal mock. Để thử client timeout, đặt `LEGAL_RAG_REQUEST_TIMEOUT_SECONDS=1` trước khi chạy Streamlit. Gửi `[mock:success]` rồi `[mock:network_timeout]` trong cùng phiên và kiểm tra câu trả lời trước đó vẫn hiển thị.

## Test tự động và live E2E

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider test/frontend
```

**Kết quả test frontend sau bản sửa ngày 29/11:** 47 passed.

**Live E2E ngày 26/11/2026 (Dev 5): 13/13 đạt.** API nhánh `testing` tại `7d3c174` dùng ES, Qdrant và Ollama `qwen2.5:7b` với contract `week10_v1.1`. UI tại `5769645` chạy `scripts/run_live_e2e.py` bằng Streamlit AppTest với **API → Local**.

- **API (10 ca)** — 401 ×2, 422 ×2, ba câu pháp lý `SUCCESS/PASS` (26–47 giây), một câu ngoài lĩnh vực pháp lý `SUCCESS`, một câu ngoài phạm vi `ABSTAIN/ROUTE_POLICY` và HN_035 `ABSTAIN/LOW_CONFIDENCE`.
- **UI (3 ca)** — Câu pháp lý `SUCCESS/PASS` (26 giây), câu chào `SUCCESS` và câu ngoài phạm vi `ABSTAIN`.
- **Log** — Có đủ stage theo `query_id`. Không thấy API key trong log.
- **Kiểm tra bổ sung** — Cloud có URL gọi được API. Mock URL trả đúng các ca success, 503, 401 và timeout 1 giây. `ERROR` và `NEEDS_CLARIFICATION` hiển thị đúng trường.

Kết quả 13/13 đánh giá bản UI `5769645`. Các bản sửa sau review được kiểm thử bằng bộ test frontend ở trên. Trong Sprint 12, Dev 2 đã cập nhật nhãn “Hiệu lực tại …” (FR4.3-AC2) để tính theo `effective_from` và `effective_to` tại `as_of_date`. Trường `validity_status` được hiển thị riêng dưới nhãn “Tình trạng hiện nay”. Ca văn bản năm 1986 tại ngày `1995-06-01` đã qua test tự động và còn chờ xác nhận với API thật. [Ma trận truy vết](../../docs/requirements_traceability.md)
