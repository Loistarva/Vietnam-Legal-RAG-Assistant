# Smoke E2E live Đợt 1–3 và đo độ trễ thêm (03/12/2026)

Dữ liệu thô: `reports/sprint14/gd3_live_smoke_20261203.json` (`session_id` đã che). Kết quả LiteLLM: `reports/sprint14/litellm_live_20261203.md`.

## Smoke E2E qua API thật

Cấu hình: nhánh `feature/gd3-wave3-integrated` (gồm bản sửa LiteLLM của PR #81), Elasticsearch 9.5.3 (`bm25-e6-verified-20261101`), Qdrant embedded và kho 28 văn bản (`corpus_sha256` `7105c484…`), Production API qua LiteLLM Proxy, `LEGAL_RAG_CACHE=on`, phiên SQLite, `configs/api_limits.yaml` mặc định. Gọi bằng `TestClient` trên app thật (`create_app()` từ biến môi trường).

| Bước | Kết quả |
| --- | --- |
| `GET /health` | 200 |
| Hỏi "Nam phải đủ bao nhiêu tuổi thì được kết hôn?" lần đầu | SUCCESS, Gate PASS, 123 s (gồm nạp model). Ollama hết bộ nhớ khi nạp `7b`, proxy trả từ `3b` (`fallback`), Answer/Prompt Cache không ghi |
| Hỏi lại câu đó | SUCCESS, trúng Retrieval Cache, primary `7b`, 46 s; câu trả lời được ghi vào Answer Cache |
| NEG_DEV_019, lượt 1 | SUCCESS, Gate PASS: trả lời có điều kiện thay vì hỏi lại (nhãn tập câu âm là `clarification`) |
| Lượt 2 trong cùng phiên (bổ sung tuổi, tình trạng hôn nhân) | SUCCESS, Gate PASS, 79 s |
| `POST /sessions/lookup` (2 phiên), `POST /sessions/turns` | 200, đủ 2 phiên, đủ 2 lượt |
| `POST /ask/stream` câu đã cache, kèm `session_id` | 200, 0,28 s, sự kiện `status`, `status`, `final` |
| Gửi liên tục câu đã cache | 429 ở request thứ 21 trong 60 s, `Retry-After: 4`, `details[0].loc = ["rate_limit", "ip"]` |

Ghi chú:
- NEG_DEV_019 không được hỏi lại ở lượt 1. Đây là hành vi của model và chính sách hỏi lại, không phải lỗi nối Đợt 1–3; đo BO-04 trên 6 câu `insufficient_facts` thuộc Đợt 4 (spec FR7 mục 8).
- Index Qdrant embedded ở `data/indexes/` của repo chính được dựng từ kho khác (`9a72a35e…`); `DenseRetriever.verify_index` từ chối đúng. Lượt này dùng bản chép của index đúng kho.

## Độ trễ thêm (pipeline giả, không GPU)

`TestClient`, 1.000 request `/ask` mỗi cấu hình (bỏ 50 request khởi động), máy như trên.

| Chỉ số | Kết quả | Ngưỡng |
| --- | --- | --- |
| Rate limiter, đo trực tiếp `RateLimiter.enforce` (10.000 lần) | p95 0,12 ms | < 2 ms (NFR3.2 mục 7): đạt |
| Rate limiter, p95 cả request bật/tắt | 61,2 / 41,9 ms; p50 21,7 / 23,0 ms | chênh lệch là nhiễu đo (p50 khi bật thấp hơn khi tắt) |
| Phiên mới mỗi request (SQLite) | p95 34,6 ms so với 41,9 ms khi tắt phiên | < 50 ms: đạt |
| Nối tiếp phiên (tối đa 20 lượt) | p95 60,1 ms, thêm 18,1 ms | < 50 ms: đạt |
| Đọc lại phiên `turns` (50 phiên × 10 lượt, 200 lần) | p95 13,8 ms | < 200 ms (FR7 mục 8): đạt |

Spec FR7 mục 8 đo độ trễ thêm của phiên bằng 30 câu Dev30 qua API live. Với p95 live khoảng 100 s mỗi câu, chênh lệch 50 ms nằm trong nhiễu của LLM, nên bảng trên đo trên pipeline giả để tách riêng phần phiên.
