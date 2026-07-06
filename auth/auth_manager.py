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

from db.supabase_client import get_client, get_service_client, set_auth_session
from db.audit_logger import log_action, LOGIN, LOGOUT

load_dotenv()

SESSION_KEY = "auth_session"   # key inside st.session_state

# Internal email domain — never a real address, never receives email.
# Supabase requires an email as the auth identifier even for username/password
# accounts. We generate one deterministically from the username so sign-in works.
_INTERNAL_EMAIL_DOMAIN = "hca-user.app"


@dataclass
class AuthSession:
    """Everything downstream pages need to know about the logged-in user."""
    user_id: str
    username: str
    full_name: str
    access_token: str
    refresh_token: str


def _to_auth_email(username: str) -> str:
    """Convert a username to the internal Supabase auth email. Never sent to anyone."""
    clean = username.strip().lower().replace(" ", "_")
    return f"{clean}@{_INTERNAL_EMAIL_DOMAIN}"


# ── Username / Password ────────────────────────────────────────────────────────

def sign_in_email(username: str, password: str) -> tuple[AuthSession | None, str]:
    """
    Sign in with username and password. No email ever sent.
    Converts username → internal email for Supabase Auth, which the user never sees.
    """
    try:
        sb = get_client()
        resp = sb.auth.sign_in_with_password({
            "email": _to_auth_email(username),
            "password": password,
        })
        session = _build_session(resp)
        log_action(LOGIN, user_id=session.user_id, resource="username")
        return session, ""
    except Exception as exc:
        err = str(exc)
        if "Invalid login credentials" in err:
            return None, "Incorrect username or password. Please try again."
        return None, f"Login failed: {err}"


def sign_up_email(username: str, password: str, full_name: str) -> tuple[AuthSession | None, str]:
    """
    Register with username + password — zero emails sent at any point.

    Uses admin.create_user() with a generated internal email address and
    email_confirm=True. The internal email (@hca-user.app) is never visible
    to the user and never receives any mail — it exists only as the Supabase
    auth identifier. Completely bypasses the 3-emails/hour free-tier rate limit.
    """
    try:
        internal_email = _to_auth_email(username)
        admin_sb = get_service_client()
        admin_sb.auth.admin.create_user({
            "email": internal_email,
            "password": password,
            "email_confirm": True,
            "user_metadata": {"full_name": full_name, "username": username},
        })

        # Sign in immediately to obtain a live session with tokens.
        sb = get_client()
        resp = sb.auth.sign_in_with_password({
            "email": internal_email,
            "password": password,
        })
        session = _build_session(resp)
        log_action(LOGIN, user_id=session.user_id, resource="sign_up")
        return session, ""

    except Exception as exc:
        err = str(exc)
        if "already registered" in err.lower() or "User already registered" in err:
            return None, "That username is already taken. Please choose a different one."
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
    user             = resp.user
    supabase_session = resp.session
    meta             = (user.user_metadata or {}) if user else {}
    # username stored in metadata; fall back to the local part of the internal email
    username = (
        meta.get("username")
        or (user.email.split("@")[0] if user and user.email else "user")
    )
    full_name = (
        meta.get("full_name")
        or meta.get("name")
        or username
    )
    return AuthSession(
        user_id       = user.id,
        username      = username,
        full_name     = full_name,
        access_token  = supabase_session.access_token,
        refresh_token = supabase_session.refresh_token,
    )
