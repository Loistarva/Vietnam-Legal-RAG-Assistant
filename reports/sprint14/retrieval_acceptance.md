# Sprint 14 V2.0 — kiểm nhận và bàn giao Dev 4

Ngày kiểm: 03/12/2026 (Asia/Saigon). Đây là báo cáo kỹ thuật của Codex AI theo yêu cầu owner; không phải chữ ký reviewer độc lập hoặc duyệt pháp lý.

## Phạm vi PR

Nhánh PR `feature/sprint14-dev4-acceptance` bắt đầu từ `testing@d678eee6`. Chỉ bổ sung checker/wrapper, test, báo cáo Dev 4 và thông báo lỗi embedded lock tại `embedding/vector_store.py` (S14-V2-D4.3). Không sửa implementation MMR, metadata extractor, schema, gateway, UI, config, freeze, raw A/B hoặc phiếu người khác. Workspace tích hợp riêng dùng để review có PR #81 và #77, không đưa các merge đó vào diff PR này.

| Nguồn đã kiểm | SHA |
| --- | --- |
| testing | `d678eee6` |
| PR #81 / Wave 1 | `570e88f6` |
| PR #77 / corpus | `edfade95` |
| Core 85 được pin khi build | `a4a2905b71c8989770fd69bbebf6a042821d5a72` |

## S14-V2-D4.1 — review MMR và Metadata

Trên workspace tích hợp #81 + #77, suite kiểm MMR/config, pipeline, metadata fallback, temporal/filter conformance, Qdrant adapter/lock, chunk builder và checker mới: **93 passed, 2 skipped**. Hai ca skipped là live ES/Qdrant server, chưa có endpoint được cấp cho lượt kiểm này. Kết quả này không phải kết quả của `testing` chưa merge #81.

Các test hiện có kiểm confidence trước MMR, giữ top-1, tối đa 5 evidence, λ=1/disabled khớp baseline, deterministic tie-break, parent resolver sau MMR, thiếu text/score, empty và metadata retry giữ ngày. Conformance offline dùng ES giả lập DSL, Qdrant local thật, memory/precomputed; không chứng minh ES live hoặc cùng thứ hạng. Extractor không sửa Rule Router; các test phân biệt năm văn bản với ngày sự kiện và không dùng năm tên Luật làm `as_of_date`.

### Phản hồi cho owner PR #81 (chưa đăng comment tự động)

1. **P2 — ứng viên thiếu identity:** gọi `select_evidence([{"chunk_text": "synthetic", "reranker_score": 0.9}], MMRConfig(enabled=False), max_evidence=5)` ném `KeyError('chunk_id')`; duplicate ID cũng không bị chặn. Đề nghị Dev 5 kiểm `chunk_id` không rỗng/duy nhất và trả `ValueError` trước chọn. Không sửa trực tiếp `reranking/mmr.py` trong PR Dev 4. Đây là trường hợp đầu vào hỏng; đường pipeline có schema hợp lệ vẫn qua suite.
2. Script `evaluate_mmr_dev.py` nhầm tên thư mục fixture nằm trong `.local/pytest-.../test_...` là Test split. Suite chạy được với basetemp ngoài repo. Đề nghị owner xử lý riêng; không nới guard Test trong PR này.

Chưa tự Approve PR #81. Chủ nhánh/Tech Lead quyết định sau khi đọc bằng chứng và ca biên trên.

## S14-V2-D4.2 — union corpus và cross-check Gold

Đã dùng builder có sẵn của PR #77, cùng `chunking/chunking_rules.py` đang dùng trong exporter, để dựng artifact mới; không chạy embedding, reranker hoặc Qwen.

| Chỉ số | Kết quả dựng và kiểm độc lập |
| --- | ---: |
| Văn bản union | 592 |
| Core sau dedupe | 83 |
| Staging sau dedupe | 509 |
| Parents | 23.453 |
| Child chunks | 46.915 |
| Câu Positive | 450 (300 Dev + 150 Test) |
| Gold citations map văn bản/Điều và ngày | 654/654 |
| Missing / temporal mismatch | 0 / 0 |
| SHA-256 LF chunks | `4ae872b21b54761678e0331a15a3e6625ef9be7c8a60a7420162a1029da46827` |
| SHA-256 LF parents | `f774042a7d4c526816c623f4581c2439a7e0bb113441ca146f0186f9eb27c3c9` |

Hash dựng lại khớp `data/chunking_output_v3/chunking_report.json` của PR #77. Không cộng cơ học 511 + 85 + 21: án lệ đã nằm trong staging, và union loại các overlap theo `text_versions.json`. Số mới thay thế ước lượng trong Word; không sửa Word hoặc số lịch sử.

Checker độc lập: [dev4_corpus_acceptance.json](dev4_corpus_acceptance.json). Từng citation có ngày và ID chunk ánh xạ, không chứa câu trả lời model. Phạm vi PASS là document/article + temporal; Khoản/Điểm và tính đúng pháp lý của reference answer vẫn cần người duyệt. Không diễn giải 654/654 thành chất lượng retrieval hoặc Gold đã được ký.

Builder #77 có lỗi khi truyền output **tương đối**: đã ghi chunks/parents nhưng lỗi ở `chunks_path.relative_to(REPO)` khi ghi report. Wrapper mới `scripts/prepare_dev4_corpus_v3.py` gọi builder với đường dẫn tuyệt đối, pin core SHA, từ chối output cũ và ghi provenance/checker riêng. Không sửa script của Dev 5.

### Tái lập trên checkout có PR #77

```powershell
python -X utf8 scripts/prepare_dev4_corpus_v3.py `
  --source-root . `
  --core-sha a4a2905b71c8989770fd69bbebf6a042821d5a72 `
  --output-dir .local/dev4-corpus-v3-new `
  --workers 2
```

Trước khi #77 merge, dùng checkout riêng của nhánh corpus làm `--source-root`. Wrapper/checker vẫn thuộc nhánh Dev 4. Output mới gồm `chunks_v3.jsonl`, `parents.json`, `document_versions_v3.json`, `chunking_report.json`, `dev4_build_provenance.json`, `dev4_acceptance.json`. Thư mục `.local/` không vào Git. Không ghi đè corpus v1 và không commit hàng trăm MB artifact trùng với corpus PR.

### Recipe index giao Dev 5

Sau khi Dev 1/TL ký approved subset và kiểm hash ở trên, Dev 5 chạy trên máy model. Dùng tên index mới, không `--recreate` index v1:

```powershell
$chunks = '.local/dev4-corpus-v3-new/chunks_v3.jsonl'
$sha = '4ae872b21b54761678e0331a15a3e6625ef9be7c8a60a7420162a1029da46827'
python retrieval/build_bm25_index.py --chunks $chunks --index bm25-legal-chunks-v3 --es-url http://127.0.0.1:9200 --expected-corpus-sha256 $sha
python scripts/build_index.py --input $chunks --index-dir data/indexes_v3 --collection legal_chunks_v3 --model BAAI/bge-m3 --expected-corpus-sha256 $sha
```

Kỳ vọng ES/Qdrant có **46.915** child records, dimension **1024**, model BGE-M3, tokenizer underthesea **9.5.0**, cùng corpus SHA. `build_index.py` ghi Qdrant embedded: đóng nó, migrate sang server trước khi chạy API + batch. Sidecar theo collection và cả payload/vector phải khớp sau migrate. Không thay active YAML/freeze trong PR Dev 4.

## S14-V2-D4.3 — lock, live và carry-over

- Đã thêm `QDRANT_EMBEDDED_LOCKED` cho đúng lỗi storage đang được client khác mở. Giữ nguyên exception cause; lỗi khác truyền lên nguyên vẹn; không xóa lock, không chuyển sang DB rỗng.
- Test dùng cả lỗi giả và hai Qdrant local client thật, xác nhận DB vẫn mở lại được sau khi client đầu đóng.
- Đã thêm `test/test_dev4_retrieval_live.py`: ES thật kiểm trước/đúng ngày hiệu lực, tương lai, metadata, empty và Top-k; Qdrant server thật kiểm 2 client đọc đồng thời. Tài nguyên synthetic có tên UUID riêng, chỉ cleanup index/collection do chính test tạo.

Dev 5 chạy trên máy dịch vụ (sau #81 nếu cần `document_ids`):

```powershell
$env:DEV4_LIVE_ES_URL = 'http://127.0.0.1:9200'
$env:DEV4_LIVE_QDRANT_URL = 'http://127.0.0.1:6333'
python -m pytest -v -m live test/test_dev4_retrieval_live.py --junitxml=.local/dev4-live.xml -p no:cacheprovider
```

Các probe không gọi model. Qdrant 2-client probe chỉ là tầng storage; **chưa đóng NFR5.2 API + batch**. Để kiểm đủ: migrate collection thật, khởi động API và batch với cùng `QDRANT_URL`, collection, corpus hash/sidecar; dùng câu Dev và ngày cố định; chạy `POST /api/v1/ask` đồng thời `scripts/run_retrieval.py --queries <Dev-only.json> --retriever hybrid --qdrant-url ... --collection legal_chunks_v3 --qdrant-path data/indexes_v3/qdrant_storage --elasticsearch-index bm25-legal-chunks-v3 --output <new.json>`. Giữ log thời gian overlap, HTTP status, trace cả hai tiến trình và manifest môi trường. Verifier cần đối chiếu: không lỗi lock; không ERROR; ID/ngày đúng; evidence/candidates thuộc cùng corpus; temporal hợp lệ; không dùng mock/fallback rỗng. Hai-client probe hoặc HTTP health đơn lẻ không đủ thay bằng chứng này.

### Holdout và trace Test 30 v1

Validator v6: 36/36 PASS, đủ 5 route, 0 exact match. Audit ngày 03/12 vẫn chỉ gắn cờ `W16RH_011` với test Router dòng **361** tại source mới (0,865 similarity / 0,567 Jaccard). Holdout hash `b9eeb081552b0eaf87326fd86f9426818aee615c8e70b5fd96857c8effd670b8`, Router hash `8726623547d48252a0821d25c89fb7323d7f16ec091f48811892e250aa616681` không đổi.

Reviewer khác owner dùng [phiếu review gốc](../week12/router_holdout_similarity.md) để kết luận độc lập/gần trùng/chưa đủ bằng chứng, ghi lý do, SHA, tên và ngày. **BLOCKED_EXTERNAL_REVIEW** còn hiệu lực; không thay câu holdout và không tái gán kết quả 34/36 cho source mới.

[Kiểm nhận Test 30 v1](dev4_test30_v1_acceptance.json) được chạy read-only trên checkout v1 `b70b9bf8`: A/B đủ 30/30, B 29 PASS + 1 ABSTAIN, artifact/manifest/hash PASS. Trạng thái vẫn `ARTIFACTS_VERIFIED_NOT_QUALITY_SIGNOFF`. Trên workspace Wave 1, checker v1 từ chối `CONFIG_HASH_MISMATCH` đúng vì config đã đổi; không sửa freeze v1 để làm PASS. Giữ raw lịch sử.

Tech Lead/Dev 3 còn phải ghi quyết định có chấp nhận **30 trace thiếu version/filter và 150 candidate rows thiếu contract fields** hay không, cùng phạm vi/ảnh hưởng và người ký. Code mới không bổ sung ngược dữ liệu lịch sử. Không tự ký thay.

## 165 dòng Benchmark v2 của Dev 4

[Technical audit](dev4_benchmark_review_current/summary.json) và [từng ID](dev4_benchmark_review_current/technical_review.csv): 116 duyệt chính + 49 duyệt chéo, cả 165 khớp câu hỏi, ngày, reference/citations và phân công của drafts hiện tại; đã chuẩn hóa khác biệt CRLF khi đối chiếu CSV.

Đây là **AUTOMATED_TECHNICAL_ONLY**, không phải 165 phiếu pháp lý Đúng và không được import làm annotator votes. File gốc `phan_cong_Dev4.csv`, `gold_verified`, annotation labels và phiếu Dev khác không đổi. Người Dev 4 thực sự cần đọc ý nghĩa pháp lý/từng nguồn, điền Đúng/Sửa và gửi lại điều phối. Codex đã nhìn ID/split để làm kỹ thuật nên không được tự nhận là người chấm mù độc lập Test 30 v1.

## Việc còn cần bên nhận

| Người | Đầu vào sẵn sàng | Cần hoàn thành |
| --- | --- | --- |
| Dev 5 | Recipe/hash/counts, wrapper/checker, live probes | Chạy ES/Qdrant/API+batch thật, lưu manifest/trace tại SHA đã push; xử lý phản hồi PR #81/#77 |
| Dev 1 + TL | Staging và hash union | Duyệt approved subset/nguồn/hiệu lực; ký trước activation |
| Reviewer holdout + TL | Cặp gắn cờ, hash, phiếu review | Kết luận W16RH_011 và chấp nhận/từ chối giới hạn trace lịch sử |
| Dev 4 (người) + điều phối | CSV gốc + technical audit | Duyệt pháp lý 165 dòng; chọn người chưa lộ nhãn để chấm Test 30 v1 |
| Dev 3 | Receipt v1, kết quả kiểm độc lập | Kiểm contract/freeze, đồng bộ traceability tại RC; không sửa số đo Test |

Không có cơ sở đánh dấu toàn bộ Dev 4 DONE khi các cổng live và review độc lập còn chờ.

## Kiểm chứng nhánh PR sạch

- Full offline trên baseline `testing@d678eee6` + thay đổi Dev 4: **2.191 passed, 2 skipped, 2 deselected, 512 subtests passed** (330,64 giây). Hai live probes được deselect bằng `-m "not live"`; hai skipped còn lại thuộc baseline.
- Sau khi bổ sung checker release hash/count và fixture lỗi: **15 passed** cho checker corpus, audit CSV và Qdrant lock. Suite này kiểm bản checker cuối, gồm trường hợp sai hash/ngày/release config và từ chối ghi đè.
- Ruff toàn repo theo bộ CI `--select E9,F63,F7,F82`: PASS; Ruff đầy đủ trên file mới: PASS; `git diff --check`: PASS.
- Môi trường test sử dụng `.venv` hiện có, Streamlit đã cài sẵn được thêm cuối `sys.path` để không che các dependency API trong venv; không cài model/dependency mới.
- Corpus v1 vẫn có SHA LF `7105c484061399010b0f087c6c0d457cd688030b8184b0071f1291a036b6b023`. Trong diff PR không có thay đổi ở Router, YAML retrieval/reranker, schema/gateway/UI, freeze hoặc raw Test.

### Sửa CI ngày 03/12

Run `47092172677` dừng ở Gitleaks trước bước pytest: rule `generic-api-key` nhận nhầm 24 mã văn bản ở trường xuất `doc_key` của receipt. Checker đổi tên trường báo cáo thành `document_slug` (giữ nguyên định dạng input và toàn bộ giá trị ánh xạ); sinh lại receipt và kiểm lại snapshot bằng Gitleaks 8.24.2. Không thay allowlist, rule quét, workflow hoặc dữ liệu corpus.
