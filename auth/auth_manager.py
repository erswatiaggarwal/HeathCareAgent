"""
Authentication manager — wraps Supabase Auth for both email/password and Google OAuth.

Why Supabase Auth instead of streamlit-authenticator + authlib:
  - One SDK handles both login methods with a single JWT token model.
  - No users.yaml file on disk (credentials stored securely in Supabase).
  - Tokens (access + refresh) stored in st.session_state and restored on every
    page load, so RLS policies on the DB always know who the current user is.

Google OAuth flow in Streamlit:
  1. get_google_oauth_url() returns a Supabase-generated consent URL.
  2. Page renders an st.link_button pointing at that URL.
  3. Google redirects back to OAUTH_REDIRECT_URI (the Streamlit app URL).
  4. Streamlit reads st.query_params for the auth tokens Supabase appended.
  5. handle_oauth_callback() picks those up and stores the session.
"""

import os
from dataclasses import dataclass

import streamlit as st
from dotenv import load_dotenv

from db.supabase_client import get_client, set_auth_session
from db.audit_logger import log_action, LOGIN, LOGOUT

load_dotenv()

SESSION_KEY = "auth_session"   # key inside st.session_state


@dataclass
class AuthSession:
    """Everything downstream pages need to know about the logged-in user."""
    user_id: str
    email: str
    full_name: str
    access_token: str
    refresh_token: str


# ── Email / Password ───────────────────────────────────────────────────────────

def sign_in_email(email: str, password: str) -> tuple[AuthSession | None, str]:
    """
    Sign in with email and password.

    Returns (session, error_message). On success error_message is "".
    On failure session is None and error_message describes the problem.
    """
    try:
        sb = get_client()
        resp = sb.auth.sign_in_with_password({"email": email, "password": password})
        session = _build_session(resp)
        log_action(LOGIN, user_id=session.user_id, resource="email")
        return session, ""
    except Exception as exc:
        err = str(exc)
        # Supabase returns "Invalid login credentials" for wrong password — keep the
        # message user-friendly without leaking whether the email exists.
        if "Invalid login credentials" in err:
            return None, "Incorrect email or password. Please try again."
        return None, f"Login failed: {err}"


def sign_up_email(email: str, password: str, full_name: str) -> tuple[AuthSession | None, str]:
    """
    Register a new account with email and password.
    Supabase sends a confirmation email; the user must verify before logging in.
    """
    try:
        sb = get_client()
        resp = sb.auth.sign_up({
            "email": email,
            "password": password,
            "options": {"data": {"full_name": full_name}},
        })
        if resp.user and not resp.session:
            # Supabase requires email confirmation before a session is issued.
            return None, "CONFIRM_EMAIL"
        session = _build_session(resp)
        log_action(LOGIN, user_id=session.user_id, resource="sign_up")
        return session, ""
    except Exception as exc:
        err = str(exc)
        if "already registered" in err.lower():
            return None, "An account with this email already exists. Try logging in."
        return None, f"Registration failed: {err}"


# ── Google OAuth ───────────────────────────────────────────────────────────────

def get_google_oauth_url() -> str:
    """
    Generate the Google OAuth consent URL via Supabase.
    The user is redirected here when they click "Sign in with Google".
    After consent, Google redirects back to OAUTH_REDIRECT_URI with tokens.
    """
    sb = get_client()
    redirect = os.getenv("OAUTH_REDIRECT_URI", "http://localhost:8501")
    resp = sb.auth.sign_in_with_oauth({
        "provider": "google",
        "options": {"redirect_to": redirect},
    })
    return resp.url


def handle_oauth_callback() -> AuthSession | None:
    """
    After Google redirects back, Supabase appends access_token and refresh_token
    to the URL. Read them from st.query_params and restore the session.

    Returns the AuthSession if tokens are present, None otherwise.
    """
    params = st.query_params
    access_token  = params.get("access_token")
    refresh_token = params.get("refresh_token")

    if not access_token or not refresh_token:
        return None

    try:
        sb = get_client()
        resp = sb.auth.set_session(access_token, refresh_token)
        session = _build_session(resp)
        log_action(LOGIN, user_id=session.user_id, resource="google_oauth")
        # Clear tokens from the URL so they don't linger in browser history.
        st.query_params.clear()
        return session
    except Exception:
        return None


# ── Session helpers ────────────────────────────────────────────────────────────

def store_session(session: AuthSession) -> None:
    """Persist session to st.session_state so it survives page navigation."""
    st.session_state[SESSION_KEY] = session
    # Restore session on the Supabase client so RLS sees the right user_id.
    set_auth_session(session.access_token, session.refresh_token)


def get_session() -> AuthSession | None:
    """Return the active session, or None if not logged in."""
    return st.session_state.get(SESSION_KEY)


def sign_out() -> None:
    """Sign out: clear Supabase session and wipe st.session_state."""
    session = get_session()
    if session:
        log_action(LOGOUT, user_id=session.user_id)
    try:
        get_client().auth.sign_out()
    except Exception:
        pass
    st.session_state.clear()


def is_authenticated() -> bool:
    return get_session() is not None


# ── Internal helpers ───────────────────────────────────────────────────────────

def _build_session(resp) -> AuthSession:
    """Convert a raw Supabase auth response into our AuthSession dataclass."""
    user     = resp.user
    supabase_session = resp.session
    meta     = (user.user_metadata or {}) if user else {}
    name     = (
        meta.get("full_name")
        or meta.get("name")
        or (user.email.split("@")[0] if user and user.email else "User")
    )
    return AuthSession(
        user_id       = user.id,
        email         = user.email or "",
        full_name     = name,
        access_token  = supabase_session.access_token,
        refresh_token = supabase_session.refresh_token,
    )
