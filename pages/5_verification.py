"""
Data Verification — checks all patient data before unlocking AI Analysis.

Three categories checked:
  1. Profile     (REQUIRED — blocks Proceed if incomplete)
  2. Documents   (REQUIRED — needs ≥1 lab_result with chunks)
  3. Wearable    (OPTIONAL — shown for information, never blocks Proceed)

The DataReadinessReport is cached in st.session_state["readiness_report"].
It is invalidated whenever data changes on pages 2, 3, or 4.
"""

import html as _html

import streamlit as st

from auth.session_guard import require_auth
from config.kp_theme import inject_kp_css
from db.audit_logger import log_action, VERIFICATION_CHECK
from verification.readiness_checker import (
    DataReadinessReport,
    run_full_check,
    _REQUIRED_PROFILE_FIELDS,
    _OPTIONAL_PROFILE_FIELDS,
    _WEARABLE_METRICS,
)

st.set_page_config(page_title="Data Verification", page_icon="✅", layout="wide")
inject_kp_css(st)

session = require_auth()
user_id = session.user_id

# ── Page CSS — Kaiser Permanente design system ────────────────────────────────
st.markdown("""
<style>
/* ── KP page background ── */
.stApp,
[data-testid="stAppViewContainer"] { background-color: #F4F7FA !important; }
/* dark text scoped to main only */
section[data-testid="stMain"],
section[data-testid="stMain"] .block-container { color: #1A2129; }
section[data-testid="stMain"] [data-testid="stMarkdownContainer"] p,
section[data-testid="stMain"] [data-testid="stMarkdownContainer"] li,
section[data-testid="stMain"] [data-testid="stMarkdownContainer"] span,
section[data-testid="stMain"] .stMarkdown p,
section[data-testid="stMain"] [data-testid="stCaption"] p,
section[data-testid="stMain"] label[data-testid="stWidgetLabel"] { color: #1A2129 !important; }
/* sidebar white text */
section[data-testid="stSidebar"] { background-color: #003087 !important; }
section[data-testid="stSidebar"],
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] span,
section[data-testid="stSidebar"] button,
section[data-testid="stSidebar"] label,
section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
section[data-testid="stSidebar"] [data-testid="stCaption"] p,
section[data-testid="stSidebar"] [data-testid="stWidgetLabel"] { color: rgba(255,255,255,0.9) !important; }

:root {
  --card-bg:      #FFFFFF;
  --card-border:  #D1DCE5;
  --muted:        #5C6B7A;
  --muted-s:      #5C6B7A;
  --green:        #00763D;
  --amber:        #E8750A;
  --red:          #CC0000;
  --blue:         #006BB6;
}

.eyebrow {
  font-size: 10px; font-weight: 700; letter-spacing: 1.5px;
  text-transform: uppercase; color: var(--muted); margin-bottom: 10px;
}

/* Banner */
.readiness-banner {
  background: var(--card-bg); border: 1px solid var(--card-border);
  border-radius: 8px; padding: 20px 24px; margin-bottom: 20px;
  box-shadow: 0 1px 4px rgba(0,48,135,0.06);
}
.readiness-title { font-size: 17px; font-weight: 800; color: #1A2129; margin-bottom: 6px; }
.readiness-score { font-size: 13px; color: var(--muted); margin-bottom: 12px; line-height: 1.6; }
.progress-bar-bg {
  background: #E2E8F0; border-radius: 4px; height: 8px; overflow: hidden; margin-bottom: 10px;
}
.progress-bar-fill { height: 8px; border-radius: 4px; transition: width 0.4s; }

/* Section cards */
.section-card {
  background: var(--card-bg); border: 1px solid var(--card-border);
  border-radius: 8px; padding: 16px 20px; margin-bottom: 14px;
  box-shadow: 0 1px 3px rgba(0,48,135,0.05);
}
.section-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.section-title { font-size: 14px; font-weight: 700; color: #1A2129; }
.section-badge {
  display: inline-flex; align-items: center;
  padding: 2px 10px; border-radius: 4px;
  font-size: 11px; font-weight: 700; color: #fff;
}

/* Field grid */
.field-grid { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.field-pill {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 3px 10px; border-radius: 20px;
  font-size: 12px; font-weight: 600; border: 1px solid var(--card-border);
}

/* Marker rows */
.marker-row {
  display: flex; align-items: flex-start; gap: 10px;
  padding: 7px 0; border-bottom: 1px solid var(--card-border); font-size: 12.5px;
}
.marker-row:last-child { border-bottom: none; }
.marker-icon { flex-shrink: 0; width: 16px; margin-top: 1px; }
.marker-name { font-weight: 600; min-width: 160px; color: #1A2129; }
.marker-detail { color: var(--muted); font-size: 11.5px; flex: 1; }
.marker-note { font-size: 11px; color: var(--muted); font-style: italic; margin-top: 2px; }

/* Wearable chips */
.metric-chips { display: flex; flex-wrap: wrap; gap: 7px; }
.metric-chip {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 4px 11px; border-radius: 20px;
  font-size: 12px; font-weight: 600; border: 1px solid var(--card-border);
}

/* Missing items */
.missing-item {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 0; font-size: 13px; border-bottom: 1px solid var(--card-border);
}
.missing-item:last-child { border-bottom: none; }

/* KP header band */
.kp-header {
    background: linear-gradient(135deg, #003087 0%, #005EB8 100%);
    border-radius: 10px; padding: 20px 26px 18px 26px; margin-bottom: 22px; color: #fff;
}
.kp-header-step { font-size: 10px; font-weight: 700; letter-spacing: 1.4px; text-transform: uppercase; color: rgba(255,255,255,0.6); margin-bottom: 5px; }
.kp-header-title { font-size: 22px; font-weight: 800; color: #fff; margin: 0 0 3px 0; }
.kp-header-sub { font-size: 13px; color: rgba(255,255,255,0.75); }

@media (prefers-color-scheme: dark) {
  .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] .block-container { background-color: #0D1B2A !important; color: #E2E8F0; }
  [data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li, [data-testid="stMarkdownContainer"] span, .stMarkdown p, [data-testid="stCaption"] p, label[data-testid="stWidgetLabel"] { color: #E2E8F0 !important; }
  :root { --card-bg: #1A2535; --card-border: #2D3748; --muted: #90CDF4; }
  .readiness-title, .section-title, .marker-name { color: #E2E8F0; }
  .progress-bar-bg { background: #2D3748; }
}
:root[data-theme="dark"] { --card-bg: #1A2535; --card-border: #2D3748; --muted: #90CDF4; }
:root[data-theme="dark"] .stApp, :root[data-theme="dark"] [data-testid="stAppViewContainer"] { background-color: #0D1B2A !important; color: #E2E8F0; }
:root[data-theme="dark"] [data-testid="stMarkdownContainer"] p, :root[data-theme="dark"] label[data-testid="stWidgetLabel"] { color: #E2E8F0 !important; }
:root[data-theme="light"] { --card-bg: #FFFFFF; --card-border: #D1DCE5; --muted: #5C6B7A; }
:root[data-theme="light"] .stApp { background-color: #F4F7FA !important; color: #1A2129; }
:root[data-theme="light"] [data-testid="stMarkdownContainer"] p, :root[data-theme="light"] label[data-testid="stWidgetLabel"] { color: #1A2129 !important; }

/* ── Buttons — always visible ── */
.stButton > button { border-radius: 6px !important; font-weight: 600 !important; }
button[data-testid="baseButton-secondary"], .stButton > button:not([kind="primary"]) {
    background-color: #FFFFFF !important; color: #003087 !important; border: 1.5px solid #D1DCE5 !important;
}
button[data-testid="baseButton-secondary"]:hover, .stButton > button:not([kind="primary"]):hover {
    background-color: #EBF5FB !important; border-color: #006BB6 !important; color: #003087 !important;
}
button[data-testid="baseButton-primary"], .stButton > button[kind="primary"] {
    background-color: #003087 !important; color: #ffffff !important; border-color: #003087 !important;
}
button[data-testid="baseButton-primary"]:hover, .stButton > button[kind="primary"]:hover {
    background-color: #002060 !important; color: #ffffff !important;
}
</style>
""", unsafe_allow_html=True)


# ── Load / refresh report ──────────────────────────────────────────────────────
def _load_report(force: bool = False) -> DataReadinessReport:
    if force or "readiness_report" not in st.session_state:
        with st.spinner("Checking your data…"):
            st.session_state["readiness_report"] = run_full_check(user_id)
    return st.session_state["readiness_report"]


# ── Page header ────────────────────────────────────────────────────────────────
st.markdown("""
<div class="kp-header">
    <div class="kp-header-step">Step 5 — Verification</div>
    <div class="kp-header-title">✅ Data Verification</div>
    <div class="kp-header-sub">Review your health data completeness before proceeding to AI analysis.</div>
</div>""", unsafe_allow_html=True)

col_recheck, col_proceed = st.columns([1, 1])
with col_recheck:
    if st.button("↻ Re-check", use_container_width=True):
        report = _load_report(force=True)
        st.rerun()
    report = _load_report()
with col_proceed:
    if report.can_proceed:
        if st.button("Proceed to Analysis →", use_container_width=True, type="primary"):
            st.switch_page("pages/6_wellness.py")
    else:
        st.button(
            "Proceed to Analysis →",
            use_container_width=True,
            type="primary",
            disabled=True,
            help="Complete the required items below to proceed",
        )

st.divider()


# ── Overall readiness banner ───────────────────────────────────────────────────
def _score_color(pct: int) -> str:
    if pct >= 80:
        return "#00763D"
    if pct >= 50:
        return "#E8750A"
    return "#CC0000"

# Score: profile (40%) + lab doc (40%) + wearable any (20%)
profile_pct  = 40 if report.profile_complete  else 0
doc_pct      = 40 if report.lab_doc_present   else 0
wearable_any = any(report.wearable_metrics.values())
wear_pct     = 20 if wearable_any             else 0
total_pct    = profile_pct + doc_pct + wear_pct
bar_color    = _score_color(total_pct)

status_lines = []
status_lines.append(f'<span style="color:{"#00763D" if report.profile_complete else "#CC0000"}">{"✓" if report.profile_complete else "✗"} Profile {"complete" if report.profile_complete else "incomplete"}</span>')
status_lines.append(f'<span style="color:{"#00763D" if report.lab_doc_present  else "#CC0000"}">{"✓" if report.lab_doc_present  else "✗"} Lab document {"uploaded" if report.lab_doc_present else "missing"}</span>')
status_lines.append(f'<span style="color:{"#00763D" if wearable_any else "#5C6B7A"}">{"✓" if wearable_any else "○"} Wearable {"connected" if wearable_any else "not connected (optional)"}</span>')

if report.can_proceed:
    gate_msg = '<span style="color:#00763D;font-weight:700">Ready to proceed — all required data present</span>'
else:
    gate_msg = f'<span style="color:#CC0000;font-weight:700">Blocking: {" · ".join(report.missing_required)}</span>'

st.markdown(f"""
<div class="readiness-banner">
  <div class="readiness-title">Overall Readiness &nbsp; {total_pct}%</div>
  <div class="progress-bar-bg">
    <div class="progress-bar-fill" style="width:{total_pct}%;background:{bar_color}"></div>
  </div>
  <div class="readiness-score">
    {"&nbsp;&nbsp;·&nbsp;&nbsp;".join(status_lines)}<br>
    {gate_msg}
  </div>
</div>
""", unsafe_allow_html=True)


# ── Section 1: Profile ────────────────────────────────────────────────────────
def _field_pill(label: str, present: bool, optional: bool = False) -> str:
    if present:
        bg, color, icon = "rgba(0,118,61,0.1)", "#00763D", "✓"
    elif optional:
        bg, color, icon = "rgba(92,107,122,0.1)", "#5C6B7A", "○"
    else:
        bg, color, icon = "rgba(204,0,0,0.08)", "#CC0000", "✗"
    return (
        f'<span class="field-pill" style="background:{bg};border-color:{color};color:{color}">'
        f'{icon} {label}</span>'
    )

badge_bg = "#059669" if report.profile_complete else "#DC2626"
badge_txt = "Complete" if report.profile_complete else "Incomplete"

required_pills = "".join(
    _field_pill(f.replace("_", " ").title(), report.profile_fields.get(f, False))
    for f in _REQUIRED_PROFILE_FIELDS
)
optional_pills = "".join(
    _field_pill(f.replace("_", " ").title(), report.profile_fields.get(f, False), optional=True)
    for f in _OPTIONAL_PROFILE_FIELDS
)

st.markdown(f"""
<div class="section-card">
  <div class="section-header">
    <span class="section-title">👤 Patient Profile</span>
    <span class="section-badge" style="background:{badge_bg}">{badge_txt}</span>
  </div>
  <div class="eyebrow">Required fields</div>
  <div class="field-grid">{required_pills}</div>
  <div class="eyebrow" style="margin-top:10px">Optional fields</div>
  <div class="field-grid">{optional_pills}</div>
</div>
""", unsafe_allow_html=True)

if not report.profile_complete:
    if st.button("→ Edit Profile (Page 2)", key="goto_profile"):
        st.switch_page("pages/2_profile.py")


# ── Section 2: Health Documents ───────────────────────────────────────────────
_DOC_TYPE_LABELS = {
    "lab_result": "🧪 Lab Results",
    "prescription": "💊 Prescriptions",
    "imaging": "🩻 Imaging",
    "summary": "📋 Summaries",
    "other": "📎 Other",
}
_DOC_REQUIRED = ["lab_result"]

doc_badge_bg  = "#059669" if report.lab_doc_present else "#DC2626"
doc_badge_txt = "Lab result uploaded" if report.lab_doc_present else "Lab result required"

doc_type_pills = ""
for dt, dlabel in _DOC_TYPE_LABELS.items():
    count = report.doc_counts.get(dt, 0)
    if count > 0:
        doc_type_pills += _field_pill(f"{dlabel} ({count})", True, optional=(dt not in _DOC_REQUIRED))
    else:
        doc_type_pills += _field_pill(dlabel, False, optional=(dt not in _DOC_REQUIRED))

markers_found_count = sum(1 for m in report.lab_markers if m.found)
markers_total       = len(report.lab_markers)

# Section header + doc type pills (small, single block)
st.markdown(f"""
<div class="section-card">
  <div class="section-header">
    <span class="section-title">📄 Health Documents</span>
    <span class="section-badge" style="background:{doc_badge_bg}">{doc_badge_txt}</span>
  </div>
  <div class="eyebrow">Uploaded documents by type</div>
  <div class="field-grid" style="margin-bottom:4px">{doc_type_pills}</div>
</div>
""", unsafe_allow_html=True)

# Lab marker eyebrow
st.markdown(
    f'<div class="eyebrow" style="margin-top:6px">Lab values found in documents &nbsp;·&nbsp; {markers_found_count} / {markers_total}</div>',
    unsafe_allow_html=True,
)

# Each marker row rendered individually — avoids one large concatenated HTML block
for m in report.lab_markers:
    if m.found:
        detail = f"Found in <strong>{_html.escape(m.evidence_filename or '')}</strong>"
        if m.evidence_date:
            detail += f" &nbsp;·&nbsp; {_html.escape(str(m.evidence_date))}"
        if m.evidence_excerpt:
            raw = m.evidence_excerpt[:120] + ("…" if len(m.evidence_excerpt) > 120 else "")
            detail += f'<br><span style="opacity:.7;font-size:11px">"{_html.escape(raw)}"</span>'
        icon_s  = '<span style="color:#00763D;font-weight:700;font-size:13px">✓</span>'
        name_s  = f'<span style="font-weight:600;font-size:12.5px;color:#1A2129">{_html.escape(m.name)}</span>'
    else:
        detail  = '<span style="color:#5C6B7A">Not found in uploaded documents</span>'
        icon_s  = '<span style="color:#5C6B7A;font-size:13px">✗</span>'
        name_s  = f'<span style="font-weight:600;font-size:12.5px;color:#5C6B7A">{_html.escape(m.name)}</span>'

    note_s = (
        f'<div style="font-size:11px;color:#5C6B7A;font-style:italic;margin-top:2px">ⓘ {_html.escape(m.note)}</div>'
        if m.note else ""
    )
    st.markdown(
        f'<div style="display:flex;gap:10px;padding:6px 0;border-bottom:1px solid #EDF2F7;font-size:12.5px">'
        f'<div style="flex-shrink:0;width:16px;padding-top:1px">{icon_s}</div>'
        f'<div><div>{name_s}</div>'
        f'<div style="color:#5C6B7A;font-size:11.5px">{detail}{note_s}</div>'
        f'</div></div>',
        unsafe_allow_html=True,
    )

if not report.lab_doc_present:
    if st.button("→ Upload Documents (Page 3)", key="goto_docs"):
        st.switch_page("pages/3_documents.py")


# ── Section 3: Wearable ───────────────────────────────────────────────────────
wearable_count = sum(1 for v in report.wearable_metrics.values() if v)
wearable_total = len(report.wearable_metrics)

_METRIC_LABELS = {
    "steps":            "👟 Steps",
    "heart_rate":       "❤️ Heart Rate",
    "sleep":            "😴 Sleep",
    "calories":         "🔥 Calories",
    "blood_oxygen":     "🫁 Blood Oxygen",
    "hrv":              "📡 HRV",
    "resting_heart_rate": "💗 Resting HR",
    "blood_glucose":    "🩸 Blood Glucose",
}

wear_badge_bg  = "#00763D" if wearable_count > 0 else "#5C6B7A"
wear_badge_txt = f"{wearable_count}/{wearable_total} metrics" if wearable_count > 0 else "Not connected"

# Section header (small block)
st.markdown(f"""
<div class="section-card">
  <div class="section-header">
    <span class="section-title">⌚ Wearable Data &nbsp;<span style="font-size:11px;font-weight:400;color:#5C6B7A">(optional)</span></span>
    <span class="section-badge" style="background:{wear_badge_bg}">{wear_badge_txt}</span>
  </div>
</div>
""", unsafe_allow_html=True)

# Metric chips — one st.markdown per chip (avoids large concatenated block)
chip_cols = st.columns(4)
for i, metric_key in enumerate(_WEARABLE_METRICS):
    present = report.wearable_metrics.get(metric_key, False)
    label   = _METRIC_LABELS.get(metric_key, metric_key)
    bg      = "rgba(0,118,61,0.1)"  if present else "rgba(92,107,122,0.08)"
    color   = "#00763D"             if present else "#5C6B7A"
    with chip_cols[i % 4]:
        st.markdown(
            f'<span style="display:inline-block;padding:4px 10px;border-radius:20px;'
            f'font-size:12px;font-weight:600;background:{bg};border:1px solid {color};color:{color}">'
            f'{label}</span>',
            unsafe_allow_html=True,
        )

st.markdown(
    '<div style="margin-top:8px;font-size:11.5px;color:#5C6B7A">'
    'Wearable data enriches AI analysis but is not required to proceed. '
    'Blood pressure is not available from Apple Watch — upload clinical documents for BP values.'
    '</div>',
    unsafe_allow_html=True,
)

if wearable_count == 0:
    if st.button("→ Upload Wearable Data (Page 4)", key="goto_wearable"):
        st.switch_page("pages/4_wearable.py")


# ── Sidebar ────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.write(f"Logged in as **{session.full_name}**")
    st.divider()
    readiness_label = "✅ Ready" if report.can_proceed else "⚠️ Incomplete"
    st.caption(f"Data status: **{readiness_label}**")
    if st.button("Sign Out", use_container_width=True):
        from auth.auth_manager import sign_out
        sign_out()
        st.switch_page("pages/1_login.py")
