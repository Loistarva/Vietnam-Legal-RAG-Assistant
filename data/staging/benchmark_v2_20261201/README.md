# Benchmark v2 & Gold v2 Staging – Quy mô khuyến nghị `360 Dev + 210 Test = 570 câu`

Thư mục này là khung chuẩn hoá, phân cụm không rò rỉ (zero-leakage) và kiểm định tự động cho **Benchmark v2 / Gold v2** trên tập **Corpus v3 (537 văn bản quốc gia `ready`, 100% đã xác minh hiệu lực và mốc ngày)**. Không sửa bất kỳ file nào thuộc Benchmark v1 đã đóng băng (`data/benchmark/*`, `docs/test_*_freeze.json`).

> **File trên git (theo review của TL trên PR #88):** chỉ tập Dev v2 (`drafts/dev_*.jsonl`, `templates/dev_*.jsonl`), cấu hình và script. Bản nháp Test v2 (`drafts/test_*.jsonl`, `templates/test_*.jsonl`), `drafts/review_sheet.csv`, `review_sheets/`, `cluster_backlog.csv` và `gold_fixes_*.json` không đưa lên git (`.gitignore`); lấy từ nhánh `data/corpus-v3-staging` (PR #77 đã đóng) khi cần duyệt, kiểm Gold hoặc đóng băng Test v2.

---

## 1. Vì sao chốt quy mô `150 Positive + 60 Negative` cho Test v2?

| Tiêu chí | Test v1 (30 Pos / 0 Neg) | **Test v2 chốt (`150 Pos + 60 Neg`)** | Phương án 200+60 |
|---|---:|---:|---:|
| Sai số Wilson 95% CI (ở p = 0.80) | ±15.6 pp | **±6.3 pp** | ±5.5 pp |
| Khối lượng gán nhãn 2 người độc lập (Test Pos) | 30 × 2 | **150 × 2 = 300 lượt (~60 lượt/Dev)** | 200 × 2 = 400 lượt |
| Rủi ro bỏ trống Gold như v1 (195/270 Dev rỗng) | Rất cao | **Kiểm soát được cho nhóm 5 người** | Cao |
| Đánh giá đầy đủ Negative (OOS / Clarify / Temporal / Adversarial) | Không (0 câu) | **Có (60 câu = 4 nhóm rõ ràng)** | Có (60 câu) |

Tổng bộ Benchmark v2: **570 câu** = **Dev v2 (`300 Pos + 60 Neg`)** + **Test v2 (`150 Pos + 60 Neg`)**.

---

## 2. Cơ cấu phân tầng bắt buộc (`benchmark_v2_config.json`)

### A. Phân bổ theo miền (`G1` / `G2` / `G3`)
| Miền chủ đề | Dev v2 Pos (300) | Test v2 Pos (150) | Độ phủ tối thiểu |
|---|---:|---:|---|
| `G1_hngd_hotich` (HNGĐ, hộ tịch, nuôi con nuôi, PCBLGĐ, mang thai hộ) | 130 (120–140) | **65** (60–70) | Tối thiểu **35 `doc_key` khác nhau** ở Test Pos (v1 chỉ 4) |
| `G2_hanh_chinh_tu_phap` (Quốc tịch, công chứng, chứng thực, LLTP, TGPL, hòa giải, THADS, tương trợ tư pháp) | 90 (80–100) | **45** (40–50) | Không quá **12%** câu Test Pos tập trung vào 1 văn bản |
| `G3_dan_su_lien_quan` (Dân sự, thừa kế, TTDS, án phí, trẻ em, người cao tuổi, NKT, bình đẳng giới, cư trú, căn cước) | 80 (70–90) | **40** (35–45) | Tối thiểu **6 câu Án lệ** ở Test Pos, **10 câu** ở Dev Pos |

### B. Phân bổ theo dạng suy luận (`reasoning_type`)
| Dạng suy luận | Dev v2 Pos (300) | Test v2 Pos (150) | Yêu cầu kiểm định cứng |
|---|---:|---:|---|
| `single_doc_lookup` (tra cứu quy phạm đơn văn bản) | 100 | **50** | Trích dẫn chuẩn tới Điều/Khoản/Điểm |
| `multi_doc_synthesis` (tổng hợp ≥ 2 văn bản: Luật + NĐ/TT/NQ/Án lệ) | 90 | **45** | Bắt buộc ≥ 2 `doc_key` khác nhau trong `gold_citations` |
| `temporal_as_of` (mốc `as_of_date` lịch sử / chuyển tiếp hiệu lực) | 60 | **30** | `hieu_luc_tu <= as_of_date < het_hieu_luc` trên mọi trích dẫn |
| `procedural_exception_precedent` (thủ tục, ngoại lệ, án lệ, án phí) | 50 | **25** | Không trích dẫn VBHN đã bị thay thế (`vbhn_superseded_by_newer`) |

### C. Phân bổ tập Negative (`60 Dev Neg + 60 Test Neg`)
| `negative_category` | Dev Neg | Test Neg | `expected_route` | `expected_policy` |
|---|---:|---:|---|---|
| `legal_out_of_scope` (giao thông, thuế, chứng khoán, hình sự chung…) | 20 | **20** | `legal_out_of_scope` | `policy_abstention` |
| `insufficient_facts` (thiếu mốc năm, thiếu yếu tố nước ngoài…) | 15 | **15** | `legal_in_scope` | `clarification` |
| `temporal_gap_or_repealed_trap` (bẫy luật hết hiệu lực / trước hiệu lực) | 15 | **15** | `legal_in_scope` | `insufficient_evidence_abstention` |
| `false_premise_or_missing_evidence` (bịa số Điều, án lệ không tồn tại) | 10 | **10** | `legal_in_scope` | `insufficient_evidence_abstention` |

---

## 3. 10 Cổng kiểm định cứng (`scripts/validate_benchmark_v2.py`)

1. **Schema & ID duy nhất:** không thiếu trường, không trùng ID hoặc trùng câu hỏi sau chuẩn hoá.
2. **Corpus v3 Grounding:** mọi `doc_key` tồn tại và `readiness == "ready"` trong `corpus_final_manifest.csv`; mọi số `Điều` trích dẫn phải tồn tại trong file `.txt` gốc.
3. **Temporal `as_of_date` (`FR2.4`):** tự động chặn mọi trích dẫn dùng văn bản chưa có hiệu lực hoặc đã hết hiệu lực tại `as_of_date`.
4. **Zero Cluster Leakage:** `0` `cluster_id` trùng nhau giữa Dev v2 và Test v2 (đã chia sẵn trong `cluster_backlog.csv`).
5. **Pairwise Jaccard < 0.55:** chặn câu hỏi gần giống nhau giữa Dev v2 và Test v2 (và `< 0.65` so với Test v1 cũ).
6. **Article-Overlap Ceiling ≤ 15%:** trần tỷ lệ trùng `(doc_key, article)` giữa Dev Pos và Test Pos (v1 từng bị 23.3%).
7. **Anti-Shortcut ≤ 25%:** tối thiểu **75% câu hỏi** viết bằng ngôn ngữ tự nhiên của người dân, **không nhắc trực tiếp số hiệu/tên văn bản** (khắc phục lỗi 81.1% Dev / 53.3% Test của v1).
8. **Quota & Concentration Gate (`--mode final`):** ép đúng số lượng từng miền, từng dạng suy luận, tối thiểu 35 văn bản khác nhau ở Test Pos, không quá 12% câu ở 1 văn bản.
9. **Dual-Annotator & Cohen's κ ≥ 0.80 (`--mode final`):** 100% câu Test v2 phải có 2 người gán nhãn độc lập (`annotator_a != annotator_b`), bất đồng phải có `adjudicator` (Tech Lead) chốt, và `kappa >= 0.80`.
10. **SHA-256 Freeze (`--freeze-test`):** chỉ cho phép xuất manifest khoá SHA-256 khi `--mode final` đạt 0 lỗi.

---

## 4. Quy trình thực hiện cho nhóm 5 người (`cluster_backlog.csv`)

1. Mở [cluster_backlog.csv](cluster_backlog.csv) — mỗi cụm đã gán rõ `split` (`dev`/`test`), `primary_annotator`, `secondary_annotator`, `target_questions` và danh sách `seed_doc_keys` đã xác minh `ready`.
2. **Tuyệt đối không dùng văn bản/cụm của Test để tuning prompt/retrieval** trong quá trình phát triển.
3. Soạn câu hỏi và Gold vào 4 file JSONL (theo đúng mẫu trong `templates/`):
   - `dev_positive.jsonl`, `test_positive.jsonl`, `dev_negative.jsonl`, `test_negative.jsonl`
4. Chạy kiểm định thường xuyên khi đang soạn (draft mode):
   ```bash
   python scripts/validate_benchmark_v2.py --data-dir templates --mode draft
   ```
5. Khi hoàn tất gán nhãn kép và rà soát bất đồng, chạy cổng cuối & khoá Test v2:
   ```bash
   python scripts/validate_benchmark_v2.py --data-dir <thư-mục-dữ-liệu> --mode final --freeze-test test_v2_freeze.json
   ```
