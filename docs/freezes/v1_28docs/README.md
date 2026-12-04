# Test 30 Freeze v1 (28 văn bản — hồ sơ tái lập chỉ đọc)

Bản sao chỉ đọc của bộ manifest khóa Test 30 trên kho 28 văn bản (`corpus_sha256 = 7105c484061399010b0f087c6c0d457cd688030b8184b0071f1291a036b6b023`, `rerank_top_k = 5`).

- Kết quả official tương ứng: `evaluation/results/test/20261128_controlled_rag_qwen25_test30/` và `evaluation/results/test/20261128_zero_shot_qwen25_test30/`.
- Trường `note` trong `test_run_config_freeze.json` được viết ngày 08/11/2026 khi khóa lại cấu hình sau bản sửa F1, trước lượt official 28/11; câu "chưa chạy lại Dev/Test" nói về thời điểm đó. Lượt 20261128 dùng đúng cấu hình này: `run_manifest.json` ghi `retrieval_config_sha256 = 31f1b932…` và `rerank_config_sha256 = 38d109b5…`, là SHA-256 của cùng file khi checkout có dòng CRLF; manifest freeze ghi `08df4180…` và `b99cf731…` sau khi chuẩn hóa CRLF thành LF (`git show 652a907:retrieval/config.yaml` cho ra cả hai giá trị). File giữ nguyên byte nên `note` không sửa.
- Không sửa hoặc ghi đè các file trong thư mục này. Khi `FR3.2` (Top-10 + MMR) hoặc Corpus v3 (580+ văn bản / Test v2) thay đổi cấu hình Test hiện hành, cập nhật các manifest hoạt động ở `docs/test_*_freeze.json` trong commit riêng.
