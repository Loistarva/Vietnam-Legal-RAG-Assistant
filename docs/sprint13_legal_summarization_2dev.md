# Sprint 13 Legal Judgment Summarization cho 2 Dev

## 1. Mục tiêu và nguyên tắc phân công

Triển khai tính năng tóm tắt một bản án Hôn nhân và gia đình từ PDF có lớp văn bản hoặc TXT UTF-8. Kết quả gồm năm nhóm `facts`, `legal_issues`, `arguments`, `court_reasoning`, `decision`, có nguồn đối chiếu, kiểm chứng và cổng phát hành.

Kế hoạch này chuyển phân công 5 Dev trong `docs/Sprint13_Legal_Judgment_Summarization_v1.0.docx` thành **hai vai trò mới**, không phải danh tính Dev 1/Dev 2 ở các sprint cũ:

| Vai trò | Trách nhiệm chính | Môi trường làm việc |
|---|---|---|
| **Dev 1 — Logic và sản phẩm** | Viết toàn bộ code tính năng, schema, parser, planner, prompt, QA/Gate/repair, Gateway adapter, API/UI, test, runner và checker | Máy phát triển thông thường; dùng fixture và fake Gateway cho công việc hằng ngày |
| **Dev 2 — Model và thực nghiệm** | Chuẩn bị máy model, phục vụ inference, chạy các thử nghiệm nặng, đo tài nguyên, chạy benchmark và bàn giao artifact thật | Máy có tài nguyên phù hợp với model/context đã chọn; công suất phải đo thực tế |

**Dev 2 chạy inference bằng code và prompt do Dev 1 bàn giao; không phải viết một pipeline summarization thứ hai.** Dev 1 không cần đợi GPU mới viết parser, UI, QA hay test. Dev 2 có thể chuẩn bị máy, model và dữ liệu trước khi pipeline hoàn chỉnh.

Không giữ cam kết 10 ngày của kế hoạch 5 Dev. Ước lượng ban đầu cho hai người là **5–8 tuần**, với Dev 1 là đường găng do sở hữu toàn bộ implementation. Đây là ước lượng lập kế hoạch, cần điều chỉnh sau luồng chạy thật đầu tiên; Dev 2 không có khối lượng chạy GPU bằng nhau mỗi ngày.

## 2. Căn cứ và baseline

- Nguồn phân công: bản Word Sprint 13 phiên bản 1.0 người dùng cung cấp.
- Nguồn yêu cầu: `docs/SRS.md`, FR10.1–FR10.8 và NFR10.1–NFR10.4; thiết kế gốc `Legal_Judgment_Summarization_Full.docx` được dẫn trong bản Word.
- Snapshot repo đã đối chiếu: `origin/testing@29ceb776bee7bbe43c1c541bf22458412f7e4507`. Trước khi bắt đầu, chọn lại SHA integration đã review và ghi vào handoff.
- Nhánh Dev 3 `feature/sprint12-dev3-config-and-fixtures@738139ba` là thay đổi Q&A về taxonomy/fixture/Gateway; không mặc định đã merge hoặc là implementation summarization. Chỉ nhận phần cần thiết sau review.
- Tái sử dụng transport Gateway, FastAPI/auth/error envelope, HTTP frontend và logging hiện có. Parser structured output Q&A đang gắn với `answer`/`evidence_indices`; cần adapter generic theo schema để nhận summary.
- Các FR10/NFR10 trong snapshot đang là **Proposed**. Phân công này không tự thay thế quyết định duyệt SRS.

Các đường dẫn module/artifact mới dưới đây là **đích triển khai đề xuất**, không phải khẳng định đã có code hay CLI tương ứng trong repo. Tài liệu này không thêm script triển khai.

## 3. Phạm vi giao hàng

### Mốc A — Luồng bản ngắn chạy thật

Nhận một tài liệu vừa ngân sách context, parse và giữ nguồn, nhận diện sections, sinh facts/summary, kiểm deterministic + semantic/coverage, Gate, API và UI tối thiểu. Không có semantic QA thật thì chỉ hoàn thành luồng mock, chưa nghiệm thu luồng bản ngắn.

Ở mốc này, bản dài phải trả resource-limit theo contract. **Mốc A là bản triển khai có phạm vi giới hạn; chưa đóng toàn bộ FR10.3 về LONG_PATH.**

### Mốc B — Đủ phạm vi tính năng

Bổ sung LONG_PATH, bảo toàn phần quyết định, kiểm toàn bộ nguồn, repair tối đa một lần, giới hạn tài nguyên và chạy benchmark có provenance. Không bỏ qua quyết định khó hoặc cắt nguồn để vừa model.

### Ngoài phạm vi

Không fine-tune, OCR, embedding/index bản án, BM25/BGE-M3/reranker, GraphRAG, nhiều tài liệu trong một request hoặc tra cứu bên ngoài để bổ sung nội dung vào summary. Các luồng inference ở sprint này là extraction, generation, classification fallback, verification và repair; không mặc định cần model riêng cho từng bước.

## 4. Ma trận ownership

| Hạng mục | Dev 1 | Dev 2 | Bàn giao chính |
|---|---|---|---|
| Canonical schema, SourceRef, Protocol | Viết và test | Kiểm deserialize artifact | Contract kit có version |
| PDF/TXT, sections, context planner | Viết và test | Đo trên dữ liệu/model thật | Coverage và token report |
| Model server, weights, runtime | Viết client/config validation | Cài đặt, kiểm model/digest, vận hành | Runtime snapshot |
| Prompt extraction/summary/verification/repair | Soạn, version hóa, test | Chạy trên Dev, báo lỗi và đề xuất | Prompt hash và output đo được |
| QA, Decision Inventory, Release Gate | Viết toàn bộ logic | Chạy mutation/live, đối chiếu lỗi | Verification report và trace |
| API, UI, logging, privacy | Viết và tích hợp | Kiểm live trên máy model | Bằng chứng E2E |
| Runner, evaluator, manifest checker | Viết và unit test | Chạy độc lập, báo mismatch | Artifact được checker xác nhận |
| Benchmark và dữ liệu | Định nghĩa manifest/rubric, audit parser | Thu thập nguồn được phép, ẩn danh, đóng gói | 10 Dev + 20 Test được review |
| Official A/B/C | Khóa code/logic/evaluator | Chạy và quản lý artifact | Kết quả bất biến và manifest |
| Nghiệm thu chất lượng pháp lý | Tổng hợp metric | Đối chiếu artifact/cách tính | Reviewer độc lập kiểm gold/chấm |

## 5. Công việc của Dev 1

### S13-L01 — Contract kit và nền tích hợp

**Ưu tiên P0. Làm ngay, không cần model thật.**

1. Chốt các canonical model trong `schemas/models.py`: SourceRef, ParsedDocument, SectionedDocument, ContextPlan, FactLedger, StructuredSummary, VerificationReport, GateDecision, SummaryPatch và SummarizationResponse theo SRS/ADR.
2. Tách version summary theo kế hoạch schema; không đổi default version hoặc shape Q&A.
3. Định nghĩa `document_sha256` trên bytes gốc và `normalized_text_sha256` trên text NFC/LF. Offsets dùng một quy ước thống nhất; đề xuất chỉ số Unicode code point với khoảng `[start, end)`.
4. Tạo fixture synthetic PASS, warnings, QA_FAILED, missing decision, unknown section, source sai, số tiền sai và bản dài.
5. Viết fake Gateway cùng interface với Gateway thật. Không để test business logic khởi tạo Ollama, ES hay Qdrant.

**Đầu ra:** canonical schema, Protocol, JSON Schema và fixture chung trong `test/fixtures/summarization/` theo convention được chốt.

**Done:** producer/consumer deserialize cùng fixture; ID/hash/ref sai bị từ chối; test offline chạy được. Dev 2 nhận được ít nhất một request/response mẫu và mô tả cấu hình model cần cung cấp.

### S13-L02 — Parser và source mapping

**Ưu tiên P0. Làm độc lập bằng file giả. FR10.1.**

- Nhận TXT UTF-8 có/không BOM và PDF có text; kiểm magic bytes PDF, encoding, tệp rỗng, mã hóa, dung lượng/trang.
- Chuẩn hóa NFC/LF, giữ thứ tự đọc, phủ định, số tiền/ngày và vai trò các bên.
- Gán `paragraph_id`, page, offsets ổn định trước chunking. Không đưa dữ liệu upload vào corpus Q&A.
- PDF scan hoặc mixed text/scan có mất nguồn phải báo lỗi; không lấy phần text còn lại rồi coi là tài liệu hoàn chỉnh.
- Dọn temporary files trên success/error/cancel; không log tên tệp hay nội dung thô.

**Đầu ra:** `summarization/parser.py`, parser tests và source-map fixture.

**Done:** có test encoding, PDF lỗi/scan/mixed, read order, số/ngày/phủ định; cùng input/config cho cùng IDs/hash. Dev 2 có thể chạy parser trên dữ liệu Dev mà không gọi model.

### S13-L03 — Sections và Adaptive Context Planner

**Ưu tiên P0. FR10.2–FR10.3.**

- Rule-first nhận HEADER, CASE_CONTENT, COURT_REASONING, DECISION, OTHER/UNKNOWN; mọi paragraph đều có vị trí.
- Chỉ gọi classification fallback khi rule chưa đủ; không tìm thấy DECISION sau fallback thì chặn.
- Bảo vệ toàn bộ DECISION. Chunk theo ranh giới nguồn, giữ paragraph ID và subspan khi cần chia đoạn dài.
- Tính ngân sách cho **từng** call từ context server thực tế, system/schema/instructions, output reserve và margin.
- FAST_PATH chỉ khi cả generation và verification vừa context; LONG_PATH phải có kế hoạch coverage toàn tài liệu.
- Tính call/token/deadline cho fallback, map/reduce, verify, repair và verify lại; phân biệt logical calls với physical retry attempts.

**Làm độc lập:** dùng token counter giả để test biên. **Phụ thuộc Dev 2:** context/tokenizer/runtime thực tế để hiệu chỉnh và chốt budget trước live/freeze.

**Done:** kiểm biên B/B+1, decision quá dài, verification overflow và batch thiếu; không phát hành nếu runtime coverage chưa hoàn tất.

### S13-L04 — Generic Gateway và prompt bundle

**Ưu tiên P0. FR10.4–FR10.5, FR6.1.**

- Tái sử dụng provider transport nhưng tách parser theo task/schema. Giữ nguyên hành vi Q&A đã khóa.
- Prompt cho facts, structured summary, decision inventory, semantic verification, section fallback và targeted repair đều có version/hash.
- Facts phân biệt lời trình bày các bên với nhận định/phán quyết của tòa; giữ mâu thuẫn, phủ định, điều kiện và thời gian.
- Có thể gộp facts + summary một lượt ở FAST_PATH nếu contract và budget cho phép. LONG_PATH hợp nhất ledger có nguồn rồi sinh summary.
- `PRESENT` phải có nguồn; không tự bổ sung luật hoặc thông tin bên ngoài tài liệu.
- Provider errors, malformed JSON, truncation phải phân loại được; không biến lỗi inference thành kết quả trống hợp lệ.

**Done:** mock transport kiểm được payload/schema/parse/error; Q&A regression pass; Dev 2 chạy một fixture Dev qua Gateway thật và trả output parse được.

### S13-L05 — ChecklistQA và Decision Inventory

**Ưu tiên P0. FR10.6.**

- Deterministic QA: schema, IDs, source/fact refs cùng document, money/date/role và các kiểm có thể xác định bằng code.
- Decision Inventory tạo trực tiếp từ nguồn, độc lập với summary/ledger do generator sinh. **Không dùng gold Test làm đầu vào production.**
- Semantic QA kiểm hai chiều: claim có nguồn hỗ trợ và quyết định/tình tiết trọng yếu có được summary bao phủ.
- Kiểm toàn bộ batch cần thiết; source ref tồn tại chưa đủ chứng minh claim đúng.
- Issue có type/severity/target/source, `verification_complete` và coverage status.

**Làm độc lập:** mutation fixture xóa decision, đảo phủ định, đổi chủ thể/số tiền, thêm claim vô nguồn. **Phụ thuộc Dev 2:** đo verifier thật trên Dev, false positives và missed issues.

**Done:** fixture đúng không bị chặn vô lý; mutation bị phát hiện theo policy; batch lỗi/thiếu làm verification incomplete, không trả PASS.

### S13-L06 — Gate, repair và orchestrator

**Ưu tiên P0. FR10.7.**

- Viết `orchestration/summarization_service.py` điều phối parser → sections → planner → generation → QA → Gate.
- Gate deterministic chỉ phát hành khi verify complete, decision xác định, không CRITICAL/MAJOR. MINOR/INFO được xử lý theo policy đã chốt.
- Repair tối đa một logical attempt trên scope cho phép; patch vượt scope hoặc ref không tồn tại bị từ chối.
- Sau patch chạy lại toàn bộ QA cần thiết; vẫn lỗi thì `QA_FAILED`, `summary: null`, HTTP 200.
- Auth/error mapping, timeout, queue wait, semaphore, concurrency và cleanup không để request dài làm cạn tài nguyên vô hạn.

**Done:** test không có đường trả draft trước Gate, không gọi repair lần hai, không bỏ batch để kịp deadline; dependency injection dùng được cả fake và live Gateway.

### S13-L07 — API, UI, logging và hồi quy

**Ưu tiên P0. FR10.8, NFR10.2–NFR10.3.**

- Thêm `POST /api/v1/summarize`, multipart, X-API-Key, error envelope và OpenAPI đồng bộ.
- Thêm tab Streamlit chỉ gọi API; hiển thị năm nhóm, QA status, nguồn, disclaimer và trạng thái lỗi. Không gửi lại inference ngoài ý muốn khi rerun.
- Phân biệt QA_FAILED HTTP 200 với 401/413/415/422/500/502/503/504 theo SRS.
- Event/request IDs, timing/counters/version/hash được giữ qua emitter và logger whitelist; không ghi raw bản án, prompt, draft hoặc secret vào application log.
- Giữ `/ask`, `/ask/stream`, Q&A prompt và freeze artifacts không hồi quy.

**Done:** unit/contract/API/UI tests pass; schema/OpenAPI export khớp; Dev 2 kiểm luồng UI/API thật. Viết code Streamlit phải tuân thủ hướng dẫn frontend của repo.

### S13-L08 — Runner, checker, evaluator và tài liệu bàn giao

**Ưu tiên P0 trước official. NFR10.1, NFR10.4.**

- Viết CLI chạy Dev/official bằng cùng pipeline; hỗ trợ run directory mới, resume phần chưa hoàn tất và error record từng document.
- Checker từ chối overwrite, ID trùng/thiếu, sai source/config/model/prompt/schema hash, thiếu metadata hoặc mock trong run official.
- Manifest có code SHA/dirty state, dataset IDs/split/hash, parser/profile/prompt/evaluator versions, base/effective runtime config, model digest, hardware và input/output checksums.
- Không điền retrieval corpus/hash giả cho task summary.
- Evaluator dùng công thức SRS, giữ đủ mẫu số kể cả QA_FAILED/không xử lý được; tách all-Test và accepted-only. Test checker bằng fixture sai hash/config/ngày/version, không sửa Test thật để thử lỗi.
- Handoff có lệnh thực tế đã kiểm, dependency lock, preflight, smoke, run, resume, verify và cách thu artifact.

**Done:** Dev 2 làm theo runbook trên clean checkout, không phải tự sửa code để chạy; artifact thật nạp được bằng evaluator. Các lệnh chưa tồn tại không được ghi là lệnh đang dùng được.

## 6. Công việc của Dev 2

### S13-M01 — Chuẩn bị máy và runtime model

**Ưu tiên P0. Làm ngay, không chờ summarization code.**

1. Ghi CPU/RAM/GPU/VRAM/OS, dung lượng đĩa, runtime và phiên bản driver liên quan.
2. Chuẩn bị model theo lựa chọn đã duyệt; Qwen2.5 7B hiện có chỉ là điểm xuất phát, chưa chứng minh đủ chất lượng/context cho bản án.
3. Ghi model name, quantization, digest, tokenizer, context thực tế, output limit và endpoint. Không chỉ ghi nhãn model chung.
4. Chạy probe bằng dữ liệu synthetic: kết nối, structured JSON, Unicode tiếng Việt, output truncation, cold/warm latency và bộ nhớ.
5. Nếu dùng endpoint từ máy khác: giới hạn truy cập trong mạng phù hợp, cấu hình auth/network và không commit key. Không cần public model server ra Internet.
6. Gửi runtime snapshot và lỗi tái hiện cho Dev 1. Không tự thay prompt/model giữa run mà không ghi version.

**Done:** có một lệnh smoke thực tế và response schema mẫu; Dev 1 có thể kết nối hoặc nhận artifact smoke nếu chưa có quyền mạng.

### S13-M02 — Dữ liệu benchmark và audit đầu vào

**Ưu tiên P0. Làm song song từ đầu.**

- Chuẩn bị đề xuất 30 bản án được phép sử dụng: 10 Dev, 20 Test; đa dạng ngắn/dài, chủ đề và số lượng quyết định.
- Ẩn danh nhất quán tên/địa chỉ/ID và các thông tin nhạy cảm; kiểm thủ công, không coi regex hoặc nguồn công khai là đủ.
- Dùng parser/checker Dev 1 để kiểm extraction coverage, scan, lỗi cấu trúc, hash và trùng/gần trùng giữa các split.
- Trước khi chốt Test có thể chọn tài liệu theo tiêu chí eligibility đã thống nhất; sau freeze không thay Test chỉ vì model làm kém.
- Phối hợp reviewer độc lập lập/kiểm gold có critical facts, decisions, assertion types, conditions và nguồn.

**Done:** dataset/gold manifest và quyền sử dụng được ghi nhận; Dev 1 được dùng Dev để tuning. Người sửa prompt không được dùng gold/output Test để tuning.

### S13-M03 — Chạy model trên Dev và đo tài nguyên

**Ưu tiên P0. Chờ runner smoke và prompt bundle bản đầu của Dev 1.**

- Chạy short FAST_PATH rồi long LONG_PATH; extraction, generation, independent inventory, verification và repair theo pipeline.
- Đo input/output tokens, calls, retries, cold/warm latency, peak RAM/VRAM, queue wait, lỗi OOM/timeout/truncation.
- Trả failure case có document ID/hash, run ID, code/config/prompt SHA và expected/actual; artifact nhạy cảm lưu nơi được phép, không dán raw vào GitHub issue.
- Chạy mutation tests qua verifier thật để đo bỏ sót lỗi và chặn nhầm; không chỉ chọn vài summary đẹp.
- Đề xuất context/output/batch/concurrency/budget hoặc model khác trên **Dev**. Dev 1 nhận số đo và sửa config/logic qua commit.
- Chạy lại đúng tập Dev/fixture liên quan sau bản sửa; ghi riêng run mới, không thay artifact cũ.

**Done:** có báo cáo đủ để chốt cấu hình chạy được, lý do resource-limit và giới hạn chất lượng. Không suy ra máy đáp ứng mọi bản án chỉ từ một smoke thành công.

### S13-M04 — Kiểm live và tình huống lỗi

**Ưu tiên P0 trước freeze.**

- Kiểm API/UI với PASS, warnings, QA_FAILED và bản dài; xác nhận source hiển thị đúng.
- Kiểm unavailable, timeout, malformed output, output truncation và resource limit bằng endpoint/test setup riêng.
- Đo concurrency và khả năng dùng chung với Q&A; đặt lịch GPU để không chạy benchmark đồng thời với workload khác làm sai latency.
- Kiểm application log không có raw source/key/draft; thu trace đã sanitize và runtime snapshot.

**Done:** E2E chạy trên đúng SHA bàn giao, lỗi có mã/HTTP đúng, Gate không phát draft. Dev 1 nhận incident nếu code sai; Dev 2 xử lý lỗi máy/model server thuộc môi trường.

### S13-M05 — Official A/B/C và đóng gói kết quả

**Ưu tiên P0 cho nghiệm thu quality. Chỉ chạy khi qua cổng ở mục 8.**

- A: direct structured baseline; B: pipeline không QA/repair cho evaluation; C: full pipeline QA + repair có giới hạn.
- A/B chỉ mở trong runner đánh giá; endpoint production không có cờ bỏ QA.
- Chạy cùng 20 Test, model/digest và điều kiện so sánh đã freeze; ghi khác biệt prompt/calls có chủ đích.
- Baseline A không đủ context vẫn giữ document trong mẫu số và ghi lý do; không ngầm đổi sang LONG_PATH.
- Mỗi experiment có thư mục mới; resume chỉ phần chưa hoàn tất với đúng hashes/config, không chọn output tốt nhất từ nhiều lần sinh.
- Thu result/error/trace/manifest/checksum, chạy checker rồi evaluator. Không tự sửa output hoặc manifest để đạt KPI.
- Chuẩn bị bộ chấm ẩn nhãn theo quy trình đã chốt; reviewer không nhận mapping A/B/C. Nếu Dev 2 giữ mapping thì Dev 2 không đóng vai người chấm mù độc lập cho run đó.

**Done:** đủ ID mỗi experiment, checker pass, metric có mẫu số và failed cases, phiếu reviewer và báo cáo chất lượng thực tế. Không tuning lại trên Test sau khi mở kết quả.

## 7. Gói bàn giao giữa hai Dev

### Dev 1 gửi Dev 2

| Thành phần | Nội dung bắt buộc |
|---|---|
| Code | Commit SHA/tag runnable; dependency lock; không gửi patch rời thay cho một checkout có thể chạy |
| Contract | Input/output JSON Schema, fixture version và error/status table |
| Runbook | Lệnh preflight/smoke/Dev/official/resume/verify đã kiểm, thư mục làm việc, env vars và expected outputs |
| Prompt/config | Version/hash từng prompt, profile, parser và base/effective model config |
| Dataset | Manifest ID/split/hash; chỉ dữ liệu được phép chia sẻ, không chuyển gold Test cho người tuning |
| Kỳ vọng | Case nào phải PASS, case nào phải bị chặn, budget và tiêu chí dừng |

### Dev 2 gửi Dev 1

| Thành phần | Nội dung bắt buộc |
|---|---|
| Runtime | Hardware, runtime/server versions, model/digest/quantization/context và effective config |
| Kết quả | Run ID, code SHA, input/prompt/config hashes, output/error counts và checksums |
| Resource | Calls/tokens/retries, latency, RAM/VRAM, OOM/timeout/truncation theo case |
| Lỗi | ID/hash, bước lỗi, expected/actual, sanitized trace, hướng dẫn tái hiện |
| Đề xuất | Thay đổi dựa trên Dev và lý do; không ghi như config đã được duyệt |

Đề xuất artifact: `evaluation/results/summarization/<run_id>/` chứa `results.jsonl`, `errors.jsonl`, `run_manifest.json`, `SHA256SUMS.json` và trace đã sanitize nếu được phép. Model raw output chỉ lưu khi policy cho phép, có kiểm soát truy cập; không phải application log mặc định.

**Hai phương thức chạy hợp lệ:** Dev 1 gọi model server của Dev 2 khi mạng/quyền truy cập cho phép, hoặc Dev 2 chạy cùng repo/CLI trên máy mạnh rồi trả artifact. Cả hai dùng chung code/config; không duy trì hai implementation.

## 8. Phụ thuộc và cổng thực hiện

| Mốc | Dev 1 có thể làm trước | Dev 2 có thể làm trước | Điều kiện chuyển mốc |
|---|---|---|---|
| M0 — Contract và máy | Schema/fixture, parser shell | Chuẩn bị runtime, synthetic probe, nguồn dữ liệu | Hai bên thống nhất model interface và manifest |
| M1 — Offline slice | Toàn luồng với fake Gateway | Audit dữ liệu, model smoke độc lập | Contract/QA/Gate tests pass; runner smoke dùng được |
| M2 — Short live | Sửa parser/prompt/QA theo Dev | Chạy short, verifier và mutation thật | Có source đúng, QA/Gate thật; config đo được |
| M3 — Full live | LONG_PATH, repair, concurrency/API/UI | Chạy long, resource/error/E2E | Không thiếu source/batch; regression và live cases đạt |
| M4 — Freeze | Khóa code/prompt/config/evaluator | Kiểm runtime, dataset/gold, slot model | Checklist bên dưới được xác nhận |
| M5 — Official | Hỗ trợ incident và phân tích sau run | Chạy A/B/C, verify và giao chấm | Artifact bất biến, đủ mẫu số và reviewer |

### Checklist trước official

- [ ] Phạm vi FR/NFR và policy được người có thẩm quyền xác nhận.
- [ ] M3 đạt; mock PASS không được dùng thay live PASS.
- [ ] Dataset 10 Dev/20 Test và gold đã review/freeze; không rò rỉ Test vào tuning.
- [ ] Code SHA, schema/parser/profile/prompt/evaluator hashes khớp manifest.
- [ ] Model/digest/effective context/config đúng; không có fallback sang model khác.
- [ ] Calls/token/deadline/retry/repair policy đã đo trên Dev và chốt.
- [ ] Thư mục output mới; checker/resume/error policy đã thử bằng fixture.
- [ ] Có reviewer/điều phối chấm; lịch GPU không trùng workload khác.

Dev 1 xác nhận package/code; Dev 2 xác nhận môi trường và artifact. Hai người không ký thay quyết định duyệt SRS hoặc kết luận chuyên môn pháp lý.

## 9. Lịch triển khai đề xuất

| Giai đoạn | Dev 1 | Dev 2 | Kết quả |
|---|---|---|---|
| Tuần 1 | Contract kit, parser/source mapping, fake Gateway, service skeleton | Máy/model probe, dataset eligibility/ẩn danh, chuẩn bị reviewer | M0 và nền M1 |
| Tuần 2 | Sections/planner FAST_PATH, generic Gateway, facts/summary prompt | Short Dev smoke, đo context/tokens/latency | Luồng sinh ngắn thật; chưa tự coi đạt quality |
| Tuần 3 | Deterministic + semantic QA, inventory, Gate; API tối thiểu | Verifier/mutation thật, Dev cases và false positives | M2 |
| Tuần 4 | LONG_PATH, bounded repair, full coverage, API/UI | Chạy bản dài và lỗi/resource/concurrency; hoàn thiện gold | Tiến tới M3 |
| Tuần 5 | Hoàn thiện runner/checker/evaluator, regression, xử lý lỗi | Full E2E, kiểm package sạch, resource report, freeze readiness | M3/M4 nếu đủ điều kiện |
| Tuần 6–8 nếu cần | Sửa lỗi trên Dev trước freeze, tổng hợp nghiệm thu | Official A/B/C khi đủ điều kiện, chấm và đối chiếu artifact | M5 và báo cáo quality |

Không ép official vào một ngày cố định nếu code, dữ liệu hoặc reviewer chưa sẵn sàng. Cuối tuần 2 và tuần 4 cập nhật ước lượng theo số đo, không tăng công suất bằng giả định làm ngoài giờ.

## 10. Tiêu chí hoàn thành và cách xử lý thiếu thời gian

### Implementation Complete

- FR10.1–FR10.8 có code/test/bằng chứng đúng phạm vi; short và long chạy thật.
- Source mapping, no silent truncation, independent inventory, verification completeness, bounded repair và Gate được kiểm.
- API/UI/schema/OpenAPI/logging đúng contract, không lộ raw/secret; Q&A regression pass.
- Runner/checker/evaluator reproducible; Dev 2 chạy được từ package của Dev 1 mà không tự sửa logic.

### Quality Target Met

- Official A/B/C đủ 20 Test mỗi experiment với manifest/checksum hợp lệ và review độc lập.
- Báo mục tiêu SRS: FA ≥90%, CFO <10%, Decision Accuracy/Coverage 100%, Expert Quality ≥4/5 cùng hard gate/rubric đã chốt; báo Acceptance Rate và mọi document thất bại.
- Dùng đúng công thức/mẫu số của SRS; không chỉ báo accepted subset để che QA_FAILED. Usability chưa đo phải ghi chưa đo.
- Không suy ra đạt chất lượng pháp lý từ JSON hợp lệ, unit tests hoặc hai developer đồng ý.

Nếu thiếu thời gian, giao Mốc A như bản giới hạn và ghi LONG_PATH/repair/benchmark còn mở. Không bỏ semantic QA/privacy/Gate để phát hành một bản tóm tắt được ghi là đã kiểm chứng.

## 11. Phần vẫn cần người ngoài hai Dev

Hai Dev có thể viết và vận hành toàn bộ code. **Gold pháp lý, rubric và kết luận chất lượng vẫn cần reviewer độc lập phù hợp chuyên môn.** Có thể mời reviewer theo các mốc, không cần thêm một developer toàn thời gian.

Nếu chưa có reviewer, tiếp tục implementation và thử trên Dev/synthetic; ghi quality acceptance bị chặn cùng điều kiện gỡ chặn. Người nắm nhãn experiment hoặc đã tuning theo Test không được ghi là người chấm mù độc lập. Không tự hạ tiêu chuẩn này vì nhóm chỉ có hai người.

## 12. Việc bắt đầu ngay

**Dev 1:** pin baseline → contract/fixture → parser/source mapping → fake pipeline + Gate → generic Gateway. Gửi một package smoke nhỏ cho Dev 2 trước khi hoàn thiện toàn bộ API/UI.

**Dev 2:** kiểm kê máy → model/runtime probe synthetic → báo context/digest/thời gian thực tế → chuẩn bị nguồn Dev được ẩn danh → chạy package smoke khi nhận được.

Mỗi vòng phối hợp chỉ cần một commit chạy được và một gói kết quả có hash. Khi lỗi thuộc logic, Dev 1 sửa; khi lỗi thuộc runtime/máy, Dev 2 xử lý và ghi snapshot mới. Không tạo thêm file Python/Markdown trung gian chỉ để dựng kế hoạch này.
