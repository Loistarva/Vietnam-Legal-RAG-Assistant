# Corpus Release `corpus_20261203_ef38ca6cbff9` (Corpus v3)

- **Status:** `staged` (review pending; frozen v1 untouched)
- **Documents:** 592 (added 565, changed 27, removed 1 vs v1 28-doc baseline)
- **Parents / Children:** 23,453 / 46,915
- **`chunks_v3.jsonl` SHA-256:** `ef38ca6cbff956857416e0bcc25b4406b9ab6e4e261bab1358c9529cf12ea71f`
- **`parents.json` SHA-256:** `f98ee4fa9119fed8c49c67621051d36d958e92f7a35cdcfa9d29680c9536cae9`
- **`corpus_final_manifest.csv` SHA-256:** `ecd22de42bba58899b40e597dc50cf53178e458b714a6ac17c9e0dae0f1863f6`
- **Indexes:** ES `bm25-legal-chunks-v3`, Qdrant `legal_chunks_v3` (`BAAI/bge-m3`)
- **Benchmark v2 Citation Coverage (450 Pos):** 654/654 (100.00%), temporal mismatches = 0

## Dev v2 Regression Summary (360 queries: 300 Pos + 60 Neg)

- **Overall TVR:** 100.00%
- **Hybrid RRF (300 Pos):** Cit-Recall@50 = 0.9533, Doc-Recall@50 = 0.9850
- **Post-Rerank (300 Pos):** Cit-Recall@5 = 0.8403, Cit-Recall@10 = 0.8856, Doc-Recall@5 = 0.9000, Cit-MRR@10 = 0.8558, Doc-MRR@10 = 0.9200
- **Confidence Pass Rate (300 Pos):** 97.67%
- **Dev Negative Rejection Rate (60 Neg):** Combined = 70.00%, Confidence Gate alone = 68.33%

Full regression details: `reports/corpus_v3_dev_regression_20261202/summary.json`
