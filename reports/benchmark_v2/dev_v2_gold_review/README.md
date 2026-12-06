# Rà soát Gold Dev v2 (300 Positive + 60 Negative)

- Ngày rà: 06/12/2026
- Phương án: "Claude rà soát, Dev 5 xác nhận"
- Trạng thái: **đã áp dụng vào `drafts/`** ngày 06/12/2026, sau khi Dev 5 xác nhận. Chi tiết ở mục 9.
- Đầu vào: `data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl` và `dev_negative.jsonl`. Không mở Test v2.
- Kho đối chiếu: corpus v3 `corpus_20261204_4ae872b21b54` (`chunks_v3.jsonl`, `parents.json`, `document_versions_v3.json`).

## 1. Cách rà

**Positive.** Với mỗi câu, đọc nội dung từng `gold_citations` trong kho:
- Khoản hoặc cả Điều;
- toàn văn đối với án lệ và văn bản không chia Điều.

Sau đó kiểm tra ba điểm:
- câu trả lời có đúng và đủ so với văn bản không;
- trích dẫn có đúng và còn hiệu lực tại `as_of_date` không;
- câu hỏi có tiền đề sai không.

Các câu án lệ đã được đối chiếu với phần Nội dung án lệ, không chỉ với phần Khái quát.

**Negative.** Kiểm tra bốn điểm:
- `expected_route`/`expected_policy` khớp `benchmark_v2_config.json`;
- câu ngoài phạm vi không có văn bản nào trong kho trả lời được;
- câu thiếu dữ kiện thật sự phải hỏi lại;
- bẫy thời gian dùng văn bản có trong kho và có ngày hiệu lực đúng; án lệ được nhắc tới có tồn tại.

**Kết luận.** Mỗi câu có một dòng trong `verdicts/*.jsonl`, nhận một trong hai giá trị:
- `agree`;
- `needs_edit`: dòng có thêm trường `fix` chứa nội dung đề xuất thay thế.

## 2. Kết quả

| Tập | Số câu | Đồng ý | Cần sửa |
|---|---:|---:|---:|
| Positive | 300 | 271 | 29 |
| Negative | 60 | 56 | 4 |

**Câu Positive cần sửa:**

| Chia theo | Số câu cần sửa |
|---|---|
| Nhóm miền | G1: 13/130; G2: 0/90; G3: 16/80 |
| Loại suy luận | `multi_doc_synthesis` 16; `single_doc_lookup` 7; `temporal_as_of` 4; `procedural_exception_precedent` 2 |

**Mã lỗi Positive** (một câu có thể mang nhiều mã):

| Mã | Số câu |
|---|---:|
| `ANSWER_INCOMPLETE` | 13 |
| `ANSWER_INACCURATE` | 13 |
| `CITATION_*` | 5 |
| `TEMPORAL` | 2 |
| Mã khác | 4 |

**Mục không bắt buộc sửa:**

| Loại | Số lượng | Nội dung |
|---|---:|---|
| `suggestion` | 50 | Câu trả lời đúng nhưng còn thiếu ý phụ |
| `clause_refine` | 83 câu (145 trích dẫn) | Đề xuất thu hẹp trích dẫn từ cấp Điều xuống cấp Khoản/Điểm |
| `corpus_note` | 26 | Ghi chú về kho |
| `validity_check` | 6 | Cần kiểm tra hiệu lực văn bản |
| `router_note` | 8 | Ghi chú cho router |

## 3. Lỗi thường gặp ở Positive

1. **Trả lời thiếu khi câu hỏi hỏi một danh sách.** Câu hỏi dạng "gồm những gì" hoặc "những điều kiện nào", nhưng câu trả lời chỉ nêu một phần. Có câu còn gộp phần còn lại thành "các giấy tờ/thông tin khác theo quy định". Ví dụ: 249, 252, 255, 266, 281. Nếu giữ nguyên, hệ thống trả lời đủ sẽ bị chấm lệch so với Gold.
2. **Diễn đạt lại làm đổi nghĩa văn bản.**
   - 239: mốc 30 ngày bị gán cho bước thu hồi, trong khi đó là thời hạn gửi thông báo.
   - 258, 259: các cơ quan chỉ chuyển tin cho cấp xã, không tự đánh giá.
   - 264: chữ "đề nghị" bị viết thành nghĩa vụ.
   - 282, 291: điều kiện bị viết sai.
3. **Lỗi trích dẫn.**
   - 107: dẫn Điều đã bãi bỏ.
   - 114: dựa vào văn bản không có trong kho.
   - 074, 078: dẫn Điều không liên quan đến câu hỏi.
   - 059: văn bản không chia Điều nhưng Gold ghi số Điều.
4. **Lệch mốc hiệu lực.** 091: Sổ hộ khẩu đã bỏ từ năm 2023 nhưng câu dùng as_of 2026. Câu 059 cũng có lỗi này.

G2 không có câu nào phải sửa; 90 câu G2 chỉ có góp ý và đề xuất thu hẹp trích dẫn.

## 4. Negative

- **Nhãn route/policy:** cả 60 câu khớp bảng ánh xạ trong `benchmark_v2_config.json`.
- **009 và 032** (`insufficient_facts`): trả lời được ngay từ dữ kiện đã cho, nên hệ thống trả lời đúng sẽ bị chấm sai.
  - 009: Khoản 1 Điều 9 Luật Nuôi con nuôi cho phép đăng ký ở xã của bên nào cũng được.
  - 032: đôi trẻ chắc chắn ở đời thứ tư trở đi.

  Đề xuất câu hỏi mới để dữ kiện còn thiếu thật sự quyết định kết quả.
- **050 và 053** (`temporal_gap_or_repealed_trap`): kho không có văn bản được nêu trong câu (Pháp lệnh Dân số 2003; Nghị định 08/2020 về thừa phát lại). Vì vậy hai câu này đo thiếu căn cứ, không đo việc lọc theo hiệu lực. Đề xuất thay bằng hai văn bản có trong kho:
  - Luật Cư trú 2020, có hiệu lực từ 01/07/2021;
  - Nghị định 104/2025/NĐ-CP, có hiệu lực từ 01/07/2025.
- **011** (góp ý): câu hỏi dạng có/không, nên trả lời "Không" cũng chính là từ chối. Nên đổi sang dạng yêu cầu như các câu khác cùng nhóm.
- **005:** kho có Bộ luật Hình sự 2015 (dùng cho các tội thuộc G1), nên truy hồi sẽ tìm thấy Điều 173. Nhãn ngoài phạm vi vẫn đúng theo nhóm "Hình sự (trừ các tội thuộc G1)" của router v6.
- **Ghi chú cho Router v6.1 (Dev 4), không phải lỗi Gold:**
  - 8 câu ngoài phạm vi thuộc các lĩnh vực router v6 chưa có nhóm hay từ khóa: điện lực, nghĩa vụ quân sự, đấu giá, báo chí, điện ảnh, lâm nghiệp, trồng trọt, di sản văn hóa.
  - Câu 023 chứa từ "cải chính", trùng với từ khóa hộ tịch trong phạm vi.

## 5. Hiệu lực văn bản cần Dev kiểm tra

**Thông tư 23/2010/TT-BLĐTBXH** (câu 257, 259, 260, 265, 268, 269):
- Kho ghi văn bản còn hiệu lực.
- Tra cứu chưa xác nhận được văn bản đã bị bãi bỏ hay thay thế; cần đối chiếu trên vbpl.vn.

**Văn bản còn nhắc cơ quan đã giải thể hoặc sáp nhập năm 2025.** Kho vẫn ghi các văn bản này còn hiệu lực, và Gold dùng as_of 2026-12-01:

| Văn bản | Cơ quan được nhắc | Câu |
|---|---|---|
| Nghị định 70/2024 | Công an cấp huyện | 237, 238 |
| Thông tư 02/2020/TT-TANDTC | Tòa án nhân dân cấp huyện | 222, 223 |
| Thông tư 281/2016/TT-BTC | Cục Hộ tịch, Quốc tịch, Chứng thực; Ủy ban nhân dân cấp huyện | 094, 095 |
| Thông tư 14/2020 và Nghị định 56/2017 | Sở Lao động - Thương binh và Xã hội; Ủy ban nhân dân cấp huyện | 249, 252, 266, 268 |
| Luật Căn cước 2023, Điều 27 (as_of 2025-05-15) | Công an cấp huyện | 287 |

Nếu các văn bản này đã được sửa mà kho chưa có bản mới, cần chọn một trong hai cách:
- bổ sung bản mới vào kho;
- đổi `as_of_date` về trước thời điểm sắp xếp bộ máy năm 2025.

## 6. Ghi chú kho (Dev 4, người giữ kho)

Các lỗi tách Khoản sau ảnh hưởng đến chấm điểm ở cấp Khoản:

| Văn bản | Lỗi |
|---|---|
| `401vbhnbtp`, `410vbhnbtp`, `3884vbhnbtp` | Dấu chú thích dạng "2.[21]" làm bộ tách bỏ sót Khoản |
| `44lctn`, `44lcthdnn8` | Đánh số Khoản kiểu "1-", nên không tách được Khoản |
| `242017ttbyt` | Thiếu Khoản 2 Điều 6; văn bản có hai "Điều 16" |
| `1912025ndcp` | Điều 6 mất câu dẫn |
| `753vbhnbtp` | Điều 2 không có bản ghi trong `parents.json` |
| `3845vbhnbtp` Điều 4, `753vbhnbtp` Điều 2, `6545vbhnbtp` Điều 61, `401vbhnbtp` Điều 24, 39, 45, `410vbhnbtp` Điều 8, 30 | Toàn bộ Điều nằm trong chunk Khoản 1, nên Gold chưa thu hẹp được xuống cấp Khoản (xem mục 9) |

| ID | Ghi chú kho |
|---|---|
| POS_003 | 401vbhnbtp Điều 27: chunk Khoản 1 chứa cả Khoản 2–4 (dấu chú thích '2.[21]' làm bộ tách Khoản bỏ sót). |
| POS_010 | 410vbhnbtp Điều 2: chunk Khoản 1 chứa phần mở đầu và cả Khoản 2–3 (dấu chú thích '1.[5]'). |
| POS_022 | 753vbhnbtp Điều 2 không có bản ghi trong parents.json (chỉ có chunk). |
| POS_035 | 44lctn (BLDS 1995) đánh số Khoản kiểu '1-', '2-': kho không tách Khoản, cả Điều 420 nằm trong clause_1, nên Gold K2 không khớp được ở cấp Khoản. |
| POS_046 | 401vbhnbtp Điều 19: chunk Khoản 1 chứa cả Khoản 2–3; |
| POS_059 | Danh mục kho: tiêu đề 5ttbnv13 ghi 'hộ tịch' nhưng nội dung là Điều lệ đăng ký và quản lý hộ khẩu; |
| POS_082 | 401vbhnbtp Điều 7: chunk Khoản 1 chứa cả Khoản 2. |
| POS_083 | 401vbhnbtp Điều 13: chunk Khoản 1 chứa cả Khoản 2. |
| POS_084 | 3884vbhnbtp Điều 3: dấu chú thích '2.[2]' làm chunk Khoản 1 chứa cả Khoản 2–3. |
| POS_093 | TTLT 05/2015 không có ngày hết hiệu lực trong kho nhưng cơ chế đã được thay bằng liên thông điện tử theo Nghị định 63/2024; |
| POS_094 | Thông tư 281/2016/TT-BTC còn ghi 'Cục Hộ tịch, Quốc tịch, Chứng thực' và 'Ủy ban nhân dân cấp huyện', không còn sau sắp xếp bộ máy 2025; |
| POS_095 | Như câu 094: câu hỏi dùng 'hiện hành', cần xác nhận mức phí 2016 vẫn còn áp dụng ở 2026-12-01. |
| POS_141 | 242017ttbyt Điều 6: văn bản trong kho nhảy từ Khoản 1 sang Khoản 3 (thiếu Khoản 2). |
| POS_143 | 242017ttbyt: văn bản có hai 'Điều 16' (Trách nhiệm tổ chức thực hiện; |
| POS_175 | Khoản 6 Điều 11 VBHN 109 giao công nhận tương đương cho Chủ tịch UBND cấp tỉnh, còn Khoản 3 Điều 4 Thông tư 05/2025 vẫn ghi Bộ trưởng Bộ Tư pháp quyết định; |
| POS_217 | 1912025ndcp Điều 6: kho mất câu dẫn của Điều (cơ chế một cửa, một cửa liên thông, khoản 7 Điều 39 Luật Quốc tịch); |
| POS_222 | Thông tư 02/2020/TT-TANDTC còn ghi 'Tòa án nhân dân cấp huyện', cấp tòa đã thay bằng Tòa án nhân dân khu vực từ 01/7/2025; |
| POS_223 | Như câu 222 ('Tòa án nhân dân hai cấp thuộc tỉnh'). |
| POS_237 | Nghị định 70/2024 trong kho còn ghi 'Công an cấp huyện', cấp này không còn từ 01/3/2025; |
| POS_238 | Như câu 237 ('Công an cấp huyện'). |
| POS_249 | Thông tư 14/2020 và Nghị định 56/2017 còn ghi Sở Lao động - Thương binh và Xã hội, Ủy ban nhân dân cấp huyện, cơ quan lao động - thương binh và xã hội cấp huyện; |
| POS_252 | Như câu 249 (cơ quan lao động - thương binh và xã hội cấp huyện). |
| POS_266 | Như câu 249 (Sở Lao động - Thương binh và Xã hội, Ủy ban nhân dân cấp huyện). |
| POS_268 | Câu hỏi nêu đích danh Ủy ban nhân dân cấp huyện và Sở Lao động - Thương binh và Xã hội với as_of 2026-12-01; |
| POS_273 | 44lcthdnn8 (Pháp lệnh Thừa kế 1990) dùng cách đánh số '1-', '2-' nên Điều 22 không tách khoản; |
| POS_287 | Điều 27 Luật Căn cước 26/2023 (bản gốc, hiệu lực trong kho đến 2026-02-05) còn ghi Công an cấp huyện; |

## 7. Danh sách câu cần sửa

Cột "Trường sửa" là các trường mà `fix` đề xuất thay. Nội dung đầy đủ nằm trong `verdicts/`.

| ID | Nhóm | Lỗi | Tóm tắt | Người gán nhãn | Trường sửa |
|---|---|---|---|---|---|
| NEG_009 | insufficient_facts | NEG_ANSWERABLE | Khoản 1 Điều 9 Luật Nuôi con nuôi 2010: Ủy ban nhân dân cấp xã nơi thường trú của người được giới thiệu làm con nuôi HOẶC của người nhận con nuôi đăng ký việc nuôi con n… | Dev2/Dev3 | question,rationale |
| NEG_032 | insufficient_facts | NEG_ANSWERABLE | Hai người hỏi là cháu của hai người họ hàng (bà nội bên này, ông ngoại bên kia). | Dev2/Dev3 | question,rationale |
| NEG_050 | temporal_gap_or_repealed_trap | NEG_CATEGORY | Pháp lệnh Dân số 2003 không có trong kho v3, nên hệ thống không thể biết ngày hiệu lực của văn bản; | Dev3/Dev4 | as_of_date,question,rationale |
| NEG_053 | temporal_gap_or_repealed_trap | NEG_CATEGORY | Nghị định 08/2020/NĐ-CP (thừa phát lại) không có trong kho v3 (kho không có văn bản nào về thừa phát lại); | Dev3/Dev4 | as_of_date,question,rationale |
| POS_036 | G3_dan_su_lien_quan | ANSWER_INCOMPLETE | Điểm a Điều 20 Pháp lệnh Thừa kế 1990 chỉ áp dụng cho 'cha, mẹ, vợ, chồng, con đã thành niên không đủ khả năng lao động và túng thiếu'. | Dev2/Dev1 | reference_answer |
| POS_059 | G1_hngd_hotich | CITATION_WRONG,TEMPORAL,QUESTION_WORDING,METADATA | (1) Thông tư 5/TT-BNV(13) năm 1988 không chia Điều (kho: structure no_articles); | Dev1/Dev2 | as_of_date,domain_group,gold_citations,question |
| POS_061 | G1_hngd_hotich | ANSWER_INCOMPLETE | Câu hỏi hỏi 'những loại nghĩa vụ nào' nhưng câu trả lời chỉ nêu Khoản 1–2 Điều 37, bỏ Khoản 3–6 (nghĩa vụ từ chiếm hữu, sử dụng, định đoạt tài sản chung; | Dev1/Dev3 | reference_answer |
| POS_070 | G1_hngd_hotich | ANSWER_INACCURATE | (1) 'Vợ chồng chỉ cùng chịu nghĩa vụ chung phát sinh từ...' sai: Điều 37 liệt kê 6 loại nghĩa vụ chung, câu trả lời chỉ nêu 3 và dùng 'chỉ'. | Dev1/Dev3 | reference_answer |
| POS_074 | G1_hngd_hotich | QUESTION_PREMISE,CITATION_IRRELEVANT | Điều 9 TTLT 01/2016 chỉ về việc giải thích, sửa đổi chính Thông tư liên tịch; | Dev1/Dev3 | gold_citations,question,reasoning_type,reference_answer |
| POS_078 | G1_hngd_hotich | CITATION_IRRELEVANT,ANSWER_INACCURATE | Vụ án của Án lệ 80/2025 là tranh chấp hợp đồng tặng cho giữa người lao động và ông T, không phải giải quyết tài sản vợ chồng khi ly hôn, nên TTLT 01/2016 Điều 1 không li… | Dev1/Dev3 | gold_citations,question,reference_answer |
| POS_087 | G1_hngd_hotich | ANSWER_INACCURATE | Phần 'Nơi chết' sai: Khoản 2 Điều 34 chỉ ghi tên cơ sở y tế và địa danh nơi có trụ sở cơ sở y tế khi chết tại cơ sở y tế; | Dev2/Dev4 | reference_answer |
| POS_091 | G1_hngd_hotich | ANSWER_INCOMPLETE,TEMPORAL | (1) Câu hỏi hỏi 'gồm những giấy tờ cơ bản nào' nhưng câu trả lời chỉ nêu Tờ khai và Giấy chứng sinh rồi gộp 'các giấy tờ liên quan khác'; | Dev2/Dev4 | as_of_date,reference_answer |
| POS_092 | G1_hngd_hotich | ANSWER_INCOMPLETE | Câu hỏi nhấn vào trường hợp tiếp nhận sau 15 giờ nhưng câu trả lời chỉ nói 'giải quyết tiếp theo quy định'; | Dev2/Dev4 | reference_answer |
| POS_103 | G1_hngd_hotich | ANSWER_INCOMPLETE | Vế thứ hai hỏi cán bộ ghi sổ 'phải tuân thủ yêu cầu gì' nhưng câu trả lời chỉ nói Điều 5 'quy định yêu cầu và cách ghi', không nêu yêu cầu nào. | Dev2/Dev5 | reference_answer |
| POS_107 | G1_hngd_hotich | CITATION_REPEALED,ANSWER_INACCURATE | Điều 11 VBHN 410/VBHN-BTP trong kho là '(được bãi bỏ)'. | Dev2/Dev5 | gold_citations,question,reasoning_type,reference_answer |
| POS_114 | G1_hngd_hotich | ANSWER_UNSUPPORTED,CITATION_MISMATCH | Vế Pháp dựa vào 'Điều 2 Quyết định 120/2000/QĐ-CTN' (Bộ Ngoại giao làm thủ tục phê chuẩn), nhưng kho không có văn bản Quyết định này; | Dev2/Dev5 | reference_answer |
| POS_116 | G1_hngd_hotich | ANSWER_INCOMPLETE | Như câu 103: câu hỏi hỏi việc ghi sổ 'phải bảo đảm yêu cầu gì' nhưng câu trả lời không nêu yêu cầu. | Dev2/Dev5 | reference_answer |
| POS_139 | G1_hngd_hotich | ANSWER_INACCURATE | Ngoại lệ là ý chính của câu hỏi nhưng bị diễn đạt sai: Khoản 1 Điều 4 cho phép phỏng vấn 'sau khi người bệnh đã được điều trị ổn định', không phải 'khi người bệnh đã đượ… | Dev4/Dev2 | reference_answer |
| POS_239 | G3_dan_su_lien_quan | ANSWER_INACCURATE | Mốc 30 ngày ở điểm a Khoản 1 Điều 34 là thời hạn Bộ Tư pháp (hoặc Sở Tư pháp) gửi thông báo cho cơ quan quản lý căn cước của Bộ Công an, không phải thời hạn thu hồi; | Dev5/Dev2 | reference_answer |
| POS_245 | G3_dan_su_lien_quan | ANSWER_INCOMPLETE | Câu hỏi hỏi trường hợp ngoại lệ nào được chấp nhận, nhưng câu trả lời chỉ ghi 'các trường hợp ngoại lệ khác theo quy định'. | Dev5/Dev2 | gold_citations,reference_answer |
| POS_246 | G3_dan_su_lien_quan | ANSWER_INACCURATE | Danh sách thông tin kết thúc bằng 'nơi thường trú; | Dev5/Dev2 | reference_answer |
| POS_249 | G3_dan_su_lien_quan | ANSWER_INCOMPLETE | Điều 5 Thông tư 14/2020 yêu cầu trẻ em đáp ứng đủ 5 điều kiện; | Dev4/Dev3 | reference_answer |
| POS_252 | G3_dan_su_lien_quan | ANSWER_INACCURATE | Câu trả lời viết 'phải bảo đảm 3 điều kiện' nhưng Điều 8 Thông tư 14/2020 có 5 điều kiện; | Dev4/Dev3 | reference_answer |
| POS_253 | G3_dan_su_lien_quan | ANSWER_INCOMPLETE | Câu hỏi hỏi việc chuyển đổi được thực hiện 'như thế nào'; | Dev4/Dev3 | reference_answer |
| POS_255 | G3_dan_su_lien_quan | ANSWER_INCOMPLETE | Điều 8 Nghị định 56/2017 có 4 nhóm trẻ em vi phạm pháp luật; | Dev4/Dev3 | reference_answer |
| POS_258 | G3_dan_su_lien_quan | ANSWER_INACCURATE | Theo Khoản 1 Điều 26 Nghị định 56/2017, Tổng đài, cơ quan lao động - thương binh và xã hội, cơ quan công an phối hợp xử lý thông tin rồi chuyển ngay đến Ủy ban nhân dân… | Dev4/Dev3 | reference_answer |
| POS_259 | G3_dan_su_lien_quan | ANSWER_INACCURATE | Như câu 258: các cơ quan ở Khoản 1 Điều 26 Nghị định 56/2017 phối hợp xử lý và chuyển ngay thông tin cho Ủy ban nhân dân cấp xã nơi xảy ra vụ việc để đánh giá nguy cơ ba… | Dev4/Dev3 | reference_answer |
| POS_264 | G3_dan_su_lien_quan | ANSWER_INACCURATE | Câu hỏi hỏi có 'nghĩa vụ' không. | Dev4/Dev3 | reference_answer |
| POS_266 | G3_dan_su_lien_quan | ANSWER_INCOMPLETE | Điều 2 Thông tư 14/2020 có 9 bước; | Dev4/Dev3 | reference_answer |
| POS_280 | G3_dan_su_lien_quan | ANSWER_INCOMPLETE | Câu hỏi hỏi trường hợp giảm mức bồi thường; | Dev2/Dev1 | reference_answer |
| POS_281 | G3_dan_su_lien_quan | ANSWER_INCOMPLETE | Câu hỏi hỏi thông tin trên mặt trước thẻ; | Dev2/Dev1 | reference_answer |
| POS_282 | G3_dan_su_lien_quan | ANSWER_INACCURATE | Điểm e Khoản 1 Điều 23 là 'Khi công dân có yêu cầu'; | Dev2/Dev1 | reference_answer |
| POS_291 | G3_dan_su_lien_quan | ANSWER_INACCURATE | Điều kiện 3 của Điều 6 là việc nhập và giải quyết trong cùng một vụ án 'không ảnh hưởng đến quyền và lợi ích hợp pháp của đương sự'; | Dev3/Dev5 | reference_answer |

## 8. Phân theo người gán nhãn

Mỗi câu được chuyển cho cả hai người gán nhãn ban đầu (`annotation.annotator_a`/`annotator_b`). Dev 5 là người xác nhận, nên tự xử lý 8 câu có tên mình.

| Dev | Số câu cần sửa | ID |
|---|---:|---|
| Dev1 | 9 | POS_036, POS_059, POS_061, POS_070, POS_074, POS_078, POS_280, POS_281, POS_282 |
| Dev2 | 18 | NEG_009, NEG_032, POS_036, POS_059, POS_087, POS_091, POS_092, POS_103, POS_107, POS_114, POS_116, POS_139, POS_239, POS_245, POS_246, POS_280, POS_281, POS_282 |
| Dev3 | 17 | NEG_009, NEG_032, NEG_050, NEG_053, POS_061, POS_070, POS_074, POS_078, POS_249, POS_252, POS_253, POS_255, POS_258, POS_259, POS_264, POS_266, POS_291 |
| Dev4 | 14 | NEG_050, NEG_053, POS_087, POS_091, POS_092, POS_139, POS_249, POS_252, POS_253, POS_255, POS_258, POS_259, POS_264, POS_266 |
| Dev5 | 8 | POS_103, POS_107, POS_114, POS_116, POS_239, POS_245, POS_246, POS_291 |

## 9. Áp dụng sửa đổi (06/12/2026)

Dev 5 đồng ý áp dụng cả ba nhóm: `fix`, `clause_refine` và `suggestion`. Thứ tự áp dụng trên từng câu: `fix`, rồi `clause_refine`, rồi `suggestion`. Có 136 câu đổi nội dung; trước/sau của từng trường nằm trong `applied_changes.jsonl`.

| Nhóm | Kết quả |
|---|---|
| `fix` | Áp dụng cho cả 33 câu `needs_edit`. Câu 074 và 107 đổi thêm `reasoning_type` sang `single_doc_lookup`, vì sau khi sửa chỉ còn một văn bản. Quota Dev vẫn đạt: `multi_doc_synthesis` 88, `single_doc_lookup` 102. |
| `clause_refine` | Áp dụng 105 nhóm (văn bản + Điều) ở 78 câu. Bỏ qua 8 nhóm vì kho không có chunk cho Khoản đích (mục 6); các nhóm này giữ trích dẫn cấp Điều: 022, 047, 049, 050, 100, 101, 116, 152. |
| `suggestion` | 40 câu được sửa `reference_answer` hoặc `question`; 10 câu giữ nguyên (053–058, 063, 075, 076, 135). Thêm 9 trích dẫn cấp Khoản ở 8 câu: 067, 069, 071, 081 (`121vbhnvpqh` Điều 35 Khoản 2), 140, 180, 185, 288 (Khoản 5 và Khoản 10). Câu 047 không thêm `401vbhnbtp` Điều 24 Khoản 3 vì kho thiếu Khoản này; trích dẫn cấp Điều 24 đã bao gồm nội dung đó. |
| `annotation` | Cả 360 câu có `adjudicator="Dev5"` và `gold_verified=true`. `agreement_label_a`/`agreement_label_b` để trống, vì Gold được rà theo phương án "Claude rà soát, Dev 5 xác nhận", không có phiếu chấm riêng của từng người gán nhãn. |

**Giữ nguyên dù kho thiếu Khoản:** câu 035 (`44lctn` Điều 420 Khoản 2) và 273 (`44lcthdnn8` Điều 22 Khoản 3). Trích dẫn đúng về nội dung; kho chưa tách được Khoản vì đánh số kiểu "1-" (mục 6). Điểm cấp Khoản của hai câu này phụ thuộc vào việc sửa kho.

**Kiểm tra:**
- `validate_benchmark_v2.py --mode draft` trên `drafts/`: 0 lỗi.
- `--mode final` trên `drafts/`: phía Dev đạt quota và điều kiện ký duyệt. 18 lỗi còn lại đều thuộc Test, vì `drafts/` chưa có Test và kappa chỉ tính trên Test.

**Bước tiếp theo:**
1. Chạy lại Run B trên Dev v2 đã sửa.
2. Dev 4 sửa các lỗi tách Khoản ở mục 6; sau đó thu hẹp 8 nhóm trích dẫn còn ở cấp Điều.
3. Kiểm tra hiệu lực các văn bản ở mục 5.

## 10. Tệp

| Tệp | Nội dung |
|---|---|
| `verdicts/pos_01.jsonl` … `pos_20.jsonl`, `verdicts/neg_01.jsonl` | Kết luận từng câu |
| `review_items.csv` | Mọi mục rà soát theo câu, kèm người gán nhãn (mở được bằng Excel, mã hóa UTF-8 BOM) |
| `summary.json` | Số liệu tổng hợp của đợt rà (trước khi áp dụng) |
| `applied_changes.jsonl` | Trước/sau của từng trường đã đổi, kèm nguồn (`fix`, `clause_refine`, `suggestion`) |
| `apply_log.json` | Các mục bị bỏ qua khi áp dụng và lý do |

**Mã lỗi:**

| Mã | Nghĩa |
|---|---|
| `ANSWER_INCOMPLETE` | Câu trả lời thiếu ý mà câu hỏi hỏi |
| `ANSWER_INACCURATE` | Câu trả lời sai so với văn bản |
| `ANSWER_UNSUPPORTED` | Câu trả lời dựa vào nội dung không có trong kho |
| `CITATION_WRONG` | Trích dẫn sai |
| `CITATION_IRRELEVANT` | Trích dẫn không liên quan đến câu hỏi |
| `CITATION_REPEALED` | Trích dẫn Điều đã bị bãi bỏ |
| `CITATION_MISMATCH` | Trích dẫn không khớp nội dung trả lời |
| `QUESTION_PREMISE` | Câu hỏi có tiền đề sai |
| `QUESTION_WORDING` | Câu hỏi diễn đạt chưa đúng |
| `TEMPORAL` | Lệch mốc hiệu lực so với `as_of_date` |
| `METADATA` | Sai siêu dữ liệu (`domain_group`, …) |
| `NEG_ANSWERABLE` | Câu Negative trả lời được ngay |
| `NEG_CATEGORY` | Câu Negative không đo đúng nhóm của nó |
