"""
Wellness Agent — Page 6.

Collects subjective health context BEFORE the clinical analysis runs.
Nothing here is written to Supabase — all data lives in session_state["wellness_intake"]
for the lifetime of the browser session.

Why a dedicated page (not embedded in analysis):
  Wellness intake sets the entire context for the clinical evaluation.
  A dedicated intake page signals its importance and cleanly separates
  "tell us about yourself today" from "here are your results."
"""

import streamlit as st

from auth.session_guard import require_auth
from config.kp_theme import inject_kp_css
from verification.readiness_checker import run_full_check
from clinician.data_collector import WellnessIntake

st.set_page_config(page_title="Wellness Check-In", page_icon="💚", layout="wide")
inject_kp_css(st)

session = require_auth()
user_id = session.user_id

# ── Guard: must have passed verification first ─────────────────────────────────
report = st.session_state.get("readiness_report")
if report is None:
    report = run_full_check(user_id)
    st.session_state["readiness_report"] = report

if not report.can_proceed:
    st.warning("Please complete the Data Verification step before proceeding.")
    if st.button("← Go to Verification"):
        st.switch_page("pages/5_verification.py")
    st.stop()

# ── CSS — Kaiser Permanente design system ─────────────────────────────────────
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
  --muted: #5C6B7A;
  --card-bg: #FFFFFF;
  --card-border: #D1DCE5;
  --green: #00763D;
}
.eyebrow {
  font-size: 10px; font-weight: 700; letter-spacing: 1.5px;
  text-transform: uppercase; color: var(--muted); margin-bottom: 6px;
}
.section-card {
  background: var(--card-bg); border: 1px solid var(--card-border);
  border-radius: 8px; padding: 18px 20px; margin-bottom: 16px;
  box-shadow: 0 1px 3px rgba(0,48,135,0.05);
}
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

# ── Header ─────────────────────────────────────────────────────────────────────
st.markdown("""
<div class="kp-header">
    <div class="kp-header-step">Step 6 — Wellness Check-In</div>
    <div class="kp-header-title">💚 Wellness Check-In</div>
    <div class="kp-header-sub">Tell us about your health today. This context helps the AI explain your results in the most relevant way. Nothing on this page is stored permanently.</div>
</div>""", unsafe_allow_html=True)

# ── Symptom definitions ────────────────────────────────────────────────────────
_SYMPTOM_GROUPS: dict[str, list[str]] = {
    "Cardiovascular": [
        "Chest pain or pressure",
        "Shortness of breath",
        "Heart palpitations or irregular heartbeat",
        "Leg swelling or heaviness",
        "Dizziness or lightheadedness",
    ],
    "Thyroid": [
        "Unexplained fatigue or low energy",
        "Unexplained weight gain",
        "Unexplained weight loss",
        "Hair loss or thinning",
        "Cold intolerance (feeling cold when others are comfortable)",
        "Heat intolerance",
        "Brain fog or difficulty concentrating",
    ],
    "Vitamins & Metabolic": [
        "Frequent illness or slow wound healing",
        "Tingling or numbness in hands/feet",
        "Muscle weakness or cramps",
        "Bone pain or frequent fractures",
    ],
    "General": [
        "Poor sleep quality",
        "Significant mood changes or anxiety",
        "Frequent headaches",
        "Poor appetite or digestive issues",
    ],
}

_ALL_SYMPTOMS = [s for group in _SYMPTOM_GROUPS.values() for s in group]

# ── Restore previous values if user navigated back ─────────────────────────────
prev: WellnessIntake | None = st.session_state.get("wellness_intake")

# ── Section 1: Wellbeing today ─────────────────────────────────────────────────
st.subheader("1 · How are you feeling today?")
wellness_text = st.text_area(
    "Describe your current health in your own words (optional)",
    value=prev.wellness_text if prev else "",
    max_chars=500,
    height=90,
    placeholder="e.g. Feeling more tired than usual over the last few weeks, some hair loss…",
    label_visibility="collapsed",
)

# ── Section 2: Symptom checklist ──────────────────────────────────────────────
st.subheader("2 · Are you experiencing any of these symptoms?")
st.caption("Select all that apply — this helps the AI provide relevant context in its narrative.")

prev_symptoms = set(prev.symptoms) if prev else set()
selected_symptoms: list[str] = []

for group_name, group_symptoms in _SYMPTOM_GROUPS.items():
    with st.expander(group_name, expanded=True):
        for symptom in group_symptoms:
            if st.checkbox(symptom, value=symptom in prev_symptoms, key=f"sym_{symptom}"):
                selected_symptoms.append(symptom)

# ── Section 3: CVD risk factors ────────────────────────────────────────────────
st.subheader("3 · A few quick questions for cardiovascular risk scoring")
st.caption(
    "These three inputs are used for the Framingham 10-year CVD Risk calculation — "
    "a validated formula used by cardiologists worldwide. They are not stored."
)

col_a, col_b, col_c = st.columns(3)

with col_a:
    smoking_raw = st.radio(
        "Do you currently smoke, or have you smoked in the past year?",
        ["No", "Yes"],
        index=1 if (prev and prev.smoking) else 0,
        horizontal=True,
        key="cvd_smoking",
    )

with col_b:
    diabetes_raw = st.radio(
        "Has a doctor told you that you have diabetes?",
        ["No", "Yes"],
        index=1 if (prev and prev.diabetes) else 0,
        horizontal=True,
        key="cvd_diabetes",
    )

with col_c:
    bp_meds_raw = st.radio(
        "Are you currently taking blood pressure medication?",
        ["No", "Yes"],
        index=1 if (prev and prev.bp_medication) else 0,
        horizontal=True,
        key="cvd_bp_meds",
    )

# ── Section 4: Use case selection ─────────────────────────────────────────────
st.subheader("4 · What would you like to focus on?")

_USE_CASE_OPTIONS = {
    "cardiovascular": "❤️ Cardiovascular Health (LDL, HDL, BP, activity)",
    "thyroid":        "🦋 Thyroid Health (TSH, T3, T4)",
    "vitamins":       "💊 Vitamins & Metabolic (Vitamin D, B12, glucose)",
    "all":            "🔍 All available metrics",
}

prev_use_cases = prev.use_cases if prev else ["all"]

# Auto-detect relevant use cases based on what data is available
auto_cases: set[str] = set()
markers_found = {m.name.lower() for m in report.lab_markers if m.found}
if any(k in markers_found for k in ["ldl", "hdl", "total cholesterol", "triglycerides"]):
    auto_cases.add("cardiovascular")
if any(k in markers_found for k in ["tsh", "free t4", "free t3"]):
    auto_cases.add("thyroid")
if any(k in markers_found for k in ["vitamin d3", "vitamin b12", "blood glucose"]):
    auto_cases.add("vitamins")

default_cases = list(auto_cases) if auto_cases and not prev else prev_use_cases
if not default_cases:
    default_cases = ["all"]

selected_use_cases = st.multiselect(
    "Select focus areas",
    options=list(_USE_CASE_OPTIONS.keys()),
    format_func=lambda k: _USE_CASE_OPTIONS[k],
    default=default_cases,
    label_visibility="collapsed",
)

if not selected_use_cases:
    selected_use_cases = ["all"]

# ── Submit ─────────────────────────────────────────────────────────────────────
st.divider()

col_back, col_spacer, col_proceed = st.columns([1, 3, 1])

with col_back:
    if st.button("← Back to Verification"):
        st.switch_page("pages/5_verification.py")

with col_proceed:
    if st.button("Run Analysis →", type="primary", use_container_width=True):
        # Build intake dataclass and store in session_state
        intake = WellnessIntake(
            wellness_text = wellness_text.strip(),
            symptoms      = selected_symptoms,
            smoking       = smoking_raw == "Yes",
            diabetes      = diabetes_raw == "Yes",
            bp_medication = bp_meds_raw == "Yes",
            use_cases     = selected_use_cases,
        )
        st.session_state["wellness_intake"] = intake

        # Invalidate any cached clinician report from a previous run
        st.session_state.pop("clinician_report",   None)
        st.session_state.pop("patient_snapshot",   None)
        st.session_state.pop("eval_result",        None)

        st.switch_page("pages/7_analysis.py")

# ── Sidebar ────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown(f"**{session.full_name}**")
    st.caption("Step 6 of 7")
    if report.can_proceed:
        st.success("Data verified ✓")
    if st.button("Sign Out", use_container_width=True):
        from auth.auth_manager import sign_out
        sign_out()
        st.switch_page("pages/1_login.py")
