# Nhật ký lượt chạy Test 30 – Sprint 12 (Dev 5, S12-D5.3)

Tiếp nối [nhật ký Sprint 11](../week11/test30_run_log.md). Theo D-12 (SRS 2.1.3, mục 8 "Quyết định kiến trúc"): KPI BO-02, BO-03 kết luận trên Test 30, mỗi bộ prompt, model, ngưỡng đã đóng băng chỉ chạy Test 30 một lần. File này chỉ thêm dòng mới, không sửa dòng cũ.

| Ngày | Task | Tập | Quyết định | Lý do / căn cứ | Ảnh hưởng tới file cũ |
| --- | --- | --- | --- | --- | --- |
| 28/11/2026 | S12-D5.3 | Test 30 (`docs/test_gold_freeze.json`, 30 ID, sha256 `59a9cdf0…8811`) | **RUN**, một lượt A và một lượt B | Đủ ba điều kiện còn thiếu ở Sprint 11: (1) `model_gateway/run_metadata.py` (D3.4) đã có trên `testing`; (2) S12-DEC-01 chốt prompt v1.2 (`v1.2_zero_shot` cho A, `v1.2_controlled_rag` cho B, hash B `5a19fe70…5940`), không dùng v1.3; (3) Top-50 Test 30 của Dev 4 (PR #67, `evaluation/results/precompute/test30_s12_001/`) VERIFY PASSED. Kiểm trước khi chạy ở mục "Kiểm trước lượt chạy". | Không file nào trong `evaluation/results/dev/` hay `evaluation/results/precompute/` bị sửa |

## Kiểm trước lượt chạy (28/11/2026, `testing` 4b56f3c)

| Mục | Kết quả |
| --- | --- |
| `evaluation/test_run_freeze.py` `verify_test_run` (câu hỏi, Gold, corpus, `retrieval/config.yaml`, `reranking/config.yaml`) | PASS, commit khóa `4b56f3cb` |
| Corpus `data/chunking_output/chunks.jsonl` | `7105c484…b023`, khớp `docs/test_run_config_freeze.json` |
| `scripts/precompute_test30_retrieval.py verify` | VERIFY PASSED |
| `PrecomputedRerankedSource` qua `build_pipeline(precomputed=…)`, generator giả (không gọi Qwen) | 30/30 ID nạp đúng câu hỏi và `as_of_date`, không lỗi; 29 câu tới bước sinh, 1 câu dừng ở ngưỡng confidence trước LLM |
| `scripts/run_rag_batch.py --prepare-only --allow-test-split` | 30/30 READY; không có `--allow-test-split` thì từ chối |
| ID chạy | `evaluation/rubrics/test30_ids_v1.txt` (30 ID theo thứ tự freeze, LF), sha256 `0b44b8a1…0642` |
| Gateway `model_gateway/config/local_qwen.yaml` | `f9dbe5c6…80bf`; so với lượt Dev30 v1.2 (`b183b8b3…`) chỉ thêm `config_version: "local_qwen_v1.1"`, tham số sinh giữ nguyên (temperature 0, repeat_penalty 1.0, num_predict 1024, cache tắt, fallback khóa) |
| Ollama | `qwen2.5:7b` digest `845dbda0…`, cùng digest lượt Dev30; Ollama 0.40.19 (Dev30 chạy 0.40.16) |
| Sinh lại (FR5.6) | Tắt: batch ghi `regeneration_enabled: false`, `run_rag` không bật regeneration |

## Thứ tự chạy

1. Run B: `RAG_PRECOMPUTED=evaluation/results/precompute/test30_s12_001/reranked.json`, `scripts/run_rag_batch.py --input evaluation/rubrics/test30_ids_v1.txt --benchmark data/benchmark/queries_test.json --allow-test-split --require-clean-checkout --output-dir evaluation/results/test/20261128_controlled_rag_qwen25_test30`.
2. Commit + push kết quả Run B, để Run A cũng chạy trên working tree sạch.
3. Run A: `evaluation.zero_shot.run_benchmark(data/benchmark/queries_test.json, evaluation/results/test/20261128_zero_shot_qwen25_test30/20261128_zero_shot_qwen25_test30.jsonl, split="test")`.

Không chạy lại để chọn kết quả tốt hơn. Lỗi hạ tầng giữa chừng (Ollama dừng, timeout) được ghi thành dòng mới trong file này trước khi quyết định bất cứ việc gì tiếp theo.
