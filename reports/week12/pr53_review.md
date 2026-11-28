# Rà soát PR #53 — chấm Dev Gold 30 của Dev 4

Cập nhật ngày: 28/11/2026, Asia/Saigon (rà soát gốc ngày 26/11/2026). **PR #53 đã được merge vào `origin/testing` tại commit `5e745af` (26/11/2026 15:31) và đã được tích hợp vào nhánh này qua commit merge `fc0466d`.** Phần kiểm chứng dữ liệu dưới đây được giữ làm hồ sơ đối chiếu lịch sử; không còn áp dụng phương án đóng PR #53. Nếu cần hoàn tác ảnh hưởng của PR #53 trên `testing` (khôi phục workbook chung `evaluation/results/dev/blinded_ab_scoring_v1.*` hoặc gỡ `evaluation/results/dev/context_faithfulness_b_only_v1.csv`), cần mở một PR/commit revert riêng có phê duyệt của quản lý nhánh.

## Trạng thái và phạm vi

- [PR #53](https://github.com/Loistarva/Vietnam-Legal-RAG-Assistant/pull/53): `Complete A/B Evaluation Scoring for Dev Gold 30 - DEV4`, **đã MERGED** vào `origin/testing` tại commit `5e745af529305d20a35bd86548d1796ec778b38` (26/11/2026 15:31 +0700) và đã được tích hợp vào nhánh `feature/sprint12-dev4-Router-Retrieval-and-Knowledge-Base` qua commit merge `fc0466d`.
- Head `ab-evaluation-scoring-integrity` tại lúc rà soát gốc (26/11): `f4fa6c6ff8844265faacebdaa42aee269a1d76a2` (sau đó merge cùng `bcfc0b8` vào `5e745af`), ba file thay đổi: `evaluation/results/dev/blinded_ab_scoring_v1.csv`, `evaluation/results/dev/blinded_ab_scoring_v1.xlsx`, `evaluation/results/dev/context_faithfulness_b_only_v1.csv`.
- Mốc đối chiếu lịch sử trước khi PR #53 merge: HEAD `testing` tại `c266983c9a5b6d802f8ff87f5036c9637fd3a9ac`, merge-base `c1e9f12be503f05f07aeaca76bc1d06cd9c85d3c`, mô phỏng `git merge-tree --write-tree` thành công (tree `43de9e10de420c990a8726dc1ae47ea9c427a1d7`).

## Nội dung còn giá trị và phần đã có trước đó trên `testing` (đối chiếu lịch sử 26/11)

| File trong PR #53 | Bản tương ứng đã có từ trước trên testing | Kết luận đối chiếu trước merge |
| --- | --- | --- |
| `evaluation/results/dev/blinded_ab_scoring_v1.csv` | `evaluation/results/dev/Blind_scroring/blinded_ab_scoring_v1_dev4.csv` | Trùng từng byte; SHA-256 cả hai `b0f84ccf3f822ba842b78838166823ee8c0a3fe5e90d940f50fcff375abc3017` |
| `evaluation/results/dev/blinded_ab_scoring_v1.xlsx` | `evaluation/results/dev/Blind_scroring/blinded_ab_scoring_v1_dev4.xlsx` | Trùng từng byte; SHA-256 cả hai `1219632646523dae740705a08065a9cf6c820af7162812b545ee3aadd157cbbb` |
| `evaluation/results/dev/context_faithfulness_b_only_v1.csv` | `evaluation/results/dev/Blind_scroring/context_faithfulness_b_only_v1.csv` | Cùng 30 Query ID; mọi ô của các cột chung bằng nhau. Bản PR có thêm cột `Blind ID` |

Trước khi PR #53 được merge tại `5e745af`, commit `34ce14c89748a916ac6aa3b462aa01e2aff2030e` đã đưa phiếu Dev4 vào thư mục theo từng rater, commit `d07de3cd2d27ecd31372cfede0e5c7856e9d4c61` thêm phiếu Dev3 và báo cáo Dev30, còn commit `39e33cdd` bỏ `Blind ID` ở các file kết quả liên quan.

Giá trị của PR #53 là điểm/rationale gốc Dev4 và Context Faithfulness B-only. Không đánh giá lại nội dung pháp lý hoặc tự sửa điểm trong lượt rà soát này.

## Kiểm dữ liệu độc lập (hồ sơ đối chiếu 26/11)

Kiểm trực tiếp blobs tại hai SHA lịch sử (`c266983c` và `f4fa6c6f`) bằng Python CSV parser và đọc XML bên trong XLSX, không sửa workbook hoặc score:

- Phiếu mù: 60 dòng, 60 Blind ID duy nhất, 13 cột; Grader đều Dev4; ngày đều `2026-10-15`.
- Bảy cột đầu vào so với phiếu chung trước merge trên testing: 0 ô thay đổi. Các trường chấm/rationale đều đủ; AR/LC đều trong 1–5.
- CSV và sheet XLSX của PR khớp toàn bộ giá trị, gồm header và 60 dòng.
- XLSX PR có sheet `Blind Scoring`; template chung trước merge trên testing có `Blind scoring` và `Quick guide`. Khi PR #53 được merge tại `5e745af`, workbook chung `evaluation/results/dev/blinded_ab_scoring_v1.xlsx` đã được thay bằng bản Dev4 thiếu `Quick guide`.
- B-only: 30 dòng; 29 điểm số và một N/A; các giá trị 5/4/3/1 có số lượng 22/2/4/1. Bản trong `Blind_scroring/` giữ nguyên điểm, answer, payload, rationale, provenance và grader so với PR, chỉ không có cột Blind ID.
- JSON kết quả đối chiếu lịch sử: [pr53_review_checks.json](pr53_review_checks.json). Hash so sánh là bytes gốc trong Git, không chuẩn hóa LF.

Không đọc mapping riêng hoặc mở điểm Test 30. Không suy ra tính độc lập lịch sử chỉ từ nhãn Grader hoặc điểm đầy đủ. Không chạy lại Qwen/retrieval. Không kiểm giao diện hiển thị Excel; kiểm tính đồng bộ dữ liệu qua XML.

## Hệ quả sau khi PR #53 đã merge và hướng xử lý

1. Do PR #53 **đã được merge vào `origin/testing` tại commit `5e745af` (26/11 15:31)** và đã đi vào nhánh hiện tại qua `fc0466d`, phương án "đóng PR #53" trong bản rà soát trước đây không còn hiệu lực.
2. Merge `5e745af` đã ghi điểm Dev4 vào đường dẫn chung `evaluation/results/dev/blinded_ab_scoring_v1.csv` và `evaluation/results/dev/blinded_ab_scoring_v1.xlsx` (bỏ sheet `Quick guide`), đồng thời thêm `evaluation/results/dev/context_faithfulness_b_only_v1.csv` (có cột `Blind ID`) song song với bộ file trong `evaluation/results/dev/Blind_scroring/`.
3. Bản thân bộ điểm theo rater (`Blind_scroring/blinded_ab_scoring_v1_dev4.*`, `Blind_scroring/context_faithfulness_b_only_v1.csv`) và báo cáo tổng hợp Dev30 (`reports/evaluation/week09_zero_shot_vs_rag_20261116.md`) vẫn được giữ nguyên vẹn.
4. **Hướng xử lý đề xuất:** nếu cần hoàn tác ảnh hưởng của PR #53 trên `testing` (khôi phục workbook/CSV chung về bản template trước `5e745af` và gỡ `evaluation/results/dev/context_faithfulness_b_only_v1.csv`), phải mở một **PR hoặc commit revert riêng có phê duyệt của quản lý nhánh**, không chỉnh sửa hay xóa đè trong PR tích hợp Dev 4 + Dev 5 này.
