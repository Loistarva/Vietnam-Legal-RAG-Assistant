"""Citation and evidence rendering for AskResponse payloads."""

from __future__ import annotations

import re
from typing import Any

import streamlit as st

from retrieval.temporal import classify_effectivity_at


_CITATION_MARKER = re.compile(r"\[(\d+)\]")
_EVIDENCE_SCROLL_THRESHOLD_CHARS = 900
_EVIDENCE_SCROLL_HEIGHT_PX = 260


def _evidence_by_index(payload: dict[str, Any]) -> dict[int, dict[str, Any]]:
    evidence = payload.get("evidence")
    if not isinstance(evidence, list):
        return {}
    return {
        item["evidence_index"]: item
        for item in evidence
        if isinstance(item, dict)
        and isinstance(item.get("evidence_index"), int)
    }


def render_answer_with_citations(answer: str, payload: dict[str, Any]) -> None:
    """Render answer text and actionable citation markers tied to evidence."""
    evidence_by_index = _evidence_by_index(payload)
    citations = payload.get("citations")
    cited_indices = {
        item.get("evidence_index")
        for item in citations or []
        if isinstance(item, dict) and isinstance(item.get("evidence_index"), int)
    }
    cited_indices.intersection_update(evidence_by_index)
    query_id = payload.get("query_id") or "response"

    pieces = _CITATION_MARKER.split(answer)
    for index, piece in enumerate(pieces):
        if index % 2 == 0:
            if piece:
                st.markdown(piece)
            continue
        evidence_index = int(piece)
        if evidence_index in cited_indices:
            evidence = evidence_by_index[evidence_index]
            _render_citation_button(evidence, query_id, evidence_index, str(index))
        else:
            st.markdown(f"[{evidence_index}]")


def render_citation_sources(payload: dict[str, Any]) -> None:
    """Group cited provisions by document while retaining each evidence link."""
    evidence_by_index = _evidence_by_index(payload)
    citations = payload.get("citations")
    if not isinstance(citations, list):
        return
    sources: dict[tuple[str, str], dict[int, dict[str, Any]]] = {}
    for citation in citations:
        index = citation.get("evidence_index") if isinstance(citation, dict) else None
        if not isinstance(index, int) or index not in evidence_by_index:
            continue
        evidence = evidence_by_index[index]
        title = evidence.get("document_title") or "Văn bản pháp luật"
        document = evidence.get("document_id") or evidence.get("document_number") or title
        sources.setdefault((document, title), {})[index] = evidence

    if sources:
        st.markdown("**Nguồn trích dẫn**")
        query_id = payload.get("query_id") or "response"
        for (_, title), provisions in sources.items():
            with st.container(horizontal=True, vertical_alignment="center", gap="xsmall"):
                st.markdown(f"- *{title}*", width="content")
                for index, evidence in provisions.items():
                    _render_citation_button(evidence, query_id, index, "source")


def _render_citation_button(evidence: dict[str, Any], query_id: str, index: int, location: str) -> None:
    title = evidence.get("document_title") or "Văn bản pháp luật"
    article = str(evidence.get("article_number") or "").strip()
    label = f"Điều {article}" if article and article[0].isdigit() else article
    st.button(
        label or f"Căn cứ [{index}]",
        key=f"citation_{query_id}_{index}_{location}",
        on_click=_select_evidence,
        args=(query_id, index),
        help=f"[{index}] {title}",
    )


def _select_evidence(query_id: str, evidence_index: int | None) -> None:
    st.session_state[f"selected_evidence_{query_id}"] = evidence_index


def render_evidence_panel(payload: dict[str, Any]) -> None:
    """Show citation metadata and the exact evidence item for each citation."""
    evidence_by_index = _evidence_by_index(payload)
    citations = payload.get("citations")
    citations = citations if isinstance(citations, list) else []
    cited_indices = [
        item.get("evidence_index")
        for item in citations
        if isinstance(item, dict) and isinstance(item.get("evidence_index"), int)
    ]
    query_id = str(payload.get("query_id") or "response")
    selected_index = st.session_state.get(f"selected_evidence_{query_id}")

    selected = selected_index in cited_indices and selected_index in evidence_by_index
    panel_label = "Căn cứ pháp lý (Evidence Panel)"
    if selected:
        panel_label += f" · [{selected_index}]"

    with st.expander(panel_label, expanded=True):
        if not cited_indices:
            st.write("Không có căn cứ trích dẫn.")
            return

        if selected:
            st.button(
                "Hiện tất cả căn cứ",
                key=f"all_evidence_{query_id}",
                on_click=_select_evidence,
                args=(query_id, None),
            )
            cited_indices = [selected_index]

        for evidence_index in cited_indices:
            item = evidence_by_index.get(evidence_index)
            if item is None:
                continue
            title = item.get("document_title") or "Văn bản pháp luật"
            number = item.get("document_number")
            provision = " · ".join(
                str(item[key])
                for key in ("article_number", "clause_number", "point_ref")
                if item.get(key)
            )
            heading = f"[{evidence_index}] {title}"
            if number:
                heading += f" ({number})"
            if provision:
                heading += f" · {provision}"

            with st.container(border=True):
                st.markdown(f"**{heading}**")
                breadcrumb = item.get("breadcrumb")
                if breadcrumb:
                    st.caption(breadcrumb)
                content = item.get("content")
                if content:
                    if len(content) > _EVIDENCE_SCROLL_THRESHOLD_CHARS:
                        with st.container(
                            height=_EVIDENCE_SCROLL_HEIGHT_PX, border=False
                        ):
                            st.write(content)
                    else:
                        st.write(content)
                as_of_date = payload.get("as_of_date")
                if as_of_date:
                    st.caption(f"Hiệu lực tại {as_of_date}: {_effectivity_at(item, as_of_date)}")
                effective_from = item.get("effective_from")
                effective_to = item.get("effective_to")
                if effective_from or effective_to:
                    effective_range = f"{effective_from or '...'} → {effective_to or 'chưa hết hiệu lực'}"
                    st.caption(f"Hiệu lực: {effective_range}")
                validity = item.get("validity_status") or item.get("provision_status")
                if validity:
                    st.caption(f"Tình trạng hiện nay: {validity}")
                source_url = item.get("source_url")
                if source_url:
                    st.link_button("Mở nguồn văn bản", source_url)
                if selected_index == evidence_index:
                    st.success("Căn cứ được chọn từ ký hiệu citation trong câu trả lời.")


def _effectivity_at(item: dict[str, Any], as_of_date: str) -> str:
    return classify_effectivity_at(item.get("effective_from"), item.get("effective_to"), as_of_date)
