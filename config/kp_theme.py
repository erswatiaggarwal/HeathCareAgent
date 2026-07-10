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

/* ── Form inputs — explicit light styling so text is always visible ── */

/* Text input, number input, date input */
[data-testid="stTextInput"] input,
[data-testid="stNumberInput"] input,
[data-testid="stDateInput"] input,
[data-testid="stTimeInput"] input {
    background-color: #FFFFFF !important;
    color: #1A2129 !important;
    border: 1.5px solid #D1DCE5 !important;
    border-radius: 6px !important;
    caret-color: #00A3AD !important;
}
[data-testid="stTextInput"] input:focus,
[data-testid="stNumberInput"] input:focus,
[data-testid="stDateInput"] input:focus {
    border-color: #00A3AD !important;
    box-shadow: 0 0 0 2px rgba(0,163,173,0.18) !important;
    outline: none !important;
}
[data-testid="stTextInput"] input::placeholder,
[data-testid="stNumberInput"] input::placeholder {
    color: #9AABB8 !important;
}

/* Text area */
[data-testid="stTextArea"] textarea {
    background-color: #FFFFFF !important;
    color: #1A2129 !important;
    border: 1.5px solid #D1DCE5 !important;
    border-radius: 6px !important;
    caret-color: #00A3AD !important;
}
[data-testid="stTextArea"] textarea:focus {
    border-color: #00A3AD !important;
    box-shadow: 0 0 0 2px rgba(0,163,173,0.18) !important;
    outline: none !important;
}
[data-testid="stTextArea"] textarea::placeholder { color: #9AABB8 !important; }

/* Selectbox */
[data-testid="stSelectbox"] > div > div {
    background-color: #FFFFFF !important;
    color: #1A2129 !important;
    border: 1.5px solid #D1DCE5 !important;
    border-radius: 6px !important;
}
[data-testid="stSelectbox"] > div > div:focus-within {
    border-color: #00A3AD !important;
    box-shadow: 0 0 0 2px rgba(0,163,173,0.18) !important;
}
[data-testid="stSelectbox"] span { color: #1A2129 !important; }
/* Dropdown list */
[data-baseweb="popover"] ul,
[data-baseweb="menu"] { background-color: #FFFFFF !important; }
[data-baseweb="menu"] li { color: #1A2129 !important; }
[data-baseweb="menu"] li:hover { background-color: #EBF5FB !important; }
[data-baseweb="option"] { color: #1A2129 !important; background: #FFFFFF !important; }
[aria-selected="true"][data-baseweb="option"] { background: #EBF5FB !important; }

/* Multiselect */
[data-testid="stMultiSelect"] > div > div {
    background-color: #FFFFFF !important;
    border: 1.5px solid #D1DCE5 !important;
    border-radius: 6px !important;
    color: #1A2129 !important;
}
[data-testid="stMultiSelect"] span { color: #1A2129 !important; }
/* Selected tag pills */
[data-baseweb="tag"] {
    background-color: #E0F5F6 !important;
    color: #007F87 !important;
}
[data-baseweb="tag"] span { color: #007F87 !important; }

/* Checkbox */
[data-testid="stCheckbox"] label { color: #1A2129 !important; }
[data-testid="stCheckbox"] input[type="checkbox"] { accent-color: #00A3AD; }
/* Streamlit custom checkbox */
[data-testid="stCheckbox"] [data-baseweb="checkbox"] > div:first-child {
    background-color: #FFFFFF !important;
    border: 2px solid #D1DCE5 !important;
    border-radius: 4px !important;
}
[data-testid="stCheckbox"] input:checked + div [data-baseweb="checkbox"] > div:first-child,
[data-testid="stCheckbox"] [data-baseweb="checkbox"][data-checked="true"] > div:first-child {
    background-color: #00A3AD !important;
    border-color: #00A3AD !important;
}

/* Radio buttons */
[data-testid="stRadio"] label { color: #1A2129 !important; }
[data-testid="stRadio"] [data-baseweb="radio"] > div:first-child {
    background-color: #FFFFFF !important;
    border: 2px solid #D1DCE5 !important;
}
[data-testid="stRadio"] [data-baseweb="radio"][data-checked="true"] > div:first-child {
    background-color: #00A3AD !important;
    border-color: #00A3AD !important;
}

/* Slider */
[data-testid="stSlider"] [data-baseweb="slider"] [data-testid="stThumbValue"] { color: #1A2129 !important; }

/* Widget labels (above every input) */
[data-testid="stWidgetLabel"],
[data-testid="stWidgetLabel"] p,
[data-testid="stWidgetLabel"] label {
    color: #1A2129 !important;
    font-weight: 600 !important;
}

/* ── Streamlit native alert boxes (st.info / st.warning / st.error / st.success) ──
   Override the default solid-color blocks with KP left-stripe style:
   light tinted background + 4px coloured left border + dark readable text.    */

/* Base reset — remove Streamlit's opaque coloured background */
[data-testid="stAlert"] [data-baseweb="notification"],
[data-baseweb="notification"] {
    border-radius: 6px !important;
    border: none !important;
    border-left: 4px solid !important;
    padding: 10px 14px !important;
    font-size: 13.5px !important;
}

/* Info — blue left stripe */
[data-testid="stAlertContentInfo"],
[data-testid="stAlert"][data-baseweb="notification"][kind="info"],
[data-baseweb="notification"][kind="info"],
div[data-testid="stAlert"] > div[class*="info"],
div[role="status"][class*="info"] {
    background-color: #EBF5FB !important;
    border-left-color: #006BB6 !important;
    color: #1A2129 !important;
}

/* Warning — amber left stripe */
[data-testid="stAlertContentWarning"],
[data-baseweb="notification"][kind="warning"],
div[data-testid="stAlert"] > div[class*="warning"] {
    background-color: #FFFBEB !important;
    border-left-color: #E8750A !important;
    color: #1A2129 !important;
}

/* Error — red left stripe */
[data-testid="stAlertContentError"],
[data-baseweb="notification"][kind="error"],
div[data-testid="stAlert"] > div[class*="error"] {
    background-color: #FFF5F5 !important;
    border-left-color: #CC0000 !important;
    color: #1A2129 !important;
}

/* Success — green left stripe */
[data-testid="stAlertContentSuccess"],
[data-baseweb="notification"][kind="positive"],
div[data-testid="stAlert"] > div[class*="success"] {
    background-color: #F0FAF4 !important;
    border-left-color: #00763D !important;
    color: #1A2129 !important;
}

/* Force text colour on all children inside any alert */
[data-testid="stAlert"] p,
[data-testid="stAlert"] span,
[data-testid="stAlert"] div,
[data-baseweb="notification"] p,
[data-baseweb="notification"] span {
    color: #1A2129 !important;
}

/* Alert icons — tint to match border colour */
[data-testid="stAlertContentInfo"] svg    { color: #006BB6 !important; fill: #006BB6 !important; }
[data-testid="stAlertContentWarning"] svg { color: #E8750A !important; fill: #E8750A !important; }
[data-testid="stAlertContentError"] svg   { color: #CC0000 !important; fill: #CC0000 !important; }
[data-testid="stAlertContentSuccess"] svg { color: #00763D !important; fill: #00763D !important; }

/* ── Button wrappers — transparent background, no blue bleed ── */
.stButton, .stDownloadButton, .stFormSubmitButton, .stLinkButton {
    background: transparent !important;
}

/* ── Base button shape — all button types share this ── */
.stButton > button,
.stDownloadButton > button,
.stFormSubmitButton > button,
.stLinkButton > a {
    border-radius: 6px !important;
    font-weight: 600 !important;
    font-size: 13.5px !important;
    text-decoration: none !important;
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
    transition: background-color 0.15s, border-color 0.15s !important;
}

/* ── ALL BUTTONS — teal background, white text ── */
.stButton > button,
.stButton > button[kind="primary"],
.stButton > button[kind="secondary"],
.stButton > button[data-testid="baseButton-primary"],
.stButton > button[data-testid="baseButton-secondary"],
.stFormSubmitButton > button,
.stFormSubmitButton > button[kind="primary"],
.stFormSubmitButton > button[kind="secondary"],
.stDownloadButton > button,
.stLinkButton > a,
button[data-testid="baseButton-primary"],
button[data-testid="baseButton-secondary"] {
    background-color: #00A3AD !important;
    border: 1.5px solid #00A3AD !important;
    color: #ffffff !important;
}
/* Force white on any child element (p, span, div) inside every button */
.stButton > button *,
.stFormSubmitButton > button *,
.stDownloadButton > button *,
.stLinkButton > a * {
    color: #ffffff !important;
}
/* Hover — slightly darker teal */
.stButton > button:hover,
.stFormSubmitButton > button:hover,
.stDownloadButton > button:hover,
.stLinkButton > a:hover {
    background-color: #007F87 !important;
    border-color: #007F87 !important;
    color: #ffffff !important;
}
.stLinkButton > a {
    padding: 0.4rem 0.8rem !important;
    text-decoration: none !important;
}

/* ── Sidebar buttons — same teal, slightly translucent ── */
section[data-testid="stSidebar"] .stButton > button,
section[data-testid="stSidebar"] .stLinkButton > a {
    background-color: #00A3AD !important;
    border: 1.5px solid rgba(255,255,255,0.3) !important;
    color: #ffffff !important;
}
section[data-testid="stSidebar"] .stButton > button *,
section[data-testid="stSidebar"] .stLinkButton > a * {
    color: #ffffff !important;
}
section[data-testid="stSidebar"] .stButton > button:hover {
    background-color: #007F87 !important;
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
    color: #00A3AD !important;
    border-bottom: 2px solid #00A3AD !important;
}
.stSidebar { background: #002060 !important; }

/* ── Custom HTML component dark-mode overrides (cards, rows, text) ──
   Streamlit widgets are handled by config.toml base="light".
   These only affect the hand-authored HTML injected via st.markdown(). */
@media (prefers-color-scheme: dark) {
    .kp-card, .kp-doc-card, .kp-kpi { background:#1A2535 !important; border-color:#2D3748 !important; }
    .kp-card-title { color:#63B3ED !important; border-bottom-color:#2D3748 !important; }
    .kp-row { border-bottom-color:#2D3748 !important; }
    .kp-row-label, .kp-kpi-label, .kp-kpi-sub { color:#90CDF4 !important; }
    .kp-row-value, .kp-metric-name, .kp-kpi-val { color:#E2E8F0 !important; }
    .kp-body, .kp-step-text { color:#E2E8F0 !important; }
    .kp-step { border-bottom-color:#2D3748 !important; }
    .kp-rx { background:#162028 !important; border-color:#2C5F64 !important; }
    .kp-rx-title { color:#4FD1C5 !important; }
    .kp-rx-label { color:#90CDF4 !important; }
    .kp-rx-value { color:#E2E8F0 !important; }
    .kp-rx-tip { color:#A0AEC0 !important; border-top-color:#2C5F64 !important; }
    .kp-ex-note { background:#162028 !important; color:#81E6D9 !important; }
    .kp-doctor { background:#2D1B1B !important; border-color:#FC8181 !important; }
    .kp-doctor-sub { color:#CBD5E0 !important; }
    .kp-disclaimer { background:#1A2535 !important; border-color:#2D3748 !important; color:#A0AEC0 !important; }
    .kp-check { border-bottom-color:#2D3748 !important; }
    .kp-check-label { color:#E2E8F0 !important; }
    .kp-check-sub { color:#90CDF4 !important; }
}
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
