# Rà phạm vi G3 (dân sự liên quan) – ĐÃ ÁP DỤNG 30/11/2026 (user duyệt: loại nhóm A; nhóm B giữ văn bản có giá trị)

Tiêu chí giữ: dân sự/tố tụng dân sự, trẻ em, người cao tuổi, người khuyết tật, bình đẳng giới, cư trú, căn cước,
án phí, quốc tịch/xuất nhập cảnh liên quan gia đình. Loại: văn bản kỹ thuật, tài chính – kế toán nội bộ,
tổ chức bộ máy/nhân sự, hình sự, y tế chuyên môn, hỗ trợ kinh tế không liên quan gia đình.
Khi duyệt: thêm source key vào `SCOPE_DROPS` (scripts/build_corpus_v3.py) với lý do `out_of_scope: ...`.

## A. Rõ ràng ngoài phạm vi (đề xuất loại)
| doc_key | Nội dung |
|---|---|
| 292004qdbkhcn | Quản lý chất lượng mũ bảo hiểm trẻ em |
| 19052003qdbyt | Hướng dẫn chẩn đoán, xử trí viêm não cấp ở trẻ em |
| 212014ttbxd | QCVN xây dựng công trình cho người khuyết tật |
| 26tccdkt | Hạch toán kế toán phí tổn công trình tạm |
| 192016ttltbgddtb | Mã số, tiêu chuẩn chức danh nhân viên hỗ trợ giáo dục người khuyết tật |
| 2032011ttbtc | Hỗ trợ đơn vị sử dụng lao động dân tộc thiểu số |
| 752010qdttg | Hỗ trợ đơn vị sử dụng lao động dân tộc thiểu số |
| 2312005qdttg | Hỗ trợ doanh nghiệp lâm nghiệp, ban quản lý rừng |
| 252006ttbtc | Hỗ trợ doanh nghiệp nông, lâm nghiệp |
| 232023ttbgddt | Dạy tiếng Việt cho trẻ em dân tộc thiểu số trước lớp 1 |
| 202022ttnhnn | Chuyển tiền một chiều ra nước ngoài (ngân hàng) |
| 982001ttbtc | Kế toán phí xăng dầu |
| 192015ttltbkhcnb | Khuyến khích nghiên cứu khoa học, chuyển giao công nghệ |
| 452tctcnh | Biểu phí bảo hiểm nhân thọ |
| 352004ttltbtcbgddt | Tài chính dự án giáo dục tiểu học trẻ em khó khăn |
| 182009ttbkhcn, 092019ttbkhcn | QCVN an toàn đồ chơi trẻ em |
| 642016ttltbtcbvh | Cơ chế một cửa thẩm định đồ chơi |
| 262019ttbgtvt, 622014ttbgtvt | QCVN ô tô khách cho người khuyết tật |
| 262020ttbtttt, 282009ttbtttt | Tiêu chuẩn công nghệ hỗ trợ người khuyết tật tiếp cận thông tin |
| 172020ttbgddt | Chuẩn quốc gia ngôn ngữ ký hiệu |
| 45ttlb, 52ttlb | Thanh toán phí tổn chân tay giả cho thương binh |
| 922015ttbtc | Thuế GTGT/TNCN cá nhân cư trú (lọt vì chữ "cư trú") |
| 17byttt, 239ttg | Đổi tên trạm/vụ y tế |
| 92ttg, 1681998qdttg, 05cpb | Bổ sung thành viên / đổi chức danh ủy ban |
| 857nqubtvqh13 | Tổ chức lấy ý kiến dự thảo BLDS (thủ tục) |
| 7202008ubtvqh12, 293a2007ubtvqh12, 7812009ubtvqh12, 10362006nqubtvqh | Giao thẩm quyền xét xử hình sự (Điều 170 BLTTHS) |
| 562026ttbca | Quản lý người bị cấm đi khỏi nơi cư trú (tố tụng hình sự) |

## B. Biên – nên quyết định cùng TL
| doc_key | Nội dung |
|---|---|
| 532001ndcp | Thi hành hình phạt cấm cư trú, quản chế |
| 222007ttbca | Thông báo nơi cư trú của người vi phạm |
| 211999ttbldtbxh | Danh mục nghề được nhận trẻ em dưới 15 tuổi làm việc |
| 292008ttbldtbxh | Thẻ khám chữa bệnh trẻ em dưới 6 tuổi |
| 022004ttbyt, 352011ttbyt | Chăm sóc sức khỏe người cao tuổi |
| 332017ttbyt | Tư vấn sức khỏe sinh sản trẻ em |
| 1161998ttbtc | Quản lý tài chính Hội người cao tuổi |
| 712011ttbgtvt | Hỗ trợ người cao tuổi khi đi giao thông công cộng |
| 532025ttbkhcn (G2) | QCVN dịch vụ chứng thực thông điệp dữ liệu (chữ ký số, không phải chứng thực bản sao) |
| 158 (G2) | Sắc lệnh hòa giải vi phạm thuế quan |

## Quyết định nhóm B
- Giữ: 292008ttbldtbxh, 352011ttbyt, 332017ttbyt, 712011ttbgtvt (còn hiệu lực, quyền trẻ em / người cao tuổi).
- Loại: 532001ndcp, 222007ttbca (hình sự / vi phạm), 211999ttbldtbxh, 022004ttbyt (hết hiệu lực, 022004 thay bởi 35/2011), 1161998ttbtc (tài chính nội bộ), 532025ttbkhcn (QCVN chữ ký số), 158 (thuế quan).
- Tổng loại 44 (37 A + 7 B), ghi trong `SCOPE_DROPS` → `drops.csv` với lý do `out_of_scope (doc_key): …`.
