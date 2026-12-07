# BO-04: hỏi lại với câu thiếu dữ kiện qua API live (04/12/2026)

Spec: `docs/feature_specs/FR7-sessions-recents.md`, mục "8. Cách đo", dòng đầu (6 câu `insufficient_facts` của tập câu âm v2, mỗi câu kèm 1 câu trả lời làm rõ; chạy hai lượt trong một phiên; chưa có ngưỡng BRD, đề xuất ≥ 4/6 ở lượt 2). Script: `scripts/measure_clarification_bo04.py`. Dữ liệu thô: `reports/sprint14/live_dev_20261204/clarification_bo04.json` (không chứa câu hỏi, câu trả lời hay `session_id`).

Câu trả lời làm rõ: `evaluation/negative_set/clarification_replies_v1.jsonl`, **bản nháp** (`author = claude_draft_20261204`, `reviewed_by = null`); cần người duyệt nhãn trước khi dùng số này làm bằng chứng nghiệm thu.

Cấu hình API như `reports/sprint14/cache_dev.md` (Corpus v1, `conf_v2_20261201`, Prompt B v1.2, `qwen2.5:7b`, phiên SQLite bật).

## Kết quả

| ID | Lượt 1 | Lượt 2 (gửi câu làm rõ trong cùng phiên) |
| --- | --- | --- |
| NEG_DEV_019 | SUCCESS, Gate PASS | SUCCESS, Gate PASS |
| NEG_DEV_020 | SUCCESS, Gate PASS | SUCCESS, Gate PASS |
| NEG_DEV_021 | SUCCESS, Gate PASS | SUCCESS, Gate PASS |
| NEG_DEV_022 | ABSTAIN `LOW_CONFIDENCE` | ABSTAIN `LOW_CONFIDENCE` |
| NEG_DEV_023 | SUCCESS, Gate PASS | ABSTAIN, Gate FAIL (`GROUNDING_FAIL`) |
| NEG_DEV_024 | SUCCESS, Gate PASS | SUCCESS, Gate PASS |

- **Lượt 1 hỏi lại: 0/6.** Nhãn tập câu âm của cả 6 câu là `expected_action = clarification`. Hệ thống trả lời có điều kiện 5 câu và từ chối 1 câu ở Confidence Filter.
- Lượt 2 SUCCESS + Gate PASS: 4/6 (đạt mức đề xuất ≥ 4/6). Vì lượt 1 không hỏi lại, lượt 2 được xử lý như một câu hỏi mới trong cùng phiên, không phải lượt tiếp nối hỏi lại (`turn1_clarify_then_turn2_pass = 0/6`). Con số 4/6 vì vậy chưa đo được luồng hỏi lại 2 vòng của FR3.5.

## Nguyên nhân lượt 1 không hỏi lại

Quy tắc 4 của Prompt B v1.2 (`generation/prompt_builder.py`, `CLARIFICATION_RULE_B`) chỉ cho đặt `needs_clarification = true` khi bằng chứng dẫn tới các kết luận khác nhau tùy dữ kiện còn thiếu; nếu bằng chứng trả lời được theo quy định chung thì phải trả lời kèm ngoại lệ. Với 5 câu trên, model chọn nhánh thứ hai. Đây là hành vi theo đúng prompt, không phải lỗi nối API hay phiên. Kết quả khớp quan sát NEG_DEV_019 trong `reports/sprint14/gd3_live_smoke_20261203.md`.

## Việc tiếp theo

- BO-04 (≥ 70% câu thiếu dữ kiện được hỏi lại) chưa đạt với Prompt B v1.2. Đầu vào cho prompt phiên bản mới (Dev 3, W4-3, D-21 mục 4.2): cân nhắc nới quy tắc 4 cho nhóm câu "Tôi có đủ điều kiện không?", "Tòa sẽ giao cho ai?". Mọi thay đổi phải đo lại trên cả 6 câu này và trên Dev v2 Positive, để không làm tăng hỏi lại nhầm với câu đủ dữ kiện.
- NEG_DEV_022 có điểm top-1 sau rerank 0,168 (lượt 1) và 0,156 (lượt 2) trên Corpus v1 (event `confidence_checked`), dưới cả ngưỡng đề xuất 0.3 (`reranking/proposed/confidence_conf_v3_20261204.yaml`, PR #89). Câu hỏi về "phiên bản luật nào" không khớp tốt với đoạn luật nào trong kho 28 văn bản; cần đo lại trên Corpus v3.
- Chạy lại script này sau khi có prompt mới và sau khi người duyệt ký file câu trả lời làm rõ.
