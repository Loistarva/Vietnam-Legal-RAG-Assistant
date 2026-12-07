# Feature spec: phát hành phiên bản kho văn bản có kiểm duyệt

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR8.9 (phần GĐ3: tự động), FR8.10; liên quan FR2.6-AC1, FR8.1, FR8.8, FR9.7, FR2.9 (xóa cache), NFR7.3 |
| Khối trên sơ đồ | Knowledge Base: Raw Data Sources → Vision-LLM Parser → NLP Pipeline → Parent-child Chunking → Elasticsearch / Qdrant (chuẩn bắt buộc) |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | Ready (bản thực dụng phục vụ nạp Corpus v3 580+ văn bản và Test v2 freeze) |
| Sprint dự kiến | GĐ3 (01–13/12), đợt 3 (08–10/12/2026) |
| Owner code | Knowledge Base (Dev 1 dữ liệu, Dev 4 index); đợt gấp: Dev 5 viết công cụ `scripts/corpus_release.py`, mời Dev 1 và Dev 4 review. Dữ liệu và quyết định kho vẫn thuộc Dev 1 / TL |

## 1. Mục tiêu

Kho hiện có phiên bản bằng SHA-256 của `data/chunking_output/chunks.jsonl` (chuẩn hóa xuống dòng, `embedding/vector_store.py::chunk_file_sha256`), và index kiểm hash khi mở (FR2.6-AC1). Nhưng việc đổi kho là thủ công: chạy chunking, build ES (`retrieval/build_bm25_index.py`), build Qdrant (`scripts/build_index.py`), tự kiểm Gold, tự ghi chú. Lần đổi corpus trước (thêm 9 chunk, PR #25) đã làm hỏng anchor Gold mà không ai phát hiện ngay. Corpus v3 (PR #77, 584 văn bản) sắp tới làm rủi ro này lớn hơn nhiều.

Spec này tự động hóa FR8.9 ("mỗi lần thêm hoặc sửa văn bản phải tạo phiên bản mới, đánh chỉ mục lại, xóa cache liên quan, chạy lại bộ hồi quy") và thêm quy trình FR8.10 ("người duyệt pháp lý xác nhận trước khi phiên bản mới được dùng").

## 2. Phạm vi

- **Làm:** công cụ dòng lệnh `scripts/corpus_release.py` với các bước `stage → index → regress → approve → activate`; sổ phát hành `data/reference/corpus_releases.json`; ghi chú thay đổi tự sinh; index mới không ghi đè index đang dùng; kiểm Gold trên kho mới; xóa cache phiên bản cũ.
- **Không làm:** sửa parser, chunking, NLP (chạy chúng như hiện nay); giao diện quản trị web; tự động đổi `retrieval/config.yaml` mà không qua PR (file nằm trong freeze Test); quyết định đưa văn bản nào vào kho (thuộc Dev 1/TL); khóa lại Gold/Test cho kho mới (D-15, Test v2).

## 3. Thiết kế

### 3.1. Trạng thái một phiên bản

```
staged ──index──► indexed ──regress──► regressed(pass|fail) ──approve──► approved ──activate (PR)──► active
   │                                          │                         └─reject──► rejected
   └──────────────────────────────────────────┴── (bất kỳ lỗi) ──► giữ trạng thái, ghi lỗi
```

Chỉ một phiên bản `active` tại một thời điểm; phiên bản cũ chuyển `superseded`. Không xóa bản ghi nào trong sổ.

### 3.2. Sổ phát hành (`data/reference/corpus_releases.json`)

Danh sách, chỉ thêm, mỗi phần tử:

```json
{
  "release_id": "corpus_<YYYYMMDD>_<sha12>",
  "corpus_sha256": "...", "parents_sha256": "...",
  "documents": 28, "parents": 1079, "children": 2322,
  "previous_release_id": "...",
  "source": {"git_sha": "...", "chunking_report_sha256": "...", "document_versions_sha256": "...", "provision_periods_sha256": "..."},
  "diff": {"documents_added": [], "documents_removed": [], "documents_changed": [], "children_added": 0, "children_removed": 0, "children_changed": 0, "metadata_changed_fields": {"validity_status": 0, "effective_to": 0}},
  "index": {"es_index": "bm25-<sha12>", "qdrant_collection": "vietnam_legal_chunks_<sha12>", "es_count": 0, "qdrant_count": 0, "dense_model": "BAAI/bge-m3", "built_at": "..."},
  "regression": {"status": "pass|fail|fail_test_anchor", "report": "reports/corpus_releases/<release_id>.md", "pytest": {...}, "gold_anchor": {...}, "retrieval_dev": {...}},
  "review": {"status": "approved|rejected|pending", "legal_reviewer": "<tên>", "reviewed_at": "YYYY-MM-DD", "scope": "...", "notes": "..."},
  "status": "staged|indexed|regressed|approved|active|superseded|rejected",
  "history": [{"step": "stage", "at": "...", "by": "<git user>", "result": "ok"}]
}
```

Bản ghi đầu tiên (`stage --baseline`) mô tả kho hiện hành `7105c484…` (28 văn bản, 1.079 parent, 2.322 child) với `status = active` và `review.status = "pending"` (chưa có người duyệt pháp lý thật; ghi như vậy, không bịa).

### 3.3. Các bước

| Lệnh | Việc làm | Điều kiện | Ghi |
| --- | --- | --- | --- |
| `stage --chunks <path> [--parents <path>]` | Tính `chunk_file_sha256`; so với bản `active`: văn bản thêm/bớt/đổi (theo `document_id`), child thêm/bớt/đổi (theo `chunk_id` + hash nội dung), số thay đổi theo trường metadata hiệu lực; kiểm FR8.1-AC1 (mọi `document_id` có trong danh mục, có `source_url`), FR8.5-AC1, FR8.6-AC1 trên kho mới | hash khác mọi bản đã có | bản ghi `staged`; `reports/corpus_releases/<release_id>.md` phần "Thay đổi" |
| `index` | Build ES vào index **mới** `bm25-<sha12>` (`retrieval/build_bm25_index.py --chunks <path> --index bm25-<sha12> --expected-corpus-sha256 <sha>`) và Qdrant collection **mới** `vietnam_legal_chunks_<sha12>` (`scripts/build_index.py --input <path> --collection vietnam_legal_chunks_<sha12> --expected-corpus-sha256 <sha>`, lưu ý cờ là `--input` và dùng `--index-dir` local trừ khi bổ sung `--qdrant-url`); kiểm FR8.8-AC1 (số tài liệu ES = số điểm Qdrant = số child; metadata index có hash corpus, model, số chiều) | `staged`; ES/Qdrant chạy | `index.*`, `indexed` |
| `regress` | (1) `pytest -q` toàn bộ (hoặc `--fast`: `test/test_chunking.py`, `test/schema_test.py`, `test/test_provision_periods.py`, `test/test_corpus_scope.py`); (2) **Gold anchor**: mọi `chunk_id`/`clause_id`/`article_id` Gold trong `data/benchmark/` (Dev và Test) tồn tại trong kho mới và còn trỏ tới cùng `document_id`; (3) retrieval Dev-45: trích tạm file 45 câu Dev-45 rồi chạy **hai bước** Hybrid (`retrieval/run_dev_retrieval.py --queries <dev45> --elasticsearch-index … --collection …`) tiếp nối Cross-Encoder + MMR (`scripts/run_reranker_dev.py`) → tính Recall@5, MRR@5 so với bản `active` | `indexed`, hoặc `regressed` để đo lại (lượt đo lại xóa kết quả cũ trước khi chạy; nếu lượt mới lỗi hoặc bị ngắt, bản về `indexed` với `regression.status = error`/`running`, nên `approve` bị chặn tới khi đo xong) | `regression.*`; `pass` khi (1) xanh, (2) 0 anchor Dev hỏng, (3) Recall@5 không giảm quá `max_recall_drop` (nếu chỉ anchor Test v1 hỏng thì ghi `fail_test_anchor` và nhắc khóa Test v2) |
| `approve --reviewer "<tên>" --scope "<phạm vi>" [--reject] [--notes …]` | Ghi xác nhận của người duyệt pháp lý (FR8.10) | `regressed` với `pass` hoặc `fail_test_anchor` (hoặc `--allow-failed-regression` kèm `--notes` giải thích); `--reject` nhận mọi kết quả hồi quy, không cần cờ này | `review.*`, `approved`/`rejected` |
| `activate` | **Không tự sửa config.** In ra (và ghi vào báo cáo) bản vá cho `retrieval/config.yaml` (`bm25.index`, `dense.collection`, `retrieval.corpus_path`) và nhắc cập nhật `docs/test_run_config_freeze.json` (sau khi lưu bản freeze cũ vào `docs/freezes/`) khi lên Corpus v3 / Test v2; bản vá gồm `bm25.index`, `dense.collection`, `dense.model`, `dense.index_dir`, `retrieval.corpus_path` và `reranking/config.yaml` `parent_context.parents_file`. Với từng cấu hình trên HEAD và trên đĩa có bật FR2.2, `activate --confirm` đối chiếu `corpus_path` và SHA-256 của tệp `registry_path` với bản đã duyệt. Sau khi PR merge, `activate --confirm` kiểm **toàn bộ** điều kiện ở mục 3.4a; chỉ khi tất cả khớp mới đổi trạng thái, chuyển bản cũ `superseded`, ghi `cache_invalidation = "api_restart_required"` và in bước khởi động lại API (cache bộ nhớ chỉ sống trong tiến trình API, xem spec FR2.9 mục 3.6). Không gọi `scripts/cache_admin.py` | `approved`; mọi điều kiện 3.4a khớp | `active` |

- Mọi bước ghi `history` với `git config user.name` và thời điểm UTC.
- Không bước nào xóa index cũ; dọn index là việc tay có xác nhận (`scripts/corpus_release.py prune --release-id … --yes`), chỉ cho bản `superseded`/`rejected`.
- `chunk_file_sha256` dùng đúng hàm hiện có (README mục 3: không đổi cách hash).

### 3.4a. Điều kiện của `activate --confirm`

So với bản ghi đã duyệt, trên cả `retrieval/config.yaml` + `reranking/config.yaml` ở HEAD và trên đĩa (hai bên phải giống nhau):

1. `bm25.index` = `index.es_index`; `dense.collection` = `index.qdrant_collection`; `retrieval.corpus_path` trỏ cùng file với `chunks_path`.
2. `dense.model` = `index.dense_model`; `dense.supported_models[dense.model].dimension` = `index.dimension`; `dense.index_dir` trỏ cùng thư mục với `index.index_dir`.
3. `parent_context.parents_file` trỏ cùng file với `parents_path`.
4. Hash file trên đĩa: `chunk_file_sha256(chunks_path)` = `corpus_sha256`, `chunk_file_sha256(parents_path)` = `parents_sha256`.
5. Metadata của Qdrant collection trong `<index_dir>/qdrant_storage` (`read_index_metadata`): `corpus_sha256`, `collection_name`, `model_name`, `dimension` khớp bản ghi và `mock_mode = false`.

Một điều kiện sai → lỗi nêu điều kiện đó, sổ phát hành không đổi (bản mới giữ `approved`, bản cũ giữ `active`, không ghi `cache_invalidation`).

### 3.4. Bảo vệ khi chạy

- `RAGPipeline`/API mở index theo `retrieval/config.yaml` như cũ; FR2.6-AC1 (collection có hash corpus khác → lỗi trước khi tìm) là lớp chặn cuối nếu config trỏ sai.
- Lượt chạy official (`scripts/run_rag_batch.py`) ghi `corpus_release_id` vào manifest (tra từ sổ theo `corpus_sha256`); không có trong sổ → cảnh báo trong manifest (`corpus_release_id: null`), không chặn (để không phá lượt chạy lịch sử).
- Test 30 và Gold Test đã khóa với kho `7105c484…`: `regress` báo anchor Test hỏng như **cảnh báo chặn kích hoạt cho Test** (ghi "Test v2 cần khóa lại", D-15), không sửa Gold.

### 3.5. Ghi chú thay đổi (FR8.9-AC2)

`reports/corpus_releases/<release_id>.md` tự sinh, gồm: bảng số lượng trước/sau; danh sách văn bản thêm/bớt/đổi (số hiệu + tiêu đề); số child đổi; thay đổi metadata hiệu lực (văn bản nào đổi `validity_status`/`effective_to`); kết quả hồi quy (pytest, Gold anchor, Recall@5/MRR@5 cũ → mới, CI); xác nhận pháp lý; lệnh đã chạy và commit.

## 4. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `max_recall_drop` | 0.02 (Recall@5 trên Dev-45; từ SRS 2.4.0 là Cit-Recall@5 trên Dev v2, FR8.9-AC10) | `configs/corpus_release.yaml` | Chưa có số đo độ dao động giữa các lần chạy lại nên chọn chặt; với 45 câu, 0.02 ≈ 1 câu. Kho mở rộng làm tăng nhiễu cạnh tranh nên giảm nhẹ là có thể; TL nới khi có lý do ghi trong báo cáo |
| `regression_mode` | `full` | như trên | |
| Tên index | `bm25-<sha12>`, `vietnam_legal_chunks_<sha12>` | như trên | Không ghi đè index đang dùng |

## 5. Tiêu chí chấp nhận

- **FR8.9-AC3** Given kho fixture A (active) và kho B khác 1 văn bản, When `stage --chunks B`, Then sổ có bản ghi `staged` với `corpus_sha256(B)`, `diff.documents_added`/`removed`/`changed` đúng, và báo cáo Markdown có phần "Thay đổi"; Given `stage` lại với cùng B, Then lỗi "đã có phiên bản này".
- **FR8.9-AC4** Given kho B có một `document_id` không có trong `data/reference/document_versions.json`, Then `stage` lỗi nêu `document_id` (FR8.1-AC1).
- **FR8.9-AC5** Given `index` với ES/Qdrant giả, Then tên index/collection mới có hậu tố `sha12` của B, index của A không bị gọi xóa/ghi; Given số tài liệu ES ≠ số child, Then bước thất bại, trạng thái giữ `staged`.
- **FR8.9-AC6** Given kho B làm mất một `chunk_id` Gold Dev, Then `regress` cho `fail`, báo cáo liệt kê ID hỏng; Given anchor hỏng chỉ ở Gold Test, Then `regress` ghi cảnh báo "Test v2 cần khóa lại" và `regression.status = fail_test_anchor`.
- **FR8.9-AC7** Given Recall@5 Dev-45 trên B thấp hơn A quá `max_recall_drop` (số giả), Then `regress` `fail`.
- **FR8.10-AC1** Given bản `regressed` `pass`, When `approve` thiếu `--reviewer` hoặc `--scope`, Then lỗi; When đủ, Then `review.status = approved`, có tên, ngày, phạm vi.
- **FR8.10-AC2** Given bản chưa `approved`, When `activate`, Then lỗi và không đổi trạng thái.
- **FR8.10-AC3** Given bản `approved` nhưng `retrieval/config.yaml` trên HEAD chưa trỏ tới index/collection của bản đó, When `activate --confirm`, Then lỗi in bản vá cần thiết; Given config khớp, Then bản này `active`, bản cũ `superseded`, bản ghi có `cache_invalidation = "api_restart_required"`, đầu ra nêu bước khởi động lại API, và `scripts/cache_admin.py` không được gọi.
- **FR8.10-AC4** Given bản `approved` và config đã khớp điều kiện 1 ở mục 3.4a, When `activate --confirm` với đúng một sai lệch trong số: file parents đổi sau khi duyệt, `dense.model` khác, số chiều khác, `dense.index_dir` khác, `parent_context.parents_file` khác, metadata Qdrant collection khác (mỗi trường hợp một test), Then lỗi nêu sai lệch, sổ phát hành giữ nguyên trạng thái của cả hai bản và không có `cache_invalidation`.
- **FR8.9-AC8** Manifest lượt chạy lô có `corpus_release_id` khi `corpus_sha256` có trong sổ, `null` khi không.
- **FR8.9-AC9** `stage --baseline` trên repo hiện tại tạo đúng bản ghi kho `7105c484…` với 28 văn bản, 1.079 parent, 2.322 child, `review.status = pending`.
- **FR8.9-AC10** (SRS 2.4.0, D-22) Given `regression_benchmark: dev_v2` trong `configs/corpus_release.yaml`, When `regress`, Then hồi quy chạy `scripts/run_corpus_v3_dev_regression.py` trên Dev v2 (300 Positive + 60 Negative) bằng chỉ mục ES/Qdrant của chính bản đó, không chạy Test v2 (trước khi đọc cấu hình, kho hay khởi tạo backend, mọi dòng phải có `split = dev`, ID `V2_DEV_POS_`/`V2_DEV_NEG_` đúng file và không trùng, bất kể tên file hay `--limit-*`); `fail` khi pytest đỏ, khi có văn bản Gold Dev v2 (`doc_key`) không có trong kho, khi TVR < `min_tvr`, hoặc khi Cit-Recall@5 sau rerank giảm quá `max_recall_drop` so với bản `active` đã đo trên Dev v2; bản đầu tiên đo trên Dev v2 ghi `baseline = null` để người duyệt xét số tuyệt đối; chỉ thiếu văn bản Gold Test v2 thì `fail_test_anchor`. Giá trị khác `dev45`, `dev_v2` bị từ chối.
  Dữ liệu đầu vào không nằm trên git (review của TL trên PR #88): bản staging Corpus v3 lấy bằng `scripts/fetch_corpus_v3_staging.py` (GitHub Release asset, SHA-256 ghi ở `data/staging/corpus_v3_20261130/staging_asset.json`); bản nháp Test v2 lấy từ nhánh `data/corpus-v3-staging` (PR #77). Thiếu file Gold Test v2 thì `regress` báo lỗi và dừng, không bỏ qua bước kiểm anchor Test.

Test dùng kho fixture nhỏ trong `tmp_path` và ES/Qdrant giả; không chạm `data/chunking_output/` thật ngoài AC9 (chỉ đọc).

## 6. Cách đo

Không có KPI riêng. Bằng chứng thực tế: chạy `stage → index → regress` trên corpus v3 staging (PR #77) khi TL cho phép, đính báo cáo; `approve` chỉ khi có người duyệt pháp lý thật.

## 7. Ảnh hưởng tới phần đã có

- Không đổi parser/chunking/index code; gọi các script hiện có.
- FR8.9 chuyển từ "Một phần (thủ công)" sang "Có" cho phần tự động; FR8.10 "Một phần" cho tới khi có xác nhận pháp lý thật.
- Thêm `data/reference/corpus_releases.json` (file dữ liệu tham chiếu mới; AGENTS.md cấm sửa `data/reference/*` → bản ghi baseline do Claude/TL tạo trong PR, không giao Codex).

## 8. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Build index mới tốn thời gian/GPU (2.322 → ~6.000+ child với corpus mở rộng) | Chạy ngoài giờ demo; index mới không ảnh hưởng index đang dùng |
| Người dùng kích hoạt nhầm kho chưa duyệt | `activate` cần `approved` + config trên HEAD khớp (qua PR) |
| Không có người duyệt pháp lý thật trước 13/12 | Ghi `pending`; FR8.10 "Một phần"; không bịa người duyệt |
| Gold hỏng âm thầm | Bước Gold anchor bắt buộc trong `regress` |

## 9. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| Kích hoạt qua PR (không tự sửa config) | Có (kèm cập nhật `docs/test_run_config_freeze.json` khi lên Test v2) | **Đã chốt** |
| Người duyệt pháp lý | TL chỉ định (NFR7.3, D-09) | **Đã chốt** |
| `max_recall_drop` | 0.02 | **Đã chốt** |

## 10. Bằng chứng khi xong

> Điền khi khối hoàn thành: `test/scripts/test_corpus_release.py`, `data/reference/corpus_releases.json` (bản baseline), `reports/corpus_releases/<baseline>.md`, commit, dòng ma trận FR8.9, FR8.10.
