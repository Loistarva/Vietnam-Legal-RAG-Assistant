# Ma trận truy vết và trạng thái

**Ảnh chụp nền tại `origin/testing` `01fe249` (17/11/2026); phần Dev 3 Sprint 11 cập nhật ngày 23/11/2026 (PR #63, merge 25/11). Chưa cập nhật theo PR #59, #61, #64 và #53 (merge 23–26/11); cập nhật toàn bộ theo SRS 2.1.3 làm cuối Sprint 12; tích hợp đặc tả phân hệ Tóm tắt bản án `2.2.0` ngày 25/11/2026 (PR #66). Contract hiện hành: `schema_version = week10_v1.1` (`schemas/models.py`, tương thích ngược `week10_v1.0`); lộ trình Sprint 12 dự kiến `week12_v1.0`.** File này ghi đã làm tới đâu so với [SRS 2.2.0](SRS.md) (kế thừa `SRS 2.1.2` đã duyệt; `FR7.5`, `IR1.8`, `D-14` từ `2.1.3` và `FR10.1`–`FR10.8`, `NFR10.1`–`NFR10.4` từ `2.2.0` đang ở trạng thái `Proposed`) và số đo hiện tại của KPI trong [BRD 2.2.0](BRD.md). Nó được cập nhật theo từng PR hoặc lượt chạy; SRS và BRD thì không. Khi có marker `@pytest.mark.req` (SRS NFR6.2), bảng yêu cầu sẽ được sinh tự động.

Trạng thái: **Có** = đã hiện thực và có bằng chứng · **Một phần** = thiếu phần ghi ở cột Ghi chú · **Chưa** = chưa có trên `testing`.

**Cập nhật có phạm vi Dev 4 ngày 29/11/2026:** đã tích hợp kết quả A/B Test 30 qua PR #73 trên nhánh Dev 4 (`e7c4ac79`); [receipt kiểm metadata](../reports/week12/test30/dev4_acceptance.json), [handoff](../reports/week12/dev4_handoff.md). Các dòng liên quan bên dưới phân biệt code/test hiện hành với trace lịch sử và điểm người chấm. Bảng đếm tổng quan phía dưới vẫn là snapshot nền, chưa phải tổng kết nghiệm thu toàn Sprint 12.

Trạng thái được đánh giá theo câu yêu cầu và tiêu chí chấp nhận của SRS 2.1.2 / 2.1.3 (kế thừa cho khối Q&A) và SRS 2.2.0 (`Proposed` cho khối Tóm tắt bản án), đối chiếu với code và test hiện có. Snapshot Q&A chưa có đầy đủ marker tiêu chí (`-ACk`); một vài tiêu chí của yêu cầu ghi *Có* có thể chưa có test riêng. Khối summary có marker req và một số marker AC, vẫn phải kiểm giới hạn của từng bằng chứng thay vì suy cả AC đã nghiệm thu.

**Cập nhật Summarization ngày 04/12/2026:** riêng FR10/NFR10 đối chiếu nhánh `feature/Legal-Judgment-Summarization` trên nền `2fb7175c` và bản vá LONG_PATH đi kèm tài liệu này, **không khẳng định đã merge vào testing**. “Một phần” nghĩa có code/test offline, còn thiếu tích hợp, bằng chứng live hoặc nghiệm thu ghi ở từng dòng. Snapshot GĐ1–GĐ3/Q&A vẫn là lịch sử. Summary dùng contract `week12_v1.0` tường minh, default Q&A vẫn `week10_v1.1`. Xem [handoff Dev 2](legal_summarization_dev2_handoff.md) để lấy SHA bàn giao/kết quả kiểm tra/cổng nghiệm thu. SRS/BRD Proposed không được tự chuyển thành Approved bởi ma trận này.

## Tóm tắt theo giai đoạn

| Giai đoạn | Có | Một phần | Chưa | Nhận xét |
| --- | ---: | ---: | ---: | --- |
| GĐ1 | 38 | 22 | 1 | Lõi RAG, Gate cấu trúc, kho văn bản, đánh giá lô đã có. Còn chấm mù A/B (NFR1.1, FR9.3–FR9.6), máy tham chiếu latency, Top-10 sau reranker, vài tiêu chí truy vết (FR2.4-AC4, FR2.11, FR4.1-AC2), nhãn hiệu lực tại `as_of_date` (FR4.3-AC2, hạ từ Có ở bản 2.1.2). |
| GĐ2 | 1 | 8 | 25 | Contract API có (`week10_v1.0`); router chưa nối (FR1.9); chưa có API, UI trên `testing`, log, che PII, hỏi lại. |
| GĐ3 | 0 | 0 | 18 | Chưa bắt đầu; mỗi khối cần feature spec trước (SRS mục 11). |
| Sprint 13 (Tóm tắt bản án; SRS còn ghi Sprint 12) | 0 | 12 | 0 | Có code/test trên nhánh legal cho 12 yêu cầu; còn review/CI/merge, live dài, dữ liệu/gold, official và nghiệm thu. Không tính là 12 yêu cầu Done. |

Tổng 125 yêu cầu (113 yêu cầu Q&A đếm theo cột GĐ của SRS + 12 yêu cầu `FR10.1`–`FR10.8`, `NFR10.1`–`NFR10.4` cho Sprint 12). Năm yêu cầu có hai giai đoạn (FR3.1, FR6.1, FR8.9, IR1.7, IR2.4) được đếm ở giai đoạn đầu; "Một phần" ở đó có thể là phần của giai đoạn sau chưa có.

## KPI

Các dòng Test v2 (cập nhật 07/12/2026) là kết quả lượt official duy nhất trên Corpus v3 (SRS D-22, D-12). Gold Test v2 do Claude rà và Dev 5 xác nhận, không có rà chéo độc lập và không tính Cohen's κ; lượt chạy tắt FR2.2. Các dòng Dev30/Test30 trên Corpus v1 giữ làm mốc GĐ1–GĐ2.

| KPI (BRD) | Tập | Số đo | Nguồn | So với mục tiêu |
| --- | --- | --- | --- | --- |
| BO-01 Recall@5 / MRR@5 sau rerank, cấp Điều | Test v2 official (150 Positive, Corpus v3), chấm 07/12/2026 từ log lượt 06/12 | 0,778 / 0,755 (CI95 0,723–0,831 / 0,696–0,809); 144 câu có retrieval: 0,810 / 0,786 | [Test v2 official, mục Truy hồi](../reports/benchmark_v2/test_v2_official/README.md), `reports/benchmark_v2/test_v2_official/retrieval_from_log.json` | Chưa đạt ≥ 0,85 / ≥ 0,80; Gold không có nhãn chunk nên đo cấp Điều, không phải cấp chunk như BRD |
| BO-01 Recall@5 sau rerank | Test (30) | 0,8978 | [baseline_report.md](baseline_report.md) (08/11) | Đạt ≥ 0,85 |
| BO-01 Recall@5 sau rerank (theo dõi) | Dev (75) | 0,7335 | như trên | — |
| BO-01 MRR@5 sau rerank | Test | 0,8694 | như trên | Đạt ≥ 0,80 |
| BO-01 Temporal Violation | Dev + Test | 0/750, 0/300 | như trên | Đạt |
| BO-02 Legal Correctness, Hallucination, Faithfulness | Test30 A/B theo D-12 đã chạy 28/11 | Chưa đo bằng phiếu Test30 | [Nhật ký Test30](../reports/week12/test30_run_log.md); chờ gói mù, hai phiếu khóa điểm và tổng hợp | Chưa kết luận |
| BO-03 Citation Precision / Recall (Run B) | Dev30 (theo dõi; Test30 đã chạy, chưa tổng hợp metric chất lượng trong lần kiểm Dev 4) | Dev30: 0,7056 / 0,7356 | `evaluation/results/metrics_A_B_results/results_metrics.json` (prompt v1.2); không chuyển số này thành Test30 | Dev30 chưa đạt 0,80; Test30 chưa kết luận |
| BO-03 Citation Validity trước Gate | Dev30 | 52/52 | như trên | Đạt |
| BO-03 Câu không phải tiếng Việt | Dev30 A / B | 0/30 / 0/30 | `…/20261115_zero_shot_qwen25_dev30_metrics.json`, `results_metrics.json` | Đạt |
| BO-04 Tập câu âm, toàn hệ thống | 26 câu | Chưa đo | Router chưa nối vào pipeline | — |
| BO-04 Riêng ngưỡng tin cậy 0,5 | 26 câu | Chặn 15/26: non_legal 6/6, ngoài phạm vi 7/8, kho không có 1/6, thiếu dữ kiện 1/6 | [calibration](../reports/retrieval/confidence_threshold_dev_calibration.md) | Chỉ là một tầng |
| BO-04 Từ chối nhầm | Dev30 | 1/30 (HN_035) | `results_metrics.json` | Đạt ≤ 5% |
| BO-05 Thời gian tới câu trả lời, p50 / p95 (Run B v1.2) | Dev30 | 31,8 s / 50,3 s | `results_metrics.json` | Chưa có máy tham chiếu; Run A chạy máy khác (manifest `platform` khác) |
| BO-06 Câu khuyến cáo | Dev30 A / B | 30/30 / 30/30 | file kết quả | Đạt |
| BO-07 Chi phí / câu | Dev30 | 0 USD (local) | `results_metrics.json` | Đạt |
| BO-03 Citation Recall / Precision | Test v2 official (150 Positive, Corpus v3, 06/12/2026) | 0,631 / 0,641 (CI95 0,566–0,694 / 0,575–0,704) | [Test v2 official](../reports/benchmark_v2/test_v2_official/README.md) | Chưa đạt ≥ 0,80 |
| BO-03 Câu không phải tiếng Việt | Test v2 official (210) | 0/209 phản hồi có nội dung | như trên | Đạt |
| BO-04 Tập câu âm, toàn hệ thống | Test v2 official (60 Negative) | Ngoài phạm vi từ chối 19/20; không có căn cứ từ chối 12/25; thiếu dữ kiện hỏi lại 4/15; nhóm không phải pháp lý không có trong tập | như trên | Đạt ≥ 90% / chưa đạt ≥ 80% / chưa đạt ≥ 70% / không đo |
| BO-04 Ngoài phạm vi, từ chối trước Generation (FR1.4-AC3) | Dev v2 (20 `legal_out_of_scope`) | 19/20 | [báo cáo FR1.4-AC3](../reports/router_v6/fr1_4_ac3_dev_v2_conf_v3.md) | Đạt ≥ 90% |
| BO-04 Tập câu âm, toàn hệ thống (theo dõi, Prompt v1.4) | Dev v2 (60 Negative), 07/12/2026 | Ngoài phạm vi 19/20; không có căn cứ 20/25; thiếu dữ kiện hỏi lại 1/15 | [BO-04 Dev v2](../reports/sprint14/bo04_dev_v2_prompt_v1_4.md) | Dev đã dùng để chỉnh ngưỡng; kết luận theo dòng Test v2 |
| BO-04 Từ chối nhầm (tham khảo) | Test v2 official (150 Positive) | 9/150 (6,0%); thêm 4 câu hỏi lại, 1 lỗi hệ thống | [Test v2 official](../reports/benchmark_v2/test_v2_official/README.md) | BRD đo trên Dev Gold; chỉ để tham khảo |
| BO-05 Thời gian tới câu trả lời, p50 / p95 | Test v2 official (210), Kaggle Tesla T4 | 16,8 s / 22,1 s | như trên | Không phải máy tham chiếu |
| BO-05 Cache hit, p95 phía client (NFR2.2) | Dev30, API live, Corpus v1 | 95 ms | [cache_dev.md](../reports/sprint14/cache_dev.md) | Đạt < 200 ms |
| BO-06 Câu khuyến cáo | Test v2 official (210) | 210/210 | [Test v2 official](../reports/benchmark_v2/test_v2_official/README.md) | Đạt |
| BO-JS-01 API & Streamlit UI không hồi quy Q&A | Sprint 13, nhánh legal | Có code/test offline; chưa nghiệm thu live | `test/api/test_summarize.py`, `test/frontend/test_summary_panel.py`; [handoff](legal_summarization_dev2_handoff.md) | Còn CI/merge và vận hành API/UI trên model thật |
| BO-JS-02 Thời gian trích xuất 5 nhóm thông tin cốt lõi | Usability Test | Chưa có | Chưa đo (`FR10.5`, `FR10.8`) | Mục tiêu giảm ≥ 40% so với đọc toàn văn |
| BO-JS-03 Factual Accuracy & Acceptance Rate | Test (20 bản án freeze) | Chưa đo official | `summarization/evaluation.py`, `test/summarization/test_manifest.py`; còn phiếu độc lập | FA >=90% micro/macro; báo AR, AR=0 không đạt |
| BO-JS-04 Critical-fact Omission Rate | Test (20 bản án freeze) | Chưa đo official | Evaluator có mẫu số toàn Test/accepted và tính failed docs là omitted; chưa có phiếu thật | CFO <10% toàn Test; báo riêng accepted |
| BO-JS-05 Expert Quality Score | Test (20 bản án freeze) | Chưa có | Chưa chấm (`FR10.6`, `NFR10.1`) | Mục tiêu $\ge 4,0 / 5,0$ theo rubric 5 tiêu chí + Hard Gate ($\le 2,0$ nếu sai/thiếu quyết định) |
| BO-JS-06 Decision Accuracy & Coverage | Dev (10) + Test (20) | Chưa đo official | Protected decision, inventory, Gate và evaluator có code/test; còn gold/phiếu thật | DA/DC=100% theo mẫu số đã khóa |
| BO-JS-07 Source validity của mục PRESENT | Dev (10) + Test (20) | Chưa đo trên bộ thật | Kiểm paragraph/offset/quote có test; còn kiểm nhận nguồn thực | Mục tiêu 100% |
| BO-JS-08 PII trong log & hồi quy Q&A | Test synthetic + CI | Có kiểm thử offline; chưa nghiệm thu môi trường thật | `test/summarization/test_pipeline.py`, API/orchestration tests; xem kết quả tại handoff | 0 rò rỉ, hồi quy Q&A PASS tại SHA bàn giao |

## Contract so với SRS mục 5

Quyết định contract được cập nhật theo [review của Owner Contract ngày 17/11/2026](https://github.com/Loistarva/Vietnam-Legal-RAG-Assistant/pull/54#pullrequestreview-5938652304). Trạng thái triển khai vẫn đối chiếu với `testing` `01fe249`: được đồng ý đưa vào lộ trình không đồng nghĩa đã triển khai hoặc đã merge.

| Hạng mục (SRS 5.6) | Phiên bản | Trạng thái | Ghi chú |
| --- | --- | --- | --- |
| `ErrorCode.LLM_UNAVAILABLE` (503) | `week10_v1.1` | Có | Đã thêm vào `schemas/models.py`, `model_gateway/llm_gateway.py` và `test/schemas/test_contracts.py` + `test/model_gateway/test_structured_output.py`. |
| `EventStage.confidence` | `week10_v1.1` | Có | Đã thêm vào `schemas/models.py` (`test/schemas/test_contracts.py`); logger/orchestrator dùng theo stage mới. |
| `EvidenceItem.point_ref` | `week10_v1.1` | Có | Đã thêm vào `EvidenceItem` và `ContextPayload.source_map` (`test/schemas/test_contracts.py`); 272/2.322 chunk có `point_ref`. |
| `StructuredRAGOutput.missing_facts` / `LLMResponse.missing_facts` | `week10_v1.1` | Có | Đã thêm vào `schemas/models.py` (mặc định `[]`, tương thích `v1.2`) và prompt `v1.3` (`test/generation/test_prompt_builder.py`). |
| `RouteDecision.router_route` & `RouteAction` | `week10_v1.1` | Có | Khóa 4 giá trị chuẩn theo SRS 5.3.3 (`test/schemas/test_contracts.py`). |
| `RetrievalBundle.metadata_filters`, `latency_breakdown` | `week10_v1.1` | Có | Đã gộp `MetadataFilters` và `RetrievalLatencyBreakdown` từ PR #56 vào bản `week10_v1.1` thống nhất trên nhánh Dev 3 (PR #63); bản ghi cũ không có 2 trường này vẫn hợp lệ. |
| `RAGOutputRecord.route: RouteType \| None = None` | `week10_v1.1` | Có | Đã gộp từ PR #56 vào bản `week10_v1.1` thống nhất trên nhánh Dev 3 (PR #63); bản ghi cũ thiếu `route` vẫn hợp lệ. |
| `AskResponse.session_id`, stage `session` | khi FR7.2 | Dự kiến | |
| Endpoint liệt kê, lấy, xóa phiên | khi FR7.5 | Proposed | SRS 2.1.3, chờ D-14. |
| `ErrorCode` thêm `RATE_LIMITED` (HTTP 429) | khi NFR3.2 | Dự kiến | |
| Nhóm 1 Summarization: `ParsedDocument`, `SectionedDocument`, `ContextPlan` (`schemas/models.py`) | `week12_v1.0` | Có trên nhánh legal | `schemas/models.py`, `schemas/generated/`, `test/summarization/test_schema_contract_audit.py`; chưa khẳng định merge testing. Consumers ở `summarization/`, `orchestration/summarization_service.py`, API/UI. |
| Nhóm 2 Summarization: `FactLedger`, `StructuredSummary`, `VerificationReport` (`schemas/models.py`) | `week12_v1.0` | Có trên nhánh legal | `schemas/models.py`, `schemas/generated/`, `test/summarization/test_schema_contract_audit.py`; chưa khẳng định merge testing. Consumers ở `summarization/`, `orchestration/summarization_service.py`, API/UI. |
| Nhóm 3 Summarization: `SummarizationResponse`, mở rộng `ErrorCode` (`UNSUPPORTED_FILE_TYPE`, `FILE_TOO_LARGE`, `EMPTY_DOCUMENT`, `DOCUMENT_PARSE_FAILED`, `OCR_REQUIRED`, `UNSUPPORTED_DOCUMENT_TYPE`, `DECISION_NOT_FOUND`, `DOCUMENT_LIMIT_EXCEEDED`, `SUMMARY_GENERATION_FAILED`, `SUMMARY_QA_FAILED`) & `EventStage` (`summarization_*`) trong `schemas/models.py` | `week12_v1.0` | Có trên nhánh legal | `schemas/models.py`, `schemas/generated/`, `test/summarization/test_schema_contract_audit.py`; chưa khẳng định merge testing. Consumers ở `summarization/`, `orchestration/summarization_service.py`, API/UI. |

Hành vi của PR #55 cần khớp SRS 5.3.4 trước khi merge: sai API key trả 401 (đang 403); từ chối của Confidence Filter trả `grounding_status = NOT_RUN` (đang `ABSTAIN`). Lớp API cần kiểm tra giới hạn 2.000 ký tự trước pipeline (FR1.7) và trả body `ApiError` cho 401/422, gồm cả lỗi validation của FastAPI (IR2.1-AC2, IR2.2-AC1); các AC này chưa được xác nhận trên ảnh chụp `testing`. Bảng mã chi tiết → `error_code` (SRS 5.3.5) xếp `LLM_OUTPUT_TRUNCATED` và `LLM_OUTPUT_RAW_TEXT` vào `JSON_INVALID`; PR #55 đang xếp hai mã này vào `GROUNDING_FAIL`.

## FR1. Định tuyến

| Mã | Trạng thái | Bằng chứng | Ghi chú |
| --- | --- | --- | --- |
| FR1.1 | Một phần | `test/agent/test_rule_router.py`, `test/test_smoke_rule_router.py` | Router chạy độc lập; v3 đang ở PR #46. |
| FR1.2 | Một phần | `test/agent/test_rule_router.py` | Router trả `GENERAL_CHAT`; chưa có General Chat Responder. |
| FR1.3 | Có | `test/agent/test_rule_router.py` (AC1), `test/agent/test_router_v6_scope.py` (AC2), [báo cáo Router v6 trên Dev v2](../reports/router_v6/router_v6_dev_v2.md) | Cập nhật 07/12/2026 theo SRS 2.4.0, Router v6 (D-21). AC2: 0/300 câu Dev v2 Positive bị chặn (giới hạn 15). Test v2 official: router chặn 5/150 câu Positive (tham khảo, [Test v2 official](../reports/benchmark_v2/test_v2_official/README.md)). |
| FR1.4 | Có | `test/agent/test_router_v6_scope.py`, `test/api/test_error_mapping.py` (AC1), `test/orchestration/test_legal_scope_messages.py` (AC2), [báo cáo FR1.4-AC3](../reports/router_v6/fr1_4_ac3_dev_v2_conf_v3.md) | Cập nhật 07/12/2026. AC3: 19/20 câu `legal_out_of_scope` của Dev v2 Negative bị từ chối trước Generation (router 11, Confidence Filter 8; cần ≥ 18; như nhau với ngưỡng `conf_v2` và `conf_v3` đang dùng), commit `6dfae4b`. Test v2 official: 19/20 (router 7, Confidence Filter 12). |
| FR1.5 | Một phần | như trên | Như trên. |
| FR1.6 | Một phần | như trên | Như trên. |
| FR1.7 | Một phần | `test/agent/test_rule_router.py`, `test/evaluation/test_run_rag_batch.py` | Chưa có giới hạn độ dài; API cần kiểm tra trước pipeline, kiểm thử biên 2.000/2.001 ký tự và body `ApiError` 422 (AC1–AC2). |
| FR1.8 | Một phần | [Audit v6](../reports/week12/router_holdout_similarity.md), `scripts/audit_router_holdout_similarity.py` | Một cặp (`W16RH_011`) chờ review độc lập. Bằng chứng freeze trước lượt v6 lịch sử chưa đầy đủ. |
| FR1.9 | Chưa | — | Orchestrator gọi router ở PR #55, chưa merge. |

## FR2. Lọc trước và truy xuất

| Mã | Trạng thái | Bằng chứng | Ghi chú |
| --- | --- | --- | --- |
| FR2.1 | Một phần | `test/orchestration/test_ask_service.py` (`FR2.1-AC1`–`AC3`) | AC1–AC3 kiểm ngày và nhãn nguồn (`query_text`/`user_input`/`system_today`) qua AskService; đã đồng bộ trên nền `testing`. |
| FR2.2 | Chưa | — | Metadata có sẵn trong chunk (`document_number`, `document_type`, `issuing_body`, `issue_date`). |
| FR2.3 | Chưa | — | |
| FR2.4 | Một phần | `test/test_e1_temporal_retrieval.py`, `test/test_provision_periods.py`, `test/test_retrieval_filter_conformance.py` (`FR2.4-AC4`) | AC4 có marker và fixture đối chiếu Elasticsearch (giả lập DSL), Qdrant và precomputed; chưa chứng minh ES live. |
| FR2.5 | Có | `test/test_bm25_retrieval.py` | |
| FR2.6 | Có | `test/test_dense_retriever.py` | |
| FR2.7 | Có | `test/test_hybrid_retriever.py` | `retrieval_top_k = 50`, `rrf_k = 60`. |
| FR2.8 | Một phần | `test/test_reranker.py` | Reranker đang giữ Top-5 (`rerank_top_k = 5`), sơ đồ là Top-10 (D-04). Một tham số dùng cho cả số đầu ra reranker và `max_evidence`; `reranking/config.yaml` bị khóa trong manifest Test. D-13 (Tech Lead duyệt 24/11/2026) giữ cách này; Top-10 làm cùng MMR (FR3.2). |
| FR2.9 | Chưa | — | |
| FR2.10 | Có | `test/orchestration/test_evidence_index_mapping.py`, `test/test_precompute_test30_retrieval.py`, [receipt Test30](../reports/week12/test30/dev4_acceptance.json) | Producer và consumer đã kiểm đủ 30×50, ID/ngày/hash/config; Dev 5 đã sử dụng. Chờ owner contract xác nhận nghiệm thu, không suy ra điểm chất lượng. |
| FR2.11 | Một phần | `test/orchestration/test_evidence_index_mapping.py`, `test/test_retrieval_adapter.py` (`FR2.11-AC1`), [receipt Test30](../reports/week12/test30/dev4_acceptance.json) | Code/test hiện hành có version, candidates 7 trường và filters. Trace B đã lưu thiếu version/filter ở 30/30 bản ghi và metadata ở 150/150 candidate; chưa dùng lượt này để đóng AC1. Giữ nguyên raw, chờ owner kiểm nhận giới hạn. |

## FR3. Ngưỡng tin cậy và làm rõ

| Mã | Trạng thái | Bằng chứng | Ghi chú |
| --- | --- | --- | --- |
| FR3.1 | Một phần | `test/test_confidence.py`, `test/orchestration/test_grounding_gate.py` | Phần ngưỡng (GĐ1) có; LLM Judge (GĐ3) chưa. |
| FR3.2 | Chưa | — | Chưa có MMR. |
| FR3.3 | Có | `test/orchestration/test_record_abstention_latency.py` | Mã chi tiết `EMPTY_RETRIEVAL` → `error_code = RETRIEVAL_EMPTY` (SRS 5.3.5). Code đã từ chối như câu chữ 2.1.2. |
| FR3.4 | Một phần | `test/orchestration/test_clarification.py`, `test/orchestration/test_ask_service.py`, `test/generation/test_missing_facts_config.py`, `test/generation/test_prompt_v1_4.py`, `test/model_gateway/test_structured_output.py`, `test/api/test_error_mapping.py` | AC3, AC4 có test. Prompt B `v1.4` (06/12/2026) dùng danh mục đóng `configs/missing_facts_taxonomy_v1_1.yaml` (14 mã, G1–G3); gateway lọc theo taxonomy của đúng phiên bản prompt. AC1, AC2 (BO-04) đo trên Test v2 official (06/12/2026, `v1.4`): thiếu dữ kiện được hỏi lại 4/15, chưa đạt 70% ([Test v2 official](../reports/benchmark_v2/test_v2_official/README.md)); Dev v2 Negative với `v1.4` (07/12/2026): 1/15 ([BO-04 Dev v2](../reports/sprint14/bo04_dev_v2_prompt_v1_4.md); `qwen2.5:7b` trả lời kèm các trường hợp thay vì hỏi lại). AC5: runner Test v2 ghi `refusal_source` theo nhóm (có trong kết quả official). |
| FR3.5 | Chưa | — | |
| FR3.6 | Có | `test/orchestration/test_grounding_gate.py` | Thông báo làm rõ cố định. |
| FR3.7 | Có | `test/test_calibrate_confidence_threshold.py`; báo cáo calibration | |

## FR4. Sinh câu trả lời có trích dẫn

| Mã | Trạng thái | Bằng chứng | Ghi chú |
| --- | --- | --- | --- |
| FR4.1 | Một phần | `test/test_pipeline_context.py`, `test/orchestration/test_evidence_index_mapping.py` (`FR4.1-AC2`) | AC2 đã kiểm tra fallback chunk con, cảnh báo, đếm và ghi `missing_chunk_ids` trong `retrieval_trace.parent_context` cho cả đường upstream và trong RAG. |
| FR4.2 | Có | `test/orchestration/test_evidence_index_mapping.py`, `test/schema_test.py` | |
| FR4.3 | Một phần | `test/generation/test_prompt_builder.py`, `test/frontend/test_evidence_panel.py` (`FR4.3-AC2`) | AC2 dùng chung `classify_effectivity_at` giữa `prompt_builder` và `evidence_panel` (kèm hiển thị khoảng ngày hiệu lực); còn chờ chạy live. |
| FR4.4 | Có | `test/test_p45_prompt_gateway.py`, `test/test_dev3_sprint9_contracts_prompt_gateway.py`, `test/generation/test_prompt_builder.py`, `test/generation/test_prompt_v1_4.py`, `test/schemas/test_contracts.py` | Prompt official `v1.4_controlled_rag` (06/12/2026, D-21 mục 4.2): bỏ quy tắc phạm vi chỉ HNGĐ, quy tắc hỏi lại mới, danh mục `missing_facts_v1.1`. `v1.2`, `v1.3` giữ nguyên hash để tái lập kết quả cũ. |
| FR4.5 | Có | `test/orchestration/test_evidence_index_mapping.py`, `test/orchestration/test_grounding_gate.py`, `test/generation/test_prompt_builder.py` | |
| FR4.6 | Có | `test/test_p45_prompt_gateway.py`, `test/generation/test_prompt_builder.py` | Hash ở `retrieval_trace.prompt_sha256`; thêm `verify_prompt_template_integrity` chặn sửa template không tăng version (`AC2`). |
| FR4.7 | Có | `test/orchestration/test_evidence_index_mapping.py`, `test/schemas/test_contracts.py` | AC1 và `EvidenceItem.point_ref` (`week10_v1.1`, AC2) đã có trong contract; hiển thị trên UI chờ IR1.4. |

## FR5. Grounding Gate và từ chối

| Mã | Trạng thái | Bằng chứng | Ghi chú |
| --- | --- | --- | --- |
| FR5.1 | Có | `test/orchestration/test_grounding_gate.py` | Gateway gọi không stream; bản nháp chỉ phát sau Gate. |
| FR5.2 | Có | `test/grounding/test_citation_validator.py`, `test/orchestration/test_grounding_gate.py`, `test/orchestration/test_record_abstention_latency.py` | |
| FR5.3 | Chưa | — | |
| FR5.4 | Một phần | `test/orchestration/test_grounding_gate.py` | Citations Map có; Evidence Panel chưa. |
| FR5.5 | Có | `test/orchestration/test_grounding_gate.py` | |
| FR5.6 | Chưa | — | |
| FR5.7 | Một phần | `test/orchestration/test_record_abstention_latency.py` | Code khớp câu chữ 2.1.2; nguồn `router` chưa dùng vì router chưa nối vào pipeline. |
| FR5.8 | Một phần | `test/orchestration/test_grounding_gate.py` | Nhánh xã giao và API chưa có. |

## FR6. Model Gateway

| Mã | Trạng thái | Bằng chứng | Ghi chú |
| --- | --- | --- | --- |
| FR6.1 | Một phần | `model_gateway/llm_gateway.py`, `parser/test_cleaner.py`, `test/evaluation/test_run_rag_batch.py` (`FR6.1-AC1`) | AC1 định tuyến Ollama preflight/warm-up và vision OCR qua `model_gateway/llm_gateway.py` (kèm bọc `GatewayExecutionError` & timeout); chưa có giao diện OpenAI-compatible. |
| FR6.2 | Có | `model_gateway/config/local_qwen.yaml`, `test/model_gateway/test_structured_output.py` | Khóa đủ 12 trường bắt buộc (gồm `config_version`) và kiểm tra kiểu khi khởi tạo Gateway (`AC1`). |
| FR6.3 | Chưa | — | `fallback_locked = true`. |
| FR6.4 | Có | `model_gateway/llm_gateway.py`, `test/model_gateway/test_structured_output.py`, `test/api/test_error_mapping.py` | Gateway phân loại chuẩn `LLM_UNAVAILABLE` (502/503) / `LLM_TIMEOUT` (504/ConnectTimeout) và `INTERNAL_ERROR` (HTTP 4xx/500) (`FR6.4-AC1`); API map 503/504/500 tương ứng. |
| FR6.5 | Chưa | — | |
| FR6.6 | Có | `test/test_p45_prompt_gateway.py`, `test/model_gateway/test_structured_output.py`, `test/model_gateway/test_run_metadata.py` | Giữ `None` khi thiếu token/duration (`AC2`). |
| FR6.7 | Có | Manifest các lượt official | |
| FR6.8 | Có | Manifest (`provider: ollama`) | |

## FR7. Phiên và lịch sử

| Mã | Trạng thái | Ghi chú |
| --- | --- | --- |
| FR7.1–FR7.4 | Chưa | Batch có `query_id`; `AskRequest` nhận `session_id` nhưng chưa có session; `AskResponse.session_id` để sau (SRS mục 5.6). |
| FR7.5 | Chưa | `Proposed` ở SRS 2.1.3, chờ D-14; chưa tính vào tổng 113. |

## FR8. Knowledge Base

| Mã | Trạng thái | Bằng chứng | Ghi chú |
| --- | --- | --- | --- |
| FR8.1 | Có | `data/reference/document_versions.json` (28/28 có `source_url`) | |
| FR8.2 | Có | `parser/extracted_texts_qwen/` (28 file) | Bóc tách ngoại tuyến. |
| FR8.3 | Có | `parser/test_parser.py`, `test/test_chunking.py` | |
| FR8.4 | Có | `test/test_chunking.py` | `seg_text` cho BM25, `embed_text_raw` cho dense. |
| FR8.5 | Có | `test/test_chunking.py` | 2.322 child chunk. |
| FR8.6 | Có | `test/schema_test.py` | |
| FR8.7 | Có | `test/test_provision_periods.py`; `data/reference/provision_periods.json` | |
| FR8.8 | Có | `test/test_bm25_retrieval.py`, `test/test_dense_retriever.py` | |
| FR8.9 | Một phần | Manifest (`corpus_sha256`) | Cập nhật thủ công; chưa có cache để xóa. |
| FR8.10 | Chưa | — | |

## FR9. Đánh giá và giám sát

| Mã | Trạng thái | Bằng chứng | Ghi chú |
| --- | --- | --- | --- |
| FR9.1 | Có | `evaluation/results/*_metrics.json`, `docs/baseline_report.md`, `scripts/score_test_v2_retrieval_from_log.py`, `test/scripts/test_score_test_v2_retrieval_from_log.py`, `scripts/analyze_test_v2_retrieval_errors.py`, `test/scripts/test_analyze_test_v2_retrieval_errors.py` | Test v2 official (07/12/2026): Recall@5 và MRR@5 ghi rõ stage (sau rerank; sau Confidence Filter + MMR) và đơn vị (Điều); phân tích lỗi truy hồi ở báo cáo Test v2, mục "Phân tích lỗi truy hồi". |
| FR9.2 | Có | `evaluation/results/metrics_A_B_results/` | |
| FR9.3 | Một phần | như trên | Faithfulness theo rubric chưa chấm. |
| FR9.4 | Một phần | như trên | Chưa có thời gian tới byte đầu tiên. |
| FR9.5 | Một phần | `evaluation/metric_definitions_v1.md` | Legal Correctness, Hallucination chờ chấm mù. |
| FR9.6 | BLOCKED — chờ chấm độc lập | [Handoff Test30](../reports/week12/dev4_handoff.md), [quy trình sinh phiếu v2 và thu hồi v1](../reports/week12/test30_blind_scoring.md) | Gói v1/điểm AI đã lộ nhãn, đã gỡ khỏi cây file PR; không dùng nghiệm thu. Script v2 không có structured Citations, kiểm CSV/XLSX và giữ key/packet ngoài Git. Chờ điều phối viên độc lập sinh seed mới, rubric được duyệt, hai phiếu người thật khóa điểm và tổng hợp/Kappa. Không tự điền sign-off. |
| FR9.7 | Có | `test/evaluation/test_dev30_no_test_leakage.py`, `test/test_freeze_safety.py` | |
| FR9.8 | Có | `test/evaluation/test_run_rag_batch.py` | |
| FR9.9 | Chưa | — | `LogEvent` có trong contract (9 stage, `confidence` ở `week10_v1.1`); chưa có `monitoring/` trên `testing`. |
| FR9.10 | Chưa | — | |
| FR9.11 | Chưa | — | |

## Ánh xạ BRD → SRS (Phân hệ Tóm tắt bản án)

| Mã BRD | Nội dung ngắn | Mã SRS ánh xạ | Ghi chú kiểm chứng |
| --- | --- | --- | --- |
| BO-JS-01 | Tự động hóa tóm tắt bản án qua API & Streamlit UI, không hồi quy Q&A | FR10.1, FR10.8 | `POST /api/v1/summarize`, tab Streamlit, CI hồi quy Q&A |
| BO-JS-02 | Giảm ≥ 40% thời gian trích xuất 5 nhóm thông tin cốt lõi | FR10.5, FR10.8 | Usability Test so sánh bản tóm tắt 5 trường với toàn văn |
| BO-JS-03 | Factual Accuracy (Atomic Claim Precision) ≥ 90% kèm Acceptance Rate | FR10.4, FR10.5, FR10.6, NFR10.1 | Đo trên Test 20 bản án freeze |
| BO-JS-04 | Critical-fact Omission Rate < 10% | FR10.4, FR10.6, NFR10.1 | Đo trên Test 20 bản án freeze |
| BO-JS-05 | Expert Quality Score ≥ 4,0 / 5,0 (không đạt nếu sai/thiếu quyết định chính) | FR10.5, FR10.6, NFR10.1 | Chấm chuyên môn trên 20 bản án Test |
| BO-JS-06 | Decision Accuracy = 100% và Decision Coverage = 100% | FR10.2, FR10.6, FR10.7, NFR10.1 | Bảo vệ `DECISION`, `Decision Inventory`, `ReleaseGate` |
| BO-JS-07 | 100% mục `PRESENT` có `source_refs` đúng tới `paragraph_id` gốc | FR10.1, FR10.4, FR10.5, FR10.6 | Kiểm tra tất cả `PASS`/`PASS_WITH_WARNINGS` |
| BO-JS-08 | 0 rò rỉ PII/nội dung bản án trong log; 100% test Q&A PASS | FR10.8, NFR10.2, NFR10.3 | Bộ test che PII & CI Q&A |
| BR-JS-09 | Không lưu tệp mặc định, không log PII; ẩn danh hóa PII 30 bản án benchmark | FR10.1, NFR10.3 | Kiểm tra `data/judgment_benchmark/` & log JSONL |
| BR-JS-11 | Khóa ranh giới Dev (10) / Test (20) bằng SHA-256; cấm dùng output LLM thô làm ground truth / tune trên Test | NFR10.1, NFR10.4 | Manifest `dataset_sha256` & test chống rò rỉ |

## FR10. Tóm tắt bản án pháp luật

| Mã | Trạng thái | Bằng chứng | Ghi chú |
| --- | --- | --- | --- |
| FR10.1 | Một phần | `summarization/parser.py`; `test/summarization/test_pipeline.py`, `test_review_regressions.py` | PDF text/TXT UTF-8/BOM, hashes/NFC/offsets, scan/logo và limits có test. Còn PDF Dev thực tế/read order/coverage, review dữ liệu và merge. |
| FR10.2 | Một phần | `summarization/section_identifier.py`; fallback/heading/protected-decision regressions | Rule-first và bounded fallback có code/test; không xóa DECISION đã bảo vệ. Còn độ chính xác phân đoạn trên Dev thật. |
| FR10.3 | Một phần | `summarization/context_planner.py`, `runtime.py`; regression markers FR10.3-AC1/AC2/AC3 | Tính cả JSON metadata/escaping, chung source envelope extract/inventory; test coverage/context/calls cap. Còn tokenizer/server context và LONG_PATH live ở SHA cuối. |
| FR10.4 | Một phần | `orchestration/summarization_service.py`, `schemas/models.py`, profile family_judgment_v1; pipeline/routing regressions | Batch extraction + ledger có assertion_type/importance/source refs, ID riêng. Còn đo giữ phủ định/điều kiện/mâu thuẫn và gold thật; không có module fact_extractor riêng. |
| FR10.5 | Một phần | `summarization/field_routing.py`, `generation/prompts/summarization/judgment_summary_v2.md`; schema audit/routing tests | Năm trường, định tuyến ledger/section, anyOf tự đủ; giữ v1 cho provenance. Có ghi nhận smoke ngắn PASS lịch sử; cần live lại SHA bàn giao và chấm chất lượng. |
| FR10.6 | Một phần | `summarization/checklist_qa.py`, `orchestration/summarization_service.py`; semantic/coverage/contradiction regressions | Deterministic QA, inventory độc lập và fail-closed có test synthetic. Còn mutation verifier thật, false positives/misses, source validity, DA/DC trên gold. |
| FR10.7 | Một phần | `summarization/release_gate.py`; test_gate/test_pipeline, repair/reverify regressions, API tests | Gate chặn draft, repair <=1 đúng scope, kiểm lại QA; lỗi hạ tầng giữ nguyên. Còn live repair/reverify và fault ở SHA cuối. |
| FR10.8 | Một phần | `api/routes/summarize.py`, `api/openapi.json`, `frontend/components/summary_panel.py`; API và frontend tests | Auth/multipart/error/5 trường/source panel/slot riêng có test. Còn API/UI live, đo tài nguyên chung, CI/review/merge. Fake Q&A không chứng minh GPU concurrency. |

## IR. Giao diện

| Mã | Trạng thái | Ghi chú |
| --- | --- | --- |
| IR1.1–IR1.7 | Chưa | UI Streamlit ở PR #51 (`sprint10/UI`), chưa merge. |
| IR1.8 | Chưa | `Proposed` ở SRS 2.1.3, chờ D-14; chưa tính vào tổng 113. |
| IR2.1–IR2.5 | Chưa | `AskRequest`/`AskResponse` có (`test/schemas/test_contracts.py`); `api/` ở PR #55, chưa merge. |
| IR3.1 | Chưa | Chưa có `scripts/run_rag_cli.py`. |
| IR3.2 | Có | `scripts/run_rag_batch.py`, `test/evaluation/test_run_rag_batch.py` |
| IR4.1 | Một phần | `orchestration/rag_pipeline.py` inject nguồn ứng viên và generator; model contract chung ở `schemas/models.py`; router, validator, logger chưa qua interface. |

## NFR

| Mã | Trạng thái | Bằng chứng | Ghi chú |
| --- | --- | --- | --- |
| NFR1.1 | Chưa | — | Chờ chấm mù. |
| NFR1.2 | Có | `docs/baseline_report.md` | |
| NFR1.3 | Có | `test/orchestration/test_record_abstention_latency.py` | |
| NFR2.1 | Chưa | — | Cần SSE. |
| NFR2.2 | Có | [Đo cache qua API live](../reports/sprint14/cache_dev.md), `reports/sprint14/live_dev_20261204/cache_hit_paced/cache_latency.json` | Dev30 hỏi hai lần qua API live (04/12/2026, Corpus v1, cache bộ nhớ): p95 phía client của lượt hai 95 ms (< 200 ms), 30/30 câu giữ đúng trạng thái lượt đầu. Đo trên máy dev, chưa đo lại trên Corpus v3. |
| NFR2.3 | Một phần | `results_metrics.json`, `model_gateway/run_metadata.py`, `test/model_gateway/test_run_metadata.py` | Manifest validator đã bắt buộc `hardware.{os,cpu,gpu,vram}`; các manifest lịch sử cũ chỉ có `platform`, chờ lượt đo mới trên máy tham chiếu. |
| NFR3.1 | Chưa | — | |
| NFR3.2 | Chưa | — | |
| NFR3.3 | Một phần | `.github/workflows/tests.yml`, `.gitleaks.toml` | AC1: workflow pin cứng SHA-256 `gitleaks v8.24.2`, quét snapshot và tự kiểm mẫu token giả; chờ GitHub Actions xác nhận trên PR. |
| NFR3.4 | Một phần | `test/monitoring/test_structured_logger.py`, `test/api/test_logging_integration.py`, `docs/privacy/logging_policy.md` | AC1 đã kiểm che PII/API key trong log JSONL và ghi rõ giới hạn masking; còn phần dữ liệu/log ngoài pipeline RAG. |
| NFR3.5 | Chưa | — | |
| NFR4.1 | Có | `model_gateway/run_metadata.py`, `test/model_gateway/test_run_metadata.py` | Kiểm tra `working_tree_clean`, `temperature == 0`, cache tắt, fallback khóa khi `official=True`. |
| NFR4.2 | Có | `model_gateway/run_metadata.py`, `test/model_gateway/test_run_metadata.py` | Đã có `build_model_run_manifest` và `validate_run_manifest` kiểm đủ git/hashes/runtime/hardware (`os`, `cpu`, `gpu`, `vram`)/timestamps UTC. |
| NFR4.3 | Có | `model_gateway/run_metadata.py`, `test/model_gateway/test_run_metadata.py` | Bắt buộc SHA-256 cho `retrieval`, `rerank`, `model`, `threshold`. |
| NFR5.1 | Có | `test/test_dense_retriever.py`, `test/test_bm25_retrieval.py` | |
| NFR5.2 | Có | `deployment/qdrant/docker-compose.qdrant.yml` | |
| NFR6.1 | Có | `.github/workflows/tests.yml` | |
| NFR6.2 | Có | `scripts/check_req_markers.py`, `test/test_req_markers.py`, `.github/workflows/tests.yml` | CI quét toàn bộ `@pytest.mark.req(...)` đối chiếu SRS 2.3.0 và `docs/feature_specs/*.md` (290/290 marker hợp lệ, 0 AC trùng). |
| NFR6.3 | Một phần | `test/orchestration/conftest.py` | Router, logger chưa có mock interface. |
| NFR7.1 | Chưa | — | |
| NFR7.2 | Một phần | `test/monitoring/test_structured_logger.py` (`NFR7.2-AC1`), `docs/privacy/logging_policy.md` | AC1 kiểm tra log JSONL không lưu nội dung thô/PII và ghi rõ giới hạn pattern masking. |
| NFR7.3 | Chưa | — | |
| NFR8.1 | Chưa | — | |
| NFR10.1 | Một phần | `summarization/evaluation.py`; `test/summarization/test_manifest.py`, `test_cli.py` | Có metric/count/hard gate, failed docs vẫn trong mẫu số; chưa có 20 Test/gold/official/reviewer/usability. quality_target_met của evaluator không thay toàn bộ nghiệm thu. |
| NFR10.2 | Một phần | `summarization/runtime.py`, `config.py`; test_call_context_and_deadline_caps_fail_closed và gateway provenance tests | Có context/token/call/deadline caps và log an toàn; còn đo latency/tokens/RAM/VRAM/cold-warm/context reload trên máy Dev 2. |
| NFR10.3 | Một phần | Parser/API không lưu upload mặc định; test_release_live_interface_without_network_and_no_raw_logs và UI/API tests | Có kiểm không lộ raw sources trong log/draft synthetic. Còn ẩn danh/review đủ 30 bản, kiểm log/artifact và quyền sử dụng trên môi trường thật. |
| NFR10.4 | Một phần | `summarization/manifest.py`, task dispatch `model_gateway/run_metadata.py`, `scripts/run_judgment_summarization.py`; manifest/checker/CLI tests | Có preflight/official policy/hash/freeze/immutable run/checker/evaluator provenance. Còn clean pushed SHA/CI, approval thật, freeze và official A/B/C; không tự ký thay reviewer. |
