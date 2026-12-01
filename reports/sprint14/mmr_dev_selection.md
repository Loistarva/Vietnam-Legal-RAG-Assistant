# Đánh giá lưới λ cho MMR trên Dev-45 (FR3.2)

- Thời điểm (UTC): `2026-12-01T03:41:11.163468+00:00`
- Commit: `3414ee7d3f2be6ba9fd1671de3e834e5f4991978`
- Số câu Dev đánh giá: `45` (SHA-256 danh sách ID: `4d7169b74b2c6ebf61f54a1c3baa4cdff743b9128beeff1b235ca513b0cf0c9a`)
- Artifact nguồn: `retrieval/results/dev_hybrid_reranker.json` (SHA-256: `738a07c63bb4812bd3a2f9a5e6bb3a57fc5358515057def63d87fc6c2d764dc7`)
- Cấu hình: `rerank_output_k=10`, `max_evidence=5`, `threshold_config_version=conf_v2_20261201`

| λ | Strict Recall@5 | Parent Recall@5 | Avg Distinct Parents | Changed Queries | Abstained | Dropped Before MMR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1.0 | 0.6359 | 0.6481 | 3.5111 | 0 | 1 | 41 |
| 0.9 | 0.5375 | 0.5567 | 4.2667 | 22 | 1 | 41 |
| 0.8 | 0.5189 | 0.5382 | 4.3778 | 31 | 1 | 41 |
| 0.7 | 0.4867 | 0.5134 | 4.5778 | 37 | 1 | 41 |
| 0.6 | 0.4515 | 0.4745 | 4.6889 | 38 | 1 | 41 |
| 0.5 | 0.4515 | 0.4745 | 4.6889 | 39 | 1 | 41 |

## Kết luận chọn λ

- Khuyến nghị bật `mmr.enabled`: `False`
- Giá trị `lambda` chọn: `None`
- Lý do: No lambda < 1.0 matched baseline Recall@5 while increasing distinct parents.
