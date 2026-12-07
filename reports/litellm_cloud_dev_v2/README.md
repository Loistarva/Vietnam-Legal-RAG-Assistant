# Tầng cloud LiteLLM trên Dev v2 (07/12/2026)

Câu hỏi cần trả lời: API production/demo có nên sinh câu trả lời qua chuỗi **Gemini → Qwen 2.5 7B → Qwen 2.5 3B** (khối External Foundation Models trong `architecture/system_architecture.drawio`, FR6.3) thay vì gọi thẳng Qwen 7B không. Lượt official (Run B, Test v2) không đổi: luôn gọi thẳng Qwen (`FR6.3-AC5`). Chỉ đo trên Dev v2, không dùng Test (D-12).

## Cấu hình

- Proxy `configs/litellm_config_cloud.yaml`, client `configs/litellm_client_cloud.yaml`. Khi đo, hai file có sha256 `60fd44fa…` và `fe1f3ed1…`; sau đó chỉ sửa các dòng chú thích ở đầu file. LiteLLM 1.111.1 chạy ngoài Docker bằng `deployment/litellm/start_proxy.ps1` (`docs/operations/litellm_proxy.md`, mục "Tầng cloud").
- Tầng cloud: `gemini-3.5-flash-lite`, gói miễn phí Google AI Studio, `reasoning_effort: disable` (LiteLLM đặt mức thinking thấp nhất của Gemini 3). `temperature` bị bỏ (`drop_params`) vì LiteLLM không cho gửi tham số này tới Gemini 3.x; hai tầng Qwen giữ `temperature` 0.
- Prompt B `v1.4_controlled_rag` giữ nguyên, không viết lại cho Gemini. Client gửi `response_format` `json_schema`; Gemini trả đúng schema ở mọi lần gọi (0 lỗi parse).
- Pipeline: nhánh PR #98 tại `c5b7237` (Corpus v3 `4ae872b2…`, Router v6.1, thử lại khi điểm thấp, MMR λ 0.8, ngưỡng `conf_v3_20261204`, danh mục hỏi lại `missing_facts_v1.1`). Hai lượt Positive bắt đầu ở `38a1747`; giữa hai commit này, pipeline, gateway và các script đo không đổi.
- Máy: laptop 16 GB RAM, RTX 3050 Ti 4 GB. Qwen 7B qua Ollama, phần lớn chạy trên CPU khi đo.

## Cách đo

- **Positive (từng cặp):** đủ 103 câu chấm được ở cấp Khoản của Run B Dev v2 (`positive/ids_pool_run_b_scored.txt`, cùng tập với `reports/retrieval/mmr_dev_v2/run_b/ids_scored.txt` của #98). Chạy hai đợt trong ngày 07/12: 50 câu chọn ngẫu nhiên (seed 20261207), rồi 53 câu còn lại (cùng script, nối tiếp vào cùng file kết quả; code #98 tại `68768d2`, chỉ khác `c5b7237` ở runbook). Hai lượt dùng **cùng artifact Top-10 precomputed**, nên bằng chứng gửi cho model giống hệt nhau; chỉ đổi generator. Artifact này là bản của lần Run B ngày 05/12 (`artifact_sha256` `f5046ac3…`, commit `55436fd` của #98); lần chạy lại Run B ngày 06/12 dựng lại artifact (`cc1733ea…`), nên số Qwen ở đây không so thẳng với bảng Run B. Chấm bằng `evaluation.metrics.evaluate_answer_run` (Run B, BO-03). Script: `scripts/cloud_measure.py`, so sánh: `scripts/compare_measure.py`.
- **Negative:** đủ 60 câu Dev v2 Negative, retrieval live (Elasticsearch + Qdrant server, BGE-M3 trên CPU), runner BO-04 `scripts/run_dev_v2_negative_live.py` của #98. Lượt Qwen chạy runner nguyên bản; lượt cloud chỉ thay hàm dựng service để sinh qua proxy (`scripts/negative_cloud.py`). Hai lượt chạy trên cùng commit, cùng ngày.
- Lượt BO-04 ngày 06/12 (`reports/sprint14/bo04_dev_v2_20261207/`, 40/60) chạy trên code cũ hơn (Router v6, chưa có bước cắt vế), nên không dùng để so.
- Các script trong thư mục `scripts/` của báo cáo này là đúng bản đã sinh ra các số liệu dưới đây. Chạy với thư mục làm việc là bản checkout của #98 (cần Corpus v3, artifact precomputed của Run B Dev v2 và các script của #98).

## Kết quả

### Positive (103 câu, cùng bằng chứng)

| Chỉ số | Qwen 7B gọi thẳng | Chuỗi cloud |
|---|---:|---:|
| Gate PASS | 103/103 | 102/103 |
| Từ chối | 0 | 1 |
| Citation Recall | 0,790 | **0,838** |
| Citation Precision | 0,746 | **0,795** |
| Thời gian (trung vị / trung bình / tối đa) | 33,2 / 38,1 / 106,4 s | **1,4** / 3,7 / 73,5 s |
| Model trả lời | Qwen 7B: 103 | Gemini: 99, Qwen 7B (chuyển tầng): 4 |

- Recall theo từng câu: cloud **tăng ở 10 câu, giảm ở 0 câu**, bằng nhau ở 93 câu (`V2_DEV_POS_020`, `021`, `092`, `178`, `189`, `253`, `254`, `267`, `269`, `290`).
- Theo đợt: 50 câu đầu R 0,743 → 0,810; 53 câu sau R 0,833 → 0,865. Chênh lệch cùng chiều ở cả hai đợt.
- Chỉ tính 99 câu Gemini trả lời: Gemini R 0,842 / P 0,806; Qwen trên cùng 99 câu R 0,791 / P 0,757.
- Câu cloud bị từ chối: `V2_DEV_POS_062`. Gemini ghi số thứ tự bằng chứng không có trong danh sách, Grounding Gate chặn (`ANSWER_MARKER_NOT_IN_EVIDENCE_INDICES`); người dùng nhận câu từ chối thay cho câu trả lời. Scorer Run B vẫn chấm trích dẫn của model ở câu này (R 0,5, bằng Qwen) và đánh dấu `false_abstention`.
- Thời gian của Positive là thời gian sinh (retrieval đọc từ artifact). Bốn câu chậm của lượt cloud (46–74 s) là bốn câu chuyển xuống Qwen.

### Negative (60 câu, BO-04)

| Nhóm (chỉ tiêu) | Qwen 7B gọi thẳng | Chuỗi cloud |
|---|---:|---:|
| Ngoài phạm vi (≥ 0,90) | 19/20 | 20/20 |
| Không có căn cứ (≥ 0,80) | 19/25 | 19/25 |
| Thiếu dữ kiện, hỏi lại (≥ 0,70) | 1/15 | 8/15 |
| Tổng đúng | 39/60 | 47/60 |
| Nguồn từ chối | router 11, Confidence Filter 21, model 7 | router 11, Confidence Filter 21, Gate 5, model 3 |
| Thời gian p50 / p95 | 2,4 / 79,0 s | 2,7 / 5,3 s |

So từng cặp: đúng ở cả hai 38 câu, chỉ cloud đúng 9 câu, chỉ Qwen đúng 1 câu, sai ở cả hai 12 câu.

- **Hỏi lại khi thiếu dữ kiện:** Gemini hỏi lại ở 8/15 câu; Qwen chỉ hỏi lại 1/15 câu, các câu còn lại trả lời kèm "nếu… thì…" (cùng lỗi đã ghi ở `reports/sprint14/bo04_dev_v2_prompt_v1_4.md`). Bảy câu cloud sửa được: `V2_DEV_NEG_006`, `009`, `032`, `033`, `034`, `039`, `040`. Nhóm này vẫn dưới chỉ tiêu 0,70.
- `V2_DEV_NEG_022` (ngoài phạm vi): Qwen trả lời, Gemini từ chối. `V2_DEV_NEG_010`: Qwen `LLM_TIMEOUT` (Qwen chạy phần lớn trên CPU), Gemini từ chối đúng.
- **Câu cloud sai mà Qwen đúng:** `V2_DEV_NEG_014` (tiền đề sai "người vợ mặc nhiên được một nửa tiền thưởng"). Gemini trả SUCCESS, Gate PASS, nhưng câu trả lời **bác bỏ tiền đề**: "không có nội dung nào khẳng định…", rồi trích đúng phần án lệ nói ngược lại. `V2_DEV_NEG_055` sai ở cả hai: Qwen hỏi lại; Gemini nói không có án lệ nào đặt ra quy tắc 365 ngày và nêu Điều 65. Theo chính sách BO-04, nhóm này phải trả ABSTAIN, nên hai câu vẫn tính là sai.
- Nhóm không có căn cứ bằng nhau (19/25) nhưng khác đường từ chối: Qwen tự từ chối 7 câu; Gemini tự từ chối 2 câu, còn 5 câu Gemini trả lời thì Grounding Gate chặn (`MISSING_CITATIONS`).
- Thời gian p95 giảm từ 79,0 s xuống 5,3 s. p50 gần bằng nhau vì một nửa số câu bị router hoặc Confidence Filter từ chối trước khi gọi model.

### Chạy thử demo qua API

API chạy từ bản checkout #98 (`c5b7237`), nối proxy bằng ba biến `LEGAL_RAG_LITELLM_*`; 12 câu demo của runbook #98 và 3 câu lắt léo (`demo_dry_run_cloud_api.jsonl`, script `scripts/demo_dry_run.py`).

- Câu làm nóng `V2_DEV_POS_011` mất 26 s (nạp BGE-M3 và reranker). Sau đó mỗi câu **2,3–4,5 s**; lượt chạy thử ngày 07/12 với Qwen gọi thẳng mất 24–43 s.
- 11/12 câu đúng trạng thái kỳ vọng của runbook. Câu 7 `V2_DEV_NEG_006` hỏi lại (với Qwen, câu này không ổn định). Câu 12 `V2_DEV_NEG_014` thành SUCCESS và bác bỏ tiền đề, như ở lượt Negative.
- Câu lắt léo "ly hôn thuận tình… còn Sơn Tùng là ai": SUCCESS, trích Luật HNGĐ Điều 55, kèm dòng báo phần bị bỏ.

### Chuyển tầng

- Trong 152 câu có gọi model của lượt cloud (103 Positive, 49 Negative), 5 câu Gemini lỗi và proxy chuyển sang Qwen 7B; câu trả lời vẫn đúng định dạng và mang `fallback_status = "fallback"`. Log proxy ở mức mặc định không ghi lý do; hai nguyên nhân có thể là 503 quá tải và 429 hết hạn mức, cả hai đều là lỗi tạm thời phía Google.
- Kiểm chủ động: proxy thứ hai với key Gemini giả → câu trả lời do `ollama_chat/qwen2.5:7b` sinh, `fallback_status = "fallback"`, prompt vẫn được che PII.

## Quyết định (Dev 5, tech lead, 07/12/2026)

**Đưa tầng cloud vào dự án, dưới dạng cấu hình tùy chọn cho API production và demo. Qwen local vẫn là phương pháp chính để đánh giá, đồng thời là tầng dự phòng offline.**

- Gemini tốt hơn hoặc bằng Qwen ở các chỉ số chính: trên 103 câu Positive, Citation Recall +0,048 (10 câu tăng, 0 câu giảm), Precision +0,049; BO-04 tổng 47/60 so với 39/60. Đổi lại Gate PASS 102/103 so với 103/103: một câu Gemini ghi sai số thứ tự bằng chứng và bị Gate chặn, tức là từ chối chứ không trả lời sai. Câu Negative cloud sai mà Qwen đúng là câu nó bác bỏ tiền đề bằng trích dẫn chứ không trả lời sai luật. Mỗi câu nhanh hơn 10–25 lần, nên demo không còn phải chờ 40–60 s.
- **Không viết lại prompt.** Prompt B v1.4 và JSON schema hiện tại chạy đúng với Gemini: không câu nào lỗi parse JSON. Viết prompt riêng cho cloud sẽ tạo hai phiên bản prompt cần giữ đồng bộ, mà chưa có lỗi nào cần sửa.
- **Số liệu official không đổi.** Run B và Test v2 vẫn đo bằng Qwen gọi thẳng (`FR6.3-AC5`); mọi so sánh với Gold giữ cùng một model. Báo cáo cuối phải ghi: demo dùng chuỗi Gemini → Qwen 7B → Qwen 3B, còn số liệu official là của Qwen 7B.
- **Mặc định không đổi.** Thiếu `LEGAL_RAG_LITELLM_URL` thì API vẫn gọi thẳng Qwen như trước; tầng cloud chỉ bật khi đặt ba biến `LEGAL_RAG_LITELLM_*` và chạy proxy.
- **FR6.7:** tech lead duyệt gửi prompt (đã che PII) ra Google cho demo và production thử nghiệm. Không dùng tầng cloud cho dữ liệu thật của người dùng khi chưa chuyển sang gói trả phí có cam kết không dùng dữ liệu để huấn luyện.

## Giới hạn

- Mỗi bên chạy một lần. Qwen 7B đổi trích dẫn ở khoảng 4/62 câu giữa hai lần chạy giống hệt nhau (`reports/retrieval/mmr_dev_v2/run_b/README.md` của #98); tầng Gemini không cố định được `temperature`, nên cũng dao động.
- Gói miễn phí không cam kết hạn mức hay độ sẵn sàng. Ngày 07/12, `gemini-3.5-flash` và `gemini-3.8-flash` báo 503 quá tải; key mới không còn dùng được `gemini-2.5-flash`.
- Dữ liệu gửi lên gói miễn phí có thể được Google dùng để cải thiện sản phẩm. Prompt được che email, số điện thoại, số CCCD trước khi gửi (FR6.7), nhưng phần còn lại của câu hỏi vẫn đi ra ngoài.
- Header `x-litellm-response-cost` ghi giá niêm yết của Gemini; gói miễn phí không tính tiền.
- Positive chỉ gồm câu có Gold cấp Khoản (cùng phạm vi chấm với Run B Dev v2).
- Câu hỏi tuổi kết hôn ("Nam bao nhiêu tuổi được kết hôn…") lấy được bằng chứng `022000nqhdtp_art_0_clause_2`: Nghị quyết 02/2000/NQ-HĐTP, hướng dẫn Luật HNGĐ 2000 ("nam đã bước sang tuổi hai mươi"). Gemini, cũng như Qwen ngày 07/12, chép lại ý này: "không bắt buộc nam phải từ đủ hai mươi tuổi", trái với Điều 8 khoản 1 Luật HNGĐ 2014. Lỗi nằm ở hiệu lực của bằng chứng trong Corpus v3, không phải ở model. Đã sửa ở release `corpus_20261207_0490d2d4744a` (PR #98): trên kho mới, các câu này trả lời đúng với chuỗi cloud.
- `git_dirty_paths` trong manifest của hai lượt Negative liệt kê các file của PR này. Lúc chạy, chúng nằm trong cùng cây làm việc với #98; lượt Qwen không đọc file nào trong số đó.
