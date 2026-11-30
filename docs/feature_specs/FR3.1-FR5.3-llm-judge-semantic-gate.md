# Feature spec: LLM Judge trong Confidence Filter và kiểm tra ngữ nghĩa ở Grounding Gate

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR3.1 (phần GĐ3: LLM Judge), FR5.3; ràng buộc FR3.3, FR5.1, FR5.2, FR5.5, FR5.6, FR9.3, NFR4.1 |
| Khối trên sơ đồ | Confidence Threshold Filter (**LLM Judge** + MMR) → Parent-Context Resolver (Retrieval, chuẩn bắt buộc); **Grounding Gate** (Grounding & Faithfulness Rate) |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | **Deferred (SRS 2.3.0 — D-20)** |
| Sprint dự kiến | Sau 13/12/2026 (chỉ cân nhắc lại `FR3.1` LLM Judge sau khi có số đo Corpus v3) |
| Owner code | Judge: `reranking/judge.py` (Dev 5). Kiểm tra ngữ nghĩa: `grounding/semantic_check.py` (Dev 1). Prompt & schema: Dev 3 |

> **Ghi chú hoãn (SRS 2.3.0):** Hoãn cả `FR3.1` (LLM Judge) và `FR5.3` (Semantic Gate, "nên") để giữ kiến trúc **1 LLM call/câu** ổn định trên GPU 4 GB (tránh +20–40 s/câu, self-bias của Qwen 7B và gán nhãn tay từng claim), đồng thời không xâm lấn vào `grounding/` (Dev 1) và `QwenGateway` (Dev 3). **Lưu ý kỹ thuật nếu mở lại sau này:** `model_gateway/llm_gateway.py::QwenGateway.generate()` hiện luôn ép validate `StructuredRAGOutput` khi `structured_output=True` và chưa nhận per-call `num_predict`/`timeout_seconds`, nên phải thêm đường `generate_json` / `parse_mode="raw_json"` trước khi triển khai `JudgeVerdict` hay `ClaimVerdicts`. Nội dung dưới đây giữ làm đặc tả tham khảo.

## 1. Mục tiêu

- **LLM Judge (FR3.1 GĐ3).** Ngưỡng hiện tại chỉ nhìn điểm reranker (`min_top1_score = 0.5`, `min_evidence_score = 0.1`); theo báo cáo calibration, ngưỡng chỉ chặn được 1/6 câu "kho không có" và 1/6 câu "thiếu dữ kiện" (`reports/retrieval/confidence_threshold_dev_calibration.md`). Judge cho model đọc câu hỏi và các ứng viên đã chọn rồi nói ứng viên nào thực sự liên quan; không ứng viên nào liên quan → từ chối trước khi sinh. Gắn với BO-04 (nhóm `missing_corpus_evidence`) và BO-02 (Hallucination).
- **Kiểm tra ngữ nghĩa (FR5.3).** Gate hiện kiểm cấu trúc (JSON, chỉ số trích dẫn thuộc ngữ cảnh, tiếng Việt…), không kiểm câu trả lời có **đúng với** evidence được trích không. FR5.3 thêm bước kiểm từng khẳng định với evidence nó trích. SRS bắt buộc: "Bộ kiểm tra phải được đánh giá trên tập có nhãn trước khi bật".

Cả hai là tầng B: hiện thực sau cờ tắt mặc định, chỉ bật sau khi đạt ngưỡng đo ở mục 6.

## 2. Phạm vi

- **Làm:** hai bước mới, mỗi bước một lời gọi model qua `ModelGateway` (spec FR6.3), đầu ra có cấu trúc; chính sách khi lỗi; trace, log, đếm lời gọi riêng; tập đánh giá có nhãn và script đo; mã chi tiết mới trong bảng 5.3.5.
- **Không làm:** NLI model riêng (thêm model tải về và chưa có model NLI tiếng Việt kiểm chứng cho lĩnh vực này; có thể đổi backend sau qua cùng interface); Judge thêm ứng viên mới; kiểm ngữ nghĩa cho câu trả lời zero-shot (Run A); bật trong chạy lô official.

## 3. Thiết kế: LLM Judge

### 3.1. Vị trí

```
Top-10 → apply_confidence_threshold → MMR (spec FR3.2) → [LLM Judge] → Parent-Context Resolver → Context → Prompt
```

Judge chạy trên tập đã chọn (≤ `max_evidence` = 5) để giới hạn độ dài prompt Judge, trước khi gắn parent (đúng thứ tự sơ đồ).

### 3.2. Đầu vào và đầu ra

- Prompt `generation/prompts/judge_relevance_v1.md`: câu hỏi gốc; `as_of_date`; danh sách ứng viên đánh số `[1]..[k]`, mỗi ứng viên là chuỗi `document_breadcrumb_chunk_text` (cùng chuỗi reranker chấm, `reranking/config.yaml::candidate_text`) cắt tối đa 800 ký tự; yêu cầu: "Với mỗi đoạn, cho biết đoạn đó có chứa quy định liên quan trực tiếp tới câu hỏi không. Không trả lời câu hỏi."
- Schema đầu ra (thêm vào `schemas/models.py`, `week14_v1.0`): `JudgeVerdict{relevant_indices: list[int] (1..k, không trùng), schema_version}`.
- Gọi `generate(..., run_mode="C_production_rag", prompt_version="judge_relevance_v1", structured_output=True, schema=JudgeVerdict.model_json_schema())`, `num_predict = 128`, `temperature = 0`.

### 3.3. Chính sách

| Kết quả Judge | Hành động |
| --- | --- |
| `relevant_indices` khác rỗng | Giữ đúng các ứng viên đó (giữ thứ tự rank), tiếp tục |
| `relevant_indices` rỗng | Từ chối: `status = ABSTAIN`, `grounding_status = NOT_RUN`, `abstention_source = confidence_filter`, mã chi tiết `JUDGE_REJECTED` → `error_code = LOW_CONFIDENCE` (bảng 5.3.5), `done_reason = not_generated`, `llm_calls = 0`, `judge_calls = 1`; thông báo như từ chối của Confidence Filter hiện nay (`ABSTAIN_MESSAGE`) |
| Lỗi (timeout, JSON hỏng, chỉ số ngoài 1..k) | Bỏ qua Judge, giữ tập trước Judge, `judge.status = "failed:<lý do>"`, log `judge_failed` (fail-open: Judge là lớp thêm, không thay ngưỡng GĐ1) |

### 3.4. Trace và log

`retrieval_trace.confidence.judge = {"enabled", "status", "prompt_version", "kept_chunk_ids", "dropped_chunk_ids", "latency_ms", "model"}`; `retrieval_trace.judge_calls`. Sự kiện stage `confidence`: `judge_checked` (`ok`/`rejected`/`failed`), metadata `kept_count`, `dropped_count`. Không dùng event type `generation_started`.

## 4. Thiết kế: kiểm tra ngữ nghĩa ở Gate

### 4.1. Vị trí

Trong `apply_grounding_gate` (hoặc lớp bọc `SemanticGate` truyền qua tham số khởi tạo như validator, IR4.1-AC1): chỉ chạy khi Gate cấu trúc hiện tại đã cho `PASS`. Gate cấu trúc FAIL/ABSTAIN/NEEDS_CLARIFICATION → không chạy kiểm ngữ nghĩa.

### 4.2. Tách khẳng định

`grounding/semantic_check.py::split_claims(answer)`: tách câu theo dấu `.`, `;`, xuống dòng (giữ số hiệu văn bản như "52/2014/QH13" không bị tách); bỏ câu disclaimer chuẩn và câu không có nội dung pháp lý (dưới 6 từ, hoặc câu chỉ dẫn chiếu "Căn cứ: [1]"). Mỗi khẳng định giữ các marker `[n]` của nó; khẳng định không có marker được gắn evidence của câu liền trước có marker, nếu không có thì gắn toàn bộ `evidence_indices`.

### 4.3. Kiểm

- Một lời gọi model cho cả câu trả lời (không phải mỗi khẳng định một lời gọi, để giới hạn latency): prompt `generation/prompts/semantic_check_v1.md` gồm các khẳng định đánh số và nội dung evidence tương ứng (nội dung `content` của `EvidenceItem` trong `ContextPayload`), yêu cầu nhãn từng khẳng định: `supported` / `not_supported` / `not_a_claim`.
- Schema (`schemas/models.py`): `ClaimVerdicts{verdicts: list[{claim_index: int, label: Literal["supported","not_supported","not_a_claim"]}]}`; phải có đúng một nhãn cho mỗi khẳng định.
- Kết luận: có ít nhất một `not_supported` → Gate `FAIL`, lý do `CLAIM_NOT_SUPPORTED`, `invalid_indices` = các `evidence_index` của khẳng định đó; mã chi tiết `CLAIM_NOT_SUPPORTED` → `error_code = GROUNDING_FAIL` (bảng 5.3.5). Ngược lại giữ `PASS`, lý do `CITATIONS_MATCH_SELECTED_CONTEXT` như cũ và thêm `semantic_check = "passed"` ở trace.
- Lỗi kiểm (timeout, JSON hỏng, số nhãn sai): **fail-closed** khi `on_error = fail` (mặc định khi bật): Gate `FAIL` lý do `SEMANTIC_CHECK_UNAVAILABLE` → `GROUNDING_FAIL`. Lý do: Gate là cổng an toàn cuối, không cho câu trả lời đi qua khi bước kiểm đã bật mà không chạy được. Cấu hình `on_error = skip` (chỉ cho đo) giữ PASS cấu trúc và ghi `semantic_check = "skipped:<lý do>"`.
- `CLAIM_NOT_SUPPORTED` và `SEMANTIC_CHECK_UNAVAILABLE` **không** nằm trong `REPAIRABLE_REASONS` (`orchestration/regeneration.py`): không sinh lại.

### 4.4. Trace và log

`retrieval_trace.gate.semantic = {"enabled", "status", "prompt_version", "claims": n, "not_supported": [claim_index…], "latency_ms", "model"}` (không ghi nội dung khẳng định); `retrieval_trace.semantic_check_calls`. Sự kiện stage `gate`: `semantic_checked`.

## 5. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `judge.enabled` | `false` | `reranking/confidence.yaml` mục `judge` (tăng `threshold_config_version` khi bật) | Tầng B |
| `judge.prompt_version` | `judge_relevance_v1` | như trên | |
| `judge.max_candidate_chars` | 800 | như trên | Giữ prompt Judge < 2.000 token |
| `judge.timeout_seconds` | 30 | như trên | |
| `semantic.enabled` | `false` | `configs/semantic_gate.yaml` (mới) | SRS: phải đo trước khi bật |
| `semantic.prompt_version` | `semantic_check_v1` | như trên | |
| `semantic.on_error` | `fail` | như trên | Mục 4.3 |
| `semantic.timeout_seconds` | 45 | như trên | |
| `gate_version` | `gate_v2` khi bật kiểm ngữ nghĩa | `orchestration/rag_pipeline.py` | Answer cache cũ (spec FR2.9) tự miss |

## 6. Cách đo (bắt buộc trước khi bật)

### 6.1. Tập có nhãn

| Tập | Cách tạo | Nhãn |
| --- | --- | --- |
| Judge: `evaluation/judge/judge_dev_v1.jsonl` | Dev-45 (Gold có Khoản đúng) + 6 câu `missing_corpus_evidence` của tập câu âm v2 (câu `legal_out_of_scope` và `non_legal` bị router chặn trước nên không dùng); ứng viên Dev-45 lấy từ `retrieval/results/dev_hybrid_reranker.json`, ứng viên câu âm từ `reports/retrieval/confidence_calibration/neg_v2_hybrid_reranker.json` | ứng viên chứa Khoản Gold = liên quan (tự động từ Gold); câu `missing_corpus_evidence` = không ứng viên nào liên quan (từ nhãn tập âm) |
| Kiểm ngữ nghĩa: `evaluation/semantic_gate/claims_dev_v1.jsonl` | Câu trả lời Run B Dev30 prompt v1.2 (`evaluation/results/dev/20261114_controlled_rag_qwen25_dev30_prompt_v1_2/`), tách khẳng định bằng `split_claims`; thêm khẳng định nhiễu tạo tất định bằng cách đổi số (tuổi, số ngày, số tháng), đổi phủ định ("được" ↔ "không được"), đổi chủ thể (vợ ↔ chồng) | khẳng định gốc: **người duyệt gán nhãn** (Dev 2 hoặc người chấm Faithfulness); khẳng định nhiễu: `not_supported` theo cách tạo, người duyệt kiểm mẫu 20% |

Không dùng câu trả lời hay Gold của Test 30.

### 6.2. Ngưỡng bật

| Bước | Chỉ số | Ngưỡng đạt |
| --- | --- | --- |
| Judge | Tỷ lệ câu Dev-45 bị Judge từ chối nhầm (có Gold trong tập chọn nhưng `relevant_indices` rỗng) | ≤ 1/45 |
| Judge | Tỷ lệ chặn câu `missing_corpus_evidence` | ≥ 3/6 (hiện ngưỡng chặn 1/6) |
| Judge | Gold bị Judge bỏ (Evidence Recall@5 sau Judge so trước Judge) | giảm ≤ 0,02 |
| Kiểm ngữ nghĩa | FAIL nhầm trên khẳng định gốc có nhãn `supported` (theo câu trả lời: số câu trả lời đúng bị FAIL) | ≤ 5% câu trả lời |
| Kiểm ngữ nghĩa | Phát hiện khẳng định nhiễu | ≥ 80% |
| Cả hai | Latency thêm p95 (máy dev) | ghi lại; báo TL nếu tổng p95 tăng > 30 s |

Báo cáo `reports/sprint14/judge_semantic_dev.md` (ma trận nhầm lẫn, ví dụ lỗi dạng ID, latency). Không đạt → giữ `enabled = false`; khối ghi "Một phần: đã hiện thực, chưa đạt ngưỡng bật".

## 7. Contract và SRS

- `schemas/models.py` (`week14_v1.0`): `JudgeVerdict`, `ClaimVerdicts` (schema đầu ra model; `extra="forbid"`).
- SRS 5.3.5 thêm: `JUDGE_REJECTED` → `LOW_CONFIDENCE`; `CLAIM_NOT_SUPPORTED`, `SEMANTIC_CHECK_UNAVAILABLE` → `GROUNDING_FAIL`.
- SRS 1.3 / FR3.3-AC1: quy ước `llm_calls` chỉ đếm sinh câu trả lời (README mục 5.2).
- SRS 11 ghi chú "feature spec của LLM Judge phải kèm thay đổi contract ở 5.6": đáp ứng bằng hai dòng trên + quy ước đếm.

## 8. Tiêu chí chấp nhận

- **FR3.1-AC3** Given Judge bật, 5 ứng viên, generator giả trả `relevant_indices = [1, 3]`, Then ngữ cảnh có đúng ứng viên 1 và 3 (theo rank), `judge_calls = 1`, `retrieval_trace.confidence.judge.dropped_chunk_ids` có 3 phần tử.
- **FR3.1-AC4** Given Judge trả `relevant_indices = []`, Then `status = ABSTAIN`, `error_code = LOW_CONFIDENCE`, `abstention_reason = JUDGE_REJECTED`, `abstention_source = confidence_filter`, `llm_calls = 0`, `judge_calls = 1`, không có lời gọi sinh câu trả lời.
- **FR3.1-AC5** Given Judge timeout hoặc trả chỉ số 7 khi k = 5, Then tập trước Judge được giữ, `judge.status` bắt đầu bằng `failed:`, request tiếp tục.
- **FR3.1-AC6** Given ngưỡng GĐ1 đã từ chối (`low_confidence`), Then Judge không chạy (`judge_calls = 0`).
- **FR5.3-AC1** Given kiểm ngữ nghĩa bật, Gate cấu trúc PASS, generator giả của bước kiểm trả một khẳng định `not_supported`, Then Gate `FAIL`, lý do `CLAIM_NOT_SUPPORTED`, `error_code = GROUNDING_FAIL`, phản hồi là thông báo từ chối cố định kèm disclaimer, không chứa bản nháp (FR5.1-AC1, FR5.5-AC1), không sinh lại (FR5.6).
- **FR5.3-AC2** Given mọi khẳng định `supported` hoặc `not_a_claim`, Then Gate `PASS`, `retrieval_trace.gate.semantic.status = "passed"`.
- **FR5.3-AC3** Given bước kiểm lỗi và `on_error = fail`, Then Gate `FAIL` `SEMANTIC_CHECK_UNAVAILABLE`; Given `on_error = skip`, Then giữ PASS và trace `skipped:<lý do>`.
- **FR5.3-AC4** Given Gate cấu trúc FAIL hoặc model ABSTAIN/NEEDS_CLARIFICATION, Then bước kiểm không chạy (`semantic_check_calls = 0`).
- **FR5.3-AC5** `split_claims` trên fixture: không tách trong số hiệu "52/2014/QH13" hay "Điều 8, khoản 1"; bỏ câu disclaimer chuẩn; giữ đúng marker `[n]` cho từng khẳng định.
- **FR5.3-AC6** Given manifest official, Then Judge và kiểm ngữ nghĩa tắt bắt buộc (`judge_enabled = false` đã có trong manifest; thêm `semantic_check_enabled = false`).
- **FR5.3-AC7** Báo cáo mục 6 tồn tại và ghi số đo trước khi bất kỳ cấu hình nào đặt `enabled = true` (test kiểm: nếu `configs/semantic_gate.yaml::enabled` hoặc `judge.enabled` là `true` thì file báo cáo phải có và nêu `threshold_config_version`/`gate_version` tương ứng).

## 9. Ảnh hưởng tới phần đã có

- Khi tắt: không đổi gì.
- Khi bật: thêm 1–2 lời gọi model mỗi câu (latency); BO-04 và BO-02 có thể cải thiện; BO-03 có thể đổi (ít evidence hơn sau Judge).
- Chạy lại: FR3.1, FR3.3, FR5.1, FR5.2, FR5.5, FR5.6, FR5.7 (`abstention_source`), FR9.3 (Gate PASS/FAIL), IR2.5 (bảng 5.3.4/5.3.5), `test/orchestration/test_grounding_gate.py`, `test/orchestration/test_record_abstention_latency.py`.

## 10. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Qwen 7B làm Judge không ổn định, từ chối nhầm | Ngưỡng bật chặt (≤ 1/45 từ chối nhầm); fail-open khi lỗi |
| Kiểm ngữ nghĩa FAIL nhầm câu trả lời đúng → tăng từ chối | Ngưỡng ≤ 5%; `on_error`; tắt mặc định |
| Model tự kiểm câu trả lời của chính nó (thiên vị) | Ghi trong báo cáo; có thể trỏ bước kiểm sang tầng model khác qua `ModelRouter` (spec FR6.3) |
| Tập nhãn nhỏ (Dev30) | Ghi khoảng tin cậy; kết luận chỉ cho phép bật/tắt, không phải KPI |

## 11. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| Judge lỗi | Fail-open | |
| Kiểm ngữ nghĩa lỗi | Fail-closed khi bật | |
| Backend kiểm ngữ nghĩa | LLM qua gateway; NLI để sau | |
| Người gán nhãn khẳng định | TL chỉ định (đề xuất người chấm Faithfulness) | |

## 12. Bằng chứng khi xong

> Điền khi khối hoàn thành: `test/test_judge.py`, `test/grounding/test_semantic_check.py`, `test/orchestration/test_semantic_gate.py`, tập nhãn mục 6.1, báo cáo `reports/sprint14/judge_semantic_dev.md`, commit, dòng ma trận FR3.1, FR5.3.
