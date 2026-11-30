# APX16 appendix recovery

Readiness across all 831 rows, including the local corpus.

| Readiness | Before | After |
|---|---:|---:|
| ready | 601 | 589 |
| not_ready | 35 | 39 |
| ready_verify_status | 133 | 141 |
| ready_local_disabled | 62 | 62 |

Eleven target documents became ready or ready_verify_status. Sixteen previously accepted short documents announce missing attachments and are now not_ready.

| doc_key | outcome | n_segments | coverage_total | tail_coverage | cause / evidence |
|---|---|---:|---:|---:|---|
| 8024vbhnbtp | parser_bug | 13 | 0.327 | 0.988 | L409 “MẪU SỐ 07-TP-TGPL” contains the first Điều 1 (L418) and the terminal “./.” (L422). |
| 442024ttbtc | ok_with_appendix | 1 | 0.34 | 1.0 | L48–49 “DANH SÁCH / CÁC TỈNH, THÀNH PHỐ THỰC HIỆN DỰ ÁN” follows the signer. |
| 142qdqlta | ok_with_appendix | 3 | 0.735 | 0.99+ | Review fix: Điều 2 (134 chars) kept, article segments need >= 50 chars; title block counted as covered context. |
| 5798vbhnbtp | attachment_missing | 0 | 0.423 | 0.0 | L108 “Ban hành kèm theo Thông tư này các mẫu sau đây”. L167–264 contain amendment notes, no forms. |
| 532025ttbkhcn | attachment_missing | 0 | 0.258 | 0.0 | L14 “QCVN 139:2025/BKHCN” is announced. Only recipients and the signer follow the cut. |
| vbpl:32801 | parser_bug | 0 | 0.428 | 0.0 | L11–12 “Điều 2. / 1. Nhà nước” fails find_articles. L240 “Chủ tịch Quốc hội” also triggers the signature regex. |
| 976qdbhxh | ok_with_appendix | 8 | 0.701 | 0.964 | L28 “QUY TRÌNH” precedes five articles and the statistical appendices starting at L75. |
| 3509qdbhxh | ok_with_appendix | 5 | 0.691 | 0.952 | L26 “QUY TRÌNH”, then L28 “Điều 1. Phạm vi điều chỉnh và đối tượng áp dụng”. |
| 1674qdbhxh | ok_with_appendix | 12 | 0.885 | 0.993 | L25 “QUY TRÌNH” introduces the Roman sections beginning at L27 “I. CÁC TỪ VIẾT TẮT, VIẾT RÚT GỌN”. |
| 3504qdbhxh | ok_with_appendix | 18 | 1.0 | 0.972 | L20 “QUY TRÌNH” precedes Chương I and articles. L110 begins “Mẫu số 08A-HSB”. |
| 11862qdubnd | body_only | 0 | 0.346 | 0.0 | L18 “Điều 1. Bãi bỏ Quyết định số 02/2013/QĐ-UBND”. Only L22 “Nơi nhận” follows the decision. |
| 706qdbhxh | ok_with_appendix | 23 | 1.0 | 0.975 | L23 “QUY TRÌNH”, L27 “Điều 1. Phạm vi thực hiện”, and forms from L155. |
| 309qdbtp | ok_with_appendix | 3 | 0.866 | 0.994 | L21 “QUY TRÌNH GIẢI QUYẾT THỦ TỤC HÀNH CHÍNH” precedes the procedure and online forms. |
| 25022006qdbtp | ok_with_appendix | 15 | 0.912 | 0.971 | L14 “QUY CHẾ”, L16 “Chương1:”, L18 “Điều 1. Chức năng”. |
| 3845qdbvhttdl | ok_with_appendix | 1 | 0.912 | 1.0 | L12 “KẾ HOẠCH” and L14 “1. Căn cứ pháp lý” begin the attached survey plan. |
| 2015qdbtp | ok_with_appendix | 5 | 0.897 | 1.0 | L14 “KẾ HOẠCH” precedes L16 “I. MỤC ĐÍCH, YÊU CẦU” and three further Roman sections. |

Tail coverage uses emitted text length and excludes the leading closing block. An empty substantive tail is reported as 0. Article context and segments below 200 characters do not contribute.

## Other appendix JSON changes

| doc_key | Before | After | Reason |
|---|---:|---:|---|
| 02vbhnbca | 7 | 7 | Legacy segmentation on current TXT reproduces this JSON. Manifest length 128537, current TXT 125819. |
| 032010qdubnd | 1 | 40 | Earlier title “QUY ĐỊNH” precedes the old start “Phần I…”. |
| 072007qdbtp | 3 | 8 | Earlier title “QUY ĐỊNH” precedes the old start “Biểu mẫu nghiệp vụ thi…”. |
| 092006qdbtp | 0 | 26 | New title “QUY CHẾ”. |
| 1422000qdttg | 0 | 18 | New title “QUY CHẾ”. |
| 1449qdbhxh | 1 | 28 | Earlier title “QUY TRÌNH” precedes the old start “PHỤ LỤC…”. |
| 145hdbt | 0 | 6 | New title “QUY ĐỊNH”. |
| 1836qdbtp | 0 | 8 | New title “QUY CHẾ”. |
| 212014ttbxd | 4 | 5 | Earlier title “QUY CHUẨN” precedes the old start “PHỤ LỤC A…”. |
| 2435vbhnbtp | 0 | 14 | New title “DANH SÁCH”. |
| 2582002qdbtp | 0 | 16 | New title “QUY CHẾ”. |
| 25qdbyt | 0 | 13 | New title “HƯỚNG DẪN”. |
| 264qdvkstc | 0 | 27 | New title “QUY ĐỊNH”. |
| 288qdbtp | 0 | 7 | New title “QUY CHẾ”. |
| 3472qdbyt | 7 | 29 | Earlier title “HƯỚNG DẪN” precedes the old start “PHỤ LỤC I…”. |
| 3582003qdbtp | 0 | 11 | New title “QUY CHẾ”. |
| 376qdbtp | 0 | 15 | New title “QUY CHẾ”. |
| 3924qdbtp | 3 | 6 | Earlier title “ĐỀ ÁN” precedes the old start “Biểu mẫu hộ tịch được …”. |
| 4581998qdbtp | 0 | 23 | New title “QUY CHẾ”. |
| 4591998qdbtp | 0 | 11 | New title “QUY CHẾ”. |
| 7022007qdbcac11 | 0 | 15 | New title “QUY TRÌNH”. |
| 8191vbhnbtp | 14 | 14 | Legacy segmentation on current TXT reproduces this JSON. Manifest length 93688, current TXT 91147. |

The two legacy rebuilds have different pre-run file hashes despite unchanged counts and identical results with title detection disabled. The historic field-level differences could not be verified.

QA issues: 303 before and after, 0 added and 0 removed. All 961 segment slices and minimum lengths verified.

## Review fixes (Claude, 30/11)
- Article segments of an attached document need >= 50 chars (was 200): 142qdqlta keeps Điều 2.
- The attached document's own closing block ("./." + signer) is trimmed from its last segment.
- 5798vbhnbtp moved from a hard-coded check to `ATTACHMENT_MISSING` in assemble_final.py (with cause).
- tail_coverage counts the attached title block (stored as segment context) once.
- 02vbhnbca / 8191vbhnbtp: old JSON offsets predated the last normalize pass; new offsets match current txt.
- 16 short docs moved ready -> attachment_missing were spot-checked (e.g. 152019ttbgddt "Ban hành kèm theo Thông tư này Quy định ...", 10522007qdctn "danh sách kèm theo"): correct, the attached text is not in the source.
Final: ready 589 · ready_verify_status 141 · local 62 · not_ready 39; 982 segments, 0 slice mismatches; QA 303 issues, unchanged.
