"""
Wearable data page — Apple Watch export upload + 7-day KPI dashboard.

Two sections:
  1. Upload: accepts export.zip or export.xml from iPhone Health app.
             Parses using lxml iterparse (stream, constant memory).
             Saves daily aggregates to Supabase wearable_readings.
  2. Dashboard: 7-day KPI cards for steps, heart rate, sleep, calories,
                blood oxygen, and HRV.

Export instructions shown inline so users know where to find the export.
"""

import streamlit as st

from auth.session_guard import require_auth
from db.audit_logger import log_action, WEARABLE_UPLOAD
from patient.validator import validate_wearable_upload
from wearable.apple_health_parser import get_kpis, parse_export, save_to_supabase

st.set_page_config(page_title="Wearable Data", page_icon="⌚", layout="wide")

session = require_auth()
user_id = session.user_id

st.title("⌚ Apple Watch Data")
st.caption("Import your Apple Health export to see 7-day wellness metrics.")
st.divider()

# ── Upload section ─────────────────────────────────────────────────────────────
with st.expander("📤 Import Apple Health Export", expanded=True):
    st.markdown(
        "**How to export from your iPhone:**\n"
        "1. Open the **Health** app\n"
        "2. Tap your profile photo (top right)\n"
        "3. Scroll down → **Export All Health Data**\n"
        "4. Share the ZIP file here\n"
    )

    uploaded = st.file_uploader(
        "Upload export.zip or export.xml",
        type=["zip", "xml"],
        help="Apple Health export. ZIP files include export.xml inside. Max 200 MB.",
    )

    upload_btn = st.button("Import Data", use_container_width=True, type="primary")

    if upload_btn:
        if not uploaded:
            st.error("Please select your Apple Health export file first.")
        else:
            errors = validate_wearable_upload(
                filename        = uploaded.name,
                file_size_bytes = uploaded.size,
            )
            if errors:
                st.error("Please fix the following:")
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

                        status_box.update(label="Import complete!", state="complete")
                        log_action(WEARABLE_UPLOAD, user_id=user_id, resource=uploaded.name)
                        st.success(
                            f"Imported {count} daily records across "
                            f"{len({r['metric_type'] for r in rows})} metric types."
                        )
                        st.rerun()   # refresh KPI dashboard below

                    except Exception as exc:
                        status_box.update(label="Import failed", state="error")
                        st.error(f"Import failed: {exc}")

st.divider()

# ── KPI Dashboard ──────────────────────────────────────────────────────────────
st.subheader("7-Day Wellness Summary")

kpis = get_kpis(user_id, days=7)

if not kpis:
    st.info("No wearable data yet. Import your Apple Health export above to see your metrics.")
else:
    # Row 1: Steps, Heart Rate, Sleep
    col1, col2, col3 = st.columns(3)

    with col1:
        if "steps" in kpis:
            d = kpis["steps"]
            st.metric(
                label="Avg Daily Steps",
                value=f"{d['avg']:,.0f}",
                help=f"Range: {d['min']:,.0f} – {d['max']:,.0f} over {d['days']} days",
            )
            # Colour the goal indicator
            pct = d["avg"] / 10000 * 100
            if pct >= 100:
                st.success(f"✓ Goal met ({pct:.0f}% of 10,000)")
            elif pct >= 70:
                st.warning(f"{pct:.0f}% of 10,000 step goal")
            else:
                st.error(f"{pct:.0f}% of 10,000 step goal")
        else:
            st.metric("Avg Daily Steps", "—")
            st.caption("No step data")

    with col2:
        if "heart_rate" in kpis:
            d = kpis["heart_rate"]
            st.metric(
                label="Avg Heart Rate",
                value=f"{d['avg']:.0f} bpm",
                help=f"Range: {d['min']:.0f} – {d['max']:.0f} bpm",
            )
            if d["avg"] < 60:
                st.info("Below typical resting range (60–100 bpm)")
            elif d["avg"] <= 100:
                st.success("Within normal resting range")
            else:
                st.warning("Above typical resting range")
        else:
            st.metric("Avg Heart Rate", "—")
            st.caption("No heart rate data")

    with col3:
        if "sleep" in kpis:
            d = kpis["sleep"]
            st.metric(
                label="Avg Sleep",
                value=f"{d['avg']:.1f} hrs",
                help=f"Range: {d['min']:.1f} – {d['max']:.1f} hrs",
            )
            deficit = max(0, 8.0 - d["avg"])
            if deficit < 0.5:
                st.success("Meeting sleep recommendation (8 hrs)")
            elif deficit < 1.5:
                st.warning(f"Sleep deficit: {deficit:.1f} hrs/night")
            else:
                st.error(f"Significant sleep deficit: {deficit:.1f} hrs/night")
        else:
            st.metric("Avg Sleep", "—")
            st.caption("Requires Apple Watch with Sleep Focus enabled")

    # Row 2: Calories, Blood Oxygen, HRV
    col4, col5, col6 = st.columns(3)

    with col4:
        if "calories" in kpis:
            d = kpis["calories"]
            st.metric(
                label="Avg Active Calories",
                value=f"{d['avg']:.0f} kcal",
                help=f"Active calories above resting metabolic rate",
            )
        else:
            st.metric("Avg Active Calories", "—")

    with col5:
        if "blood_oxygen" in kpis:
            d = kpis["blood_oxygen"]
            st.metric(
                label="Avg Blood Oxygen",
                value=f"{d['avg']:.1f}%",
                help="Normal SpO2: 95–100%. Requires Apple Watch Series 6+",
            )
            if d["avg"] < 95:
                st.error("Below normal (< 95%). Consider consulting a doctor.")
            else:
                st.success("Normal range (≥ 95%)")
        else:
            st.metric("Avg Blood Oxygen", "—")
            st.caption("Requires Apple Watch Series 6+")

    with col6:
        if "hrv" in kpis:
            d = kpis["hrv"]
            st.metric(
                label="Avg HRV (SDNN)",
                value=f"{d['avg']:.0f} ms",
                help="Higher HRV indicates better recovery and cardiovascular fitness",
            )
        else:
            st.metric("Avg HRV", "—")
            st.caption("Wear Apple Watch during sleep for HRV data")

    st.caption(
        "Data shown is a 7-day average from your Apple Watch. "
        "For clinical use, consult your healthcare provider."
    )


# ── Sidebar nav ───────────────────────────────────────────────────────────────
with st.sidebar:
    st.write(f"Logged in as **{session.full_name}**")
    if st.button("Sign Out", use_container_width=True):
        from auth.auth_manager import sign_out
        sign_out()
        st.switch_page("pages/1_login.py")
