# Đánh giá trích bộ lọc Metadata trên Dev-45 và Dev-270 (FR2.2)

- Thời điểm (UTC): `2026-12-01T03:45:00+00:00`
- Commit: `3414ee7d3f2be6ba9fd1671de3e834e5f4991978`
- Artifact nguồn (xấp xỉ `post_filter_precomputed`): `retrieval/results/dev_hybrid_reranker.json`
- Danh sách Dev-45: 45 câu `source_checked` ngoài 30 ID official (SHA-256: `4d7169b74b2c6ebf61f54a1c3baa4cdff743b9128beeff1b235ca513b0cf0c9a`)
- Cấu hình thử nghiệm: `configs/metadata_extraction.yaml` (`extraction_version = metadata_extraction_v1`, `max_ids_per_field = 30`, `fallback_on_empty = true`)

## 1. Kết quả đo offline (xấp xỉ post-filter)

| Tập dữ liệu | Tổng số câu | Số câu tạo bộ lọc (có Gold) | Quy tắc khớp | Bỏ qua (`skipped`) | Fallback `no_match` | Strict Recall@5 (baseline → post-filter) | Parent Recall@5 (baseline → post-filter) |
| --- | ---: | ---: | --- | --- | ---: | --- | --- |
| Dev-45 (non-official) | 45 | 33 | Quy tắc 1: 33, Quy tắc 3: 1 | `multiple_documents`: 1 | 3 | `0.6273 → 0.6273` | `0.7222 → 0.7222` |
| Toàn bộ Dev-270 | 270 | 42 (có Gold) | Quy tắc 1: 210, Quy tắc 2: 1, Quy tắc 3: 10, Quy tắc 5: 5 | `multiple_documents`: 10 | 3 | `0.6714 → 0.6714` | `0.7817 → 0.7817` |

## 2. Phân tích độ chính xác trích và phát hiện biên hiệu lực

- **Độ chính xác nhận diện văn bản từ câu hỏi:** `100%` (0 câu trích sai tên văn bản người dùng nêu; 10 câu so sánh nhiều văn bản đều bỏ qua đúng qua `multiple_documents`).
- **9 câu có văn bản được hỏi khác văn bản Gold (đều do thay thế hiệu lực theo thời gian, không phải lỗi trích):**
  - `HN_056` (*"Ngày 01/03/2017, Thông tư 02a/2015/TT-BTP đã hết hiệu lực chưa?"*): `tt_02a_2015_tt_btp` hết hiệu lực tại 2017-03-01 → nhánh `fallback_on_empty` chạy đúng, lấy được Gold ở `tt_15_2015_tt_btp` (`Strict Recall@5: 1.00 → 1.00`).
  - 8 câu `HN_208`, `HN_210`, `HN_215`, `HN_219`, `HN_220`, `HN_221`, `HN_230`, `HN_231`: hỏi rõ *"theo Nghị định 126/2014/NĐ-CP"* cho các thủ tục hộ tịch đã chuyển sang `nd_123_2015_nd_cp` (trong khi các điều khác của `nd_126_2014_nd_cp` vẫn còn hiệu lực tại 2026). Khi chạy pre-filter cứng trên ES/Qdrant, các câu dạng thay thế một phần (partial repeal) có thể không rỗng và không kích hoạt `fallback_on_empty`.

## 3. Khuyến nghị bật cờ `configs/metadata_extraction.yaml::enabled`

- **Quyết định hiện tại:** Giữ `enabled: false` trên bản kho 28 văn bản cho tới khi bật Docker (Elasticsearch + Qdrant) chạy đo live `Recall@5` / `MRR@5` đúng theo mục 6 của `FR2.2-metadata-filter-extraction.md` và bổ sung đánh giá khi mở rộng lên Corpus v3 (580+ văn bản — nơi bộ lọc metadata mang lại lợi ích thu hẹp không gian tìm kiếm lớn nhất).
