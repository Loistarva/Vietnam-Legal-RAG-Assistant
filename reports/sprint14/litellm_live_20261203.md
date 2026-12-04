# LiteLLM Proxy chạy live (FR6.3-AC8, NFR3.5) — 03/12/2026

Dữ liệu thô: `reports/sprint14/litellm_live_20261203.json`. Cách dựng proxy: `docs/operations/litellm_proxy.md`.

Máy: Windows 11, RTX 3050 Ti 4 GB, 16 GB RAM. Ollama `qwen2.5:7b` (primary) và `qwen2.5:3b` (fallback), Q4_K_M. Image `ghcr.io/berriai/litellm:v1.111.1`. 10 câu Dev30: 10 ID đầu theo thứ tự của `evaluation/manifests/dev_gold_30_manifest.json` (HN_001, 002, 004, 007, 009, 010, 013, 016, 017, 018), context dựng bằng `scripts/verify_qwen_live.py::build_context_payload`.

## Kết quả

| Bài | Kết quả | Ngưỡng |
| --- | --- | --- |
| `FR6.3-AC8`, provider `ollama/` | 8/10 cùng Gate và `evidence_indices`; HN_010 `[1]` → `[1, 5]`, HN_016 `[1]` → `[1, 4]`; không câu nào bị cắt | ≥ 9/10: **chưa đạt** |
| `FR6.3-AC8`, provider `ollama_chat/` | 10/10 cùng Gate PASS, cùng `evidence_indices`, cùng `done_reason = stop` | ≥ 9/10: **đạt** |
| `NFR3.5`, primary bị từ chối kết nối | 10/10 có câu trả lời, cả 10 gắn `fallback_status = "fallback"` (`ollama_chat/qwen2.5:3b`), Gate PASS, chậm nhất 13,2 s | 10/10: **đạt** |
| `NFR3.5`, primary treo | 3/3 có câu trả lời từ fallback sau 152–154 s, Gate PASS | 3/3, mỗi câu < 260 s: **đạt** |
| `NFR3.5-AC1` (`pytest -m live`) | pass | — |

## Lỗi tìm được và cách sửa (PR #81)

1. **Proxy không khởi động khi thiếu key.** Image 1.111.1 dừng ngay nếu `LITELLM_MASTER_KEY` rỗng, trong khi `docker-compose.yml` để rỗng mặc định. Giữ mặc định rỗng để `docker compose up -d` (chỉ Elasticsearch) vẫn chạy; thêm chú thích trong compose và runbook `docs/operations/litellm_proxy.md`.
2. **`fallback_status` sai trên mọi câu của primary.** Proxy trả alias `legal-rag-primary` trong body, nên client so với `qwen2.5:7b` và gắn `"fallback"`. Hệ quả: Answer Cache và Prompt Cache không bao giờ ghi khi đi qua proxy, log báo sai tầng. Client nay đọc header `x-litellm-model-name` và `x-litellm-attempted-fallbacks` (spec `FR6.3-AC1` đã sửa ở PR #79).
3. **Prompt lệch so với đường đã đo KPI.** Provider `ollama/` chèn `### User:` vào đầu prompt (HN_010: 2.732 token so với 2.729 của `QwenGateway`); `options` và `format` thì trùng. `ollama_chat/` gửi prompt thành một message `user` và cho đúng 2.729 token. Hai tầng chuyển sang `ollama_chat/`; `FR6.3-AC6` kiểm điều này.

## Lưu ý vận hành

- Primary treo thì mỗi câu chờ khoảng 150 s (timeout của primary) rồi mới sang fallback. Proxy không bỏ qua primary sau 3 lần treo liên tiếp trong lượt đo.
- Trên máy 4 GB, khi API đã nạp model embedding và reranker, Ollama có thể hết bộ nhớ lúc nạp `qwen2.5:7b` (log Ollama 13:43:41: `llama-server reported out-of-memory during startup`). Proxy chuyển sang `qwen2.5:3b` và câu trả lời không vào cache, đúng thiết kế; đi thẳng `QwenGateway` thì lượt đó là ERROR. Trước demo nên gọi một câu để nạp `7b` trước.
- Chưa đo: chất lượng tầng fallback trên Dev-45 (`reports/sprint14/litellm_dev.md` theo spec FR6.3 mục 6).
