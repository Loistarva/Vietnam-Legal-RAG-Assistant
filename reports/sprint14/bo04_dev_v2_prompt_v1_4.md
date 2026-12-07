# BO-04 trên Dev v2 Negative với Prompt B v1.4 (07/12/2026)

Đo lại BO-04 toàn hệ thống trên 60 câu Dev v2 Negative sau khi có Prompt B `v1.4_controlled_rag` và danh mục hỏi
lại `missing_facts_taxonomy_v1_1` (SRS 2.4.0 `FR3.4-AC1`, `FR3.4-AC2`, `FR3.4-AC5`; BRD 2.4.0 BO-04; D-22). Dev v2 là
tập chỉnh tham số, nên số này chỉ để theo dõi; số kết luận là [Test v2 official](../benchmark_v2/test_v2_official/README.md).
Báo cáo trước (Prompt v1.2, 6 câu của tập câu âm cũ): [bo04_clarification_dev.md](bo04_clarification_dev.md).

## Cách chạy

- Script: `scripts/run_dev_v2_negative_live.py` (dùng chung `build_service`, `run_question`, `summarize` với runner
  Test v2 official). Đầu vào `data/staging/benchmark_v2_20261201/drafts/dev_negative.jsonl`.
- Kết quả thô: [`bo04_dev_v2_20261207/run_20261206T174840Z/`](bo04_dev_v2_20261207/run_20261206T174840Z/)
  (`results.jsonl`, `summary.json`, `manifest.json`).
- Commit `23c4b90` (worktree sạch), Corpus v3, Router `rule_router_v6`, Confidence Filter `conf_v3_20261204`,
  `qwen2.5:7b`; **trích metadata (FR2.2) bật theo `configs/metadata_extraction.yaml`**, như API khi demo. Lượt Test v2
  official tắt FR2.2.
- Máy demo (16 GB RAM, GPU 4 GB; Qdrant server, BGE-M3 trên CPU, reranker trên GPU). Chạy 17:48–18:08Z ngày 06/12
  (20 phút cho 60 câu).

## Kết quả

| Nhóm BO-04 | Dev v2 (v1.4) | CI95 | Test v2 official | Mục tiêu |
| --- | --- | --- | --- | --- |
| Ngoài phạm vi → từ chối (`legal_out_of_scope`) | 19/20 (95%) | 76% – 99% | 19/20 | ≥ 90% |
| Kho không có căn cứ → từ chối (`false_premise_or_missing_evidence` + `temporal_gap_or_repealed_trap`) | 20/25 (80%) | 61% – 91% | 12/25 | ≥ 80% |
| Thiếu dữ kiện → hỏi lại (`insufficient_facts`) | 1/15 (6,7%) | 1% – 30% | 4/15 | ≥ 70% |
| Tổng | 40/60 | 54% – 77% | 35/60 | — |

Nguồn từ chối (cả 60 câu): Confidence Filter 21, router 11, model 7, Grounding Gate 1. Câu khuyến cáo 60/60.
Độ trễ p50 / p95: 2,3 s / 47,7 s (câu bị từ chối ở router hoặc Confidence Filter trả về ngay).

Nhóm "không có căn cứ" trên Dev cao hơn Test (20/25 so với 12/25) vì ngưỡng Confidence Filter được chọn trên Dev v2
([hiệu chỉnh ngưỡng](../retrieval/confidence_threshold_dev_v2_calibration.md)); khoảng tin cậy của hai số không
chồng nhau nhiều. Test v2 là số dùng để kết luận.

## Thiếu dữ kiện: vì sao không hỏi lại

Trong 15 câu `insufficient_facts`: 13 câu SUCCESS qua Grounding Gate, 1 câu bị Confidence Filter từ chối
(`V2_DEV_NEG_037`), 1 câu hỏi lại đúng (`V2_DEV_NEG_008`).

Quy tắc 4 của Prompt v1.4 (`CLARIFICATION_RULE_B_V1_4`, `generation/prompt_builder.py`) yêu cầu đặt
`needs_clarification = true` khi câu hỏi xin kết luận cho hoàn cảnh riêng và kết luận khác nhau tùy một dữ kiện chưa
nêu. Với 13 câu SUCCESS, `qwen2.5:7b` vẫn trả lời và tự liệt kê các trường hợp: 11/13 câu trả lời có "nếu" hoặc
"trường hợp"; `needs_clarification = false` trong cả 13 bản ghi. Đây là cùng kiểu lỗi đã thấy với Prompt v1.2: model
không làm theo quy tắc 4, chứ không phải lỗi nối API, catalog hay gateway (catalog chỉ lọc mã khi model đã chọn hỏi lại).

Không sửa prompt hay cấu hình theo kết quả này trước demo: cấu hình đã khóa theo lượt Test v2 official, và mọi
thay đổi sau đó không còn số Test để kết luận (D-12).

## Câu demo trong tập này

| # runbook | ID | Kỳ vọng | Lượt này |
| --- | --- | --- | --- |
| 7 | `V2_DEV_NEG_006` | NEEDS_CLARIFICATION | SUCCESS (lần thứ 4 lệch kỳ vọng) |
| 8 | `V2_DEV_NEG_008` | NEEDS_CLARIFICATION | NEEDS_CLARIFICATION |
| 9 | `V2_DEV_NEG_002` | ABSTAIN (router) | ABSTAIN `ROUTE_POLICY` |
| 10 | `V2_DEV_NEG_001` | ABSTAIN (router) | ABSTAIN `ROUTE_POLICY` |
| 11 | `V2_DEV_NEG_011` | ABSTAIN | ABSTAIN `LOW_CONFIDENCE` (Confidence Filter) |
| 12 | `V2_DEV_NEG_014` | ABSTAIN | ABSTAIN (model) |

Nhóm thiếu dữ kiện của Dev v2 không có câu nào khác được hỏi lại trong lượt này, nên câu 7 không có câu thay cùng
nhóm. Kết quả chạy thử qua API ghi ở [runbook demo, mục 4](../../docs/demo_runbook.md).
