# Legal Summarization qua Cloud API

Nhánh này chỉ đổi cách chọn model cho `POST /api/v1/summarize`. Q&A giữ gateway,
retrieval, prompt và cấu hình hiện tại. Summarization tự xử lý tài liệu upload,
không dùng Elasticsearch/Qdrant để lấy nội dung bản án.

## Cấu hình

Cài dependencies trong `requirements-summarization.txt` trên môi trường đã có
dependencies của ứng dụng. Client dùng `requests`; không cần SDK của provider.
`python-dotenv` được thêm để đọc cấu hình local.

Tạo `.env` **ở checkout đang chạy**, giữ ngoài Git, rồi đặt các biến sau bằng
giá trị của tài khoản của bạn. Không dùng API key của provider làm key của backend.

```dotenv
# Key nội bộ: cùng giá trị, ít nhất 16 ký tự; tự chọn, không dùng placeholder này.
LEGAL_RAG_API_KEYS=<internal-key>
LEGAL_RAG_API_KEY=<same-internal-key-for-ui>

# Cloud chỉ cho Summarization. Model phải được tài khoản provider hỗ trợ.
CLOUD_LLM_PROVIDER=openai_compatible
CLOUD_LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
CLOUD_LLM_API_KEY=<provider-key>
CLOUD_LLM_MODEL=<your-enabled-model>
CLOUD_LLM_JSON_MODE=json_object
CLOUD_LLM_TIMEOUT_SECONDS=120
CLOUD_LLM_MAX_RETRIES=1
```

OpenRouter dùng API root `https://openrouter.ai/api/v1`; proxy local có thể dùng
`http://127.0.0.1:4000`. URL root có prefix được nối `/chat/completions` trực tiếp,
không thêm `/v1` lần thứ hai. Root chỉ có host sẽ được nối `/v1/chat/completions`.
Không đặt key vào query string hoặc username/password của URL.

Ứng dụng đọc `.env` cho Summary mà không xuất biến sang `os.environ`; biến đã đặt
trong shell luôn thắng giá trị trong file. File không nội suy `${...}` khi đọc
riêng cho Summary. Khi dùng `--env-file`/dotenv CLI bên dưới, trình launcher cũng
đọc file cho các cấu hình API/UI hiện có.

- Không đặt bất kỳ cấu hình `CLOUD_LLM_*` nào: dùng Ollama như trước, gồm
  `LEGAL_RAG_SUMMARIZATION_MODEL_CONFIG` nếu có.
- Đã đặt cloud nhưng thiếu key/URL/model: lỗi cấu hình; không tự chạy Ollama.
- Provider lỗi: trả lỗi qua contract hiện tại, không chuyển provider/model.
- `json_object` là mặc định; schema được gửi trong system message và kết quả
  vẫn qua Pydantic + kiểm nguồn + QA Gate. Có thể chọn `json_schema` khi endpoint
  và model thực sự hỗ trợ. Không tự đổi chế độ sau HTTP 400.
- Retry chỉ HTTP 429/503, mặc định 1 lần; có thể đặt 0–2. Backoff 2 rồi 5 giây.
  Mỗi attempt trừ ngân sách call/token, timeout bị chặn bởi thời gian còn lại;
  không sleep/retry khi không đủ deadline.

## Ngân sách tài liệu dài (tùy chọn)

Chỉ tăng sau khi kiểm giới hạn context của model/provider đã chọn:

```dotenv
SUMMARIZATION_CONTEXT_TOKENS=131072
SUMMARIZATION_MAX_BATCH_TOKENS=24000
```

Tên `MAX_BATCH_TOKENS` là biến tương thích yêu cầu tích hợp. Giá trị được áp vào
`batch_bytes`: ngân sách nguồn theo **cận trên số byte UTF-8**, chưa phải số token
đo bằng tokenizer cloud. Context còn phải chứa schema, prompt, source envelope,
phần output và safety reserve. FAST_PATH chỉ khi toàn bộ envelope nằm trong ngân
sách; tăng batch riêng không bảo đảm FAST_PATH. FAST_PATH vẫn có nhiều lượt gọi
extract/generate/inventory/verify, không có cam kết 5–10 giây.

Không đặt các biến này: YAML vẫn là context 32768, output 4096, batch 3500 byte.
Không đổi YAML/freeze hay manifest benchmark đã khóa. Cần restart backend sau khi
đổi cấu hình: service Summary được tạo một lần khi có request đầu tiên.

## Chạy demo và kiểm nhận live

Tại checkout của nhánh mới, sau khi sửa các placeholder trong `.env`:

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn api.main:app --env-file .env --host 127.0.0.1 --port 8000 --no-proxy-headers
```

Giữ nguyên thiết lập pipeline Q&A/backend đang dùng; app vẫn khởi tạo phần Q&A
theo cấu hình đó. Nếu chỉ thử Summary trên máy không có retrieval, có thể **chủ
động** đặt `LEGAL_RAG_PIPELINE_MODE=mock` cho demo đó; khi ấy Q&A là mock, Summary
vẫn gọi provider thật nếu đã cấu hình cloud. Code không tự thay chế độ Q&A.

Terminal thứ hai, dùng cùng môi trường đã cài Streamlit:

```powershell
python -m dotenv -f .env run -- python -m streamlit run frontend/streamlit_app.py
```

Mở tab tóm tắt và upload bản án TXT hoặc PDF có lớp text. PDF scan vẫn có thể trả
`OCR_REQUIRED`; PR này không thêm OCR. UI đã đọc `LEGAL_RAG_API_KEY` từ environment;
không đặt key demo cố định trong code và không đưa key cloud vào trình duyệt.

Dev 2 kiểm với tài liệu đã ẩn danh và được phép gửi ra provider:

1. TXT ngắn: HTTP 200, `PASS` và tham chiếu nguồn đúng; ghi latency/token thực đo.
2. Bản án dài: không mất nguồn, context không vượt giới hạn, LONG_PATH/FAST_PATH
   và số physical attempts đúng; không đồng nhất JSON hợp lệ với tóm tắt đúng.
3. Key sai/HTTP 400 → 502; provider unavailable/rate limit hết retry → 503;
   timeout → 504. Không được chuyển về Ollama hoặc lộ body/key của provider.
4. QA thất bại → HTTP 200 `QA_FAILED`, `summary=null`; repair/reverify vẫn bounded.
5. Q&A trước/sau cấu hình cloud dùng cùng gateway/model và prompt cũ.

Các test trong PR dùng fixture và HTTP stub, **không phải live provider PASS**.
Cloud có thể không trả model digest; trace giữ `null`, không bịa digest/phiên bản
Ollama. CLI official hiện tại vẫn dành cho cấu hình Ollama đã khóa; không dùng
PR này để chứng nhận official A/B/C cloud khi chưa có quy trình freeze/provenance
và chữ ký nghiệm thu riêng. Không lưu prompt/source/key vào log.

Tài liệu endpoint: [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai),
[OpenRouter structured outputs](https://openrouter.ai/docs/guides/features/structured-outputs).
