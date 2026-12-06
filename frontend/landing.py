"""Product introduction shown before the legal workspace."""

import streamlit as st

from frontend.theme import WINTER_BACKGROUND_COLOR


def _open_workspace() -> None:
    st.session_state.show_workspace = True


def _return_to_landing() -> None:
    st.session_state.show_workspace = False


def render_return_button() -> None:
    st.button(
        "Về trang giới thiệu",
        key="return_to_legal_landing",
        type="tertiary",
        on_click=_return_to_landing,
    )


def render_page_transition() -> None:
    st.html("""
        <style>
            @media (prefers-reduced-motion: no-preference) {
                .st-key-workspace_panel {
                    animation: legal-slide-up 380ms cubic-bezier(.2, .75, .3, 1);
                }
                .st-key-legal_landing_return {
                    animation: legal-slide-down 380ms cubic-bezier(.2, .75, .3, 1);
                }
            }
            @keyframes legal-slide-up {
                from { translate: 0 3rem; opacity: .25; }
                to { translate: 0 0; opacity: 1; }
            }
            @keyframes legal-slide-down {
                from { translate: 0 -3rem; opacity: .25; }
                to { translate: 0 0; opacity: 1; }
            }
        </style>
        <script>
            document.legalPageNavigation?.abort();
            document.legalPageNavigation = new AbortController();
            document.addEventListener("keydown", (event) => {
                if (event.defaultPrevented || event.repeat || event.isComposing ||
                    event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;

                const selector = {
                    ArrowDown: ".st-key-enter_legal_workspace button",
                    ArrowUp: ".st-key-return_to_legal_landing button",
                }[event.key];
                if (!selector) return;

                const button = document.querySelector(selector);
                if (!button || button.disabled) return;

                const activeControl = event.target.closest?.(
                    'input, textarea, select, button, a, summary, [contenteditable], ' +
                    '[role="tablist"], [role="listbox"], [role="menu"], [role="dialog"], ' +
                    '[role="radiogroup"], [role="spinbutton"], [role="combobox"], [role="grid"]'
                );
                if (activeControl && activeControl !== button) return;

                event.preventDefault();
                button.click();
            }, { signal: document.legalPageNavigation.signal });
        </script>
    """, unsafe_allow_javascript=True)


def render_landing(theme: str) -> None:
    returning = st.session_state.get("show_workspace") is False
    landing_key = "legal_landing_return" if returning else "legal_landing"
    with st.container(key=landing_key):
        st.html("""
            <style>
                [data-testid="stApp"]:has(.legal-hero) {
                    --landing-bg: #f3f7fa;
                    --landing-text: #122339;
                    --landing-muted: #40536a;
                    --landing-accent: #08658b;
                    --landing-accent-hover: #064b69;
                    --landing-button-text: #fff;
                    --landing-icon-bg: #e1f2fa;
                    --landing-icon-text: #075985;
                    --landing-brand-border: #cfdae4;
                    --landing-card-border: #d6e2eb;
                    --landing-card: #fff;
                    background: var(--landing-bg);
                    color-scheme: light;
                }
                [data-testid="stApp"]:has(.legal-hero[data-theme="Dark"]) {
                    --landing-bg: #101010;
                    --landing-text: #f8f5eb;
                    --landing-muted: #d5cfc2;
                    --landing-accent: #f7cf53;
                    --landing-accent-hover: #ffe18a;
                    --landing-button-text: #241b05;
                    --landing-icon-bg: #352b13;
                    --landing-icon-text: #f7cf53;
                    --landing-brand-border: #494130;
                    --landing-card-border: #494130;
                    --landing-card: #1c1a16;
                    color-scheme: dark;
                }
                [data-testid="stApp"]:has(.legal-hero[data-theme="Spring"]) {
                    --landing-bg: #fff5f8;
                    --landing-text: #462133;
                    --landing-muted: #684250;
                    --landing-accent: #9c2e53;
                    --landing-accent-hover: #78203e;
                    --landing-icon-bg: #ffe6ef;
                    --landing-icon-text: #9c2e53;
                    --landing-brand-border: #eed1df;
                    --landing-card-border: #eed1df;
                }
                [data-testid="stApp"]:has(.legal-hero[data-theme="Winter"]) {
                    --landing-bg: __WINTER_BACKGROUND__;
                    --landing-text: #fcfdff;
                    --landing-muted: #e4e9f8;
                    --landing-accent: #d0e2ff;
                    --landing-accent-hover: #e8eff9;
                    --landing-button-text: #252c50;
                    --landing-icon-bg: #30375f;
                    --landing-icon-text: #d0e2ff;
                    --landing-brand-border: #747eab;
                    --landing-card-border: #747eab;
                    --landing-card: #30375f;
                }
                [data-testid="stApp"]:has(.legal-hero) :is([data-testid="stMain"], [data-testid="stHeader"]) {
                    background: var(--landing-bg);
                }
                [data-testid="stApp"]:has(.legal-hero) :is(
                    [data-testid="stHeader"] button,
                    .st-key-landing_header [data-testid="stPopoverButton"]
                ) {
                    color: var(--landing-text);
                }
                [data-testid="stMainBlockContainer"]:has(.legal-hero) {
                    max-width: 1260px;
                    padding: 3.75rem clamp(1.25rem, 5vw, 4.75rem) 3rem;
                }
                .st-key-legal_landing, .st-key-legal_landing_return {
                    color: var(--landing-text);
                }
                .st-key-landing_header {
                    padding-bottom: .85rem;
                    border-bottom: 1px solid var(--landing-brand-border);
                }
                .st-key-landing_header [data-testid="stPopoverButton"] {
                    border: 1px solid var(--landing-brand-border);
                    border-radius: 999px;
                    padding-inline: .8rem;
                }
                .st-key-landing_brand [data-testid="stMarkdownContainer"] {
                    color: var(--landing-text);
                }
                .legal-icon {
                    display: inline-grid;
                    flex-shrink: 0;
                    place-items: center;
                    width: 2.75rem;
                    height: 2.75rem;
                    border-radius: .8rem;
                    background: var(--landing-icon-bg);
                    color: var(--landing-icon-text);
                    font-size: 1.3rem;
                }
                .legal-hero {
                    padding-top: clamp(1.5rem, 5vw, 4rem);
                    max-width: 58rem;
                }
                .legal-hero h1 {
                    margin: 0;
                    padding: 0;
                    color: var(--landing-text);
                    font-size: clamp(2.35rem, 6vw, 4.6rem);
                    line-height: 1.08;
                    letter-spacing: -.035em;
                    text-wrap: balance;
                }
                .legal-hero h1 span { color: var(--landing-accent); }
                .legal-hero p {
                    max-width: 45rem;
                    margin: 1.35rem 0 .65rem;
                    color: var(--landing-muted);
                    font-size: clamp(1rem, 2vw, 1.25rem);
                    line-height: 1.6;
                }
                .st-key-enter_legal_workspace button {
                    min-height: 3rem;
                    padding-inline: 1.35rem;
                    border: 1px solid var(--landing-accent);
                    border-radius: .8rem;
                    background: var(--landing-accent);
                    color: var(--landing-button-text);
                    font-weight: 700;
                }
                .st-key-enter_legal_workspace button:hover,
                .st-key-enter_legal_workspace button:active {
                    background: var(--landing-accent-hover);
                    border-color: var(--landing-accent-hover);
                    color: var(--landing-button-text);
                }
                .st-key-enter_legal_workspace button:focus-visible {
                    outline: 3px solid var(--landing-accent);
                    outline-offset: 3px;
                }
                .legal-features {
                    display: grid;
                    grid-template-columns: repeat(3, minmax(0, 1fr));
                    gap: 1rem;
                    margin-top: clamp(1.5rem, 4vw, 3.5rem);
                }
                .legal-feature {
                    padding: 1.35rem;
                    border: 1px solid var(--landing-card-border);
                    border-radius: 1rem;
                    background: var(--landing-card);
                    box-shadow: 0 6px 20px #12233908;
                }
                .legal-feature h2 {
                    margin: .9rem 0 .4rem;
                    padding: 0;
                    color: var(--landing-text);
                    font-size: 1.18rem;
                }
                .legal-feature p {
                    margin: 0;
                    color: var(--landing-muted);
                    line-height: 1.55;
                }
                @media (max-width: 700px) {
                    .legal-features { grid-template-columns: 1fr; }
                }
            </style>
            <section class="legal-hero" data-theme="__THEME__" aria-labelledby="legal-hero-title">
                <h1 id="legal-hero-title">Tra cứu pháp luật, <span>hiểu rõ căn cứ</span></h1>
                <p>Đặt câu hỏi bằng tiếng Việt, xem các điều khoản được trích dẫn và đọc tóm tắt bản án ngay trong trợ lý.</p>
            </section>
        """.replace("__WINTER_BACKGROUND__", WINTER_BACKGROUND_COLOR).replace("__THEME__", theme))
        st.button(
            "Mở trợ lý pháp lý ↓",
            key="enter_legal_workspace",
            type="primary",
            on_click=_open_workspace,
        )
        st.html("""
            <section class="legal-features" aria-label="Tính năng của trợ lý">
                <article class="legal-feature">
                    <span class="legal-icon" aria-hidden="true">?</span>
                    <h2>Hỏi đáp pháp luật</h2>
                    <p>Đặt câu hỏi theo tình huống của bạn và chọn thời điểm áp dụng pháp luật khi cần.</p>
                </article>
                <article class="legal-feature">
                    <span class="legal-icon" aria-hidden="true">§</span>
                    <h2>Xem căn cứ pháp lý</h2>
                    <p>Đọc điều khoản được trích dẫn và kiểm tra thông tin hiệu lực của văn bản.</p>
                </article>
                <article class="legal-feature">
                    <span class="legal-icon" aria-hidden="true">≡</span>
                    <h2>Tóm tắt bản án</h2>
                    <p>Nắm các nội dung chính của bản án trong một bản tóm tắt có cấu trúc.</p>
                </article>
            </section>
        """)
