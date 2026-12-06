# Mở rộng truy vấn HNGĐ và giảm từ chối sai ở chat

Trạng thái: có code và test offline trên nhánh riêng, **chờ review/kiểm nhận live**.
Không tự đổi trạng thái Approved của SRS hoặc tuyên bố đã đạt ngưỡng chất lượng.
Yêu cầu liên quan: FR1.3, FR2.3, FR2.4, FR2.10, FR4.4, FR5.2, FR9.9, NFR3.3.

## Phạm vi và luồng

Chỉ `build_pipeline(run_mode="C_production_rag", precomputed=None)` được bật
mặc định; `LEGAL_RAG_CHAT_QUALITY=false` tắt toàn bộ bộ chính sách này khi restart.

```text
User query -> Router + family intent (chỉ nâng LEGAL_SCOPE_UNCERTAIN)
           -> metadata/date từ câu gốc
           -> bounded deterministic search hints -> Hybrid Top-50
           -> Cross-Encoder với câu gốc -> Confidence/Top-10 -> evidence tối đa 5
           -> parent/context -> prompt v1.4_family_quality với câu gốc
           -> khôi phục chỉ số inline hợp lệ -> Citation Validator/Gate -> response
```

Không thêm LLM call để hiểu câu hỏi, không chạy thêm nhiều truy vấn, không tăng
pool, không hạ confidence threshold. Phần HyDE/LLM Rewrite và semantic Gate/LLM
Judge của D-20 vẫn Deferred; đây là phương án tất định có phạm vi nhỏ hơn.

## Hiểu câu hỏi và truy xuất

`agent/query_understanding.py` nhận diện các cụm HNGĐ có ngữ cảnh như ngoại tình/
có bồ + chia tài sản, nuôi/thăm con, cấp dưỡng, đăng ký kết hôn, ly hôn và bạo lực
gia đình. Có đối chiếu không dấu và ranh giới từ, không gọi model. Không tự coi
chia tay người yêu là ly hôn hoặc mọi từ “tài sản” là tài sản vợ chồng.

Giữ nguyên câu gốc và chỉ nối tối đa 320 ký tự gợi ý tìm kiếm. Gợi ý không phải
sự kiện mới, kết luận pháp lý hoặc evidence. Không đưa nó vào prompt sinh câu trả
lời. Chỉ query dành cho BM25/Dense thay đổi; reranker, metadata extraction,
ngày, context question và Gate giữ câu gốc. Bộ lọc metadata/hiệu lực vẫn áp dụng.
Router không ghi đè NON_LEGAL/OUT_OF_SCOPE/MIXED policy; chỉ nâng route uncertain
khi có intent HNGĐ phù hợp và gắn phiên bản `family_query_v1` vào policy_version.

## Prompt và Gate

Prompt `v1.4_family_quality` hướng dẫn trả phần nguyên tắc được nguồn hỗ trợ,
nêu điều kiện áp dụng, hỏi thêm phần thiếu; không tự ấn định tỷ lệ/số tiền/kết quả
Tòa án hoặc bịa bối cảnh. Model vẫn được ABSTAIN nếu nguồn không hỗ trợ và vẫn
có thể NEEDS_CLARIFICATION theo danh mục missing_facts đã có.

Gate chat có thể bổ sung `[n]` có sẵn trong answer vào evidence_indices khi chỉ
số đó tồn tại trong đúng context hiện tại. Không đoán một trích dẫn nếu answer
không có `[n]`; không bỏ chỉ số JSON sai/trùng hoặc rejected values để ép PASS.
Mọi citation vẫn được ánh xạ và kiểm đầy đủ nguồn, metadata, hiệu lực, request,
parse/truncation, ngôn ngữ và không có chunk_id trong answer. Không biến model
ABSTAIN thành PASS. Đây là sửa định dạng, **không phải semantic validator**;
citation hợp lệ về cấu trúc chưa chứng minh mọi nhận định được nguồn hỗ trợ.

Trace giữ chỉ số model gốc, `gate.recovered_inline_indices` và chỉ số cuối đã
kiểm trong record. API schema/OpenAPI không đổi; các trường trace dùng object mở
đã có. Production log chỉ metadata có sẵn, không thêm raw câu hỏi/prompt/evidence.
Trace hiểu câu chỉ gồm version, intent, applied, hash và search_count.

## Tương thích và cache

- Official Run B, precomputed artifacts (kể cả API dùng precomputed), mock và
  default constructor của RAGPipeline giữ cách chạy cũ. Chặn truyền quality Gate/
  prompt mới trực tiếp vào official Run B. RuleRouter v5 và hash freeze cũ không đổi.
- Prompt v1.0/v1.2/v1.3 và các hash đã khóa không sửa. Prompt chat mới có version
  riêng ở call, event, record và answer cache; không ghi nhầm version official.
- Retrieval config fingerprint của live chat có digest rules, prompt và Gate
  policy. Cache cũ không được dùng cho pipeline mới; off/on có fingerprint khác.
- Không sửa corpus, index, confidence/reranking YAML, manifest hoặc số đo Test.
- Nhánh Cloud Summary #93 độc lập; thay đổi này không tự chuyển Q&A lên cloud.

## Kiểm chứng và phần Dev 2 cần chạy

Test offline dùng ví dụ Dev tự soạn và fixture: cách nói đời thường/có dấu/không
dấu, bối cảnh không đủ, ngăn ghi đè policy; chỉ một search, rerank bằng câu gốc;
khôi phục lỗi thiếu JSON refs và tiếp tục chặn các lỗi nguồn; phân biệt mode và
rollback, cache version, bảo toàn hash prompt official. Không dùng Test để tune.

Dev 2 chạy cùng SHA đã push trên cùng corpus/index/model, so sánh off/on:

1. Bộ câu paraphrase Dev về tài sản, nuôi con/cấp dưỡng, kết hôn và ly hôn,
   kèm câu ngoài phạm vi, không pháp lý và thiếu dữ kiện. Khóa nhãn/gold và có
   reviewer độc lập trước khi kết luận chất lượng.
2. Ghi Recall@50/Article Recall và coverage evidence, lý do Confidence/Model/Gate
   từ chối; kiểm claim/citation bằng người chấm. Không chỉ đếm SUCCESS.
3. Ghi latency warm/cold, search_count, số LLM calls, token/context và rate lỗi.
   Chưa có số đo live nên không hứa tăng recall/giảm latency hay hết từ chối.
4. Các câu từ chối đúng/nguồn sai phải tiếp tục bị chặn. Nếu expansion kéo sai
   evidence hoặc prompt sinh kết luận thiếu căn cứ, giữ off và sửa trên Dev.
5. Không chạy lại Test đã consumed hoặc thay artifact frozen để so sánh; dùng
   tập đánh giá mới đã được duyệt cho lần official tiếp theo.
