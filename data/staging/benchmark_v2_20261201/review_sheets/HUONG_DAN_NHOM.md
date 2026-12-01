# Hướng dẫn duyệt bộ câu hỏi Benchmark v2 (3 bước đơn giản)

Toàn bộ câu hỏi và điều luật trích dẫn đã được soạn sẵn từ bộ văn bản chuẩn. Mỗi thành viên **chỉ cần mở đúng 1 file của mình** (bằng Excel hoặc Google Sheets) và đọc kiểm tra.

## Các bước thực hiện
1. **Mở file của bạn:** `phan_cong_Dev1.csv` → `phan_cong_Dev5.csv`.
2. **Đọc từng dòng:** Xem `Câu hỏi` (có tự nhiên, rõ nghĩa không?) và cột `Điều luật trích dẫn & Ý chính gợi ý` (có hợp lý và đúng luật tại `Ngày áp dụng` không?).
3. **Điền đúng 2 cột cuối trước mã ID:**
   - Cột **`Kết quả duyệt (Điền: Đúng / Sửa)`**: chỉ gõ **`Đúng`** nếu câu hỏi + điều luật ổn, hoặc gõ **`Sửa`** nếu thấy sai/khó hiểu/nhầm luật.
   - Cột **`Ghi chú sửa (Bỏ trống nếu Đúng)`**: nếu đã điền `Đúng` thì **để trống**; nếu điền `Sửa` thì ghi ngắn gọn chỗ cần sửa (VD: *Đổi thành Khoản 3*, *Câu hỏi hơi tối nghĩa*).
   - **Lưu ý:** Không xóa hoặc sửa cột cuối `Ma_ID_Khong_Sua` để hệ thống tự gom kết quả.

## Phân công khối lượng (mỗi người ~1–2 giờ)
| Thành viên | File của bạn | Duyệt chính | Duyệt chéo (Test) | Tổng dòng |
|---|---|---:|---:|---:|
| **Dev1** | `phan_cong_Dev1.csv` | 136 | 46 | **182** |
| **Dev2** | `phan_cong_Dev2.csv` | 128 | 40 | **168** |
| **Dev3** | `phan_cong_Dev3.csv` | 102 | 45 | **147** |
| **Dev4** | `phan_cong_Dev4.csv` | 116 | 49 | **165** |
| **Dev5** | `phan_cong_Dev5.csv` | 88 | 30 | **118** |

Sau khi duyệt xong, gửi lại đúng file CSV của bạn cho Tech Lead (Dev 5) để tự động ghép vào bộ Gold v2 và tính chỉ số đồng thuận Cohen's κ.
