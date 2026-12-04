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

- Citation Recall tăng 0,043 (5 câu tăng, 3 câu giảm). **Đạt** điều kiện "không giảm quá 0,02".
- Citation Precision giảm 0,011: ở λ 0.8 model đôi khi trích thêm một văn bản khác vừa được MMR đưa vào ngữ cảnh (ví dụ V2_DEV_POS_003 trích thêm `1872qdbtp_art_pl36`). Spec không đặt ngưỡng cho Precision; ghi lại để theo dõi.
- Article Recall (chỉ số phụ, tính trên câu trả lời Gate PASS) trùng Citation Recall trên 62 câu này: mỗi khi model trích đúng Điều thì cũng trích đúng Khoản.

## Kết luận

Cả ba điều kiện ở FR3.2 mục "6. Cách đo" đều đạt trên Dev v2, nên **có thể bật `mmr.enabled = true`, λ = 0.8** trong PR activate Corpus v3, cùng với ngưỡng `conf_v3_20261204` (đang ở `reranking/proposed/confidence_conf_v3_20261204.yaml`). Gold Dev v2 vẫn là bản nháp (W4-2, W4-7). Nếu Gold đổi sau khi duyệt thì chạy lại `compare` (không cần GPU) và chạy lại `run` cho các câu có Gold đổi.

134 câu chỉ có Gold cấp Điều chưa chạy. Chúng chỉ bổ sung Gate PASS và Article Recall (chỉ số phụ trong `compare`), không đổi kết luận trên.

## Chạy lại

Cần `data/chunking_output_v3/chunks_v3.jsonl` và `parents.json` (dựng bằng `scripts/build_corpus_v3_chunks.py`), dump Top-10 (`reports/retrieval/mmr_dev_v2/README.md`) và Ollama `qwen2.5:7b`. Mỗi câu khoảng 30 giây; 62 câu × 2 λ mất khoảng 65 phút.

```
R=reports/retrieval/mmr_dev_v2/run_b
python -m scripts.run_mmr_dev_v2_run_b build-artifact
python -m scripts.run_mmr_dev_v2_run_b run --confidence-config $R/configs/confidence_l10.yaml --output-dir $R/l10_scored --ids $(cat $R/ids_scored.txt)
python -m scripts.run_mmr_dev_v2_run_b run --confidence-config $R/configs/confidence_l08.yaml --output-dir $R/l08_scored --ids $(cat $R/ids_scored.txt)
python -m scripts.run_mmr_dev_v2_run_b compare --baseline $R/l10_scored --candidate $R/l08_scored --output $R/comparison_scored.json
```

`run` dừng nếu manifest đã có khác cấu hình hiện tại (kể cả git commit), nên hai lượt λ phải chạy trên cùng một commit. Lượt đo này chạy trên `349f4d3`.
