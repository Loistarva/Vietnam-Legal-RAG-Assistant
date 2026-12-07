# Corpus v3 `corpus_20261204_4ae872b21b54`: lỗi đã biết (chuyển Dev 4)

Nguồn: rà Gold Benchmark v2 Test ngày 06/12/2026 (Claude rà, Dev 5 xác nhận). Ghi theo văn bản, không kèm câu
hỏi Test. Kho được khóa nguyên trạng cho lần chạy Test v2 chính thức; các lỗi dưới đây là giới hạn đã biết của
lần chạy đó và cần một release mới (stage → index → regress → approve → activate) để sửa.

## A. Metadata hiệu lực sai (ảnh hưởng bộ lọc `as_of_date`, ưu tiên cao)

| doc_key | Vấn đề |
|---|---|
| `106vbhnvpqh` (VBHN 19/05/2026) | Đã hợp nhất Luật 05/2026/QH16 hiệu lực 01/01/2027 (sửa Điều 5, 7, 10 khoản 2, 11, 19, 21, 22, 24, 26 khoản 1 điểm d, 30, 32–36, 38, 40–42, 45; bãi bỏ Điều 23, 29) nhưng `text_effective_from` 2026-05-19. Với as_of năm 2026, kho trả nội dung chưa có hiệu lực. |
| `02vbhnvpqh` (Luật Lý lịch tư pháp) | `effective_date` 2010-07-01, không có hết hiệu lực, nhưng nội dung đã theo Luật 107/2025/QH15 (hiệu lực 01/07/2026), ví dụ khoản 4 Điều 45, Điều 44. Bộ lọc để lọt văn bản này với as_of trước 07/2026. |
| `822020ndcp`, `1172024ndcp`, `6545vbhnbtp` | Bị Điều 92 Nghị định 109/2026/NĐ-CP (`1092026ndcp`) thay từ 18/05/2026 nhưng chưa có `expiry_date`; Điều 62 `6545vbhnbtp` trùng nội dung nên dễ bị truy hồi như văn bản còn hiệu lực. |
| `1232015ndcp` | Catalog ghi hết hiệu lực 2025-01-09, trong khi Nghị định 07/2025/NĐ-CP chỉ sửa đổi, bổ sung. Với as_of sau ngày này, kho loại nhầm các Điều còn hiệu lực (ví dụ khoản 1 Điều 7). |
| `2442016ttbtc` | Không có `expiry_date`; khoản 1 Điều 8 Thông tư 16/2025/TT-BTC thay thế từ 24/04/2025. |
| `132012qh13` | Bản gốc 2012, không phản ánh sửa đổi của Luật 56/2020/QH14 (Điều 2, 8–12, 15, 20–25, 31–33, 36, 41–44…). |
| `082007qh12` | Bản gốc 2007, chưa có sửa đổi của Luật 81/2025/QH15 (Điều 38–45, 54–56, 63, 68); Luật hết hiệu lực từ 01/07/2026 (khoản 2 Điều 37 Luật 102/2025/QH15). |
| `922008ndcp` | Từ 2026 không áp dụng với tương trợ tư pháp về dân sự (khoản 2 Điều 24 Nghị định 158/2026); cần kiểm `expiry_date`/phạm vi. |
| `282012ndcp` | Chương IV (Bảo trợ xã hội, Điều 15–23) được cho là đã bị Nghị định 20/2021/NĐ-CP thay; người rà dựa vào hiểu biết ngoài kho, cần tra văn bản. |
| `1002015qh13` Điều 186 | Nguyên văn 2015, chưa cập nhật khoản 37 Điều 1 Luật 12/2017/QH14. |
| `1252021ndcp` Điều 13, 17 | Nội dung gốc trước sửa đổi của Nghị định 76/2026/NĐ-CP. |
| `964vbhnbtp` | `text_effective_from` 2025-02-27 nhưng đã hợp nhất Thông tư 01/2025/TT-BTP hiệu lực 08/04/2025. |
| `1442017ndcp` | `validity_status` "Sửa đổi bổ sung" nhưng kho không có văn bản sửa đổi. |
| `09ttln` | `issue/effective_date` 1989-12-09; văn bản ký và hiệu lực ngày 10/12/1989. |

## B. Tách Khoản sai (Khoản sau dính vào chunk "Khoản 1"; chấm Citation cấp Khoản chỉ đúng ở cấp Điều)

`964vbhnbtp` Điều 2, 6, 10a, 13; `02vbhnvpqh` Điều 2, 3, 4, 26, 48; `115vbhnvpqh` Điều 49; `3350vbhnbtp` Điều 20;
`3489vbhnbtp` Điều 2–25 (mọi chunk gắn "Khoản 1"); `4449vbhnbng` Điều 9, 26; `401/VBHN-BTP` Điều 3, 24, 26;
`tvpl:113934` (Hiệp định VN–Pháp) Điều 2, 7, 9, 15, 17; `362013qh13` Điều 1 (mục sửa Điều 23, 30, 31 gộp vào chunk
"Khoản 6"; chunk "Khoản 3/4/5" thực ra là khoản của Điều 20 mới); `762026ndcp` Điều 5 (khoản bị gán thành "Điểm a/b");
`09ttln` (số mục lệch clause_ref); `122017qh14` Điều 1 (chỉ có khoản 37, không clause_ref); `01vbhnbyt` Điều 10.

## C. Thiếu nội dung

- `376qdbtp`: bộ tách bỏ Điều 1–4 của Quyết định vì trùng số Điều với Quy chế mẫu; nguồn đầy đủ ở
  `data/staging/corpus_v3_20261130/txt/376_qd_btp__tvpl221598.txt`.
- `112017qh14`: chỉ parse Điều 1, 2, 8, 9, 27, 31–33, 47, 48.
- `tvpl:113934`: thiếu Điều 11 và 25 (META ghi 28 Điều).
- `762026ndcp`: tách theo mục sửa đổi thành "Điều 1–14"; chunk Điều 14 lẫn "15. Trách nhiệm thi hành". Cần đối chiếu
  số Điều với bản gốc.

## D. Metadata khác

- `3262016nqubtvqh14`, `09ttln`: `issuing_body` ghi "Bộ Tài chính" (đúng: Ủy ban Thường vụ Quốc hội; liên ngành
  TANDTC–VKSNDTC–BTP–BTC).
- `163qdbtp`: `issue_date` 2026-01-16 muộn hơn `effective_date` 2026-01-15.
- `6545vbhnbtp` Điều 17a: breadcrumb ghi Mục 3 thay vì Mục 3a; tiêu đề Mục 3a dính cuối chunk Điều 17.
- Chunk khoản 3 Điều 3 Luật 88/2025 dính câu thông qua của Quốc hội và ký tự `|`.

## E. Nội dung cũ sau sắp xếp bộ máy 2025 (thông tin, không sửa kho)

`309qdbtp` Điều 1 và `4449vbhnbng` còn nhắc UBND cấp huyện, "thị trấn", Bộ/Phòng Lao động - Thương binh và Xã hội.
Văn bản vẫn đúng nguyên văn; mô hình cần nêu giới hạn này khi trích.
