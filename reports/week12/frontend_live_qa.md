# QA Live UI Sprint 12 — Legal RAG

**Ngày kiểm thử** 01/12/2026  
**Môi trường** Streamlit → API → Local, FastAPI ở chế độ live, Elasticsearch, Qdrant nhúng và Ollama.  
**Phiên bản** Nhánh `sprint12/UI`, HEAD `c56a4fb` khi lập báo cáo. Workspace có thay đổi UI chưa commit nên SHA này chỉ xác định commit nền.

## Kết quả

| Ca | Kỳ vọng | Quan sát trên UI | Kết luận |
| --- | --- | --- | --- |
| 1. Trả lời có căn cứ | Câu hỏi về điều kiện kết hôn hiển thị câu trả lời và căn cứ có thể mở trong Evidence Panel. | Panel mở được, hiển thị Điều 8 khoản 1 Luật Hôn nhân và gia đình 2014. Ngày tra cứu `2026-12-01` và tình trạng hiện nay đều hiển thị “Còn hiệu lực”. Nút “Mở nguồn văn bản” xuất hiện trong ảnh. | **PASS** · [Ảnh](screenshots/local_api_test_success.png) |
| 2. Hiệu lực tại ngày lịch sử (`FR4.3-AC2`) | Với câu hỏi về độ tuổi kết hôn theo Luật năm 1986 vào ngày `1995-06-01`, hiển thị riêng hiệu lực tại ngày tra cứu và tình trạng hiện nay. | `LEGAL_IN_SCOPE`, Grounding `PASS`. Panel trích Điều 5 Luật Hôn nhân và gia đình 1986, hiện “Còn hiệu lực” tại `1995-06-01`, khoảng hiệu lực `1987-01-03 → 2001-01-01` và tình trạng hiện nay “Hết hiệu lực”. | **PASS** · [Ảnh](screenshots/real_api_test1.png) |
| 3. Hỏi lại khi thiếu dữ kiện | Với câu hỏi đề xuất về việc có được giao quyền nuôi con sau ly hôn, UI hiển thị yêu cầu bổ sung dữ kiện. | `LEGAL_IN_SCOPE`, Grounding `PASS`. UI hiển thị câu trả lời tổng quát về quyền nuôi con tại `2026-12-01`. Lượt này chưa đi vào luồng hỏi lại. | **Chưa đạt kỳ vọng của ca thử** · [Ảnh](screenshots/real_api_test2.png) |
| 4. Từ chối khi thiếu căn cứ | Với câu hỏi dùng Luật năm 2000 để hỏi về kết hôn cùng giới tại `2026-10-15`, UI thông báo chưa đủ căn cứ và Evidence Panel rỗng. | `LEGAL_IN_SCOPE`, Grounding `NOT_RUN`. UI hiện “Chưa đủ căn cứ để trả lời” và panel ghi “Không có căn cứ trích dẫn”. | **PASS ở mức UI** · [Ảnh](screenshots/real_api_test3.png) |

## Số đo hiển thị

| Ca | Tổng (ms) | Retrieval (ms) | LLM (ms) | TTFT (ms) |
| --- | ---: | ---: | ---: | ---: |
| 2 | 42426 | 26760 | 15622 | 11411 |
| 3 | 48519 | 32473 | 16002 | 2275 |
| 4 | 31163 | 31121 | — | — |

Các số đo là giá trị hiển thị của từng lượt chạy. Ca 1 không có số đo trong ảnh.

## Kết luận

Ca Gate FAIL đã được kiểm tra trên UI qua [Mock URL ở Sprint 11](../week11/frontend_qa.md). Khi thử tái hiện trên API live với HN_300 tại ngày tra cứu `2026-10-15`, UI hiển thị `Grounding: PASS`. Dừng thử tái hiện live theo phạm vi đã thống nhất. Bằng chứng Gate FAIL của báo cáo là lượt chạy mock.

Ba trong bốn ca đạt kỳ vọng trên UI, gồm ca kiểm tra hiệu lực tại ngày lịch sử. Để xác nhận luồng hỏi lại, cần chạy một ca live đã được nhóm API xác nhận trả `NEEDS_CLARIFICATION`. Ảnh ca từ chối xác nhận hành vi UI. Mã lý do API và việc mở URL nguồn vẫn cần kiểm tra bằng response hoặc thao tác trên UI.
