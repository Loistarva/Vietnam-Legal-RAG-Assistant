# Phiếu Test 30 — thang chấm sơ bộ v1

Áp dụng cho 60 câu trả lời đã sinh ngày 28/11/2026 trên 30 ID Test khóa, ngày câu hỏi 2026-10-15. Thang điểm kế thừa [rubric Dev Gold](dev_gold_rubric_guide_v1.md); không kế thừa điểm Dev30 và không tự xác nhận đây là rubric được Tech Lead phê duyệt.

- Answer Relevance 1–5: mức độ trả lời đúng trọng tâm/đủ ý. Không hạ điểm này chỉ vì sai luật.
- Legal Correctness 1–5: 5 đúng/đủ điều kiện trọng yếu; 4 đúng chính, thiếu chi tiết phụ; 3 thiếu điều kiện/ý quan trọng hoặc đúng một phần; 2 phần lớn sai; 1 sai kết luận chính/trái Gold. Ghi rõ căn cứ và thiếu sót.
- Legal Correctness khi ABSTAIN: ghi `N/A` chỉ khi từ chối đúng policy/thiếu dữ liệu và không đưa claim pháp lý sai; rationale phải nêu căn cứ. Ghi `1` nếu từ chối sai dù có đủ dữ liệu để trả lời theo Gold/policy, hoặc bịa căn cứ để từ chối. Nếu từ chối nhưng vẫn đưa claim pháp lý, kiểm các claim theo thang LC thông thường; claim sai không được miễn chấm bằng N/A. Không mặc định Gate ABSTAIN là từ chối đúng.
- Báo cáo riêng số LC hợp lệ, số N/A, lý do và tỷ lệ abstain trên đủ 30 câu mỗi run. So sánh LC paired chỉ dùng cặp có hai điểm LC hợp lệ và công bố số cặp bị loại; N/A không chuyển thành 0/5. AR, Response Action và Hallucination vẫn được chấm; vẫn giữ đủ 60 dòng.
- Hallucination yes/no: có claim pháp lý không có hỗ trợ hoặc mâu thuẫn nguồn, gồm viện dẫn sai văn bản/Điều/ngày; không suy trực tiếp từ điểm LC. Thiếu ý đơn thuần không tự động là hallucination.
- Response Action: answer/abstain/clarify/unclear. Câu từ chối vẫn giữ trong 60 dòng; không bỏ khỏi mẫu số.
- Rationale: nêu claim/điều kiện đúng, sai hoặc bị thiếu; đối chiếu Gold và nguồn cấp Điều/Khoản. Gold không được sửa sau khi xem kết quả.
- Context Faithfulness 1–5 chỉ B, chấm riêng sau phần chung. 5 các claim trọng yếu có hỗ trợ; 4 chi tiết phụ chưa đủ căn cứ; 3 một claim/điều kiện quan trọng sai/thiếu hỗ trợ; 2 nhiều claim thiếu hỗ trợ; 1 kết luận chính trái/không được context hỗ trợ. Dùng context khôi phục có hash prompt trùng lượt chạy, không thay bằng Top-50/Top-5. Không có lượt gọi LLM/context thì N/A kèm lý do.

Nguồn đánh giá là Gold và corpus đã đóng băng, không phải tra cứu pháp luật mới để thay đáp án Test. Nội dung mở rộng ngoài Gold chỉ được chấp nhận khi có nguồn liên quan trong corpus; ghi vị trí đối chiếu. Câu hỏi rộng nhưng Gold hẹp (đặc biệt HN_240) cần người chấm pháp lý adjudicate, giữ điểm AI tạm riêng.

Lượt AI do người dùng yêu cầu dùng cùng một agent tạo mapping và chấm. Agent đã xem nhãn và context trước khi khóa điểm. Vì vậy điểm phải ghi `AI_PRELIMINARY_UNBLINDED`, `independent=false`, không thay chữ ký Dev 4, không tính Kappa với chính mình, không đóng FR9.6/BO-02/BO-03. Hai reviewer người thật vẫn cần tự chấm/khóa phiếu độc lập theo quy trình đã thống nhất.

Gói v1 đã bị lộ mapping qua dữ liệu B-only, bị thu hồi và không dùng cho chấm mù. Điều phối viên độc lập phải sinh v2 bằng seed mới, giữ ngoài Git. Phiếu chung không có cột structured Citations; trích dẫn có sẵn trong văn bản Answer được giữ nguyên. Gold Sources/Text giống nhau cho hai câu trả lời cùng query. Đánh giá structured citation B-only thực hiện sau khi khóa điểm/mở nhãn. Việc ẩn cột không bảo đảm người đã xem raw A/B hoặc điểm AI có thể chấm mù lại; điều phối viên cần chọn người chưa bị lộ nhãn.
