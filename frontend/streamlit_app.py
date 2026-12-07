"""Streamlit prototype for the Vietnam Legal RAG Assistant."""

from __future__ import annotations

import time
from datetime import date
from html import escape
import sys
from pathlib import Path
from uuid import uuid4

import requests
import streamlit as st

# Streamlit may put ``frontend/`` rather than the repository root on sys.path
# when launched as ``streamlit run frontend/streamlit_app.py``.
REPOSITORY_ROOT = str(Path(__file__).resolve().parents[1])
if REPOSITORY_ROOT not in sys.path:
    sys.path.insert(0, REPOSITORY_ROOT)

from frontend.api_client import APIRequestError, ask as api_ask  # noqa: E402
from frontend.components.evidence_panel import (  # noqa: E402
    render_answer_with_citations,
    render_citation_sources,
    render_evidence_panel,
)
from frontend.config import APP_NAME, MAX_AS_OF_DATE, MIN_AS_OF_DATE, load_config  # noqa: E402
from frontend.landing import render_landing, render_page_transition, render_return_button  # noqa: E402
from frontend.mock_api import ask as mock_ask  # noqa: E402
from frontend.theme import ASSISTANT_LOGO, ASSISTANT_THEME_LOGOS, apply_theme, render_theme_picker  # noqa: E402


STATUS_LABELS = {
    "SUCCESS": "Đã có câu trả lời",
    "NEEDS_CLARIFICATION": "Cần bạn làm rõ thêm",
    "ABSTAIN": "Chưa đủ căn cứ để trả lời",
    "ERROR": "API gặp lỗi",
}
AS_OF_SOURCES = {
    "benchmark": "ngày của bộ câu hỏi",
    "query_text": "ngày trong câu hỏi",
    "user_input": "ngày bạn chọn",
    "system_today": "ngày hiện tại của hệ thống",
}
FALLBACK_DISCLAIMER = (
    "Thông tin chỉ mang tính tham khảo, không thay thế tư vấn pháp lý chuyên nghiệp."
)
REQUEST_ERROR_MESSAGES = {
    "AUTH_REQUIRED": "API từ chối xác thực. Hãy kiểm tra API key.",
    "INVALID_REQUEST": "API từ chối yêu cầu. Hãy kiểm tra dữ liệu nhập và giới hạn 2.000 ký tự của câu hỏi.",
    "INTERNAL_ERROR": "API gặp lỗi khi xử lý yêu cầu. Vui lòng thử lại sau.",
}


def render_result(payload: dict) -> None:
    """Render API response using its explicit status and canonical fields."""
    status = payload.get("status")

    timings = payload.get("timings") or {}
    if not isinstance(timings, dict):
        timings = {}

    def format_ms(value: object) -> str:
        return f"{value:.0f} ms" if isinstance(value, (int, float)) else "—"

    metadata = [
        f"Trạng thái: {STATUS_LABELS.get(status, status or 'Không rõ')}",
        f"Route: {payload.get('route', '—')} · "
        f"Grounding: {payload.get('grounding_status', '—')} · "
        f"Latency tổng: {format_ms(timings.get('total_ms'))}",
        " · ".join(
            (
                f"Retrieval: {format_ms(timings.get('retrieval_ms'))}",
                f"LLM: {format_ms(timings.get('llm_total_ms'))}",
                f"TTFT: {format_ms(timings.get('ttft_model_ms'))}",
            )
        ),
    ]
    if status == "SUCCESS":
        answer = payload.get("answer")
        if answer:
            render_answer_with_citations(answer, payload)
            render_citation_sources(payload)
        else:
            st.info("API chưa trả nội dung câu trả lời.")
    elif status == "NEEDS_CLARIFICATION":
        st.info(payload.get("clarification") or "Hệ thống cần thêm thông tin.")
    elif status == "ABSTAIN":
        st.info(payload.get("abstention_message") or "Hệ thống chưa đủ căn cứ để trả lời.")
    elif status == "ERROR":
        error = payload.get("error")
        message = error.get("message") if isinstance(error, dict) else None
        st.error(message or "API gặp lỗi khi xử lý câu hỏi.")
    else:
        st.error("API trả về status không được hỗ trợ.")

    # The API contract requires disclaimer in every user-visible response.
    disclaimer = payload.get("disclaimer") or FALLBACK_DISCLAIMER
    render_disclaimer(disclaimer)
    if status in ("SUCCESS", "ABSTAIN"):
        render_evidence_panel(payload)
    details = escape(" · ".join(metadata))
    date_row = ""
    if payload.get("as_of_date"):
        source = AS_OF_SOURCES.get(
            payload.get("as_of_date_source"), payload.get("as_of_date_source", "không rõ nguồn")
        )
        date_label = escape(f"Thời điểm áp dụng: {payload['as_of_date']} ({source})")
        date_row = f"<div>{date_label}</div>"
    st.html(f'<div class="qa-response-meta"><div>{details}</div>{date_row}</div>')


def render_disclaimer(text: str) -> None:
    st.caption(f"- *{text}*")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def _append_message(role: str, **message_fields: object) -> None:
    """Append one chat item to session history in display order."""
    st.session_state.messages.append({"role": role, **message_fields})


def _save_conversation() -> None:
    messages = st.session_state.get("messages", [])
    if not messages:
        return
    conversations = st.session_state.setdefault("conversations", {})
    conversation_id = st.session_state.get("conversation_id")
    if conversation_id is None:
        conversation_id = _new_id("chat")
        st.session_state.conversation_id = conversation_id
    connection = st.session_state.session_connection
    st.session_state.setdefault("active_conversations", {})[connection] = conversation_id
    previous = conversations.get(conversation_id)
    if previous and len(previous["messages"]) == len(messages):
        return
    title = " ".join(messages[0]["content"].split())
    conversations[conversation_id] = {
        "title": title,
        "messages": messages.copy(),
        "session_id": st.session_state.get("session_id"),
        "connection": connection,
    }


def _history_connection(conversation: dict) -> tuple:
    connection = conversation["connection"]
    if len(connection) == 2:
        mode, url = connection
        environment = conversation.get("api_environment", "Local") if mode == "API" else None
        return mode, url, environment
    return connection


def _restore_conversation(conversation_id: str) -> None:
    conversation = st.session_state.conversations[conversation_id]
    st.session_state.conversation_id = conversation_id
    st.session_state.messages = conversation["messages"].copy()
    session_id = conversation["session_id"]
    if session_id:
        st.session_state.session_id = session_id
    else:
        st.session_state.pop("session_id", None)


def _open_conversation(conversation_id: str) -> None:
    _restore_conversation(conversation_id)
    st.session_state.workspace_mode = "Hỏi đáp pháp luật"


def _render_conversation_history() -> None:
    st.subheader("Lịch sử hỏi đáp")
    connection = st.session_state.session_connection
    conversations = {
        conversation_id: conversation
        for conversation_id, conversation in st.session_state.get("conversations", {}).items()
        if _history_connection(conversation) == connection
    }
    if not conversations:
        st.caption("Chưa có cuộc trò chuyện nào.")
        return
    current = st.session_state.get("conversation_id")
    for conversation_id in reversed(conversations):
        conversation = conversations[conversation_id]
        st.button(
            conversation["title"],
            key=f"history_{conversation_id}",
            type="tertiary",
            width="stretch",
            wrap=False,
            icon=":material/chat:" if conversation_id == current else None,
            on_click=_open_conversation,
            args=(conversation_id,),
        )


def main() -> None:
    st.set_page_config(
        page_title=APP_NAME,
        page_icon="⚖️",
        layout="centered",
    )
    render_page_transition()
    show_workspace = st.session_state.get("show_workspace", False)
    theme = render_theme_picker(landing=not show_workspace)
    if not show_workspace:
        render_landing(theme)
        return

    config = load_config()
    st.html("""
        <style>
            @media screen {
                [data-testid="stApp"] {
                    --legalrag-header-height: 7rem;
                }
                [data-testid="stHeader"] {
                    min-height: var(--legalrag-header-height);
                    z-index: 10;
                }
                [data-testid="stHeader"] > [data-testid="stToolbar"] {
                    align-self: flex-start;
                    height: 2.75rem;
                }
                [data-testid="stMainBlockContainer"] {
                    padding-top: var(--legalrag-header-height);
                    max-width: 800px;
                    margin-inline: auto;
                    padding-inline: clamp(1rem, 3vw, 20px);
                }
                .st-key-workspace_panel {
                    margin-top: 0.75rem;
                    padding: clamp(0.75rem, 2.5vw, 1.5rem);
                    border: 1px solid var(
                        --legalrag-panel-border,
                        color-mix(in srgb, currentColor 12%, transparent)
                    );
                    border-radius: 1.25rem;
                    background-color: var(
                        --legalrag-panel-bg,
                        color-mix(in srgb, currentColor 2%, transparent)
                    );
                }
                .st-key-qa_content:not(:has([data-testid="stChatMessage"])) {
                    padding-block-start: .75rem;
                }
                [data-testid="stMainBlockContainer"]:has(.st-key-qa_content) {
                    padding-bottom: .5rem;
                }
                .st-key-qa_intro {
                    flex: 1;
                    justify-content: center;
                    text-align: center;
                }
                .st-key-qa_intro [data-testid="stElementContainer"]:has([data-testid="stImage"]) {
                    align-self: center;
                    margin-inline: auto;
                    max-width: min(76vw, 44dvh);
                }
                .st-key-qa_intro [data-testid="stImage"] {
                    display: flex;
                    justify-content: center;
                }
                .st-key-qa_intro img {
                    display: block;
                    margin-inline: auto;
                    max-width: min(76vw, 44dvh);
                    height: auto;
                }
                .st-key-qa_content:has([data-testid="stChatInputTextArea"]:is(
                    :focus, :not(:placeholder-shown)
                )) .st-key-qa_intro [data-testid="stImage"] {
                    visibility: hidden;
                }
                .st-key-qa_intro h1 {
                    margin: 0;
                    padding: 0;
                    font-size: clamp(1.15rem, 2.5vw, 1.5rem);
                    line-height: 1.3;
                    text-align: center;
                }
                .st-key-qa_content {
                    min-height: calc(100dvh - var(--legalrag-header-height) - 1.25rem);
                }
                .st-key-workspace_panel:has(.st-key-qa_content) {
                    border: 0;
                    background: transparent;
                    padding-block: 0;
                }
                .st-key-qa_content [data-testid="stChatMessage"]:has(
                    [data-testid="stChatMessageAvatarUser"]
                ) {
                    align-self: flex-end;
                    margin-inline-start: auto;
                    width: fit-content;
                    max-width: 90%;
                    border-radius: 1rem 1rem 0.35rem 1rem;
                }
                .st-key-qa_content [data-testid="stChatMessage"]:has(
                    [data-testid="stChatMessageAvatarImage"]
                ) {
                    flex-direction: column;
                    align-items: stretch;
                    gap: .35rem;
                    width: 100%;
                    background: transparent;
                    padding: 0;
                }
                .st-key-qa_content [data-testid="stChatMessage"]:has(
                    [data-testid="stChatMessageAvatarImage"]
                ) [data-testid="stChatMessageContent"] {
                    width: 100%;
                    min-width: 0;
                }
                .st-key-qa_content .qa-response-meta {
                    color: color-mix(in srgb, var(--text-color, currentColor) 75%, transparent);
                    font-size: .75rem;
                    line-height: 1.35;
                    overflow-wrap: anywhere;
                }
                .st-key-qa_content:has([data-testid="stChatMessage"]) .st-key-qa_intro {
                    display: none;
                }
                .st-key-qa_content .st-key-qa_composer {
                    position: sticky;
                    bottom: 0;
                    z-index: 2;
                    margin-top: auto;
                    padding-block: 0.5rem;
                    background-color: var(--legalrag-composer-bg, var(--legalrag-panel-bg, var(--background-color)));
                }
                .st-key-qa_composer [data-testid="stChatInput"] > div {
                    --composer-accent: var(--season-accent, #08658b);
                    border: 1px solid var(--composer-accent);
                    border-radius: 1.25rem;
                    background: var(--legalrag-panel-bg, var(--background-color));
                }
                .st-key-qa_composer [data-testid="stChatInput"] > div:focus-within {
                    border-color: var(--composer-accent);
                    box-shadow: 0 0 0 3px color-mix(in srgb, var(--composer-accent) 20%, transparent);
                }
                .st-key-qa_composer [data-testid="stChatInputTextArea"] {
                    min-height: 2rem;
                }
                .st-key-qa_composer [data-testid="stChatInput"]:focus-within [data-testid="stChatInputTextArea"] {
                    min-height: 3.75rem;
                }
                @media (prefers-reduced-motion: no-preference) {
                    .st-key-qa_composer [data-testid="stChatInputTextArea"] {
                        transition: min-height 160ms ease;
                    }
                }
                .st-key-qa_composer button[data-testid="stChatInputSubmitButton"] {
                    width: 2.5rem;
                    height: 2.5rem;
                    padding: 0;
                    border-radius: 50%;
                }
                .st-key-qa_composer button[data-testid="stChatInputSubmitButton"]:disabled {
                    background: color-mix(in srgb, var(--composer-accent) 12%, transparent);
                }
                .st-key-qa_content [data-testid="stChatMessage"] strong:not(
                    [data-testid="stExpander"] *, [data-testid="stAlert"] *, button *
                ) {
                    color: var(--season-accent, #08658b);
                    font-weight: 750;
                }
                .st-key-qa_content [class*="st-key-citation_"] button:not(:disabled) {
                    min-height: 0;
                    padding: .2rem .65rem;
                    border: 1px solid color-mix(in srgb, var(--season-accent) 20%, transparent);
                    border-radius: .45rem;
                    background-color: color-mix(in srgb, var(--season-accent) 10%, transparent);
                    color: color-mix(in srgb, var(--season-accent) 56%, var(--text-color));
                    font-weight: 700;
                }
                .st-key-qa_content [class*="st-key-citation_"] button:not(:disabled):hover {
                    background-color: color-mix(in srgb, var(--season-accent) 17%, transparent);
                }
                .st-key-qa_content [data-testid="stStatusWidget"] summary:has(
                    [data-testid="stStatusWidgetRunningIcon"]
                ) :is([data-testid="stMarkdownContainer"], [data-testid="stStatusWidgetRunningIcon"]) {
                    color: var(--season-accent, #08658b);
                    font-weight: 650;
                }
                [data-testid="stSidebar"][data-collapsed="false"] {
                    width: min(346px, 90vw) !important;
                    min-width: 0;
                    max-width: min(346px, 90vw);
                }
                [data-testid="stSidebar"] :has(> [data-testid="stSidebarResizeHandle"]) {
                    display: none;
                }
                [data-testid="stSidebarContent"]:has(.st-key-return_to_legal_landing) {
                    position: relative;
                }
                [data-testid="stSidebarHeader"]:has([data-testid="stSidebarCollapseButton"]) {
                    height: 3.75rem;
                    align-items: center;
                    margin-bottom: 0.5rem;
                }
                [data-testid="stSidebarUserContent"]:has(.st-key-return_to_legal_landing),
                [data-testid="stSidebarUserContent"] :has(.st-key-return_to_legal_landing) {
                    position: static;
                }
                .st-key-return_to_legal_landing {
                    position: absolute;
                    inset-block-start: 1.875rem;
                    inset-inline-start: 1rem;
                    max-width: calc(100% - 4rem);
                    translate: 0 -50%;
                    z-index: 1;
                }
                .st-key-return_to_legal_landing button {
                    color: #c73546;
                    font-weight: 600;
                }
                .st-key-return_to_legal_landing button:hover,
                .st-key-return_to_legal_landing button:active {
                    color: #a32233;
                }
                .st-key-sidebar_brand {
                    padding-block: .35rem .6rem;
                }
                .st-key-sidebar_brand [data-testid="stMarkdownContainer"] {
                    max-width: 10rem;
                    font-size: 1rem;
                    line-height: 1.2;
                    letter-spacing: .025em;
                    text-transform: uppercase;
                }
                .st-key-conversation_history [data-testid="stButton"] button {
                    justify-content: flex-start;
                    text-align: start;
                    min-width: 0;
                    padding-inline-start: .25rem;
                    color: var(--season-button-bg, var(--season-text-color, currentColor));
                }
                .st-key-conversation_history button > div,
                .st-key-conversation_history button > div > span:has([data-testid="stMarkdownContainer"]) {
                    justify-content: flex-start;
                    width: 100%;
                    min-width: 0;
                    text-align: start;
                }
                .st-key-conversation_history button [data-testid="stMarkdownContainer"] p {
                    overflow: hidden;
                    text-align: start;
                    text-overflow: ellipsis;
                    white-space: nowrap;
                }
                .st-key-conversation_history [data-testid="stButton"] button:hover {
                    background-color: color-mix(in srgb, currentColor 10%, transparent);
                }
            }
            [data-testid="stChatMessageAvatarImage"] {
                width: 2.5rem;
                height: 2.5rem;
                flex-shrink: 0;
                padding: 3px;
                object-fit: contain;
                border: 2px solid transparent;
                border-radius: 0.7rem;
                background:
                    linear-gradient(#fff, #fff) padding-box,
                    linear-gradient(135deg, #38bdf8, #6366f1 55%, #a855f7) border-box;
            }
        </style>
    """)
    apply_theme(theme)
    assistant_logo = ASSISTANT_THEME_LOGOS.get(theme, ASSISTANT_LOGO)
    with st.sidebar:
        render_return_button()
        with st.container(
            horizontal=True,
            horizontal_alignment="center",
            vertical_alignment="center",
            gap="xsmall",
            key="sidebar_brand",
        ):
            st.image(assistant_logo, width=64)
            st.markdown(f"**{APP_NAME}**", width="content")
        if st.button("Cuộc trò chuyện mới", type="primary", width="stretch"):
            active_conversations = st.session_state.get("active_conversations", {})
            active_conversations.pop(st.session_state.get("session_connection"), None)
            st.session_state.pop("session_id", None)
            st.session_state.pop("conversation_id", None)
            st.session_state.messages = []
            st.session_state.workspace_mode = "Hỏi đáp pháp luật"
        workspace_mode = st.selectbox(
            "Chế độ",
            ("Hỏi đáp pháp luật", "Tóm tắt bản án"),
            key="workspace_mode",
        )
        selected_date = render_date_settings()
        history_panel = st.container(key="conversation_history")
        mode, api_url, missing_cloud_url, api_environment = render_connection_settings(config)

    with st.container(key="workspace_panel"):
        if workspace_mode == "Hỏi đáp pháp luật":
            with st.container(key="qa_content"):
                render_qa(config, mode, api_url, missing_cloud_url, selected_date, assistant_logo)
        else:
            from frontend.components.summary_panel import render_summary_tab

            render_summary_tab(config, api_url=api_url, api_environment=api_environment)
    _save_conversation()
    with history_panel:
        _render_conversation_history()


def _save_widget_selection(key: str) -> None:
    st.session_state[f"saved_{key}"] = st.session_state[key]


def render_connection_settings(config):
    st.subheader("Kết nối")
    # Widget keys are cleaned up on the landing page. Restore from session state.
    st.session_state.response_source = st.session_state.get("saved_response_source", "Demo (mock)")
    mode = st.radio(
        "Nguồn phản hồi",
        ["Demo (mock)", "API"],
        key="response_source",
        on_change=_save_widget_selection,
        args=("response_source",),
    )
    api_environment = "Local"
    if mode == "API":
        st.session_state.api_environment = st.session_state.get("saved_api_environment", "Local")
        api_environment = st.radio(
            "Môi trường API",
            ["Local", "Cloud"],
            key="api_environment",
            on_change=_save_widget_selection,
            args=("api_environment",),
        )
    api_url = config.cloud_api_url if api_environment == "Cloud" else config.local_api_url
    missing_cloud_url = mode == "API" and api_environment == "Cloud" and not api_url
    connection = (mode, api_url, api_environment) if mode == "API" else (mode, config.mock_url, None)
    _switch_chat_connection(connection)
    if missing_cloud_url:
        st.warning("Chưa cấu hình LEGAL_RAG_CLOUD_API_URL cho API Cloud.")
    if mode == "Demo (mock)":
        st.info("Dữ liệu giả lập chỉ để xem giao diện, không phải tư vấn pháp lý.")
    return mode, api_url, missing_cloud_url, api_environment


def _switch_chat_connection(connection: tuple) -> None:
    previous = st.session_state.get("session_connection")
    if previous == connection:
        return
    active_conversations = st.session_state.setdefault("active_conversations", {})
    current = st.session_state.get("conversation_id")
    conversations = st.session_state.get("conversations", {})
    # Preserve the open conversation from sessions created before histories were split.
    if current in conversations:
        active_conversations[_history_connection(conversations[current])] = current
    st.session_state.session_connection = connection
    target = active_conversations.get(connection)
    if target in conversations:
        _restore_conversation(target)
    else:
        st.session_state.pop("session_id", None)
        st.session_state.pop("conversation_id", None)
        st.session_state.messages = []


def render_date_settings() -> date | None:
    st.markdown("**Thời điểm áp dụng pháp luật**")
    st.session_state.use_selected_date = st.session_state.get("saved_use_selected_date", False)
    use_selected_date = st.checkbox(
        "Tự chọn ngày tra cứu",
        key="use_selected_date",
        on_change=_save_widget_selection,
        args=("use_selected_date",),
    )
    if use_selected_date:
        st.session_state.selected_date = st.session_state.get("saved_selected_date", date.today())
        return st.date_input(
            "Chọn ngày áp dụng pháp luật",
            min_value=MIN_AS_OF_DATE,
            max_value=MAX_AS_OF_DATE,
            key="selected_date",
            on_change=_save_widget_selection,
            args=("selected_date",),
        )
    st.caption("API sẽ xác định ngày áp dụng và trả về nguồn ngày.")
    return None


def render_qa(config, mode, api_url, missing_cloud_url, selected_date, assistant_logo) -> None:
    with st.container(key="qa_intro"):
        st.image(assistant_logo, width=360)
        st.html("<h1>Bạn muốn hỏi gì về pháp luật?</h1>")

    if "messages" not in st.session_state:
        st.session_state.messages = []
    history = st.container()
    for message in st.session_state.messages:
        avatar = assistant_logo if message["role"] == "assistant" else None
        with history, st.chat_message(message["role"], avatar=avatar):
            if message["role"] == "assistant" and isinstance(
                message.get("payload"), dict
            ):
                render_result(message["payload"])
            else:
                # Markdown collapses plain newlines; render user text verbatim
                # so Shift+Enter line breaks remain visible in chat history.
                st.text(message["content"])
                if message.get("disclaimer"):
                    render_disclaimer(message["disclaimer"])

    with st.container(key="qa_composer"):
        question = st.chat_input(
            "Nhập câu hỏi pháp lý của bạn…",
            disabled=missing_cloud_url,
        )
        st.caption("Nhấn Shift+Enter để xuống dòng; Enter để gửi.")
    if missing_cloud_url or not question:
        return

    _append_message("user", content=question)
    with history, st.chat_message("user"):
        st.text(question)

    request_id = _new_id("req")
    session_args = {"session_id": st.session_state["session_id"]} if st.session_state.get("session_id") else {}
    selected_date_text = selected_date.isoformat() if selected_date else None
    with history, st.chat_message("assistant", avatar=assistant_logo):
        status_box = st.status("Đang tra cứu pháp luật…", expanded=False)
        try:
            if mode == "Demo (mock)":
                if config.mock_url:
                    result = api_ask(
                        question,
                        api_url=config.mock_url,
                        **session_args,
                        as_of_date=selected_date_text,
                        request_id=request_id,
                        timeout_seconds=config.request_timeout_seconds,
                    )
                else:
                    time.sleep(0.2)
                    result = mock_ask(
                        question,
                        as_of_date=selected_date_text,
                        request_id=request_id,
                    )
            else:
                def update_progress(event: dict) -> None:
                    label = event.get("message") or event.get("stage")
                    if label:
                        status_box.update(label=str(label), state="running")

                result = api_ask(
                    question,
                    api_url=api_url,
                    api_key=config.api_key,
                    as_of_date=selected_date_text,
                    **session_args,
                    request_id=request_id,
                    timeout_seconds=config.request_timeout_seconds,
                    on_status=update_progress,
                )
            if result.get("session_id") is not None:
                st.session_state["session_id"] = result["session_id"]
            elif "session_id" in result:
                # An explicit null, whatever the status, means the server dropped the id (unknown or
                # expired): start a new session. A body without the field keeps the current id.
                st.session_state.pop("session_id", None)
            completion_label = (
                "Đã có câu trả lời" if result.get("status") == "SUCCESS" else "Đã nhận phản hồi"
            )
            status_box.update(label=completion_label, state="complete")
            render_result(result)
            _append_message("assistant", payload=result)
        except requests.Timeout:
            status_box.update(label="API quá thời gian chờ", state="error")
            message = "API phản hồi quá chậm. Vui lòng thử lại sau."
            st.error(message)
            render_disclaimer(FALLBACK_DISCLAIMER)
            _append_message(
                "assistant", content=message, disclaimer=FALLBACK_DISCLAIMER
            )
        except requests.RequestException as exc:
            status_box.update(label="Yêu cầu API thất bại", state="error")
            message = "Không gọi được API. Hãy kiểm tra URL và trạng thái backend."
            if isinstance(exc, APIRequestError):
                if exc.error_code == "SESSION_NOT_FOUND":
                    st.session_state.pop("session_id", None)
                if exc.error_code == "RATE_LIMITED":
                    message = str(exc)
                else:
                    message = REQUEST_ERROR_MESSAGES.get(exc.error_code, message)
            st.error(message)
            render_disclaimer(FALLBACK_DISCLAIMER)
            _append_message(
                "assistant", content=message, disclaimer=FALLBACK_DISCLAIMER
            )
        except (ValueError, TypeError) as exc:
            status_box.update(label="Phản hồi không hợp lệ", state="error")
            st.error(f"Không đọc được phản hồi từ API: {exc}")
            render_disclaimer(FALLBACK_DISCLAIMER)
            _append_message(
                "assistant",
                content="API trả về dữ liệu không đúng định dạng.",
                disclaimer=FALLBACK_DISCLAIMER,
            )


if __name__ == "__main__":
    main()
