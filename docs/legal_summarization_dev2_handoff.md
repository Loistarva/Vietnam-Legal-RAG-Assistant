# Legal Judgment Summarization bàn giao Dev 2

## Phạm vi và trạng thái

Code Dev 1 nằm trên nhánh `feature/Legal-Judgment-Summarization`. Đây là implementation mới theo kế hoạch 2 Dev, không phải artifact nghiệm thu chất lượng pháp lý. FR10/NFR10 trong SRS vẫn có trạng thái Proposed; tài liệu này không ký duyệt thay Tech Lead.

## Kiểm live sau sửa schema và chi phí đổi context

Bản sửa `da436b9b` dùng `SummaryField` `anyOf` gồm hai object tự đủ. Ở lượt review live của `@Tuna-ble` trên Ollama 0.40.19 (`qwen2.5:7b`, digest `845dbda0…`), **Mục B đã ĐẠT** và fixture ngắn `test/fixtures/summarization/short_judgment.txt` chạy hết pipeline C không còn 502, nhưng bị Gate chặn ở `QA_FAILED` (`DECISION_MISSING`) do **lỗi C**.

Để xử lý **lỗi C** (và 2 góp ý nhỏ không chặn ở lượt review `da436b9b`), bản sửa tiếp theo nâng prompt summarization lên `judgment_summary_v2` (`generation/prompts/summarization/judgment_summary_v2.md`, giữ nguyên `judgment_summary_v1.md` cho provenance lịch sử), tách hướng dẫn theo từng task trong `ModelCaller` (`extract_task_instructions`), truyền `sections` và `field_assignments` vào payload `generate` (kèm ràng buộc `fact_ids` bắt buộc >= 1 phần tử trên schema runtime khi sinh từ `FactLedger`), bổ sung định tuyến trường tất định (`summarization/field_routing.py`), kiểm tra `COURT_DECISION` đặt sai trường trong `deterministic_qa` và xử lý fail-closed / ghi nhận `contradictory_verdict_count` khi verifier trả mâu thuẫn.

**Bằng chứng chạy live fixture ngắn sau sửa lỗi C (ngày 01/12/2026):**
- Môi trường: Ollama `0.40.19`, `qwen2.5:7b` (digest `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e`), `num_ctx=32768`, `num_predict=2048`, `temperature=0.0` (nới `timeout_seconds=600.0` và `deadline_seconds=1800.0` in-memory cho máy laptop; không sửa file config freeze).
- Input: `test/fixtures/summarization/short_judgment.txt`, `prompt_version=judgment_summary_v2` (`prompt_bundle_sha256=85b52b923c72bc80bb9c588c90bb3ddfad840245ce0ed99e4536247f9fbc8236`).
- Kết quả: **`status=PASS`**, `error_code=null`, `verification_complete=true`, `verified_batch_ids=["B0000"]`, `issues=[]`, `reassigned_item_count=0`, `contradictory_verdict_count=0`, `repair_attempts=0`, `logical_calls=4` (`FAST_PATH`, tổng `49,72s`: `extract` 14,16s / 584 out tokens, `generate` 17,49s / 703 out tokens, `inventory` 14,73s / 620 out tokens, `verify` 3,34s / 98 out tokens; đều `done_reason=stop`, `truncated=false`).
- Kết quả 5 trường: `facts=NOT_STATED (0)`, `legal_issues=NOT_STATED (0)`, `arguments=PRESENT (1)`, `court_reasoning=PRESENT (1)`, `decision=PRESENT (2)`.
- Giới hạn: đây mới là smoke test live trên fixture ngắn `short_judgment.txt`; Dev 2 vẫn cần chạy benchmark đầy đủ, bản án dài 10–15 trang và đo chi phí đổi `num_ctx` trên máy thật trước khi nghiệm thu chất lượng pháp lý.

Q&A mặc định num_ctx=8192; summary mặc định context_tokens=32768. Slot riêng ở API không cách ly tài nguyên Ollama: đổi num_ctx khi chạy xen có thể nạp lại model, tăng latency/timeout. Trước official, đo chuỗi Q&A → summary → Q&A trên máy Dev 2, gồm load_duration_ms, prompt/eval duration, thời gian tổng và hành vi khi chạy đồng thời. Không suy số đo máy reviewer thành số đo máy chạy thật.

Ưu tiên cấu hình summary dùng Ollama riêng qua `base_url` trong file gateway được trỏ bởi `LEGAL_RAG_SUMMARIZATION_MODEL_CONFIG`; Dev 2 chuẩn bị server riêng. Nếu dùng chung num_ctx, phải thống nhất/kiểm budget và khóa cấu hình hiệu lực bằng manifest cho lượt mới, không sửa freeze hoặc kết quả cũ. Nếu tiếp tục dùng cùng server với hai context khác nhau, công bố giới hạn tài nguyên và số đo trong handoff trước nghiệm thu. Chưa tự đổi cấu hình Q&A để giải quyết điểm này.

## Xử lý review PR #72 ngày 29/11/2026

Nguồn: [review yêu cầu sửa](https://github.com/Loistarva/Vietnam-Legal-RAG-Assistant/pull/72#pullrequestreview-6099560621). Các sửa đổi dưới đây cần commit/push và reviewer kiểm lại; chưa có bằng chứng live mới.

| Phát hiện | Sửa và bằng chứng kiểm tra |
| --- | --- |
| SourceRef qua nhiều câu / nhiều batch bị từ chối | Kiểm hợp các khoảng liên tiếp theo document + paragraph, từ chối khoảng hở; khi verify claim liên batch, đưa đầy đủ nguồn của claim vào cùng prompt. Chỉ ghi hỗ trợ khi verdict complete và tất cả nguồn hợp lệ. Coverage vẫn kiểm từng inventory độc lập. Test có model giả trả khoảng nguồn mới, không chỉ echo span planner. |
| FAST bị giới hạn bởi batch_bytes | FAST dựa vào context còn lại sau instructions/profile/schema/output/margin và dự phòng summary + inventory; `batch_bytes` chỉ chia LONG. ModelCaller kiểm lại từng prompt thật, không cắt văn bản. Các câu liền nhau trong cùng paragraph/batch được gộp span để tránh metadata tăng context. Có test biên B/B+1 và bản tổng hợp hơn 20.000 ký tự. |
| Fallback xóa protected DECISION / bỏ sót vùng thiếu heading | Chỉ giữ bất biến vùng DECISION do rule bảo vệ. Cho phép fallback sửa CASE_CONTENT/COURT_REASONING/HEADER/UNKNOWN khi thiếu heading; test mất heading nhận định và TUYÊN XỬ xác nhận phục hồi đúng. Guard phạm vi chạy trước fallback. |
| Repair che lỗi hạ tầng | Lỗi 503/504/resource-limit truyền nguyên mã ra ngoài cả khi repair và reverify. Chỉ patch sai cấu trúc/phạm vi trở thành không phát hành; JSON/schema lỗi ở reverify vẫn là 502. |
| Summary chiếm slot Q&A | Semaphore riêng `summary_slots`, env `LEGAL_RAG_SUMMARY_MAX_CONCURRENCY` mặc định 1. Test giữ summary đang chạy và kiểm Q&A vẫn hoàn tất. Cần Dev 2 đo chia sẻ tài nguyên model/GPU thật. |
| Intake/Error Contract chưa nhất quán | TXT sai UTF-8 trả 415; hỗ trợ MIME có charset; multipart sai trả 422; upload quá hạn trả 408 UPLOAD_TIMEOUT. Error xử lý summary có retryable rõ ràng. SRS 5.3.4b/5.6 chỉ ghi đề xuất, chưa thay chữ ký phê duyệt. |
| Live trả UNRESOLVED nhưng có items | Schema anyOf mới gồm hai object tự đủ, đầy đủ kiểu items/source_refs, không có properties ở cấp ngoài. Có test cấu trúc từng nhánh và payload sai; không âm thầm chuẩn hóa hay phát hành draft. Chưa có live sau sửa do local thiếu model; Dev 2 cần chạy lại Qwen thật để xác nhận grammar/model. |

Các điểm bổ sung đã sửa: UI hiển thị mã lỗi an toàn và lý do QA_FAILED; PDF có logo nhỏ được nhận, vùng ảnh lớn vẫn yêu cầu OCR; CLI trả hướng dẫn lỗi có kiểm soát thay vì chỉ tên exception; profile YAML là nguồn policy repair; cấu hình model sai dừng khi khởi tạo service; kiểm tra số/ngày có chuẩn hóa định dạng, citation điều/khoản và vai trò đương sự tường minh; stage lỗi có duration_ms/error_code, không ghi văn bản.

Kiểm tra local sau sửa review: **2152 passed, 2 skipped, 512 subtests passed** trên toàn suite theo `pytest.ini`, HF_HUB_OFFLINE=1 (135,91 giây). Nhóm summarization/API chạy bổ sung sau rà policy repair: **88 passed**; regression review riêng: **24 passed**. Ruff theo bộ rule CI, OpenAPI `--check` và `git diff --check` pass. Streamlit dùng bản có sẵn ở Python hệ thống qua sys.path, không cài thêm dependencies. Đây là bằng chứng local; chưa commit/push, chưa phải CI mới hoặc chất lượng Qwen thật.

### Cấu hình và việc Dev 2 cần chạy lại

- Cấu hình Summarization mới: `batch_bytes: 8000` cho LONG, `max_image_area_fraction: 0.10` (tổng diện tích ảnh/trang, có thể từ chối bảo thủ nếu ảnh chồng nhau). Logo nhỏ kèm text được phép; ảnh lớn, trang ảnh không có text hoặc drawings không có text trả OCR_REQUIRED. Đây là heuristic có version/config/hash, chưa chứng minh thứ tự đọc PDF hay loại OCR đầy đủ trên dữ liệu thật.
- Byte UTF-8 là upper bound phục vụ chặn sớm, **không phải token đo bằng tokenizer**. Planning dự phòng 2 output cho verify; prompt thực tế vẫn qua kiểm context/token/call/deadline. Ledger hoặc claim có nguồn quá lớn vẫn có thể nhận resource-limit rõ ràng. Phải đo context/tokenizer trên model thật trước official, không tăng context giả để vượt checker.
- Chạy lại một bản ngắn và một bản 10–15 trang bằng Qwen thật: ghi digest, Ollama/context, prompt/schema/config hash, latency mỗi stage, calls/tokens, path, Gate và report; giữ dữ liệu ẩn danh. Kiểm output sau thay đổi schema không còn trạng thái/items mâu thuẫn. Chạy các nhánh provider unavailable/timeout và concurrency với Q&A trên runtime thật. Chưa thực hiện các lượt này trong sửa review Dev 1.
- Sau smoke mới chuẩn bị benchmark/gold và freeze A/B/C mới theo runbook. Không dùng lại hash/freeze cũ khi prompt/schema/config đã đổi; không sửa artifact cũ để khớp.
- **Tech Lead:** duyệt phạm vi Sprint 13 cho FR10/NFR10 (SRS hiện còn ghi Sprint 12/Proposed) và Error Contract 408/multipart. **Dev 3/owner contract:** kiểm schema, ErrorCode/EventStage và OpenAPI. **Reviewer:** kiểm nhận lại PR; Dev 1 không tự ký các mục này.
- `test/frontend/test_evidence_panel.py` dùng import thật đúng bản `testing@c56a4fb9`, loại nhánh import gây conflict. Chưa merge toàn bộ `testing` vào nhánh này; người merge vẫn cần kiểm cập nhật mới phát sinh.
- Review đề nghị chuyển file kế hoạch Word từ `outputs/` sang `docs/`; thao tác bị Windows từ chối vì tệp đang được ứng dụng khác mở. Giữ nguyên một bản gốc, không tạo bản sao. Đây là việc tổ chức tài liệu còn lại, không phải kết quả model.

| Phần | Đầu ra Dev 1 | Kiểm nhận Dev 2 |
|---|---|---|
| Contract | Canonical models trong `schemas/models.py`, 5 JSON Schema summary trong `schemas/generated/` | Consumer/API deserialize đúng; không đổi default Q&A |
| Parser | TXT UTF-8/BOM, PDF text-only, source offsets NFC, hash và limits | PDF Dev thực tế, layout/read order, encrypted/scan/mixed và temp cleanup |
| Sections/planner | Rule-first, bounded fallback, protected decision, short/long batches | Heading biến thể, token/context trên model server thật |
| Generation | Generic JSON Gateway, prompt bundle, batch facts và summary | Qwen thật, structured JSON, role/condition/negation, truncation |
| QA/Gate | Independent inventory từ nguồn, claim/coverage verification, severity floors, repair một lần | Verifier thật trên mutation Dev, false positives/missed issues |
| API/UI | Endpoint multipart có auth/stream cap, tab Streamlit, source panel | Cài dependencies, chạy API/UI tests và live E2E |
| Runner/checker | Dev/official A/B/C, freeze, hashes, immutable completed runs/resume | Chạy trên clean checkout, kiểm model identity và thu artifact |
| Evaluator | Nhận số đếm atomic claims/decisions từ reviewer, xử lý failed docs/mẫu số | Gold và review độc lập; không lấy model tự chấm làm metric người |

Lượt triển khai đầu, Dev 1 không cài thêm dependencies hoặc chạy API/UI theo phân công. Trong lượt sửa CI ngày 29/11/2026, người dùng đã cho phép cài dependencies test API vào `.venv`: FastAPI, httpx và python-multipart. TestClient API và AppTest frontend đã được chạy; Streamlit dùng bản đã có trên máy, không cài thêm. Snapshot `api/openapi.json` đã được export bằng FastAPI và `--check` pass. Live model/API/UI trên môi trường Dev 2 và chất lượng pháp lý vẫn cần kiểm nhận riêng.

## Kiến trúc và các quyết định triển khai

1. Summary dùng `schema_version=week12_v1.0` tường minh. Q&A giữ `SCHEMA_VERSION=week10_v1.1` và 10 canonical schema Q&A; enum lỗi/stage được mở rộng cộng thêm.
2. `SourceRef.start/end` là Unicode code point trong **paragraph**, khoảng `[start,end)`. `JudgmentParagraph.char_start/end` là offset trong toàn normalized document. Quote/paragraph giữ nguyên whitespace; không strip rồi giữ offset cũ.
3. `document_sha256` băm bytes upload gốc. `normalized_text_sha256` băm UTF-8 NFC/LF. Dataset row `sha256` là hash bytes của tệp **đã ẩn danh**. Không thay ba giá trị cho nhau.
4. Hash model/config/manifest/output trong runner dùng `model_gateway.run_metadata.sha256_file`: normalize CRLF→LF cho UTF-8, raw bytes cho binary. Hash canonical JSON dùng key sort, compact separators, UTF-8 và cấm NaN. `dataset_ids_hash` băm danh sách ID có thứ tự bằng `summarization.manifest.canonical_hash`.
5. Mọi provider HTTP vẫn ở `model_gateway/`. `QwenGateway.generate_json()` không yêu cầu `answer/evidence_indices`; `generate()` Q&A được giữ. Budget callback tính từng physical retry và timeout còn lại.
6. FAST_PATH dùng một batch nguồn; implementation hiện dùng **extract rồi generate riêng**, chưa gộp hai việc thành một model call. LONG_PATH extract theo batch, giữ facts mâu thuẫn bằng ID riêng, generate từ ledger và protected decision. Inventory chạy riêng, không thấy summary/ledger; verify thấy summary + inventory + batch nguồn, bổ sung đầy đủ nguồn của claim liên batch trước khi kết luận hỗ trợ.
7. `batch_bytes` là giới hạn bảo thủ để chia nguồn, không phải tokenizer đo thật. Bộ đếm hiện dùng UTF-8 byte upper bound và reserve schema/instructions/output; từng call được kiểm trước khi gọi. Cấu hình mặc định `context_tokens=32768` là **giá trị phát triển chưa benchmark**, không chứng minh máy/model server hỗ trợ context đó. Dev 2 phải xác minh byte-bound/tokenizer và context server trước official.
8. Nếu ledger, protected decision, fallback classification hoặc verify prompt thực tế vượt context, service trả resource-limit; không cắt nguồn. Long Path có giới hạn, không hứa mọi PDF 50 trang đều xử lý được. Không có recursive ledger reduction hay claim-level verifier batching ở bản này.
9. Gate chỉ release khi verification complete và không CRITICAL/MAJOR. Semantic errors không được model hạ xuống MINOR; chỉ STYLE_WARNING là cảnh báo không chặn. Repair chỉ thay item IDs đã cho phép, không thêm quyết định thiếu hoặc mở rộng scope; omission nghiêm trọng hiện bị chặn, không tự chữa toàn summary.
10. Mọi model/verifier vẫn có thể sai dù JSON/schema hợp lệ. Source quote đúng chỉ chứng minh liên kết nguồn; chất lượng ngữ nghĩa/độ đủ inventory cần đo bằng reviewer và mutation thật.

## Giới hạn parser cần kiểm nhận

- PDF có logo/ảnh nhỏ và có text được nhận trong ngưỡng `max_image_area_fraction`; vùng ảnh lớn hoặc trang ảnh không có text trả OCR_REQUIRED. Heuristic diện tích vẫn có thể từ chối bảo thủ hoặc bỏ sót chữ nhỏ trong ảnh; Dev 2 cần kiểm mixed PDF và không dùng tài liệu mất nguồn làm benchmark đạt.
- `get_text(sort=True)` chưa bảo đảm thứ tự đúng cho mọi layout nhiều cột. Dev 2 phải rà coverage/read order trên Dev; tài liệu phức tạp không đạt thì ghi incident và điều chỉnh parser trước freeze. Không dùng output sai thứ tự làm gold.
- Domain guard dựa từ khóa bản án/HNGĐ, không phải bộ phân loại pháp lý đã đánh giá. Kiểm false positives/negatives trên Dev.
- Không có OCR, DOCX upload, external retrieval hoặc embedding/index bản án.

## Cài môi trường thuộc Dev 2

Chạy ở root repo bằng PowerShell. Không sửa YAML retrieval/reranking hoặc freeze Q&A để chạy summary.

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-summarization.txt
# Khi kiểm toàn bộ Q&A: cài cả requirements.txt trên môi trường phù hợp.
python -m pip freeze > <thu_muc_run_ngoai_repo>\environment.txt
```

File requirements summary ghi khoảng phiên bản tương thích, **chưa phải lock đã chạy thử**. Dev 2 lưu versions thực tế cùng runtime/hardware và báo bất kỳ incompatibility nào. Không đưa key vào file môi trường bàn giao.

## Kiểm tra code trước model

```powershell
python -m pytest test/summarization test/schemas/test_contracts.py -q
python -m pytest test/api/test_summarize.py -q
python -m pytest test/api test/e2e test/orchestration test/schemas test/frontend -q
python -m schemas.models
python -m api.export_openapi
python -m api.export_openapi --check
git diff -- api/openapi.json schemas/
```

JSON Schema và OpenAPI summary đã được sinh ở Dev 1. Dev 2 kiểm `--check` trên môi trường bàn giao; khi sửa contract phải export/review snapshot trong cùng PR. Không bỏ test lỗi vì thiếu dependency để báo PASS. Không chạy full suite song song với benchmark latency.

Fixture `test/fixtures/summarization/response_pass.json` và `response_qa_failed.json` hoàn toàn synthetic, `provenance.mock=true`; chỉ dùng contract/UI test, không dùng để chứng minh inference thật. Fake provider chỉ nằm trong test và không có cờ API/official bật fake.

## Cấu hình riêng cho summary

Copy model config vào nơi phù hợp rồi chỉnh trên Dev; không đổi file Q&A đang freeze. API hỗ trợ:

```powershell
$env:LEGAL_RAG_SUMMARIZATION_CONFIG = 'D:\summary-config\summarization.yaml'
$env:LEGAL_RAG_SUMMARIZATION_MODEL_CONFIG = 'D:\summary-config\qwen.yaml'
$env:LEGAL_RAG_API_KEYS = '<key_cua_backend>'
$env:LEGAL_RAG_PIPELINE_MODE = 'mock' # Chỉ mock Q&A khi thử summary riêng; summary vẫn gọi model thật.
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Service summary nạp Gateway lazy ở request đầu. Parser/summary không khởi tạo ES/Qdrant. Summary dùng semaphore API chung với Q&A; request đang chạy trong worker thread có thể tiếp tục sau client disconnect, nhưng vẫn chịu budget/deadline ở từng call. Không tuyên bố nút đóng UI đã hủy inference trên provider.

Ở terminal UI:

```powershell
$env:LEGAL_RAG_API_KEY = '<cung_key_backend>'
$env:LEGAL_RAG_SUMMARY_API_URL = 'http://127.0.0.1:8000/api/v1/summarize'
$env:LEGAL_RAG_SUMMARY_TIMEOUT_SECONDS = '960'
python -m streamlit run frontend/streamlit_app.py
```

Không public endpoint model ra Internet. Nếu máy khác gọi, dùng cơ chế mạng/auth được nhóm cho phép; UI chỉ gọi API. Không dùng giá trị key mẫu làm production key.

## Dataset manifest

Đặt tệp nguồn **đã ẩn danh** bên trong thư mục chứa manifest. Paths không được thoát ra ngoài thư mục đó. Dùng ID kỹ thuật ASCII, không tên người/tên tệp nhạy cảm. Một input giống hệt ở hai split bị checker chặn; gần trùng cần audit riêng của Dev 2/reviewer.

```json
{
  "dataset_version": "family_judgment_v1",
  "documents": [
    {"id": "DEV_001", "split": "Dev", "path": "dev/DEV_001.txt", "media_type": "text/plain", "sha256": "<SHA256_BYTES_ANONYMIZED_FILE>"},
    {"id": "TEST_001", "split": "Test", "path": "test/TEST_001.pdf", "media_type": "application/pdf", "sha256": "<SHA256_BYTES_ANONYMIZED_FILE>"}
  ]
}
```

Ví dụ chỉ minh họa shape; official yêu cầu đủ 10 Dev + 20 Test. Chưa có dataset/gold thật được thêm vào repo trong task Dev 1.

## Smoke và chạy Dev

Lấy model digest/Ollama version thật trên máy phục vụ. CLI kiểm live identity trước sinh, không lấy hai tham số bên dưới thay cho probe.

```powershell
python scripts/run_judgment_summarization.py preflight `
  --dataset D:\summary-data\dataset.json --split Dev `
  --config D:\summary-config\summarization.yaml `
  --model-config D:\summary-config\qwen.yaml `
  --model-digest '<digest_thuc_te>' --ollama-version '<version_thuc_te>'

python scripts/run_judgment_summarization.py run `
  --dataset D:\summary-data\dataset.json --split Dev --experiment C `
  --config D:\summary-config\summarization.yaml `
  --model-config D:\summary-config\qwen.yaml `
  --model-digest '<digest_thuc_te>' --ollama-version '<version_thuc_te>' `
  --output D:\summary-runs\dev_c_001

python scripts/run_judgment_summarization.py verify D:\summary-runs\dev_c_001
```

`preflight` chỉ kiểm input/provenance, in `INPUTS_VALID_NOT_MODEL_VERIFIED`, không gọi inference và không phê duyệt cấu hình. Đo Dev trước: short/long, số/ngày/vai trò/phủ định, inventory omission, verify overflow, repair, OOM/timeout/unavailable, API/UI, cold/warm latency và bộ nhớ.

## Freeze và official A/B/C

1. Dev hoàn tất, rubric/gold đã có reviewer độc lập; không tuning bằng Test.
2. Commit code và export snapshots; dùng clean checkout. Output đặt **ngoài repo** để không tự làm dirty working tree.
3. Chạy `preflight --split Test` với các tham số dataset/config/model identity như lệnh Dev để lấy template `frozen` đúng 20 IDs Test. Preflight chỉ băm/kiểm metadata, không sinh câu trả lời. Không thêm `--official` khi đang tạo template; preflight official cần freeze đã được xác nhận. Không nhập hash ngẫu nhiên hoặc dùng hash ID của Dev thay Test.
4. File freeze có `approved_by`, `gold_sha256` đúng 64 hex, `server_num_ctx`, `token_counter_verified=true`, và `frozen` gồm các trường do `freeze_values()` trong runner xác định. Chỉ người có thẩm quyền xác nhận mới điền approval; code Dev 1 không điền thay. Không đổi code/config sau khi pin freeze.
5. Khóa thời gian dùng GPU; chạy A, B, C vào ba thư mục mới. A/B evaluation-only; API không cho tắt Gate.

```powershell
python scripts/run_judgment_summarization.py run `
  --dataset D:\summary-data\dataset.json --split Test --official --experiment C `
  --config D:\summary-config\summarization.yaml --model-config D:\summary-config\qwen.yaml `
  --model-digest '<digest_thuc_te>' --ollama-version '<version_thuc_te>' `
  --freeze D:\summary-freeze\approved.json --output D:\summary-runs\test_c_001
```

Đổi `--experiment A/B` và output tương ứng cho hai baseline. Baseline A quá context giữ nguyên lỗi trong mẫu số, không chuyển ngầm sang pipeline long. Test không có `--official` bị từ chối. Completed runs không được resume hay ghi đè.

Artifact gồm `results.jsonl`, `errors.jsonl`, `run_manifest.json`, `SHA256SUMS.json`; official có bản copy `freeze.json`. Mỗi lỗi vẫn có một record theo ID trong results và errors. QA_FAILED là business outcome, không xóa khỏi mẫu số.

Resume chỉ dùng sau lần dừng có checkpoint hoàn chỉnh, cùng SHA/config/freeze/experiment và thư mục cũ, thêm `--resume` vào chính lệnh run. Nó bỏ qua **mọi ID đã ghi**, kể cả lỗi; không sinh lại để chọn bản tốt. Nếu process bị kill giữa append/checkpoint, checksum hoặc lock có thể không khớp: dừng kiểm incident trước, không tự sửa raw/checksum hay xóa lock khi chưa chắc process cũ đã kết thúc. Tạo lượt mới nếu cần chạy lại theo policy đã duyệt.

## Chấm và metric

Reviewer nhận bản ẩn nhãn, không giữ bảng mapping. Gold phải đối chiếu nguồn; người tuning/giữ nhãn không được ghi là người chấm mù độc lập. Review JSON là danh sách đủ mọi ID, mỗi bản gồm:

```json
[
  {"id": "TEST_001", "total_claims": 10, "supported_claims": 9,
   "gold_critical": 5, "omitted_critical": 1, "gold_decisions": 2, "covered_decisions": 2,
   "all_decisions_exact": true, "expert_scores": [4, 4, 5, 4, 4]}
]
```

Năm điểm theo thứ tự factual correctness, critical completeness, decision preservation, legal coherence/attribution, readability; weights 30/25/25/10/10. Sai quyết định chính thì điểm tối đa 2. Không suy các số đếm này từ verifier của chính pipeline.

```powershell
python scripts/run_judgment_summarization.py evaluate D:\summary-runs\test_c_001 `
  --reviews D:\summary-review\c_reviews.json --gold D:\summary-review\frozen_gold.json
```

C báo AR, FA micro/macro trên accepted, CFO trên toàn Test và accepted, DC toàn Test, DA accepted và Expert Quality. Không phát hành/technical error được tính là chưa cung cấp critical facts/decisions. AR=0 không đạt. A/B báo generation rate và metric trên generated baseline outputs, **không** gán acceptance/Gate PASS; không dùng chúng để xác nhận production quality.

Gold JSON là danh sách đủ 20 records có `id`, `source_sha256`, `critical_facts` (danh sách atomic facts đã review) và `decisions` (danh sách quyết định có nguồn đã review). Official evaluator đối chiếu hash gold với freeze, ID/source hash và hai mẫu số gold trong review với độ dài các danh sách. Nội dung từng fact/decision phải có nguồn và được reviewer kiểm; checker mẫu số không thay review pháp lý. Kết quả metric kèm hash reviews/gold/run manifest/evaluator để tái kiểm.

## Cổng hoàn tất còn chờ Dev 2

- [ ] Cài dependencies, lưu versions và kiểm tương thích FastAPI/Starlette/multipart/Streamlit.
- [ ] Chạy test API/UI và toàn bộ hồi quy yêu cầu; export/review OpenAPI snapshot.
- [ ] Kiểm read order/coverage của PDF thật; chốt policy PDF ảnh/logo/layout phức tạp.
- [ ] Model/tokenizer/server context đã đo; điều chỉnh context/output/batch/budget trên Dev.
- [ ] Model smoke short/long, mutation verifier, one repair/reverify, lỗi và concurrency có evidence.
- [ ] Benchmark/gold 10 Dev + 20 Test hợp lệ và reviewer độc lập sẵn sàng.
- [ ] Freeze được xác nhận; official A/B/C đủ ID, checker pass; metric được chấm thật.

Chỉ sau các bước trên mới kết luận Implementation Complete/Quality Target Met theo kế hoạch. Test synthetic pass không thay các bằng chứng này.

## Kiểm tra Dev 1 đã thực hiện ngày 29 tháng 11 năm 2026

- `python -m pytest test/summarization test/schemas/test_contracts.py test/generation test/model_gateway test/orchestration test/schema_test.py -q`: **475 passed**. Bao gồm parser PDF thật bằng PyMuPDF đã có sẵn, model transport giả, source/coverage, Gate/repair, checker mismatch, metric và hồi quy Q&A trong các nhóm nêu trên.
- Ruff trên toàn bộ Python mới và các module Python đã chỉnh: **All checks passed**.
- Parse AST các module business/API/UI/runner mới: **15 files OK**; không import/cần chạy FastAPI hay Streamlit để kiểm cú pháp.
- `python -m schemas.models`: đã sinh schema và kiểm khớp với canonical models qua test.
- `git diff --check`: sạch. Không sửa các YAML/freeze retrieval/reranking Q&A.
- Chưa chạy API/UI/OpenAPI export/live Qwen/official benchmark; môi trường hiện không có FastAPI, multipart, Streamlit và Dev 1 không cài thêm theo yêu cầu. Các test API/UI mới không được tính vào 475 test đã pass.
- Chưa commit/push trong lượt triển khai; chưa có bằng chứng chất lượng model hoặc chữ ký reviewer. Thư mục `outputs/` và file kế hoạch 2 Dev có từ trước, không phải output benchmark mới.

### Sửa CI và kiểm tra bổ sung ngày 29 tháng 11 năm 2026

- Đã tái hiện lỗi collection: unit test evidence panel thay `sys.modules["streamlit"]` bằng MagicMock toàn tiến trình, làm `streamlit.testing.v1` không import được. Mock nay chỉ dùng trong phạm vi import khi Streamlit thật chưa cài; không thay package thật.
- Thêm `test/__init__.py` để import helper `test.summarization` không trùng package `test` của Python distribution trên CI.
- Thêm python-multipart vào `requirements.txt` vì CI cài file này; dependency riêng ở requirements summary chưa đủ cho job CI chung.
- Sinh lại `api/openapi.json` bằng FastAPI và cập nhật test path/security cho `/api/v1/summarize`; `python -m api.export_openapi --check` pass.
- Sau khi người dùng cho phép, cài dependencies test API vào `.venv`: FastAPI 0.165.0, Starlette 1.10.0, python-multipart 0.0.34; httpx 0.28.1 đã có. Streamlit 1.60.0 dùng bản có sẵn ở Python hệ thống, không cài thêm vào `.venv`.
- API/e2e/orchestration/schema/summarization: **471 passed, 1 skipped**. Frontend với AppTest thật: **21 passed**.
- Toàn bộ suite theo pytest.ini, bật HF_HUB_OFFLINE và thêm đường dẫn site-packages hệ thống sau `.venv` để dùng Streamlit đã cài: **2123 passed, 2 skipped, 512 subtests passed**, 186.30 giây. Đây là kết quả local, chưa phải lượt CI GitHub mới.
- Ruff theo bộ rule CI và `git diff --check` pass. Không chạy model thật hoặc sửa test để skip lỗi mới. Bản sửa cần commit/push để CI kiểm lại trên Ubuntu.
