# Đánh giá trích bộ lọc Metadata trên Dev-45 và Dev-270 (FR2.2)

- Thời điểm (UTC): `2026-12-01T05:37:42+00:00`
- Commit nền: `3414ee7d3f2be6ba9fd1671de3e834e5f4991978`
- Danh sách Dev-45: 45 câu `source_checked` ngoài 30 ID official (SHA-256: `4d7169b74b2c6ebf61f54a1c3baa4cdff743b9128beeff1b235ca513b0cf0c9a`)
- Kho đo live: `chunks.jsonl` (`7105c4840613…`, 28 văn bản / 2.322 chunk), Elasticsearch `bm25-e6-verified-20261101`, Qdrant `vietnam_legal_chunks` (`BAAI/bge-m3`), Cross-Encoder `BAAI/bge-reranker-v2-m3` (`rerank_output_k = 10`, `max_evidence = 5`)
- Cấu hình: `configs/metadata_extraction.yaml` (`extraction_version = metadata_extraction_v1`, `max_ids_per_field = 30`, `fallback_on_empty = true`)

## 1. Kết quả đo LIVE pre-filter (ES `terms` + Qdrant `MatchAny` + Reranker) trên Dev-45

| Tập con | Số câu lọc | Fallback `no_match` | Strict Recall@5 (baseline → pre-filter) | Parent Recall@5 (baseline → pre-filter) | MRR@5 (baseline → pre-filter) | Câu tăng / giữ nguyên / dịch MRR |
| --- | ---: | ---: | --- | --- | --- | --- |
| Dev-45 (các câu tạo bộ lọc) | 33 | 1 (3.0%) | **`0.6273 → 0.6485` (+0.0212)** | `0.7222 → 0.7222` | `0.6717 → 0.6717` | 3 tăng / 29 giữ nguyên / 1 dịch hạng trong Top-2 (`Strict 1.0 → 1.0`) |

### Chi tiết các câu thay đổi ở chế độ live pre-filter
- **`HN_130`** (`l_52_2014_qh13`): Strict Recall@5 **`0.20 → 0.40`** (MRR `0.3333 → 0.3333`)
- **`HN_275`** (`nq_01_2024_nq_hdtp`): Strict Recall@5 **`0.50 → 1.00`** (MRR `1.00 → 1.00`)
- **`HN_197`** (`nd_126_2014_nd_cp`): MRR@5 **`0.50 → 1.00`** (Strict `1.00 → 1.00`)
- **`HN_078`** (`l_52_2014_qh13`): MRR@5 `1.00 → 0.50` (Strict Recall@5 vẫn `1.00 → 1.00`)
- **`HN_056`** (`tt_02a_2015_tt_btp` tại `2017-03-01` — đã hết hiệu lực): kích hoạt đúng `fallback_on_empty = no_match`, giữ nguyên bộ lọc hiệu lực và truy xuất đúng Gold ở `tt_15_2015_tt_btp`.

## 2. Kết quả đối chiếu offline trên toàn bộ Dev-270

- Độ chính xác nhận diện văn bản từ câu hỏi: **100%** (0 câu lọc sai tên văn bản người dùng nêu; 10 câu so sánh nhiều văn bản được bỏ qua đúng `multiple_documents`).
- Xấp xỉ post-filter trên `retrieval/results/dev_hybrid_reranker.json` (`n = 42` câu có bộ lọc & có Gold): Strict Recall@5 `0.6714 → 0.6714`, Parent Recall@5 `0.7817 → 0.7817`.
- Ghi nhận biên hiệu lực: 8 câu `HN_208..231` hỏi *"theo Nghị định 126/2014/NĐ-CP"* cho thủ tục hộ tịch đã chuyển sang `nd_123_2015_nd_cp` (ở cả baseline lẫn pre-filter đều có Strict Recall@5 = 0.00).

## 3. Kết luận (FR2.2 mục 6)

- **Đạt đầy đủ ngưỡng bật mặc định:** Độ chính xác trích 100% (0 câu lọc sai văn bản), live **Strict Recall@5 tăng +2.12%** (`0.6273 → 0.6485`), Parent Recall@5 và MRR@5 không giảm.
- **Quyết định:** Bật **`configs/metadata_extraction.yaml::enabled: true`** cho API/CLI (chạy lô official vẫn khóa tắt theo FR2.2 mục 3.6).
