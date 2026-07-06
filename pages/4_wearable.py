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
from db.audit_logger import log_action, WEARABLE_UPLOAD
from patient.validator import validate_wearable_upload
from wearable.apple_health_parser import get_kpis, parse_export, save_to_supabase

st.set_page_config(page_title="Wearable Data", page_icon="⌚", layout="wide")

session = require_auth()
user_id = session.user_id

# ── Per-metric color palette ───────────────────────────────────────────────────
_METRIC_COLOR = {
    "steps":        "#2563EB",
    "heart_rate":   "#DC2626",
    "sleep":        "#7C3AED",
    "calories":     "#D97706",
    "blood_oxygen": "#059669",
    "hrv":          "#0891B2",
}
_METRIC_ICON = {
    "steps":        "👟",
    "heart_rate":   "❤️",
    "sleep":        "😴",
    "calories":     "🔥",
    "blood_oxygen": "🫁",
    "hrv":          "📡",
}

# ── Shared CSS (same design tokens as documents page) ──────────────────────────
st.markdown("""
<style>
:root {
  --card-bg:      rgba(255,255,255,0.05);
  --card-border:  rgba(128,128,128,0.2);
  --muted:        #8896B3;
  --muted-s:      #5A6880;
}

.eyebrow {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.5px;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 10px;
}

/* ── Metric cards ─────────────────────────────────────────── */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px;
  margin-top: 4px;
}
.kpi-card {
  background: var(--card-bg);
  border: 1px solid var(--card-border);
  border-radius: 10px;
  padding: 14px 16px;
  min-height: 120px;
}
.kpi-eyebrow {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.2px;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 10px;
}
.kpi-value {
  font-size: 28px;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  line-height: 1;
  margin-bottom: 2px;
}
.kpi-unit {
  font-size: 14px;
  font-weight: 400;
  color: var(--muted);
  margin-left: 2px;
}
.kpi-meta {
  font-size: 11px;
  color: var(--muted);
  margin-bottom: 8px;
  font-variant-numeric: tabular-nums;
}
.kpi-status {
  font-size: 11.5px;
  font-weight: 600;
}
.kpi-empty {
  font-size: 13px;
  color: var(--muted);
  font-style: italic;
  margin-top: 4px;
}

/* ── Export steps list ────────────────────────────────────── */
.steps-list {
  margin: 10px 0 16px 0;
}
.step {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 6px 0;
  border-bottom: 1px solid var(--card-border);
}
.step:last-child { border-bottom: none; }
.step-num {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: rgba(37,99,235,0.15);
  color: #2563EB;
  font-size: 10px;
  font-weight: 800;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  margin-top: 1px;
}
.step-text {
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--muted);
}
.step-text strong { color: inherit; opacity: 0.9; }

/* ── Empty state ─────────────────────────────────────────── */
.empty-state {
  text-align: center;
  padding: 40px 14px;
  color: var(--muted);
}
.empty-icon { font-size: 32px; margin-bottom: 10px; }
.empty-text { font-size: 14px; font-weight: 500; }
.empty-sub  { font-size: 12px; color: var(--muted-s); margin-top: 5px; }

/* ── Wearable data note ──────────────────────────────────── */
.data-note {
  font-size: 11px;
  color: var(--muted-s);
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--card-border);
  line-height: 1.5;
}
</style>
""", unsafe_allow_html=True)


# ── Page header ────────────────────────────────────────────────────────────────
st.title("⌚ Wearable Data")
st.caption("Import Apple Health data to see your 7-day wellness metrics.")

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
            c = {"good": "#059669", "warn": "#D97706", "bad": "#DC2626"}.get(kind, "#8896B3")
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
