# Test30 — thu hồi gói v1 và chuẩn bị chấm độc lập

## Phạm vi sửa PR #74

Gói `blind_scoring_test30_v1` và toàn bộ `dev4_test30_ai_preliminary_v1` đã bị thu hồi và gỡ khỏi cây file của PR. Gói v1 lộ nhãn qua dữ liệu B-only, cột structured Citations và có workbook thiếu As of Date. Khẳng định CSV/XLSX v1 khớp trước đây là sai; không dùng manifest/điểm v1 làm bằng chứng nghiệm thu.

Việc xóa file trong commit sửa không xóa các commit cũ hoặc bản sao đã phát. Mọi Blind ID/seed v1 đều phải bỏ; không phát lại phiếu v1. Không dẫn người chấm sang nhánh cũ. Bản sao local chỉ phục vụ lưu hồ sơ không mù, không chia sẻ với reviewer mới.

PR chỉ còn checker, code chuẩn bị phiếu v2, test và tài liệu. Không kèm phiếu thật, mapping, điểm AI, snapshot hay context B-only. Không chạy lại retrieval/reranker/Qwen, không đổi Gold/freeze hoặc raw results.

## Điều phối viên độc lập cần làm

1. Thống nhất [rubric](../../evaluation/rubrics/test30_rubric_v1.md), gồm LC cho ABSTAIN, cách xử lý N/A và mẫu số. Tech Lead chỉ định hai reviewer chưa xem mapping, raw A/B hoặc điểm AI. Seed mới không làm người đã biết câu trả lời trở lại thành người chấm mù.
2. Trên clone có đầy đủ lịch sử, kiểm nhận bằng `python scripts/check_test30_handoff.py`. Nếu nhận `RUN_HISTORY_UNAVAILABLE_FETCH_FULL_HISTORY`, lấy đủ lịch sử bằng `git fetch --unshallow origin` (shallow clone), hoặc fetch commit lịch sử từ remote rồi chạy lại. CI chạy checker cần `actions/checkout` với `fetch-depth: 0`. Checker không tự truy cập mạng, không bỏ qua đối chiếu lịch sử.
3. Điều phối viên tự chạy lệnh bên dưới với tên thật. `--independent` là lời khai của người chạy, không phải chữ ký tự động hoặc bằng chứng script đã xác minh độc lập.

```powershell
python scripts/prepare_test30_blind_scoring.py `
  --preparer "Ten dieu phoi vien" `
  --independent `
  --output .local/blind_packets/test30_v2 `
  --private-dir .local/blind_keys/test30_v2
```

4. Mỗi lần chạy dùng seed ngẫu nhiên mới, từ chối ghi đè packet/key. Đường dẫn output và private phải bị Git ignore, không được trùng/nằm trong nhau hoặc đã có file tracked. Mặc định nằm ngoài `.venv` để tránh mất khi tạo lại môi trường. Sao lưu key an toàn ở nơi riêng của điều phối viên; không dựa vào repo hoặc `.venv` làm bản sao duy nhất.
5. Chỉ phát thư mục packet chứa CSV, XLSX và manifest cho reviewer. Không gửi thư mục key: chứa seed/mapping, hash answer, structured citations B và context khôi phục. Không commit/push cả hai thư mục, không gắn lên PR.
6. Hai reviewer tự chấm phần chung, không trao đổi điểm; thu và khóa/hash hai phiếu gốc trước mở mapping. Sau đó mới thực hiện structured citation/Context Faithfulness B-only. Không thay hai phiếu bằng điểm AI.
7. Người tổng hợp giữ điểm gốc, ghi adjudication, Kappa và so sánh paired với mẫu số/N/A; Tech Lead đối chiếu tiêu chí Sprint 12 trước sign-off.

## Contract phiếu v2

Phiếu chung có đúng 14 cột: Blind ID, Question, As of Date, Gold Answer, Gold Explanation, Gold Sources, Gold Text, Answer, Answer Relevance, Legal Correctness, Hallucination, Response Action, Rationale, Grader.

Không có cột structured Citations, query ID, run, model, prompt hoặc context B-only. Giữ nguyên văn Answer (kể cả trích dẫn đã có trong câu trả lời); phong cách/nội dung có thể gợi ý nhánh, nên đây là ẩn nhãn chứ không cam kết loại mọi suy đoán. Gold/nguồn được cấp giống nhau cho hai câu trả lời của cùng query. Các cột chấm để trống.

Script tạo cả CSV UTF-8 BOM phân cách `;` và XLSX một sheet từ cùng ma trận, giữ As of Date dạng chuỗi. Export XLSX bằng OOXML text-only không cần cài Excel engine; không thực thi chuỗi bắt đầu bằng `=` như formula, không cắt nội dung vượt giới hạn ô Excel. Sau khi lưu, đọc lại XML của XLSX và CSV để kiểm header/thứ tự ô/toàn bộ giá trị, gồm newline, Unicode và ô trống. Chỉ sau kiểm thành công mới ghi `csv_xlsx_values_verified=true`, `csv_sha256`, `xlsx_sha256` và danh sách cột vào manifest.

Manifest ghi tên người chuẩn bị, khai báo độc lập, hash freeze/input và `official_scoring_complete=false`. Không chứa mapping/seed và không có chữ ký reviewer tự tạo.

Context được khôi phục từ precompute/corpus, dừng trước Gateway và chỉ chấp nhận khi SHA-256 prompt trùng trace gốc. Câu dừng trước model không có context thì ghi N/A theo rubric; không tạo context giả. Việc khôi phục không bổ sung hồi tố các trường trace lịch sử còn thiếu.

## Nội dung PR đề nghị cập nhật

**Tiêu đề:** `fix(sprint12-dev4): withdraw exposed Test30 packets and harden scoring preparation`

**Mô tả:** Giữ kiểm nhận artifact/EOL và ghi nhận giới hạn trace lịch sử; gỡ gói phiếu v1 cùng toàn bộ điểm AI/context khỏi nội dung merge. Sửa generator v2: bỏ structured Citations khỏi phiếu chung, giữ ngày trong CSV/XLSX, tự export và đối chiếu từng ô/hash, tham số hóa người chuẩn bị/khai báo độc lập và bảo vệ key/packet trong đường dẫn bị Git ignore ngoài môi trường ảo. Bổ sung LC cho ABSTAIN, xử lý shallow history an toàn và regression tests. Chưa phát gói v2 thật, chưa có hai phiếu độc lập, chưa đóng FR9.6 hoặc chất lượng Sprint 12. Chờ điều phối viên độc lập sinh seed mới, duyệt rubric, khóa hai phiếu, tổng hợp và Tech Lead nghiệm thu.

## Kiểm chứng bản sửa ngày 29/11/2026

- Regression riêng cho generator/handoff: **36 passed**; chỉ dùng fixture giả, có marker FR9.6. Bao gồm phát hiện thiếu/sai cột ngày, sai giá trị/ô trống, Unicode và CRLF/LF, trùng Blind ID, path không được ignore/overlap, từ chối ghi đè, manifest/hash, context hash mismatch, chặn Gateway và thông báo lỗi an toàn/shallow history.
- Full pytest: **2123 passed, 2 skipped, 512 subtests passed**; sau điều chỉnh bảo toàn CR trong XML đã chạy lại 36 regression. HF_HUB_OFFLINE=1; dùng dependency Streamlit sẵn có từ Python hệ thống, không cài thêm dependency.
- Đọc độc lập workbook fixture bằng openpyxl (chỉ đọc): đủ 14 cột, As of Date và mọi giá trị CSV/XLSX khớp. File thật v1 không được sửa thành phiếu v2.
- `ruff check .`, `git diff --check`: PASS.
- Precompute checker: **VERIFY PASSED**. A/B handoff: **ARTIFACTS_VERIFIED_NOT_QUALITY_SIGNOFF**. Checkout có ba file trôi LF→CRLF; chỉ khôi phục EOL sau khi đối chiếu SHA-256 chuẩn hóa khớp checksum niêm phong. Không đổi raw JSON/checksum; checker không tự sửa.
- Không sinh packet Test thật, không chấm hoặc gọi model, không tự phê duyệt tính độc lập. Tiêu đề/mô tả trên là nội dung chuẩn bị để cập nhật PR; thao tác GitHub chưa hoàn tất do công cụ trình duyệt dừng vì không xác định chắc URL trên Windows.
