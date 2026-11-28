"""HTTP-only summary tab. No provider, parser, or business QA in frontend."""
import hashlib
import os
from urllib.parse import urlsplit, urlunsplit

import requests
import streamlit as st

LABELS = {"facts": "Tình tiết", "legal_issues": "Vấn đề pháp lý", "arguments": "Lập luận các bên",
          "court_reasoning": "Nhận định của Tòa", "decision": "Quyết định"}


def render_summary(payload):
    st.caption("Mã yêu cầu: " + payload.get("request_id", "—"))
    st.caption(payload.get("disclaimer", "Bản tóm tắt AI cần được đối chiếu bản án gốc."))
    status = payload.get("status")
    if status == "QA_FAILED":
        st.warning("Bản tóm tắt chưa đạt kiểm chứng nên không được phát hành.")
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


def render_summary_tab(config):
    st.write("Tải lên một bản án PDF có văn bản hoặc TXT UTF-8. PDF scan chưa được hỗ trợ.")
    st.caption("Không tải dữ liệu chưa được phép xử lý. Mỗi lần bấm sẽ tạo một yêu cầu mới.")
    upload = st.file_uploader("Bản án", type=["pdf", "txt"], key="summary_upload")
    if upload is None:
        st.session_state.pop("summary_result", None)
        st.session_state.pop("summary_file_hash", None)
        return
    data = upload.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    if st.session_state.get("summary_file_hash") != digest:
        st.session_state.pop("summary_result", None)
        st.session_state.summary_file_hash = digest
    if st.button("Tóm tắt bản án", key="summary_submit"):
        st.session_state.pop("summary_result", None)
        parts = urlsplit(config.api_url)
        url = os.getenv("LEGAL_RAG_SUMMARY_API_URL") or urlunsplit((parts.scheme, parts.netloc, "/api/v1/summarize", "", ""))
        try:
            with st.spinner("Đang tóm tắt và kiểm chứng bản án…"):
                response = requests.post(url, files={"file": ("judgment.pdf" if upload.name.lower().endswith(".pdf") else "judgment.txt",
                                         data, "application/pdf" if upload.name.lower().endswith(".pdf") else "text/plain")},
                                         data={"include_sources": "true"}, headers={"X-API-Key": config.api_key},
                                         timeout=float(os.getenv("LEGAL_RAG_SUMMARY_TIMEOUT_SECONDS", "960")))
                if response.status_code != 200:
                    st.error(f"API không xử lý được yêu cầu (HTTP {response.status_code}). Kiểm tra mã lỗi trong trace của backend.")
                else:
                    payload = response.json()
                    if not isinstance(payload, dict):
                        raise ValueError("Invalid response")
                    st.session_state.summary_result = payload
        except requests.Timeout:
            st.error("Hết thời gian chờ. Backend có thể vẫn đang xử lý; không tự động gửi lại.")
        except (requests.RequestException, ValueError, TypeError):
            st.error("Không nhận được phản hồi hợp lệ từ API.")
    if st.session_state.get("summary_result"):
        render_summary(st.session_state.summary_result)
