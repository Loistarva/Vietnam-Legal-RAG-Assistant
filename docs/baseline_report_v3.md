# Báo cáo baseline Retrieval và Zero-shot — Corpus v3 & Benchmark v2

**Ngày báo cáo:** 2026-12-08  
**Phạm vi:** So sánh `BM25-only`, `Dense-only`, `Hybrid RRF`, `Hybrid + Cross-Encoder Reranker` và `Hybrid + Reranker + Confidence/MMR` trên 300 câu Dev v2 Positive (Corpus v3 `corpus_20261207_0490d2d4744a`); giữ nguyên số đo official trên Test v2 theo D-12; chạy mới `Zero-shot` (`qwen2.5:7b`, Prompt A) trên 30 câu phân tầng Dev v2 có đối chiếu ghép cặp với Controlled RAG (Run B).  
**Lưu ý:** Báo cáo trước đó ([`docs/baseline_report.md`](baseline_report.md), ngày 2026-11-08) chạy trên Corpus v1 (28 văn bản, 2.322 chunk) và bộ Dev 75 / Test 30 cũ chấm ở cấp chunk nên **không so sánh trực tiếp điểm tuyệt đối** với báo cáo này. Retrieval và Zero-shot là hai loại đánh giá khác nhau; các metric của chúng không so sánh trực tiếp được.

---

## 1. Tóm tắt kết quả Retrieval trên Dev v2

Các metric dưới đây là trung bình macro trên **300 câu Dev v2 Positive** (`data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl`, Gold đã duyệt, phạm vi G1–G3). Mỗi nhánh retrieval truy xuất Top-50 với bộ lọc hiệu lực `as_of_date` của từng câu; Cross-Encoder rerank Top-50 từ Hybrid xuống Top-10; Confidence Filter (`conf_v3_20261204`) + MMR (`λ = 0.8`) chọn tối đa 5 bằng chứng đưa vào prompt.

| Phương pháp | Cit-R@5 | Doc-R@5 | Cit-Hit@5 | Cit-MRR@5 | Cit-nDCG@5 | Cit-R@10 | Doc-R@10 | Cit-MRR@10 | Doc-MRR@10 | Cit-nDCG@10 | Cit-P@10 | Cit-R@50 | Doc-R@50 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BM25-only | 0.6758 | 0.7944 | 0.8100 | 0.6911 | 0.6288 | 0.7353 | 0.8428 | 0.6978 | 0.8081 | 0.6510 | 0.2293 | 0.8464 | 0.9367 |
| Dense-only (`bge-m3`) | 0.7978 | 0.8850 | 0.9300 | 0.8262 | 0.7609 | 0.8472 | 0.9250 | 0.8322 | 0.8967 | 0.7814 | 0.2813 | 0.9519 | 0.9867 |
| Hybrid (BM25 + Dense, RRF) | 0.7322 | 0.8344 | 0.8833 | 0.7751 | 0.7012 | 0.8067 | 0.9056 | 0.7824 | 0.8758 | 0.7284 | 0.2690 | **0.9586** | **0.9883** |
| **Hybrid + Reranker** | 0.8436 | 0.9022 | **0.9600** | **0.8574** | 0.8049 | **0.8908** | **0.9389** | **0.8615** | **0.9258** | **0.8240** | **0.2910** | — | — |
| **Hybrid + Reranker + Conf/MMR** | **0.8511** | **0.9139** | 0.9567 | 0.8516 | **0.8060** | — | — | — | — | — | — | — | — |

> Lưu ý: Ở tầng `Hybrid + Reranker + Conf/MMR`, Confidence Filter (`min_top1_score = 0.3`) cho qua **297/300 câu (99.00%)** và từ chối 3 câu (tính 0 trong trung bình 300 câu); chỉ chọn tối đa 5 bằng chứng nên không có cột `@10`. Các số `Hybrid` và `Hybrid + Reranker` khớp chính xác đến 4 chữ số thập phân với báo cáo hồi quy [`reports/corpus_releases/corpus_20261207_0490d2d4744a_dev_v2/report.md`](../reports/corpus_releases/corpus_20261207_0490d2d4744a_dev_v2/report.md).

### Khoảng tin cậy 95% (Bootstrap theo câu, 10.000 lần, seed 42)

| Phương pháp | Cit-R@5 | Doc-R@5 | Cit-R@10 | Doc-R@10 | Cit-MRR@10 | Cit-nDCG@10 | Cit-P@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BM25-only | [0.631, 0.719] | [0.756, 0.831] | [0.694, 0.775] | [0.809, 0.876] | [0.652, 0.743] | [0.610, 0.691] | [0.205, 0.255] |
| Dense-only | [0.763, 0.833] | [0.857, 0.912] | [0.818, 0.875] | [0.902, 0.947] | [0.797, 0.867] | [0.749, 0.812] | [0.257, 0.307] |
| Hybrid (RRF) | [0.692, 0.771] | [0.801, 0.866] | [0.772, 0.841] | [0.881, 0.929] | [0.742, 0.822] | [0.693, 0.763] | [0.244, 0.296] |
| Hybrid + Reranker | [0.812, 0.874] | [0.877, 0.927] | [0.866, 0.915] | [0.919, 0.957] | [0.829, 0.892] | [0.797, 0.851] | [0.267, 0.316] |
| Hybrid + Reranker + Conf/MMR | [0.820, 0.882] | [0.889, 0.937] | — | — | — | — | — |

### So sánh ghép cặp trên cùng 300 câu hỏi (Paired bootstrap, 10.000 lần, seed 42)

| Cặp so sánh (B − A) | Metric | Hiệu trung bình | CI95 | Hơn / Kém / Hòa |
| --- | --- | ---: | ---: | ---: |
| Dense − BM25 | Cit-R@5 | +0.1219 | [+0.0797, +0.1656] | 68 / 20 / 212 |
| Dense − BM25 | Cit-R@10 | +0.1119 | [+0.0742, +0.1517] | 60 / 15 / 225 |
| Dense − BM25 | Cit-MRR@10 | +0.1344 | [+0.0878, +0.1828] | 89 / 38 / 173 |
| Dense − BM25 | Cit-nDCG@10 | +0.1304 | [+0.0916, +0.1714] | 109 / 45 / 146 |
| Hybrid − BM25 | Cit-R@5 | +0.0564 | [+0.0275, +0.0867] | 35 / 10 / 255 |
| Hybrid − BM25 | Cit-R@10 | +0.0714 | [+0.0425, +0.1019] | 35 / 8 / 257 |
| Hybrid − Dense | Cit-R@5 | −0.0656 | [−0.1000, −0.0333] | 12 / 36 / 252 |
| Hybrid − Dense | Cit-R@10 | −0.0406 | [−0.0689, −0.0133] | 14 / 33 / 253 |
| Hybrid − Dense | Cit-R@50 | +0.0067 | [−0.0039, +0.0178] | 9 / 6 / 285 |
| Hybrid + Reranker − Hybrid | Cit-R@5 | +0.1114 | [+0.0739, +0.1495] | 57 / 11 / 232 |
| Hybrid + Reranker − Hybrid | Cit-R@10 | +0.0842 | [+0.0567, +0.1133] | 45 / 5 / 250 |
| Hybrid + Reranker − Hybrid | Cit-MRR@10 | +0.0791 | [+0.0399, +0.1177] | 69 / 30 / 201 |
| Hybrid + Reranker − Hybrid | Cit-nDCG@10 | +0.0955 | [+0.0650, +0.1264] | 99 / 35 / 166 |
| Hybrid + Reranker − Dense | Cit-R@5 | +0.0458 | [+0.0172, +0.0750] | 34 / 14 / 252 |
| Hybrid + Reranker − Dense | Cit-R@10 | +0.0436 | [+0.0203, +0.0678] | 31 / 11 / 258 |
| Hybrid + Reranker − Dense | Cit-MRR@10 | +0.0293 | [−0.0048, +0.0632] | 54 / 35 / 211 |
| Hybrid + Reranker − Dense | Cit-nDCG@10 | +0.0426 | [+0.0177, +0.0670] | 80 / 39 / 181 |
| Hybrid + Reranker − BM25 | Cit-R@5 | +0.1678 | [+0.1244, +0.2117] | 78 / 12 / 210 |
| Hybrid + Reranker + MMR − Hybrid + Reranker | Cit-R@5 | +0.0075 | [−0.0136, +0.0278] | 13 / 6 / 281 |
| Hybrid + Reranker + MMR − Hybrid + Reranker | Doc-R@5 | +0.0117 | [−0.0067, +0.0300] | 10 / 3 / 287 |

**Nhận xét chính trên Dev v2:**
- **Dense-only (`BAAI/bge-m3`) vượt BM25-only rất rõ** ở mọi chỉ số (Cit-R@5 tăng `+0.1219`, Cit-MRR@10 tăng `+0.1344`, toàn bộ CI95 cách xa 0). Nguyên nhân là bộ câu hỏi Dev v2 chủ yếu diễn đạt theo tình huống đời sống (ít trùng nguyên từ khóa điều luật) trên kho 592 văn bản có nhiều cụm từ hành chính lặp lại.
- **Hybrid RRF thô (trọng số 1:1, chưa rerank) thua Dense-only ở Top-5/Top-10** (`Cit-R@5` giảm `−0.0656`, CI95 `[−0.1000, −0.0333]`) vì nhánh BM25 yếu hơn kéo một số đoạn khớp từ khóa nông lên thứ hạng đầu. Tuy nhiên ở **độ sâu ứng viên Top-50**, Hybrid đạt Recall cao nhất (`Cit-R@50 = 0.9586`, `Doc-R@50 = 0.9883`), bổ sung thêm ứng viên khớp từ khóa chính xác mà Dense bỏ sót (9 câu hơn / 6 câu kém so với Dense ở `@50`).
- **Cross-Encoder Reranker (`BAAI/bge-reranker-v2-m3`) mang lại bước nhảy lớn nhất**: tăng `Cit-R@5` thêm `+0.1114` so với Hybrid (`0.7322 → 0.8436`) và vượt **Dense-only có ý nghĩa thống kê** ở `Cit-R@5` (`+0.0458`), `Cit-R@10` (`+0.0436`), `Cit-nDCG@5` (`+0.0440`) và `Cit-nDCG@10` (`+0.0426`).
- **MMR (`λ = 0.8`)** nâng nhẹ `Cit-R@5` (`0.8436 → 0.8511`) và `Doc-R@5` (`0.9022 → 0.9139`) nhờ giảm trùng lặp đoạn cùng Điều/cha trong Top-5, đặc biệt hữu ích ở nhóm câu tổng hợp nhiều văn bản (`multi_doc_synthesis`: `0.5985 → 0.6354`), dù chênh lệch tổng thể chưa vượt khoảng tin cậy 0.

### Phân tích theo nhóm lĩnh vực và loại suy luận (Cit-Recall@5 trên 300 câu Dev v2)

| Phân nhóm | Số câu | BM25 | Dense | Hybrid (RRF) | Hybrid + Reranker | + Conf/MMR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `G1_hngd_hotich` | 129 | 0.6021 | 0.7481 | 0.6680 | 0.7997 | **0.8152** |
| `G2_hanh_chinh_tu_phap` | 90 | 0.7889 | 0.8926 | 0.8204 | **0.9315** | 0.9278 |
| `G3_dan_su_lien_quan` | 81 | 0.6677 | 0.7716 | 0.7366 | 0.8158 | **0.8230** |
| `single_doc_lookup` | 102 | 0.7549 | 0.9216 | 0.8137 | **0.9706** | 0.9608 |
| `procedural_exception_precedent` | 50 | 0.7000 | 0.8667 | 0.8300 | 0.9267 | **0.9467** |
| `temporal_as_of` | 60 | 0.8125 | 0.8667 | 0.8167 | **0.9181** | 0.9014 |
| `multi_doc_synthesis` | 88 | 0.4773 | 0.5682 | 0.5246 | 0.5985 | **0.6354** |

### Độ trễ truy hồi trên Dev v2 (máy local RTX 3050 Ti 4 GB, Qdrant exact cosine matrix)

| Giai đoạn | p50 (ms) | p95 (ms) | Trung bình (ms) |
| --- | ---: | ---: | ---: |
| BM25 (Elasticsearch `bm25-0490d2d4744a`) | 37.10 | 69.61 | 39.48 |
| Dense (`BAAI/bge-m3`, exact cosine) | 70.39 | 110.82 | 66.11 |
| Hybrid RRF (chạy song song BM25 + Dense) | 77.14 | 116.84 | 72.42 |
| Cross-Encoder Reranker (Top-50 → Top-10) | 719.55 | 892.95 | 721.46 |

---

## 2. Kết quả Retrieval trên Test v2 (Lượt official khóa theo D-12)

Tập **Test v2** (150 Positive + 60 Negative, `data/benchmark/test_v2/`) đã được tiêu thụ ở lượt chạy official duy nhất ngày 06/12/2026 (`run_20261206T160204Z`, trên Corpus v3 `corpus_20261204_4ae872b21b54`, cấu hình khóa `docs/freezes/test_v2/test_v2_freeze.json`) và ghi vào [`docs/freezes/consumed_test_sets.json`](freezes/consumed_test_sets.json). Theo quyết định **D-12**, **không chạy lại Test v2** cho `BM25-only`, `Dense-only`, `Hybrid-only` hay `Zero-shot`.

Bảng dưới tổng hợp kết quả truy hồi BO-01 chấm lại từ log ứng viên đã lưu của lượt official ([`reports/benchmark_v2/test_v2_official/retrieval_from_log.json`](../reports/benchmark_v2/test_v2_official/retrieval_from_log.json), cùng hàm khớp cấp Điều như bảng Dev v2 ở mục 1; bootstrap 10.000 lần, seed `20261207`):

| Giai đoạn | Mẫu chấm | Cit-R@5 (CI95) | Cit-MRR@5 (CI95) | Cit-Hit@5 | Doc-R@5 |
| --- | --- | ---: | ---: | ---: | ---: |
| Hybrid + Reranker | 150 câu (6 câu không tới retrieval tính 0) | 0.7778 [0.723, 0.831] | 0.7547 [0.696, 0.809] | 0.9067 | 0.8367 |
| Hybrid + Reranker | 144 câu có retrieval | 0.8102 [0.762, 0.859] | 0.7861 [0.732, 0.838] | 0.9444 | 0.8715 |
| Hybrid + Reranker + Conf/MMR | 150 câu | 0.7833 [0.730, 0.834] | 0.7576 [0.699, 0.812] | 0.9133 | 0.8433 |
| Hybrid + Reranker + Conf/MMR | 144 câu có retrieval | 0.8160 [0.767, 0.863] | 0.7891 [0.737, 0.841] | 0.9514 | 0.8785 |

- 6/150 câu không tới retrieval gồm 5 câu bị Router v6 chặn nhầm (`V2_TEST_POS_048`, `054`, `099`, `114`, `133`) và 1 lỗi Qdrant timeout ở câu đầu tiên (`V2_TEST_POS_001`).
- Trên 144 câu vào được retrieval, chênh lệch tổng quát hóa giữa Dev v2 và Test v2 là `0.8436 → 0.8102` (sau rerank) và `0.8511 → 0.8160` (sau Confidence + MMR) ở `Cit-R@5`.
- Kết quả end-to-end của lượt Test v2 official (tham khảo ngữ cảnh, chi tiết tại [`reports/benchmark_v2/test_v2_official/README.md`](../reports/benchmark_v2/test_v2_official/README.md)): SUCCESS `136/150` (`90.7%`, toàn bộ qua Grounding Gate), Citation Recall `0.631 [0.566, 0.694]`, Citation Precision `0.641 [0.575, 0.704]`, BO-04 Negative `35/60` (`58.3%`, riêng ngoài phạm vi `19/20 = 95.0%`).

---

## 3. Temporal checks (Kiểm tra hiệu lực thời gian)

Số chunk trả về vi phạm điều kiện hiệu lực tại `as_of_date` của từng câu hỏi (`retrieval.temporal.is_effective_at`, so với `effective_from` và `effective_to` trong Corpus v3 `corpus_20261207_0490d2d4744a`):

| Phương pháp | Dev v2 Positive: vi phạm / đã kiểm tra | Temporal Violation Rate | Thiếu metadata ngày |
| --- | ---: | ---: | ---: |
| BM25-only (Top-10) | 0 / 3,000 | 0.0000 | 0 |
| Dense-only (Top-10) | 0 / 3,000 | 0.0000 | 0 |
| Hybrid RRF (Top-10) | 0 / 3,000 | 0.0000 | 0 |
| Hybrid + Reranker (Top-10) | 0 / 3,000 | 0.0000 | 0 |
| Hybrid + Reranker + Conf/MMR (Top-5) | 0 / 1,472 | 0.0000 | 0 |

- Trên toàn bộ 360 câu hồi quy Dev v2 (300 Positive + 60 Negative, lấy Top-50), tỷ lệ hợp lệ thời gian (TVR) cũng đạt **100.00% (`18,000 / 18,000` chunk)** ([`reports/corpus_releases/corpus_20261207_0490d2d4744a_dev_v2/summary.json`](../reports/corpus_releases/corpus_20261207_0490d2d4744a_dev_v2/summary.json)).
- Bản Corpus v3 đang hoạt động (`0490d2d4744a`) đã vá hiệu lực 43 child chunks của Nghị quyết `02/2000/NQ-HĐTP` (`effective_to = 2015-01-01`), giữ nguyên số đo retrieval trên Dev v2. Các giới hạn metadata còn lại của Corpus v3 được ghi nhận trong [`reports/corpus_releases/corpus_20261207_0490d2d4744a_known_issues.md`](../reports/corpus_releases/corpus_20261207_0490d2d4744a_known_issues.md).

---

## 4. Kết quả Zero-shot generation trên Dev v2 (30 câu phân tầng)

Zero-shot chạy **`qwen2.5:7b`** (Prompt A `v1.2_zero_shot`, `temperature = 0.0`, `num_predict = 1024`, `context_used = false`, có truyền `as_of_date` của từng câu hỏi như Run B) trên **30 câu phân tầng** lấy bằng `seed = 42` từ tập 103 câu Dev v2 Positive có Gold đã xác nhận đến cấp Khoản (`reports/retrieval/mmr_dev_v2/run_b/ids_scored.txt`). Phân bố mẫu bao phủ đủ 3 nhóm lĩnh vực (`G1`: 9, `G2`: 13, `G3`: 8) và đủ 4 loại suy luận (`single_doc_lookup`: 13, `multi_doc_synthesis`: 8, `procedural_exception_precedent`: 6, `temporal_as_of`: 3).

### Metric tự động trên 30 câu Dev v2

| Chỉ số | Giá trị | CI95 (Bootstrap 10.000 lần) |
| --- | ---: | ---: |
| Số câu hoàn tất / lỗi | 30 / 0 | — |
| Exact Match | 0.0000 | — |
| Token F1 (so với `reference_answer`) | 0.3761 | [0.3380, 0.4133] |
| Citation Precision (cấp Khoản, `citation_match_scores`) | 0.0000 | [0.0000, 0.0000] |
| Citation Recall (cấp Khoản, `citation_match_scores`) | 0.0000 | [0.0000, 0.0000] |
| Số trích dẫn sinh / đúng theo Gold | 23 / 0 | — |
| Article Recall (đúng văn bản + đúng Điều) | 0.0000 | [0.0000, 0.0000] |
| Article-Number Mention Recall (nới lỏng, chỉ xét số Điều) | 0.0333 | [0.0000, 0.1000] |
| Phản hồi có ký tự CJK (không phải tiếng Việt) | 0 / 30 | — |
| Phản hồi bị cắt (`truncated`) | 0 / 30 | — |
| Độ trễ `latency_ms` p50 / p95 / trung bình | 22.90 s / 31.98 s / 21.16 s | — |
| Token trung bình input / output | 641.2 / 182.8 | — |

### So sánh ghép cặp Zero-shot với Controlled RAG (Run B) trên đúng 30 câu Dev v2

Vì cả 30 câu đều thuộc tập `ids_scored.txt`, có thể đối chiếu trực tiếp với lượt Run B (`qwen2.5:7b`, Prompt B, MMR `λ = 0.8`, precomputed Top-10 từ Corpus v3, lưu tại [`reports/retrieval/mmr_dev_v2/run_b/l08_scored/results.jsonl`](../reports/retrieval/mmr_dev_v2/run_b/l08_scored/results.jsonl)):

| Hệ thống (cùng model `qwen2.5:7b`, cùng 30 câu Dev v2) | Grounding Gate PASS | Citation Recall (Khoản) | Citation Precision (Khoản) | Article Recall |
| --- | ---: | ---: | ---: | ---: |
| Zero-shot (Prompt A, không context) | N/A | 0.0000 | 0.0000 | 0.0000 |
| **Controlled RAG (Run B, MMR λ=0.8)** | **30 / 30 (100%)** | **0.7111** | **0.6833** | **0.7500** |

### Breakdown Zero-shot theo nhóm lĩnh vực và loại suy luận

| Phân nhóm | Số câu | Token F1 | Citation Recall | Citation Precision | Article Recall | Art-Number Recall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `G1_hngd_hotich` | 9 | 0.4141 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `G2_hanh_chinh_tu_phap` | 13 | 0.3326 | 0.0000 | 0.0000 | 0.0000 | 0.0769 |
| `G3_dan_su_lien_quan` | 8 | 0.4040 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `single_doc_lookup` | 13 | 0.3830 | 0.0000 | 0.0000 | 0.0000 | 0.0769 |
| `procedural_exception_precedent` | 6 | 0.4153 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `multi_doc_synthesis` | 8 | 0.3659 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `temporal_as_of` | 3 | 0.2950 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |

### Các lỗi pháp lý điển hình khi chạy Zero-shot không có context

Kiểm tra trực tiếp các câu trả lời đã lưu trong [`reports/baseline_v3/dev_v2_20261208/zero_shot_dev_v2_30.jsonl`](../reports/baseline_v3/dev_v2_20261208/zero_shot_dev_v2_30.jsonl) cho thấy Token F1 (~0.38) chủ yếu do trùng thuật ngữ pháp lý chung, trong khi độ chính xác căn cứ pháp lý rất thấp:

- **Bịa cơ quan quản lý (`V2_DEV_POS_019`, G2):** Câu hỏi hỏi các cổng đăng mẫu giấy tờ quốc tịch (Gold: Cổng DVC quốc gia, Cổng Pháp luật Quốc gia, Trang TTĐT Bộ Tư pháp — khoản 1 Điều 7 Thông tư 12/2025/TT-BTP). Zero-shot trả lời mẫu giấy tờ quốc tịch đăng trên *"trang web của Bộ Công an"*.
- **Vi phạm hiệu lực thời gian nghiêm trọng và dẫn sai Điều (`V2_DEV_POS_035`, G3, `as_of_date = 2004-11-12`):** Sự kiện năm 2004 thuộc phạm vi khoản 2 Điều 420 Bộ luật Dân sự 1995 (`44lctn`). Zero-shot vẫn dẫn *"Điều 511 Bộ luật Dân sự 2015 (có hiệu lực từ 01/07/2020)"* — vừa sai thời hiệu văn bản, vừa sai ngày hiệu lực BLDS 2015 (01/01/2017), vừa sai số Điều.
- **Bịa số Điều và số hiệu văn bản (`V2_DEV_POS_060`, `182`, `189`):** `V2_DEV_POS_060` (vô hiệu thỏa thuận tài sản vợ chồng, Gold Điều 29 Luật HNGĐ 2014 + Điều 6 TTLT 01/2016) bị Zero-shot dẫn thành *"Điều 107 Bộ Luật Hôn nhân và Gia đình năm 2014"* (Điều 107 thực tế quy định về nghĩa vụ cấp dưỡng); `V2_DEV_POS_182` bịa *"Luật Công chứng số 42/2020/QH14"*; `V2_DEV_POS_189` bịa *"Điều 108 Bộ luật Dân sự năm 2015 (sửa đổi, bổ sung năm 2022)"*.
- **Ngay cả 1/30 câu trùng số Điều vẫn sai văn bản và sai kết luận (`V2_DEV_POS_165`, G2):** Gold là điểm a khoản 1 Điều 10 Nghị định 191/2025/NĐ-CP (cấm dùng giấy tờ tẩy xóa làm sai nội dung). Zero-shot dẫn *"Điều 10 Luật Quốc tịch Việt Nam năm 2020"* (văn bản không tồn tại) và trả lời *"có thể được xem xét trong trường hợp cụ thể"*.

> **Trạng thái chấm tay rubric:** 30 câu Zero-shot Dev v2 này chưa có điểm chấm tay (Answer Relevance / Faithfulness 1–5). Phiếu chấm đã được xuất sẵn kèm `prediction_sha256` tại [`reports/baseline_v3/dev_v2_20261208/zero_shot_dev_v2_30_rubric_template.csv`](../reports/baseline_v3/dev_v2_20261208/zero_shot_dev_v2_30_rubric_template.csv) để reviewer chấm bổ sung nếu cần.

---

## 5. Dữ liệu và cấu hình

- **Corpus v3:** `data/chunking_output_v3/release_20261207/chunks_v3.jsonl` (592 văn bản thuộc nhóm G1–G3 theo D-21, 23.453 parent, 46.915 child chunks; SHA-256 LF `0490d2d4744aea4ca996690df02f4bd7b1ea07a30b147f665e2b7d934fb0652a`). Test v2 official chạy trên bản liền trước `4ae872b21b54` (chỉ khác hiệu lực NQ 02/2000/NQ-HĐTP).
- **Dev v2 Positive:** `data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl` — 300 câu đã duyệt Gold (`dev_pos_sha256` `64cf8298c957...`).
- **Test v2 Official:** `data/benchmark/test_v2/test_positive.jsonl` (150 câu) & `test_negative.jsonl` (60 câu), khóa theo D-12.
- **BM25:** Elasticsearch 9.5.3, index `bm25-0490d2d4744a` (46.915 doc), trường `content_segmented`, tokenizer `underthesea==9.5.0`.
- **Dense:** `BAAI/bge-m3` (1024 chiều), Qdrant collection `vietnam_legal_chunks_0490d2d4744a` (46.915 điểm, đo exact cosine với lọc `as_of_date`).
- **Hybrid:** Reciprocal Rank Fusion, `rrf_k = 60`, `retrieval_top_k = 50`.
- **Reranker:** Cross-Encoder `BAAI/bge-reranker-v2-m3`, `candidate_text = document_breadcrumb_chunk_text`, rerank Top-50 → Top-10 (`max_length = 512`, `batch_size = 16`, `dtype = auto`).
- **Confidence + MMR:** `reranking/confidence.yaml` (`conf_v3_20261204`, `min_top1_score = 0.3`, `min_evidence_score = 0.1`, `mmr.enabled = true`, `lambda = 0.8`, `max_evidence = 5`).
- **Zero-shot:** `qwen2.5:7b` qua Ollama (`0.40.21`, digest `845dbda0ea48...`), Prompt A `v1.2_zero_shot`, `temperature = 0.0`, `num_predict = 1024`, `num_ctx = 8192`; phân tích trích dẫn bằng `evaluation/citation_parser.py` với `data/reference/document_aliases_v3.json` (SHA-256 `6f0f8def560c...`).

---

## 6. Định nghĩa metric

- **Cit-Recall@K (cấp Điều / trích dẫn):** Với từng câu hỏi, tỷ lệ mục trong `gold_citations` được khớp bởi ít nhất một chunk trong Top-K (cùng `doc_key` và cùng `article_number` hoặc `quoted_articles`, theo `_citation_matches_hit` của `scripts/run_corpus_v3_dev_regression.py`); lấy trung bình macro trên 300 câu.
- **Doc-Recall@K:** Tỷ lệ `doc_key` duy nhất trong Gold xuất hiện trong Top-K; trung bình macro.
- **Cit-Hit@K:** Tỷ lệ câu hỏi có ít nhất một mục Gold xuất hiện trong Top-K.
- **Cit-MRR@K / Doc-MRR@K:** Trung bình nghịch đảo thứ hạng của chunk đầu tiên trong Top-K khớp mục Gold (hoặc văn bản Gold).
- **Cit-nDCG@K:** Mỗi mục trong `gold_citations` được cộng điểm chiết khấu `1 / log2(rank + 1)` duy nhất một lần tại thứ hạng xuất hiện đầu tiên trong Top-K (tránh cộng trùng nhiều chunk cùng Điều làm nDCG vượt 1.0), chia cho IDCG lý tưởng của `min(|gold_citations|, K)` vị trí đầu.
- **Cit-Precision@10:** Số chunk trong Top-10 khớp ít nhất một mục trong `gold_citations`, chia cho 10.
- **Khoảng tin cậy 95% và so sánh ghép cặp:** Percentile bootstrap trên danh sách câu hỏi, 10.000 lần lấy mẫu lại, `seed = 42`.
- **Citation Precision / Recall (Zero-shot & Run B):** Dùng chung `evaluation.metrics.citation_match_scores` ở cấp Khoản (`{document_id}_art_{article}_clause_{clause}`) so với `gold_citations` của 30 câu đã chọn.
- **Exact Match / Token F1:** Chuẩn hóa Unicode NFKC, bỏ dấu câu, tách theo khoảng trắng (`evaluation.evaluate_zero_shot`).

---

## 7. Giới hạn và diễn giải

1. **Khác cấp độ chấm so với báo cáo Corpus v1:** Benchmark v2 không gán `gold_context_ids` cấp chunk mà gán `gold_citations` (văn bản + Điều/Khoản), nên metric retrieval đo ở cấp Điều (`Cit-Recall@K`) thay vì `Strict chunk Recall` như báo cáo v1.
2. **Test v2 chỉ có nhánh Production (Hybrid + Reranker ± MMR):** Do tập `test_v2` đã tiêu thụ theo D-12, không chạy lại `BM25-only`, `Dense-only` hay `Zero-shot` trên Test v2; so sánh đầy đủ 4 nhánh + Zero-shot thực hiện trên Dev v2.
3. **Zero-shot trên Dev v2 mới có metric tự động trên mẫu 30 câu:** Mẫu 30 câu được lấy phân tầng từ 103 câu có Gold cấp Khoản để so ghép cặp công bằng với Run B, không đại diện cho các câu chỉ có Gold cấp Điều hoặc án lệ toàn văn. Một phần lý do `Citation Recall = 0.0000` còn do Corpus v3 dùng mã văn bản hợp nhất (ví dụ `121vbhnvpqh`) trong khi Zero-shot thường nhắc tên Luật gốc — tuy nhiên ngay cả khi bỏ qua hoàn toàn mã văn bản (`Article-Number Mention Recall`), Zero-shot cũng chỉ trúng số Điều ở **1/30 câu (3.3%)**, và câu đó vẫn dẫn sai tên văn bản lẫn kết luận.
4. **Điểm chấm tay chưa thực hiện cho Dev v2 Zero-shot:** Đánh giá chất lượng pháp lý đầy đủ cần hai người chấm mù theo rubric trên phiếu CSV đã xuất.
5. **Tái lập & nguồn số:**
   - Retrieval Dev v2: `python scripts/run_corpus_v3_dev_baselines.py --out-dir reports/baseline_v3/dev_v2_20261208` → [`retrieval_baselines_summary.json`](../reports/baseline_v3/dev_v2_20261208/retrieval_baselines_summary.json), [`retrieval_extra_paired.json`](../reports/baseline_v3/dev_v2_20261208/retrieval_extra_paired.json).
   - Zero-shot Dev v2: `python scripts/run_corpus_v3_zero_shot_dev_v2.py --sample-size 30 --seed 42 --out-dir reports/baseline_v3/dev_v2_20261208` → [`zero_shot_dev_v2_30_summary.json`](../reports/baseline_v3/dev_v2_20261208/zero_shot_dev_v2_30_summary.json), [`zero_shot_dev_v2_30.jsonl`](../reports/baseline_v3/dev_v2_20261208/zero_shot_dev_v2_30.jsonl).
   - Test v2 official: [`reports/benchmark_v2/test_v2_official/README.md`](../reports/benchmark_v2/test_v2_official/README.md) và [`retrieval_from_log.json`](../reports/benchmark_v2/test_v2_official/retrieval_from_log.json).

---

## 8. Kết luận

Trên **Corpus v3 (592 văn bản, 46.915 chunks) và 300 câu Dev v2 Positive**:
- `Dense-only (bge-m3)` vượt xa `BM25-only` (`Cit-R@5` `0.7978` so với `0.6758`, CI95 `+0.080` đến `+0.166`).
- `Hybrid RRF` thô giảm điểm ở `@5/@10` so với `Dense-only` nhưng đạt `Cit-R@50` cao nhất (`0.9586`), tạo tập ứng viên tốt nhất cho bước rerank.
- `Hybrid + Cross-Encoder Reranker` dẫn đầu có ý nghĩa thống kê trước cả `BM25`, `Dense` và `Hybrid` (`Cit-R@5 = 0.8436`, `Cit-R@10 = 0.8908`, `Cit-MRR@10 = 0.8615`, `Cit-nDCG@10 = 0.8240`); cộng thêm `Confidence + MMR (λ = 0.8)` đưa `Cit-R@5` lên `0.8511` (`Doc-R@5 = 0.9139`) và cải thiện rõ nhóm câu hỏi đa văn bản (`0.5985 → 0.6354`).
- Tỷ lệ vi phạm hiệu lực thời gian bằng **0%** ở mọi nhánh truy hồi (`0 / 3,000` ở Top-10).
- Với sinh câu trả lời trên 30 câu phân tầng Dev v2, `Zero-shot qwen2.5:7b` không trích dẫn đúng điều khoản nào (`0/23` trích dẫn đúng, `Citation Recall = 0.0000`, kể cả nới lỏng chỉ xét số Điều cũng chỉ `1/30`) và xuất hiện nhiều lỗi bịa văn bản/số Điều/hiệu lực thời gian; trong khi `Controlled RAG (Run B)` trên đúng 30 câu đó đạt **Gate PASS 30/30**, `Citation Recall = 0.7111`, `Citation Precision = 0.6833` và `Article Recall = 0.7500`.
