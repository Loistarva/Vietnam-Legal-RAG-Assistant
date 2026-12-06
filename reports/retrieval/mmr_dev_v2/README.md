# Chọn λ cho MMR trên Dev v2 (FR3.2, SRS 2.4.0 D-22)

Owner: Dev 5. Người duyệt: Tech Lead. Ngày chạy: 04/12/2026 (W4-6). Thay cho lần chọn trên Dev-45 ([reports/sprint14/mmr_dev_selection.md](../../sprint14/mmr_dev_selection.md), khi đó giữ `mmr.enabled = false`).

**Kết luận:** λ = **0.8** đạt cả hai điều kiện retrieval của feature spec FR3.2 (mục "6. Cách đo"): Recall@5 không kém λ = 1.0 và số đoạn cha tăng. **Chưa bật và chưa ghi vào cấu hình chạy:** [reranking/confidence.yaml](../../../reranking/confidence.yaml) giữ `mmr.enabled = false`, `lambda = 0.7` (`conf_v2_20261201`); λ = 0.8 nằm trong đề xuất [reranking/proposed/confidence_conf_v3_20261204.yaml](../../../reranking/proposed/confidence_conf_v3_20261204.yaml), áp dụng cùng ngưỡng tin cậy mới khi Gold Dev v2 đã ký duyệt (review của TL trên PR #89). Điều kiện thứ ba của mục 6 (Citation Recall của câu trả lời, Run B, không giảm quá 0,02 so với λ = 1.0) **đã đạt** trên Dev v2: 0,809 → 0,852 trên 62 câu chấm được, Gate PASS 62/62 ở cả hai λ ([run_b/README.md](run_b/README.md)). Đây là số đo trên đúng 62 câu đó; 134 câu có Gold chỉ ở cấp Điều chưa chạy. λ = 0.8 với `mmr.enabled = true` được bật cùng ngưỡng mới trong PR activate Corpus v3 nếu TL chấp nhận phạm vi nghiệm thu 62 câu.

## Dữ liệu và cách chạy

- `dev_v2_rerank_top10.jsonl` (1,65 MB, không đưa lên git theo review của TL trên PR #89; SHA-256 ghi trong [mmr_dev_v2_selection.md](mmr_dev_v2_selection.md)): Top-10 sau rerank của 300 câu Dev v2 Positive trên bản phát hành `corpus_20261204_4ae872b21b54` (ES `bm25-4ae872b21b54`, Qdrant `vietnam_legal_chunks_4ae872b21b54`), sinh bằng `scripts/run_corpus_v3_dev_regression.py --dump-rerank`. Tệp không chứa văn bản; mỗi hàng giữ ID, điểm reranker, trường đối chiếu trích dẫn và tập token (đã mã hóa thành số) để tính độ tương đồng của MMR. Số đo retrieval của lần chạy này trùng bước `regress` (Cit-Recall@5 sau rerank 0,8403).
- [mmr_dev_v2_selection.md](mmr_dev_v2_selection.md) / [.json](mmr_dev_v2_selection.json): lưới λ do [scripts/evaluate_mmr_dev_v2.py](../../../scripts/evaluate_mmr_dev_v2.py) sinh, theo đúng luồng pipeline: Top-10 → Confidence Filter (`conf_v3_20261204`, file đề xuất) → MMR chọn 5 bằng chứng. Recall@5 tính theo Gold trích dẫn Dev v2 (cùng cách đối chiếu của `run_corpus_v3_dev_regression.py`).

```bash
# 1. Regenerate the top-10 dump (needs the ES/Qdrant indexes of release corpus_20261204_4ae872b21b54 and the GPU)
python -X utf8 scripts/run_corpus_v3_dev_regression.py --chunks data/chunking_output_v3/chunks_v3.jsonl \
  --es-index bm25-4ae872b21b54 --qdrant-dir data/indexes/qdrant_storage \
  --qdrant-collection vietnam_legal_chunks_4ae872b21b54 --out-dir reports/corpus_releases/corpus_20261204_4ae872b21b54_dev_v2 \
  --dump-rerank reports/retrieval/mmr_dev_v2/dev_v2_rerank_top10.jsonl
# 2. Lambda grid with the proposed confidence config
python scripts/evaluate_mmr_dev_v2.py --dump reports/retrieval/mmr_dev_v2/dev_v2_rerank_top10.jsonl \
  --confidence-config reranking/proposed/confidence_conf_v3_20261204.yaml \
  --output-json reports/retrieval/mmr_dev_v2/mmr_dev_v2_selection.json \
  --output-md reports/retrieval/mmr_dev_v2/mmr_dev_v2_selection.md
```

## Kết quả chính

| λ | Cit-Recall@5 | Doc-Recall@5 | Số đoạn cha khác nhau | Câu đổi bằng chứng | Câu tăng / giảm Cit-Recall@5 so với λ = 1.0 |
| --- | ---: | ---: | ---: | ---: | --- |
| 1.0 (tắt) | 0.8336 | 0.8900 | 4.16 | 0 | – |
| 0.9 | 0.8503 | 0.9067 | 4.51 | 135 | 12 / 2 |
| **0.8** | **0.8519** | **0.9117** | **4.65** | **196** | **13 / 3** |
| 0.7 | 0.8436 | 0.9100 | 4.74 | 228 | 14 / 6 |

- Quy tắc chọn ở feature spec FR3.2 (mục "6. Cách đo"), cố định trước khi đo: λ cho Recall@5 cao nhất trong các giá trị không kém λ = 1.0 và tăng số đoạn cha; hòa thì chọn λ lớn hơn. λ = 0.8 thắng λ = 0.9 với chênh 0,0016.
- So từng câu với λ = 1.0: 13 câu tăng, 3 câu giảm (`V2_DEV_POS_096`, `V2_DEV_POS_185`, `V2_DEV_POS_252`); kiểm định dấu hai phía p ≈ 0,02. 5 câu từ không có trích dẫn đúng trong Top-5 thành có; 3 câu mất.
- Theo nhóm: G1 0.7910 → 0.8218, G3 0.7990 → 0.8198, G2 0.9259 → 0.9241 (giảm 0,002).
- Khác Dev-45 (MMR làm giảm Recall@5 ở mọi λ < 1). Không MMR, 5 bằng chứng trên Corpus v3 chỉ có trung bình 4,16 đoạn cha khác nhau. Giả thuyết (chưa kiểm): kho v3 có nhiều văn bản hợp nhất và hướng dẫn lặp nội dung, MMR thay phần lặp bằng căn cứ ở văn bản khác.
- Baseline λ = 1.0 (0.8336) thấp hơn số `regress` (0.8403) vì tính sau Confidence Filter: 3 câu bị từ chối và 106 hàng điểm < 0.1 bị loại trước khi chọn.

## Giới hạn

1. Gold Dev v2 còn bản nháp (chờ W4-2/W4-7). Rerank không phụ thuộc Gold, nên sau khi nhập file duyệt chỉ cần chạy lại lệnh trên với tệp Gold mới, không cần GPU.
2. 196/300 câu đổi bằng chứng đưa vào prompt. Ảnh hưởng tới câu trả lời và Grounding Gate đo bằng Run B ở [run_b/README.md](run_b/README.md).
