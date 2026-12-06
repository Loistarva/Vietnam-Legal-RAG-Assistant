# Legal Judgment Summarization — bàn giao Dev 2

Cập nhật 04/12/2026. Nhánh: `feature/Legal-Judgment-Summarization`, PR #72.
Phân công hai người: **Dev 1 viết logic/test; Dev 2 chuẩn bị môi trường và chạy model**.

## 1. Chốt trạng thái trước khi chạy

- Đã đồng bộ commit `2fb7175c` (UI upload trong RAM, repair có fact_ids, verify theo batch).
- Bản vá đi kèm tài liệu này sửa LONG_PATH: tính cả metadata, section và JSON escaping trong ngân sách nguồn; planner và extract/inventory dùng chung payload; không cắt mất văn bản. Test synthetic kiểm nhiều đoạn ngắn, ký tự escape, offset liên tục, giới hạn context và lỗi nguồn không thể vừa budget.
- Đã có API `/api/v1/summarize`, tab Streamlit, schema, parser, planner, ledger, prompt `judgment_summary_v2`, QA/Inventory/Gate/repair, runner/checker/evaluator. Ma trận [FR10/NFR10](requirements_traceability.md#fr10-tóm-tắt-bản-án-pháp-luật) ghi bằng chứng offline và phần còn chờ thực nghiệm.
- **Chưa kết luận Implementation Complete hoặc Quality Target Met**: còn review/CI/merge, live trên bản sửa cuối, benchmark/gold, official và đánh giá độc lập. FR10/NFR10 vẫn Proposed trong SRS; cần Tech Lead xác nhận.
- Lấy SHA bàn giao từ commit chứa bản cập nhật này, rồi kiểm CI của chính SHA đó. Không dùng tên branch làm định danh freeze vì branch có thể tiếp tục thay đổi.

```powershell
git fetch origin
git switch feature/Legal-Judgment-Summarization
git pull --ff-only origin feature/Legal-Judgment-Summarization
git status --short
$SummaryCodeSha = git rev-parse HEAD
$SummaryCodeSha
```

Chỉ chạy official từ checkout sạch ở SHA đã review/push và CI xanh. Không reset/stash ghi đè sửa dở trên máy Dev 2. Nếu có thay đổi sau freeze thì tạo freeze/lượt chạy mới, giữ nguyên artifact cũ.

## 2. Bằng chứng đã có và giới hạn

Handoff trước ghi nhận smoke ngắn của reviewer ngày 01/12/2026:

| Mục | Giá trị ghi nhận |
| --- | --- |
| Model/server | Ollama 0.40.19; qwen2.5:7b |
| Digest | `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e` |
| Input | `test/fixtures/summarization/short_judgment.txt` |
| Prompt | judgment_summary_v2; hash `85b52b923c72bc80bb9c588c90bb3ddfad840245ce0ed99e4536247f9fbc8236` |
| Runtime | num_ctx=32768, num_predict=2048, temperature=0.0 |
| Override của reviewer | timeout_seconds=600; deadline_seconds=1800, chỉ in-memory |
| Kết quả | PASS, verification_complete=true, issues=[], repair_attempts=0 |
| Tài nguyên | FAST_PATH, 4 logical calls, 49,72 s; extract/generate/inventory/verify: 14,16/17,49/14,73/3,34 s |
| Output | arguments PRESENT 1; court_reasoning PRESENT 1; decision PRESENT 2; facts/legal_issues NOT_STATED |

Đây là ghi nhận lịch sử, không phải lượt do Dev 1 chạy lại hoặc bằng chứng cho SHA bàn giao mới. Hai lần review schema/fallback trước đó đã đóng; lỗi C từng QA_FAILED đã có smoke PASS sau sửa. Vẫn phải chạy ngắn và dài trên SHA cuối. Không lấy số đo laptop reviewer làm benchmark sản phẩm.

Kết quả offline của lượt bàn giao được ghi ở phần 10 sau khi chạy xong. Các fixture/fake Gateway có `mock=true`, không dùng làm artifact model thật. Không sửa `reports/week13/dev3_summarization_contract_audit.md` để ký xác nhận thay Dev 3.

## 3. Môi trường và kiểm tra offline trước GPU

Dev 2 dùng môi trường phù hợp với requirements, lưu phiên bản thực tế; không cần huấn luyện/fine-tune. Các đường dẫn bên dưới là ví dụ: tạo thư mục riêng **ngoài checkout** cho dữ liệu, config, run, gold và khóa chấm.

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-summarization.txt
# Cài thêm requirements.txt khi cần full suite/Q&A trên máy thực nghiệm.
$env:HF_HUB_OFFLINE = '1'
python -m pytest
python -m api.export_openapi --check
python -m ruff check --select E9,F63,F7,F82 .
git diff --check
```

`HF_HUB_OFFLINE=1` chỉ ngăn tải Hugging Face trong test, không biến summary thành model giả. Khi cần tải model/tokenizer cho thực nghiệm, Dev 2 thực hiện riêng trước lượt đo. Không chạy pytest song song khi đo latency.

Nếu schema/OpenAPI thay đổi, chạy `python -m schemas.models` và `python -m api.export_openapi`, review diff, commit lại và chạy CI trước khi khóa SHA mới. Không chỉnh snapshot chỉ để checker xanh.

Lưu `python --version`, `pip freeze`, OS/CPU/RAM/GPU/VRAM, Ollama version, model digest, base_url đã loại credentials, cấu hình Q&A/summary. Lưu ngoài repo, không kèm API key, PII hoặc `.env`.

## 4. Việc cần chạy thật — thứ tự và điều kiện đạt

| Bước | Dev 2 chạy/đo | Bằng chứng và tiêu chí kiểm nhận |
| --- | --- | --- |
| 1. Model/context | Probe model digest/server, tokenizer hoặc kiểm định byte-bound, num_ctx/num_predict, cold/warm | Identity thật khớp CLI; server context đáp ứng config; không ghi token counter verified nếu chưa kiểm |
| 2. Smoke ngắn | Fixture ngắn qua pipeline C ở SHA bàn giao | PASS, đủ quyết định, source refs đúng, verification_complete; có raw artifact/checksum/provenance |
| 3. Bản dài | Bản án 10–15 trang thuộc Dev; có nhiều đoạn ngắn, quyết định cuối, phủ định/số/ngày | Ghi path/batches/coverage/calls/tokens, không silent truncation. Chứng minh LONG_PATH bằng provenance; số trang không tự bảo đảm chọn LONG |
| 4. PDF thực | PDF text, logo nhỏ, nhiều cột, scan/mixed, encrypted, quá size/page | Đối chiếu read order và coverage với bản gốc; loại đúng hoặc ghi incident, không lấy parser sai làm gold |
| 5. QA/repair | Mutation Dev: số tiền, ngày, vai trò, phủ định, thiếu quyết định, nguồn sai; lỗi repairable | Báo true/false positives và misses; repair <=1, chỉ đúng item, reverify đầy đủ; lỗi còn nghiêm trọng thì summary=null |
| 6. Provider lỗi | Server tắt, timeout chủ động, output hỏng/truncated, lỗi khi repair/reverify | 503/504/502 đúng contract; không đổi lỗi hạ tầng thành kết quả rỗng/PASS; không hiển thị draft hoặc log nguồn |
| 7. API/UI | Upload, auth, 413/415/422/408, PASS/QA_FAILED, source panel, retry, client disconnect | Ảnh màn hình đã che dữ liệu + HTTP metadata/trace an toàn; không dùng ảnh thay manifest; kiểm cleanup và RAM |
| 8. Xen Q&A | Q&A → summary → Q&A; đồng thời và quá slot | Ghi load duration/latency p50/p95, queue/error và peak RAM/VRAM; không starvation. Không dùng Q&A mock làm bằng chứng chia sẻ GPU |

Byte UTF-8 hiện là upper bound bảo thủ, không phải số token đo thật. `batch_bytes=8000` giới hạn text cho LONG; envelope JSON còn bị giới hạn context. Mọi prompt thật vẫn qua ModelCaller; ledger/protected decision/verify quá lớn có thể trả DOCUMENT_LIMIT_EXCEEDED, không cắt nguồn để lấy PASS.

Cấu hình phát triển mặc định: context 32768, output 2048, deadline 900 s, max_llm_calls 64, max_total_tokens 300000, repair <=1; chưa phải cấu hình đã đo cho bản án dài. Chỉ điều chỉnh trên Dev, ghi lý do và freeze mới. Không đổi YAML retrieval/reranking hoặc freeze Q&A để chạy summary.

Q&A dùng context 8192 và summary 32768 có thể làm Ollama nạp lại model. Semaphore summary riêng chỉ cách ly slot API, không cách ly GPU. Ưu tiên Ollama riêng cho summary qua `LEGAL_RAG_SUMMARIZATION_MODEL_CONFIG`/base_url; nếu dùng chung server phải đo và công bố giới hạn.

## 5. Chuẩn bị 10 Dev / 20 Test và gold — không cần Qwen

Cần người cung cấp dữ liệu có quyền sử dụng và reviewer pháp lý; Dev 1 không tự tạo bản án, gold hoặc chữ ký để lấp mẫu.

1. Thu 30 bản án HNGĐ hợp lệ, ẩn danh toàn văn và metadata/tên file; lưu bản đối chiếu và căn cứ quyền sử dụng ở nơi riêng được phép.
2. Dùng ID kỹ thuật; audit gần trùng theo vụ án/nguồn và nội dung, không chỉ hash/tên file. Cùng vụ/phiên bản phải ở cùng split. Ghi phương pháp, ngưỡng, cặp flagged và kết luận reviewer.
3. Chia 10 Dev / 20 Test trước tuning. Không mở Test cho người tuning. Không đưa raw PII lên Git/CI/ảnh chụp.
4. Reviewer lập gold từ bản gốc đã ẩn danh, không dùng output LLM làm ground truth. Mỗi critical fact/decision có ref tới paragraph + quote/offset sau chuẩn hóa; phân biệt lời trình bày và phán quyết, bảo toàn phủ định/điều kiện/ngoại lệ.
5. Lưu hồ sơ reviewer, thời điểm khóa, phiên bản rubric, quyền truy cập và người duyệt. Không đưa các trường hồ sơ bổ sung vào dataset.json nếu consumer chưa hỗ trợ; giữ sidecar riêng.

Dataset JSON tối thiểu; source nằm trong thư mục chứa manifest, không có đường dẫn thoát ra ngoài:

```json
{"dataset_version":"family_judgment_v1","documents":[
  {"id":"DEV_001","split":"Dev","path":"dev/DEV_001.txt","media_type":"text/plain","sha256":"<raw bytes SHA-256 của tệp đã ẩn danh>"},
  {"id":"TEST_001","split":"Test","path":"test/TEST_001.pdf","media_type":"application/pdf","sha256":"<raw bytes SHA-256 của tệp đã ẩn danh>"}
]}
```

Đây là shape mẫu, chưa đủ 30 bản. Raw source hash dùng `hashlib.sha256(Path(path).read_bytes()).hexdigest()`; **khác** `sha256_file` chuẩn hóa LF cho UTF-8 của config/artifact trong repo. `document_sha256` băm bytes upload; `normalized_text_sha256` băm văn bản NFC/LF. Không hoán đổi các hash này.

Gold JSON là danh sách đủ ID Test, mỗi record:

```json
{"id":"TEST_001","source_sha256":"<hash bytes source đã khóa>",
 "critical_facts":[{"id":"CF001","text":"<fact đã được người kiểm>","source_refs":["<ref đã kiểm>"]}],
 "decisions":[{"id":"D001","text":"<quyết định đã được người kiểm>","source_refs":["<ref đã kiểm>"]}]}
```

Các phần tử chỉ minh họa nội dung người phải điền; checker hiện kiểm hash/ID/mẫu số, không thay review ngữ nghĩa hoặc kiểm đủ schema của annotation gold. Mỗi ref thực tế phải có document_id, paragraph_id, start/end và quote để đối chiếu, không giữ chuỗi placeholder.

## 6. Preflight và chạy Dev

```powershell
$SummaryDataset = 'D:\summary-data\dataset.json'
$SummaryConfig = 'D:\summary-config\summarization.yaml'
$SummaryModelConfig = 'D:\summary-config\qwen.yaml'
$SummaryDigest = '<digest đã probe trên máy Dev 2>'
$SummaryOllamaVersion = '<phiên bản đã đo>'

python scripts/run_judgment_summarization.py preflight `
  --dataset $SummaryDataset --split Dev --config $SummaryConfig `
  --model-config $SummaryModelConfig --model-digest $SummaryDigest `
  --ollama-version $SummaryOllamaVersion

python scripts/run_judgment_summarization.py run `
  --dataset $SummaryDataset --split Dev --experiment C --config $SummaryConfig `
  --model-config $SummaryModelConfig --model-digest $SummaryDigest `
  --ollama-version $SummaryOllamaVersion --output D:\summary-runs\dev_c_001

python scripts/run_judgment_summarization.py verify D:\summary-runs\dev_c_001
```

Preflight không gọi inference/probe, chỉ in INPUTS_VALID_NOT_MODEL_VERIFIED và template chưa duyệt; các tham số identity là giá trị mong đợi. `run` mới probe live trước sinh. Output phải mới; completed run không được ghi đè/resume. Sai input/config/hash phải bị từ chối, không sửa input Test để thử checker.

## 7. Chạy API/UI thật

```powershell
$env:LEGAL_RAG_SUMMARIZATION_CONFIG = $SummaryConfig
$env:LEGAL_RAG_SUMMARIZATION_MODEL_CONFIG = $SummaryModelConfig
$env:LEGAL_RAG_API_KEYS = '<key riêng, không ghi vào artifact>'
$env:LEGAL_RAG_PIPELINE_MODE = 'mock'
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

`mock` ở đây chỉ mock Q&A để thử summary riêng; summary vẫn dùng model thật, không khởi tạo ES/Qdrant. Đổi sang `live` với hạ tầng Q&A thật khi đo xen hai tính năng. Summary semaphore riêng mặc định 1 qua LEGAL_RAG_SUMMARY_MAX_CONCURRENCY. Upload giữ RAM, không phải dịch vụ lưu trữ; đóng UI không bảo đảm hủy inference, budget/deadline vẫn áp dụng.

Terminal UI riêng, điền cùng key:

```powershell
$env:LEGAL_RAG_API_KEY = '<cùng key backend>'
$env:LEGAL_RAG_SUMMARY_API_URL = 'http://127.0.0.1:8000/api/v1/summarize'
$env:LEGAL_RAG_SUMMARY_TIMEOUT_SECONDS = '960'
python -m streamlit run frontend/streamlit_app.py
```

Nếu deadline đã được đổi sau đo Dev, timeout UI phải phù hợp; không tăng timeout để giấu resource issue. UI chỉ gọi API; chỉ model_gateway gọi provider HTTP.

## 8. Freeze, official A/B/C và review độc lập

Điều kiện mở Test: Dev đã kiểm nhận; gold/rubric/near-duplicate audit được reviewer xác nhận; Tech Lead phê duyệt policy; model/context/token counter đã đo; checkout sạch và CI đúng SHA.

1. Preflight `--split Test` (chưa `--official`) để lấy freeze_template. Lưu nguyên phần frozen; không nhập hash ngẫu nhiên. `preflight` không tự ghi file freeze.
2. Người có thẩm quyền điền approved_by, gold_sha256 (hash LF theo sha256_file), server_num_ctx và token_counter_verified. Bản mẫu có null/false là **chưa duyệt**.
3. Preflight lại với `--split Test --official --freeze ...`; nếu không đạt thì dừng. Không đổi code/prompt/schema/profile/config sau khóa.
4. Chạy cả A/B/C trên cùng 20 ID và freeze. A/B chỉ dùng đánh giá, không có Gate production; C là pipeline có kiểm chứng. Không bỏ ID lỗi khỏi mẫu số.

```powershell
foreach ($SummaryExperiment in @('A','B','C')) {
  $SummaryOutput = "D:\summary-runs\test_${SummaryExperiment}_001"
  python scripts/run_judgment_summarization.py run `
    --dataset $SummaryDataset --split Test --official --experiment $SummaryExperiment `
    --config $SummaryConfig --model-config $SummaryModelConfig `
    --model-digest $SummaryDigest --ollama-version $SummaryOllamaVersion `
    --freeze D:\summary-freeze\approved.json --output $SummaryOutput
  if ($LASTEXITCODE -ne 0) { throw "Dừng: kiểm incident trước khi chạy nhánh tiếp theo" }
  python scripts/run_judgment_summarization.py verify $SummaryOutput
  if ($LASTEXITCODE -ne 0) { throw "Artifact không qua verify" }
}
```

Runner xuất results.jsonl, errors.jsonl, run_manifest.json, SHA256SUMS.json và freeze.json cho official. Lỗi kỹ thuật vẫn chiếm một ID; QA_FAILED là outcome nghiệp vụ. Baseline A quá context giữ nguyên lỗi, không chuyển ngầm sang LONG_PATH. Resume chỉ khi checkpoint hợp lệ, chưa complete, cùng SHA/config/freeze/experiment; không xóa lock hoặc sửa checksum để chọn sinh lại output tốt.

Người điều phối **độc lập** tạo blind IDs/seed mới và giữ mapping ngoài repo. Phiếu chung chỉ gồm nội dung đồng nhất giữa các nhánh; không lộ experiment, prompt hash, đường dẫn, trace/Gate hay structured citation riêng một nhánh. Chất lượng blind riêng; kiểm nguồn/Gate sau khóa điểm với quyền truy cập tách biệt. Người tuning/giữ mapping không được ký là reviewer chấm mù độc lập.

Review JSON đủ mọi ID; năm expert_scores theo thứ tự factual correctness, critical completeness, decision preservation, legal coherence/attribution, readability; weights 30/25/25/10/10:

```json
[{"id":"TEST_001","total_claims":10,"supported_claims":9,
  "gold_critical":5,"omitted_critical":1,"gold_decisions":2,"covered_decisions":2,
  "all_decisions_exact":true,"expert_scores":[4,4,5,4,4]}]
```

Các số trên chỉ minh họa, không phải phiếu chấm thật. Reviewer ghi riêng rationale/ref, loại hallucination, key-fact recall và bất đồng; raw counts không suy từ verdict của chính pipeline. Sai/thiếu quyết định chính áp hard gate, expert tối đa 2. Nonreleased/technical error tính toàn bộ critical facts là thiếu và decisions chưa phủ trong mẫu số toàn Test.

```powershell
python scripts/run_judgment_summarization.py evaluate D:\summary-runs\test_C_001 `
  --reviews D:\summary-review\c_reviews.json --gold D:\summary-review\frozen_gold.json
```

Lặp evaluate cho A/B với phiếu tương ứng. Lưu stdout metric và SHA-256 của metric bên ngoài raw run (không sửa raw/checksum); evaluator gắn hash reviews/gold/manifest/code. C báo AR, FA micro/macro, CFO toàn Test + accepted, DC toàn Test, DA accepted và expert quality. A/B báo generation rate, không gán acceptance/Gate PASS. AR=0 không đạt; FA>=90%, CFO<10%, DA/DC=100%, expert>=4/5 và source validity 100% cần review thật. Không coi quality_target_met của evaluator là nghiệm thu đủ usability, privacy, source validity hoặc pháp lý.

## 9. Usability và gói trả về

Usability không cần model chạy lại nếu dùng output đã sinh và quy trình được duyệt chỉ đo việc đọc/tìm thông tin. Người dùng thực tế thực hiện cùng nhiệm vụ lấy năm nhóm thông tin, so sánh toàn văn với summary; phân bố/cân bằng thứ tự để hạn chế nhớ đáp án. Khóa tài liệu, nhiệm vụ, tiêu chí đúng, cách bấm giờ, xử lý thiếu quyết định/lỗi và mẫu số trước đo. Không loại QA_FAILED để làm đẹp thời gian; báo riêng accessibility/accuracy và trường hợp không hoàn thành.

Phiếu thu thập tối thiểu (lưu ngoài repo): participant_id ẩn danh, document_id, condition (full_text/summary), order, task_id, time_seconds, completed, correct, incident. Báo N người/tài liệu/nhiệm vụ, thời gian từng điều kiện, giảm theo `(T_full - T_summary) / T_full * 100%`, accuracy và giới hạn thiết kế. Chỉ công bố đạt giảm >=40% khi dữ liệu thật và phương pháp/mẫu số đã được duyệt; không suy từ latency model hoặc cảm nhận Dev.

Dev 2 gửi lại một receipt an toàn liên kết artifact riêng:

- git_sha + URL CI + trạng thái review/merge; dataset/gold/config/prompt/profile/schema hashes; người phê duyệt freeze.
- environment/hardware/model identity và cấu hình thực tế; số đo cold/warm, latency stage/total, token/calls, peak RAM/VRAM, context reload.
- mỗi lượt: experiment/split/output location/checksum manifest, đủ ID/error IDs; smoke short/long, fault/repair/concurrency và API/UI evidence.
- near-duplicate/data rights/ẩn danh/gold sign-off; reviewer identity/independence; phiếu khóa điểm và metric đủ mẫu số; báo usability riêng.
- incidents, quyết định còn chờ và kết luận tách Implementation Complete / Quality Target Met. Không chia sẻ seed/mapping cùng phiếu mù.

Nếu thiếu dữ liệu/quyền sử dụng/reviewer/chữ ký, ghi BLOCKED kèm owner và việc cần cung cấp; không tự ký thay. Dev 2 chạy model và phối hợp thu dữ liệu, người cung cấp/reviewer pháp lý chịu trách nhiệm nội dung gold, Tech Lead duyệt freeze/nghiệm thu.

## 10. Kiểm chứng offline của Dev 1 ngày 04/12/2026

- Full pytest theo pytest.ini, HF_HUB_OFFLINE=1: **2318 passed, 2 skipped, 512 subtests passed** (178,16 s), gồm API, frontend AppTest, schemas và hồi quy Q&A. Sau lượt này bổ sung một meta-test kiểm mã req FR10/NFR10; meta-test đã được chạy trong suite req bên dưới.
- `pytest -q -m req`: **676 passed, 1 skipped, 1644 deselected** (45,43 s), gồm meta-test chặn marker FR10/NFR10 không tồn tại trong SRS. Marker AC được thêm cho budget/coverage/caps và scoped repair; marker không thay bằng chứng live.
- Hai skip toàn suite có từ trước: parser không có sample unparseable để tham số hóa; API clarification chuyển sang tập câu âm v2. Không bỏ qua test summary để có kết quả xanh.
- `python -m schemas.models`: sinh lại snapshot, không có diff schema. `python -m api.export_openapi --check`: PASS. Ruff bộ CI toàn repo, Ruff đầy đủ trên các file Python chỉnh và `git diff --check`: PASS.
- Môi trường: Windows, Python 3.14.3, .venv hiện có. Streamlit dùng site-packages hệ thống đã cài, thêm sau đường dẫn .venv khi chạy pytest; không cài thêm model/dependencies. Pytest dùng thư mục tạm mới trong `.local/` vì thư mục pytest tạm hệ thống bị từ chối quyền. Không sửa policy test/CI để che lỗi môi trường.
- CLI có test preflight không tạo/probe Gateway, từ chối Test không official và dataset thiếu, verify/evaluate giữ mẫu số lỗi, từ chối hash drift mà không in nguồn.

Đây là kết quả local, không phải GitHub CI hay nghiệm thu model. Sau push phải kiểm hai job push/pull_request của đúng SHA; reviewer cần kiểm lại vì PR #72 vẫn có review yêu cầu sửa ở head cũ. Không tự dismiss review hoặc bypass để merge.

Dev 1 không chạy Qwen thật, official A/B/C, tự điền gold/phiếu pháp lý hoặc đo usability thay người dùng trong lượt này. Smoke 01/12 ở phần 2 là lịch sử, không dùng thay bằng chứng trên SHA mới.
