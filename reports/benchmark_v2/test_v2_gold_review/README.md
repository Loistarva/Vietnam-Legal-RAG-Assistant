# Rà Gold Benchmark v2 Test (06/12/2026)

Tập: Benchmark v2 Test, 150 Positive + 60 Negative, kho Corpus v3 `corpus_20261204_4ae872b21b54`.
Đầu vào: bản nháp `data/staging/benchmark_v2_20261201/drafts/test_positive.jsonl` (sha256 LF `437bef84…dec46`)
và `test_negative.jsonl` (`0d57a7b8…d948`).
Đầu ra: `data/benchmark/test_v2/test_positive.jsonl` (`b0cbb00d…7f57f`) và `test_negative.jsonl` (`f561be28…cfd1b`).

## Cách rà

- Người rà: Claude (12 lô, mỗi lô một phiên độc lập theo `review_instructions.md`). Mỗi câu Positive được đối chiếu
  với nội dung Điều được trích trong `chunks_v3.jsonl` và metadata hiệu lực tại `as_of_date`; mỗi câu Negative được
  đối chiếu với `negative_policies` (`benchmark_v2_config.json`) và phạm vi `configs/legal_scope.yaml`.
- Người xác nhận: Dev 5 (tech lead) duyệt danh sách sửa ở mục "Các câu đã sửa" trước khi khóa tập.
- **Không có rà chéo độc lập và không tính Cohen's κ.** Mọi báo cáo dùng Test v2 phải ghi rõ điều này
  (quyết định Dev 5 ngày 06/12/2026). Test 30 (freeze v1) vẫn giữ quy trình chấm mù hai người.
- Không ai chạy hệ thống RAG trên Test v2 trong lúc rà; tập chưa nằm trong `docs/freezes/consumed_test_sets.json`.
  Cập nhật 07/12/2026: lượt official đã chạy ngày 06/12/2026 và tập đã được ghi vào danh sách trên; kết quả ở
  [Test v2 official](../test_v2_official/README.md).

## Kết quả

| | Đồng ý | Cần sửa | Tổng |
|---|---:|---:|---:|
| Positive | 123 | 27 | 150 |
| Negative | 59 | 1 | 60 |

Áp dụng bằng script (`apply_log.json`, `applied_changes.jsonl`):

- `fix` của 28 câu cần sửa: thay nguyên trường do người rà đề xuất (câu hỏi, đáp án mẫu, `gold_citations`,
  `as_of_date`, `domain_group`, `rationale`).
- `clause_refine` ở 107 nhóm citation: citation cấp Điều được tách thành các Khoản thực sự chứa đáp án, chỉ khi mọi
  Khoản đó có trong kho. Đây là thay đổi trung tính về nội dung, giúp chấm Citation ở cấp Khoản.
- 76 `suggestion` (ý kiến không bắt buộc) **không** áp dụng.
- Tổng 99 câu đổi nội dung: `gold_citations` 94, `reference_answer` 14, `question` 6, `as_of_date` 4,
  `domain_group` 1, `rationale` 1. Mọi câu có `gold_verified: true`, `annotation.adjudicator: "Dev5"`.

Kiểm tra sau khi áp dụng: mọi `gold_citations` khớp ID chấm điểm (`{document_id}_art_{n}` và
`{document_id}_art_{n}_clause_{k}` lấy từ `chunk_id`) trong `chunks_v3.jsonl`, không thiếu citation nào.
Phân bố Positive theo mức Gold: 86 câu toàn Khoản (chấm Citation cấp Khoản), 38 câu toàn cấp Điều hoặc cả văn
bản, 26 câu lẫn hai mức (chấm cấp Điều). 24 câu dẫn cả văn bản (án lệ "Nội dung án lệ", nghị quyết hoặc thông tư
liên ngành "Toàn văn"); runner chấm các citation này theo văn bản.

## Các câu đã sửa

| ID | Lỗi | Trường sửa |
|---|---|---|
| V2_TEST_NEG_032 | NEG_ANSWERABLE: kho có Điều 6 TT 01/2020/TT-BTP trả lời được | question, rationale |
| V2_TEST_POS_004 | ANSWER_INCOMPLETE (Án lệ 54/2022/AL nêu ba yếu tố) | reference_answer |
| V2_TEST_POS_007 | Điều 2 QĐ 376/QĐ-BTP không có trong kho; đổi vế 2 sang Điều 11 Quy chế mẫu | question, reference_answer, gold_citations |
| V2_TEST_POS_020 | Điều 24 Luật GĐTP đã được Luật 56/2020/QH14 thay | gold_citations, reference_answer |
| V2_TEST_POS_021 | Thiếu khoản 2 Điều 2 NĐ 92/2008/NĐ-CP | gold_citations, reference_answer |
| V2_TEST_POS_030 | Thiếu khoản 3 Điều 5 NĐ 125/2021/NĐ-CP | gold_citations, reference_answer |
| V2_TEST_POS_040 | Câu hỏi không neo thời điểm (NQ 02/2004/NQ-HĐTP) | question |
| V2_TEST_POS_043 | Án lệ 62/2023/AL cần kèm căn cứ cấp dưỡng hiện hành | question, reference_answer, gold_citations |
| V2_TEST_POS_045 | Án lệ 54/2022/AL không giải quyết theo ngoại lệ "mẹ không đủ điều kiện" | question, reference_answer |
| V2_TEST_POS_049, 053, 055 | Tiêu chí thỏa thuận nằm ở khoản 3 Điều 81 Luật HNGĐ | gold_citations |
| V2_TEST_POS_057 | Tuổi kết hôn: điểm a khoản 1 Điều 8 Luật HNGĐ | gold_citations |
| V2_TEST_POS_072 | "Điều 17a" thuộc NĐ 82/2020 (bổ sung bởi NĐ 117/2024) | gold_citations |
| V2_TEST_POS_081 | Không còn UBND cấp huyện tại as_of 01/12/2026 | gold_citations, reference_answer |
| V2_TEST_POS_083 | Căn cứ trực tiếp: điểm b khoản 4 Điều 2 TTLT 01/2016 | gold_citations, reference_answer |
| V2_TEST_POS_092 | TT 64/2017/TT-BTC có thời hạn áp dụng | as_of_date, domain_group |
| V2_TEST_POS_108 | Điều 25 Luật GĐTP đã được Luật 56/2020/QH14 thay | gold_citations, reference_answer |
| V2_TEST_POS_111 | Điều 55 Luật TTTP 08/2007 sửa bởi Luật 81/2025/QH15 | gold_citations, reference_answer |
| V2_TEST_POS_112 | Luật 08/2007 hết hiệu lực từ 01/7/2026 | gold_citations, reference_answer |
| V2_TEST_POS_113 | NĐ 92/2008 không còn áp dụng với tương trợ tư pháp dân sự | as_of_date, question |
| V2_TEST_POS_128, 129 | Chương IV NĐ 28/2012/NĐ-CP bị thay (người rà dựa vào hiểu biết ngoài kho, cần Dev 4 xác nhận) | as_of_date |
| V2_TEST_POS_130, 135, 140 | Điều kiện kê biên nằm ở khoản 1, 2 Điều 7 NQ 02/2020/NQ-HĐTP | gold_citations |
| V2_TEST_POS_142 | Khoản 1 Điều 23 Luật Cư trú 2006 đã sửa bởi Luật 36/2013/QH13 | gold_citations, reference_answer |
| V2_TEST_POS_148 | Đáp án chỉ nêu từ khóa án lệ | reference_answer |

V2_TEST_POS_007 giữ citation `964vbhnbtp` Điều 2 Khoản 1: chunk `964vbhnbtp_art_2_clause_1_chunk_1` có trong kho
nhưng `clause_ref` rỗng vì Khoản 2–3 dính vào Khoản 1 (lỗi tách, chuyển Dev 4).

## Ghi chú chuyển tiếp (không sửa Gold)

- `validity_check` (20 câu): văn bản cần Dev 4 kiểm metadata hiệu lực, ví dụ `922008ndcp`, `282012ndcp`,
  `09ttln`, `022000nqhdtp`, `822020ndcp`. Danh sách đầy đủ trong `apply_log.json`.
- `corpus_note` (49 câu): lỗi tách Điều/Khoản, phần Quyết định bị bỏ khi tách (`376qdbtp` Điều 1–4), VBHN thiếu
  phiên bản. Chuyển Dev 4.
- `router_note` (4 câu Negative): hải quan, kinh doanh bảo hiểm, kế toán–kiểm toán, đầu tư–du lịch chưa có nhóm
  trong `excluded_fields` của `configs/legal_scope.yaml`. Chuyển Router v6.1.

## Quản lý tập

Theo quyết định TL ngày 04/12/2026, bản nháp Test v2 không vào git trước khi chạy chính thức; thư mục này và
`data/benchmark/test_v2/` cũng chưa commit. Sau khi khóa (`docs/freezes/test_v2/test_v2_freeze.json`) và chạy
`scripts/run_test_v2_official.py`, tập được ghi vào `consumed_test_sets.json` và mới cân nhắc công bố.
