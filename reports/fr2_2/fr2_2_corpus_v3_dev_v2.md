# FR2.2 trên Corpus v3: bộ lọc văn bản trên Dev v2 Positive

Yêu cầu: SRS 2.4.0 `FR2.2`; feature spec FR2.2 mục 3.2 (quy tắc 2, phiên bản văn bản), `FR2.2-AC13`, `FR2.2-AC14`. Sinh bằng `python scripts/report_fr2_2_dev_v2.py`; không đọc Test v2.

- Thời điểm UTC: 2026-12-05T13:29:10+00:00
- Corpus: `corpus_20261204_4ae872b21b54` (`sha256:4ae872b21b54761678e0331a15a3e6625ef9be7c8a60a7420162a1029da46827`); danh mục `data/chunking_output_v3/document_versions_v3.json`; bảng bí danh `data/reference/document_aliases_v3.json`
- 300 câu Dev v2 Positive. Bộ lọc giữ Gold khi mọi văn bản Gold của câu nằm trong `document_ids`.
- Chỉ đo bộ trích, không chạy truy xuất: bộ lọc loại mất Gold thì truy xuất có lọc không thể tìm thấy Gold.

| `ambiguous_document_filter` | Câu có bộ lọc văn bản | Giữ Gold | Loại mất Gold | Không lọc | Lý do bỏ lọc |
|---|---:|---:|---:|---:|---|
| `true` | 4 | 1 | 3 | 296 | `filter_too_broad` 4 |
| `false` | 0 | 0 | 0 | 300 | `ambiguous_document` 4, `filter_too_broad` 4 |

## Câu có bộ lọc, `ambiguous_document_filter = true`

| ID | Quy tắc | `document_ids` | Gold | Phiên bản thêm | Giữ Gold |
|---|---:|---|---|---:|---|
| V2_DEV_POS_050 | 2 | `032026qh16`, `l_60_2014_qh13` | `401vbhnbtp` | 0 | **không** |
| V2_DEV_POS_129 | 2 | `121vbhnvpqh`, `2sl`, `l_22_2000_qh10`, `l_52_2014_qh13`, `vbpl_2798` | `352000qh10` | 1 | **không** |
| V2_DEV_POS_130 | 2 | `121vbhnvpqh`, `2sl`, `l_22_2000_qh10`, `l_52_2014_qh13`, `vbpl_2798` | `352000qh10` | 1 | **không** |
| V2_DEV_POS_041 | 2 | `121vbhnvpqh`, `2sl`, `l_22_2000_qh10`, `l_52_2014_qh13`, `vbpl_2798` | `121vbhnvpqh` | 1 | có |
