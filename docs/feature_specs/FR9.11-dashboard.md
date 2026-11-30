# Feature spec: dashboard theo dõi chỉ số theo phiên bản cấu hình

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR9.11; đọc kết quả của FR9.1–FR9.5, FR9.9; NFR2.3 (không so latency khác máy) |
| Khối trên sơ đồ | Evaluation & Logging (Grounding & Faithfulness Rate, Latency & Token Cost Metrics) |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | **Deferred (SRS 2.3.0 — D-20)** |
| Sprint dự kiến | Sau 13/12/2026 (tùy chọn nếu dư thời gian trình diễn) |
| Owner code | Evaluation (Dev 2) |

> **Ghi chú hoãn (SRS 2.3.0):** `FR9.11` là yêu cầu "nên", không ảnh hưởng chất lượng lõi RAG; báo cáo Markdown + metrics JSON hiện có đủ cho nghiệm thu. **Lưu ý kỹ thuật nếu triển khai sau:** `build_index(root)` không được bắt buộc chạy `git ls-files` khi `root` là thư mục fixture `tmp_path`, và adapter manifest phải chuẩn hóa cả 2 lược đồ (`run_rag_batch.py` phẳng vs `run_metadata.py` có `config_hashes.*` và tiền tố `sha256:`). Nội dung dưới đây giữ làm đặc tả tham khảo.

## 1. Mục tiêu

Kết quả đánh giá hiện nằm rải rác: metric retrieval ở `evaluation/results/*_metrics.json`, metric A/B ở `evaluation/results/metrics_A_B_results/`, kết quả Test 30 ở `evaluation/results/test/` và `reports/week12/test30/`, manifest ở từng thư mục lượt chạy, log vận hành ở JSONL. Muốn biết "cấu hình X cho Recall@5 bao nhiêu, Citation Precision bao nhiêu, p95 bao nhiêu" phải mở nhiều file và tự ghép. FR9.11 yêu cầu dashboard theo dõi FR9.1–FR9.5 **theo phiên bản cấu hình**. Dashboard là công cụ nội bộ của nhóm, chỉ đọc, không phải giao diện người dùng cuối.

## 2. Phạm vi

- **Làm:** bộ dựng chỉ mục chuẩn hóa từ file kết quả có sẵn (`evaluation/dashboard_index.py`), ứng dụng Streamlit riêng (`dashboard/app.py`), bảng theo phiên bản cấu hình, biểu đồ đơn giản, cảnh báo khi so sánh không hợp lệ.
- **Không làm:** ghi hay sửa file kết quả; chạy đánh giá; đọc dữ liệu người dùng (phiên, câu hỏi); đăng nhập; triển khai ra ngoài máy dev.

## 3. Thiết kế

### 3.1. Thành phần

```
evaluation/dashboard_index.py   build_index(root) -> list[MetricRow]; adapter theo loại file; không import Streamlit
dashboard/app.py                Streamlit, chỉ gọi build_index và vẽ
dashboard/README.md             cách chạy: streamlit run dashboard/app.py
```

Dashboard đặt ngoài `frontend/` để giữ IR1.6-AC1 (UI chat không import module backend): `dashboard/` được phép import `evaluation/`.

### 3.2. Nguồn và adapter

| Loại file (nhận diện bằng khóa, không bằng tên) | Ví dụ | Trường đọc |
| --- | --- | --- |
| Metric retrieval: có `average`, `confidence_intervals`, `run_config` | `evaluation/results/hybrid_reranker_dev_metrics.json` | Recall@5/@10, MRR@5/@10, nDCG (FR9.1), CI bootstrap, `num_questions`, `input_sha256`, `run_config` (retriever, top_k, hash cấu hình nếu có) |
| Metric câu trả lời: có `run`, `citation_precision`, `citation_recall` | `evaluation/results/metrics_A_B_results/results_metrics.json`, `…/20261115_zero_shot_qwen25_dev30_metrics.json` | Citation Precision/Recall kèm tử số/mẫu số (FR9.2), Validity, tỷ lệ câu không phải tiếng Việt, `latency_ms` (p50/p95), `token_usage`, Gate PASS/FAIL/ABSTAIN/NEEDS_CLARIFICATION (FR9.3), `run` |
| Run manifest: có `manifest_version` hoặc `git_sha` + `*_sha256` | `evaluation/results/dev/*/run_manifest.json`, `reports/week12/test30/*_nfr42_manifest.json` | `git_sha`, `corpus_sha256`, `retrieval_config_sha256`, `rerank_config_sha256`, threshold hash, `prompt_version`, `model`, `model_digest`, `hardware` (NFR2.3), `official`, `split` |
| Báo cáo vận hành | `reports/week12/test30/test30_ops_metrics.json`, `reports/week12/live/sse_ttfb_results.json` | latency theo stage (FR9.4), TTFB (FR9.4-AC2) |
| Log JSONL (tùy chọn, đường dẫn do người dùng nhập) | `LEGAL_RAG_EVENT_LOG` | đếm `status`, `error_code`, `cache` hit/miss, `llm_tier` theo ngày; không hiển thị `masked_metadata` thô |

- Ghép metric với manifest: cùng thư mục, hoặc trường `run`/`run_id` trùng tên thư mục lượt chạy. Không ghép được → hàng có cờ `config_unknown = true` và hiện ở nhóm "Chưa rõ cấu hình".
- File không khớp adapter nào hoặc lỗi JSON → danh sách "Không đọc được" (đường dẫn + lý do), dashboard không dừng.
- Chỉ đọc file đã track trong git (`git ls-files`) cộng thư mục do người dùng chỉ định; ghi `git_sha` của lúc dựng chỉ mục lên đầu trang.

### 3.3. Khóa phiên bản cấu hình

`config_key = (corpus_sha256[:12], retrieval_config_sha256[:12], rerank_config_sha256[:12], threshold_config_version, prompt_version, model, model_digest[:12])`. Trường thiếu ghi `?`. Mỗi `config_key` là một hàng nhóm; con là các lượt chạy (split, ngày, tập câu, `official`).

### 3.4. Màn hình

1. **Tổng quan:** bảng KPI BRD (BO-01…BO-07) của lượt official mới nhất trên Test, kèm ngưỡng BRD; ô "chưa đo" khi thiếu (FR9.5-AC1).
2. **Theo cấu hình:** bảng các `config_key` × chỉ số (Recall@5, MRR@5, Citation P/R, Gate PASS rate, câu không phải tiếng Việt, p50/p95, token vào/ra), lọc theo split (Dev/Dev30/Test/Test v2) và `official`.
3. **So sánh hai lượt:** chọn hai lượt; hiện hiệu số. Nếu khác `split` hoặc khác tập câu (`input_ids_sha256`) → cảnh báo "Khác tập câu hỏi, không so sánh trực tiếp". Nếu so latency mà `hardware` khác → ô latency ghi "không so sánh được" (NFR2.3-AC1).
4. **Vận hành (log):** đếm theo ngày `status`, `error_code`, tỷ lệ cache hit, tầng model.

Mọi nhãn tiếng Việt. Không hiển thị câu hỏi, câu trả lời hay prompt (dù file kết quả Dev/Test có chứa): chỉ ID và chỉ số.

## 4. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| Thư mục quét | `evaluation/results`, `retrieval/results`, `reports` | `dashboard/config.yaml` | Nơi có kết quả hiện nay |
| Ngưỡng KPI | đọc từ bảng trong `dashboard/config.yaml`, chép từ BRD 2.2.0 kèm mã BO | như trên | Không suy ngưỡng từ code |
| Tối đa file log đọc | 50 MB | như trên | Tránh treo |

## 5. Tiêu chí chấp nhận

- **FR9.11-AC1** Given thư mục fixture có 1 metric retrieval, 1 metric câu trả lời, 2 manifest khác `prompt_version`, Then `build_index` trả các hàng với `config_key` đúng, hai lượt khác `prompt_version` thuộc hai nhóm khác nhau.
- **FR9.11-AC2** Given file JSON hỏng hoặc không khớp adapter, Then nằm trong danh sách "Không đọc được" với lý do, các file khác vẫn được đọc.
- **FR9.11-AC3** Given hai lượt có `hardware` khác nhau, When so latency, Then ô hiện "không so sánh được" (NFR2.3-AC1); Given khác `input_ids_sha256`, Then hiện cảnh báo khác tập câu.
- **FR9.11-AC4** Given metric chưa có (ví dụ Faithfulness chưa chấm), Then ô hiện "chưa đo" (FR9.5-AC1), không hiện 0.
- **FR9.11-AC5** (AppTest) Trang Tổng quan và Theo cấu hình hiển thị không lỗi trên fixture; không phần tử nào chứa trường `query`, `answer`, `prompt` của fixture.
- **FR9.11-AC6** `build_index` không ghi file nào (kiểm bằng thư mục chỉ đọc hoặc so mtime) và chạy trên repo hiện tại không ném lỗi, đọc được ít nhất các file: `evaluation/results/hybrid_reranker_dev_metrics.json`, `evaluation/results/metrics_A_B_results/results_metrics.json`, `reports/week12/test30/test30_run_b_nfr42_manifest.json`.

## 6. Cách đo

Không có KPI riêng. Kiểm tra tay: số trên dashboard khớp số trong `docs/requirements_traceability.md` mục KPI cho Recall@5 Test 0,8978, MRR@5 0,8694, Citation P/R Dev30 0,7056/0,7356 (ghi vào bằng chứng).

## 7. Ảnh hưởng tới phần đã có

Không đổi code hiện có. Không cần chạy lại yêu cầu nào. Thêm `streamlit` đã có trong `requirements.txt`.

## 8. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Schema file kết quả lịch sử không thống nhất | Adapter theo khóa + danh sách "Không đọc được"; không sửa file cũ |
| Hiểu nhầm số Dev là KPI | Nhãn split rõ; trang Tổng quan chỉ lấy lượt official trên Test |
| Lộ nội dung câu hỏi trong file kết quả | Không hiển thị trường văn bản (AC5) |

## 9. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| Vị trí | `dashboard/` riêng, Streamlit | |

## 10. Bằng chứng khi xong

> Điền khi khối hoàn thành: `test/evaluation/test_dashboard_index.py`, `test/dashboard/test_app.py`, ảnh chụp màn hình trong `reports/sprint14/`, commit, dòng ma trận FR9.11.
