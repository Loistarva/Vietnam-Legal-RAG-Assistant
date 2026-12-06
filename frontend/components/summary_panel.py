"""HTTP-only summary tab. No provider, parser, or business QA in frontend."""
import os
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit, urlunsplit

import requests
import streamlit as st

_SUMMARY_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="summary")

LABELS = {"facts": "Tình tiết", "legal_issues": "Vấn đề pháp lý", "arguments": "Lập luận các bên",
          "court_reasoning": "Nhận định của Tòa", "decision": "Quyết định"}
ERROR_MESSAGES = {
    "AUTH_REQUIRED": "Kiểm tra API key.", "INVALID_REQUEST": "Kiểm tra các trường yêu cầu.",
    "UPLOAD_TIMEOUT": "Hết thời gian tải tệp; kiểm tra kết nối rồi gửi lại thủ công.",
    "FILE_TOO_LARGE": "Tệp vượt dung lượng cho phép.",
    "UNSUPPORTED_FILE_TYPE": "Chỉ nhận PDF có văn bản hoặc TXT UTF-8 hợp lệ.",
    "EMPTY_DOCUMENT": "Tệp không có văn bản.", "DOCUMENT_PARSE_FAILED": "Không đọc được tệp; kiểm tra PDF hỏng hoặc mã hóa.",
    "OCR_REQUIRED": "Tệp chứa vùng ảnh cần OCR.", "UNSUPPORTED_DOCUMENT_TYPE": "Chỉ hỗ trợ bản án Hôn nhân và gia đình.",
    "DECISION_NOT_FOUND": "Không xác định được phần quyết định.",
    "DOCUMENT_LIMIT_EXCEEDED": "Tài liệu vượt ngân sách xử lý hiện tại.",
    "SUMMARY_GENERATION_FAILED": "Mô hình chưa trả được kết quả đúng cấu trúc.",
    "LLM_UNAVAILABLE": "Dịch vụ mô hình chưa sẵn sàng.", "LLM_TIMEOUT": "Hết thời gian xử lý mô hình.",
    "INTERNAL_ERROR": "Backend gặp lỗi; kiểm tra bằng mã yêu cầu.",
}
ISSUE_MESSAGES = {
    "SOURCE_INVALID": "Nguồn dẫn không hợp lệ", "NUMBER_MISMATCH": "Số hoặc ngày chưa khớp nguồn",
    "FACT_INVALID": "Liên kết tình tiết không hợp lệ", "ID_DUPLICATE": "Mã nội dung bị trùng",
    "DECISION_MISSING": "Thiếu quyết định", "CLAIM_UNSUPPORTED": "Nội dung chưa đủ bằng chứng",
    "CRITICAL_OMISSION": "Thiếu tình tiết trọng yếu", "SEMANTIC_ERROR": "Nội dung chưa giữ đúng nghĩa nguồn",
    "VERIFICATION_INCOMPLETE": "Chưa hoàn tất kiểm chứng", "STYLE_WARNING": "Cảnh báo trình bày",
}


def render_api_error(payload, status_code):
    # Never display an arbitrary provider/HTML error body or server exception text.
    code = payload.get("error_code") if isinstance(payload, dict) else None
    if code in ERROR_MESSAGES:
        st.error(f"{code}: {ERROR_MESSAGES[code]} (HTTP {status_code})")
    else:
        st.error(f"API không xử lý được yêu cầu (HTTP {status_code}).")


def render_summary(payload):
    st.caption("Mã yêu cầu: " + payload.get("request_id", "—"))
    st.caption(payload.get("disclaimer", "Bản tóm tắt AI cần được đối chiếu bản án gốc."))
    status = payload.get("status")
    if status == "QA_FAILED":
        st.warning("Bản tóm tắt chưa đạt kiểm chứng nên không được phát hành.")
        verification = payload.get("verification_report") or {}
        for issue in verification.get("issues", []):
            kind = issue.get("issue_type")
            if kind in ISSUE_MESSAGES:
                target = issue.get("target_id", "")
                safe_target = target if re.fullmatch(r"(?:B\d+_[FI]\d+|S\d+|document|decision|ledger|repair)", target) else "nội dung"
                st.text(f"{kind}: {ISSUE_MESSAGES[kind]} ({safe_target})")
        return
    if status not in {"PASS", "PASS_WITH_WARNINGS"} or not isinstance(payload.get("summary"), dict):
        st.error("Phản hồi tóm tắt không hợp lệ.")
        return
    st.caption("Kiểm chứng: " + status)
    sources = {s["paragraph_id"]: s for s in payload.get("sources", [])}
    for key, label in LABELS.items():
        st.subheader(label)
        field = payload["summary"].get(key, {})
        if field.get("status") != "PRESENT":
            st.info({"NOT_STATED": "Bản án không nêu thông tin này.", "NOT_APPLICABLE": "Không áp dụng."}.get(field.get("status"), "Chưa xác định."))
            continue
        for item in field.get("items", []):
            st.write(item["text"])
            for ref in item.get("source_refs", []):
                with st.expander("Nguồn " + ref["paragraph_id"]):
                    source = sources.get(ref["paragraph_id"])
                    if source:
                        st.caption(f"Trang {source['page']}")
                        st.text(source["text"])
                    else:
                        st.caption("Nội dung nguồn không được yêu cầu trả về.")


def _resolve_summary_api_url(config, api_url: str | None = None) -> str:
    env_url = os.getenv("LEGAL_RAG_SUMMARY_API_URL", "").strip()
    if env_url:
        parts = urlsplit(env_url)
        if parts.path.rstrip("/") == "":
            return urlunsplit((parts.scheme, parts.netloc, "/api/v1/summarize", "", ""))
        return env_url
    raw = (
        api_url
        or getattr(config, "api_url", None)
        or getattr(config, "local_api_url", None)
        or "http://127.0.0.1:8000"
    ).strip()
    parts = urlsplit(raw)
    return urlunsplit((parts.scheme, parts.netloc, "/api/v1/summarize", "", ""))


def _resolve_upload_file_spec(upload) -> tuple[str, str]:
    name = (getattr(upload, "name", "") or "").strip()
    lower = name.lower()
    if lower.endswith(".pdf"):
        return ("judgment.pdf", "application/pdf")
    if lower.endswith(".txt"):
        return ("judgment.txt", "text/plain; charset=utf-8")
    raw_type = (getattr(upload, "type", "") or "").strip()
    if raw_type and raw_type.lower() != "application/octet-stream":
        return (name or "judgment.txt", raw_type)
    return ("judgment.txt", "text/plain; charset=utf-8")


def _clear_summary_document() -> None:
    st.session_state.pop("summary_document", None)
    _reset_summary()


def _reset_summary() -> None:
    job = st.session_state.pop("summary_job", None)
    if job is not None:
        job.cancel()
    st.session_state.pop("summary_result", None)
    st.session_state.pop("summary_failure", None)


def _summary_upload_changed() -> None:
    if st.session_state.get("summary_upload") is None:
        _clear_summary_document()


def _start_summary(config, api_url, request_file) -> None:
    if st.session_state.get("summary_job") is not None:
        return
    _reset_summary()
    try:
        timeout = float(os.getenv("LEGAL_RAG_SUMMARY_TIMEOUT_SECONDS", "960"))
    except ValueError:
        st.session_state.summary_failure = "Không nhận được phản hồi hợp lệ từ API."
        return
    st.session_state.summary_job = _SUMMARY_EXECUTOR.submit(
        requests.post, _resolve_summary_api_url(config, api_url=api_url),
        files={"file": request_file}, data={"include_sources": "true"},
        headers={"X-API-Key": config.api_key}, timeout=timeout,
    )


def _collect_summary_response(job) -> None:
    try:
        response = job.result()
        if response.status_code != 200:
            try:
                error = response.json()
            except ValueError:
                error = {}
            code = error.get("error_code") if isinstance(error, dict) else None
            st.session_state.summary_failure = ({"error_code": code}, response.status_code)
        else:
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Invalid response")
            st.session_state.summary_result = payload
    except requests.Timeout:
        st.session_state.summary_failure = "Hết thời gian chờ. Backend có thể vẫn đang xử lý; không tự động gửi lại."
    except (requests.RequestException, ValueError, TypeError):
        st.session_state.summary_failure = "Không nhận được phản hồi hợp lệ từ API."


@st.fragment(run_every=1)
def _poll_summary_response() -> None:
    job = st.session_state.get("summary_job")
    if job is not None and job.done():
        st.session_state.pop("summary_job")
        _collect_summary_response(job)
        st.rerun()
    st.info("Đang tóm tắt và kiểm chứng bản án…")


def render_summary_tab(config, api_url: str | None = None):
    st.write("Tải lên một bản án PDF có văn bản hoặc TXT UTF-8. PDF scan chưa được hỗ trợ.")
    st.caption("Không tải dữ liệu chưa được phép xử lý. Mỗi lần bấm sẽ tạo một yêu cầu mới.")
    upload = st.file_uploader(
        "Bản án", type=["pdf", "txt"], key="summary_upload", on_change=_summary_upload_changed
    )
    if upload is not None:
        filename, content_type = _resolve_upload_file_spec(upload)
        document = (upload.name, (filename, upload.getvalue(), content_type))
        if st.session_state.get("summary_document") != document:
            _reset_summary()
            st.session_state.summary_document = document

    document = st.session_state.get("summary_document")
    if document is None:
        return
    original_name, request_file = document
    if upload is None:
        st.caption(f"Tệp đang dùng: {original_name}")
        st.button("Bỏ tệp đang dùng", key="summary_remove", on_click=_clear_summary_document)

    job = st.session_state.get("summary_job")
    if job is not None and job.done():
        st.session_state.pop("summary_job")
        _collect_summary_response(job)
        job = None

    st.button(
        "Tóm tắt bản án", key="summary_submit", disabled=job is not None,
        on_click=_start_summary, args=(config, api_url, request_file),
    )
    if job is not None:
        _poll_summary_response()
    failure = st.session_state.get("summary_failure")
    if isinstance(failure, tuple):
        render_api_error(*failure)
    elif failure:
        st.error(failure)
    if st.session_state.get("summary_result"):
        render_summary(st.session_state.summary_result)
