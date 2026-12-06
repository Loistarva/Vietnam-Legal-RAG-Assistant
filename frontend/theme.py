"""Theme selection and seasonal styling for the Streamlit frontend."""

from base64 import b64encode
from pathlib import Path

import streamlit as st

from frontend.config import APP_NAME

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
ASSISTANT_LOGO = ASSETS_DIR / "legal-assistant-logo.png"
ASSISTANT_THEME_LOGOS = {
    "Spring": ASSETS_DIR / "legal-assistant-logo-rose.png",
    "Dark": ASSETS_DIR / "legal-assistant-logo-gold.png",
}
SPRING_HEADER_ART = ASSETS_DIR / "spring-panorama.png"
WINTER_HEADER_ART = ASSETS_DIR / "winter-panorama.png"
WINTER_BACKGROUND_ART = ASSETS_DIR / "glacier-background.png"
WINTER_BACKGROUND_COLOR = "#373F6B"
THEME_LABELS = {
    "Light": "Azure Daylight",
    "Spring": "Rose Porcelain",
    "Winter": "Glacier Indigo",
    "Dark": "Midnight Gold",
}
SEASON_BUTTON_COLORS = {
    "Spring": "#B83D60",
    "Winter": WINTER_BACKGROUND_COLOR,
}


def render_theme_picker(*, landing: bool = False) -> str:
    st.html("""
        <style>
            @media screen {
                [data-testid="stPopoverBody"]:has(.st-key-season_theme) {
                    min-width: 0;
                    padding: 0.5rem;
                }
                .st-key-theme_picker {
                    position: fixed;
                    top: 2.75rem;
                    right: 1.25rem;
                    z-index: 11;
                    width: max-content;
                }
                .st-key-theme_picker [data-testid="stPopoverButton"] {
                    min-height: 2rem;
                    padding: 0 .4rem;
                    border-radius: 999px;
                }
            }
        </style>
    """)
    with st.container(
        horizontal=True,
        horizontal_alignment="distribute" if landing else "right",
        vertical_alignment="center",
        gap="xsmall",
        key="landing_header" if landing else "theme_picker",
    ):
        if landing:
            with st.container(
                horizontal=True,
                vertical_alignment="center",
                width="content",
                gap="xsmall",
                key="landing_brand",
            ):
                active_theme = st.session_state.get("season_theme", "Light")
                st.image(ASSISTANT_THEME_LOGOS.get(active_theme, ASSISTANT_LOGO), width=44)
                st.markdown(f"**{APP_NAME}**", width="content")
        else:
            st.markdown("Theme")
        with st.popover(
            "Theme" if landing else "",
            icon=":material/palette:" if landing else ":material/edit:",
            type="tertiary",
            help="Đổi chủ đề",
        ):
            theme = st.selectbox(
                "Theme",
                tuple(THEME_LABELS),
                format_func=THEME_LABELS.__getitem__,
                key="season_theme",
                label_visibility="collapsed",
                width=180,
            )
    return theme


def apply_theme(theme: str) -> None:
    if theme == "Spring":
        header_image = b64encode(SPRING_HEADER_ART.read_bytes()).decode("ascii")
        st.html(f"""
            <style>
                @media screen {{
                    [data-testid="stApp"] {{
                        --legalrag-header-height: clamp(120px, 8vw, 140px);
                        --legalrag-panel-bg: #FFFAFC;
                        --legalrag-panel-border: #F0DCE4;
                    }}
                    [data-testid="stHeader"]::before {{
                        content: "";
                        position: absolute;
                        inset: 0;
                        pointer-events: none;
                        background: url("data:image/png;base64,{header_image}") center / cover no-repeat;
                    }}
                }}
                [data-testid="stHeader"],
                [data-testid="stSidebar"] {{
                    background-color: #FFF5F8;
                }}
                [data-testid="stHeader"] > [data-testid="stToolbar"] {{
                    z-index: 1;
                }}
                [data-testid="stSidebarContent"] {{
                    scrollbar-color: #D38CA3 #FFF5F8;
                }}
                [data-testid="stSidebar"] .st-key-return_to_legal_landing button {{
                    color: #9C2E53;
                }}
                [data-testid="stSidebar"] .st-key-return_to_legal_landing button:is(:hover, :active) {{
                    color: #9C2E53;
                    background-color: #FFE6EF;
                }}
            </style>
        """)
    elif theme == "Winter":
        header_image = b64encode(WINTER_HEADER_ART.read_bytes()).decode("ascii")
        background_image = b64encode(WINTER_BACKGROUND_ART.read_bytes()).decode("ascii")
        st.html(f"""
            <style>
                [data-testid="stApp"] [data-testid="stMain"] {{
                    background-color: {WINTER_BACKGROUND_COLOR};
                    background-image: url("data:image/png;base64,{background_image}");
                    background-position: center bottom;
                    background-size: cover;
                    background-repeat: no-repeat;
                }}
                [data-testid="stApp"] {{
                    --legalrag-panel-bg: #FCFDFF;
                    --legalrag-panel-border: #C5C5FC;
                    --legalrag-composer-bg: transparent;
                    --season-button-bg: #E8EFF9;
                    --season-button-text: #252C50;
                }}
                [data-testid="stSidebar"] {{
                    --season-control-bg: var(--season-button-bg);
                    --season-control-mark: var(--season-button-text);
                }}
                [data-testid="stSidebar"] [data-testid="stRadioOption"]:not([data-selected], [data-disabled]) > div > div:first-child,
                [data-testid="stSidebar"] [data-testid="stCheckbox"] label:not([data-selected], [data-disabled]) > div:first-of-type {{
                    background-color: var(--season-control-mark);
                    border-color: var(--season-control-bg);
                }}
                .st-key-qa_intro h1 {{
                    color: #FCFDFF;
                }}
                .st-key-qa_content [data-testid="stChatMessage"]:has(
                    [data-testid="stChatMessageAvatarUser"]
                ) {{
                    background-color: #424F7C;
                    color: #FCFDFF;
                }}
                .st-key-qa_content [data-testid="stChatMessage"]:has(
                    [data-testid="stChatMessageAvatarUser"]
                ) :is([data-testid="stText"], [data-testid="stText"] *) {{
                    color: #FCFDFF;
                }}
                .st-key-qa_composer [data-testid="stChatInput"] {{
                    background-color: transparent;
                }}
                .st-key-qa_composer [data-testid="stCaptionContainer"] p {{
                    display: inline-block;
                    padding: .15rem .45rem;
                    border-radius: .4rem;
                    background-color: {WINTER_BACKGROUND_COLOR};
                    color: #FCFDFF;
                }}
                .st-key-qa_content [data-testid="stChatMessage"]:has(
                    [data-testid="stChatMessageAvatarImage"]
                ) :is(
                    [data-testid="stMarkdownContainer"], [data-testid="stMarkdownContainer"] :is(strong, em),
                    [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] :is(p, li, em),
                    .qa-response-meta
                ):not([data-testid="stExpander"] *, [data-testid="stAlert"] *, button *) {{
                    color: #FCFDFF;
                    text-shadow: 0 1px 3px #151B36;
                }}
                .st-key-qa_content [class*="st-key-citation_"] button:not(:disabled) {{
                    border-color: #8193C1;
                    background-color: #424F7C;
                    color: #FCFDFF;
                }}
                .st-key-qa_content [class*="st-key-citation_"] button:not(:disabled):hover {{
                    background-color: #52638E;
                }}
                .st-key-qa_content [data-testid="stChatMessage"] [data-testid="stExpander"] {{
                    background-color: var(--legalrag-panel-bg);
                    border-radius: .75rem;
                }}
                .st-key-qa_content [data-testid="stExpander"] [data-testid="stCaptionContainer"] p {{
                    color: #4C5570;
                }}
                [data-testid="stHeader"],
                [data-testid="stSidebar"] {{
                    background-color: {WINTER_BACKGROUND_COLOR};
                    color: #FCFDFF;
                }}
                [data-testid="stSidebar"] [data-testid="stHeading"],
                [data-testid="stSidebar"] [data-testid="stWidgetLabel"],
                [data-testid="stSidebar"] :is([data-testid="stRadio"], [data-testid="stCheckbox"]) label,
                [data-testid="stSidebar"] [data-testid="stCaptionContainer"],
                [data-testid="stSidebar"] [data-testid="stMarkdownContainer"]:not([data-testid="stAlert"] *):not(button *),
                [data-testid="stHeader"] button,
                [data-testid="stSidebarCollapseButton"] button,
                .st-key-theme_picker [data-testid="stPopover"] button,
                .st-key-theme_picker [data-testid="stMarkdownContainer"] {{
                    color: #FCFDFF;
                }}
                [data-testid="stHeader"] {{
                    box-shadow: inset 0 -2px #F7C948;
                }}
                [data-testid="stSidebarContent"] {{
                    scrollbar-color: #869FB2 {WINTER_BACKGROUND_COLOR};
                }}
                [data-testid="stSidebar"] .st-key-return_to_legal_landing button {{
                    color: #D0E2FF;
                }}
                [data-testid="stSidebar"] .st-key-return_to_legal_landing button:is(:hover, :active) {{
                    color: #E8EFF9;
                    background-color: #30375F;
                }}
                @media screen {{
                    [data-testid="stHeader"]::before {{
                        content: "";
                        position: absolute;
                        inset: 0 8rem 2px 2.75rem;
                        pointer-events: none;
                        background: url("data:image/png;base64,{header_image}") center bottom / auto 100% no-repeat;
                    }}
                    [data-testid="stHeader"] > [data-testid="stToolbar"] {{
                        z-index: 1;
                    }}
                }}
            </style>
        """)
    previous_theme = st.session_state.get("last_selected_theme")
    st.session_state["last_selected_theme"] = theme
    base_theme = "Dark" if theme == "Dark" else "Light"
    if theme != previous_theme or (
        theme in SEASON_BUTTON_COLORS and st.context.theme.type == "dark"
    ):
        # Use Streamlit's native palette so overlays and all widgets switch together.
        st.html(
            f"""
            <script>
                (async () => {{
                    const menu = document.querySelector('[data-testid="stMainMenuButton"]');
                    if (!menu) return;
                    const opened = menu.getAttribute('aria-expanded') !== 'true';
                    if (opened) menu.click();
                    for (let frame = 0; frame < 30; frame++) {{
                        await new Promise(requestAnimationFrame);
                        const item = document.querySelector('[data-testid="stMainMenuItem-theme-{base_theme}"]');
                        if (!item) continue;
                        if (item.getAttribute('aria-checked') !== 'true') item.click();
                        break;
                    }}
                    if (opened && menu.getAttribute('aria-expanded') === 'true') menu.click();
                }})();
            </script>
            """,
            unsafe_allow_javascript=True,
        )
    button_color = SEASON_BUTTON_COLORS.get(theme)
    button_text = "#FFFFFF"
    if button_color is None:
        button_color, button_text, body_text, muted_text = (
            ("#F7CF53", "#241B05", "#F7E8B5", "#D8C58B") if theme == "Dark"
            else ("#08658B", "#FFFFFF", "#163C58", "#405E75")
        )
        st.html(f"""
            <style>
                :is(.st-key-qa_content, [data-testid="stSidebar"]) :is(
                    [data-testid="stMarkdownContainer"], [data-testid="stText"],
                    [data-testid="stWidgetLabel"], [data-testid="stRadioOption"],
                    textarea, [role="spinbutton"]
                ):not([data-testid="stAlert"] *, button *, [data-testid="stLinkButton"] *) {{
                    color: {body_text};
                }}
                :is(.st-key-qa_content, [data-testid="stSidebar"]) [data-testid="stCaptionContainer"],
                .st-key-qa_content textarea::placeholder {{
                    color: {muted_text};
                }}
                :is(.st-key-qa_content, [data-testid="stSidebar"]) :is(
                    h1, h2, h3, summary, [data-testid="stMarkdownContainer"] a
                ):not([data-testid="stAlert"] *) {{
                    color: {button_color};
                }}
                .st-key-qa_content summary [data-testid="stMarkdownContainer"] {{
                    color: inherit;
                }}
                .st-key-qa_content summary:hover {{
                    background-color: color-mix(in srgb, {button_color} 12%, transparent);
                }}
                [data-testid="stSidebar"] .st-key-return_to_legal_landing button {{
                    color: {button_color};
                }}
                [data-testid="stSidebar"] .st-key-return_to_legal_landing button:is(:hover, :active) {{
                    color: {button_color};
                    background-color: color-mix(in srgb, {button_color} 12%, transparent);
                }}
            </style>
        """)
    st.html(f"""
        <style>
            [data-testid="stApp"],
            [data-testid="stDateInputCalendar"] {{
                --season-accent: {button_color};
                --season-accent-ink: {button_text};
                --season-text-color: color-mix(in srgb, var(--season-accent) 50%, var(--text-color, currentColor));
            }}
            [data-testid="stTabs"] [role="tab"]:is([aria-selected="true"], [data-hovered], [data-focus-visible]) {{
                color: var(--season-text-color);
            }}
            [data-testid="stTabs"] [role="tab"][data-focus-visible] {{
                box-shadow: inset 0 0 0 2px var(--season-text-color);
            }}
            [data-testid="stTabs"] [role="tab"][aria-selected="true"] .react-aria-SelectionIndicator {{
                background-color: var(--season-text-color);
            }}
            [data-testid="stRadioOption"][data-selected]:not([data-disabled]) > div > div:first-child,
            [data-testid="stCheckbox"] label[data-selected]:not([data-disabled]) > div:has(> svg) {{
                background-color: var(--season-control-bg, var(--season-accent));
                border-color: var(--season-control-bg, var(--season-accent));
            }}
            [data-testid="stRadioOption"][data-selected]:not([data-disabled]) > div > div:first-child > div {{
                background-color: var(--season-control-mark, var(--season-accent-ink));
            }}
            [data-testid="stCheckbox"] label[data-selected]:not([data-disabled]) > div > svg {{
                color: var(--season-control-mark, var(--season-accent-ink));
            }}
            [data-testid="stCheckbox"] label[data-focus-visible]:not([data-disabled]) > div:has(> svg) {{
                box-shadow: 0 0 0 2px var(--season-control-bg, var(--season-text-color));
            }}
            [data-testid="stChatInput"] > div:focus-within,
            [data-testid="stDateInputField"]:not([data-has-error]):focus-within,
            [data-testid="stDateInputField"]:not([data-has-error]):has(button[aria-expanded="true"]) {{
                border-color: var(--season-text-color);
            }}
            [data-testid="stDateInputField"] [role="spinbutton"][data-focused],
            [data-testid="stDateInputCalendar"] td > [data-selected]:not([data-disabled]) {{
                background-color: var(--season-accent);
                color: var(--season-accent-ink);
            }}
            [data-testid="stDateInputCalendar"] td > [data-focus-visible]:not([data-disabled]) {{
                outline-color: var(--season-text-color);
            }}
            :is(
                [data-testid="stButton"] button:not(
                    .st-key-return_to_legal_landing button,
                    .st-key-conversation_history button,
                    [class*="st-key-citation_"] button
                ),
                [data-testid="stLinkButton"] a,
                .st-key-theme_picker [data-testid="stPopover"] button,
                [data-testid="stDateInputField"] button,
                [data-testid="stDateInputCalendar"] button:not(td button),
                button[data-testid="stChatInputSubmitButton"]
            ):not(:disabled):not([aria-disabled="true"]) {{
                background-color: var(--season-button-bg, var(--season-accent));
                border-color: var(--season-button-bg, var(--season-accent));
                color: var(--season-button-text, var(--season-accent-ink));
            }}
            :is(
                [data-testid="stButton"] button:not(
                    .st-key-return_to_legal_landing button,
                    .st-key-conversation_history button,
                    [class*="st-key-citation_"] button
                ),
                [data-testid="stLinkButton"] a,
                .st-key-theme_picker [data-testid="stPopover"] button,
                [data-testid="stDateInputField"] button,
                [data-testid="stDateInputCalendar"] button:not(td button),
                button[data-testid="stChatInputSubmitButton"]
            ):not(:disabled):not([aria-disabled="true"]):hover {{
                filter: brightness(0.85);
            }}
        </style>
    """)
