# RECOVER35 staging text recovery

20 recovered and 15 still missing across 35 targets. All overrides replace the body with an offline source record.

Both datasets were searched for number matches and duplicates, then for same-date number variants and overlapping titles. None of the 179 candidate TVPL IDs with matching dates were indexed in the shard map, so ID filters were applied across all 11 content shards. Candidate metadata and selected IDs are in `recovery_candidates.csv`. Counts below use the manifest’s chars field before normalization.

One network probe to the VBPL document page for item 10440 failed before HTTP (curl 35, Schannel SEC_E_NO_CREDENTIALS). No attachment URL was found in the matching offline records. Zero files downloaded.

| doc_key | reason | outcome | source used | chars before → after | evidence | where searched if still_missing |
|---|---|---|---|---:|---|---|
| 152019ttbgddt | attachment_missing | still_missing | — | 2379 → 2379 | — | VBPL 156599 and TVPL 424614 stop at the signing block or file placeholder. Braille standard absent. |
| 5qdbnv | attachment_missing | recovered | vbpl:1499 | 1381 → 10298 | “Điều 14: Việc sửa đổi điều lệ này do Bộ trưởng Bộ Nội vụ quyết định.” | — |
| 2068qdqlxnc | attachment_missing | recovered | tvpl:66185 | 1403 → 11038 | “Mẫu TK-PNTE” | — |
| 092008qdbtp | attachment_missing | recovered | tvpl:82599 | 1107 → 19938 | “Điều 4. Giữ gìn và không ngừng nâng cao uy tín nghề nghiệp” | — |
| 4101vbhnbtp | attachment_missing | still_missing | — | 19492 → 19492 | — | VBPL 169236 empty. TVPL 619699 is the existing fallback and lacks the nationality forms. |
| 082008qdbtp | attachment_missing | recovered | tvpl:82609 | 1612 → 20085 | “Điều 4. Nguyên tắc hoạt động và quản lý Quỹ” | — |
| 092007qdbtp | attachment_missing | recovered | tvpl:56435 | 2029 → 291587 | “2.1. Mẫu chứng từ kế toán Hành chính sự nghiệp” | — |
| 10522007qdctn | attachment_missing | recovered | tvpl:56901 | 998 → 362705 | “CÔNG DÂN VIỆT NAM HIỆN CƯ TRÚ TẠI ĐÀI LOAN XIN THÔI QUỐC TỊCH VIỆT NAM” | — |
| 512002qdbtp | no_content | still_missing | — | 0 → 0 | — | VBPL 170412 empty. No same-date TVPL text or second copy of the ethics standard. |
| 08ttltbtcbtpbng | no_content | recovered | vbpl:37188 | 0 → 4523 | “1. Nhập quốc tịch Việt Nam: 2.000.000 đ;” | — |
| 05vbhnbtp | no_content | recovered | tvpl:648538 | 0 → 47212 | “Điều 4. Chính sách của Nhà nước về trợ giúp pháp lý” | — |
| 472006qdbtc | attachment_missing | recovered | tvpl:14146 | 1084 → 9666 | “Điều 4: Sử dụng Quỹ” | — |
| 81ttlbli | no_content | still_missing | — | 80 → 80 | — | VBPL 10440 has only the heading. Number variants and notarial fee titles yielded no same-date text. |
| 5798vbhnbtp | attachment_missing | still_missing | — | 52165 → 52165 | — | VBPL 182317 empty. Existing TVPL 674154 ends with amendment notes and lacks the form templates. |
| 392009ttbgddt | attachment_missing | recovered | tvpl:101032 | 1693 → 22419 | “Điều 4. Mục tiêu giáo dục hoà nhập” | — |
| 052008qdbtp | attachment_missing | recovered | tvpl:65778 | 1267 → 34539 | “Điều 4. Điều kiện để làm cộng tác viên” | — |
| 841992ttltbtcbtp | no_content | recovered | tvpl:42319 | 0 → 10402 | “2- Mức thu lệ phí công chứng phải niêm yết tại trụ sở Phòng công chứng Nhà nước.” | — |
| 532025ttbkhcn | attachment_missing | recovered | tvpl:687564 | 2520 → 25133 | “2.1.1. Yêu cầu đối với kỹ thuật mật mã và chữ ký số” | — |
| 022013ttbtp | attachment_missing | recovered | tvpl:163687 | 1453 → 44229 | “Điều 4. Vụ việc trợ giúp pháp lý có chất lượng” | — |
| 5722004qdbtp | attachment_missing | still_missing | — | 2096 → 2096 | — | TVPL 5516 contains parts I–II of five. Ends “Xem tiếp Công báo số 30 + 31”. Remaining parts absent. |
| 24420161tbtc | no_content | recovered | vbpl:118551 | 0 → 7975 | “Điều 4. Mức thu phí” | — |
| 10vbhnbtp | no_content | recovered | tvpl:649825 | 0 → 234654 | “Điều 40. Thủ tục thông báo trực tiếp cho cá nhân” | — |
| 012017nqhdtp | attachment_missing | still_missing | — | 1071 → 1071 | — | TVPL 320325 lists 93 form titles then a file placeholder. Actual templates absent. |
| 372010qdttg | attachment_missing | recovered | tvpl:104608 | 884 → 14896 | “Điều 4. Điều kiện công nhận xã, phường đạt tiêu chuẩn xã, phường phù hợp với trẻ em” | — |
| 622014ttbgtvt | attachment_missing | recovered | tvpl:258005 | 1460 → 40529 | “QUY CHUẨN KỸ THUẬT QUỐC GIA VỀ Ô TÔ KHÁCH THÀNH PHỐ ĐỂ NGƯỜI KHUYẾT TẬT TIẾP CẬN SỬ DỤNG” | — |
| 71qdbtp | attachment_missing | still_missing | — | 6830 → 6830 | — | TVPL 642492 already supplies a procedure list, then a file placeholder. No fuller copy in either dataset. |
| 361qdbtp | attachment_missing | still_missing | — | 7449 → 7449 | — | TVPL 691027 already supplies a procedure list, then a file placeholder. No fuller copy in either dataset. |
| 1848qdbtp | attachment_missing | still_missing | — | 2786 → 2786 | — | TVPL 664270 ends at a file placeholder. No same-document procedure appendix in VBPL or another TVPL record. |
| 169qdbtp | attachment_missing | still_missing | — | 4773 → 4773 | — | TVPL 466664 already supplies a procedure list, then a file placeholder. No fuller copy in either dataset. |
| 4425qdbtp | attachment_missing | still_missing | — | 1620 → 1620 | — | TVPL 133006 ends at a file placeholder. No same-document procedure appendix in VBPL or another TVPL record. |
| 42vbhnbca | attachment_missing | still_missing | — | 20584 → 20584 | — | TVPL 680271 ends with amendment notes. Same-date circulars numbered 39 and 41 concern other documents. |
| dp_1990qdubnd | no_content | still_missing | — | 0 → 0 | — | VBPL hhtquyetdinh_801 empty. No matching TVPL record or second VBPL text for the HCMC repeal. |
| dp_464nqhdnd | no_content | recovered | tvpl:686129 | 0 → 3176 | “Điều 1. Bãi bỏ toàn bộ các Nghị quyết” | — |
| dp_072025nqhdnd | no_content | recovered | tvpl:680407 | 0 → 5459 | “3. Chứng thực chữ ký của người dịch trong các giấy tờ, văn bản từ tiếng nước ngoài sang tiếng Việt” | — |
| dp_122026qdubnd | no_content | still_missing | — | 0 → 0 | — | VBPL 187895 empty. Same-date Nghệ An 11/2026 concerns a different decision. No matching TVPL body. |

## Identity of the selected copies

| doc_key | source number | matching issue date | source title |
|---|---|---|---|
| 5qdbnv | 5/QĐ-BNV | 12/02/1980 | Quyết định số 5/QĐ-BNV Ban hành Điều lệ quản lý nghề chứa trọ |
| 2068qdqlxnc | 2068/QĐ-QLXNC | 08/05/2008 | Quyết định 2068/QĐ-QLXNC năm 2008 về các biểu mẫu dùng cho phụ nữ, trẻ em bị buôn bán từ nước ngoài trở về do Cục trưởng Cục quản lý xuất nhập cảnh ban hành |
| 092008qdbtp | 09/2008/QĐ-BTP | 08/12/2008 | Quyết định 09/2008/QĐ-BTP về Quy tắc nghề nghiệp trợ giúp pháp lý do Bộ trưởng Bộ Tư pháp ban hành |
| 082008qdbtp | 08/2008/QĐ-BTP | 08/12/2008 | Quyết định 08/2008/QĐ-BTP về Quy chế tổ chức và hoạt động của Quỹ Trợ giúp pháp lý Việt Nam do Bộ trưởng Bộ Tư pháp ban hành |
| 092007qdbtp | 09/2007/QĐ-BTP | 08/10/2007 | Quyết định 09/2007/QĐ-BTP sửa đổi Quyết định 572/2004/QĐ-BTP Ban hành Chế độ Kế toán nghiệp vụ thi hành án do Bộ trưởng Bộ Tư pháp ban hành |
| 10522007qdctn | 1052/2007/QĐ-CTN | 14/09/2007 | Quyết định 1052/2007/QĐ-CTN về việc cho thôi quốc tịch Việt Nam do Chủ tịch nước ban hành |
| 08ttltbtcbtpbng | 08/1998/TTLT-BTC-BTP-BNG | 31/12/1998 | Thông tư liên tịch số 08/1998/TTLT-BTC-BTP-BNG Hướng dẫn mức thu, nộp, quản lý và sử dụng lệ phí giải quyết việc nhập, trở lại, thôi quốc tịch Việt Nam và cấp Giấy chứng nhận có quốc tịch Việt Nam, Giấy xác nhận mất quốc tịch Việt Nam |
| 05vbhnbtp | 05/VBHN-VPQH | 21/02/2025 | Văn bản hợp nhất 05/VBHN-VPQH năm 2025 hợp nhất Luật Trợ giúp pháp lý do Văn phòng Quốc hội ban hành |
| 472006qdbtc | 47/2006/QĐ-BTC | 13/09/2006 | Quyết định 47/2006/QĐ-BTC ban hành Quy chế quản lý và sử dụng tài chính quỹ chăm sóc người cao tuổi do Bộ trưởng Bộ Tài chính ban hành |
| 392009ttbgddt | 39/2009/TT-BGDĐT | 29/12/2009 | Thông tư 39/2009/TT-BGDĐT ban hành Quy định giáo dục hòa nhập cho trẻ em có hoàn cảnh khó khăn do Bộ Giáo dục và Đào tạo ban hành |
| 052008qdbtp | 05/2008/QĐ-BTP | 13/05/2008 | Quyết định 05/2008/QĐ-BTP về Quy chế cộng tác viên trợ giúp pháp lý của Trung tâm trợ giúp pháp lý nhà nước do Bộ trưởng Bộ Tư pháp ban hành |
| 841992ttltbtcbtp | 84-TT/LB | 18/12/1992 | Thông tư liên bộ 84-TT/LB năm 1992 quy định chế độ thu lệ phí công chứng do Bộ Tư pháp- Bộ Tài chính ban hành |
| 532025ttbkhcn | 53/2025/TT-BKHCN | 31/12/2025 | Thông tư 53/2025/TT-BKHCN về Quy chuẩn kỹ thuật quốc gia về yêu cầu đối với dịch vụ chứng thực thông điệp dữ liệu do Bộ trưởng Bộ Khoa học và Công nghệ ban hành |
| 022013ttbtp | 02/2013/TT-BTP | 05/01/2013 | Thông tư 02/2013/TT-BTP về Bộ Tiêu chuẩn đánh giá chất lượng vụ việc trợ giúp pháp lý do Bộ trưởng Bộ Tư pháp ban hành |
| 24420161tbtc | 244/2016/TT-BTC | 11/11/2016 | Thông tư số 244/2016/TT-BTC Quy định mức thu, chế độ thu, nộp, quản lý và sử dụng phí cung cấp thông tin lý lịch tư pháp |
| 10vbhnbtp | 10/VBHN-VPQH | 24/02/2025 | Văn bản hợp nhất 10/VBHN-VPQH năm 2025 hợp nhất Luật Thi hành án dân sự do Văn phòng Quốc hội ban hành |
| 372010qdttg | 37/2010/QĐ-TTg | 22/04/2010 | Quyết định 37/2010/QĐ-TTg ban hành Quy định tiêu chuẩn xã, phường phù hợp với trẻ em do Thủ tướng Chính phủ ban hành |
| 622014ttbgtvt | 62/2014/TT-BGTVT | 07/11/2014 | Thông tư 62/2014/TT-BGTVT ban hành Quy chuẩn kỹ thuật quốc gia về ô tô khách thành phố để người khuyết tật tiếp cận sử dụng do Bộ trưởng Bộ Giao thông vận tải ban hành |
| dp_464nqhdnd | 464/NQ-HĐND | 14/11/2025 | Nghị quyết 464/NQ-HĐND năm 2025 bãi bỏ Nghị quyết của Hội đồng nhân dân tỉnh Bà Rịa - Vũng Tàu và tỉnh Bình Dương về công tác bảo vệ, chăm sóc trẻ em và bình đẳng giới do Thành phố Hồ Chí Minh ban hành |
| dp_072025nqhdnd | 07/2025/NQ-HĐND | 16/10/2025 | Nghị quyết 07/2025/NQ-HĐND quy định phạm vi nhiệm vụ, quyền hạn của Chủ tịch Ủy ban nhân dân cấp xã được ủy quyền cho công chức thuộc Ủy ban nhân dân cấp xã trong lĩnh vực chứng thực trên địa bàn tỉnh Khánh Hòa |

The 05 and 10 VBHN staging records have an incorrect BTP suffix. Both VBPL records name Văn phòng Quốc hội and signer Lê Quang Tùng, matching the TVPL authentication blocks, serials, issue dates and law titles. VBPL 175298 independently confirms 05/VBHN-VPQH. The 244 record has 1T for TT. The 08 and 84 joint circulars use variant year and ministry notation. Original staging keys and metadata are retained.

## Rebuild checks

| Readiness | Before | After |
|---|---:|---:|
| ready | 591 | 609 |
| not_ready | 37 | 17 |
| ready_verify_status | 141 | 141 |
| ready_local_disabled | 62 | 64 |

SHA-256 comparison covered 819 original and 826 rebuilt TXT files. The only non-target change was the known letter-spacing table in `8191vbhnbtp`. The normalizer uses corpus-wide syllable frequencies. For example, “Bà R ị a” became “Bà Rịa”.
All 20 recovered documents passed the existing readiness checks, including the two local documents with retrieval disabled. QA reported 307 issues across 250 documents. The baseline counts above come from the saved manifest.
A second eight-stage rebuild reproduced all 826 TXT hashes. All 811 final-manifest rows without an override match the baseline field for field. The normalizer prepends the original staging number for the five number variants above, so their generated headers retain those metadata discrepancies.

## Review fixes (Claude, 30/11) – final state supersedes the tables above
- 5 "recovered" no_content docs were duplicates: the same document is already in the corpus under its correct number
  (05vbhnvpqh, 10vbhnvpqh, 2442016ttbtc, 081998ttltbtcbtpbng, 84ttlb; QA flagged exact_duplicate_text / same_number_multiple_rows).
  Their empty vbpl records (wrong number in metadata) are now dropped as `duplicate_of:` via `SCOPE_DROPS`; overrides removed.
- 10522007qdctn: the recovered attachment is a list of 2,200 named private persons (birth dates, home addresses).
  Override removed; the decision is dropped as out_of_scope (individual decision).
- Also dropped by hand: 86/2025/QH15 (amends nothing in BLHS Điều 181–187) and the English Luật Quốc tịch 1988 (tvpl:37475).
- `recovery_overrides.json` entries may carry an optional `so_ky_hieu` (number correction); none use it now.
- Final: 14 overrides (12 legal + 2 local). 823 rows: ready 603 · verify 141 · local 64 · not_ready 15
  (11 attachment_missing, 4 no_content). QA 303 issues, no duplicates.
