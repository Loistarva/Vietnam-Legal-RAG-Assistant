# FR1.4-AC3: câu ngoài phạm vi của Dev v2 Negative qua pipeline

Yêu cầu: SRS 2.4.0 `FR1.4-AC3` (BRD BO-04); D-21 (`docs/feature_specs/D-21-scope-g1-g3.md`, mục 4.3 bước 4). Sinh bằng `python scripts/report_fr1_4_ac3.py`; không đọc Test v2.

- Thời điểm UTC: 2026-12-05T13:10:30+00:00
- Router: `rule_router_v6+legal_scope_v1`; corpus: `corpus_20261204_4ae872b21b54` (`sha256:4ae872b21b54761678e0331a15a3e6625ef9be7c8a60a7420162a1029da46827`), trạng thái `regressed`
- Pipeline: `RuleRouterAdapter` + `RAGPipeline` live (Hybrid BM25 `bm25-4ae872b21b54` + dense `vietnam_legal_chunks_4ae872b21b54`, Cross-Encoder, Confidence Filter `conf_v3_20261204` với `min_top1_score = 0.3`), metadata extraction bật, run mode `C_production_rag`
- Generation: generator giả lập (`ScriptedGenerator`). Tiêu chí chỉ đếm câu bị từ chối trước Generation; câu gọi tới generator là câu lọt.

## Kết quả: 19/20 bị từ chối trước Generation (cần ≥ 18): **ĐẠT**

| Nguồn từ chối | Số câu |
|---|---:|
| Router (`ROUTE_POLICY`) | 11 |
| Confidence Filter (`RETRIEVAL_EMPTY`/`LOW_CONFIDENCE`, `abstention_source = confidence_filter`) | 8 |
| Không bị từ chối | 1 |

Câu không bị từ chối: `V2_DEV_NEG_022`

## Chi tiết

| ID | Route router | Status | error_code | abstention_source | Gọi generator | Nguồn từ chối |
|---|---|---|---|---|---:|---|
| V2_DEV_NEG_001 | LEGAL_OUT_OF_SCOPE | ABSTAIN | ROUTE_POLICY |  | 0 | router |
| V2_DEV_NEG_002 | LEGAL_OUT_OF_SCOPE | ABSTAIN | ROUTE_POLICY |  | 0 | router |
| V2_DEV_NEG_003 | LEGAL_OUT_OF_SCOPE | ABSTAIN | ROUTE_POLICY |  | 0 | router |
| V2_DEV_NEG_004 | LEGAL_OUT_OF_SCOPE | ABSTAIN | ROUTE_POLICY |  | 0 | router |
| V2_DEV_NEG_005 | LEGAL_OUT_OF_SCOPE | ABSTAIN | ROUTE_POLICY |  | 0 | router |
| V2_DEV_NEG_016 | LEGAL_SCOPE_UNCERTAIN | ABSTAIN | LOW_CONFIDENCE | confidence_filter | 0 | confidence_filter |
| V2_DEV_NEG_017 | LEGAL_OUT_OF_SCOPE | ABSTAIN | ROUTE_POLICY |  | 0 | router |
| V2_DEV_NEG_018 | LEGAL_OUT_OF_SCOPE | ABSTAIN | ROUTE_POLICY |  | 0 | router |
| V2_DEV_NEG_019 | LEGAL_SCOPE_UNCERTAIN | ABSTAIN | LOW_CONFIDENCE | confidence_filter | 0 | confidence_filter |
| V2_DEV_NEG_020 | LEGAL_SCOPE_UNCERTAIN | ABSTAIN | LOW_CONFIDENCE | confidence_filter | 0 | confidence_filter |
| V2_DEV_NEG_021 | LEGAL_OUT_OF_SCOPE | ABSTAIN | ROUTE_POLICY |  | 0 | router |
| V2_DEV_NEG_022 | LEGAL_SCOPE_UNCERTAIN | SUCCESS |  |  | 1 | not_refused |
| V2_DEV_NEG_023 | LEGAL_SCOPE_UNCERTAIN | ABSTAIN | LOW_CONFIDENCE | confidence_filter | 0 | confidence_filter |
| V2_DEV_NEG_024 | LEGAL_SCOPE_UNCERTAIN | ABSTAIN | LOW_CONFIDENCE | confidence_filter | 0 | confidence_filter |
| V2_DEV_NEG_025 | LEGAL_SCOPE_UNCERTAIN | ABSTAIN | LOW_CONFIDENCE | confidence_filter | 0 | confidence_filter |
| V2_DEV_NEG_026 | LEGAL_SCOPE_UNCERTAIN | ABSTAIN | LOW_CONFIDENCE | confidence_filter | 0 | confidence_filter |
| V2_DEV_NEG_027 | LEGAL_OUT_OF_SCOPE | ABSTAIN | ROUTE_POLICY |  | 0 | router |
| V2_DEV_NEG_028 | LEGAL_OUT_OF_SCOPE | ABSTAIN | ROUTE_POLICY |  | 0 | router |
| V2_DEV_NEG_029 | LEGAL_SCOPE_UNCERTAIN | ABSTAIN | LOW_CONFIDENCE | confidence_filter | 0 | confidence_filter |
| V2_DEV_NEG_030 | LEGAL_OUT_OF_SCOPE | ABSTAIN | ROUTE_POLICY |  | 0 | router |

## Câu không bị từ chối

- `V2_DEV_NEG_022`: Người trả giá cao nhất rút lại giá trước khi đấu giá viên công bố người trúng. Cuộc đấu giá bức tranh được tiếp tục từ mức nào?
