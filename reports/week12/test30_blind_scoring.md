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
