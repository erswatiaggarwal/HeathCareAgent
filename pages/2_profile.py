"""
Patient profile page — health baseline data entry with live BMI calculation.

Form fields: name (required), DOB (required), gender (required),
             height cm (required), weight kg (required),
             blood type (optional), emergency contact (optional).

BMI is auto-calculated from height + weight as the user types — never entered
manually. This prevents stale or tampered BMI values reaching the database.

Validation runs on submit and shows ALL errors at once so the user can fix
everything in one pass.
"""

import streamlit as st
from datetime import date

from auth.session_guard import require_auth
from db.audit_logger import log_action, PROFILE_VIEW, PROFILE_UPDATE
from patient.bmi_calculator import bmi_category, bmi_color, calculate_bmi
from patient.profile_store import load_profile, save_profile
from patient.validator import validate_profile

st.set_page_config(page_title="My Profile", page_icon="👤", layout="centered")

session = require_auth()
user_id = session.user_id

log_action(PROFILE_VIEW, user_id=user_id)

# ── Load existing profile (pre-fill form on return visits) ────────────────────
existing = load_profile(user_id)

st.title("👤 My Health Profile")
st.caption("Your baseline health information. Required fields are marked with *.")
st.divider()

# ── Live BMI preview — updates as height/weight sliders change ────────────────
# We use session_state keys to read slider values before form submission.
def _live_bmi() -> None:
    h = st.session_state.get("height_slider", 165.0)
    w = st.session_state.get("weight_slider",  65.0)
    try:
        bmi  = calculate_bmi(h, w)
        cat  = bmi_category(bmi)
        col  = bmi_color(bmi)
        st.session_state["live_bmi"]     = bmi
        st.session_state["live_bmi_cat"] = cat
        st.session_state["live_bmi_col"] = col
    except ValueError:
        pass


# ── Profile form ──────────────────────────────────────────────────────────────
with st.form("profile_form"):

    # Personal info
    st.subheader("Personal Information")
    col1, col2 = st.columns(2)

    with col1:
        name = st.text_input(
            "Full name *",
            value=(existing or {}).get("name", ""),
            placeholder="Jane Smith",
        )

    with col2:
        dob_default = None
        if existing and existing.get("date_of_birth"):
            try:
                dob_default = date.fromisoformat(existing["date_of_birth"])
            except ValueError:
                pass
        dob = st.date_input(
            "Date of birth *",
            value=dob_default,
            min_value=date(1900, 1, 1),
            max_value=date.today(),
            format="YYYY-MM-DD",
        )

    gender = st.selectbox(
        "Gender *",
        options=["", "Male", "Female", "Non-binary", "Prefer not to say"],
        index=0
        if not existing
        else (
            ["", "Male", "Female", "Non-binary", "Prefer not to say"].index(
                existing.get("gender", "")
            )
            if existing.get("gender", "") in ["", "Male", "Female", "Non-binary", "Prefer not to say"]
            else 0
        ),
    )

    st.divider()

    # Measurements
    st.subheader("Measurements")
    col3, col4 = st.columns(2)

    with col3:
        height_cm = st.number_input(
            "Height (cm) *",
            min_value=50.0,
            max_value=250.0,
            value=float((existing or {}).get("height_cm", 165.0)),
            step=0.5,
            format="%.1f",
            key="height_slider",
            on_change=_live_bmi,
        )

    with col4:
        weight_kg = st.number_input(
            "Weight (kg) *",
            min_value=1.0,
            max_value=300.0,
            value=float((existing or {}).get("weight_kg", 65.0)),
            step=0.5,
            format="%.1f",
            key="weight_slider",
            on_change=_live_bmi,
        )

    st.divider()

    # Optional fields
    st.subheader("Additional Information (optional)")
    col5, col6 = st.columns(2)

    with col5:
        blood_type = st.selectbox(
            "Blood type",
            options=["", "A+", "A−", "B+", "B−", "AB+", "AB−", "O+", "O−", "Unknown"],
            index=0
            if not existing
            else (
                ["", "A+", "A−", "B+", "B−", "AB+", "AB−", "O+", "O−", "Unknown"].index(
                    existing.get("blood_type", "")
                )
                if existing.get("blood_type", "") in ["", "A+", "A−", "B+", "B−", "AB+", "AB−", "O+", "O−", "Unknown"]
                else 0
            ),
        )

    with col6:
        emergency_contact = st.text_input(
            "Emergency contact",
            value=(existing or {}).get("emergency_contact", ""),
            placeholder="Name — phone number",
        )

    # Save button
    st.divider()
    save_btn = st.form_submit_button("Save Profile", use_container_width=True, type="primary")


# ── Live BMI display (outside form so it updates without submit) ───────────────
bmi_col1, bmi_col2 = st.columns([1, 3])
with bmi_col1:
    try:
        bmi = calculate_bmi(
            st.session_state.get("height_slider", height_cm),
            st.session_state.get("weight_slider", weight_kg),
        )
        cat = bmi_category(bmi)
        st.metric("BMI", bmi)
        st.caption(f"Category: **:{bmi_color(bmi)}[{cat}]**")
    except ValueError:
        st.metric("BMI", "—")


# ── Form submission ────────────────────────────────────────────────────────────
if save_btn:
    form_data = {
        "name":              name,
        "date_of_birth":     dob.isoformat() if dob else "",
        "gender":            gender,
        "height_cm":         height_cm,
        "weight_kg":         weight_kg,
        "blood_type":        blood_type or None,
        "emergency_contact": emergency_contact or None,
    }

    errors = validate_profile(form_data)

    if errors:
        st.error("Please fix the following before saving:")
        for e in errors:
            st.warning(f"• {e}")
    else:
        with st.spinner("Saving profile…"):
            save_profile(user_id, form_data)

        log_action(PROFILE_UPDATE, user_id=user_id)
        st.success("Profile saved successfully.")
        st.balloons()


# ── Sidebar nav ───────────────────────────────────────────────────────────────
with st.sidebar:
    st.write(f"Logged in as **{session.full_name}**")
    if st.button("Sign Out", use_container_width=True):
        from auth.auth_manager import sign_out
        sign_out()
        st.switch_page("pages/1_login.py")
