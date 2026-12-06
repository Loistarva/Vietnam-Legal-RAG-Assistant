# NFR2.2: độ trễ khi trúng cache qua API live (04/12/2026)

Spec: `docs/feature_specs/FR2.9-caches.md`, mục "6. Cách đo", dòng NFR2.2 (Dev30 hỏi hai lần qua API live, p95 phía client của lượt hai < 200 ms). Script: `scripts/measure_cache_latency.py`. Dữ liệu thô: `reports/sprint14/live_dev_20261204/cache_latency.json` (lần 1) và `reports/sprint14/live_dev_20261204/cache_hit_paced/cache_latency.json` (lần 2). File thô không chứa câu hỏi, câu trả lời hay `session_id`.

## Cấu hình

- Máy dev: Windows 11, RTX 3050 Ti 4 GB, 16 GB RAM (D-10).
- Nhánh `feature/gd3-wave4-live-dev` trên `349f4d3` (#89), cấu hình chạy đang active: Corpus v1 (28 văn bản, `corpus_sha256` `7105c484…`), Elasticsearch 9.5.3 index `bm25-e6-verified-20261101`, Qdrant embedded đúng kho, `reranking/confidence.yaml` `conf_v2_20261201`.
- API: `python -m api`, `LEGAL_RAG_CACHE=on` (backend bộ nhớ), phiên SQLite bật, rate limit theo `configs/api_limits.yaml` mặc định, `QwenGateway` gọi thẳng Ollama `qwen2.5:7b` (không qua LiteLLM proxy).
- Trước khi đo gửi một câu khởi động ngoài Dev30 để nạp model (lần nạp `7b` đầu tiên có thể hết bộ nhớ, xem `reports/sprint14/gd3_live_smoke_20261203.md`).
- 30 câu theo thứ tự `question_ids` của `evaluation/manifests/dev_gold_30_manifest.json`.

## Kết quả

| Lượt | Số câu | Lỗi | p50 client | p95 client | max client | p95 `timings.total_ms` |
| --- | --- | --- | --- | --- | --- | --- |
| Lần 1, lượt 1 (cache trống) | 30 | 0 | 31,7 s | 50,2 s | 55,2 s | 50,2 s |
| Lần 1, lượt 2 (gửi liên tục) | 30 | 10 (HTTP 429) | 17 ms | 38 ms | 53 ms | 29 ms |
| Lần 2, lượt 2 (giãn 3,5 s mỗi request) | 30 | 0 | 60 ms | **95 ms** | 98 ms | 60 ms |

**NFR2.2 đạt:** p95 phía client của lượt hai là 95 ms (< 200 ms), 30/30 câu trả về đúng trạng thái của lượt đầu (28 SUCCESS với Gate PASS, 2 ABSTAIN).

Ghi chú:
- Lượt 1 của lần 1: 28 SUCCESS (Gate PASS), HN_035 ABSTAIN `LOW_CONFIDENCE` (Confidence Filter), HN_297 ABSTAIN ở Gate (`grounding_status = ABSTAIN`).
- 10 lỗi ở lượt 2 của lần 1 là HTTP 429 của rate limiter (20 request/60 s mỗi IP, NFR3.2), đúng thiết kế: script gửi 30 request trong chưa đầy 1 giây. Lần 2 thêm `--interval 3.5` (thời gian chờ không tính vào số đo) và giữ nguyên cấu hình rate limit như khi chạy thật. Ở lần 2, cache đã có từ lần 1, nên cả hai lượt đều trúng cache; 6 request đầu của lượt 1 bị 429 vì cửa sổ 60 giây của lần 1 chưa hết, không ảnh hưởng lượt 2.
- p95 lần 2 (95 ms) cao hơn lần 1 (38 ms, tính cả 10 request bị 429 vốn trả về ngay); chưa tách nguyên nhân, cả hai đều dưới ngưỡng. Số dùng để kết luận là lần 2.
- `git_commit` trong file thô là `349f4d3`; script đo lúc chạy chưa commit (nằm trong commit của báo cáo này).
