# Gói phiếu Test 30 và chấm AI sơ bộ

## Gói phiếu trống

Nhánh chuẩn bị: `feature/sprint12-test30-blind-scoring`. Phiếu tại `evaluation/results/test/blind_scoring_test30_v1/test30_blind_scoring_v1.csv`, UTF-8 BOM, phân cách dấu chấm phẩy; workbook XLSX cùng tên có cùng 60 dòng. Mỗi dòng là một câu trả lời, ẩn nhãn A/B, ID query, prompt, model và đường dẫn run. Giữ nguyên answer và nguồn trích dẫn, chuẩn hóa cách hiển thị nguồn theo cùng quy tắc. Các cột điểm và Grader để trống.

Mapping, seed, hash answer và ContextPayload khôi phục nằm trong `.venv/test30_blind_private_v1/mapping.json`, chỉ lưu local, không commit/push. Không gửi file này cho người muốn tự chấm mù. Seed được ghi trong key để điều phối viên tái lập thứ tự; không công bố seed trước khi khóa hai phiếu. Không có mapping trong sheet ẩn của XLSX.

Gold đã kiểm đúng `docs/test_gold_freeze.json`; nguồn Gold nguyên văn kèm theo phiếu để người chấm đối chiếu. [Rubric Test30 sơ bộ](../../evaluation/rubrics/test30_rubric_v1.md) kế thừa thang Dev Gold, không tự coi là đã được duyệt.

## Context cho phần B-only

Trace historical chỉ ghi loại nguồn, không chứa nguyên văn ContextPayload. Script khôi phục deterministic từ artifact rerank + parents/corpus hiện có, chạy pipeline đến bước tạo prompt rồi dừng **trước Gateway**. Chỉ nhận context khi SHA-256 prompt dựng lại trùng `retrieval_trace.prompt_sha256` của lượt official. 29/29 câu có gọi LLM đã khớp; HN_036 dừng confidence, không dựng context giả. Không chạy lại retrieval/reranker/Qwen và không chỉnh raw results.

Kết quả này là bằng chứng khôi phục có kiểm hash, không đổi trace lịch sử thành đầy đủ. Không đưa context B-only vào phiếu chung trước khi hai người chấm khóa điểm vì làm lộ B.

## Lượt AI được yêu cầu

Người dùng yêu cầu cùng agent tạo mapping và tự chấm trước. Đây là **chấm AI sơ bộ, không mù và không độc lập**; không ký tên người dùng/Dev 4 như một reviewer người thật. Phiếu trống vẫn phục vụ người chấm khác; người đó chỉ dùng nhánh chuẩn bị và không xem kết quả AI hoặc key trước khi tự chấm.

Điểm AI được lưu riêng trên `feature/sprint12-dev4-Router-Retrieval-and-Knowledge-Base`, không điền vào template chung và không thay điểm Dev30. Không coi phiếu này là người chấm thứ hai độc lập và không tự tính Weighted Kappa bằng cách nhân bản phiếu AI. Kết luận pháp lý và các trường hợp cần adjudicate vẫn chờ người có trách nhiệm xác nhận.

## Tái lập và kiểm nhận

```powershell
python scripts/check_test30_handoff.py
python scripts/prepare_test30_blind_scoring.py --output <thu_muc_packet_moi> --private-dir .venv/<thu_muc_key_moi>
```

Script từ chối ghi đè key/gói có sẵn, không in câu trả lời hoặc mapping. Phiếu sinh lại có seed mới; không thay thế gói đã phát cho người chấm. `packet_manifest.json` ghi hash input, CSV và freeze. Kiểm 60 Blind ID duy nhất, 30 câu mỗi run qua mapping riêng, mọi ô chấm trống, CSV/XLSX khớp, không có key/seed/query_id/run trong phiếu chung trước khi commit.

## Kết quả AI sơ bộ trên nhánh Dev 4

Phiếu trống đã lưu ở commit `f5e08cba` trên nhánh tạo phiếu. Nhánh Dev 4 nhận cùng commit rồi tạo gói **riêng** `evaluation/results/test/dev4_test30_ai_preliminary_v1/`:

- `test30_dev4_ai_preliminary_v1.csv` và `.xlsx`: 60 dòng AR, LC, Hallucination, Response Action, rationale và nguồn Gold. Grader là `Codex AI — hỗ trợ Dev4`; từng dòng ghi `AI_PRELIMINARY_UNBLINDED`, `Human Review Required=yes`.
- `test30_context_faithfulness_b_only_ai_v1.csv`: 30 dòng B, 29 có điểm, một N/A vì không có model call/context.
- `reconstructed_contexts_b_only.jsonl`: sidecar dẫn xuất có 29 ContextPayload, đối chiếu bằng hash prompt gốc. Không sửa trace/answer historical.
- `main_score_snapshot.json` và `scoring_manifest.json`: snapshot/hash và thống kê. Snapshot xác nhận mapping/context đã được xem trước khi chấm; không phải khóa điểm mù của người thật.

| Chỉ số AI sơ bộ | A | B |
| --- | --- | --- |
| Số dòng được xem xét | 30 | 30 |
| Answer Relevance trung bình, thang 1–5 | 4,0667 (30 điểm) | 4,5000 (30 điểm) |
| Legal Correctness trung bình trên các dòng có điểm | 1,9667 (30 điểm) | 4,1379 (29 điểm, 1 N/A) |
| Hallucination yes, nhận định AI cần kiểm lại | 27/30 | 2/30 |
| Context Faithfulness | Không áp dụng | 4,8621 trên 29 điểm; 1 N/A |

**Mẫu số LC khác nhau:** câu B từ chối không nêu claim pháp lý, nên LC=N/A thay vì tự xem là đúng luật hay gán sai luật. Câu đó vẫn tính trong 30 dòng, AR và tỷ lệ Hallucination. Đây là quy ước sơ bộ để người chấm xác nhận; không so sánh hai mean LC như metric official hoặc giấu abstention. Nếu rubric được phê duyệt chọn cách khác, phải tạo phiên bản phiếu mới, giữ nguyên phiếu AI gốc.

Các nhận định phải được kiểm lại: thiếu ý trọng yếu dù có nguồn đúng; trường hợp câu hỏi rộng hơn Gold (HN_240); suy rộng điều kiện hòa giải có áp dụng tập quán (HN_112); phần khái quát cơ quan có thẩm quyền ngoài đoạn đã cấp (HN_193); các trường hợp chấm Hallucination chỉ vì claim pháp lý mở rộng chưa được nguồn trong phiếu chứng minh. Không chỉnh Gold hoặc prompt theo các nhận định này trên Test.

Không có rater người thật thứ hai nên **Weighted Kappa chưa tính**. Không tạo rater Dev 2 giả, không nhân bản phiếu AI và không tự kết luận KPI BO-02/BO-03 đạt. FR9.6 vẫn Một phần. Hai người chấm cần duyệt rubric/packet và chấm riêng trước khi tổng hợp chính thức.

Kiểm tra đã thực hiện: 60/60 Blind ID, answer/Gold/ngày/nguồn giữ nguyên so với template; CSV và XLSX có cùng dữ liệu nguồn và điểm; thời gian XLSX hiển thị UTC tới mili giây, CSV/manifest giữ dấu thời gian đầy đủ. 29 context khớp hash prompt official, 0 model call. 16 unit test cho chuẩn bị phiếu và handoff pass; Ruff và `git diff --check` pass. Điểm là đánh giá nội dung do assistant đọc và gán, không tính từ Gate, lexical score hoặc mô hình Qwen chạy lại.
