# D-21 – Mở phạm vi hỏi đáp sang G1–G3: việc theo module

| Thuộc tính | Giá trị |
| --- | --- |
| Yêu cầu | SRS 2.4.0: mục 1.2 (bảng 1.2.1), `FR1.3` (thêm `FR1.3-AC2`), `FR1.4` (`FR1.4-AC1`, `FR1.4-AC2`), bảng 5.3.3, mục 8 (D-21, D-22) |
| Hạn | Router v6 và prompt mới đóng băng trước **07/12/2026**; nếu trễ thì theo phương án B của D-21 (chỉ chấm nhóm G1) |
| Contract | Không đổi `week14_v1.0`. `Route` `LEGAL_HNGD` giữ tên, nghĩa là "thuộc phạm vi bảng 1.2.1" |
| Tập dùng để chỉnh | Dev v2 (300 Positive + 60 Negative, Benchmark v2). Không dùng Test v2 để chỉnh luật hay prompt (D-12, D-22) |

## 1. Vì sao

Corpus v3 (595 văn bản) và Benchmark v2 phủ ba nhóm G1–G3, trong khi Router v5 và prompt v1.3 chỉ nhận HNGĐ. Trên 300 câu Dev v2 Positive, Router v5 xếp 38 câu `LEGAL_OUT_OF_SCOPE`, 5 câu `MIXED_LEGAL_SCOPE` và 8 câu `NON_LEGAL`: 51 câu có căn cứ trong kho bị chặn trước Retrieval (G1 17/130, G2 8/90, G3 26/80 theo trường `domain_group`). Nhóm G1 cũng bị chặn, nên Router v6 cần xem cả các câu HNGĐ và hộ tịch, không chỉ thêm từ khóa G2/G3. Prompt v1.3 còn dặn model "Chỉ tư vấn trong phạm vi pháp luật Hôn nhân và Gia đình Việt Nam", nên câu G2/G3 lọt qua router vẫn có thể bị model từ chối.

## 2. Việc theo người làm

### 2.1. Router v6 – Dev 4 (`agent/router/rule_router.py`, `agent/config.py`, test và holdout của router)

1. Thêm nhóm từ khóa cho G2 và G3 theo bảng 1.2.1 (quốc tịch, công chứng, chứng thực, lý lịch tư pháp, trợ giúp pháp lý, hòa giải, tương trợ tư pháp, thi hành án dân sự, giám định tư pháp, thừa kế, tố tụng dân sự, án phí, trẻ em, người cao tuổi, người khuyết tật, bình đẳng giới, cư trú, căn cước). Câu khớp các nhóm này đi `LEGAL_HNGD`.
2. Bỏ khỏi `_OUT_OF_SCOPE_TERMS` và `_OUT_OF_SCOPE_TOPIC_GROUPS` các cụm nay thuộc phạm vi, ít nhất "thừa kế", "di sản", "đăng ký cư trú".
3. Giữ ngoài phạm vi: hình sự (kể cả "chồng đánh vợ bị truy cứu tội gì"), giao thông, thuế, đất đai, lao động, doanh nghiệp, chứng khoán, y tế. Xử phạt hành chính chỉ trong phạm vi khi thuộc lĩnh vực của G2 (ví dụ vi phạm về hộ tịch, công chứng); xử phạt giao thông vẫn ngoài phạm vi.
4. Sửa câu giải thích của `RouteReason` (hiện ghi "phạm vi Hôn nhân và Gia đình") và câu xã giao `GENERAL_CHAT_RESPONSES` cho khớp bảng 1.2.1; tăng `GENERAL_CHAT_CONFIG_VERSION` lên `general_chat_v2`.
5. `CLASSIFIER_VERSION = "rule_router_v6"`.
6. Test:
   - `FR1.3-AC2`: trên 300 câu Dev v2 Positive, tối đa 15 câu có `action` khác `LEGAL_RETRIEVAL` và `FAST_PATH`; in số câu bị chặn theo `domain_group` (G1, G2, G3).
   - `FR1.4-AC1`: 20 câu `legal_out_of_scope` của Dev v2 Negative và 7 câu `legal_out_of_scope` của `evaluation/negative_set/dev_negative_queries_v2.jsonl` đều `LEGAL_OUT_OF_SCOPE`. `NEG_DEV_025` (thừa kế) chuyển thành câu trong phạm vi; sửa kỳ vọng trong `test/orchestration/test_router_negative_set.py` (không sửa file dữ liệu tập câu âm).
   - Giữ `FR1.1-AC1`, `FR1.1-AC2`, `FR1.6-AC1`.
7. Holdout mới theo `FR1.8-AC1`: 30–40 câu phủ G1, G2, G3 và câu ngoài phạm vi, không lấy từ Dev v2 hay Test v2; chạy similarity audit; đóng băng router v6 (ghi hash) trước khi chạy holdout. Báo cáo theo mẫu `evaluation/router_holdout/router_holdout_report.md`.

### 2.2. Prompt – Dev 3 (`generation/prompts/`, `generation/prompt_builder.py`, `configs/missing_facts_taxonomy.yaml`)

1. Prompt phiên bản mới (v1.4) thay câu giới hạn HNGĐ (prompt v1.3 dòng 18; `prompt_builder.py` dòng 263, 268 và 438) bằng phạm vi bảng 1.2.1. Giữ nguyên các quy tắc khác (chống luật nước ngoài, trích dẫn, `as_of_date`).
2. Cập nhật khóa hash prompt; Test 30 không chạy lại (D-12).
3. Bổ sung danh mục `missing_facts` cho các câu `insufficient_facts` của Dev v2 Negative thuộc G2, G3, nếu danh mục hiện hành không có nhóm dữ kiện phù hợp.

### 2.3. Thông báo của orchestration – Dev 5

1. `orchestration/response_builder.py`: `OUT_OF_SCOPE_MESSAGE`, `MIXED_SCOPE_MESSAGE` nêu phạm vi theo bảng 1.2.1, có các cụm "hôn nhân và gia đình", "hộ tịch", "dân sự" (`FR1.4-AC2`).
2. `orchestration/rag_pipeline.py`: `ABSTAIN_MESSAGE` bỏ cụm "pháp luật Hôn nhân và gia đình".
3. Test cho `FR1.4-AC2` trên cả hai thông báo.

### 2.4. UI – Dev 2

Rà chữ trên giao diện nói "chỉ hỗ trợ HNGĐ" (nếu có) và đổi theo bảng 1.2.1. `frontend/mock_api.py` là dữ liệu giả, không bắt buộc sửa.

## 3. Bằng chứng khi xong

- Báo cáo router v6 trên Dev v2: số câu bị chặn theo nhóm, danh sách câu bị chặn, kết quả holdout mới, hash router v6.
- Diff prompt v1.4 và hash mới.
- `python -m pytest -q` xanh; `scripts/check_req_markers.py` sạch.
