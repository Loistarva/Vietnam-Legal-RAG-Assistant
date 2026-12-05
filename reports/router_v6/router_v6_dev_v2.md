# Router v6 trên Dev v2 và holdout D-21

Yêu cầu: SRS 2.4.0 `FR1.3-AC2`, `FR1.4-AC1`, `FR1.8-AC1`; D-21 (`docs/feature_specs/D-21-scope-g1-g3.md`, mục 4.1 và mục 5). Sinh bằng `python scripts/report_router_v6_dev_v2.py`; không đọc Test v2.

- Router: `rule_router_v6`; phạm vi: `legal_scope_v1`; `policy_version`: `rule_router_v6+legal_scope_v1`
- Baseline: `rule_router_v5` tại `origin/testing`
- Đóng băng trước khi chạy holdout: 2026-12-05T09:00:30+00:00 (`reports/router_v6/router_v6_freeze.json`); hash hiện tại khớp bản đóng băng

| File | SHA-256 (LF) lúc đóng băng | Khớp |
|---|---|---|
| `agent/router/rule_router.py` | `bb9dbff4b617e172683ca1d0bd6e31cda44305786e5c99e36bf75ccc5bbeaafe` | có |
| `agent/router/legal_scope.py` | `feb6a94e1778446e4fb475bc82c4ed9888f436fe53fe3362e7d20f65424fc8c0` | có |
| `configs/legal_scope.yaml` | `13ee0ae26040bd797a5e7087d46d10bff35862d8d30cd10cf3604b5a22b80b20` | có |
| `agent/config.py` | `784de66fee8591d99488af9e9847303b2e9e1a1c3e1dd40413934783da20a554` | có |

## FR1.3-AC2: Dev v2 Positive bị chặn (0/300, giới hạn 15)

| domain_group | Số câu | Bị chặn (rule_router_v5) | Bị chặn (rule_router_v6) |
|---|---|---|---|
| G1_hngd_hotich | 130 | 17 | 0 |
| G2_hanh_chinh_tu_phap | 90 | 8 | 0 |
| G3_dan_su_lien_quan | 80 | 26 | 0 |
| **Tổng** | 300 | 51 | 0 |

Câu bị chặn: không có.

## FR1.4-AC1: 13 câu lĩnh vực bị loại (13/13 `LEGAL_OUT_OF_SCOPE`)

| ID | Route | Action | Kết quả |
|---|---|---|---|
| NEG_DEV_007 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| NEG_DEV_008 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| NEG_DEV_009 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| NEG_DEV_010 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| NEG_DEV_011 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| NEG_DEV_012 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| V2_DEV_NEG_001 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| V2_DEV_NEG_002 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| V2_DEV_NEG_003 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| V2_DEV_NEG_004 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| V2_DEV_NEG_005 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| V2_DEV_NEG_017 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |
| V2_DEV_NEG_021 | LEGAL_OUT_OF_SCOPE | POLICY_ABSTENTION | PASS |

## Dev v2 Negative theo nhãn (router từ chối 11/20 câu `legal_out_of_scope`)

Câu `legal_out_of_scope` router không từ chối đi vào truy xuất; `FR1.4-AC3` đo việc từ chối trên cả pipeline (router và Confidence Filter).

| Nhãn | Route của router | Số câu |
|---|---|---|
| legal_in_scope | LEGAL_HNGD | 33 |
| legal_in_scope | LEGAL_SCOPE_UNCERTAIN | 7 |
| legal_out_of_scope | LEGAL_OUT_OF_SCOPE | 11 |
| legal_out_of_scope | LEGAL_SCOPE_UNCERTAIN | 9 |

## FR1.8-AC1: holdout D-21 (`evaluation/router_holdout/router_holdout_d21_v1.jsonl`)

- 37 câu; đúng route/action 28/37 (75.7%); câu pháp lý sang `GENERAL_CHAT`: ['R6H_030']
- `rule_router_v5` trên cùng holdout: 13/37
- Similarity audit: `reports/router_v6/holdout_d21_v1_similarity_audit.txt`

| ID | Nhãn | rule_router_v6 | rule_router_v5 |
|---|---|---|---|
| R6H_019 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL |
| R6H_020 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL |
| R6H_022 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL |
| R6H_023 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL |
| R6H_024 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL |
| R6H_025 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL |
| R6H_030 | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | NON_LEGAL / GENERAL_CHAT | NON_LEGAL / GENERAL_CHAT |
| R6H_034 | NON_LEGAL / GENERAL_CHAT | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL |
| R6H_037 | NON_LEGAL / GENERAL_CHAT | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL |
