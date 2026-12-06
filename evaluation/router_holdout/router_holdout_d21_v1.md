# Router holdout D-21 v1

**Yêu cầu:** SRS 2.4.0 `FR1.8-AC1`; D-21 (`docs/feature_specs/D-21-scope-g1-g3.md`, mục 4.1 bước 6). **Trạng thái:** đã chạy một lần trên Router v6 đóng băng (05/12/2026), từ nay là dữ liệu đã dùng; chờ review nhãn độc lập.

## Nguồn và cách soạn

- File: `router_holdout_d21_v1.jsonl`, 37 câu, mã `R6H_001`–`R6H_037`.
- Người soạn: Claude (Dev 5), ngày 05/12/2026, trước khi chạy Router v6 trên holdout. Câu viết mới, không lấy hay diễn đạt lại từ Dev v2; không mở Test v2 (D-12, D-22).
- Mỗi dòng có `category`, `scope_group`, `reason`, `source`, `author`, `reviewer_status = PENDING_INDEPENDENT_REVIEW`. Nhãn cần Dev 4 hoặc một dev khác duyệt.

| Nhóm | Route kỳ vọng | Số câu |
| --- | --- | ---: |
| G1 hôn nhân và gia đình, hộ tịch | `LEGAL_HNGD` | 6 |
| G2 hành chính tư pháp | `LEGAL_HNGD` | 6 |
| G3 dân sự liên quan | `LEGAL_HNGD` | 6 |
| Lĩnh vực bị loại (giao thông, lao động, thuế, doanh nghiệp, sở hữu trí tuệ, đất đai, y tế) | `LEGAL_OUT_OF_SCOPE` | 7 |
| Lĩnh vực ngoài kho, không bị loại (điện lực, báo chí, nghĩa vụ quân sự, tôn giáo, du lịch) | `LEGAL_SCOPE_UNCERTAIN` | 5 |
| Có yêu cầu riêng thuộc lĩnh vực bị loại | `MIXED_LEGAL_SCOPE` | 3 |
| Phi pháp lý | `NON_LEGAL` | 4 |

## Kiểm tra trước khi chạy

- `python scripts/validate_router_holdout.py --holdout evaluation/router_holdout/router_holdout_d21_v1.jsonl`: hợp lệ, không trùng nguyên văn.
- `python scripts/audit_router_holdout_similarity.py --holdout evaluation/router_holdout/router_holdout_d21_v1.jsonl`: 0 cặp vượt ngưỡng gần trùng (tương đồng ký tự ≥ 0,82 hoặc Jaccard bigram ≥ 0,65) với 16 nguồn: holdout và tập hồi quy cũ, Dev v1, tập câu âm v2, Dev v2 Positive và Negative, test của router, `agent/router/rule_router.py` và từ khóa trong `configs/legal_scope.yaml`; 0 câu trùng nguyên văn với 15 nguồn đầu (từ khóa YAML chỉ kiểm gần trùng). Kết quả: `reports/router_v6/holdout_d21_v1_similarity_audit.txt`.
- Router đóng băng trước khi chạy: `reports/router_v6/router_v6_freeze.json` (version, hash của `rule_router.py`, `legal_scope.py`, `legal_scope.yaml`, `agent/config.py`).

## Kết quả

Chi tiết trong `reports/router_v6/router_v6_dev_v2.md` và `reports/router_v6/holdout_d21_v1_smoke.md`.

| | Router v5 | Router v6 |
| --- | ---: | ---: |
| Đúng route và action | 13/37 | 28/37 (75,7%) |
| Câu pháp lý sang `GENERAL_CHAT` | 1 | 1 |

Cả 9 câu Router v6 sai cũng sai ở Router v5:

- 6/7 câu lĩnh vực bị loại (`R6H_019`, `020`, `022`–`025`) đi vào truy xuất (`LEGAL_SCOPE_UNCERTAIN`): từ khóa lĩnh vực bị loại chưa phủ cách hỏi thông thường (quá tốc độ, trợ cấp thôi việc, giải thể công ty, đăng ký nhãn hiệu, gia hạn đất nông nghiệp, giấy phép phòng khám). Các câu này còn qua Confidence Filter (`FR1.5`); `FR1.4-AC3` đo việc từ chối trên cả pipeline.
- `R6H_030` (thẻ hướng dẫn viên du lịch) sang `GENERAL_CHAT` do heuristic phi pháp lý về du lịch: vi phạm an toàn, cần sửa ở Router v6.1.
- `R6H_034`, `R6H_037` (thời tiết, giờ khám bệnh viện) đi vào truy xuất thay vì trò chuyện chung.

Mọi chỉnh router dựa trên các câu này phải đo lại bằng một holdout mới.
