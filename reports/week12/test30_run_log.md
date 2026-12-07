# Nhật ký lượt chạy Test 30 – Sprint 12 (Dev 5, S12-D5.3)

Tiếp nối [nhật ký Sprint 11](../week11/test30_run_log.md). Theo D-12 (SRS 2.1.3, mục 8 "Quyết định kiến trúc"): KPI BO-02, BO-03 kết luận trên Test 30, mỗi bộ prompt, model, ngưỡng đã đóng băng chỉ chạy Test 30 một lần. File này chỉ thêm dòng mới, không sửa dòng cũ.

| Ngày | Task | Tập | Quyết định | Lý do / căn cứ | Ảnh hưởng tới file cũ |
| --- | --- | --- | --- | --- | --- |
| 28/11/2026 | S12-D5.3 | Test 30 (`docs/test_gold_freeze.json`, 30 ID, sha256 `59a9cdf0…8811`) | **RUN**, một lượt A và một lượt B | Đủ ba điều kiện còn thiếu ở Sprint 11: (1) `model_gateway/run_metadata.py` (D3.4) đã có trên `testing`; (2) S12-DEC-01 chốt prompt v1.2 (`v1.2_zero_shot` cho A, `v1.2_controlled_rag` cho B, hash B `5a19fe70…5940`), không dùng v1.3; (3) Top-50 Test 30 của Dev 4 (PR #67, `evaluation/results/precompute/test30_s12_001/`) VERIFY PASSED. Kiểm trước khi chạy ở mục "Kiểm trước lượt chạy". | Không file nào trong `evaluation/results/dev/` hay `evaluation/results/precompute/` bị sửa |
| 28/11/2026 | S12-D5.3 | Test 30, Run B | **DONE**, 30/30 bản ghi, 0 lỗi | Commit chạy `652a907`, working tree sạch, HEAD đã push. 29 PASS, 1 ABSTAIN (HN_036, dừng ở ngưỡng confidence trước LLM), 0 FAIL, 0 NEEDS_CLARIFICATION, 0 truncated. Kết quả ở `evaluation/results/test/20261128_controlled_rag_qwen25_test30/`, commit `1d21278` | Không |
| 28/11/2026 | S12-D5.3 | Test 30, Run A | **DONE**, 30/30 bản ghi, 0 lỗi | Commit chạy `1d21278` (chỉ thêm kết quả Run B so với `652a907`), working tree sạch. `done_reason` stop 30/30, 0 truncated. Kết quả ở `evaluation/results/test/20261128_zero_shot_qwen25_test30/`, commit `d0d4039` | Không |

## Kết quả vận hành (FR9.4-AC1, NFR1.2-AC1, NFR1.3-AC1)

Tính lại từ file đã lưu bằng `scripts/test30_ops_metrics.py`, số đầy đủ ở [test30_ops_metrics.json](test30/test30_ops_metrics.json). Đây không phải KPI chất lượng: BO-02, BO-03 chỉ kết luận sau chấm mù.

| Chỉ số | Run B (29 câu có gọi model) | Run A (30 câu) |
| --- | --- | --- |
| Latency tổng p50 / p95 | 36,7 s / 56,3 s | 25,0 s / 51,7 s |
| Latency tổng p50 / p95, bỏ câu đầu | 35,0 s / 53,9 s (loại HN_005, xem dưới) | không loại |
| Theo stage, p50 / p95 | prompt_eval 2,8 s / 4,3 s; eval 29,9 s / 50,1 s; load 14 ms / 50 ms; TTFT model 2,8 s / 4,4 s; retrieval null (precomputed, không đo lại) | không có retrieval |
| Token vào / ra trung bình | 2.424 / 245 | 633 / 189 |
| Chi phí mỗi câu | 0 USD (Qwen2.5 7B local qua Ollama, không có phí API) | 0 USD |
| Temporal Violation Rate | 0 trên 145 evidence Top-5 đưa vào prompt, 0 trên 66 citation (`retrieval.temporal.is_effective_at`, không chunk nào thiếu ngày) | không áp dụng (không có evidence) |
| Ký tự CJK (`count_cjk_chars` của Gate) | 0 trên 30 câu trả lời | 0 trên 30 câu trả lời |

HN_005 (câu đầu của Run B) có `latency_ms` 167,3 s trong khi Ollama chỉ báo eval 44,3 s, load 85 ms. Chênh khoảng 123 s khớp với một lần timeout 120 s rồi retry (`max_retries: 1`), nhưng gateway không ghi số lần thử nên không xác nhận được từ bản ghi. Câu này vẫn giữ trong kết quả; dòng "bỏ câu đầu" chỉ để đọc latency.

## Provenance NFR4.2 và bàn giao

- Manifest của runner: `run_manifest.json` (B, `d4.6.run_manifest.v2`) và `20261128_zero_shot_qwen25_test30_manifest.json` (A, `run_a.zero_shot.v1`).
- Manifest theo validator D3.4 (`d3.4.run_manifest.v1`): [run B](test30/test30_run_b_nfr42_manifest.json), [run A](test30/test30_run_a_nfr42_manifest.json), dựng bằng `scripts/test30_nfr42_manifest.py`. Git branch/SHA/trạng thái sạch lấy từ manifest của từng lượt; hash input tính lại trên commit kết quả (input không đổi). `validate_run_manifest(official=True)`: 0 lỗi cho cả hai ([kết quả](test30/test30_nfr42_validation.json)).
- Checksum raw: [checksums.sha256](test30/checksums.sha256).
- Raw JSONL có nhãn A/B chỉ giao cho reviewer độc lập làm phiếu (không giao cho Dev 2, Dev 4). Dev 5 không làm phiếu và không chấm.
- Cấu hình hash trong manifest runner B tính trên byte thô (`retrieval_config_sha256` `31f1b932…`, `rerank_config_sha256` `38d109b5…`); freeze dùng hash sau khi chuẩn hóa LF (`08df4180…`, `b99cf731…`) và `verify_test_run` đã PASS trên commit chạy.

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

## Kiểm nhận Dev 4 sau merge (29/11/2026)

PR #73 đã đưa kết quả vào nhánh Dev 4 tại `e7c4ac79`. `scripts/check_test30_handoff.py` kiểm chỉ đọc, không gọi model hoặc in câu trả lời; kết quả tại [dev4_acceptance.json](test30/dev4_acceptance.json). Hai lượt đủ ID/ngày/câu hỏi theo freeze, 0 truncated, manifest official hợp lệ, input không đổi từ commit chạy; hash artifact precomputed khớp producer receipt và manifest runner B.

Phát hiện checkout Windows tự đổi EOL của JSONL/manifest A làm lệch raw checksum. `.gitattributes` nay khóa JSONL và manifest A LF, manifest runner B CRLF; checkout được phục hồi đúng SHA-256 gốc chỉ bằng EOL, không sửa nội dung JSON/checksums gốc. Không có lượt sinh lại.

Receipt ghi rõ giới hạn trace lịch sử: 30/30 trace B thiếu version/filter, 150/150 candidate thiếu metadata theo FR2.11-AC1. Manifest và precompute có provenance để đối chiếu nhưng không thay trường thiếu trong trace. Kết luận hiện tại là **ARTIFACTS_VERIFIED_NOT_QUALITY_SIGNOFF**; chấm mù Test 30, review độc lập Router và kiểm nhận contract/giới hạn trace vẫn đang chờ người phụ trách. Xem [handoff Dev 4](dev4_handoff.md) để tiếp tục.
