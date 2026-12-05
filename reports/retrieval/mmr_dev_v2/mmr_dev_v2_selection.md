# Đánh giá lưới λ cho MMR trên Dev v2 Positive (FR3.2)

- Thời điểm (UTC) `2026-12-04T08:11:30.564912+00:00`
- Commit `6590249a389d32e95f8d86821dcfaba4e18b09ab`
- Số câu Dev v2 được đánh giá: 300 (SHA-256 danh sách ID: `b43d2c8c572eb3e572befc216b0860fa53dc6e982bf182fdb5e4d9075396a564`)
- Tệp nguồn `reports/retrieval/mmr_dev_v2/dev_v2_rerank_top10.jsonl` (SHA-256: `f89ee146504f9ef43f4f04f8f053f22927c95061cbf49d01ddcc7ee19ed45b5c`)
- Cấu hình `rerank_output_k=10`, `max_evidence=5`, `threshold_config_version=conf_v3_20261204`

| λ | Recall@5 trích dẫn | Recall@5 văn bản | Số đoạn cha khác nhau trung bình | Số câu đổi bằng chứng | Số câu từ chối | Số kết quả bị loại trước MMR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1.0 | 0.8336 | 0.8900 | 4.1567 | 0 | 3 | 106 |
| 0.9 | 0.8503 | 0.9067 | 4.5067 | 135 | 3 | 106 |
| 0.8 | 0.8519 | 0.9117 | 4.6467 | 196 | 3 | 106 |
| 0.7 | 0.8436 | 0.9100 | 4.7400 | 228 | 3 | 106 |
| 0.6 | 0.8436 | 0.9133 | 4.8200 | 250 | 3 | 106 |
| 0.5 | 0.8486 | 0.9167 | 4.8700 | 266 | 3 | 106 |

## Recall@5 trích dẫn theo nhóm lĩnh vực

| λ | Nhóm lĩnh vực | Recall@5 trích dẫn |
| --- | --- | ---: |
| 1.0 | G1_hngd_hotich | 0.7910 |
| 1.0 | G2_hanh_chinh_tu_phap | 0.9259 |
| 1.0 | G3_dan_su_lien_quan | 0.7990 |
| 0.9 | G1_hngd_hotich | 0.8141 |
| 0.9 | G2_hanh_chinh_tu_phap | 0.9204 |
| 0.9 | G3_dan_su_lien_quan | 0.8302 |
| 0.8 | G1_hngd_hotich | 0.8218 |
| 0.8 | G2_hanh_chinh_tu_phap | 0.9241 |
| 0.8 | G3_dan_su_lien_quan | 0.8198 |
| 0.7 | G1_hngd_hotich | 0.8103 |
| 0.7 | G2_hanh_chinh_tu_phap | 0.9130 |
| 0.7 | G3_dan_su_lien_quan | 0.8198 |
| 0.6 | G1_hngd_hotich | 0.8179 |
| 0.6 | G2_hanh_chinh_tu_phap | 0.9130 |
| 0.6 | G3_dan_su_lien_quan | 0.8073 |
| 0.5 | G1_hngd_hotich | 0.8218 |
| 0.5 | G2_hanh_chinh_tu_phap | 0.9185 |
| 0.5 | G3_dan_su_lien_quan | 0.8135 |

## Kết luận chọn λ

Khuyến nghị `mmr.enabled=true` với λ = 0.8. Giá trị này đạt Recall@5 trích dẫn cao nhất trong các phương án đạt ngưỡng. Khi bằng điểm, chọn λ lớn hơn.
