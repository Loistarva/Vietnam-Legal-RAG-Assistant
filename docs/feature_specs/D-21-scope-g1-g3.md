# D-21 – Mở phạm vi hỏi đáp sang G1–G3: thiết kế và việc theo module

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu | SRS 2.4.0: mục 1.2 (bảng 1.2.1 và danh sách lĩnh vực bị loại), `FR1.3` (`FR1.3-AC2`), `FR1.4` (`FR1.4-AC1`, `FR1.4-AC2`, `FR1.4-AC3`), `FR1.5`, `FR3.3`, bảng 5.3.3, mục 8 (D-21, D-22) |
| Hạn | Router v6 và prompt mới đóng băng trước **07/12/2026**; nếu trễ thì theo phương án B của D-21 (chỉ chấm nhóm G1) |
| Contract | Không đổi `week14_v1.0`. `Route` `LEGAL_HNGD` giữ tên, nghĩa là "thuộc phạm vi bảng 1.2.1" |
| Nguồn phạm vi | `configs/legal_scope.yaml` (`scope_version: legal_scope_v1`) |
| Tập dùng để chỉnh | Dev v2 (300 Positive + 60 Negative, Benchmark v2). Không dùng Test v2 để chỉnh từ khóa, router hay prompt (D-12, D-22) |

## 1. Vì sao và kết quả khảo sát

Corpus v3 (595 văn bản) và Benchmark v2 phủ ba nhóm G1–G3, trong khi Router v5 và prompt v1.3 chỉ nhận HNGĐ. Khảo sát ngày 03/12/2026, mô phỏng trên Dev v2 bằng quyết định của Router v5 và điểm rerank đã lưu của lượt hồi quy Corpus v3 (`reports/corpus_v3_dev_regression_20261202/` trên nhánh PR #77, ngưỡng tin cậy 0,5):

| | Router v5 | Router v5 + `legal_scope.yaml` (mô phỏng) |
| --- | --- | --- |
| Dev v2 Positive bị router chặn (/300) | 51 (G1 17, G2 8, G3 26) | 9 (8 do heuristic phi pháp lý) |
| Câu `legal_out_of_scope` của Dev v2 bị từ chối (/20) | 19 (router 8, Confidence Filter 11) | 19 (router 8, Confidence Filter 11) |
| 13 câu lĩnh vực bị loại của `FR1.4-AC1` bị router từ chối | — | 9 |

Các dự án đối chứng trong `RAG/` (Legal-RAG, Vietnamese-Law-Question-Answering-system, Vietnamese-Legal-RAG-Assistant) không có nhánh "ngoài phạm vi" ở router: mọi câu pháp lý đi vào truy xuất. Trên Corpus v3 cách này đúng với phần lớn lĩnh vực ngoài kho (điện lực, báo chí, thể thao…): Confidence Filter từ chối vì không có căn cứ. Vì vậy router không cần liệt kê hết lĩnh vực ngoài phạm vi; router chỉ từ chối **lĩnh vực bị loại** đã biết, phần còn lại theo `FR1.5`.

## 2. Ai quyết định gì (một trách nhiệm cho mỗi khối)

| Khối | Quyết định | Đọc `legal_scope.yaml` |
| --- | --- | --- |
| Router (`agent/router/`) | Duy nhất quyết định phạm vi: trong phạm vi, lĩnh vực bị loại, hỗn hợp, chưa chắc chắn, phi pháp lý | Có |
| Confidence Filter | Chỉ quyết định đủ hay không đủ căn cứ (`FR3.3`); không biết khái niệm phạm vi, không đổi nhãn sang "ngoài phạm vi" | Không |
| Prompt / model | Trả lời theo căn cứ được đưa vào; không tự quyết phạm vi | Không |
| Thông báo (`orchestration/response_builder.py`) | Hiển thị theo `error_code`; câu nêu phạm vi lấy từ `refusal_scope_text` | Có (chỉ đọc văn bản) |

Không bọc lớp sửa kết quả bên ngoài router: phần xác định "ngoài phạm vi" kiểu HNGĐ của v5 được thay bằng phần đọc cấu hình, bên trong `rule_router.py`.

## 3. `configs/legal_scope.yaml`

- `scope_version`, `srs_version`, `refusal_scope_text` (có các cụm "hôn nhân và gia đình", "hộ tịch", "dân sự" cho `FR1.4-AC2`).
- Điều kiện rollout: `refusal_scope_router` (`rule_router_v6`) và `refusal_scope_text_before_rollout` (phạm vi HNGĐ). Thông báo chỉ dùng `refusal_scope_text` khi `CLASSIFIER_VERSION` của router đang chạy bằng `refusal_scope_router`; trước đó giữ câu phạm vi mà Router v5 thực thi, để thông báo không nêu lĩnh vực mà router vẫn từ chối (review của Dev 4 trên PR #87). Router v6 bật câu G1–G3 bằng chính việc đổi `CLASSIFIER_VERSION`. `refusal_scope_routers_before_rollout` liệt kê các router còn giữ phạm vi HNGĐ (`rule_router_v5`); phiên bản router khác cả hai danh sách làm API dừng khi khởi động, để tránh trường hợp đổi tên router mà thông báo vẫn giữ phạm vi cũ.
- `in_scope_groups[]`: `id` (G1, G2, G3), `corpus_group` (giá trị cột `group` của manifest Corpus v3), `label`, `terms`.
- `excluded_fields[]`: `id`, `label`, `router_v5_groups` (nhóm v5 làm nguồn), `terms`. 24 lĩnh vực theo danh sách ở mục 1.2 SRS.
- Đã sinh từ Router v5: mọi nhóm `_OUT_OF_SCOPE_TOPIC_GROUPS` và từ trong `_OUT_OF_SCOPE_TERMS` đều có chỗ. Nhóm `civil_status` và `secured_transactions`, cùng các từ về thừa kế, di chúc, đặt cọc, vay, thuê nhà, cư trú đã chuyển sang trong phạm vi. Bỏ "quyền sử dụng đất" và "xử phạt hành chính" vì nay mơ hồ.
- `id`, `label` của nhóm và lĩnh vực chỉ đổi cùng SRS. `terms` là tham số của router.

Luật quyết định (router):

1. Heuristic phi pháp lý như v5 → `NON_LEGAL`, nhưng tín hiệu pháp lý thắng (`FR1.6`).
2. Khớp từ của lĩnh vực bị loại và không khớp từ trong phạm vi (gồm tín hiệu HNGĐ sẵn có của v5) → `LEGAL_OUT_OF_SCOPE`.
3. Khớp cả hai → `MIXED_LEGAL_SCOPE` chỉ khi phần thuộc lĩnh vực bị loại là một yêu cầu riêng trong câu; còn lại → `LEGAL_SCOPE_UNCERTAIN`.
4. Khớp từ trong phạm vi → `LEGAL_HNGD`; câu pháp lý còn lại → `LEGAL_SCOPE_UNCERTAIN` (truy xuất, `FR1.5`).

## 4. Việc theo người làm

### 4.1. Router v6 – Dev 4 (`agent/router/rule_router.py`, `agent/config.py`, test và holdout của router)

1. Thêm bộ đọc `configs/legal_scope.yaml` (kiểm cấu trúc khi khởi tạo; thiếu file hoặc sai cấu trúc thì báo lỗi, không lặng lẽ quay về danh sách cũ). Thay `_OUT_OF_SCOPE_TERMS`, `_OUT_OF_SCOPE_TOPIC_GROUPS` và các nhánh thừa kế, di sản của v5 bằng luật ở mục 3. Giữ heuristic phi pháp lý, fast-path và tín hiệu HNGĐ của v5.
2. Sửa heuristic phi pháp lý đang nuốt câu pháp lý (`FR1.6`): `V2_DEV_POS_014`, `022`, `028`, `033`, `139`, `143`, `252`, `266` và `V2_DEV_NEG_046` (bệnh viện, phòng khám, chăm sóc thay thế, bản sao, hòa giải tại Tòa).
3. Chỉnh `terms` trên Dev v2 cho 4 câu `FR1.4-AC1` còn trượt: `NEG_DEV_009` (ranh giới thửa đất), `V2_DEV_NEG_002` (đi sai làn), `V2_DEV_NEG_004` (cổ phiếu công ty niêm yết), `V2_DEV_NEG_017` (nhà thuốc, dược sĩ).
4. Sửa câu giải thích của `RouteReason` và `GENERAL_CHAT_RESPONSES` cho khớp bảng 1.2.1 (`GENERAL_CHAT_CONFIG_VERSION = "general_chat_v2"`); `CLASSIFIER_VERSION = "rule_router_v6"`; `policy_version` ghi kèm `scope_version`.
5. Test (marker `req`):
   - `FR1.3-AC2`: 300 câu Dev v2 Positive, tối đa 15 câu bị chặn; in số câu theo `domain_group`.
   - `FR1.4-AC1`: 13 câu ghi trong SRS đều `LEGAL_OUT_OF_SCOPE`. Sửa kỳ vọng `NEG_DEV_025`, `NEG_DEV_026` trong `test/orchestration/test_router_negative_set.py` (không sửa file dữ liệu tập câu âm).
   - Test cấu hình: mọi `id` nhóm và lĩnh vực khớp danh sách ở SRS mục 1.2; không từ nào nằm ở cả hai danh sách; `corpus_group` có trong manifest.
   - Giữ `FR1.1-AC1`, `FR1.1-AC2`, `FR1.6-AC1`.
6. Holdout mới theo `FR1.8-AC1`: 30–40 câu phủ G1, G2, G3, lĩnh vực bị loại và lĩnh vực ngoài kho; không lấy từ Dev v2 hay Test v2; chạy similarity audit; đóng băng router v6 (hash router và `legal_scope.yaml`) trước khi chạy holdout.

Kết quả (05/12/2026, Dev 5 làm thay Dev 4, chờ Dev 4 review): bước 1–6 xong. Dev v2 Positive bị chặn 0/300 (v5: 51); `FR1.4-AC1` 13/13; holdout `evaluation/router_holdout/router_holdout_d21_v1.jsonl` đúng 28/37 (v5: 13/37), 9 câu sai đều sai ở v5, trong đó 6/7 câu lĩnh vực bị loại đi vào truy xuất và 1 câu pháp lý sang `GENERAL_CHAT`. Báo cáo: `reports/router_v6/router_v6_dev_v2.md`. Nhãn của dữ liệu router đã dùng (holdout tuần 10, holdout candidate của smoke, `NEG_DEV_025`) đổi theo D-21 trong `evaluation/router_holdout/d21_scope_relabels.json`; file dữ liệu gốc giữ nguyên. `NEG_DEV_026` (truy cứu tội đánh vợ) vẫn bị từ chối vì thuộc lĩnh vực hình sự.

### 4.2. Prompt – Dev 3 (`generation/prompts/`, `generation/prompt_builder.py`, `configs/missing_facts_taxonomy.yaml`)

1. Prompt v1.4 bỏ câu giới hạn HNGĐ (prompt v1.3 dòng 18; `prompt_builder.py` dòng 263, 268 và 438) và không thêm luật phạm vi mới: model chỉ trả lời theo căn cứ được đưa vào. Giữ các quy tắc khác (chống luật nước ngoài, trích dẫn, `as_of_date`).
2. Cập nhật khóa hash prompt; Test 30 không chạy lại (D-12).
3. Bổ sung danh mục `missing_facts` cho các câu `insufficient_facts` của Dev v2 Negative thuộc G2, G3 nếu danh mục hiện hành không có nhóm dữ kiện phù hợp.

### 4.3. Thông báo – Dev 5 (`orchestration/response_builder.py`, `orchestration/rag_pipeline.py`)

1. (Xong 04/12) `OUT_OF_SCOPE_MESSAGE`, `MIXED_SCOPE_MESSAGE` dựng từ `refusal_scope_text`; `ABSTAIN_MESSAGE` bỏ cụm "pháp luật Hôn nhân và gia đình"; thông báo từ chối của Confidence Filter (`RETRIEVAL_EMPTY`, `LOW_CONFIDENCE`) kèm câu nêu phạm vi. Phần dựng thông báo chỉ chọn theo `error_code`, không tự phân loại.
2. (Xong 04/12) Test `FR1.4-AC2` cho cả hai thông báo từ chối (`test/orchestration/test_legal_scope_messages.py`).
3. (Xong 04/12) Ràng buộc rollout theo `refusal_scope_router` (mục 3); test cho cả trạng thái Router v5 và Router v6.
4. (Xong 05/12) Báo cáo `FR1.4-AC3`: chạy 20 câu `legal_out_of_scope` của Dev v2 qua pipeline, đếm theo nguồn từ chối (`ROUTE_POLICY` / `confidence_filter`), ghi tên câu lọt.
   Kết quả: 19/20 câu bị từ chối trước Generation, **đạt** (cần ≥ 18). Router từ chối 11 câu, Confidence Filter 8 câu (`LOW_CONFIDENCE`).
   - Câu lọt: `V2_DEV_NEG_022` (đấu giá tài sản). "Đấu giá" không thuộc 24 lĩnh vực bị loại nên câu đi vào truy xuất, và Confidence Filter không chặn.
   - Ngưỡng 0.5 (`conf_v2_20261201`, đang chạy) và 0.3 (`conf_v3_20261204`, đề xuất ở #89) cho cùng kết quả từng câu.
   - Báo cáo: `reports/router_v6/fr1_4_ac3_dev_v2_conf_v2.md` và `fr1_4_ac3_dev_v2_conf_v3.md`, sinh bằng `scripts/report_fr1_4_ac3.py`.
   - Không cần Router v6.1 cho tiêu chí này.

### 4.4. UI – Dev 2

Rà chữ trên giao diện nói "chỉ hỗ trợ HNGĐ" (nếu có) và đổi theo `refusal_scope_text`. `frontend/mock_api.py` là dữ liệu giả, không bắt buộc sửa.

## 5. Bằng chứng khi xong

- Báo cáo router v6 trên Dev v2: số câu bị chặn theo nhóm, danh sách câu bị chặn, `FR1.4-AC1` 13/13, kết quả holdout mới, hash router và `legal_scope.yaml`.
- Báo cáo `FR1.4-AC3` (Dev 5).
- Diff prompt v1.4 và hash mới.
- `python -m pytest -q` xanh; `scripts/check_req_markers.py` sạch.
