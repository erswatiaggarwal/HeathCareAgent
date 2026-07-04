"""
Login page — email/password form + Google OAuth button.

This is the entry point for unauthenticated users. On successful login, session
tokens are stored in st.session_state and the user is redirected to their profile.

Two auth paths:
  1. Email/password: calls Supabase Auth sign_in_with_password.
  2. Google OAuth:   generates a Supabase OAuth URL, user clicks it, Google
                     redirects back to this app, session_guard.py handles the
                     token exchange on the next render.
"""

import streamlit as st
from dotenv import load_dotenv

from auth.auth_manager import (
    get_google_oauth_url,
    get_session,
    handle_oauth_callback,
    sign_in_email,
    sign_up_email,
    store_session,
)

load_dotenv()

st.set_page_config(page_title="HeathCare — Login", page_icon="🏥", layout="centered")

# ── Handle Google OAuth redirect (tokens arrive in URL query params) ───────────
if "access_token" in st.query_params:
    oauth_session = handle_oauth_callback()
    if oauth_session:
        store_session(oauth_session)
        st.switch_page("pages/2_profile.py")

# ── Already authenticated — skip the login form ───────────────────────────────
if get_session():
    st.switch_page("pages/2_profile.py")

# ── Page layout ───────────────────────────────────────────────────────────────
st.title("🏥 HeathCareAgent")
st.caption("Your AI-powered personal health assistant")
st.divider()

tab_login, tab_register = st.tabs(["Sign In", "Create Account"])

# ── Tab 1: Sign In ─────────────────────────────────────────────────────────────
with tab_login:
    st.subheader("Sign in to your account")

    with st.form("login_form"):
        email    = st.text_input("Email address", placeholder="you@example.com")
        password = st.text_input("Password", type="password")
        submit   = st.form_submit_button("Sign In", use_container_width=True, type="primary")

    if submit:
        if not email or not password:
            st.error("Please enter both email and password.")
        else:
            with st.spinner("Signing in…"):
                session, error = sign_in_email(email, password)

            if error:
                st.error(error)
            else:
                store_session(session)
                st.success(f"Welcome back, {session.full_name}!")
                st.switch_page("pages/2_profile.py")

    st.divider()

    # Google OAuth button — only show if client ID is configured
    try:
        oauth_url = get_google_oauth_url()
        st.link_button(
            "Sign in with Google",
            url=oauth_url,
            use_container_width=True,
        )
    except Exception:
        # Google OAuth not configured — show informational note instead of error
        st.caption("Google Sign-In requires GOOGLE_CLIENT_ID in .env")


# ── Tab 2: Create Account ──────────────────────────────────────────────────────
with tab_register:
    st.subheader("Create a new account")
    st.caption(
        "You'll receive a confirmation email. Click the link to verify your address "
        "before signing in."
    )

    with st.form("register_form"):
        reg_name     = st.text_input("Full name", placeholder="Jane Smith")
        reg_email    = st.text_input("Email address", placeholder="jane@example.com")
        reg_password = st.text_input(
            "Password",
            type="password",
            help="Minimum 6 characters.",
        )
        reg_confirm  = st.text_input("Confirm password", type="password")
        reg_submit   = st.form_submit_button("Create Account", use_container_width=True, type="primary")

    if reg_submit:
        errors = []
        if not reg_name.strip():
            errors.append("Full name is required.")
        if not reg_email.strip():
            errors.append("Email address is required.")
        if len(reg_password) < 6:
            errors.append("Password must be at least 6 characters.")
        if reg_password != reg_confirm:
            errors.append("Passwords do not match.")

        if errors:
            for e in errors:
                st.warning(f"• {e}")
        else:
            with st.spinner("Creating account…"):
                session, result = sign_up_email(reg_email, reg_password, reg_name)

            if result == "CONFIRM_EMAIL":
                st.success(
                    f"Account created! Check {reg_email} for a confirmation link, "
                    "then sign in above."
                )
            elif result:
                st.error(result)
            elif session:
                store_session(session)
                st.success(f"Welcome, {session.full_name}!")
                st.switch_page("pages/2_profile.py")
