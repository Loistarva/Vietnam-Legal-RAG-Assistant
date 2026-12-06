# Chất lượng tầng fallback `qwen2.5:3b` trên Dev-45 (04/12/2026)

Spec: `docs/feature_specs/FR6.3-model-router-fallback.md`, mục "6. Cách đo", dòng "Chất lượng tầng fallback" (Gate PASS rate, câu không phải tiếng Việt, Citation Precision; ghi lại, không có ngưỡng). Phần cơ chế chuyển tầng qua LiteLLM Proxy đã đo ở `reports/sprint14/litellm_live_20261203.md`.

Script: `scripts/run_fallback_tier_dev.py`. Dữ liệu thô: `reports/sprint14/live_dev_20261204/fallback_dev45_3b/` và `.../fallback_dev45_7b/` (`results.jsonl`, `run_manifest.json`, `summary.json`).

## Cách đo

- 45 câu Dev-45 (`query_ids` của `reports/sprint14/mmr_dev_selection.json`), Gold cấp Khoản từ `data/benchmark/ground_truth.json`.
- Run B precomputed: artifact `retrieval/results/dev_hybrid_reranker.json`, cùng prompt, `num_ctx`, `temperature`, `seed` như đường đo KPI; chỉ đổi tên model Ollama. Gọi thẳng Ollama, không qua proxy, để đo riêng chất lượng của model tầng fallback.
- Chỉ số tính bằng `evaluation.metrics.evaluate_answer_run(run="B")`.
- Máy: RTX 3050 Ti 4 GB, 16 GB RAM. Digest: `qwen2.5:3b` `357c53fb…`, `qwen2.5:7b` `845dbda0…`.

## Kết quả

| Chỉ số | `qwen2.5:7b` (primary) | `qwen2.5:3b` (fallback) |
| --- | --- | --- |
| Gate PASS | 42/45 (93,3%) | 44/45 (97,8%) |
| ABSTAIN | 2 do model tự từ chối, 1 `LOW_CONFIDENCE` | 1 `LOW_CONFIDENCE` |
| Câu không phải tiếng Việt | 0 | 0 |
| Citation Precision | 0,678 | 0,629 |
| Citation Recall | 0,589 | 0,538 |
| Thời gian mỗi câu p50 / p95 | 32,6 s / 49,5 s | 3,5 s / 7,8 s |
| Lỗi (ERROR) | 0 | 0 |

## Nhận xét

- Tầng fallback trả lời được và qua Gate, không lẫn ngôn ngữ khác, nhanh hơn khoảng 9 lần.
- Trích dẫn kém hơn: Precision thấp hơn 0,049 và Recall thấp hơn 0,051. `3b` cũng ít tự từ chối hơn (2 câu `7b` từ chối thì `3b` trả lời và qua Gate), nên Gate PASS cao hơn không có nghĩa là trả lời tốt hơn.
- Thiết kế hiện tại giữ đúng mức rủi ro này: câu trả lời từ tầng fallback mang `fallback_status = "fallback"`, không vào Answer Cache hay Prompt Cache (FR6.3, FR2.9). Không cần đổi gì; nếu muốn báo cho người dùng biết câu trả lời đến từ model dự phòng thì đó là việc của UI, ngoài phạm vi đợt này.
- Số đo trên Dev, Gold Dev-45 đã duyệt; không dùng để kết luận KPI.
