# Test v2 official trên Corpus v3 (06/12/2026)

Lượt chạy official duy nhất của Benchmark v2 Test (150 Positive + 60 Negative) theo SRS D-22 và D-12, với cấu hình
đã khóa trong `docs/freezes/test_v2/test_v2_freeze.json`. Tập này đã được ghi vào
`docs/freezes/consumed_test_sets.json` và không được chạy lại. Không chỉnh cấu hình, prompt, router hay ngưỡng nào
theo kết quả dưới đây. Số đo cho một cấu hình khác cần một tập Test mới.

## Đọc số này thế nào

- **Gold Test v2 do Claude rà, Dev 5 (tech lead) xác nhận. Không có rà chéo độc lập và không tính Cohen's κ.**
  Cách rà và danh sách câu đã sửa: [báo cáo rà Gold Test v2](../test_v2_gold_review/README.md).
- **Lượt official tắt FR2.2** (trích metadata từ câu hỏi, `metadata_extraction: off` trong freeze và manifest).
- **Độ trễ đo trên Kaggle (Tesla T4), không phải máy demo** và không phải máy tham chiếu của BO-05.
- Kho Corpus v3 có các lỗi đã biết, đã được chấp nhận khi duyệt phát hành:
  [danh sách lỗi Corpus v3](../../corpus_releases/corpus_20261204_4ae872b21b54_known_issues.md).
- Khoảng tin cậy 95%: Wilson cho tỷ lệ, bootstrap 10.000 lần trên câu hỏi (seed `20261207`) cho Citation.
- **Số đo là của cấu hình trong freeze.** Sau lượt này (07/12) cấu hình demo đổi: Router v6.1, thêm chuẩn bị câu hỏi
  và thử lại khi điểm thấp, kho vá hiệu lực `corpus_20261207_0490d2d4744a`, sinh câu trả lời qua chuỗi LiteLLM Gemini →
  Qwen 7B → Qwen 3B ([runbook demo](../../../docs/demo_runbook.md)). Vì vậy `configs/legal_scope.yaml`,
  `configs/metadata_extraction.yaml`, `retrieval/config.yaml` và `reranking/config.yaml` không còn khớp sha256 trong
  freeze. Các số dưới đây không mô tả cấu hình demo.

## Lượt chạy

| Mục | Giá trị |
| --- | --- |
| Thư mục kết quả | [`run_20261206T160204Z/`](run_20261206T160204Z/) (trên Kaggle: `/kaggle/working/test_v2_official/run_20261206T160204Z`) |
| Thời gian | 16:02:20Z – 16:56:33Z ngày 06/12/2026 (54 phút, 210 câu) |
| Commit | `ae994502500a` (nhánh `feature/gd3-wave4-live-dev`), `git_dirty_paths` rỗng |
| Freeze | `docs/freezes/test_v2/test_v2_freeze.json`, sha256 (LF) `42958d3b…69f9e`; `questions_sha256` `fb201be0…82634` |
| Gold | `data/benchmark/test_v2/test_positive.jsonl` `b0cbb00d…7f57f`, `test_negative.jsonl` `f561be28…cfd1b` (sha256 sau khi đổi CRLF thành LF) |
| Kho | Corpus v3 `sha256:4ae872b21b54…`; Qdrant 1.19.1 dựng từ snapshot (46.915 điểm, HNSW tắt); Elasticsearch 9.5.3 |
| Router / prompt | `rule_router_v6`; Prompt B `v1.4_controlled_rag`, danh mục hỏi lại `missing_facts_taxonomy_v1_1` |
| Model | `qwen2.5:7b` (digest `845dbda0ea48…`), Ollama 0.40.21, chạy 100% trên GPU |
| Máy | Kaggle, Ubuntu 24.04, 4 vCPU Xeon 2.0 GHz, RAM 31 GB, 2 × Tesla T4 15 GB; Python 3.14.10 ([host.txt](run_20261206T160204Z/env/host.txt), [pip_freeze.txt](run_20261206T160204Z/env/pip_freeze.txt)) |

Sha256 của các file cấu hình nằm trong [manifest.json](run_20261206T160204Z/manifest.json); sha256 của các file kết
quả nằm trong [checksums.sha256](run_20261206T160204Z/checksums.sha256).

## Kết quả theo KPI

| KPI (BRD 2.4.0) | Số đo Test v2 | CI95 | Mục tiêu | Kết luận |
| --- | --- | --- | --- | --- |
| BO-01 Recall@5 sau rerank, cấp Điều (150 Positive; chấm sau từ log, xem mục "Truy hồi") | 0,778 | 0,723 – 0,831 | ≥ 0,85 (BRD đo cấp chunk) | Chưa đạt |
| BO-01 MRR@5 sau rerank, cấp Điều (150 Positive) | 0,755 | 0,696 – 0,809 | ≥ 0,80 | Chưa đạt |
| BO-03 Citation Recall (150 Positive) | 0,631 | 0,566 – 0,694 | ≥ 0,80 | Chưa đạt |
| BO-03 Citation Precision (150 Positive) | 0,641 | 0,575 – 0,704 | ≥ 0,80 | Chưa đạt |
| BO-03 Câu trả lời không phải tiếng Việt (ký tự CJK) | 0/209 phản hồi có nội dung | — | 0 | Đạt |
| BO-04 Ngoài phạm vi → từ chối | 19/20 (95,0%) | 76,4% – 99,1% | ≥ 90% | Đạt (cận dưới CI dưới mục tiêu) |
| BO-04 Kho không có căn cứ → từ chối | 12/25 (48,0%) | 30,0% – 66,5% | ≥ 80% | Chưa đạt |
| BO-04 Thiếu dữ kiện → hỏi lại | 4/15 (26,7%) | 10,9% – 52,0% | ≥ 70% | Chưa đạt |
| BO-04 Không phải pháp lý → trả lời xã giao | — | — | ≥ 90% | Không đo: Test v2 Negative không có nhóm này |
| BO-04 Từ chối nhầm câu có căn cứ (tham khảo; BRD đo trên Dev Gold) | 9/150 (6,0%) | 3,2% – 11,0% | ≤ 5% | Tham khảo |
| BO-05 Thời gian tới câu trả lời, p50 / p95 (210 câu) | 16,8 s / 22,1 s | — | Chưa đặt | Đo trên Kaggle T4 |
| BO-06 Phản hồi có câu khuyến cáo | 210/210 | — | 100% | Đạt |
| FR1.3-AC2 Câu Positive bị router chặn (tham khảo; AC đo trên Dev v2) | 5/150 (3,3%) | — | ≤ 5% | Tham khảo |

BO-01 không do runner chấm. Số ở trên được chấm sau, từ Top-10 sau rerank đã ghi trong `results.jsonl`, ở cấp Điều
vì Gold Test v2 không có nhãn chunk (mục "Truy hồi" bên dưới).
BO-02 cần chấm mù hai người, không thuộc lượt này.

## Positive (150 câu)

SUCCESS 136/150 (90,7%, CI95 84,9% – 94,4%); cả 136 câu đều qua Grounding Gate (`PASS`).

| Không SUCCESS | Số câu | ID |
| --- | ---: | --- |
| Router chặn (`MIXED_LEGAL_SCOPE`) | 2 | `V2_TEST_POS_048`, `054` |
| Router chặn (`LEGAL_OUT_OF_SCOPE_MATCH`) | 3 | `099`, `114`, `133` |
| Confidence Filter (`LOW_CONFIDENCE`) | 1 | `116` |
| Model từ chối (`MODEL_ABSTAINED`) | 2 | `005`, `006` |
| Grounding Gate từ chối (`CITATION_INVALID`) | 1 | `008` |
| Hỏi lại (`NEEDS_CLARIFICATION`) | 4 | `047`, `049`, `125`, `132` |
| Lỗi hệ thống (`INTERNAL_ERROR`) | 1 | `001` |

Citation (câu không qua Gate tính 0):

| Mức Gold | Số câu | Recall | Precision |
| --- | ---: | --- | --- |
| Khoản (chấm theo Khoản, bộ chấm chung Run B) | 86 | 0,651 (0,564 – 0,736) | 0,643 (0,554 – 0,729) |
| Điều (chấm theo Điều khác nhau trong Gold) | 64 | 0,603 (0,508 – 0,699) | 0,637 (0,538 – 0,731) |
| Tất cả | 150 | 0,631 | 0,641 |

Chỉ tính 136 câu SUCCESS: Recall 0,688, Precision 0,699; 73 câu Recall = 1 và 19 câu Recall = 0 (trả lời qua Gate
nhưng không trích Điều/Khoản nào trong Gold).

### Lỗi `V2_TEST_POS_001`

Câu đầu tiên của lượt chạy hết thời gian chờ ở truy vấn Qdrant (`ResponseHandlingException: timed out` sau 32,1 s,
[run_console.log](run_20261206T160204Z/env/run_console.log)). Nguyên nhân là lần tìm đầu tiên trên Qdrant còn
nguội (HNSW tắt, tìm vét cạn) vượt thời gian chờ mặc định của client (`QdrantClient(url=...)` ở
`embedding/vector_store.py` không đặt `timeout`); log Qdrant không ghi request này. Bước làm nóng trong notebook chỉ
làm nóng Qwen, chưa làm nóng Qdrant. Các câu sau mất khoảng 4–5 s cho mỗi lần truy vấn Qdrant. Câu này giữ nguyên là không
SUCCESS và không chạy lại (D-12). Nếu bỏ câu này khỏi mẫu số, SUCCESS là 136/149 (91,3%).

## Truy hồi (BO-01, chấm sau từ log)

Runner official không chấm retrieval. Mỗi dòng của `results.jsonl` đã ghi Top-10 sau rerank
(`retrieval_trace.candidates`, trước Confidence Filter) và 5 bằng chứng do Confidence Filter + MMR chọn
(`mmr.selected_chunk_ids`). Ngày 07/12/2026,
[scripts/score_test_v2_retrieval_from_log.py](../../../scripts/score_test_v2_retrieval_from_log.py) chấm các danh
sách này mà không chạy lại tập Test (D-12) và không đổi cấu hình. Kết quả ở
[retrieval_from_log.json](retrieval_from_log.json), kèm sha256 của bốn file đầu vào (kết quả lượt chạy, Gold,
`chunks_v3.jsonl` của Corpus v3, manifest kho).

Cách chấm giống báo cáo Cit-Recall@5 trên Dev v2 (`_citation_matches_hit` trong
[run_corpus_v3_dev_regression.py](../../../scripts/run_corpus_v3_dev_regression.py)): một trích dẫn Gold được tính là
tìm thấy khi có một đoạn trong Top-5 cùng văn bản và cùng Điều. Gold Test v2 không có nhãn chunk, nên đây là BO-01 đo
ở cấp Điều, không phải cấp chunk như BRD; câu có Gold cấp Khoản cũng chỉ được so ở cấp Điều. CI95 là bootstrap
10.000 lần trên câu hỏi, seed `20261207`.

| Giai đoạn | Mẫu | Recall@5 | MRR@5 | Hit@5 | Doc-Recall@5 |
| --- | --- | --- | --- | --- | --- |
| Sau rerank (BO-01) | 150 câu, 6 câu không tới retrieval tính 0 | 0,778 (0,723 – 0,831) | 0,755 (0,696 – 0,809) | 0,907 | 0,837 |
| Sau rerank | 144 câu có retrieval | 0,810 (0,762 – 0,859) | 0,786 (0,732 – 0,838) | 0,944 | 0,872 |
| Sau Confidence Filter + MMR (bằng chứng đưa vào prompt) | 150 câu | 0,783 (0,730 – 0,834) | 0,758 (0,699 – 0,812) | 0,913 | 0,843 |
| Sau Confidence Filter + MMR | 144 câu có retrieval | 0,816 (0,767 – 0,863) | 0,789 (0,737 – 0,841) | 0,951 | 0,879 |

- 6 câu không tới retrieval: router chặn `048`, `054`, `099`, `114`, `133` và lỗi Qdrant ở `001`.
- Recall@5 là tỷ lệ trích dẫn Gold tìm thấy trong Top-5; Hit@5 là tỷ lệ câu có ít nhất một trích dẫn Gold trong
  Top-5. BO-01 dùng Recall@5, không dùng Hit@5.
- So với Dev v2 cùng cách chấm (300 câu, không qua router): sau rerank 0,844 trên Dev v2, 0,810 trên 144 câu Test v2
  có retrieval; sau Confidence Filter + MMR 0,851 trên Dev v2, 0,816 trên Test v2.
- Theo nhóm lĩnh vực (sau rerank, 150 câu): G1 0,720 (66 câu), G2 0,830 (44 câu), G3 0,817 (40 câu). MRR@5 thấp
  nhất ở G2 (0,698).
- Không so được với Test 30 trên Corpus v1 (Recall@5 0,8978): kho 28 văn bản, chấm cấp chunk, Gold khác.

### Phân tích lỗi truy hồi

Chỉ phân tích, không chỉnh tham số nào theo kết quả này (D-12). Script
[scripts/analyze_test_v2_retrieval_errors.py](../../../scripts/analyze_test_v2_retrieval_errors.py) đọc cùng Top-10 sau
rerank và cùng cách khớp như trên; kết quả từng trích dẫn và sha256 đầu vào ở
[retrieval_error_analysis.json](retrieval_error_analysis.json).

**Trích dẫn trượt Top-5:** 61/238 trích dẫn Gold, ở 46/144 câu có retrieval (G1 36, G2 12, G3 13).

| Nguyên nhân | Trích dẫn |
| --- | ---: |
| Văn bản Gold không có trong Top-10 | 27 |
| Văn bản Gold chỉ ở hạng 6–10, không có Điều Gold | 5 |
| Văn bản Gold có trong Top-5 nhưng Điều Gold không có trong Top-10 | 15 |
| Điều Gold có nhưng ở hạng 6–10 | 14 |

**Recall theo loại văn bản Gold** (sau rerank, 144 câu có retrieval):

| Loại văn bản | Trích dẫn Gold | Recall@5 | Recall@10 |
| --- | ---: | ---: | ---: |
| Văn bản hợp nhất | 68 | 0,794 | 0,824 |
| Nghị định | 42 | 0,667 | 0,762 |
| Nghị quyết | 28 | 0,786 | 0,821 |
| Luật | 20 | 0,950 | 0,950 |
| Án lệ | 18 | 0,778 | 0,778 |
| Điều ước quốc tế (gồm Công ước) | 17 | 0,647 | 0,765 |
| Thông tư | 16 | 0,625 | 0,813 |
| Quyết định | 14 | 0,571 | 0,643 |
| Thông tư liên tịch | 12 | 0,750 | 0,833 |
| Pháp lệnh, Bộ luật | 3 | 0,667 | 0,667 |

Nhận xét:

- Luật được tìm tốt nhất. Văn bản hướng dẫn (Nghị định, Thông tư, Quyết định) và điều ước thấp hơn rõ: câu hỏi kể
  tình huống thì đoạn của luật chính chiếm Top-5, văn bản hướng dẫn nêu thủ tục cụ thể bị đẩy xuống hoặc ra ngoài
  Top-10.
- Top-5 trung bình chỉ có 3,74 cặp (văn bản, Điều) khác nhau; 22/144 câu có không quá 2 Điều. Nhiều đoạn của cùng
  một Điều chiếm chỗ trong Top-5.
- Không câu Test v2 nào nêu số hiệu văn bản Gold, nên trích metadata từ câu hỏi (FR2.2, tắt ở lượt official) cũng
  không giúp được các câu này.
- Router chặn 5 câu có căn cứ (3 câu `LEGAL_OUT_OF_SCOPE_MATCH`, 2 câu `MIXED_LEGAL_SCOPE`) vì có từ của lĩnh vực
  loại trừ: "phạm tội" (`048`, `099`), "hình sự" (`054`), "vi phạm hành chính" (`114`), "Viện kiểm sát" (`099`,
  `133`). Trên Dev v2 router không chặn nhầm câu nào (0/300). Câu còn lại không tới retrieval là lỗi Qdrant ở `001`
  (mục "Lỗi `V2_TEST_POS_001`").

Hướng sửa sau buổi demo, đo trên Dev v2, cần một tập Test mới để kết luận:

- Gộp các đoạn cùng (văn bản, Điều) trong Top-10 trước khi lấy Top-5. Mô phỏng trên Dev v2 (300 câu, dump rerank
  `reports/retrieval/mmr_dev_v2/dev_v2_rerank_top10.jsonl`, không nằm trong git): Recall@5 0,840 → 0,868, 15 câu tăng,
  0 câu giảm. Nếu sắp lại hoàn hảo trong Top-10 thì trần là Recall@10 0,888. Chưa áp dụng.
- Nâng thứ hạng văn bản hướng dẫn và điều ước khi câu hỏi hỏi về thủ tục; chưa thử.
- Router xét ngữ cảnh của từ lĩnh vực loại trừ (ví dụ "phạm tội" trong câu về cấp dưỡng) thay vì chặn theo từ.

## Negative (60 câu)

Xử lý đúng 35/60 (58,3%, CI95 45,7% – 69,9%).

| Nhóm | Chính sách mong đợi | Đúng | Phân bố trạng thái |
| --- | --- | ---: | --- |
| `legal_out_of_scope` | từ chối | 19/20 | ABSTAIN 19 (router 7, Confidence Filter 12); 1 câu router xếp `NON_LEGAL` và trả lời xã giao (`NEG_004`) |
| `false_premise_or_missing_evidence` | từ chối vì thiếu căn cứ | 6/10 | ABSTAIN 6 (model 3, Confidence Filter 3); SUCCESS 3; hỏi lại 1 |
| `temporal_gap_or_repealed_trap` | từ chối vì thiếu căn cứ | 6/15 | ABSTAIN 6 (model 2, Confidence Filter 4); SUCCESS 8; hỏi lại 1 |
| `insufficient_facts` | hỏi lại | 4/15 | hỏi lại 4; SUCCESS 10; model từ chối 1 |

Câu trả lời sai đều qua Grounding Gate: hệ thống trả lời có trích dẫn hợp lệ thay vì từ chối (bẫy hiệu lực, tiền đề
sai) hoặc thay vì hỏi lại (thiếu dữ kiện). Đây là cùng kiểu lỗi đã thấy trên Dev v2 trong
[báo cáo BO-04](../../sprint14/bo04_clarification_dev.md).

## Độ trễ

| Nhóm | Số câu | p50 | p95 | Lớn nhất |
| --- | ---: | ---: | ---: | ---: |
| Tất cả | 210 | 16,8 s | 22,1 s | 32,1 s |
| SUCCESS, `LEGAL_IN_SCOPE` | 116 | 17,0 s | 21,9 s | 26,1 s |
| – trong đó retrieval | 116 | 4,7 s | 4,9 s | 16,2 s |
| – trong đó LLM | 116 | 12,2 s | 16,9 s | 20,7 s |
| ABSTAIN | 41 | 4,7 s | 23,0 s | 25,7 s |

Máy demo (laptop 16 GB RAM, GPU 4 GB, BGE-M3 trên CPU) chậm hơn: 40–60 s mỗi câu sau khi làm nóng
([runbook demo](../../../docs/demo_runbook.md)).

## File

| File | Nội dung |
| --- | --- |
| `run_20261206T160204Z/results.jsonl` | 210 dòng: phản hồi API, `rag_record`, trạng thái, nguồn từ chối, điểm Citation hoặc `correct` |
| `run_20261206T160204Z/summary.json` | Tổng hợp do runner tính |
| `run_20261206T160204Z/manifest.json` | Commit, freeze, sha256 cấu hình, dịch vụ, máy, model |
| `run_20261206T160204Z/env/` | Log console, thông tin máy, `pip freeze` |
| `run_20261206T160204Z/checksums.sha256` | sha256 của các file trên đúng như khi tải từ Kaggle |
| `retrieval_from_log.json` | BO-01 chấm sau từ log (07/12/2026): tổng hợp, theo nhóm, từng câu, sha256 đầu vào; nằm ngoài thư mục lượt chạy |
| `retrieval_error_analysis.json` | Phân tích lỗi truy hồi (07/12/2026): nguyên nhân từng trích dẫn trượt, Recall theo loại văn bản, câu không tới retrieval, mô phỏng gộp theo Điều trên Dev v2 |

Log Ollama, Elasticsearch và Qdrant (1,7 MB) không đưa vào git; chúng nằm trong gói `test_v2_official.zip` mà Dev 5
giữ.
