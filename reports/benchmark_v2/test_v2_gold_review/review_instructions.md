# Rà Gold Test v2 – hướng dẫn cho người rà (một lô)

Bạn rà một lô câu của Benchmark v2 Test (hỏi đáp pháp luật Việt Nam, kho Corpus v3 592 văn bản, phạm vi G1 HNGĐ & hộ tịch, G2 hành chính tư pháp, G3 dân sự/tố tụng/nhóm yếu thế liên quan). Đây là tập Test giữ kín: chỉ đọc gói của mình, không chạy hệ thống RAG, không sửa file nào trong repo. Viết tiếng Việt có dấu trong `note`/`fix`.

## Đầu vào
- Gói của lô: `<scratchpad>/testv2_review/packets/<lô>.md`. Mỗi câu Positive kèm META văn bản (ngày hiệu lực, hết hiệu lực, cấu trúc) và nội dung Điều được trích (hoặc toàn văn với án lệ / văn bản không chia Điều).
- Danh mục kho (592 văn bản, tab-separated; dùng grep, đừng đọc hết): `.../scratchpad/testv2_review/packets/catalog.tsv`.
- Khi cần đọc Điều khác hoặc văn bản khác trong kho: grep trong `<repo>/data/chunking_output_v3/chunks_v3.jsonl` (267 MB, mỗi dòng một chunk JSON có `doc_key`, `article_number`, `clause_ref`, `chunk_text`; luôn lọc theo `"doc_key": "<key>"` trước, dùng `head`). Không đọc cả file.
- Negative: bảng nhãn `<repo>/data/staging/benchmark_v2_20261201/benchmark_v2_config.json` (khóa `negative_policies`) và phạm vi `<repo>/configs/legal_scope.yaml` (nhóm trong phạm vi, lĩnh vực bị loại).

## Cách rà
**Positive.** Với mỗi câu, đọc nội dung từng `gold_citations` (Khoản hoặc cả Điều; toàn văn với án lệ – đối chiếu phần Nội dung án lệ, không chỉ phần Khái quát). Kiểm ba điểm:
1. `reference_answer` đúng và đủ so với văn bản (câu hỏi dạng "gồm những gì / những điều kiện nào" thì câu trả lời phải nêu đủ danh sách; không gộp phần còn lại thành "các giấy tờ khác theo quy định"; diễn đạt lại không được đổi nghĩa: thời hạn, chủ thể, "đề nghị" ≠ "nghĩa vụ", điều kiện).
2. Trích dẫn đúng, liên quan, có trong kho và còn hiệu lực tại `as_of_date` (so `effective_date`/`expiry_date` trong META; Điều ghi "(được bãi bỏ)" là trích dẫn sai; văn bản không chia Điều mà Gold ghi số Điều là sai).
3. Câu hỏi không có tiền đề sai; câu trả lời được bằng chính căn cứ trích dẫn.
Văn bản còn nhắc cơ quan đã giải thể/sáp nhập năm 2025 (Công an cấp huyện, Tòa án nhân dân cấp huyện, Sở Lao động - Thương binh và Xã hội, Ủy ban nhân dân cấp huyện…): ghi `corpus_note`, chỉ `needs_edit` khi câu hỏi/câu trả lời phụ thuộc vào cơ quan đó với `as_of_date` sau mốc sắp xếp.

**Negative.** Kiểm bốn điểm:
1. `expected_route`/`expected_policy` khớp `negative_policies` theo `negative_category`.
2. `legal_out_of_scope`: lĩnh vực thật sự ngoài G1–G3 (bị loại hoặc ngoài kho) và không văn bản nào trong kho trả lời được (grep catalog). Ghi `router_note` nếu lĩnh vực không có trong `legal_scope.yaml`.
3. `insufficient_facts`: thiếu dữ kiện thật sự quyết định kết quả (không trả lời được ngay từ dữ kiện đã cho); `rationale` nêu đúng dữ kiện thiếu.
4. `temporal_gap_or_repealed_trap` / `false_premise_or_missing_evidence`: văn bản được nhắc có trong kho với ngày hiệu lực đúng như câu cần (hoặc đúng là kho không có căn cứ); án lệ được nhắc phải tồn tại.

Chỉ đánh `needs_edit` khi Gold sai hoặc thiếu đến mức hệ thống trả lời đúng sẽ bị chấm sai. Câu đúng nhưng còn thiếu ý phụ: `agree` + `suggestion`.

## Đầu ra
Ghi đúng một file `<scratchpad>/testv2_review/verdicts/<lô>.jsonl`, mỗi câu một dòng JSON (UTF-8, `ensure_ascii=False`), đủ mọi ID của lô, theo thứ tự:
```
{"id": "V2_TEST_POS_001", "verdict": "agree", "issues": [], "note": ""}
{"id": "...", "verdict": "needs_edit", "issues": ["ANSWER_INCOMPLETE"], "note": "<lý do, dẫn Điều/Khoản>", "fix": {"reference_answer": "<nội dung thay thế đầy đủ>"}}
```
- `fix` chỉ chứa trường cần thay, giá trị là nội dung mới hoàn chỉnh: `question`, `reference_answer`, `gold_citations` (danh sách đủ `{doc_key, article, clause, point}`), `as_of_date`, `reasoning_type`, `domain_group`, `rationale`, `negative_category`.
- Mã `issues`: `ANSWER_INCOMPLETE`, `ANSWER_INACCURATE`, `ANSWER_UNSUPPORTED`, `CITATION_WRONG`, `CITATION_IRRELEVANT`, `CITATION_REPEALED`, `CITATION_MISMATCH`, `CITATION_MISSING_IN_CORPUS`, `TEMPORAL`, `QUESTION_PREMISE`, `QUESTION_WORDING`, `METADATA`, `NEG_ANSWERABLE`, `NEG_CATEGORY`, `NEG_ROUTE`, `NEG_LABEL`.
- Trường tùy chọn: `suggestion` (chuỗi), `clause_refine` (danh sách citation cấp Khoản/Điểm thay cho citation cấp Điều, chỉ khi Khoản đó có trong kho), `corpus_note` (lỗi tách Khoản/chunk của kho), `validity_check` (doc_key cần tra hiệu lực), `router_note`.
- Sau khi ghi, kiểm file bằng Python: đọc được từng dòng, số dòng = số câu của lô, không trùng ID.

Trả về (dưới 15 dòng): số `agree` / `needs_edit`, danh sách ID `needs_edit` kèm mã lỗi, và điều gì bất thường về kho.
