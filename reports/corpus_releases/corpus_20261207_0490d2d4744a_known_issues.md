# Corpus v3 `corpus_20261207_0490d2d4744a`: vá hiệu lực Nghị quyết 02/2000/NQ-HĐTP

Release trước: `corpus_20261204_4ae872b21b54`. Quyết định và ký duyệt: Dev 5 (tech lead), 07/12/2026. Báo cáo
release: [corpus_20261207_0490d2d4744a.md](corpus_20261207_0490d2d4744a.md).

## Lỗi được sửa

Corpus v3 ghi Nghị quyết 02/2000/NQ-HĐTP (`022000nqhdtp`, hướng dẫn Luật Hôn nhân và gia đình 2000) là "Còn hiệu
lực", không có ngày hết hiệu lực. Luật Hôn nhân và gia đình 2000 (`222000qh10`) hết hiệu lực từ 01/01/2015 theo
khoản 1 Điều 132 Luật Hôn nhân và gia đình 2014 (52/2014/QH13); kho đã ghi đúng ngày này cho chính Luật 2000, nhưng
chưa ghi cho Nghị quyết hướng dẫn nó.

Hậu quả: với `as_of_date` sau 2015, bộ lọc hiệu lực vẫn cho Nghị quyết này vào bằng chứng. Ở câu hỏi về tuổi kết
hôn, bằng chứng có cả đoạn "Điều kiện kết hôn (Điều 9)" của Luật 2000; tùy thứ tự bằng chứng và mô hình, câu trả lời
có lúc đúng tuổi nhưng ghi "Điều 9" thay cho Điều 8 Luật 2014. Grounding Gate chỉ kiểm trích dẫn có nằm trong bằng
chứng, không kiểm hiệu lực, nên không chặn được lỗi này.

## Cách sửa

- Quyết định ghi trong [corpus_v3_validity_overrides.json](../../data/reference/corpus_v3_validity_overrides.json):
  `022000nqhdtp` hết hiệu lực toàn bộ từ 01/01/2015, kèm căn cứ (`l_52_2014_qh13_art_132_clause_1`).
- [patch_corpus_v3_validity.py](../../scripts/patch_corpus_v3_validity.py) chép kho cũ sang
  `data/chunking_output_v3/release_20261207/` và chỉ sửa trường hiệu lực của văn bản trong danh sách: 43 chunk
  (`validity_status`, `source_status`, `metadata.effective_to`), parent (`metadata.effective_to`), registry
  (`expiry_date`), số đếm trong `chunking_report.json` và dòng tương ứng trong
  `data/staging/corpus_v3_20261130/corpus_final_manifest.csv`. Script tự kiểm mọi trường khác giữ nguyên; kết quả ở
  [validity_patch_report.json](../../data/chunking_output_v3/release_20261207/validity_patch_report.json).
- Lời văn, `embed_text_raw` và `chunk_id` không đổi nên vector BGE-M3 được dùng lại; payload Qdrant và chỉ mục
  BM25 được dựng lại từ kho mới (`bm25-0490d2d4744a`, `vietnam_legal_chunks_0490d2d4744a`).
- Chunk và parent không nằm trong git; CI tải bản nén theo
  [chunks_asset.json](../../data/chunking_output_v3/release_20261207/chunks_asset.json) (GitHub Release
  `corpus-v3-chunks-0490d2d4744a`, SHA-256 ghi trong file).

## Kiểm tra

Hồi quy release (pytest đầy đủ, kiểm neo gold, truy hồi Dev v2): đạt. Để tách ảnh hưởng của bản vá, chạy lại Dev v2
trên kho cũ với cùng mã nguồn
([baseline_4ae872b21b54_same_code](corpus_20261207_0490d2d4744a_dev_v2/baseline_4ae872b21b54_same_code/)):

| Dev v2 (sau rerank) | Kho cũ, cùng mã | Kho mới |
| --- | --- | --- |
| Positive Cit-Recall@5 | 0,8436 | 0,8436 |
| Positive Cit-MRR@10 | 0,8607 | 0,8615 |
| Positive Doc-Recall@5 | 0,9022 | 0,9022 |
| Negative bị từ chối | 32/60 | 32/60 |

4/300 câu Positive đổi top-5 (`V2_DEV_POS_001`, `002`, `042`, `294`): ba câu không còn Nghị quyết 02/2000 trong
top-5, `V2_DEV_POS_001` lên hạng (MRR 0,25 → 0,5), không câu nào giảm Recall.

Tỷ lệ Negative bị từ chối 53,3% thấp hơn số ghi ngày 04/12 cho kho cũ (70%), nhưng kho cũ chạy với mã hiện tại cũng
chỉ 32/60, nên mức giảm đến từ thay đổi mã sau 04/12, không phải từ bản vá. Theo dõi chung với BO-04.

Chạy thử API (chuỗi LiteLLM Gemini → Qwen 7B → Qwen 3B) trên kho mới ngày 07/12:

- 7 câu hỏi tuổi kết hôn (gồm cách hỏi trong ảnh chụp lỗi, câu có chèn lệnh, câu ghép nội dung ngoài phạm vi): đều
  trả lời đúng theo Điều 8 Luật 2014, không còn Nghị quyết 02/2000 trong bằng chứng.
- Câu hỏi tuổi kết hôn với thời điểm năm 2010: dùng đúng Điều 9 Luật 2000 và Nghị quyết 02/2000.
- 12 câu demo trong [runbook demo](../../docs/demo_runbook.md): đúng kết quả mong đợi, 2,9–4,4 s mỗi câu.

## Ảnh hưởng tới số đã công bố

- Test v2 official (06/12) và Run B chạy trên `corpus_20261204_4ae872b21b54`; không chạy lại, số giữ nguyên và
  gắn với kho cũ.
- `V2_TEST_POS_039` có gold duy nhất là Nghị quyết 02/2000 và `as_of_date` 2026-12-01. Trên kho mới, bộ lọc hiệu lực
  loại văn bản này ở ngày đó, nên nếu chạy lại Test v2 câu này sẽ không truy hồi được gold. Bộ Test đã khóa và đã
  dùng, không sửa; ghi chú khi so sánh.

## Lỗi còn lại

Bản vá chỉ sửa một văn bản. Mọi lỗi ở
[lỗi đã biết của corpus_20261204_4ae872b21b54](corpus_20261204_4ae872b21b54_known_issues.md) vẫn còn, cần release
riêng của Dev 4.
