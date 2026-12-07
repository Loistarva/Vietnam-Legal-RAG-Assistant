# Corpus v3 Dev v2 Regression Report (360 queries: 300 Positive + 60 Negative)

- **Corpus SHA-256:** `0490d2d4744aea4ca996690df02f4bd7b1ea07a30b147f665e2b7d934fb0652a`
- **Indexes:** ES `bm25-0490d2d4744a` + Qdrant `vietnam_legal_chunks_0490d2d4744a` (`BAAI/bge-m3`)
- **Reranker:** `BAAI/bge-reranker-v2-m3` (`document_breadcrumb_chunk_text`), Confidence min_top1 `0.3` (`conf_v3_20261204`)
- **Overall TVR (360 queries):** **100.00%** (`18,000/18,000` chunks)

## 1. Dev v2 Positive (300 queries)

| Stage | Cit-Recall@5 | Cit-Recall@10 | Cit-Recall@50 | Doc-Recall@5 | Doc-Recall@10 | Doc-Recall@50 | Cit-MRR@10 | Doc-MRR@10 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Hybrid RRF | 0.7322 | 0.8067 | 0.9586 | 0.8344 | 0.9056 | 0.9883 | 0.7824 | 0.8758 |
| Post-Rerank | 0.8436 | 0.8908 | — | 0.9022 | 0.9389 | — | 0.8615 | 0.9258 |

- **Confidence Pass Rate (@5):** 297/300 (99.00%)
- **Latency:** Hybrid p50=36.91ms / p95=48.24ms; Rerank p50=672.48ms / p95=861.07ms

### Breakdown by Domain Group (Post-Rerank)

| Domain Group | Cit-Recall@5 | Cit-Recall@10 | Doc-Recall@5 | Cit-MRR@10 | Doc-MRR@10 |
|---|---:|---:|---:|---:|---:|
| G1_hngd_hotich | 0.7997 | 0.8579 | 0.8540 | 0.8191 | 0.8934 |
| G2_hanh_chinh_tu_phap | 0.9315 | 0.9519 | 0.9611 | 0.9294 | 0.9694 |
| G3_dan_su_lien_quan | 0.8158 | 0.8755 | 0.9136 | 0.8537 | 0.9290 |

### Breakdown by Reasoning Type (Post-Rerank)

| Reasoning Type | Cit-Recall@5 | Cit-Recall@10 | Doc-Recall@5 | Cit-MRR@10 | Doc-MRR@10 |
|---|---:|---:|---:|---:|---:|
| multi_doc_synthesis | 0.5985 | 0.6979 | 0.7235 | 0.8095 | 0.9297 |
| procedural_exception_precedent | 0.9267 | 0.9467 | 0.9900 | 0.9207 | 0.9700 |
| single_doc_lookup | 0.9706 | 1.0000 | 0.9804 | 0.8929 | 0.9301 |
| temporal_as_of | 0.9181 | 0.9417 | 0.9583 | 0.8353 | 0.8760 |

## 2. Dev v2 Negative (60 queries)

| Category | Total | Router v5 Blocked | Confidence Abstained | Combined Rejected |
|---|---:|---:|---:|---:|
| false_premise_or_missing_evidence | 10 | 0 (0.0%) | 6 (60.0%) | 6 (60.0%) |
| insufficient_facts | 15 | 0 (0.0%) | 1 (6.7%) | 1 (6.7%) |
| legal_out_of_scope | 20 | 11 (55.0%) | 19 (95.0%) | 19 (95.0%) |
| temporal_gap_or_repealed_trap | 15 | 0 (0.0%) | 6 (40.0%) | 6 (40.0%) |
| **TOTAL** | **60** | **11 (18.3%)** | **32 (53.3%)** | **32 (53.3%)** |

## 3. Router v5 Compatibility Diagnostic on Dev v2 Positive

Routes across 300 Dev Positive: `{'LEGAL_HNGD': 263, 'LEGAL_SCOPE_UNCERTAIN': 36, 'LEGAL_OUT_OF_SCOPE': 1}`

| Domain Group | Routes |
|---|---|
| G1_hngd_hotich | `{'LEGAL_HNGD': 116, 'LEGAL_SCOPE_UNCERTAIN': 12, 'LEGAL_OUT_OF_SCOPE': 1}` |
| G2_hanh_chinh_tu_phap | `{'LEGAL_HNGD': 78, 'LEGAL_SCOPE_UNCERTAIN': 12}` |
| G3_dan_su_lien_quan | `{'LEGAL_HNGD': 69, 'LEGAL_SCOPE_UNCERTAIN': 12}` |
