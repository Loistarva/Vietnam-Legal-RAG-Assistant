# Sprint 12 — Nghiệm thu phần việc chung

Đối chiếu trên `origin/testing` tại `29ceb77` (PR #70). Mã hỏi lại, sinh lại có giới hạn và truy vết retrieval đã có trên SHA này. Ma trận truy vết ghi riêng bằng chứng thực hiện và điều kiện nghiệm thu.

| Hạng mục | Bằng chứng và việc còn lại |
| --- | --- |
| NFR6.2-AC1 | CI chạy `python scripts/check_requirement_markers.py`. Test cục bộ xác nhận marker trỏ tới tiêu chí không có trong SRS trả mã 1. Kiểm hiện tại phát hiện 12 yêu cầu GĐ1/GĐ2 đã duyệt thiếu marker hoặc bằng chứng ghi rõ trong ma trận. Danh sách phản ánh mức độ truy vết, chưa phải kết luận rằng cả 12 yêu cầu thiếu triển khai. |
| Carry-over live E2E | Báo cáo lưu 13/13 ca đạt trên `7d3c174` ([live E2E](live_e2e.md)). Chờ một lượt xác nhận trên SHA nghiệm thu chung với API, Streamlit, retrieval và Ollama. Các cổng mặc định của dịch vụ chưa lắng nghe trong môi trường kiểm tra. |
| BO-04 | Chờ API live có danh mục `missing_facts` của Dev 3, chạy 26 ca và báo đạt/tổng cho cả bốn nhóm, kèm nguồn abstain. Không dùng số liệu fixture để kết luận. |
| BO-05 / NFR2.1 | Đã có 30 ca live, p95 54 ms tới event status trên `7d3c174`. Chờ xác nhận máy tham chiếu D-10 và máy/SHA dùng ở lượt nghiệm thu. [Báo cáo latency](nfr21_ttfb.md) |
| Test 30 | Checker trên `29ceb77` xác nhận artifact precompute hợp lệ. Nhật ký của Dev 5 tại `origin/results/test30-s12` (`652a907`) ghi đã chạy một lượt A và một lượt B với prompt v1.2 đã chốt. Reviewer độc lập nhận bản bàn giao giới hạn truy cập và giữ khóa chấm mù. Chờ hai phiếu và tổng hợp KPI; không chạy lại. |
| FR1.8-AC1 / NFR7.3 | Còn xác nhận độc lập holdout và xác nhận của người duyệt pháp lý. Báo cáo tự động không thay sign-off. [Audit holdout](router_holdout_similarity.md) |
| NFR5.2-AC1 | Chờ thử API và batch đồng thời trên Qdrant server. Kho Qdrant nhúng chỉ dành cho một tiến trình. |

Các nhánh Dev 3 và kết quả Test 30 đã được fetch. Danh mục chính thức và quyết định về nhánh kết quả vẫn được quản lý qua luồng review của từng chủ sở hữu.
