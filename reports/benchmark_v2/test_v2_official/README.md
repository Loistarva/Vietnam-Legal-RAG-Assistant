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

BO-01 (Recall@5 cấp chunk) không đo trong lượt này: Gold Test v2 ở cấp Điều/Khoản và runner không chấm retrieval.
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

Log Ollama, Elasticsearch và Qdrant (1,7 MB) không đưa vào git; chúng nằm trong gói `test_v2_official.zip` mà Dev 5
giữ.
