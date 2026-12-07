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
    "RATE_LIMITED": "Bạn gửi quá nhiều yêu cầu tóm tắt.",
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


def render_api_error(payload, status_code, retry_after=None):
    # Never display an arbitrary provider/HTML error body or server exception text.
    code = payload.get("error_code") if isinstance(payload, dict) else None
    if code in ERROR_MESSAGES:
        message = ERROR_MESSAGES[code]
        if code == "RATE_LIMITED":
            wait = f"{retry_after} giây" if isinstance(retry_after, str) and retry_after.isdigit() else "ít phút"
            message += f" Vui lòng thử lại sau {wait}."
        st.error(f"{code}: {message} (HTTP {status_code})")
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


def _resolve_summary_api_url(config, api_url: str | None, api_environment: str) -> str | None:
    # The generic override must not redirect a Cloud upload to a local server.
    if api_environment == "Cloud":
        raw = (api_url or "").strip()
        if not raw:
            return None
    else:
        env_url = os.getenv("LEGAL_RAG_SUMMARY_API_URL", "").strip()
        if env_url and urlsplit(env_url).path.rstrip("/"):
            return env_url
        raw = (
            env_url
            or api_url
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
    for state in st.session_state.pop("summaries_by_endpoint", {}).values():
        job = state.get("job")
        if job is not None:
            job.cancel()


def _summary_upload_changed() -> None:
    if st.session_state.get("summary_upload") is None:
        _clear_summary_document()


def _start_summary(config, endpoint, request_file) -> None:
    if endpoint is None:
        return
    state = st.session_state.setdefault("summaries_by_endpoint", {}).setdefault(endpoint, {})
    if state.get("job") is not None:
        return
    state.clear()
    try:
        timeout = float(os.getenv("LEGAL_RAG_SUMMARY_TIMEOUT_SECONDS", "960"))
    except ValueError:
        state["failure"] = "Không nhận được phản hồi hợp lệ từ API."
        return
    state["job"] = _SUMMARY_EXECUTOR.submit(
        requests.post, endpoint[1],
        files={"file": request_file}, data={"include_sources": "true"},
        headers={"X-API-Key": config.api_key}, timeout=timeout,
    )


def _collect_summary_response(state) -> None:
    job = state.pop("job")
    try:
        response = job.result()
        if response.status_code != 200:
            try:
                error = response.json()
            except ValueError:
                error = {}
            code = error.get("error_code") if isinstance(error, dict) else None
            state["failure"] = ({"error_code": code}, response.status_code, response.headers.get("Retry-After"))
        else:
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Invalid response")
            state["result"] = payload
    except requests.Timeout:
        state["failure"] = "Hết thời gian chờ. Backend có thể vẫn đang xử lý; không tự động gửi lại."
    except (requests.RequestException, ValueError, TypeError):
        state["failure"] = "Không nhận được phản hồi hợp lệ từ API."


@st.fragment(run_every=1)
def _poll_summary_response(state) -> None:
    job = state.get("job")
    if job is None:
        return
    if job.done():
        _collect_summary_response(state)
        st.rerun()
    st.info("Đang tóm tắt và kiểm chứng bản án…")


def render_summary_tab(config, api_url: str | None = None, *, api_environment: str = "Local"):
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

    summary_url = _resolve_summary_api_url(config, api_url, api_environment)
    endpoint = (api_environment, summary_url) if summary_url else None
    state = st.session_state.get("summaries_by_endpoint", {}).get(endpoint, {})
    job = state.get("job")
    if job is not None and job.done():
        _collect_summary_response(state)
        job = None

    st.button(
        "Tóm tắt bản án", key="summary_submit", disabled=endpoint is None or job is not None,
        on_click=_start_summary, args=(config, endpoint, request_file),
    )
    if job is not None:
        _poll_summary_response(state)
    failure = state.get("failure")
    if isinstance(failure, tuple):
        render_api_error(*failure)
    elif failure:
        st.error(failure)
    if state.get("result"):
        render_summary(state["result"])
