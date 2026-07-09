"""
Kaiser Permanente design system — shared across all HeathCareAgent pages.

Usage in any page:
    from config.kp_theme import inject_kp_css, kp_header
    inject_kp_css(st)
    kp_header(st, "Page Title", subtitle="Caption text", step="Step 3 of 8")
"""

from __future__ import annotations

# ── Design tokens ──────────────────────────────────────────────────────────────
KP_NAVY   = "#003087"   # header / primary CTA
KP_BLUE   = "#006BB6"   # links / secondary actions
KP_TEAL   = "#00A3AD"   # exercise / accent
KP_BG     = "#F4F7FA"   # page background
KP_CARD   = "#FFFFFF"   # card background
KP_BORDER = "#D1DCE5"   # card / input border
KP_TEXT   = "#1A2129"   # body text
KP_MUTED  = "#5C6B7A"   # captions / labels
KP_GREEN  = "#00763D"   # normal / good
KP_AMBER  = "#B45309"   # borderline / caution
KP_RED    = "#CC0000"   # high risk / alert

STATUS_COLOR = {"green": KP_GREEN, "yellow": "#E8750A", "red": KP_RED, "unknown": KP_MUTED}
STATUS_BG    = {"green": "#F0FAF4", "yellow": "#FFFBEB", "red": "#FFF5F5", "unknown": "#F7FAFC"}
STATUS_DOT   = {"green": "🟢", "yellow": "🟡", "red": "🔴", "unknown": "⚪"}

# ── Base CSS ───────────────────────────────────────────────────────────────────
KP_BASE_CSS = """
<style>
/* ════════════════════════════════════════════════════════
   Kaiser Permanente Design System — HeathCareAgent
   ════════════════════════════════════════════════════════ */

/* ── Page background ── */
.stApp,
[data-testid="stAppViewContainer"] { background-color: #F4F7FA !important; }

/* ── Main content area — dark text on light bg ──
   Scoped to stMain so the sidebar is NOT affected. */
section[data-testid="stMain"],
section[data-testid="stMain"] .block-container { color: #1A2129; }
section[data-testid="stMain"] [data-testid="stMarkdownContainer"] p,
section[data-testid="stMain"] [data-testid="stMarkdownContainer"] li,
section[data-testid="stMain"] [data-testid="stMarkdownContainer"] span,
section[data-testid="stMain"] .stMarkdown p,
section[data-testid="stMain"] [data-testid="stCaption"] p,
section[data-testid="stMain"] label[data-testid="stWidgetLabel"] { color: #1A2129 !important; }

/* ── Sidebar — always white text on KP navy ── */
section[data-testid="stSidebar"] { background-color: #003087 !important; }
section[data-testid="stSidebar"],
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] span,
section[data-testid="stSidebar"] a,
section[data-testid="stSidebar"] button,
section[data-testid="stSidebar"] label,
section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
section[data-testid="stSidebar"] [data-testid="stCaption"] p,
section[data-testid="stSidebar"] [data-testid="stWidgetLabel"] { color: rgba(255,255,255,0.9) !important; }

/* ── Page header band ── */
.kp-header {
    background: linear-gradient(135deg, #003087 0%, #005EB8 100%);
    border-radius: 10px;
    padding: 20px 26px 18px 26px;
    margin-bottom: 22px;
    color: #fff;
}
.kp-header-step {
    font-size: 10px; font-weight: 700; letter-spacing: 1.4px;
    text-transform: uppercase; color: rgba(255,255,255,0.6);
    margin-bottom: 5px;
}
.kp-header-title {
    font-size: 22px; font-weight: 800; color: #fff;
    margin: 0 0 3px 0; line-height: 1.2;
}
.kp-header-sub {
    font-size: 13px; color: rgba(255,255,255,0.75); margin: 0;
}

/* ── White card ── */
.kp-card {
    background: #FFFFFF;
    border: 1px solid #D1DCE5;
    border-radius: 8px;
    padding: 20px 22px 18px 22px;
    margin-bottom: 14px;
    box-shadow: 0 1px 4px rgba(0,48,135,0.07);
}
.kp-card-title {
    font-size: 12px; font-weight: 700; letter-spacing: 0.8px;
    text-transform: uppercase; color: #003087;
    display: flex; align-items: center; gap: 7px;
    margin-bottom: 12px; padding-bottom: 10px;
    border-bottom: 1px solid #EDF2F7;
}

/* ── Status badges ── */
.kp-badge {
    display: inline-flex; align-items: center; gap: 5px;
    font-size: 10px; font-weight: 700; letter-spacing: 1.2px;
    text-transform: uppercase; border-radius: 4px;
    padding: 3px 10px; color: #fff;
}
.kp-badge-red    { background: #CC0000; }
.kp-badge-yellow { background: #E8750A; }
.kp-badge-green  { background: #00763D; }
.kp-badge-grey   { background: #5C6B7A; }

/* ── Status metric card ── */
.kp-metric-card {
    border-radius: 8px; padding: 16px 18px; margin-bottom: 10px;
    border: 1px solid;
}
.kp-metric-card.red    { background:#FFF5F5; border-color:#CC0000; }
.kp-metric-card.yellow { background:#FFFBEB; border-color:#E8750A; }
.kp-metric-card.green  { background:#F0FAF4; border-color:#00763D; }
.kp-metric-card.unknown{ background:#F7FAFC; border-color:#CBD5E0; }
.kp-metric-val  { font-size:30px; font-weight:900; line-height:1; }
.kp-metric-name { font-size:14px; font-weight:700; margin:4px 0 2px 0; }
.kp-metric-guide{ font-size:11px; color:#5C6B7A; }

/* ── Data rows ── */
.kp-row {
    display:flex; justify-content:space-between; align-items:baseline;
    padding:8px 0; border-bottom:1px solid #EDF2F7; font-size:13.5px;
}
.kp-row:last-child { border-bottom:none; }
.kp-row-label { color:#5C6B7A; }
.kp-row-value { font-weight:600; color:#1A2129; }

/* ── Progress bar ── */
.kp-bar-bg  { background:#E2E8F0; border-radius:4px; height:8px; overflow:hidden; margin:4px 0; }
.kp-bar-fill{ height:8px; border-radius:4px; }

/* ── Alert strips ── */
.kp-alert { border-radius:0 6px 6px 0; padding:10px 14px; font-size:13px; color:#1A2129; margin:8px 0; border-left:4px solid; }
.kp-alert.info    { background:#EBF5FB; border-color:#006BB6; }
.kp-alert.warn    { background:#FFFBEB; border-color:#E8750A; }
.kp-alert.danger  { background:#FFF5F5; border-color:#CC0000; }
.kp-alert.success { background:#F0FAF4; border-color:#00763D; }

/* ── Eyebrow label ── */
.kp-eyebrow {
    font-size:10px; font-weight:700; letter-spacing:1.4px;
    text-transform:uppercase; color:#5C6B7A; margin-bottom:6px;
}

/* ── Body text ── */
.kp-body { font-size:14.5px; line-height:1.75; color:#1A2129; margin:0; }

/* ── Numbered steps ── */
.kp-step { display:flex; align-items:flex-start; gap:12px; padding:10px 0; border-bottom:1px solid #EDF2F7; }
.kp-step:last-child { border-bottom:none; padding-bottom:0; }
.kp-step-num {
    background:#003087; color:#fff; font-size:11px; font-weight:800;
    border-radius:50%; min-width:26px; height:26px;
    display:flex; align-items:center; justify-content:center; flex-shrink:0; margin-top:1px;
}
.kp-step-text { font-size:14px; line-height:1.6; color:#1A2129; padding-top:3px; }

/* ── Exercise card (teal accent) ── */
.kp-ex-card {
    background:#FFFFFF; border:1px solid #D1DCE5;
    border-top:4px solid #00A3AD; border-radius:8px;
    margin-bottom:14px; box-shadow:0 1px 4px rgba(0,48,135,0.07); overflow:hidden;
}
.kp-ex-header {
    background: linear-gradient(90deg,#00A3AD 0%,#007A84 100%);
    padding:13px 22px; display:flex; align-items:center; gap:8px;
}
.kp-ex-header-title { font-size:13px; font-weight:800; letter-spacing:0.8px; text-transform:uppercase; color:#fff; }
.kp-ex-header-sub   { font-size:11px; color:rgba(255,255,255,0.8); margin-top:1px; }
.kp-ex-body { padding:16px 22px 14px 22px; }
.kp-rx {
    background:#F7FCFC; border:1px solid #B2E0E3;
    border-radius:7px; padding:14px 16px; margin-bottom:10px;
}
.kp-rx:last-child { margin-bottom:0; }
.kp-rx-title { font-size:14px; font-weight:700; color:#007A84; margin-bottom:8px; display:flex; align-items:center; gap:6px; }
.kp-rx-grid  { display:grid; grid-template-columns:100px 1fr; gap:4px 12px; font-size:13px; }
.kp-rx-label { color:#5C6B7A; font-weight:600; font-size:11px; text-transform:uppercase; letter-spacing:0.5px; padding-top:1px; }
.kp-rx-value { color:#1A2129; }
.kp-rx-tip   {
    margin-top:8px; padding-top:8px; border-top:1px solid #D1E8EA;
    font-size:12px; color:#4A5568; line-height:1.55;
}
.kp-ex-note {
    background:#EDF8F9; border-left:3px solid #00A3AD;
    border-radius:0 5px 5px 0; padding:9px 14px; margin-top:10px;
    font-size:12px; color:#004D5A; line-height:1.5;
}

/* ── Doctor CTA ── */
.kp-doctor {
    background:#FFF5F5; border:1.5px solid #CC0000;
    border-radius:8px; padding:18px 22px 16px 22px; margin-bottom:14px;
}
.kp-doctor-title { font-size:15px; font-weight:800; color:#CC0000; margin-bottom:5px; }
.kp-doctor-sub   { font-size:13px; color:#4A5568; line-height:1.6; margin-bottom:14px; }

/* ── Disclaimer ── */
.kp-disclaimer {
    background:#F7FAFC; border:1px solid #CBD5E0; border-radius:7px;
    padding:12px 16px; margin-top:20px;
    font-size:11.5px; color:#5C6B7A; line-height:1.65;
}

/* ── Document / upload cards ── */
.kp-doc-card {
    background:#FFFFFF; border:1px solid #D1DCE5; border-radius:8px;
    padding:14px 16px; margin-bottom:10px;
    box-shadow:0 1px 3px rgba(0,48,135,0.05);
    display:flex; align-items:flex-start; gap:14px;
}
.kp-doc-icon  { font-size:20px; flex-shrink:0; margin-top:2px; }
.kp-doc-name  { font-size:13.5px; font-weight:700; color:#1A2129; margin-bottom:2px; }
.kp-doc-meta  { font-size:11.5px; color:#5C6B7A; }
.kp-doc-badge {
    display:inline-block; font-size:10px; font-weight:700;
    letter-spacing:0.8px; text-transform:uppercase;
    border-radius:3px; padding:2px 8px; color:#fff;
    margin-left:6px;
}

/* ── Wearable KPI card ── */
.kp-kpi {
    background:#FFFFFF; border:1px solid #D1DCE5; border-radius:8px;
    padding:16px 18px; text-align:center;
    box-shadow:0 1px 4px rgba(0,48,135,0.07);
}
.kp-kpi-icon  { font-size:22px; margin-bottom:4px; }
.kp-kpi-val   { font-size:26px; font-weight:900; line-height:1; margin:2px 0; }
.kp-kpi-label { font-size:11px; font-weight:600; letter-spacing:0.5px; text-transform:uppercase; color:#5C6B7A; }
.kp-kpi-sub   { font-size:11px; color:#5C6B7A; margin-top:2px; }

/* ── Verification check row ── */
.kp-check { display:flex; align-items:flex-start; gap:10px; padding:9px 0; border-bottom:1px solid #EDF2F7; font-size:13px; }
.kp-check:last-child { border-bottom:none; }
.kp-check-icon { font-size:15px; flex-shrink:0; margin-top:1px; }
.kp-check-label{ font-weight:600; color:#1A2129; }
.kp-check-sub  { font-size:11.5px; color:#5C6B7A; margin-top:1px; }

/* ── Chat bubbles ── */
.kp-chat-user {
    background:#EBF5FB; border:1px solid #BEE3F8; border-radius:8px 8px 2px 8px;
    padding:12px 16px; margin-bottom:10px; font-size:14px; color:#1A2129; max-width:85%; margin-left:auto;
}
.kp-chat-ai {
    background:#FFFFFF; border:1px solid #D1DCE5; border-radius:8px 8px 8px 2px;
    padding:12px 16px; margin-bottom:10px; font-size:14px; color:#1A2129; max-width:85%;
}
.kp-chat-sources {
    background:#F4F7FA; border:1px solid #D1DCE5; border-radius:6px;
    padding:10px 14px; margin-top:6px; font-size:12px; color:#5C6B7A;
}

/* ── Streamlit native button overrides ── */
.stButton > button {
    border-radius: 6px !important;
    font-weight: 600 !important;
    font-size: 13.5px !important;
}
/* Secondary (default) — white bg, navy text, always visible */
button[data-testid="baseButton-secondary"],
.stButton > button:not([kind="primary"]) {
    background-color: #FFFFFF !important;
    color: #003087 !important;
    border: 1.5px solid #D1DCE5 !important;
}
button[data-testid="baseButton-secondary"]:hover,
.stButton > button:not([kind="primary"]):hover {
    background-color: #EBF5FB !important;
    border-color: #006BB6 !important;
    color: #003087 !important;
}
/* Primary — navy bg, white text */
button[data-testid="baseButton-primary"],
.stButton > button[kind="primary"],
.stButton > button[data-testid="baseButton-primary"] {
    background-color: #003087 !important;
    border-color: #003087 !important;
    color: #ffffff !important;
}
button[data-testid="baseButton-primary"]:hover,
.stButton > button[kind="primary"]:hover {
    background-color: #002060 !important;
    border-color: #002060 !important;
    color: #ffffff !important;
}
div[data-testid="stForm"] {
    border: 1px solid #D1DCE5 !important;
    border-radius: 8px !important;
    padding: 20px !important;
    background: #FFFFFF !important;
}
.stTabs [data-baseweb="tab-list"] {
    border-bottom: 2px solid #D1DCE5 !important;
    background: transparent !important;
}
.stTabs [data-baseweb="tab"] {
    color: #5C6B7A !important;
    font-weight: 600 !important;
}
.stTabs [aria-selected="true"] {
    color: #003087 !important;
    border-bottom: 2px solid #003087 !important;
}
.stSidebar { background: #002060 !important; }

/* ── Dark mode ── */
@media (prefers-color-scheme: dark) {
    .stApp, [data-testid="stAppViewContainer"] { background-color: #0D1B2A !important; }
    section[data-testid="stMain"], section[data-testid="stMain"] .block-container { color: #E2E8F0; }
    section[data-testid="stMain"] [data-testid="stMarkdownContainer"] p,
    section[data-testid="stMain"] [data-testid="stMarkdownContainer"] li,
    section[data-testid="stMain"] [data-testid="stMarkdownContainer"] span,
    section[data-testid="stMain"] .stMarkdown p,
    section[data-testid="stMain"] [data-testid="stCaption"] p,
    section[data-testid="stMain"] label[data-testid="stWidgetLabel"] { color: #E2E8F0 !important; }
    .kp-card, .kp-doc-card, .kp-kpi { background:#1A2535; border-color:#2D3748; }
    .kp-card-title { color:#63B3ED; border-bottom-color:#2D3748; }
    .kp-row { border-bottom-color:#2D3748; }
    .kp-row-label, .kp-kpi-label, .kp-kpi-sub { color:#90CDF4; }
    .kp-row-value, .kp-metric-name, .kp-kpi-val { color:#E2E8F0; }
    .kp-body, .kp-step-text { color:#E2E8F0; }
    .kp-step { border-bottom-color:#2D3748; }
    .kp-rx { background:#162028; border-color:#2C5F64; }
    .kp-rx-title { color:#4FD1C5; }
    .kp-rx-label { color:#90CDF4; }
    .kp-rx-value { color:#E2E8F0; }
    .kp-rx-tip { color:#A0AEC0; border-top-color:#2C5F64; }
    .kp-ex-note { background:#162028; color:#81E6D9; }
    .kp-doctor { background:#2D1B1B; border-color:#FC8181; }
    .kp-doctor-sub { color:#CBD5E0; }
    .kp-disclaimer { background:#1A2535; border-color:#2D3748; color:#A0AEC0; }
    .kp-check { border-bottom-color:#2D3748; }
    .kp-check-label { color:#E2E8F0; }
    .kp-check-sub { color:#90CDF4; }
}
:root[data-theme="dark"] .stApp,
:root[data-theme="dark"] [data-testid="stAppViewContainer"] { background-color: #0D1B2A !important; }
:root[data-theme="dark"] section[data-testid="stMain"] { color: #E2E8F0; }
:root[data-theme="dark"] section[data-testid="stMain"] [data-testid="stMarkdownContainer"] p,
:root[data-theme="dark"] section[data-testid="stMain"] label[data-testid="stWidgetLabel"] { color: #E2E8F0 !important; }
:root[data-theme="dark"] .kp-card,
:root[data-theme="dark"] .kp-doc-card,
:root[data-theme="dark"] .kp-kpi { background:#1A2535 !important; border-color:#2D3748 !important; }
:root[data-theme="dark"] .kp-body,
:root[data-theme="dark"] .kp-step-text,
:root[data-theme="dark"] .kp-row-value { color:#E2E8F0 !important; }

:root[data-theme="light"] .stApp,
:root[data-theme="light"] [data-testid="stAppViewContainer"] { background-color: #F4F7FA !important; }
:root[data-theme="light"] section[data-testid="stMain"] { color: #1A2129; }
:root[data-theme="light"] section[data-testid="stMain"] [data-testid="stMarkdownContainer"] p,
:root[data-theme="light"] section[data-testid="stMain"] label[data-testid="stWidgetLabel"] { color: #1A2129 !important; }
</style>
"""


def inject_kp_css(st_module) -> None:
    """Inject the full Kaiser design system CSS into the current page."""
    st_module.markdown(KP_BASE_CSS, unsafe_allow_html=True)


def kp_header(st_module, title: str, subtitle: str = "", step: str = "") -> None:
    """Render a Kaiser-style navy gradient page header."""
    # Compact single-line HTML — avoids blank lines that end CommonMark HTML blocks.
    step_html = f'<div class="kp-header-step">{step}</div>' if step else ""
    sub_html  = f'<div class="kp-header-sub">{subtitle}</div>' if subtitle else ""
    st_module.markdown(
        f'<div class="kp-header">{step_html}'
        f'<div class="kp-header-title">{title}</div>'
        f'{sub_html}</div>',
        unsafe_allow_html=True,
    )


def kp_card(st_module, title: str, icon: str, body_html: str) -> None:
    """Render a Kaiser white card with title bar."""
    st_module.markdown(
        f'<div class="kp-card">'
        f'<div class="kp-card-title"><span>{icon}</span> {title}</div>'
        f'{body_html}</div>',
        unsafe_allow_html=True,
    )
