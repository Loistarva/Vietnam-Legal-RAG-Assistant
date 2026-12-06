# Feature spec: MMR trong Confidence Filter và Top-10 sau reranker

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu SRS | FR3.2; FR2.8 (phần Top-10, D-04, D-13); ảnh hưởng FR3.1, FR3.3, FR4.1, FR4.2, FR2.11 |
| Khối trên sơ đồ | Cross-Encoder Neural Reranker → **Top-10** → Confidence Threshold Filter (LLM Judge + **MMR**) → Parent-Context Resolver (phần Retrieval, chuẩn bắt buộc) |
| Người viết | Dev 5 |
| Người duyệt | Tech Lead |
| Trạng thái | Ready (đã rà soát P0-1) |
| Sprint dự kiến | GĐ3 (01–13/12), đợt 1 (02–04/12/2026) |
| Owner code | Dev 5 (`reranking/`, `orchestration/rag_pipeline.py`) |

## 1. Mục tiêu

Hiện reranker giữ Top-5 và cả 5 đi thẳng vào prompt (`rerank_top_k = 5` dùng cho hai việc, D-13). Sơ đồ yêu cầu reranker chuyển Top-10 sang Confidence Filter, và bộ lọc chọn tối đa `max_evidence = 5` ứng viên "vừa liên quan vừa không trùng lặp" bằng MMR. Lợi ích dự kiến: khi Top-5 có nhiều chunk cùng một Điều (cùng parent), các chunk này chiếm chỗ của căn cứ thứ hai ở văn bản hoặc Điều khác; MMR thay chunk trùng bằng ứng viên hạng 6–10 có nội dung khác. Gắn với BRD BO-01 (Recall@5 của evidence đưa vào prompt) và BO-03 (Citation Recall). Spec này cũng thực hiện phần còn nợ của D-13: tách `rerank_output_k` khỏi `max_evidence`.

## 2. Phạm vi

- **Làm:**
  - Tách hai tham số: `rerank_output_k` (số đầu ra reranker, mặc định 10) và `max_evidence` (số evidence tối đa vào ngữ cảnh, mặc định 5).
  - Thêm bước chọn MMR sau ngưỡng tin cậy hiện có, trước Parent-Context Resolver, cho cả đường live và precomputed.
  - Chuyển Parent-Context Resolver ở đường live ra sau bước chọn (đúng thứ tự sơ đồ).
  - Ghi trace, log, manifest cho bước chọn; script đo offline trên Dev-45.
- **Không làm:**
  - LLM Judge (`FR3.1` phần GĐ3: lệch có chủ đích, hoãn ở SRS 2.3.0, README mục 1.2).
  - Thay đổi reranker, model, `candidate_text`, `retrieval_top_k = 50`, `rrf_k = 60`.
  - Đổi giới hạn contract `EvidenceItem.evidence_index ≤ 5` và `MAX_EVIDENCE_ITEMS = 5` (`reranking/context_builder.py`): `max_evidence` không được vượt 5.
  - Chạy lại Test 30.

## 3. Thiết kế

### 3.1. Thứ tự xử lý mới (cả live và precomputed)

```
candidates (Top-50 sau RRF)
  → Cross-Encoder, sắp theo reranker_score giảm dần, giữ rerank_output_k (10)      [rerank]
  → apply_confidence_threshold (giữ nguyên logic GĐ1: top1 < min_top1_score → low_confidence;
    bỏ đuôi dưới min_evidence_score)                                                 [confidence]
  → select_evidence: MMR chọn tối đa max_evidence (5) trong các hàng còn lại         [confidence]
  → sắp lại các hàng đã chọn theo rank gốc tăng dần
  → Parent-Context Resolver (gắn parent_id, parent_text trên tập đã chọn)           [context]
  → build_context_payload(max_items = max_evidence)                                  [context]
```

- Ngưỡng tin cậy chạy **trước** MMR và trên toàn bộ `rerank_output_k` hàng. Quyết định `low_confidence`/`empty` không đổi so với GĐ1, vì nó chỉ phụ thuộc điểm hạng 1 và hạng 1 vẫn là hạng 1 của Top-10.
- MMR chỉ chọn trong `decision.kept`. Nếu `len(kept) ≤ max_evidence` thì giữ nguyên `kept`, không tính MMR (ghi `mmr.applied = false`).
- Hàng đã chọn được **sắp lại theo `rank` gốc** trước khi dựng ngữ cảnh. Lý do: `reranking/context_builder.py` định nghĩa evidence `[i]` là hàng thứ i theo xếp hạng; giữ quy ước này để không đổi ý nghĩa `evidence_index` cho Prompt Builder, Gate và UI. Thứ tự chọn của MMR chỉ ghi trong trace.

### 3.2. Thuật toán MMR (`reranking/mmr.py`, mới)

Đầu vào: danh sách `rows` (đã sắp theo `reranker_score` giảm dần, đã qua ngưỡng), cấu hình `MMRConfig`. Đầu ra: `MMRSelection(selected: list[dict], order: list[str], scores: list[float], applied: bool)`.

```
rel(c)   = c["reranker_score"]                      # trong [0, 1], đã kiểm ở confidence.py
sim(a,b) = max(struct(a,b), lexical(a,b))
struct   = same_parent_weight  nếu a.parent_id == b.parent_id (cả hai khác rỗng)
           same_article_weight nếu a.article_id == b.article_id
           0 nếu khác
lexical  = Jaccard trên tập token của chunk_text
           (NFC, casefold, regex \w+, bỏ token chỉ gồm chữ số có ≤ 2 ký tự)
chọn S = [rows[0]]                                  # hạng 1 luôn được chọn
lặp khi |S| < max_evidence và còn ứng viên:
   c* = argmax_c  λ·rel(c) − (1−λ)·max_{s∈S} sim(c, s)
   hòa điểm → chọn c có rank nhỏ hơn
   S.append(c*)
```

- Không gọi model, không cần vector; chạy được trên artifact precomputed (artifact Test 30 và Dev có đủ `chunk_text`, `parent_id`, `article_id`, `reranker_score`, `rank`). Bằng chứng: `evaluation/results/precompute/test30_s12_001/reranked.json` có 50 hàng mỗi câu; `retrieval/results/dev_hybrid_reranker.json` có 10 hàng mỗi câu cho 270 câu Dev.
- `parent_id` của chunk lấy từ hàng (`row["parent_id"]`); hàng precomputed chưa qua resolver vẫn có `parent_id` từ corpus. Hàng thiếu `parent_id` hoặc `article_id` thì `struct = 0` cho cặp đó (không lỗi).
- Hàng thiếu `chunk_text` hoặc `reranker_score` là lỗi dữ liệu: `ValueError` nêu `chunk_id` (không im lặng bỏ qua).
- λ = 1 cho kết quả đúng bằng "lấy `max_evidence` hàng đầu" (kiểm bằng test, AC5).

### 3.3. Thay đổi code

| File | Thay đổi |
| --- | --- |
| `reranking/mmr.py` (mới) | `MMRConfig`, `select_evidence(rows, config, *, max_evidence) -> MMRSelection`, hàm `similarity(a, b, config)` công khai để test |
| `reranking/confidence.yaml` | Thêm mục `mmr` (mục 4); tăng `threshold_config_version` lên `conf_v2_<ngày chọn λ>` |
| `reranking/confidence.py` | `load_confidence_config` đọc mục `confidence` như cũ; thêm `load_mmr_config(path)` đọc mục `mmr`, từ chối khóa lạ, kiểm miền giá trị. `ConfidenceConfig.describe()` không đổi |
| `reranking/config.yaml` | Thêm `rerank_output_k: 10` và `max_evidence: 5`; giữ `rerank_top_k` làm bí danh đọc ngược trong `load_reranker_config` (nếu file lịch sử chỉ có `rerank_top_k` thì `rerank_output_k = max_evidence = rerank_top_k`). Cập nhật `docs/test_run_config_freeze.json` sau khi sao lưu bản v1 sang `docs/freezes/v1_28docs/` **và** sau khi chốt tập Test đã dùng của Đợt 0 đã merge (README mục 3 điểm 5), để CI `test/test_run_final_test.py` luôn xanh mà Test 30 vẫn không chạy lại được |
| `reranking/reranker.py` | `RerankerConfig` thêm `rerank_output_k`, `max_evidence` và `@property def rerank_top_k -> int: return self.max_evidence` (tương thích ngược); kiểm `1 ≤ max_evidence ≤ MAX_EVIDENCE_ITEMS`, `max_evidence ≤ rerank_output_k ≤ max_candidates`. `Reranker` trả `rerank_output_k` hàng |
| `reranking/pipeline.py` | `RetrievalPipeline.default_top_k` = `rerank_output_k` |
| `scripts/evaluate_topk_cutoff.py`, `scripts/precompute_dev30_retrieval.py`, `scripts/precompute_test30_retrieval.py`, `scripts/verify_qwen_live.py` | Đọc cấu hình qua `load_reranker_config()` thay vì truy cập trực tiếp khóa dict `config["reranker"]["rerank_top_k"]` |
| `orchestration/rag_pipeline.py` | `RAGPipeline.__init__` nhận `rerank_output_k`, `max_evidence`, `mmr: MMRConfig \| None` (bỏ kiểm `rerank_top_k ≤ 5`, thay bằng kiểm `max_evidence ≤ MAX_EVIDENCE_ITEMS`). `_rows` cắt `rerank_output_k`. Sau `apply_confidence_threshold` gọi `select_evidence` rồi mới resolver và `context_aggregator(max_items=max_evidence)`. `build_pipeline` **không** truyền `parent_resolver` vào `RetrievalPipeline` nữa, chỉ truyền vào `RAGPipeline` (resolver chạy sau MMR cho cả hai đường) |
| `orchestration/fakes.py` | `build_mock_pipeline` truyền giá trị mới; fixture mock có ít nhất 7 hàng để test được nhánh MMR |
| `orchestration/events.py`, `monitoring/structured_logger.py` | Thêm khóa an toàn: `rerank_output_k`, `max_evidence`, `mmr_applied`, `mmr_lambda`, `mmr_selected_count`, `mmr_replaced_count` |
| `scripts/run_rag_batch.py` | Manifest ghi `rerank_output_k`, `max_evidence`, `mmr` (bật/tắt, λ, trọng số) |
| `scripts/evaluate_mmr_dev.py` (mới) | Đo offline mục 6, chỉ đọc artifact Dev và Gold Dev; từ chối file Test |

### 3.4. Trace và log

- `retrieval_trace` giữ khóa `rerank_top_k` (= `max_evidence`, để công cụ cũ đọc được) và thêm `rerank_output_k`, `max_evidence`, cùng `mmr`:
  `{"applied": bool, "lambda": float, "similarity": "struct_jaccard_v1", "selected_chunk_ids": [...theo thứ tự chọn...], "replaced": [{"dropped_chunk_id", "dropped_rank", "added_chunk_id", "added_rank"}], "config_version": threshold_config_version}`.
- `retrieval_trace.candidates` liệt kê cả 10 hàng như hiện nay (FR2.11-AC1 giữ nguyên).
- Sự kiện mới cùng stage `confidence`: `events.emit("confidence", "evidence_selected", "ok", mmr_applied=…, mmr_selected_count=…, mmr_replaced_count=…, max_evidence=…)`. Không ghi nội dung chunk.

### 3.5. Interface và contract

- Không đổi `schemas/models.py`. `EvidenceItem.evidence_index ≤ 5` vẫn đúng vì `max_evidence ≤ 5`.
- Interface SRS 5.5 không đổi chữ ký công khai; `RAGPipeline` là chi tiết của orchestrator.
- `PrecomputedRerankedSource` (`orchestration/rag_pipeline.py`) kiểm `expected_settings` như cũ (`model`, `max_candidates`, `candidate_text`), và **không** ép so khớp khóa `reranker.rerank_output_k` (vì artifact lịch sử như `retrieval/results/dev_hybrid_reranker.json` 10 hàng và `evaluation/results/precompute/test30_s12_001/reranked.json` 50 hàng chỉ lưu metadata `rerank_top_k: 5`). Thay vào đó, kiểm tra số hàng thực tế: mỗi câu phải có `len(envelope["results"]) >= rerank_output_k` (trừ khi pool retrieval gốc có ít hơn `rerank_output_k` ứng viên); nếu thiếu (ví dụ artifact Top-5 cũ dùng cho cấu hình Top-10) thì báo `ValueError` nêu `query_id` và `rerank_output_k`.

## 4. Tham số

| Tham số | Giá trị mặc định | File cấu hình | Lý do chọn |
| --- | --- | --- | --- |
| `reranker.rerank_output_k` | 10 | `reranking/config.yaml` | Sơ đồ (Top-10), D-04 |
| `reranker.max_evidence` | 5 | `reranking/config.yaml` | D-04, giới hạn contract ≤ 5 |
| `mmr.enabled` | `true` sau khi đo đạt mục 6; `false` trong PR đầu tiên | `reranking/confidence.yaml` | Bật chỉ khi số đo Dev-45 không kém baseline |
| `mmr.lambda` | 0.7 (giá trị khởi đầu; chọn trong {1.0, 0.9, 0.8, 0.7, 0.6, 0.5} trên Dev-45) | `reranking/confidence.yaml` | Giá trị phổ biến trong tài liệu MMR, ưu tiên liên quan |
| `mmr.same_parent_weight` | 1.0 | `reranking/confidence.yaml` | Hai chunk cùng parent: parent_text đã chứa cả hai, chunk thứ hai gần như thừa |
| `mmr.same_article_weight` | 0.6 | `reranking/confidence.yaml` | Cùng Điều nhưng khác phần parent (Điều dài bị chia `_p1`, `_p2`) vẫn có thể bổ sung |
| `mmr.similarity` | `struct_jaccard_v1` | `reranking/confidence.yaml` | D-18; tên phiên bản để đổi độ đo sau mà không nhầm |
| `confidence.threshold_config_version` | `conf_v2_<YYYYMMDD>` | `reranking/confidence.yaml` | NFR4.3, FR3.7-AC1: đổi cấu hình thì đổi phiên bản |

Ngưỡng `min_top1_score = 0.5`, `min_evidence_score = 0.1` giữ nguyên (trên Corpus v1). Từ SRS 2.4.0 D-22, ngưỡng và λ chọn lại trên Dev v2: `conf_v3_20261204` (`min_top1_score = 0.3`, `reports/retrieval/confidence_threshold_dev_v2_calibration.md`) và λ = 0.8 đạt cả ba điều kiện của mục 6, gồm Run B (`reports/retrieval/mmr_dev_v2/README.md`, `reports/retrieval/mmr_dev_v2/run_b/README.md`). Cả hai là đề xuất trong `reranking/proposed/confidence_conf_v3_20261204.yaml`; `reranking/confidence.yaml` giữ `conf_v2_20261201` tới khi Gold Dev v2 ký duyệt và Corpus v3 được activate (review của TL trên PR #89). Khi `rerank_output_k` lên 10, `min_evidence_score` áp trên 10 hàng thay vì 5; báo cáo đo ghi số hàng bị loại trước MMR.

## 5. Tiêu chí chấp nhận

- **FR2.8-AC3** Given cấu hình mặc định mới, When pipeline live hoặc precomputed chạy, Then reranker trả đúng `rerank_output_k = 10` hàng (hoặc ít hơn nếu Top-50 có ít hơn 10 ứng viên hợp lệ), sắp theo `reranker_score` giảm dần, và `retrieval_trace.candidates` có 10 phần tử.
- **FR2.8-AC4** Given `max_evidence = 6` hoặc `max_evidence > rerank_output_k` hoặc `rerank_output_k > max_candidates`, When nạp cấu hình, Then `ValueError` nêu tên tham số; Given file cấu hình lịch sử chỉ có `rerank_top_k = 5`, Then `rerank_output_k = 5`, `max_evidence = 5` và kết quả trùng từng hàng với code trước thay đổi (test hồi quy trên fixture).
- **FR3.2-AC1** Given 10 hàng qua ngưỡng, `max_evidence = 5`, MMR bật, When chọn, Then ngữ cảnh có tối đa 5 evidence, evidence `[1]` là hàng hạng 1, và các evidence được đánh số theo `rank` gốc tăng dần.
- **FR3.2-AC2** Given fixture: hạng 1 điểm 0.95; hạng 2 điểm 0.85, cùng `parent_id` với hạng 1; hạng 6 điểm 0.80, khác văn bản, Jaccard với hạng 1 ≤ 0.2; `λ = 0.7`, `same_parent_weight = 1.0`. When chọn phần tử thứ hai, Then hạng 6 được chọn trước hạng 2 (điểm MMR của hạng 6 ≥ 0.7·0.80 − 0.3·0.2 = 0.50; của hạng 2 = 0.7·0.85 − 0.3·1.0 = 0.295). Nếu hạng 2 không nằm trong 5 hàng chọn cuối cùng, `retrieval_trace.mmr.replaced` ghi cặp (hạng 2 bị bỏ, hàng được thêm có rank > 5).
- **FR3.2-AC3** Given chỉ 4 hàng qua ngưỡng, Then giữ cả 4, `mmr.applied = false`, không tính độ tương đồng.
- **FR3.2-AC4** Given confidence trả `low_confidence` hoặc `empty`, Then MMR không chạy, kết quả từ chối giống hệt GĐ1 (`llm_calls = 0`, `error_code` như FR3.3), trace không có `mmr.selected_chunk_ids`.
- **FR3.2-AC5** Given `λ = 1.0` (hoặc `mmr.enabled = false`), Then 5 evidence được chọn đúng bằng 5 hàng đầu đã qua ngưỡng, và `ContextPayload` trùng từng byte với cấu hình Top-5 cũ trên cùng fixture.
- **FR3.2-AC6** Given cùng đầu vào chạy hai lần, Then cùng tập chọn và cùng thứ tự (tất định; hòa điểm theo rank).
- **FR3.2-AC7** Given đường live, When pipeline chạy, Then Parent-Context Resolver chạy đúng một lần, sau MMR, trên tập đã chọn (kiểm bằng resolver giả đếm lời gọi và nhận đúng `chunk_id` đã chọn); `parent_text` chỉ gắn cho hàng đã chọn.
- **FR3.2-AC8** Given hàng thiếu `chunk_text` hoặc `reranker_score`, Then `ValueError` nêu `chunk_id`, không bỏ qua im lặng. Given hàng thiếu `chunk_id`, `chunk_id` rỗng hoặc không phải chuỗi, hoặc hai hàng trùng `chunk_id`, Then `ValueError` (nêu vị trí ứng viên hoặc `chunk_id` trùng), kể cả khi MMR tắt.
- **FR3.2-AC9** Given artifact precomputed chỉ có 5 hàng mỗi câu mà cấu hình cần 10, When nạp, Then lỗi nêu `query_id` và `rerank_output_k`, lượt chạy dừng (bổ sung FR2.10-AC1).
- **FR3.2-AC10** Manifest của `scripts/run_rag_batch.py` và `retrieval_trace` ghi `rerank_output_k`, `max_evidence`, `mmr.enabled`, `mmr.lambda`, `mmr.similarity`, `threshold_config_version`.
- **FR3.2-AC11** Given HEAD có cấu hình Top-10/MMR và `docs/test_run_config_freeze.json` đã cập nhật theo cấu hình đó, When gọi `verify_test_run` cho `scripts/run_final_test.py`, hoặc `scripts/run_rag_batch.py --allow-test-split` trên `data/benchmark/queries_test.json` (Test 30), Then cả hai từ chối trước câu đầu tiên với thông báo nêu `test30_v1` và D-12; `check_test_freeze_hashes` trên cùng HEAD vẫn thành công.
- **FR3.2-AC12** Given `docs/freezes/consumed_test_sets.json` có `test30_v1`, When `scripts/run_rag_batch.py --allow-test-split` nhận (a) đủ 30 ID Test 30 theo thứ tự khác, (b) 29 ID trong số đó, (c) 1 ID Test 30 trộn với ID Test mới chưa dùng, Then cả ba bị từ chối trước câu đầu tiên với thông báo nêu `test30_v1`, D-12 và ID trùng; Given tập chỉ gồm ID Test mới không giao với `test_ids` của mọi tập đã dùng, Then không bị chốt này chặn.
- **FR3.2-AC13** Given một file câu hỏi đặt tên kiểu Dev chứa ID thuộc `test30_v1` nhưng mang nhãn `split = "dev"` hoặc không có `split`, When chạy `scripts/run_rag_batch.py` (có hoặc không `--allow-test-split`), `scripts/run_retrieval.py`, `retrieval/run_dev_retrieval.py`, Run A của `evaluation/zero_shot.py` hoặc pha retrieve/rerank của `scripts/precompute_test30_retrieval.py`, Then mỗi lệnh từ chối trước câu đầu tiên với thông báo nêu D-12, không gọi retrieval hay Model Gateway; `scripts/run_final_test_metrics.py` khi chấm lại kết quả đã commit (không có `--fresh-run`) không bị chốt này chặn.

## 6. Cách đo

| Chỉ số | Tập dữ liệu | Cách tính | Ngưỡng đạt để bật `mmr.enabled = true` |
| --- | --- | --- | --- |
| Evidence Recall@5 (Khoản Gold có trong 5 evidence) | Dev-45, artifact `retrieval/results/dev_hybrid_reranker.json` (Top-10) | `evaluation/metrics.py::strict_match_recall_at_k` và `parent_match_recall_at_k` với `k = 5` (cùng định nghĩa BO-01, Gold từ `metrics.load_gold`), áp lên danh sách `chunk_id` evidence sau ngưỡng + MMR (đã sắp theo rank) | ≥ baseline λ = 1.0 (không giảm) |
| Số parent khác nhau trong 5 evidence (trung bình) | Dev-45 | đếm `parent_id` khác nhau | > baseline |
| Số câu thay đổi evidence | Dev-45 | số câu có `mmr.replaced` không rỗng | ghi lại, không có ngưỡng |
| Citation Recall của câu trả lời (Run B) | Dev-45, chạy live hoặc precomputed + Qwen | `evaluation/metrics.py` (BO-03) | không giảm quá 0,02 so với λ = 1.0; ghi rõ là số đo Dev |

- Chọn λ: giá trị lớn nhất trong lưới cho Evidence Recall@5 cao nhất; hòa thì chọn λ lớn hơn (thay đổi ít hơn). Nếu không λ < 1 nào đạt cột "Ngưỡng đạt", giữ `mmr.enabled = false`, ghi báo cáo, khối vẫn coi là xong (FR3.2 là "nên").
- Báo cáo: `reports/sprint14/mmr_dev_selection.md` + `reports/sprint14/mmr_dev_selection.json` (lưới λ, số đo, SHA-256 danh sách 45 ID, SHA-256 artifact, commit).
- Không đọc `data/benchmark/queries_test.json` hay artifact Test (script từ chối đường dẫn có `test`).

## 7. Ảnh hưởng tới phần đã có

- KPI có thể bị ảnh hưởng: BO-01 (Recall@5 evidence), BO-03 (Citation Precision/Recall). Số đo Test 30 hiện hành gắn với cấu hình Top-5 và không đổi; kết luận mới chờ Test v2.
- Yêu cầu GĐ1–GĐ2 cần chạy lại kiểm tra: FR2.8, FR2.10 (precomputed), FR2.11 (trace), FR3.1, FR3.3, FR4.1 (parent sau MMR), FR4.2 (đánh số evidence), FR5.2 (Gate với chỉ số evidence ≤ 5), NFR4.3 (hash cấu hình). Toàn bộ `test/orchestration/`, `test/test_reranker.py`, `test/test_confidence.py`, `test/test_pipeline_context.py` phải xanh.
- Bản freeze cũ của Test 30 (28 văn bản) được sao lưu chỉ đọc tại `docs/freezes/v1_28docs/` ở Đợt 0; khi đổi `reranking/config.yaml`, cập nhật `docs/test_run_config_freeze.json` trong commit cấu hình để `test/test_run_final_test.py::test_committed_freeze_manifests_match_current_test_inputs` (sau Đợt 0 gọi `check_test_freeze_hashes`) luôn xanh (và sẽ cập nhật lại cùng `corpus`/`retrieval_config` khi lên Corpus v3 / Test v2). Việc cập nhật freeze **không** mở lại Test 30: `docs/freezes/consumed_test_sets.json` làm `verify_test_run` và `run_rag_batch.py --allow-test-split` từ chối tập câu hỏi Test 30 trên mọi cấu hình (D-12, README mục 3 điểm 5). PR của khối này không được merge trước PR Đợt 0 có chốt đó. Artifact precompute Test 30 (`test30_s12_001`, 50 hàng) vẫn dùng lại được trước khi chuyển Corpus v3 nhờ kiểm tra theo số hàng thực tế thay vì khóa `rerank_output_k`.
- Cần xóa cache hoặc đánh chỉ mục lại: không đánh chỉ mục lại; cache (spec FR2.9) có khóa chứa `threshold_config_version` và hash `reranking/config.yaml` nên tự miss.

## 8. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| MMR đẩy chunk Gold hạng 2–5 ra ngoài và giảm Recall | Bật chỉ khi Dev-45 không giảm (mục 6); λ = 1.0 cho hành vi cũ |
| Jaccard trên âm tiết tiếng Việt cho độ tương đồng cao giả giữa các Khoản cùng mẫu câu ("Trường hợp…", "quy định tại…") | Dùng `max(struct, lexical)` và đo; nếu cần, thêm danh sách từ dừng ở phiên bản `struct_jaccard_v2` (đổi tên độ đo, tăng phiên bản cấu hình) |
| Chuyển resolver ra sau MMR làm đổi `parent_text` ở đường live | AC7 + test hồi quy so `ContextPayload` live giả và precomputed giả cho cùng đầu vào |
| Artifact Top-5 cũ bị dùng nhầm | AC9 |
| `min_evidence_score` trên 10 hàng giữ nhiều hàng rác hơn | Ngưỡng chỉ bỏ đuôi; MMR chọn 5; báo cáo đếm số hàng bị loại |

## 9. Quyết định cần chốt

| Câu hỏi | Phương án đề xuất | Kết quả |
| --- | --- | --- |
| D-18: độ tương đồng | `struct_jaccard_v1` (không cần model) | **Đã chốt** |
| Thứ tự evidence trong prompt | Theo rank gốc (giữ quy ước evidence `[i]`) | **Đã chốt** |
| Bật MMR mặc định | Chỉ khi đạt mục 6 | **Đã chốt** |
| Tên khóa & freeze | `rerank_output_k`, `max_evidence` trong `reranking/config.yaml`; giữ property `rerank_top_k`; lưu freeze v1 sang `docs/freezes/v1_28docs/`, chốt Test 30 trong `docs/freezes/consumed_test_sets.json`, rồi mới cập nhật `docs/test_run_config_freeze.json` | **Đã chốt** |

## 10. Bằng chứng khi xong

> Điền khi khối hoàn thành: file test (`test/test_mmr.py`, `test/orchestration/test_mmr_pipeline.py`), báo cáo `reports/sprint14/mmr_dev_selection.md`, commit, dòng ma trận FR3.2/FR2.8.
