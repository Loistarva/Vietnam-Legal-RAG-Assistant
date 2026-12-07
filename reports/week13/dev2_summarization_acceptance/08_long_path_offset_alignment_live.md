# Báo cáo Nghiệm thu Live — Canonical Offset Alignment (`judgment_summary_v3`) trên `qwen2.5:7b`

- **Nhánh Git:** `fix/summarization-canonical-offset-alignment` (tách từ `origin/feature/Legal-Judgment-Summarization` @ `000d4e7`)
- **Phạm vi:** Quyết định kiến trúc Tech Lead (*Canonical Offset Alignment*) thay thế việc ép LLM `qwen2.5:7b` tự tính chỉ số ký tự `[start, end)` ở bước `extract` và `inventory`.
- **Trạng thái nghiệm thu:**
  - **Implementation Complete:** **ĐẠT** — hoàn thành bộ căn chỉnh tất định [`summarization/offset_aligner.py`](../../../summarization/offset_aligner.py), prompt [`judgment_summary_v3.md`](../../../generation/prompts/summarization/judgment_summary_v3.md), tích hợp [`orchestration/summarization_service.py`](../../../orchestration/summarization_service.py), cập nhật cấu hình [`configs/summarization.yaml`](../../../configs/summarization.yaml), bảo toàn nguyên vẹn canonical contract `week12_v1.0` (`schemas/models.py`, `schemas/generated/*.schema.json`, `api/openapi.json`) và 5 hash prompt Q&A.
  - **Quality Target Met:** **`BLOCKED`** — chưa có dữ liệu bản án thật (Dev/Test đã ẩn danh) và chưa có đánh giá pháp lý độc lập; đồng thời thực nghiệm live cho thấy `qwen2.5:7b` vẫn thỉnh thoảng paraphrase hoặc đổi chủ thể bên trong `quote` trên các đoạn văn ghép nhiều mệnh đề của `LONG_PATH` (được cơ chế fail-closed chặn đúng thiết kế qua `SOURCE_INVALID`).

---

## 1. Tóm tắt Nguyên nhân Gốc & Quyết định Kiến trúc

1. **Lỗi ban đầu với `judgment_summary_v2`:** Mô hình 7B (`qwen2.5:7b`) không đáng tin cậy khi tự đếm chỉ số ký tự `[start, end)` cho nhiều `SourceRef` trong các batch dài trên `LONG_PATH`, dẫn tới `check_ledger()` chặn `SOURCE_INVALID -> SUMMARY_GENERATION_FAILED` ngay dù nội dung `quote` trùng với văn bản nguồn.
2. **Tràn ngưỡng `output_tokens=2048` phát hiện khi kiểm thử live `LONG_PATH`:** Ở chế độ JSON schema của Ollama, JSON trả về được format nhiều dòng có thụt lề (`eval_count=2048, done_reason="length"` trên batch `B0001` có 5 đoạn văn dài), khiến phản hồi bị cắt ngang trước khi đóng JSON (`GatewayExecutionError: Structured generation incomplete`). Vì vậy cần nâng `output_tokens: 4096`, đồng thời giữ `batch_bytes: 3500` và nâng `max_total_tokens: 600000` (bảo toàn mức dự phòng bảo thủ UTF-8 bytes trên `LONG_PATH`).

---

## 2. Các Thay đổi Đã Triển khai

| Thành phần | Tệp | Nội dung chính |
|---|---|---|
| Bộ căn chỉnh offset tất định | [`summarization/offset_aligner.py`](../../../summarization/offset_aligner.py) | Định nghĩa schema nội bộ `RawSourceRef` (không bắt buộc `start`/`end`), `RawJudgmentFact`, `RawFactLedger`, `RawInventoryResult` và `extract_json_schema()`. Thực hiện căn chỉnh 2 tầng + fail-closed: **Tầng 1** khớp chính xác nguyên văn (chọn span gần gợi ý `start` nhất hoặc span chưa dùng đầu tiên nằm trong `allowed`); **Tầng 2a** chuẩn hóa khoảng trắng/`\n` kèm mảng ánh xạ `norm_idx -> raw_idx`; **Tầng 2b** chuẩn hóa dấu nháy cong/dấu câu nhẹ kèm cắt lát chuẩn hóa `para_text[start:end]`. Nếu `quote` bị sửa chữ, đổi chủ thể hoặc không tồn tại trong nguồn, giữ nguyên lỗi (`unaligned_quote_count += 1`) để `check_ledger()` fail-closed với `SOURCE_INVALID`. |
| Prompt thế hệ mới (giữ nguyên `v1`, `v2`) | [`generation/prompts/summarization/judgment_summary_v3.md`](../../../generation/prompts/summarization/judgment_summary_v3.md) | Yêu cầu `extract`/`inventory` tách rạch ròi `text` (mệnh đề đầy đủ) và `source_refs[].quote` (chỉ *copy-paste* nguyên văn chuỗi con liền mạch, không tự thêm chủ ngữ, không bỏ ngoặc đơn, không viết lại câu, không tự đoán `start`/`end`). |
| Runtime prompt pointer | [`summarization/runtime.py`](../../../summarization/runtime.py) | Nâng `PROMPT_VERSION = "judgment_summary_v3"` và trỏ `PROMPT_PATH` sang `judgment_summary_v3.md`. |
| Orchestration & Provenance | [`orchestration/summarization_service.py`](../../../orchestration/summarization_service.py) | Gọi `extract` và `inventory` bằng `extract_json_schema(Raw*)`, chạy `align_fact_ledger_offsets()` / `align_inventory_offsets()` trước `check_ledger()`, ghi nhận `aligned_offset_count` và `unaligned_quote_count` vào `provenance`. |
| Cấu hình & Fake Gateway | [`configs/summarization.yaml`](../../../configs/summarization.yaml), [`summarization/config.py`](../../../summarization/config.py), [`test/summarization/fakes.py`](../../../test/summarization/fakes.py) | Cập nhật `batch_bytes=3500`, `output_tokens=4096`, `max_total_tokens=600000` (và `FakeJsonGateway.config.num_predict=4096`). |
| Kiểm thử đơn vị | [`test/summarization/test_offset_aligner.py`](../../../test/summarization/test_offset_aligner.py), [`test/summarization/test_review_regressions.py`](../../../test/summarization/test_review_regressions.py) | Bao phủ Exact match, lặp chuỗi + `allowed` span, lệch khoảng trắng/xuống dòng/dấu nháy cong, fail-closed `SOURCE_INVALID`, schema parity và provenance. |

> [!NOTE]
> **Bảo toàn Contract `week12_v1.0`:** Các tệp `schemas/models.py`, `schemas/generated/*.schema.json`, `api/openapi.json`, `judgment_summary_v1.md`, `judgment_summary_v2.md` và 5 prompt Q&A không thay đổi. Bên ngoài API/ledger vẫn giữ nguyên đầy đủ `SourceRef` chuẩn (`document_id`, `paragraph_id`, `start`, `end`, `quote`).

---

## 3. So sánh Trước vs Sau & Kết quả Thực nghiệm Live (`qwen2.5:7b`)

**Cấu hình môi trường live đã kiểm chứng:**
- Runtime: Ollama `0.40.21` (`http://127.0.0.1:11434`), model `qwen2.5:7b` (`digest: 845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e`), GPU RTX 4060 8 GiB VRAM.
- Tham số runtime: `temperature=0.0`, `num_ctx=32768`, `num_predict=4096`, `timeout_seconds=300.0`, `batch_bytes=3500`, `max_total_tokens=600000`.
- Nhãn dữ liệu: Ngoại trừ fixture ngắn của repo (`short_judgment.txt`), mọi dữ liệu dài đều là **`SYNTHETIC_STRESS_TEST_ONLY`** dùng để kiểm tra đường chạy `LONG_PATH` và bộ căn chỉnh offset.

### 3.1 Tổng hợp các lượt chạy end-to-end (`SummarizationService`)

| Lượt chạy | Nhãn dữ liệu | Đường chạy | `bytes` | Thời gian (s) | Kết quả | `batches` | `calls` (log/phys) | `aligned` / `unaligned` | `reserved_tokens` | Ghi chú quan sát |
|---|---|---|---:|---:|---|---:|---:|---:|---:|---|
| **Run 1 (`FAST_PATH_SHORT`)** | `test/fixtures/summarization/short_judgment.txt` | `FAST_PATH` | 376 | 49.09 | **`PASS`** (`error_code=None`) | 1 (`B0000`) | 4 / 4 | **8 / 0** | 45,885 | Toàn bộ 4 bước `extract`, `generate`, `inventory`, `verify` đều `stop`; `repair_attempts=0`. |
| **Run 2 (`LONG_PATH_CLEAN_E2E`)** | `SYNTHETIC_STRESS_TEST_ONLY` (49 đoạn câu chủ động) | `LONG_PATH` | 12,688 | 74.19 | `SUMMARY_GENERATION_FAILED` | 7 (dự kiến) | Dừng ở batch 2 | `B0000`: 2/0; `B0001`: 17/1 | — | Tổng `19/20` refs khớp; dừng fail-closed tại `P001_006` do model tự viết hoa chữ `"Nguyên đơn..."` thay vì `"nguyên đơn..."` khi cắt bỏ đầu câu. |
| **Run 3 (`LONG_PATH_REALISTIC_10P_NARRATIVE`)** | `SYNTHETIC_STRESS_TEST_ONLY` (30 đoạn văn dài ~10 trang) | `LONG_PATH` | 18,291 | 79.83 | `SUMMARY_GENERATION_FAILED` | 8 (dự kiến) | Dừng ở `B0001` | Xem bảng 3.2 (tổng **69 / 5** qua cả 8 batch) | — | Không có lỗi `done_reason="length"` (`4096` đủ cho JSON); dừng fail-closed tại `check_ledger` (`SOURCE_INVALID`). |
| **Run 4 (`LONG_PATH_SYNTHETIC_10P_PDF`)** | `SYNTHETIC_STRESS_TEST_ONLY` (PDF 10 trang tách dòng PyMuPDF) | `LONG_PATH` | 1,112,069 | 117.71 | `SUMMARY_GENERATION_FAILED` | 7 (dự kiến) | Dừng ở `extract` | — | — | PDF ngắt dòng mảnh (`106` đoạn ngắn, `30–31` đoạn/batch ở các batch nội dung) gây khó khăn cho trích dẫn nguyên văn và áp lực output token trên 7B. |

Chi tiết `stages` của **Run 1 (`FAST_PATH_SHORT`)**:
- `summarization_parse`: `0.17 ms`
- `summarization_section`: `0.41 ms`
- `summarization_plan`: `8.49 ms`
- `summarization_generate`: `31481.82 ms`
- `summarization_verify`: `17592.57 ms`
- `summarization_gate`: `0.0 ms`
- `summarization_response`: `0.0 ms`
- `prompt_version`: `judgment_summary_v3`

### 3.2 Chẩn đoán từng batch của `LONG_PATH_REALISTIC_10P_NARRATIVE` (8/8 batch)

Thử nghiệm gọi trực tiếp bước `extract` qua `QwenGateway` (`num_predict=4096`) cho từng batch `B0000`–`B0007` ghi nhận:

| Batch | Input tokens | Output tokens | `done_reason` | Số `facts` | `aligned_offset_count` | `unaligned_quote_count` | `check_ledger` lỗi | Kết quả |
|---|---:|---:|---|---:|---:|---:|---:|---|
| `B0000` | 1,034 | 302 | `stop` | 2 | 2 | 0 | 0 | **Đạt 100%** |
| `B0001` | 2,072 | 2,902 | `stop` | 14 | 13 | 1 | 1 (`SOURCE_INVALID`) | 1 ref thêm chủ ngữ `"Bà T.T.B "` trước vế `"yêu cầu chia đôi..."` |
| `B0002` | 1,931 | 1,943 | `stop` | 10 | 6 | 4 | 4 (`SOURCE_INVALID`) | 2 ref chèn chủ ngữ / đổi cụm `"giai đoạn này"`; **2 ref bịa đổi chủ thể (`Ông N.V.A` <-> `Bà T.T.B`)** |
| `B0003` | 1,900 | 1,525 | `stop` | 3 | 12 | 0 | 0 | **Đạt 100%** |
| `B0004` | 1,901 | 1,321 | `stop` | 3 | 12 | 0 | 0 | **Đạt 100%** |
| `B0005` | 1,372 | 532 | `stop` | 2 | 4 | 0 | 0 | **Đạt 100%** |
| `B0006` (`COURT_REASONING`) | 1,812 | 2,210 | `stop` | 10 | 10 | 0 | 0 | **Đạt 100%** |
| `B0007` (`DECISION`) | 1,511 | 1,086 | `stop` | 6 | 6 | 0 | 0 | **Đạt 100%** |
| **Tổng cộng** | — | — | **8/8 `stop`** | **50** | **69** | **5** | **5** | **6/8 batch (93.2% refs) căn chỉnh sạch 100%** |

> [!IMPORTANT]
> **Bằng chứng thực nghiệm bảo vệ Fail-Closed:** Trong batch `B0002`, `qwen2.5:7b` tạo ra 2 lỗi gán nhầm chủ thể ngay bên trong `quote`:
> - Nguồn (`P001_008`): `"bị đơn không đồng ý chia đôi"` -> Model xuất `quote`: `"Bà T.T.B không đồng ý chia đôi..."`
> - Nguồn (`P001_010`): `"do Bà T.T.B trực tiếp chi trả"` -> Model xuất `quote`: `"Ông N.V.A trực tiếp chi trả..."`
> Nhờ giữ `summarization/offset_aligner.py` ở chế độ fail-closed nghiêm ngặt (không fuzzy match hay bỏ qua chủ ngữ đầu câu), cả 2 lỗi ảo giác đổi bên nguyên đơn/bị đơn này đều bị chặn tại `check_ledger()` với mã `SOURCE_INVALID`.

---

## 4. Kết luận & Kiến nghị cho Tech Lead

1. **Đã giải quyết dứt điểm nguyên nhân lệch chỉ số `[start, end)`:** Ở tất cả `69/69` trích dẫn nguyên văn thực tế trên 8 batch `LONG_PATH` (kể cả toàn bộ `COURT_REASONING` và `DECISION`) cũng như `8/8` trích dẫn của `FAST_PATH_SHORT` và `19/19` trích dẫn hợp lệ đầu vào của `LONG_PATH_CLEAN_E2E`, **không còn bất kỳ sai lệch tính toán `start`/`end` nào**.
2. **Đã giải quyết dứt điểm tràn `output_tokens` khi Ollama format JSON:** `num_predict=4096` cho phép 100% batch (`8/8`) kết thúc với `done_reason="stop"`.
3. **Giới hạn còn lại thuộc năng lực tuân thủ trích dẫn nguyên văn của `qwen2.5:7b`:** Trên các đoạn văn ghép nhiều câu dài có đại từ thay thế hoặc nhiều chủ thể xen kẽ (`CASE_CONTENT` ở `B0001`–`B0002`), `qwen2.5:7b` có xác suất ~5–7% tự biên tập `quote` (thêm chủ ngữ, viết hoa đầu chữ, hoặc hoán đổi tên đương sự). Không nên nới lỏng `offset_aligner.py` vì sẽ lọt lỗi hoán đổi đương sự. Nếu Tech Lead muốn tăng tỷ lệ qua cửa hoàn toàn trên `LONG_PATH` mà vẫn giữ an toàn tuyệt đối, hướng phù hợp ở vòng tiếp theo là:
   - Cân nhắc mô hình 14B–32B có độ tuân thủ trích dẫn nguyên văn cao hơn cho vai trò extractor, hoặc
   - Thêm tối đa 1 lần thử lại có dự phòng ngân sách trong `context_planner` chỉ khi `check_ledger` báo `SOURCE_INVALID` với danh sách `quote` không khớp cụ thể.
