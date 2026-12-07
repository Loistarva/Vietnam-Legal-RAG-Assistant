# Feature spec: trích bộ lọc metadata từ câu hỏi

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR2.2; liên quan FR2.1, FR2.4, FR2.11, FR8.6 |
| Khối trên sơ đồ | SuperRouter (Intent Routing · HyDE · **Metadata Filters Extraction**) → **Metadata & Temporal Pre-filter** → BM25 ∥ Dense (phần Retrieval, chuẩn bắt buộc) |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | Ready (đã rà soát cho Corpus v3 580+ văn bản) |
| Sprint dự kiến | GĐ3 (01–13/12), đợt 1 (02–04/12/2026) |
| Owner code | Trích bộ lọc: `agent/router/` (Dev 4). Áp bộ lọc xuống ES/Qdrant: `retrieval/`, `embedding/` (Dev 4). Contract `MetadataFilters`: Dev 3. Nối vào pipeline: Dev 5. Đợt gấp: Dev 5 hiện thực, mời Dev 3/Dev 4 review |

## 1. Mục tiêu

Khi người dùng nêu rõ văn bản ("Điều 8 Luật Hôn nhân và gia đình 2014", "Nghị định 123/2015"), truy xuất hiện vẫn tìm trên toàn kho và có thể xếp chunk của văn bản khác lên trên. FR2.2 yêu cầu trích các tín hiệu này thành bộ lọc metadata để **thu hẹp** ứng viên trước BM25 và Dense, kết hợp với bộ lọc hiệu lực đang có. Gắn với BO-01 (Recall@5, MRR@5) cho nhóm câu có nêu văn bản/Điều, và BO-03 (Citation Precision).

## 2. Phạm vi

- **Làm:**
  - Trích từ câu hỏi: văn bản cụ thể (số hiệu, tên, tên + năm), loại văn bản, cơ quan ban hành, năm ban hành, số Điều, số Khoản.
  - Quy mọi tín hiệu về các trường lọc mà ES, Qdrant và chế độ precomputed cùng hiểu.
  - Fallback khi bộ lọc không cho ứng viên nào: bỏ bộ lọc metadata, **giữ bộ lọc hiệu lực**, ghi lại.
  - Nối vào `AskService` → `RAGPipeline` → `CandidateSource` → `RetrievalPipeline` (tham số `metadata_filters` đã có ở `reranking/pipeline.py::RetrievalPipeline.run`).
- **Không làm:**
  - Trích bằng LLM (luật và danh mục là đủ, tất định, không tốn lời gọi model).
  - Đổi `as_of_date` theo năm của văn bản được nhắc (FR2.1 giữ nguyên: năm trong tên văn bản không phải ngày áp dụng; đã kiểm `retrieval/temporal.py::extract_question_as_of_date` trả `None` cho "Theo Luật Hôn nhân và gia đình 2000, …").
  - Lọc theo Điểm (`point_ref`): chỉ tới Khoản.
  - Đánh chỉ mục lại ES/Qdrant.

## 3. Thiết kế

### 3.1. Luồng

```
AskService.run
  → router.route(...)                          # như hiện nay
  → nếu action == LEGAL_RETRIEVAL và extraction.enabled:
        filters, extraction_trace = MetadataFilterExtractor.extract(query)   # agent/router/metadata_extraction.py
  → pipeline.run(..., metadata_filters=filters)
       → source.fetch(..., metadata_filters=filters)
            live:        RetrievalPipeline.run(query, metadata_filters=filters)  (ES + Qdrant lọc trước)
            precomputed: lọc sau trên Top-50 của artifact (mục 3.5)
       → nếu filters khác rỗng và kết quả rỗng:
            fetch lại với metadata_filters=None (giữ as_of_date) → trace.metadata_filter_fallback = "no_match"
```

### 3.2. Bộ trích (`agent/router/metadata_extraction.py`, mới)

Dùng lại code đã có, không viết bộ nhận diện thứ hai:

- Văn bản: `evaluation/citation_parser.py::_alias_mentions(text, alias_map)` với `evaluation/document_aliases.py::load_alias_map()` (registry `data/reference/document_aliases.json`). Đổi `_alias_mentions` thành hàm công khai `find_alias_mentions` (giữ tên cũ làm bí danh). Mỗi mention có `resolution.status ∈ {resolved, ambiguous, …}` và `resolution.candidates` (đã kiểm: "Luật Hôn nhân và gia đình 2014" → `resolved` `l_52_2014_qh13`; "Luật hôn nhân và gia đình" → `ambiguous` với 3 bản 1986/2000/2014; "Nghị định 123/2015" → `nd_123_2015_nd_cp`).
- Điều/Khoản: `evaluation/citation_parser.py::_parse_provisions(text)` (đổi thành `parse_provisions` công khai, giữ bí danh) trả `article_number`, `clause_number`.
- Loại văn bản, cơ quan ban hành, năm: luật từ khóa trong bộ trích, đối chiếu danh mục `data/reference/document_versions.json` (28 văn bản, có `document_id`, `document_type`, `issuing_body`, `issue_date`).
- Danh mục Điều/Khoản để kiểm tồn tại: dựng một lần từ `data/chunking_output/chunks.jsonl` (các trường `document_id`, `article_id`, `article_number`, `clause_id`, `clause_ref`). Không dùng `data/reference/article_index.json` (sơ đồ ID cũ `L01_D01`, không khớp corpus).

PR kích hoạt kho mới cập nhật cả ba đường dẫn `registry_path`, `alias_map_path` và `corpus_path` trong `configs/metadata_extraction.yaml`, và đặt `ambiguous_document_filter` theo kết quả đo trên Dev của kho đó.

Corpus v3 (cập nhật 05/12):
- Đặt `registry_path: data/chunking_output_v3/document_versions_v3.json` và `alias_map_path: data/reference/document_aliases_v3.json`. Bảng này dùng quy tắc bí danh v2 (`docs/document_aliases.md`, mục "Cập nhật 05/12").
- Đặt `ambiguous_document_filter: false` và `extraction_version: metadata_extraction_v2`.
- Lý do: trên Dev v2 Positive, quy tắc 2 lọc 4/300 câu.
  - Nếu chỉ lọc theo các phiên bản luật được nêu tên, cả 4 câu bị loại mất văn bản Gold.
  - Thêm phiên bản văn bản (đoạn dưới) cứu được 1 câu nhờ VBHN; 3 câu còn lại vẫn mất Gold, vì Gold là văn bản hướng dẫn thi hành, như Nghị quyết 35/2000/QH10.
  - Tắt quy tắc 2 thì không câu nào bị lọc nhầm.
  - Báo cáo: `reports/fr2_2/fr2_2_corpus_v3_dev_v2.md`, sinh bằng `scripts/report_fr2_2_dev_v2.py`.

Quy tắc (theo thứ tự; dừng ở quy tắc đầu tiên áp dụng được cho phần văn bản):

| # | Tín hiệu trong câu hỏi | Bộ lọc tạo ra |
| --- | --- | --- |
| 1 | Đúng một mention `resolved` (hoặc nhiều mention cùng một `document_id`) | `document_ids = [id]` |
| 2 | Một mention `ambiguous` (ví dụ "Luật hôn nhân và gia đình") và không có mention khác | `ambiguous_document_filter = true`: `document_ids = candidates` (để bộ lọc hiệu lực chọn bản có hiệu lực tại `as_of_date`). `false`: không lọc văn bản, `skipped = "ambiguous_document"` |
| 3 | Hai văn bản khác nhau trở lên (câu so sánh) | không lọc văn bản; `extraction_trace.skipped = "multiple_documents"` |
| 4 | Không có mention nhưng có loại văn bản cụ thể ("thông tư liên tịch", "nghị định", "thông tư", "nghị quyết") và/hoặc cơ quan ban hành ("Hội đồng Thẩm phán", "Tòa án nhân dân tối cao", "Viện kiểm sát nhân dân tối cao", "Chính phủ", "Bộ Tư pháp", "Bộ Y tế", "Quốc hội") và/hoặc "năm YYYY" gắn với văn bản ("nghị định năm 2015"). **Khớp theo thứ tự cụm dài trước + ranh giới từ (longest-match-first)** để `"thông tư liên tịch"` không bị khớp đè với `"thông tư"`, và `"hội đồng thẩm phán"` không bị giao nhầm với `"tòa án nhân dân tối cao"` | `document_ids` = các văn bản trong danh mục khớp **tất cả** tín hiệu có mặt; rỗng thì không lọc (`skipped = "no_catalog_match"`); nếu số văn bản khớp vượt `max_ids_per_field` (mặc định 30, rất hay gặp trên Corpus v3 580+ văn bản) thì **không lọc** và ghi `skipped = "filter_too_broad"` thay vì báo lỗi |
| 5 | Chỉ có chữ "luật"/"pháp luật"/"theo quy định" chung chung | không lọc |

**Phiên bản văn bản.** Danh mục Corpus v3 ghi `superseded_text_by` khi một văn bản được thay bằng văn bản khác: văn bản hợp nhất (46 dòng) hoặc quyết định mới hơn (3 dòng). Mọi `document_ids` do quy tắc 1, 2 và 4 tạo ra được thêm các văn bản thay thế đó, theo cả chuỗi; trace ghi số văn bản thêm vào ở `text_versions_added`. Bộ lọc hiệu lực sẽ giữ bản có hiệu lực tại `as_of_date`. Ví dụ: chunk của `l_52_2014_qh13` hết hiệu lực từ 2025-08-27, chunk của `121vbhnvpqh` có hiệu lực từ ngày đó. Không có bước này, "Luật HNGĐ 2014" sẽ lọc ra rỗng với mọi `as_of_date` sau 2025-08-27. Danh mục v1 không có trường này nên hành vi trên kho v1 không đổi. Bộ trích báo lỗi khi khởi tạo nếu `superseded_text_by` trỏ tới văn bản ngoài danh mục.

Điều và Khoản chỉ được lọc khi phần văn bản cho **đúng một** `document_id` trước khi thêm phiên bản (quy tắc 1, hoặc quy tắc 4 khi danh mục chỉ khớp một văn bản). Điều N được tìm ở từng phiên bản: VBHN giữ số Điều của văn bản gốc. Với quy tắc 2 (tên mơ hồ, nhiều phiên bản) không lọc Điều: số Điều giữa các phiên bản luật khác nhau không tương ứng nội dung (Điều 8 Luật 2014 khác Điều 8 Luật 1986).

- "Điều N" → `article_ids = [article_id]` nếu danh mục chunk có Điều N của văn bản đó; không có thì không lọc Điều, `skipped = "article_not_in_corpus"` (vẫn giữ bộ lọc văn bản).
- "Khoản M Điều N" → thêm `clause_ids = [clause_id]` nếu tồn tại.
- "Điều N" mà không xác định được một văn bản → không lọc Điều (cùng số Điều có ở mọi văn bản).

Năm ở quy tắc 4 chỉ được hiểu là năm ban hành khi đứng ngay sau loại văn bản hoặc sau "ban hành năm"; "năm 2010 kết hôn" là ngày áp dụng (FR2.1), không phải năm ban hành. Bộ trích không đọc năm nếu `extract_question_as_of_date` đã dùng chính cụm đó (so vị trí theo từng đoạn gốc / đoạn trả lời bổ sung khi là câu ghép nhiều dòng từ spec FR7 §4.5).

### 3.3. Contract: `MetadataFilters` (`week14_v1.0`)

`schemas/models.py::MetadataFilters` hiện chỉ có 6 trường so khớp một giá trị. Năm ban hành và cơ quan ban hành không có trường, và lọc theo một tên văn bản mơ hồ cần nhiều giá trị. Chốt trong `week14_v1.0`:

| Trường mới | Kiểu | Nghĩa |
| --- | --- | --- |
| `document_ids` | `list[str] \| None`, 1–30 phần tử, không trùng | chunk có `document_id` thuộc danh sách |
| `article_ids` | `list[str] \| None`, 1–30 phần tử | chunk có `article_id` thuộc danh sách |
| `clause_ids` | `list[str] \| None`, 1–30 phần tử | chunk có `clause_id` thuộc danh sách |

- Trường cũ (`document_id`, `article_id`, …) giữ nguyên để bản ghi cũ hợp lệ; bộ trích chỉ ghi trường mới. Một filter không được có cả `document_id` và `document_ids` (validator báo lỗi).
- Cơ quan ban hành và năm ban hành được quy về `document_ids` bằng danh mục ở bước trích, nên không cần trường riêng và không cần đánh chỉ mục `issue_date`. Ghi chú này vào SRS FR2.2 (SRS 2.3.0) để câu "cơ quan ban hành, năm ban hành" có nghĩa kiểm chứng được.

### 3.4. Áp bộ lọc (code của Dev 4)

| File | Thay đổi |
| --- | --- |
| `retrieval/metadata_filters.py` | `FILTER_FIELDS` thêm 3 trường danh sách; `normalize_metadata_filters` trả `dict[str, str \| tuple[str, ...]]` (danh sách → tuple đã sắp, bỏ trùng); `metadata_matches` so `in` cho trường danh sách |
| `retrieval/hybrid_retriever.py` (BM25 ES) | Trường danh sách → `{"terms": {"document_id": [...]}}` (tương tự `article_id`, `clause_id`); trường một giá trị giữ `term` |
| `embedding/vector_store.py` (Qdrant) | Trường danh sách → `FieldCondition(key=..., match=MatchAny(any=[...]))`; nhánh bộ nhớ dùng `metadata_matches` |
| `retrieval/adapter.py` | Truyền nguyên `MetadataFilters` mới; `RetrievalBundle.metadata_filters` ghi đủ trường |

Bộ lọc hiệu lực (`build_temporal_filter`, `build_active_legal_filter`) không đổi và luôn đi cùng (`must`/`filter`).

### 3.5. Chế độ precomputed

Artifact precomputed được truy xuất **không** có bộ lọc metadata. Khi `metadata_filters` khác rỗng ở chế độ này: lọc sau trên toàn bộ hàng của artifact bằng `metadata_matches`, giữ thứ tự `rank`, đánh lại `rank` 1..n, rồi cắt `rerank_output_k`. Trace ghi `filters.filter_mode = "post_filter_precomputed"`. Đây là xấp xỉ (lọc trước trên toàn kho có thể lấy chunk ngoài Top-50); chỉ dùng cho đo Dev, không dùng để báo KPI của FR2.2 (mục 6 dùng đường live).

### 3.6. Nối vào orchestrator (Dev 5)

- `AskService.run`: sau `next_action == "rag"`, gọi extractor nếu `configs/metadata_extraction.yaml::enabled`; truyền `metadata_filters` vào `self.pipeline.run`.
- `RAGPipeline.run(..., metadata_filters: MetadataFilters | None = None)`; `CandidateSource.fetch` nhận thêm `metadata_filters` (Protocol trong `orchestration/interfaces.py` thêm tham số tùy chọn, mặc định `None`, giữ tương thích nguồn giả cũ).
- Fallback (FR2.2 "không tìm thấy gì thì bỏ bộ lọc metadata"): nếu `filters` khác rỗng và `envelope["results"]` rỗng → gọi `fetch` lần hai với `metadata_filters=None` cùng `as_of_date`. Không fallback khi có kết quả nhưng điểm thấp (để Confidence Filter quyết định, FR1.5/FR3.3).
- `scripts/run_rag_batch.py` (chạy lô): extractor **tắt** cho lượt official (README mục 3); có cờ `--metadata-extraction` cho đo Dev.

### 3.7. Trace và log

- `retrieval_trace.filters` (đã có, FR2.11) thêm: `metadata_filters` (đã áp, dạng JSON của `MetadataFilters`), `filter_mode` (`prefilter` / `post_filter_precomputed`), `metadata_filter_fallback` (`null` / `"no_match"`), `extraction`: `{"version": "metadata_extraction_v1", "rules": [...số quy tắc đã khớp...], "skipped": "<lý do>" | null, "document_mentions": <số mention>, "text_versions_added": <số văn bản thay thế được thêm>}`. Không ghi đoạn văn bản gốc của câu hỏi.
- Sự kiện mới stage `router`: `events.emit("router", "metadata_filters_extracted", "ok", filter_fields=[...tên trường...], document_count=…, fallback=None)`; khi fallback: stage `retrieval`, `events.emit("retrieval", "metadata_filter_dropped", "fallback", reason="no_match")`. Thêm khóa an toàn tương ứng vào `SAFE_METADATA_KEYS`.

## 4. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `enabled` | `true` cho API/CLI sau khi đạt mục 6; `false` trong PR đầu | `configs/metadata_extraction.yaml` (mới; không đặt trong `retrieval/config.yaml` vì file đó nằm trong freeze Test) | Bật khi đo không làm giảm |
| `extraction_version` | `metadata_extraction_v1` | như trên | Truy vết |
| `max_ids_per_field` | 30 | như trên | Giới hạn `terms`/`MatchAny`; nếu quy tắc 4 khớp > 30 văn bản (Corpus v3 580+ văn bản) thì bỏ lọc (`skipped = "filter_too_broad"`) |
| `document_type_keywords` | map cụm → giá trị `document_type` của danh mục: "nghị định" → `Nghị định`, "thông tư liên tịch" → `Thông tư liên tịch`, "thông tư" → `Thông tư`, "nghị quyết" → `Nghị quyết` | như trên | Giá trị phải khớp `document_type` trong `document_versions.json`; test kiểm mọi giá trị đích có trong danh mục |
| `issuing_body_keywords` | map cụm trong câu hỏi → tên cơ quan chuẩn: "chính phủ" → `Chính phủ`; "bộ tư pháp" → `Bộ Tư pháp`; "bộ y tế" → `Bộ Y tế`; "quốc hội" → `Quốc hội`; "hội đồng thẩm phán" → `Hội đồng Thẩm phán Tòa án nhân dân tối cao`; "tòa án nhân dân tối cao", "tandtc" → `Tòa án nhân dân tối cao`; "viện kiểm sát nhân dân tối cao", "vksndtc" → `Viện kiểm sát nhân dân tối cao` | như trên | Một văn bản khớp khi tên cơ quan chuẩn **nằm trong** `issuing_body` của danh mục (sau chuẩn hóa NFC + casefold), vì thông tư liên tịch có `issuing_body` gộp nhiều cơ quan ("Tòa án nhân dân tối cao, Viện kiểm sát nhân dân tối cao, Bộ Tư pháp"). Giá trị hiện có trong danh mục (30/11): `Bộ Tư pháp`, `Bộ Y tế`, `Chính phủ`, `Hội đồng Thẩm phán Tòa án nhân dân tối cao`, `Quốc hội`, chuỗi gộp TTLT. Lưu ý "Tòa án nhân dân tối cao" cũng nằm trong tên Hội đồng Thẩm phán: đó là khớp chấp nhận được (cùng hệ thống ban hành) |
| `fallback_on_empty` | `true` | như trên | FR2.2 |
| `ambiguous_document_filter` | `true` (kho v1); `false` khi activate Corpus v3 | như trên | Quy tắc 2. Tắt trên Corpus v3 vì trên Dev v2 quy tắc này loại mất Gold ở 3/4 câu nó lọc, kể cả khi đã thêm phiên bản văn bản (mục 3.2) |

## 5. Tiêu chí chấp nhận

- **FR2.2-AC1** Given "Theo Điều 8 Luật Hôn nhân và gia đình 2014, nữ bao nhiêu tuổi được kết hôn?", When trích, Then `metadata_filters = {document_ids: ["l_52_2014_qh13"], article_ids: ["l_52_2014_qh13_art_8"]}`, và mọi ứng viên live có `document_id = l_52_2014_qh13`, `article_id = l_52_2014_qh13_art_8`.
- **FR2.2-AC2** Given `ambiguous_document_filter = true`, "Luật hôn nhân và gia đình quy định tuổi kết hôn thế nào?" và `as_of_date = 2026-11-30`, Then `document_ids` = 3 bản (1986, 2000, 2014); sau bộ lọc hiệu lực chỉ còn chunk của `l_52_2014_qh13`; Given `as_of_date = 1995-06-01`, Then chỉ còn chunk của `l_21_lct_hdnn7`.
- **FR2.2-AC3** Given câu nhắc hai văn bản khác nhau, Then không có bộ lọc văn bản, `extraction.skipped = "multiple_documents"`.
- **FR2.2-AC4** Given "Theo Luật Hôn nhân và gia đình 2000, …" và `as_of_date = 2026-11-30` (Luật 2000 hết hiệu lực từ 2015-01-01), When truy xuất, Then lần đầu rỗng, pipeline truy xuất lại không có bộ lọc metadata nhưng **vẫn** có bộ lọc hiệu lực, `metadata_filter_fallback = "no_match"`, không ứng viên nào có hiệu lực sai tại `as_of_date` (FR2.4-AC1 vẫn đạt).
- **FR2.2-AC5** Given "Nghị định của Chính phủ năm 2015 về hộ tịch quy định gì?", Then `document_ids` = các văn bản danh mục có `document_type = Nghị định`, `issuing_body` chứa `Chính phủ`, năm của `issue_date` = 2015; với danh mục 30/11 đó là `["nd_10_2015_nd_cp", "nd_123_2015_nd_cp"]` (test tính tập kỳ vọng từ `document_versions.json`, không viết cứng).
- **FR2.2-AC6** Given "Năm 2010 kết hôn thì áp dụng luật nào?", Then không có bộ lọc năm ban hành (năm thuộc `as_of_date`, FR2.1-AC1), `as_of_date = 2010-12-31`.
- **FR2.2-AC7** Given "Điều 999 Luật Hôn nhân và gia đình 2014", Then chỉ lọc văn bản, `extraction.skipped = "article_not_in_corpus"`.
- **FR2.2-AC8** Given cùng `MetadataFilters` và `as_of_date`, Then bộ lọc ES (DSL `terms` + temporal), Qdrant (`MatchAny` + temporal) và `metadata_matches` (bộ nhớ/precomputed) cho cùng tập chunk trên fixture corpus (mở rộng test đối chiếu `test/test_retrieval_filter_conformance.py` của FR2.4-AC4).
- **FR2.2-AC9** Given `MetadataFilters(document_id="x", document_ids=["y"])` hoặc danh sách > `max_ids_per_field`, Then lỗi validation nêu trường.
- **FR2.2-AC10** Given câu xã giao hoặc ngoài phạm vi, Then extractor không chạy (không có sự kiện `metadata_filters_extracted`).
- **FR2.2-AC11** `retrieval_trace.filters` có `metadata_filters`, `filter_mode`, `metadata_filter_fallback`, `extraction.version`; log không chứa nguyên văn câu hỏi (NFR7.2).
- **FR2.2-AC12** Given "Thông tư liên tịch của Bộ Tư pháp..." (test longest-match-first) → chỉ khớp `Thông tư liên tịch`, không bị giao nhầm với `Thông tư`; Given danh mục fixture có 40 Nghị định của Chính phủ và câu hỏi "Nghị định của Chính phủ quy định gì?" (`max_ids_per_field = 30`), Then không tạo bộ lọc và `extraction.skipped = "filter_too_broad"` (không ném lỗi validation).
- **FR2.2-AC13** Given `ambiguous_document_filter = false` và "Luật hôn nhân và gia đình quy định tuổi kết hôn thế nào?", Then không có bộ lọc văn bản, `extraction.rules = [2]`, `extraction.skipped = "ambiguous_document"`.
- **FR2.2-AC14** Given danh mục Corpus v3 và "Theo Điều 8 Luật Hôn nhân và gia đình 2014, …", Then `document_ids = ["121vbhnvpqh", "l_52_2014_qh13"]`, `article_ids` có Điều 8 của cả hai văn bản, `extraction.text_versions_added = 1`. Given danh mục có `superseded_text_by` trỏ ra ngoài danh mục, Then bộ trích báo lỗi khi khởi tạo.

## 6. Cách đo

| Chỉ số | Tập dữ liệu | Cách tính | Ngưỡng đạt để bật `enabled = true` |
| --- | --- | --- | --- |
| Độ chính xác trích (văn bản, Điều) | Bộ câu viết tay `test/fixtures/metadata_extraction/cases_v1.jsonl` (≥ 40 câu, gồm câu Dev-45 có nêu văn bản và câu tạo thêm; nhãn do người duyệt) | so `document_ids`/`article_ids` với nhãn | ≥ 95% đúng hoàn toàn; 0 câu lọc sai văn bản (lọc sai nguy hiểm hơn không lọc) |
| Recall@5, MRR@5 (live) | Dev-45, chỉ các câu extractor tạo bộ lọc | `evaluation/metrics.py`, so với cùng câu khi tắt extractor | không giảm |
| Tỷ lệ fallback | Dev-45 | số câu `metadata_filter_fallback = no_match` | ghi lại |

Không đọc Test. Số đo ghi ở `reports/sprint14/metadata_extraction_dev.md`.

## 7. Ảnh hưởng tới phần đã có

- KPI: BO-01, BO-03 trên nhóm câu nêu văn bản; câu không nêu văn bản không đổi (extractor không tạo bộ lọc).
- Cần chạy lại: FR2.4 (temporal + metadata cùng lúc), FR2.4-AC4 (đối chiếu ES/Qdrant/precomputed), FR2.11 (trace), FR1.9 (router trước retrieval), `test/test_hybrid_retriever.py`, `test/test_dense_retriever.py`, `test/test_bm25_retrieval.py`, `test/test_retrieval_adapter.py`.
- Đánh chỉ mục lại: không (ES đã có `document_id`, `article_id`, `clause_id` dạng `keyword`, `retrieval/build_bm25_index.py`; Qdrant lọc payload).
- Cache (spec FR2.9): khóa cache truy xuất phải gồm `metadata_filters` đã áp.

## 8. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Lọc nhầm văn bản làm mất căn cứ đúng | Chỉ lọc khi nhận diện chắc (mention `resolved` hoặc danh mục khớp mọi tín hiệu); câu so sánh không lọc; ngưỡng 0 câu lọc sai ở mục 6 |
| Người dùng hỏi về văn bản đã hết hiệu lực tại `as_of_date` và nhận câu trả lời theo văn bản đang có hiệu lực | Đúng FR2.2/FR2.4 (không bỏ bộ lọc hiệu lực). Trace ghi `no_match`; Prompt B đã nêu "có hiệu lực tại ngày …". Gợi ý cải tiến sau: thông báo cho người dùng chọn `as_of_date` khác (ngoài phạm vi spec) |
| Registry alias `pending_peer_review` | Bộ trích dùng `resolution.status`; nhãn mục 6 do người duyệt; alias sai sửa ở registry (Dev 1), không vá trong bộ trích |
| Đổi `_alias_mentions`, `_parse_provisions` sang công khai làm vỡ code đánh giá | Giữ bí danh tên cũ; chạy `test/test_citation_parser.py`, `test/test_document_aliases.py` |
| Corpus v3 (PR #77) thay danh mục | Danh mục và danh sách Điều đọc từ file tại lúc khởi động; ghi SHA-256 corpus trong `extraction` trace |

## 9. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| Thêm trường danh sách vào `MetadataFilters` | Có (`document_ids`, `article_ids`, `clause_ids`, tối đa 30), `week14_v1.0` | **Đã chốt** |
| Năm và cơ quan ban hành | Quy về `document_ids` qua danh mục; bỏ lọc khi > 30 (`filter_too_broad`); sửa FR2.2 trong SRS 2.3.0 | **Đã chốt** |
| Vị trí bộ trích | `agent/router/metadata_extraction.py` (khối SuperRouter), gọi từ `AskService` sau khi route | **Đã chốt** |
| Bật trong chạy lô | Tắt cho official; có cờ cho đo Dev | **Đã chốt** |

## 10. Bằng chứng khi xong

> Điền khi khối hoàn thành: `test/agent/test_metadata_extraction.py`, mở rộng `test/test_retrieval_filter_conformance.py`, `test/orchestration/test_metadata_filter_fallback.py`, báo cáo `reports/sprint14/metadata_extraction_dev.md`, commit, dòng ma trận FR2.2.
