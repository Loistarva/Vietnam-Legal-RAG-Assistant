# Hiệu chỉnh ngưỡng tin cậy trên Dev v2 — `conf_v3_20261204`

Owner: Dev 5. Người duyệt: Tech Lead. Ngày chạy: 04/12/2026 (Đợt 4 GĐ3, việc W4-6) trên Gold Dev v2 nháp; **chạy lại 06/12/2026 trên Gold Dev v2 đã duyệt** (`53fa551`, báo cáo rà soát ở [reports/benchmark_v2/dev_v2_gold_review/README.md](../benchmark_v2/dev_v2_gold_review/README.md)). Thay cho bản trên Corpus v1 [confidence_threshold_dev_calibration.md](confidence_threshold_dev_calibration.md) (`conf_v1_20261109`, giữ ở `conf_v2_20261201`).

**Đề xuất, chưa áp dụng.** Giá trị mới nằm ở [reranking/proposed/confidence_conf_v3_20261204.yaml](../../reranking/proposed/confidence_conf_v3_20261204.yaml); cấu hình chạy [reranking/confidence.yaml](../../reranking/confidence.yaml) giữ `conf_v2_20261201` đến PR activate Corpus v3 (W4-8). Lần chạy lại trên Gold đã duyệt cho cùng kết luận (mục "So với lần 04/12"), nên giữ nguyên `threshold_config_version = conf_v3_20261204`.

| Khoá | Cũ (`conf_v2_20261201`) | Mới (`conf_v3_20261204`) |
| --- | --- | --- |
| `min_top1_score` | 0.5 | **0.3** |
| `min_evidence_score` | 0.1 | 0.1 (giữ) |

## Dữ liệu (chỉ Dev v2, không đọc Test v2)

Theo SRS 2.4.0 D-22, tham số GĐ3 trên Corpus v3 chọn trên Dev v2 (Benchmark v2: 300 Positive, 60 Negative).

| Nguồn | Số câu | SHA-256 |
| --- | --- | --- |
| Chi tiết từng câu Positive của lần hồi quy 06/12 ([dev_positive_details.jsonl](mmr_dev_v2/regress_20261206/dev_positive_details.jsonl)) | 300 | file `00d49039…`, danh sách ID `68dfe18b…` |
| Chi tiết từng câu Negative ([dev_negative_details.jsonl](mmr_dev_v2/regress_20261206/dev_negative_details.jsonl)) | 60 | file `5057d13e…`, danh sách ID `53aa6995…` |
| Gold Dev v2 Positive đã duyệt ([dev_positive.jsonl](../../data/staging/benchmark_v2_20261201/drafts/dev_positive.jsonl)) | 300 | `227e20bd…` |

Điểm lấy từ lần hồi quy Dev v2 chạy lại ngày 06/12 trên `53fa551` (cùng lần sinh dump Top-10 cho MMR, [mmr_dev_v2/README.md](mmr_dev_v2/README.md)): Hybrid Top-50 (ES `bm25-4ae872b21b54`, Qdrant `vietnam_legal_chunks_4ae872b21b54`, `rrf_k` 60) rồi `BAAI/bge-reranker-v2-m3` với `candidate_text=document_breadcrumb_chunk_text`. Báo cáo hồi quy của bản phát hành (`reports/corpus_releases/corpus_20261204_4ae872b21b54_dev_v2/`) không bị ghi đè; chi tiết, `summary.json` và `report.md` của lần 06/12 nằm ở [mmr_dev_v2/regress_20261206/](mmr_dev_v2/regress_20261206/). Bảng quét đầy đủ và hash: [confidence_calibration_dev_v2/sweep.json](confidence_calibration_dev_v2/sweep.json), sinh bằng [scripts/calibrate_confidence_dev_v2.py](../../scripts/calibrate_confidence_dev_v2.py):

```bash
python scripts/calibrate_confidence_dev_v2.py \
  --details-dir reports/retrieval/mmr_dev_v2/regress_20261206 \
  --output reports/retrieval/confidence_calibration_dev_v2/sweep.json
```

## Cách đo

- **Từ chối nhầm (gold trong Top-5)**: câu Positive bị từ chối dù có trích dẫn gold trong Top-5 sau rerank (mất thật). 288/300 câu có gold trong Top-5.
- **Từ chối khi retrieval đã trượt**: câu Positive bị từ chối, không có gold trong Top-5 (từ chối là có lợi).
- **Câu âm bị từ chối**, theo `negative_category` và `expected_policy` của Benchmark v2, đối chiếu mục tiêu BO-04 (BRD 2.3.0, mục 3):
  - `legal_out_of_scope` (20 câu, `policy_abstention`): từ chối ≥ 90%;
  - `temporal_gap_or_repealed_trap` (15) và `false_premise_or_missing_evidence` (10) (`insufficient_evidence_abstention`): từ chối ≥ 80% toàn hệ thống (Confidence Filter, model, Grounding Gate);
  - `insufficient_facts` (15, `clarification`): **hỏi lại** ≥ 70%. Confidence Filter từ chối câu nhóm này thì câu đó mất cơ hội hỏi lại (FR3.4), nên đây là mất.
- Chỉ tính Confidence Filter; không tính router (FR1.4-AC3 đo riêng).

## Kết quả quét (`min_evidence_score` = 0.1)

| `min_top1_score` | Từ chối nhầm /288 | Từ chối khi đã trượt /12 | Ngoài phạm vi /20 | Thời điểm, đã bãi bỏ /15 | Tiền đề sai, thiếu nguồn /10 | Thiếu dữ kiện bị từ chối /15 |
| --- | --- | --- | --- | --- | --- | --- |
| 0.05 | 0 | 0 | 16 | 2 | 0 | 0 |
| 0.1 | 0 | 0 | 19 | 2 | 4 | 0 |
| 0.2 | 1 | 1 | 19 | 3 | 4 | 0 |
| 0.25 | 2 | 1 | 19 | 3 | 5 | 1 |
| **0.3** | **2** | **1** | **19** | **6** | **6** | **1** |
| 0.4 | 3 | 1 | 19 | 6 | 6 | 3 |
| 0.45 | 5 | 1 | 19 | 7 | 6 | 4 |
| 0.5 (cũ) | 6 | 1 | 19 | 7 | 7 | 5 |
| 0.6 | 7 | 1 | 19 | 9 | 7 | 5 |
| 0.7 | 12 | 2 | 19 | 9 | 8 | 8 |

Ngưỡng bằng chứng: từ 0.05 đến 0.3, không câu Positive nào (qua ngưỡng 0.3) bị loại hết các hàng gold (cùng `doc_key` và Điều) khỏi Top-5.

## Lý do chọn 0.3

1. **0.5 làm BO-04 nhóm "thiếu dữ kiện" không thể đạt.** Ở 0.5, 5/15 câu thiếu dữ kiện bị từ chối trước model, nên tối đa 10/15 (67%) được hỏi lại, dưới mức 70%. Muốn còn đường đạt 70% thì số câu này bị từ chối không quá 4 (ngưỡng ≤ 0.48, dưới `V2_DEV_NEG_031` 0.4854); để có biên, chọn ngưỡng chỉ từ chối tối đa 1 câu (≤ 0.32, dưới `V2_DEV_NEG_039` 0.3289).
2. **Từ chối nhầm ≤ 1%** (≤ 3/288): ngưỡng ≤ 0.409 (dưới `V2_DEV_POS_015`, 0.4092).
3. Trong miền thỏa (1) và (2), chọn ngưỡng cao nhất để Confidence Filter chặn nhiều câu "kho không có căn cứ" nhất: 0.3 chặn 12/25, so với 6/25 ở 0.15. Phần còn lại cần model hoặc Gate từ chối 8/13 câu để đạt 80%, thay vì 14/19 câu ở 0.15.
4. **Biên:** 0.3 cách câu Positive có gold gần nhất phía trên (`V2_DEV_POS_118`, 0.3145) 0.015 và cụm câu âm phía dưới (0.2532–0.2756) khoảng 0.025. Biên hẹp; xem "Giới hạn".
5. Câu ngoài phạm vi không phụ thuộc ngưỡng: mọi ngưỡng từ 0.09 đến 0.78 chặn 19/20 câu mà không cần router (FR1.4-AC3 cần ≥ 18/20). Câu còn lọt là `V2_DEV_NEG_022` (0.7812).

Hai câu Positive bị từ chối nhầm ở 0.3: `V2_DEV_POS_002` (0.167, G1) và `V2_DEV_POS_036` (0.2256, G3). Câu bị từ chối khi đã trượt: `V2_DEV_POS_180` (0.1829).

## So với lần 04/12 (Gold nháp)

Kết luận không đổi: cả năm lý do trên vẫn chọn 0.3. Khác biệt:
- **Câu Positive:** điểm top-1 của các câu sát ngưỡng (002, 036, 118, 015) không đổi. 288 câu có gold trong Top-5, thay vì 287, do Gold đã duyệt có trích dẫn khác.
- **Ba câu âm được viết lại khi duyệt Gold**, ở nhóm thời điểm/đã bãi bỏ ở 0.3 chặn 6/15 thay vì 7/15:
  - `V2_DEV_NEG_050` (0.0232 → 0.8384) và `V2_DEV_NEG_053` (0.0548 → 0.998): câu cũ hỏi văn bản không có trong kho nên bị chặn ở tầng này. Câu mới hỏi văn bản có trong kho nhưng chưa có hiệu lực ở `as_of_date`, giống các câu cùng nhóm có điểm cao (010, 049, 052). Confidence Filter không chặn được loại câu này; phải do model hoặc Grounding Gate từ chối.
  - `V2_DEV_NEG_011` (0.4893 → 0.0483): câu mới bị chặn ở mọi ngưỡng từ 0.05 trở lên.
- **Nhóm thiếu dữ kiện:** `V2_DEV_NEG_009` (0.9331 → 0.9961) và `V2_DEV_NEG_032` (0.4678 → 0.6074) đổi điểm, đều xa ngưỡng. Ở 0.5 nhóm này còn 5/15 bị từ chối thay vì 6/15, vẫn không đạt 70%.

## Ảnh hưởng trên Corpus v1 (đang active)

Theo bảng quét Corpus v1 ([confidence_threshold_dev_calibration.md](confidence_threshold_dev_calibration.md), mục "Kết quả quét"), 0.3 và 0.5 cho cùng số từ chối nhầm (0) và cùng số câu âm lọt từng nhãn; khác duy nhất HN_210 (retrieval đã trượt, top-1 0.369) không còn bị từ chối. Đổi ngưỡng trước khi `activate` Corpus v3 vì vậy không làm xấu cấu hình hiện tại. Test 30 v1 đã dùng (D-12) và không chạy lại.

## Giới hạn

1. Biên của 0.3 hẹp (0.015 phía trên, khoảng 0.025 phía dưới). Nếu Gold hoặc kho đổi tiếp, chạy lại script trên chi tiết hồi quy mới; nếu kết luận đổi thì tăng `threshold_config_version`.
2. Số đo chỉ ở tầng Confidence Filter. Tỷ lệ hỏi lại và từ chối toàn hệ thống (BO-04) phải đo live với model (W4-9).
3. Mẫu nhỏ ở từng nhóm âm (10–20 câu); một câu là 5–10 điểm phần trăm.
4. MMR được chỉnh riêng trên Dev v2 (λ 0.8, [mmr_dev_v2/README.md](mmr_dev_v2/README.md)); Confidence Filter chạy trước MMR nên bảng quét này không phụ thuộc λ.
