# Run B trên Dev v2: MMR λ 1.0 so với λ 0.8 (chạy lại 06/12/2026 trên Gold đã duyệt)

Spec: `docs/feature_specs/FR3.2-mmr-top10.md`, mục "6. Cách đo", dòng "Citation Recall của câu trả lời (Run B)": không giảm quá 0,02 so với λ = 1.0. Tập đo theo D-22 (Dev v2, Corpus v3). Hai điều kiện còn lại của bảng (Evidence Recall@5, số parent khác nhau) đã đạt ở `reports/retrieval/mmr_dev_v2/mmr_dev_v2_selection.md`, chạy lại cùng ngày trên Gold đã duyệt.

Script: `scripts/run_mmr_dev_v2_run_b.py` (`build-artifact`, `run`, `compare`). Kết quả: `l10_scored/`, `l08_scored/`, `comparison_scored.json`. Đây là lần chạy nghiệm thu theo quyết định 06/12 (mục "Phạm vi nghiệm thu"); lần chạy 05/12 trên Gold nháp còn trong lịch sử git của các file này.

## Cách đo

- Gold Dev v2 đã duyệt (`53fa551`, báo cáo rà soát ở `reports/benchmark_v2/dev_v2_gold_review/README.md`). Hai lượt λ chạy trên `bc78e73` (đã push lên PR #89; khác `53fa551` chỉ ở allowlist gitleaks), `git_dirty_paths` rỗng.
- Corpus v3 `corpus_20261204_4ae872b21b54` (chưa activate). Cấu hình trong `configs/`: `retrieval_v3.yaml`, `rerank_v3.yaml` (chỉ đổi đường dẫn kho, index và `parents_file` so với cấu hình đang chạy), `confidence_l10.yaml` (MMR tắt, tương đương λ 1.0 theo FR3.2-AC5) và `confidence_l08.yaml` (MMR bật, λ 0.8). Cả hai dùng ngưỡng đề xuất `conf_v3_20261204` (`min_top1_score` 0.3).
- Artifact precomputed dựng từ dump Top-10 sau rerank của lần hồi quy Dev v2 ngày 06/12 (`dump_sha256` trong `mmr_dev_v2_selection.json`) và văn bản `chunks_v3.jsonl`. Artifact chứa văn bản luật nên không lên git; dựng lại bằng `python -m scripts.run_mmr_dev_v2_run_b build-artifact` (khoảng 30 giây).
- Chỉ chạy các câu có evidence khác nhau giữa λ 1.0 và λ 0.8: 196/300, trùng đúng tập của lần 05/12. Với 104 câu còn lại, ngữ cảnh gửi cho model giống hệt nhau nên kết quả không đổi.
- Trong 196 câu đó, 103 câu có mọi Gold ở cấp Khoản, chấm được bằng `evaluation.metrics.citation_match_scores` (BO-03); danh sách trong `ids_scored.txt`. Tập này gồm đủ 62 câu của lần 05/12 và 41 câu mới chấm được, vì khi duyệt Gold nhiều trích dẫn được thu hẹp từ cấp Điều xuống cấp Khoản. 93 câu còn lại có ít nhất một Gold chỉ ở cấp Điều; scorer chung không chấm một phần nên các câu này không vào chỉ số chính.
- `qwen2.5:7b` (digest `845dbda0…`) gọi thẳng Ollama, cùng prompt Run B, `temperature` 0. Máy RTX 3050 Ti 4 GB. Lượt λ 1.0 chạy 10:19–12:34, lượt λ 0.8 chạy 12:34–13:37.

## Kết quả (103 câu chấm được)

| Chỉ số | λ 1.0 | λ 0.8 |
| --- | --- | --- |
| Citation Recall | 0,790 | 0,781 |
| Citation Precision | 0,746 | 0,733 |
| Gate PASS | 102/103 | 102/103 |
| ERROR | 0 | 0 |
| Article Recall (chỉ số phụ) | 0,804 | 0,807 |

- Citation Recall giảm 0,0097 (5 câu tăng, 9 câu giảm). **Đạt** điều kiện "không giảm quá 0,02": `comparison_scored.json` ghi `acceptance.status = pass`, đủ 103/103 ID đã khóa ở cả hai λ, không thiếu dòng, không ERROR.
- Citation Precision giảm 0,013. Spec không đặt ngưỡng cho Precision; ghi lại để theo dõi.
- Gate không đạt ở mỗi λ một câu, khác nhau: `V2_DEV_POS_185` ở λ 1.0, `V2_DEV_POS_187` ở λ 0.8.

**Theo tập con:**

| Tập | Số câu | λ 1.0 | λ 0.8 | Chênh | Tăng / giảm |
| --- | ---: | ---: | ---: | ---: | --- |
| 62 câu của lần 05/12 | 62 | 0,804 | 0,833 | +0,030 | 5 / 3 |
| 41 câu mới chấm được | 41 | 0,770 | 0,701 | −0,069 | 0 / 6 |

- **41 câu mới:** ở 5/6 câu giảm (179, 185, 231, 235, 290), Khoản Gold bị mất không còn trong 5 bằng chứng của λ 0.8, tức là MMR đã đẩy nó ra khỏi ngữ cảnh. Cả 5 câu đều có Gold gồm nhiều Khoản, và 5/6 câu giảm có hai Khoản Gold trở lên trong cùng một Điều. Giả thuyết (chưa kiểm): MMR coi các Khoản cùng Điều là trùng lặp và thay một Khoản bằng căn cứ ở văn bản khác. Trong 5 câu này, lưới λ (Recall@5) chỉ ghi giảm ở 185.
- **Độ lặp lại của model:** so với lượt 05/12, cùng bằng chứng, cùng Gold và `temperature` 0, có 4/62 câu ở mỗi λ trích dẫn khác. Ví dụ `V2_DEV_POS_025` ở λ 0.8 lần trước trích đủ hai Khoản, lần này chỉ trích một, nên Recall giảm từ 1,0 xuống 0. Riêng câu này đóng góp −0,0097 vào chênh lệch trên 103 câu. Vì vậy chênh −0,0097 nằm trong mức dao động giữa hai lần chạy giống hệt nhau; không kết luận được MMR làm tăng hay giảm Citation Recall của câu trả lời.
- Một câu ở lượt λ 1.0 (`V2_DEV_POS_092`) mất 4.714 giây vì máy thiếu RAM khi một phiên khác chạy song song (khoảng 11:56). Câu này vẫn SUCCESS và Gate PASS; các câu khác khoảng 30 giây.

## Kết luận

Cả ba điều kiện ở FR3.2 mục "6. Cách đo" vẫn đạt trên Gold đã duyệt: Recall@5 không kém λ = 1.0, số đoạn cha tăng (`mmr_dev_v2_selection.md`), và Run B không giảm quá 0,02 (−0,0097 trên 103 câu). Theo quy tắc chọn đã cố định trước khi đo, đề xuất giữ nguyên: bật `mmr.enabled = true`, λ = 0.8 trong PR activate Corpus v3, cùng ngưỡng `conf_v3_20261204` (đang ở `reranking/proposed/confidence_conf_v3_20261204.yaml`).

Khác lần 05/12 (+0,043 trên 62 câu), lần này MMR không làm tăng Citation Recall của câu trả lời, và biên còn lại tới ngưỡng chỉ 0,010. Hai việc nên theo dõi sau activate:
1. Câu hỏi có Gold nhiều Khoản trong cùng một Điều (41 câu mới: 0 tăng, 6 giảm).
2. Dao động giữa các lần chạy của `qwen2.5:7b` (4/62 câu đổi trích dẫn khi chạy lại cùng đầu vào), cùng cỡ với ngưỡng 0,02 của FR3.2.

## Phạm vi nghiệm thu

**Quyết định ngày 06/12: tech lead chấp nhận Run B trên toàn bộ câu chấm được ở cấp Khoản, không chạy thêm các câu chỉ có Gold cấp Điều.**
- Lý do: tập chấm được là toàn bộ các câu đo được bằng chỉ số FR3.2 quy định (Citation Recall cấp Khoản theo `evaluation/metrics.py`, BO-03), không phải mẫu con. Lúc quyết định trên Gold nháp, tập này có 62 câu; sau khi duyệt Gold, cùng tiêu chí cho 103 câu.
- Điều kiện trước activate là chạy lại `run` cả hai λ trên SHA đã push sau khi Gold Dev v2 được duyệt, rồi `compare`. Lần chạy này đáp ứng điều kiện đó và là bằng chứng nghiệm thu.

93 câu có Gold chỉ ở cấp Điều chưa chạy, nên chưa có số đo nào cho chúng (Gate PASS, Article Recall, Precision). Báo cáo này không suy ra kết quả cho 93 câu đó.

## Chạy lại

Cần `data/chunking_output_v3/chunks_v3.jsonl` và `parents.json` (dựng bằng `scripts/build_corpus_v3_chunks.py`), dump Top-10 (`reports/retrieval/mmr_dev_v2/README.md`) và Ollama `qwen2.5:7b`. Mỗi câu khoảng 30 giây; 103 câu × 2 λ mất khoảng 105 phút.

```
R=reports/retrieval/mmr_dev_v2/run_b
python -m scripts.run_mmr_dev_v2_run_b build-artifact
python -m scripts.run_mmr_dev_v2_run_b run --confidence-config $R/configs/confidence_l10.yaml --output-dir $R/l10_scored --ids $(cat $R/ids_scored.txt)
python -m scripts.run_mmr_dev_v2_run_b run --confidence-config $R/configs/confidence_l08.yaml --output-dir $R/l08_scored --ids $(cat $R/ids_scored.txt)
python -m scripts.run_mmr_dev_v2_run_b compare --baseline $R/l10_scored --candidate $R/l08_scored --output $R/comparison_scored.json
```

`run` dừng nếu manifest đã có khác cấu hình hiện tại (kể cả git commit), nên hai lượt λ phải chạy trên cùng một commit. `compare` từ chối khi `--dev-pos` hoặc `--retrieval-config` hiện tại khác hash trong manifest, khi nội dung corpus tại `retrieval.corpus_path` khác `corpus_sha256` của hai lượt (corpus dựng lại ở cùng đường dẫn đổi ánh xạ `doc_key` → `document_id` mà Article Recall dùng), khi hai lượt khác tập ID đã khóa, hoặc khác checksum script/danh sách file đang sửa; `acceptance.status` chỉ là `pass` khi mọi ID đã khóa đều SUCCESS ở cả hai λ (thiếu dòng hoặc ERROR thì `incomplete`).

## Nguồn gốc phép đo

- Manifest của hai lượt ghi đủ `git_commit` (`bc78e73`), `git_dirty_paths` (rỗng), `measurement_script_sha256`, `corpus_sha256` (`4ae872b2…6827`, đúng corpus của bản phát hành `corpus_20261204_4ae872b21b54`), hash Gold (`dev_pos_sha256`), artifact và cấu hình. `comparison_scored.json` lấy `corpus_sha256` từ manifest (`corpus_sha256_source = manifest`).
- `git_dirty_paths` không tính `reports/`. Lúc chạy, `mmr_dev_v2_selection.json`/`.md`, `ids_scored.txt` và các README trong `reports/` đã sinh lại nhưng chưa commit; chúng được commit cùng kết quả.
- Lần chạy 05/12 (Gold nháp, 62 câu) chạy trên cây làm việc của `349f4d3`; nguồn gốc của lần đó được ghi trong phiên bản trước của README này.
