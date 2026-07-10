"""
Wearable data page — Apple Watch export upload + 7-day KPI dashboard.

Two-column layout matching the documents page visual language:
  Left:  Import section — file upload + step-by-step export instructions.
  Right: 7-day KPI dashboard — six metric cards (steps, HR, sleep,
         calories, blood oxygen, HRV) each with per-metric color coding
         and status indicator.

Export instructions shown inline so users know exactly how to export
from the iPhone Health app.
"""

import streamlit as st

from auth.session_guard import require_auth
from config.kp_theme import inject_kp_css
from db.audit_logger import log_action, WEARABLE_UPLOAD
from patient.validator import validate_wearable_upload
from wearable.apple_health_parser import get_kpis, parse_export, save_to_supabase

st.set_page_config(page_title="Wearable Data", page_icon="⌚", layout="wide")
inject_kp_css(st)

session = require_auth()
user_id = session.user_id

# ── Per-metric color palette ───────────────────────────────────────────────────
_METRIC_COLOR = {
    "steps":        "#006BB6",
    "heart_rate":   "#CC0000",
    "sleep":        "#003087",
    "calories":     "#E8750A",
    "blood_oxygen": "#00763D",
    "hrv":          "#00A3AD",
}
_METRIC_ICON = {
    "steps":        "👟",
    "heart_rate":   "❤️",
    "sleep":        "😴",
    "calories":     "🔥",
    "blood_oxygen": "🫁",
    "hrv":          "📡",
}

# ── Page CSS — Kaiser Permanente design system ────────────────────────────────
st.markdown("""
<style>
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
}

.eyebrow {
  font-size: 10px; font-weight: 700; letter-spacing: 1.5px;
  text-transform: uppercase; color: var(--muted); margin-bottom: 10px;
}

/* ── Metric cards ── */
.kpi-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; margin-top: 4px; }
.kpi-card {
  background: var(--card-bg); border: 1px solid var(--card-border);
  border-radius: 8px; padding: 14px 16px; min-height: 120px;
  box-shadow: 0 1px 4px rgba(0,48,135,0.06);
}
.kpi-eyebrow {
  font-size: 10px; font-weight: 700; letter-spacing: 1.2px;
  text-transform: uppercase; color: var(--muted); margin-bottom: 10px;
}
.kpi-value {
  font-size: 28px; font-weight: 800; font-variant-numeric: tabular-nums;
  line-height: 1; margin-bottom: 2px; color: #1A2129;
}
.kpi-unit { font-size: 14px; font-weight: 400; color: var(--muted); margin-left: 2px; }
.kpi-meta { font-size: 11px; color: var(--muted); margin-bottom: 8px; font-variant-numeric: tabular-nums; }
.kpi-status { font-size: 11.5px; font-weight: 600; }
.kpi-empty { font-size: 13px; color: var(--muted); font-style: italic; margin-top: 4px; }

/* ── Export steps list ── */
.steps-list { margin: 10px 0 16px 0; }
.step {
  display: flex; align-items: flex-start; gap: 10px;
  padding: 8px 0; border-bottom: 1px solid var(--card-border);
}
.step:last-child { border-bottom: none; }
.step-num {
  width: 22px; height: 22px; border-radius: 50%;
  background: #003087; color: #fff;
  font-size: 10px; font-weight: 800;
  display: flex; align-items: center; justify-content: center;
  flex-shrink: 0; margin-top: 1px;
}
.step-text { font-size: 12.5px; line-height: 1.5; color: #1A2129; }
.step-text strong { color: #003087; }

/* ── Empty state ── */
.empty-state { text-align: center; padding: 40px 14px; color: var(--muted); }
.empty-icon { font-size: 32px; margin-bottom: 10px; }
.empty-text { font-size: 14px; font-weight: 500; color: #1A2129; }
.empty-sub  { font-size: 12px; color: var(--muted); margin-top: 5px; }

/* ── Data note ── */
.data-note {
  font-size: 11px; color: var(--muted); margin-top: 14px;
  padding-top: 12px; border-top: 1px solid var(--card-border); line-height: 1.5;
}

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
  .kpi-value, .step-text, .empty-text { color: #E2E8F0; }
  .step-text strong { color: #63B3ED; }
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


# ── Page header ────────────────────────────────────────────────────────────────
st.markdown("""
<div class="kp-header">
    <div class="kp-header-step">Step 4 — Wearable</div>
    <div class="kp-header-title">⌚ Wearable Data</div>
    <div class="kp-header-sub">Import Apple Health data to see your 7-day wellness metrics.</div>
</div>""", unsafe_allow_html=True)

# ── Two-column layout ──────────────────────────────────────────────────────────
col_left, col_right = st.columns([1, 1.65], gap="large")


# ══════════════════════════════════════════════════
# LEFT — Import Section
# ══════════════════════════════════════════════════
with col_left:
    st.markdown('<div class="eyebrow">Import Health Data</div>', unsafe_allow_html=True)

    # Export instructions as a styled step list
    st.markdown("""
    <div class="steps-list">
      <div class="step">
        <div class="step-num">1</div>
        <div class="step-text">Open the <strong>Health</strong> app on your iPhone</div>
      </div>
      <div class="step">
        <div class="step-num">2</div>
        <div class="step-text">Tap your <strong>profile photo</strong> (top-right corner)</div>
      </div>
      <div class="step">
        <div class="step-num">3</div>
        <div class="step-text">Scroll down → tap <strong>Export All Health Data</strong></div>
      </div>
      <div class="step">
        <div class="step-num">4</div>
        <div class="step-text">Share the <strong>export.zip</strong> or <strong>export.xml</strong> file here</div>
      </div>
    </div>
    """, unsafe_allow_html=True)

    uploaded = st.file_uploader(
        "Drop your Apple Health export here",
        type=["zip", "xml"],
        label_visibility="collapsed",
        help="export.zip or export.xml from iPhone Health app. Max 200 MB.",
    )

    if st.button("⬆  Import Data", use_container_width=True, type="primary"):
        if not uploaded:
            st.warning("Please select your Apple Health export file first.")
        else:
            errors = validate_wearable_upload(
                filename        = uploaded.name,
                file_size_bytes = uploaded.size,
            )
            if errors:
                for e in errors:
                    st.warning(f"• {e}")
            else:
                file_bytes = uploaded.read()
                with st.status("Importing Apple Watch data…", expanded=True) as status_box:
                    st.write("Parsing health records…")
                    try:
                        rows = parse_export(file_bytes, uploaded.name)
                        st.write(f"Found {len(rows)} daily metric records.")
                        st.write("Saving to database…")
                        count = save_to_supabase(rows, user_id)
                        status_box.update(label=f"Done — {count} records imported", state="complete")
                        log_action(WEARABLE_UPLOAD, user_id=user_id, resource=uploaded.name)
                        st.session_state.pop("readiness_report", None)
                        st.rerun()
                    except Exception as exc:
                        status_box.update(label="Import failed", state="error")
                        st.error(f"Import failed: {exc}")

    st.markdown("""
    <div class="data-note">
      Metrics collected: steps, heart rate, sleep, active calories,
      blood oxygen (Series 6+), and HRV. Data is stored securely and
      only visible to you.
    </div>
    """, unsafe_allow_html=True)


# ══════════════════════════════════════════════════
# RIGHT — KPI Dashboard
# ══════════════════════════════════════════════════
with col_right:
    st.markdown('<div class="eyebrow">7-Day Wellness Summary</div>', unsafe_allow_html=True)

    kpis = get_kpis(user_id, days=7)

    if not kpis:
        st.markdown('<div class="empty-icon" style="text-align:center;font-size:32px;padding-top:30px">⌚</div>', unsafe_allow_html=True)
        st.markdown('<div class="empty-text" style="text-align:center;font-size:14px;font-weight:500;color:#8896B3">No wearable data yet</div>', unsafe_allow_html=True)
        st.markdown('<div class="empty-sub" style="text-align:center;font-size:12px;color:#5A6880;margin-top:5px;padding-bottom:30px">Import your Apple Health export on the left to see your metrics here</div>', unsafe_allow_html=True)
    else:
        # Build the 6 metric cards
        def _status(text: str, kind: str) -> str:
            c = {"good": "#00763D", "warn": "#B45309", "bad": "#CC0000"}.get(kind, "#5C6B7A")
            prefix = {"good": "✓", "warn": "⚠", "bad": "✕"}.get(kind, "·")
            return f'<div class="kpi-status" style="color:{c}">{prefix} {text}</div>'

        def _card(metric_key: str, label: str, value: str, unit: str,
                  meta: str, status_html: str) -> str:
            color = _METRIC_COLOR.get(metric_key, "#64748B")
            icon  = _METRIC_ICON.get(metric_key, "📊")
            return f"""
            <div class="kpi-card" style="border-top:3px solid {color}">
              <div class="kpi-eyebrow">{icon} {label}</div>
              <div class="kpi-value">{value}<span class="kpi-unit">{unit}</span></div>
              <div class="kpi-meta">{meta}</div>
              {status_html}
            </div>
            """

        def _empty_card(metric_key: str, label: str, note: str) -> str:
            color = _METRIC_COLOR.get(metric_key, "#64748B")
            icon  = _METRIC_ICON.get(metric_key, "📊")
            return f"""
            <div class="kpi-card" style="border-top:3px solid {color}; opacity:0.55">
              <div class="kpi-eyebrow">{icon} {label}</div>
              <div class="kpi-value" style="font-size:22px">—</div>
              <div class="kpi-empty">{note}</div>
            </div>
            """

        # ── Steps ──────────────────────────────────────────────────────────
        if "steps" in kpis:
            d   = kpis["steps"]
            pct = d["avg"] / 10_000 * 100
            s   = _status(f"Goal met ({pct:.0f}%)", "good") if pct >= 100 else \
                  _status(f"{pct:.0f}% of 10,000 step goal", "warn" if pct >= 70 else "bad")
            steps_html = _card("steps", "Avg Daily Steps",
                               f"{d['avg']:,.0f}", " steps",
                               f"Min {d['min']:,.0f} · Max {d['max']:,.0f} · {d['days']} days", s)
        else:
            steps_html = _empty_card("steps", "Avg Daily Steps", "No step data recorded")

        # ── Heart Rate ──────────────────────────────────────────────────────
        if "heart_rate" in kpis:
            d = kpis["heart_rate"]
            if d["avg"] < 60:
                s = _status("Below resting range (60–100 bpm)", "warn")
            elif d["avg"] <= 100:
                s = _status("Normal resting range", "good")
            else:
                s = _status("Above resting range (60–100 bpm)", "warn")
            hr_html = _card("heart_rate", "Avg Heart Rate",
                            f"{d['avg']:.0f}", " bpm",
                            f"Min {d['min']:.0f} · Max {d['max']:.0f} bpm · {d['days']} days", s)
        else:
            hr_html = _empty_card("heart_rate", "Avg Heart Rate", "No heart rate data recorded")

        # ── Sleep ───────────────────────────────────────────────────────────
        if "sleep" in kpis:
            d      = kpis["sleep"]
            deficit = max(0, 8.0 - d["avg"])
            if deficit < 0.5:
                s = _status("Meeting sleep recommendation", "good")
            elif deficit < 1.5:
                s = _status(f"Sleep deficit: {deficit:.1f} hrs/night", "warn")
            else:
                s = _status(f"Significant deficit: {deficit:.1f} hrs/night", "bad")
            sleep_html = _card("sleep", "Avg Sleep",
                               f"{d['avg']:.1f}", " hrs",
                               f"Min {d['min']:.1f} · Max {d['max']:.1f} hrs · {d['days']} nights", s)
        else:
            sleep_html = _empty_card("sleep", "Avg Sleep", "Enable Sleep Focus on Apple Watch")

        # ── Calories ────────────────────────────────────────────────────────
        if "calories" in kpis:
            d = kpis["calories"]
            cal_html = _card("calories", "Avg Active Calories",
                             f"{d['avg']:.0f}", " kcal",
                             f"Min {d['min']:.0f} · Max {d['max']:.0f} kcal · {d['days']} days",
                             _status("Active calories (above resting)", "good"))
        else:
            cal_html = _empty_card("calories", "Avg Active Calories", "No calorie data recorded")

        # ── Blood Oxygen ────────────────────────────────────────────────────
        if "blood_oxygen" in kpis:
            d = kpis["blood_oxygen"]
            s = _status("Normal SpO₂ (≥ 95%)", "good") if d["avg"] >= 95 \
                else _status("Below normal — consider consulting a doctor", "bad")
            spo2_html = _card("blood_oxygen", "Avg Blood Oxygen",
                              f"{d['avg']:.1f}", "%",
                              f"Min {d['min']:.1f} · Max {d['max']:.1f}% · {d['days']} readings", s)
        else:
            spo2_html = _empty_card("blood_oxygen", "Avg Blood Oxygen", "Requires Apple Watch Series 6+")

        # ── HRV ─────────────────────────────────────────────────────────────
        if "hrv" in kpis:
            d = kpis["hrv"]
            hrv_html = _card("hrv", "Avg HRV (SDNN)",
                             f"{d['avg']:.0f}", " ms",
                             f"Min {d['min']:.0f} · Max {d['max']:.0f} ms · {d['days']} readings",
                             _status("Higher HRV = better recovery", "good"))
        else:
            hrv_html = _empty_card("hrv", "Avg HRV (SDNN)", "Wear Apple Watch during sleep for HRV")

        # Render 6 cards in 3 rows × 2 columns using Streamlit columns
        r1c1, r1c2 = st.columns(2)
        with r1c1:
            st.markdown(steps_html, unsafe_allow_html=True)
        with r1c2:
            st.markdown(hr_html, unsafe_allow_html=True)

        r2c1, r2c2 = st.columns(2)
        with r2c1:
            st.markdown(sleep_html, unsafe_allow_html=True)
        with r2c2:
            st.markdown(cal_html, unsafe_allow_html=True)

        r3c1, r3c2 = st.columns(2)
        with r3c1:
            st.markdown(spo2_html, unsafe_allow_html=True)
        with r3c2:
            st.markdown(hrv_html, unsafe_allow_html=True)

        st.markdown("""
        <div class="data-note">
          7-day averages from your Apple Watch. For clinical decisions,
          consult your healthcare provider.
        </div>
        """, unsafe_allow_html=True)


# ── Sidebar ────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.write(f"Logged in as **{session.full_name}**")
    if st.button("Sign Out", use_container_width=True):
        from auth.auth_manager import sign_out
        sign_out()
        st.switch_page("pages/1_login.py")
