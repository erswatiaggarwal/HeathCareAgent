"""
HeathCareAgent — main Streamlit entry point.

This file is the root of the multipage app. Its job is:
  1. Load environment variables.
  2. Restore any existing Supabase session from st.session_state
     (Streamlit reruns the whole script on navigation — the session must be
     re-hydrated on each rerun so Supabase RLS sees the right user).
  3. Redirect unauthenticated visitors to the login page.
  4. Show the navigation sidebar with page links.

Page routing is handled by Streamlit's multipage convention:
  pages/1_login.py       → /login
  pages/2_profile.py     → /profile
  pages/3_documents.py   → /documents
  pages/4_wearable.py    → /wearable
  pages/5_verification.py → /verification
  pages/6_wellness.py    → /wellness   (Wellness Agent)
  pages/7_analysis.py   → /analysis  (Clinician Dashboard)
  pages/8_chat.py       → /chat       (Health Chatbot)
"""

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

st.set_page_config(
    page_title="HeathCareAgent",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Re-hydrate Supabase session on every rerun ────────────────────────────────
# Streamlit clears module-level state on rerun. The Supabase client singleton
# survives (via lru_cache) but the JWT session inside it does not — we must
# call set_session() again so RLS policies know who the current user is.
from auth.auth_manager import get_session
from db.supabase_client import set_auth_session

_session = get_session()
if _session:
    try:
        set_auth_session(_session.access_token, _session.refresh_token)
    except Exception:
        # Expired tokens — clear session and redirect to login
        st.session_state.clear()
        st.switch_page("pages/1_login.py")

# ── Redirect unauthenticated users to login ───────────────────────────────────
if not _session:
    st.switch_page("pages/1_login.py")

# ── Sidebar navigation (shown only when authenticated) ───────────────────────
with st.sidebar:
    st.title("🏥 HeathCareAgent")
    st.caption(f"Hello, **{_session.full_name}**")
    st.divider()

    st.page_link("pages/2_profile.py",      label="👤 My Profile",        icon="👤")
    st.page_link("pages/3_documents.py",   label="📄 Health Documents",  icon="📄")
    st.page_link("pages/4_wearable.py",    label="⌚ Wearable Data",     icon="⌚")
    st.page_link("pages/5_verification.py", label="✅ Verify & Proceed",  icon="✅")
    st.page_link("pages/6_wellness.py",    label="💚 Wellness Check-In", icon="💚")
    st.page_link("pages/7_analysis.py",    label="🧠 AI Analysis",       icon="🧠")
    st.page_link("pages/8_chat.py",        label="💬 Health Chat",       icon="💬")

    st.divider()
    if st.button("Sign Out", use_container_width=True):
        from auth.auth_manager import sign_out
        sign_out()
        st.switch_page("pages/1_login.py")

# ── Default content when landing on the root URL ─────────────────────────────
st.title("🏥 Welcome to HeathCareAgent")
st.write(
    "Use the sidebar to navigate to your profile, health documents, or wearable data."
)

col1, col2, col3 = st.columns(3)
with col1:
    if st.button("👤 My Profile", use_container_width=True):
        st.switch_page("pages/2_profile.py")
with col2:
    if st.button("📄 Health Documents", use_container_width=True):
        st.switch_page("pages/3_documents.py")
with col3:
    if st.button("⌚ Wearable Data", use_container_width=True):
        st.switch_page("pages/4_wearable.py")
