# Run B trên Dev v2: MMR λ 1.0 so với λ 0.8 (05/12/2026)

Spec: `docs/feature_specs/FR3.2-mmr-top10.md`, mục "6. Cách đo", dòng "Citation Recall của câu trả lời (Run B)": không giảm quá 0,02 so với λ = 1.0. Tập đo theo D-22 (Dev v2, Corpus v3). Hai điều kiện còn lại của bảng (Evidence Recall@5, số parent khác nhau) đã đạt ở `reports/retrieval/mmr_dev_v2/mmr_dev_v2_selection.md`.

Script: `scripts/run_mmr_dev_v2_run_b.py` (`build-artifact`, `run`, `compare`). Kết quả: `l10_scored/`, `l08_scored/`, `comparison_scored.json`.

## Cách đo

- Corpus v3 `corpus_20261204_4ae872b21b54` (chưa activate). Cấu hình trong `configs/`: `retrieval_v3.yaml`, `rerank_v3.yaml` (chỉ đổi đường dẫn kho, index và `parents_file` so với cấu hình đang chạy), `confidence_l10.yaml` (MMR tắt, tương đương λ 1.0 theo FR3.2-AC5) và `confidence_l08.yaml` (MMR bật, λ 0.8). Cả hai dùng ngưỡng đề xuất `conf_v3_20261204` (`min_top1_score` 0.3).
- Artifact precomputed dựng từ dump Top-10 sau rerank của lần hồi quy Dev v2 (`dump_sha256` trong `mmr_dev_v2_selection.json`) và văn bản `chunks_v3.jsonl`. Artifact chứa văn bản luật nên không lên git; dựng lại bằng `python -m scripts.run_mmr_dev_v2_run_b build-artifact` (khoảng 30 giây).
- Chỉ chạy các câu có evidence khác nhau giữa λ 1.0 và λ 0.8: 196/300. Với 104 câu còn lại, ngữ cảnh gửi cho model giống hệt nhau nên kết quả không đổi.
- Trong 196 câu đó, 62 câu có mọi Gold ở cấp Khoản, chấm được bằng `evaluation.metrics.citation_match_scores` (BO-03). 134 câu có ít nhất một Gold chỉ ở cấp Điều; scorer chung không chấm một phần nên các câu này không vào chỉ số chính.
- `qwen2.5:7b` (digest `845dbda0…`) gọi thẳng Ollama, cùng prompt Run B. Máy RTX 3050 Ti 4 GB.

## Kết quả (62 câu chấm được)

| Chỉ số | λ 1.0 | λ 0.8 |
| --- | --- | --- |
| Citation Recall | 0,809 | **0,852** |
| Citation Precision | 0,741 | 0,730 |
| Gate PASS | 62/62 | 62/62 |
| ERROR | 0 | 0 |

- Citation Recall tăng 0,043 (5 câu tăng, 3 câu giảm). **Đạt** điều kiện "không giảm quá 0,02" trên 62 câu này: `comparison_scored.json` ghi `acceptance.status = pass`, đủ 62/62 ID đã khóa ở cả hai λ, không thiếu dòng, không ERROR.
- Citation Precision giảm 0,011: ở λ 0.8 model đôi khi trích thêm một văn bản khác vừa được MMR đưa vào ngữ cảnh (ví dụ V2_DEV_POS_003 trích thêm `1872qdbtp_art_pl36`). Spec không đặt ngưỡng cho Precision; ghi lại để theo dõi.
- Article Recall (chỉ số phụ, tính trên câu trả lời Gate PASS) trùng Citation Recall trên 62 câu này: mỗi khi model trích đúng Điều thì cũng trích đúng Khoản.

## Kết luận

Cả ba điều kiện ở FR3.2 mục "6. Cách đo" đều đạt, với Run B đo trên đúng 62 câu nêu trên. Đề xuất bật `mmr.enabled = true`, λ = 0.8 trong PR activate Corpus v3, cùng với ngưỡng `conf_v3_20261204` (đang ở `reranking/proposed/confidence_conf_v3_20261204.yaml`). Gold Dev v2 vẫn là bản nháp (W4-2, W4-7). Nếu Gold đổi thì `compare` từ chối hai lượt cũ (hash Gold khác manifest): phải chạy lại `run` cả hai λ trên Gold mới rồi mới `compare`.

**Quyết định ngày 06/12 về phạm vi nghiệm thu: tech lead chấp nhận Run B trên 62 câu, không chạy thêm 134 câu.**
- Lý do: 62 câu là toàn bộ các câu đo được bằng chỉ số FR3.2 quy định (Citation Recall cấp Khoản theo `evaluation/metrics.py`, BO-03), không phải mẫu con. 134 câu kia có Gold chỉ ở cấp Điều, scorer chung không chấm được.
- Điều kiện còn lại trước activate: sau khi Gold Dev v2 được duyệt, chạy lại `run` cả hai λ trên SHA đã push rồi `compare`. Kết quả lần đó mới là bằng chứng nghiệm thu.

134 câu có Gold chỉ ở cấp Điều chưa chạy, nên chưa có số đo nào cho chúng (Gate PASS, Article Recall, Precision). Báo cáo này không suy ra kết quả cho 134 câu đó.

## Chạy lại

Cần `data/chunking_output_v3/chunks_v3.jsonl` và `parents.json` (dựng bằng `scripts/build_corpus_v3_chunks.py`), dump Top-10 (`reports/retrieval/mmr_dev_v2/README.md`) và Ollama `qwen2.5:7b`. Mỗi câu khoảng 30 giây; 62 câu × 2 λ mất khoảng 65 phút.

```
R=reports/retrieval/mmr_dev_v2/run_b
python -m scripts.run_mmr_dev_v2_run_b build-artifact
python -m scripts.run_mmr_dev_v2_run_b run --confidence-config $R/configs/confidence_l10.yaml --output-dir $R/l10_scored --ids $(cat $R/ids_scored.txt)
python -m scripts.run_mmr_dev_v2_run_b run --confidence-config $R/configs/confidence_l08.yaml --output-dir $R/l08_scored --ids $(cat $R/ids_scored.txt)
python -m scripts.run_mmr_dev_v2_run_b compare --baseline $R/l10_scored --candidate $R/l08_scored --output $R/comparison_scored.json
```

`run` dừng nếu manifest đã có khác cấu hình hiện tại (kể cả git commit), nên hai lượt λ phải chạy trên cùng một commit. `compare` từ chối khi `--dev-pos` hoặc `--retrieval-config` hiện tại khác hash trong manifest, khi nội dung corpus tại `retrieval.corpus_path` khác `corpus_sha256` của hai lượt (corpus dựng lại ở cùng đường dẫn đổi ánh xạ `doc_key` → `document_id` mà Article Recall dùng), khi hai lượt khác tập ID đã khóa, hoặc khác checksum script/danh sách file đang sửa; `acceptance.status` chỉ là `pass` khi mọi ID đã khóa đều SUCCESS ở cả hai λ (thiếu dòng hoặc ERROR thì `incomplete`).

## Nguồn gốc phép đo

- `l10_scored/` và `l08_scored/` chạy trên cây làm việc của `349f4d3` khi `scripts/run_mmr_dev_v2_run_b.py` chưa commit. Manifest hai lượt này vì thế không có `measurement_script_sha256` và `git_dirty_paths` (hai trường thêm sau, ghi `null` trong `provenance` của `comparison_scored.json`).
- Script được commit ở `55436fd` (SHA-256 sau chuẩn hóa xuống dòng `2706d188…d21def`). `55436fd` so với `349f4d3` chỉ thêm các file Run B (script, test, báo cáo, cấu hình trong `configs/`) và một dòng `.gitignore` cho artifact precomputed, không đổi mã pipeline. Trạng thái các file khác lúc chạy không được ghi lại; để tái lập trọn vẹn, checkout `55436fd` rồi chạy lại hai lượt theo lệnh trên.
- Từ bản sửa review PR #89, `run` ghi thêm `measurement_script_sha256` và `git_dirty_paths` (file tracked đang sửa, trừ `reports/`). `git_commit` là SHA của mã pipeline; hai trường này phân biệt script đo và phần chưa commit.
- Từ bản sửa review PR #89 ngày 06/12, `run` ghi thêm `corpus_sha256` (corpus dùng để tính Gold cấp Khoản). Manifest của `l10_scored/` và `l08_scored/` không có trường này. Với manifest như vậy, `compare` chỉ lấy digest từ artifact precomputed mà hai lượt đã dùng (`--artifact`, mặc định `dev_v2_precomputed_top10.json`), sau khi kiểm artifact đúng `artifact_sha256` trong manifest; không suy ra từ corpus đang có trên đĩa. `comparison_scored.json` được sinh lại theo cách này: số liệu không đổi, `provenance` thêm `corpus_sha256 = 4ae872b2…6827` (đúng corpus của bản phát hành `corpus_20261204_4ae872b21b54`) với `corpus_sha256_source = artifact`.
