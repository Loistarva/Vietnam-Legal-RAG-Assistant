# Bàn giao Dev 4 — Sprint 12 (Nhánh tích hợp Dev 4 + Dev 5)

Cập nhật ngày 28/11/2026 (Asia/Saigon): nhánh `feature/sprint12-dev4-Router-Retrieval-and-Knowledge-Base` đã tích hợp đầy đủ phần việc Dev 4 (`S12-D4.1`, `S12-D4.2`), phần việc Dev 5 (`19cdfc7e` qua merge `fc0466d`, gồm `S12-D5.1`, `S12-D5.2`) và đồng bộ `testing` tại `18a6bc5`. Trong `rag_pipeline.py`, conflict đã được giải quyết bằng cách giữ trace parent từ upstream, bọc tương thích `resolve_with_stats()` / `resolve()` (kèm `last_stats`), giữ nguyên `regeneration` (gắn `attempt` nhất quán trên các sự kiện `generation_*`) và `self.context_aggregator`. Đã sửa `router_route` và cấu hình `.gitattributes` để bảo toàn byte hash gốc của 8 tệp trong `evaluation/results/precompute/test30_s12_001/` (`candidates`/`reranked` dùng CRLF, manifest/receipt dùng LF), đồng thời gỡ bỏ tệp nhị phân trùng lặp & bị trôi `evaluation/results/handoff/dev4_s12_test30_001.zip` (`.sha256`) khỏi Git để giữ một nguồn sự thật duy nhất. Producer Test 30: `9144dfddbc6a3610dab17271f1290216e30dbb8d`; checker đã sửa: `626d3705c9e9e9e2e9449e451066f7edf742746f`.

## Kết quả bàn giao

Hybrid BM25 + BGE-M3 + RRF đã lấy 50 ứng viên cho mỗi câu trong Test 30. Cross-Encoder BGE reranker đã chấm đủ cùng 1.500 ứng viên. Kiểm chứng lại ngày 28/11/2026 bằng checker: **VERIFY PASSED**. Không gọi Qwen, chưa chạy A/B và chưa chấm mù.

Nguồn sự thật duy nhất cho artifact Test 30 được track trực tiếp trong Git tại `evaluation/results/precompute/test30_s12_001/` (gồm 8 tệp bên dưới; `.gitattributes` bảo toàn đúng EOL gốc của producer để khóa chuỗi SHA-256). Tệp nén bàn giao trùng lặp `evaluation/results/handoff/dev4_s12_test30_001.zip` (cùng `.sha256`) đã được gỡ bỏ khỏi Git để tránh trùng dung lượng và trôi phiên bản so với các báo cáo mới nhất; nếu cần đóng gói ngoài repo, sử dụng trực tiếp 8 tệp trong `test30_s12_001/` cùng các báo cáo `reports/week12/`. Không kèm secret, môi trường `.venv` hoặc bản ghi phê duyệt local riêng; thông tin phê duyệt cần đối chiếu đã nằm trong manifest.

| File trong thư mục artifact | Vai trò |
| --- | --- |
| `candidates.json` | Pool trước rerank |
| `reranked.json` | Đầu vào chính cho Dev 5 |
| `candidates_manifest.json`, `reranked_manifest.json` | Hash, ngày, cấu hình, model revision, môi trường và provenance |
| `run_receipt.json` | Kết quả tổng hợp đã kiểm |
| `rerank_checker_failure_receipt.json` | Bằng chứng phục hồi sau lỗi checker; không chạy lại model |
| `candidates.lock.json`, `reranked.lock.json` | Mốc bắt đầu các giai đoạn; giữ làm bằng chứng, không phải tiến trình còn chạy |

Lỗi checker ban đầu liên quan khóa `retrieval` được serializer thêm vào source rank/score. Checker sửa chỉ chấp nhận đúng rank/score gốc và giữ mọi trường evidence/nhánh cũ. Artifact không bị sửa; manifest ghi riêng SHA producer và verifier. Người nhận cần đọc receipt phục hồi, không hiểu đây là một lượt model chạy lại.

## Dev 5 kiểm nhận

1. Dùng code có checker từ `626d3705` trở lên và đúng frozen inputs, checkout bảo toàn `.gitattributes` cho `evaluation/results/precompute/test30_s12_001/` (không ghi đè hoặc chuyển đổi EOL các tệp JSON).
2. Chạy tại repo đã có môi trường dependencies:

   ```powershell
   python scripts/precompute_test30_retrieval.py verify `
     --output-dir evaluation/results/precompute/test30_s12_001
   ```

3. Yêu cầu `VERIFY PASSED`; kiểm đủ 30 ID/ngày và nạp `reranked.json` bằng `PrecomputedRerankedSource` theo [runbook](test30_precompute.md#manifest-và-handoff-dev-5).
4. Phân biệt pool retrieval 50, pool rerank 50, evidence runtime 5 và Top-10 của đánh giá cũ. Không sửa YAML/freeze để đồng nhất chúng.
5. Dùng [fixture giả lập](../../test/fixtures/sprint12/retrieval_handoff_samples.json) kiểm consumer: filter/ngày/provenance, empty, điểm từng nhánh và stage latency null/0. Tổng latency bắt buộc là số theo contract hiện tại; adapter từ chối khi không có số đo tổng.

Phiếu kiểm nhận (Dev 5 điền, 28/11/2026, trên `testing` `4b56f3c`, nhánh `results/test30-s12`):

| Mục | Kết quả / người kiểm / thời điểm / bằng chứng |
| --- | --- |
| Nhận đủ gói và hash khớp | Đạt. Dev 5, 28/11. 8 tệp trong `test30_s12_001/` checkout đúng EOL theo `.gitattributes`; `reranked.json` sha256 `cae316d2…f198`, khớp `reranked_sha256` trong receipt và `precomputed_artifact` của manifest Run B |
| Checker đúng phiên bản, `VERIFY PASSED` | Đạt. Dev 5, 28/11. `scripts/precompute_test30_retrieval.py verify` trên `4b56f3c` (có checker `626d3705`) in `VERIFY PASSED` |
| Nạp đủ 30 ID/ngày bằng consumer | Đạt. Dev 5, 28/11. `build_pipeline(precomputed=…)` → `PrecomputedRerankedSource`, 30/30 ID khớp câu hỏi và `as_of_date` của `data/benchmark/queries_test.json`; Run B official 30/30 bản ghi, 0 lỗi |
| Chọn Top-5, parent fallback và trace cuối pipeline | Đạt. Dev 5, 28/11. Run B: `rerank_top_k` 5, 30/30 bản ghi có 5 candidate trong `retrieval_trace`; 29 câu có `parent_context` (105 parent gắn, 35 dùng chung, 0 thiếu, 0 vượt ngân sách), HN_036 dừng ở ngưỡng confidence nên không có bước context. Nhánh parent thiếu không xuất hiện trên Test 30 nên chỉ có bằng chứng từ unit test của Dev 4 |
| Đọc và chấp nhận provenance phục hồi checker | Đạt. Dev 5, 28/11. `rerank_checker_failure_receipt.json`: `model_rerun: false`, lỗi là checker từ chối khóa `retrieval` do `to_contract_result` thêm; hash output trong receipt trùng file hiện tại |

Kết quả A/B Test 30 và nhật ký chạy: [test30_run_log.md](test30_run_log.md).

Không tự chỉnh artifact nếu lỗi; gửi lỗi cụ thể và commit consumer để Dev 4 đối chiếu.

## Các giai đoạn sau

| Người | Điều kiện bắt đầu | Đầu ra cần lưu |
| --- | --- | --- |
| Dev 3 / người phụ trách contract | Có manifest và tài liệu consumer | Kết luận manifest/contract cùng giới hạn còn lại |
| Dev 5 | Kiểm nhận xong; prompt A/B, Qwen, tham số sinh và Gate được xác nhận | Hai nhánh cùng Test 30/artifact, câu trả lời, evidence thực tế, trace, Gate, lỗi và manifest sinh |
| Người chuẩn bị chấm mù độc lập | Có kết quả sinh đầy đủ và rubric thống nhất | Bộ đã ẩn nhãn, xáo thứ tự, phiếu chấm; giữ riêng bảng ánh xạ |
| Dev 2 + Dev 4 | Nhận bộ đã làm mù | Hai phiếu chấm độc lập được khóa trước khi mở nhãn, kèm lý do/dẫn chứng |
| Người tổng hợp | Hai reviewer khóa điểm | Tổng hợp, mức đồng thuận, xử lý bất đồng và kết luận theo quy trình |

Dev 4 không xem kết quả sinh có nhãn A/B trước khi chấm. Không tinh chỉnh trên điểm Test. Mọi lượt chạy lại phải có lý do và lưu kết quả gốc.

## Ma trận bằng chứng và phạm vi nghiệm thu

| Hạng mục | Phần Dev 4 đã làm | Bằng chứng | Còn phụ thuộc |
| --- | --- | --- | --- |
| FR1.8-AC1 | Validator v6, audit exact/near-duplicate, ngưỡng/hash/cặp gắn cờ và phiếu review | [Audit Router](router_holdout_similarity.md), `scripts/audit_router_holdout_similarity.py` | Reviewer độc lập kết luận cặp W16RH_011; Tech Lead quyết định xử lý giới hạn |
| FR2.10 / precompute Test 30 | Retrieval và rerank thật, checker, manifest chain, cùng pool 30 × 50 | [Runbook](test30_precompute.md), artifact/receipt, `test/test_precompute_test30_retrieval.py` | Dev 3 xác nhận contract; Dev 5 kiểm nhận và tích hợp |
| FR2.11-AC1 | Filter, nguồn ngày, empty/error, branch rank/score, stage latency và fixture | [Retrieval trace](retrieval_trace.md), `test/test_retrieval_adapter.py` | Dev 5 truyền trace đến kết quả RAG; API/E2E trong môi trường đủ dependency |
| FR4.1-AC2 | Child fallback và missing-parent trace cho resolve trong RAG và upstream | `test/orchestration/test_evidence_index_mapping.py::test_missing_parent_uses_chunk_and_records_trace`, `test/test_pipeline_context.py` | Consumer review, CI và tích hợp |
| FR2.4-AC4 | Ngày biên, future, empty, filter trước Top-k và precomputed mismatch | `test/test_retrieval_filter_conformance.py` | Chưa chứng minh ES live hoặc cùng thứ hạng: ES giả lập DSL, Qdrant local thật, precomputed |
| PR #53 / tích hợp | PR #53 đã được merge vào `origin/testing` tại commit `5e745af` (26/11 15:31) và đã được tích hợp vào nhánh này qua commit merge `fc0466d`; giữ hồ sơ đối chiếu lịch sử | [Rà soát PR #53](pr53_review.md), [checks](pr53_review_checks.json) | Nếu cần hoàn tác ảnh hưởng của PR #53 trên `testing` (workbook chung / bản B-only thừa), cần mở PR/commit revert riêng có phê duyệt của quản lý nhánh |

Không coi toàn bộ Sprint 12 hoặc từng FR đã nghiệm thu chỉ vì test producer pass.

## Kiểm chứng và nội dung PR tích hợp (Dev 4 + Dev 5)

Kiểm chứng đầy đủ ngày 28/11/2026 trên môi trường `.venv` (có đủ `fastapi`, `httpx`, `pytest`, `ruff`):
- Full test suite (`pytest -q`, bao gồm `test/api/` và `test/e2e/`): **2040 passed, 2 skipped, 512 subtests passed** (100,01s).
- Req-marked suite (`pytest -q -m req`): **398 passed, 1 skipped, 1643 deselected** (15,22s).
- Lint (`ruff check .`): **All checks passed!**
- Checker artifact Test 30 (`scripts/precompute_test30_retrieval.py verify --output-dir evaluation/results/precompute/test30_s12_001`): **VERIFY PASSED**.
- Frozen inputs & 8 tệp `evaluation/results/precompute/test30_s12_001/`: không thay đổi.

Lệnh tái lập kiểm chứng đầy đủ (chạy trên CI hoặc môi trường `.venv` có đủ dependencies):

```powershell
.\.venv\Scripts\python.exe scripts/precompute_test30_retrieval.py verify --output-dir evaluation/results/precompute/test30_s12_001
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q -m req
.\.venv\Scripts\python.exe -m ruff check .
git diff --check
```

Lượt kiểm này không chạy lại model, không gọi Qwen và không sửa sáu input đã freeze.

**Tiêu đề PR đề xuất:** `feat(sprint12): integrate Dev 4 retrieval/Test30 handoff & Dev 5 clarification/regeneration/TTFB`

**Mô tả tóm tắt:** PR tích hợp phần việc Sprint 12 của Dev 4 (`S12-D4.1`, `S12-D4.2`: audit gần trùng holdout v6, `router_route`, precompute Test 30 30×50 kèm manifest/checker, retrieval trace/latency/filter và fallback parent thiếu) cùng phần việc Dev 5 (`S12-D5.1`, `S12-D5.2`: Active Clarification `FR3.4`, Bounded Regeneration `FR5.6`, cập nhật sơ đồ `D-11`, đo SSE TTFB `NFR2.1` và live E2E). Đã gỡ bỏ tệp ZIP bàn giao trùng lặp khỏi Git (giữ 8 tệp trong `evaluation/results/precompute/test30_s12_001/` làm nguồn sự thật duy nhất) và cập nhật trạng thái PR #53 đã merge tại `5e745af`.
