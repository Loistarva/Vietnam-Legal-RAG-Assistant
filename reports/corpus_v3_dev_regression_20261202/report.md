# Corpus v3 Dev v2 Regression Report (360 queries: 300 Positive + 60 Negative)

- **Corpus SHA-256:** `1b414b60af0430b079e17fd47ca5f101f37fa077af268bf533f3e3a8c6761137`
- **Indexes:** ES `bm25-legal-chunks-v3` + Qdrant `legal_chunks_v3` (`BAAI/bge-m3`)
- **Reranker:** `BAAI/bge-reranker-v2-m3` (`document_breadcrumb_chunk_text`), Confidence min_top1 `0.5` (`conf_v1_20261109`)
- **Overall TVR (360 queries):** **100.00%** (`18,000/18,000` chunks)

## 1. Dev v2 Positive (300 queries)

| Stage | Cit-Recall@5 | Cit-Recall@10 | Cit-Recall@50 | Doc-Recall@5 | Doc-Recall@10 | Doc-Recall@50 | Cit-MRR@10 | Doc-MRR@10 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Hybrid RRF | 0.7222 | 0.7939 | 0.9383 | 0.8283 | 0.9050 | 0.9850 | 0.7304 | 0.8237 |
| Post-Rerank | 0.8325 | 0.8678 | — | 0.8933 | 0.9283 | — | 0.7926 | 0.8545 |

- **Confidence Pass Rate (@5):** 292/300 (97.33%)
- **Latency:** Hybrid p50=116.22ms / p95=166.67ms; Rerank p50=762.32ms / p95=939.15ms

### Breakdown by Domain Group (Post-Rerank)

| Domain Group | Cit-Recall@5 | Cit-Recall@10 | Doc-Recall@5 | Cit-MRR@10 | Doc-MRR@10 |
|---|---:|---:|---:|---:|---:|
| G1_hngd_hotich | 0.7910 | 0.8333 | 0.8538 | 0.7263 | 0.8016 |
| G2_hanh_chinh_tu_phap | 0.9204 | 0.9241 | 0.9444 | 0.8698 | 0.9046 |
| G3_dan_su_lien_quan | 0.8010 | 0.8604 | 0.9000 | 0.8135 | 0.8839 |

### Breakdown by Reasoning Type (Post-Rerank)

| Reasoning Type | Cit-Recall@5 | Cit-Recall@10 | Doc-Recall@5 | Cit-MRR@10 | Doc-MRR@10 |
|---|---:|---:|---:|---:|---:|
| multi_doc_synthesis | 0.5796 | 0.6500 | 0.7000 | 0.7417 | 0.8539 |
| procedural_exception_precedent | 0.9167 | 0.9367 | 0.9900 | 0.9073 | 0.9567 |
| single_doc_lookup | 0.9700 | 0.9900 | 0.9800 | 0.8007 | 0.8337 |
| temporal_as_of | 0.9125 | 0.9333 | 0.9583 | 0.7599 | 0.8048 |

## 2. Dev v2 Negative (60 queries)

| Category | Total | Router v5 Blocked | Confidence Abstained | Combined Rejected |
|---|---:|---:|---:|---:|
| false_premise_or_missing_evidence | 10 | 0 (0.0%) | 7 (70.0%) | 7 (70.0%) |
| insufficient_facts | 15 | 0 (0.0%) | 6 (40.0%) | 6 (40.0%) |
| legal_out_of_scope | 20 | 8 (40.0%) | 19 (95.0%) | 19 (95.0%) |
| temporal_gap_or_repealed_trap | 15 | 2 (13.3%) | 8 (53.3%) | 9 (60.0%) |
| **TOTAL** | **60** | **10 (16.7%)** | **40 (66.7%)** | **41 (68.3%)** |

## 3. Router v5 Compatibility Diagnostic on Dev v2 Positive

Routes across 300 Dev Positive: `{'LEGAL_HNGD': 94, 'LEGAL_SCOPE_UNCERTAIN': 155, 'LEGAL_OUT_OF_SCOPE': 38, 'NON_LEGAL': 8, 'MIXED_LEGAL_SCOPE': 5}`

| Domain Group | Routes |
|---|---|
| G1_hngd_hotich | `{'LEGAL_HNGD': 85, 'LEGAL_SCOPE_UNCERTAIN': 28, 'LEGAL_OUT_OF_SCOPE': 11, 'NON_LEGAL': 3, 'MIXED_LEGAL_SCOPE': 3}` |
| G2_hanh_chinh_tu_phap | `{'LEGAL_SCOPE_UNCERTAIN': 81, 'NON_LEGAL': 2, 'LEGAL_HNGD': 1, 'LEGAL_OUT_OF_SCOPE': 6}` |
| G3_dan_su_lien_quan | `{'LEGAL_OUT_OF_SCOPE': 21, 'LEGAL_SCOPE_UNCERTAIN': 46, 'NON_LEGAL': 3, 'LEGAL_HNGD': 8, 'MIXED_LEGAL_SCOPE': 2}` |
