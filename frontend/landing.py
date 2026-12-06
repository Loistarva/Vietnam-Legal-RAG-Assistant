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
                    --landing-title-accent: #08739c;
                    --landing-accent-hover: #064b69;
                    --landing-button-text: #fff;
                    --landing-icon-bg: #e1f2fa;
                    --landing-icon-text: #075985;
                    --landing-brand-border: #cfdae4;
                    --landing-card-border: #d6e2eb;
                    --landing-card: #fff;
                    --preview-desktop: linear-gradient(125deg, #194ca3, #169fca 70%, #6ce6e7);
                    --preview-nav-text: #fff;
                    --preview-chat: #f8fcff;
                    --preview-question: linear-gradient(125deg, #1555b5, #087ca7);
                    background: var(--landing-bg);
                    color-scheme: light;
                }
                [data-testid="stApp"]:has(.legal-hero[data-theme="Dark"]) {
                    --landing-bg: #101010;
                    --landing-text: #f8f5eb;
                    --landing-muted: #d5cfc2;
                    --landing-accent: #f7cf53;
                    --landing-title-accent: #f7cf53;
                    --landing-accent-hover: #ffe18a;
                    --landing-button-text: #241b05;
                    --landing-icon-bg: #352b13;
                    --landing-icon-text: #f7cf53;
                    --landing-brand-border: #494130;
                    --landing-card-border: #494130;
                    --landing-card: #1c1a16;
                    --preview-desktop: linear-gradient(125deg, #211b0e, #58451f);
                    --preview-nav-text: #fff4d2;
                    --preview-chat: #151411;
                    --preview-question: linear-gradient(125deg, #f7cf53, #ffe18a);
                    color-scheme: dark;
                }
                [data-testid="stApp"]:has(.legal-hero[data-theme="Spring"]) {
                    --landing-bg: #fff5f8;
                    --landing-text: #462133;
                    --landing-muted: #684250;
                    --landing-accent: #9c2e53;
                    --landing-title-accent: #9c2e53;
                    --landing-accent-hover: #78203e;
                    --landing-icon-bg: #ffe6ef;
                    --landing-icon-text: #9c2e53;
                    --landing-brand-border: #eed1df;
                    --landing-card-border: #eed1df;
                    --preview-desktop: linear-gradient(125deg, #efb6ca, #ffe6ef);
                    --preview-nav-text: #462133;
                    --preview-chat: #fffafb;
                    --preview-question: linear-gradient(125deg, #9c2e53, #78203e);
                }
                [data-testid="stApp"]:has(.legal-hero[data-theme="Winter"]) {
                    --landing-bg: __WINTER_BACKGROUND__;
                    --landing-text: #fcfdff;
                    --landing-muted: #e4e9f8;
                    --landing-accent: #d0e2ff;
                    --landing-title-accent: #8fe1df;
                    --landing-accent-hover: #e8eff9;
                    --landing-button-text: #252c50;
                    --landing-icon-bg: #30375f;
                    --landing-icon-text: #d0e2ff;
                    --landing-brand-border: #747eab;
                    --landing-card-border: #747eab;
                    --landing-card: #30375f;
                    --preview-desktop: linear-gradient(125deg, #233b82, #3d6ab1 70%, #549ec1);
                    --preview-nav-text: #fcfdff;
                    --preview-chat: #242d54;
                    --preview-question: linear-gradient(125deg, #d0e2ff, #a5dbe9);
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
                .st-key-landing_hero_row {
                    padding-top: clamp(1.5rem, 5vw, 3.75rem);
                }
                .legal-hero h1 {
                    margin: 0;
                    padding: 0;
                    color: var(--landing-text);
                    font-size: clamp(2rem, 4.5vw, 4rem);
                    line-height: 1.08;
                    letter-spacing: -.035em;
                }
                .legal-hero h1 span {
                    display: block;
                    color: var(--landing-title-accent);
                }
                .legal-hero p {
                    max-width: 45rem;
                    margin: 1.35rem 0 .65rem;
                    color: var(--landing-muted);
                    font-size: clamp(1rem, 2vw, 1.25rem);
                    line-height: 1.6;
                }
                .legal-preview {
                    position: relative;
                    width: min(100%, 36rem);
                    min-height: 13rem;
                    aspect-ratio: 1.55;
                    margin: 0 auto;
                    display: grid;
                    align-items: center;
                    padding: .5rem 11% .75rem 0;
                }
                .legal-preview-screen {
                    position: relative;
                    background: var(--preview-chat);
                    color: var(--landing-text);
                    border: clamp(.25rem, .75vw, .48rem) solid #101827;
                    border-radius: .8rem;
                    box-shadow: 0 12px 25px #11182735;
                    font-size: clamp(.52rem, .9vw, .78rem);
                    overflow: hidden;
                }
                .legal-preview-laptop {
                    display: grid;
                    grid-template-columns: 27% minmax(0, 1fr);
                    min-height: 11rem;
                    aspect-ratio: 1.65;
                    gap: .3rem;
                    padding: .55rem .35rem .35rem;
                    background: var(--preview-desktop);
                }
                .legal-preview-base {
                    height: .45rem;
                    margin-inline: -3%;
                    border-radius: 0 0 70% 70%;
                    background: #8490a4;
                }
                .legal-preview-nav {
                    display: flex;
                    flex-direction: column;
                    gap: .45rem;
                    padding: .45rem .3rem;
                    border-radius: .35rem;
                    background: #ffffff24;
                    color: var(--preview-nav-text);
                }
                .legal-preview-nav > span:not(.legal-preview-brand) {
                    padding: .2rem .3rem;
                    border-radius: .2rem;
                    background: #ffffff20;
                }
                .legal-preview-brand {
                    align-self: center;
                    display: grid;
                    place-items: center;
                    width: 1.8rem;
                    aspect-ratio: 1;
                    margin: auto 0;
                    border-radius: .36rem;
                    background: var(--landing-icon-bg);
                    color: var(--landing-icon-text);
                    font: 800 1.15rem/1 Georgia, serif;
                }
                .legal-preview-chat {
                    display: grid;
                    grid-template-rows: auto minmax(0, 1fr) auto;
                    min-height: 0;
                    gap: .35rem;
                    padding: .4rem;
                    border-radius: .4rem;
                    background: var(--preview-chat);
                }
                .legal-preview-thread {
                    display: flex;
                    flex-direction: column;
                    gap: .35rem;
                    overflow: hidden;
                    padding-right: 22%;
                }
                .legal-preview-question, .legal-preview-answer {
                    margin: 0;
                    padding: .28rem .38rem;
                    border-radius: .32rem;
                    line-height: 1.3;
                }
                .legal-preview-question {
                    align-self: end;
                    max-width: 90%;
                    background: var(--preview-question);
                    color: var(--landing-button-text);
                }
                .legal-preview-answer {
                    max-width: 96%;
                    background: var(--landing-icon-bg);
                }
                .legal-preview-input {
                    padding: .22rem .35rem;
                    border: 1px solid var(--landing-card-border);
                    border-radius: .35rem;
                    color: var(--landing-muted);
                }
                .legal-preview-phone {
                    position: absolute;
                    right: 0;
                    bottom: 0;
                    width: 29%;
                    min-width: 5rem;
                    aspect-ratio: .56;
                    display: grid;
                    padding-top: .55rem;
                    border-radius: 1rem;
                }
                .legal-preview-phone::before {
                    content: "";
                    position: absolute;
                    top: .16rem;
                    left: 50%;
                    translate: -50% 0;
                    width: 37%;
                    height: .22rem;
                    border-radius: 999px;
                    background: #101827;
                }
                .legal-preview-phone .legal-preview-chat { padding: .25rem; }
                .legal-preview-phone .legal-preview-brand { justify-self: center; }
                .legal-preview-phone .legal-preview-thread { padding-right: 0; }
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
                    .st-key-landing_hero_row [data-testid="stHorizontalBlock"] {
                        flex-wrap: wrap;
                    }
                    .st-key-landing_hero_row [data-testid="stColumn"] {
                        flex: 1 1 100%;
                        width: 100%;
                    }
                    .legal-preview { max-width: 28rem; }
                }
            </style>
        """.replace("__WINTER_BACKGROUND__", WINTER_BACKGROUND_COLOR))
        with st.container(key="landing_hero_row"):
            intro, preview = st.columns(2, gap="large", vertical_alignment="center")
            with intro:
                st.html("""
                    <section class="legal-hero" data-theme="__THEME__" aria-labelledby="legal-hero-title">
                        <h1 id="legal-hero-title">Tra cứu pháp lý, <span>giải đáp như ý</span></h1>
                        <p>Hỏi đáp về <strong>pháp luật Việt Nam</strong>, xem điều khoản được trích dẫn
                        và đọc <strong>tóm tắt bản án</strong> có cấu trúc.</p>
                    </section>
                """.replace("__THEME__", theme))
                st.button(
                    "Bắt đầu tra cứu ↓",
                    key="enter_legal_workspace",
                    type="primary",
                    on_click=_open_workspace,
                )
            with preview:
                st.html("""
                    <div class="legal-preview" role="img" aria-label="Minh họa giao diện hỏi đáp trên laptop và điện thoại">
                        <div aria-hidden="true">
                            <div class="legal-preview-screen legal-preview-laptop">
                                <div class="legal-preview-nav">
                                    <strong>Trợ lý pháp lý</strong>
                                    <span>＋ Cuộc trò chuyện mới</span>
                                    <span>Hỏi đáp pháp luật</span>
                                    <span class="legal-preview-brand">V</span>
                                </div>
                                <div class="legal-preview-chat">
                                    <strong>Hỏi đáp pháp luật</strong>
                                    <div class="legal-preview-thread">
                                        <p class="legal-preview-question">Tôi muốn tra cứu quy định về đăng ký kết hôn.</p>
                                        <p class="legal-preview-answer"><strong>Trợ lý pháp lý</strong><br>
                                            Bạn có thể xem điều kiện kết hôn, thủ tục đăng ký và điều khoản được trích dẫn.
                                            Chọn ngày tra cứu nếu cần đối chiếu quy định tại một thời điểm cụ thể.</p>
                                        <p class="legal-preview-question">Cho tôi xem căn cứ pháp lý.</p>
                                    </div>
                                    <div class="legal-preview-input">Nhập câu hỏi pháp lý…</div>
                                </div>
                            </div>
                            <div class="legal-preview-base"></div>
                        </div>
                        <div class="legal-preview-screen legal-preview-phone" aria-hidden="true">
                            <div class="legal-preview-chat">
                                <span class="legal-preview-brand">V</span>
                                <div class="legal-preview-thread">
                                    <p class="legal-preview-question">Tra cứu điều kiện kết hôn</p>
                                    <p class="legal-preview-answer">Xem trả lời và điều khoản được trích dẫn.</p>
                                    <p class="legal-preview-question">Xem căn cứ</p>
                                </div>
                                <div class="legal-preview-input">Nhập câu hỏi…</div>
                            </div>
                        </div>
                    </div>
                """)
        st.html("""
            <section class="legal-features" aria-label="Tính năng của trợ lý">
                <article class="legal-feature">
                    <span class="legal-icon" aria-hidden="true">?</span>
                    <h2>Hỏi đáp pháp luật AI</h2>
                    <p>Đặt câu hỏi theo tình huống của bạn và chọn thời điểm áp dụng pháp luật khi cần.</p>
                </article>
                <article class="legal-feature">
                    <span class="legal-icon" aria-hidden="true">§</span>
                    <h2>Đối chiếu căn cứ pháp lý</h2>
                    <p>Đọc điều khoản được trích dẫn và kiểm tra thông tin hiệu lực của văn bản.</p>
                </article>
                <article class="legal-feature">
                    <span class="legal-icon" aria-hidden="true">≡</span>
                    <h2>Tóm tắt bản án</h2>
                    <p>Nắm các nội dung chính của bản án trong một bản tóm tắt có cấu trúc.</p>
                </article>
            </section>
        """)
