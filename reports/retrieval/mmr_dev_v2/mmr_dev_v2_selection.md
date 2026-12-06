# Đánh giá lưới λ cho MMR trên Dev v2 Positive (FR3.2)

- Thời điểm (UTC) `2026-12-06T03:17:57.622358+00:00`
- Commit `53fa5511f747d713399e8f41c1690814f61e860e`
- Số câu Dev v2 được đánh giá: 300 (SHA-256 danh sách ID: `b43d2c8c572eb3e572befc216b0860fa53dc6e982bf182fdb5e4d9075396a564`)
- Tệp nguồn `reports/retrieval/mmr_dev_v2/dev_v2_rerank_top10.jsonl` (SHA-256: `0de248f05f178b9e1da70e89dc350b3a25277642d32dbd626bb87047cbb1acb6`)
- Cấu hình `rerank_output_k=10`, `max_evidence=5`, `threshold_config_version=conf_v3_20261204`

| λ | Recall@5 trích dẫn | Recall@5 văn bản | Số đoạn cha khác nhau trung bình | Số câu đổi bằng chứng | Số câu từ chối | Số kết quả bị loại trước MMR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1.0 | 0.8369 | 0.8922 | 4.1533 | 0 | 3 | 106 |
| 0.9 | 0.8494 | 0.9089 | 4.5067 | 135 | 3 | 106 |
| 0.8 | 0.8511 | 0.9139 | 4.6467 | 196 | 3 | 106 |
| 0.7 | 0.8428 | 0.9122 | 4.7400 | 228 | 3 | 106 |
| 0.6 | 0.8428 | 0.9156 | 4.8200 | 250 | 3 | 106 |
| 0.5 | 0.8478 | 0.9189 | 4.8700 | 266 | 3 | 106 |

## Recall@5 trích dẫn theo nhóm lĩnh vực

| λ | Nhóm lĩnh vực | Recall@5 trích dẫn |
| --- | --- | ---: |
| 1.0 | G1_hngd_hotich | 0.7920 |
| 1.0 | G2_hanh_chinh_tu_phap | 0.9315 |
| 1.0 | G3_dan_su_lien_quan | 0.8035 |
| 0.9 | G1_hngd_hotich | 0.8075 |
| 0.9 | G2_hanh_chinh_tu_phap | 0.9241 |
| 0.9 | G3_dan_su_lien_quan | 0.8333 |
| 0.8 | G1_hngd_hotich | 0.8152 |
| 0.8 | G2_hanh_chinh_tu_phap | 0.9278 |
| 0.8 | G3_dan_su_lien_quan | 0.8230 |
| 0.7 | G1_hngd_hotich | 0.8036 |
| 0.7 | G2_hanh_chinh_tu_phap | 0.9167 |
| 0.7 | G3_dan_su_lien_quan | 0.8230 |
| 0.6 | G1_hngd_hotich | 0.8114 |
| 0.6 | G2_hanh_chinh_tu_phap | 0.9167 |
| 0.6 | G3_dan_su_lien_quan | 0.8107 |
| 0.5 | G1_hngd_hotich | 0.8152 |
| 0.5 | G2_hanh_chinh_tu_phap | 0.9222 |
| 0.5 | G3_dan_su_lien_quan | 0.8169 |

## Kết luận chọn λ

Khuyến nghị `mmr.enabled=true` với λ = 0.8. Giá trị này đạt Recall@5 trích dẫn cao nhất trong các phương án đạt ngưỡng. Khi bằng điểm, chọn λ lớn hơn.
