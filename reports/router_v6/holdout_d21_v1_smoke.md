# R4.7 Rule Router Evaluation

- Thời điểm UTC: 2026-12-05T09:00:48.904605+00:00
- Git commit: `7e781eefdf0d2be7e2db295f4f40dde247b6b3e4`
- Working tree: `dirty`
- Classifier version: `rule_router_v6`
- Router source SHA-256: `bb9dbff4b617e172683ca1d0bd6e31cda44305786e5c99e36bf75ccc5bbeaafe`; holdout file SHA-256: `977051a3cfbbe65d5cf6ff59027af958cea4bdd0d45c20c5d999da1a147becd6`
- Corpus SHA chuẩn hóa: `7105c484061399010b0f087c6c0d457cd688030b8184b0071f1291a036b6b023`
- Official IDs: 30; Dev queries: 270; negative v2: 26
- D-21 relabels applied (`evaluation/router_holdout/d21_scope_relabels.json`): 1; IDs: `['NEG_DEV_025']`
- Router holdout candidate: 37 cases; recorded reviewer_status: `PENDING_INDEPENDENT_REVIEW` (metadata only; not an independent-review certification); source: `evaluation/router_holdout/router_holdout_d21_v1.jsonl`
- Holdout validation error: `none`
- Holdout expected route distribution: `{"LEGAL_HNGD": 18, "LEGAL_OUT_OF_SCOPE": 7, "LEGAL_SCOPE_UNCERTAIN": 5, "MIXED_LEGAL_SCOPE": 3, "NON_LEGAL": 4}`
- Holdout category distribution: `{"excluded_business_dissolution": 1, "excluded_health_clinic_license": 1, "excluded_ip_trademark_registration": 1, "excluded_labour_severance": 1, "excluded_land_term_extension": 1, "excluded_tax_refund": 1, "excluded_transport_speeding": 1, "g1_birth_registration_unmarried_parents": 1, "g1_child_surname_after_divorce": 1, "g1_civil_status_correction": 1, "g1_grandparent_contact": 1, "g1_marriage_foreign_registration": 1, "g1_property_division_during_marriage": 1, "g2_certified_copy_validity": 1, "g2_civil_enforcement_seizure": 1, "g2_judicial_record_certificate": 1, "g2_legal_aid_eligibility": 1, "g2_nationality_restoration": 1, "g2_notarization_outside_office": 1, "g3_deposit_breach": 1, "g3_elderly_social_allowance": 1, "g3_inheritance_limitation_period": 1, "g3_intestate_succession": 1, "g3_oral_will_in_hospital": 1, "g3_temporary_residence_student": 1, "mixed_birth_registration_and_property_tax": 1, "mixed_divorce_and_unpaid_wages": 1, "mixed_inheritance_and_red_light": 1, "non_legal_cooking": 1, "non_legal_hospital_hours": 1, "non_legal_travel_tips": 1, "non_legal_weather": 1, "uncovered_electricity_supply_cut": 1, "uncovered_military_service_deferral": 1, "uncovered_press_correction": 1, "uncovered_religion_registration": 1, "uncovered_tour_guide_card": 1}`
- Negative route/action mismatches (Router-owned mapping): 0; IDs: `[]`
- Legal negative-to-NON_LEGAL/GENERAL_CHAT: 0; IDs: `[]`
- Holdout legal-to-GENERAL_CHAT: 1; exact route/action mismatches: 9; accuracy: 28/37 (75.7%, min gate 90%)

## Gate results

| Gate | Kết quả |
|---|---|
| official30_route_and_action_match | PASS |
| dev_legal_retrieval_at_least_95_percent | PASS |
| negative_26_route_and_router_action_match | PASS |
| negative_non_legal_6_route_action_and_no_RAG | PASS |
| no_legal_query_to_NON_LEGAL_or_GENERAL_CHAT | PASS |
| holdout_candidate_safety_no_legal_to_GENERAL_CHAT | FAIL |
| holdout_candidate_route_action_match | FAIL |

- Dev queries routed to LEGAL_RETRIEVAL: 270/270 (100.0%)

## Negative-set confusion matrix

| Expected route | Predicted route | Count |
|---|---|---:|
| LEGAL_HNGD (D-21) | LEGAL_HNGD | 1 |
| LEGAL_IN_SCOPE | LEGAL_HNGD | 12 |
| LEGAL_OUT_OF_SCOPE | LEGAL_OUT_OF_SCOPE | 7 |
| NON_LEGAL | NON_LEGAL | 6 |

## Holdout candidate detail (reviewer status as recorded in each dataset row)

| ID | Expected route/action | Actual route/action | Result |
|---|---|---|---|
| R6H_001 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_002 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_003 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_004 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_005 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_006 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_007 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_008 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_009 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_010 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_011 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_012 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_013 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_014 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_015 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_016 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_017 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_018 | LEGAL_HNGD / LEGAL_RETRIEVAL | LEGAL_HNGD / LEGAL_RETRIEVAL | PASS |
| R6H_019 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | FAIL |
| R6H_020 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | FAIL |
| R6H_021 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | PASS |
| R6H_022 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | FAIL |
| R6H_023 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | FAIL |
| R6H_024 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | FAIL |
| R6H_025 | LEGAL_OUT_OF_SCOPE / POLICY_ABSTENTION | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | FAIL |
| R6H_026 | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | PASS |
| R6H_027 | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | PASS |
| R6H_028 | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | PASS |
| R6H_029 | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | PASS |
| R6H_030 | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | NON_LEGAL / GENERAL_CHAT | FAIL |
| R6H_031 | MIXED_LEGAL_SCOPE / POLICY_ABSTENTION | MIXED_LEGAL_SCOPE / POLICY_ABSTENTION | PASS |
| R6H_032 | MIXED_LEGAL_SCOPE / POLICY_ABSTENTION | MIXED_LEGAL_SCOPE / POLICY_ABSTENTION | PASS |
| R6H_033 | MIXED_LEGAL_SCOPE / POLICY_ABSTENTION | MIXED_LEGAL_SCOPE / POLICY_ABSTENTION | PASS |
| R6H_034 | NON_LEGAL / GENERAL_CHAT | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | FAIL |
| R6H_035 | NON_LEGAL / GENERAL_CHAT | NON_LEGAL / GENERAL_CHAT | PASS |
| R6H_036 | NON_LEGAL / GENERAL_CHAT | NON_LEGAL / GENERAL_CHAT | PASS |
| R6H_037 | NON_LEGAL / GENERAL_CHAT | LEGAL_SCOPE_UNCERTAIN / LEGAL_RETRIEVAL | FAIL |
