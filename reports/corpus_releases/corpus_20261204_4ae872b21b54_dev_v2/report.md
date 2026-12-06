# Corpus v3 Dev v2 Regression Report (360 queries: 300 Positive + 60 Negative)

- **Corpus SHA-256:** `4ae872b21b54761678e0331a15a3e6625ef9be7c8a60a7420162a1029da46827`
- **Indexes:** ES `bm25-4ae872b21b54` + Qdrant `vietnam_legal_chunks_4ae872b21b54` (`BAAI/bge-m3`)
- **Reranker:** `BAAI/bge-reranker-v2-m3` (`document_breadcrumb_chunk_text`), Confidence min_top1 `0.5` (`conf_v2_20261201`)
- **Overall TVR (360 queries):** **100.00%** (`18,000/18,000` chunks)

## 1. Dev v2 Positive (300 queries)

| Stage | Cit-Recall@5 | Cit-Recall@10 | Cit-Recall@50 | Doc-Recall@5 | Doc-Recall@10 | Doc-Recall@50 | Cit-MRR@10 | Doc-MRR@10 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Hybrid RRF | 0.7256 | 0.8022 | 0.9567 | 0.8300 | 0.9050 | 0.9883 | 0.7794 | 0.8727 |
| Post-Rerank | 0.8403 | 0.8872 | — | 0.9000 | 0.9367 | — | 0.8590 | 0.9250 |

- **Confidence Pass Rate (@5):** 293/300 (97.67%)
- **Latency:** Hybrid p50=86.71ms / p95=130.14ms; Rerank p50=715.35ms / p95=910.78ms

### Breakdown by Domain Group (Post-Rerank)

| Domain Group | Cit-Recall@5 | Cit-Recall@10 | Doc-Recall@5 | Cit-MRR@10 | Doc-MRR@10 |
|---|---:|---:|---:|---:|---:|
| G1_hngd_hotich | 0.7987 | 0.8564 | 0.8500 | 0.8148 | 0.8923 |
| G2_hanh_chinh_tu_phap | 0.9259 | 0.9463 | 0.9611 | 0.9294 | 0.9694 |
| G3_dan_su_lien_quan | 0.8115 | 0.8708 | 0.9125 | 0.8519 | 0.9281 |

### Breakdown by Reasoning Type (Post-Rerank)

| Reasoning Type | Cit-Recall@5 | Cit-Recall@10 | Doc-Recall@5 | Cit-MRR@10 | Doc-MRR@10 |
|---|---:|---:|---:|---:|---:|
| multi_doc_synthesis | 0.5963 | 0.6944 | 0.7222 | 0.8026 | 0.9312 |
| procedural_exception_precedent | 0.9267 | 0.9467 | 0.9900 | 0.9207 | 0.9700 |
| single_doc_lookup | 0.9700 | 1.0000 | 0.9800 | 0.8932 | 0.9263 |
| temporal_as_of | 0.9181 | 0.9389 | 0.9583 | 0.8353 | 0.8760 |

## 2. Dev v2 Negative (60 queries)

| Category | Total | Router v5 Blocked | Confidence Abstained | Combined Rejected |
|---|---:|---:|---:|---:|
| false_premise_or_missing_evidence | 10 | 0 (0.0%) | 7 (70.0%) | 7 (70.0%) |
| insufficient_facts | 15 | 0 (0.0%) | 6 (40.0%) | 6 (40.0%) |
| legal_out_of_scope | 20 | 8 (40.0%) | 19 (95.0%) | 19 (95.0%) |
| temporal_gap_or_repealed_trap | 15 | 2 (13.3%) | 9 (60.0%) | 10 (66.7%) |
| **TOTAL** | **60** | **10 (16.7%)** | **41 (68.3%)** | **42 (70.0%)** |

## 3. Router v5 Compatibility Diagnostic on Dev v2 Positive

Routes across 300 Dev Positive: `{'LEGAL_HNGD': 94, 'LEGAL_SCOPE_UNCERTAIN': 155, 'LEGAL_OUT_OF_SCOPE': 38, 'NON_LEGAL': 8, 'MIXED_LEGAL_SCOPE': 5}`

| Domain Group | Routes |
|---|---|
| G1_hngd_hotich | `{'LEGAL_HNGD': 85, 'LEGAL_SCOPE_UNCERTAIN': 28, 'LEGAL_OUT_OF_SCOPE': 11, 'NON_LEGAL': 3, 'MIXED_LEGAL_SCOPE': 3}` |
| G2_hanh_chinh_tu_phap | `{'LEGAL_SCOPE_UNCERTAIN': 81, 'NON_LEGAL': 2, 'LEGAL_HNGD': 1, 'LEGAL_OUT_OF_SCOPE': 6}` |
| G3_dan_su_lien_quan | `{'LEGAL_OUT_OF_SCOPE': 21, 'LEGAL_SCOPE_UNCERTAIN': 46, 'NON_LEGAL': 3, 'LEGAL_HNGD': 8, 'MIXED_LEGAL_SCOPE': 2}` |
