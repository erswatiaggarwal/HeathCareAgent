"""
Session guard — enforces authentication and session timeout on every page.

Why we need this: Streamlit has no built-in session expiry. A patient who leaves
their laptop unlocked stays authenticated indefinitely, exposing their health data
to anyone who walks by. The 30-minute inactivity timeout mitigates this.

Usage at the top of every page:
    from auth.session_guard import require_auth
    session = require_auth()   # redirects to login and st.stop() if not authenticated
    # ... rest of page code uses session.user_id etc.
"""

import os
from datetime import datetime, timezone, timedelta

import streamlit as st
from dotenv import load_dotenv

from auth.auth_manager import get_session, sign_out, is_authenticated

load_dotenv()

_TIMEOUT_KEY     = "last_activity_ts"
_TIMEOUT_MINUTES = int(os.getenv("SESSION_TIMEOUT_MINUTES", "30"))


def require_auth():
    """
    Gate for every protected page.

    1. Checks if the user is authenticated.
    2. Checks if the session has been idle longer than SESSION_TIMEOUT_MINUTES.
    3. If either check fails: clears session, shows a message, redirects to login.
    4. If authenticated and active: refreshes the last-activity timestamp and
       returns the AuthSession object.

    Call this as the first statement in every page that requires login.
    """
    # Check for OAuth callback tokens in URL params first
    # (handles the Google redirect before the session is in session_state)
    _try_oauth_callback()

    if not is_authenticated():
        _redirect_to_login("Please log in to continue.")

    # Session timeout check
    if _is_session_expired():
        sign_out()
        _redirect_to_login(
            f"Your session expired after {_TIMEOUT_MINUTES} minutes of inactivity. "
            "Please log in again."
        )

    # Refresh last-activity timestamp on every page load
    st.session_state[_TIMEOUT_KEY] = datetime.now(timezone.utc).isoformat()

    return get_session()


def _is_session_expired() -> bool:
    """True if the session has been idle for longer than the timeout threshold."""
    last_ts = st.session_state.get(_TIMEOUT_KEY)
    if last_ts is None:
        # First page load after login — not expired yet
        return False
    last_dt = datetime.fromisoformat(last_ts)
    elapsed = datetime.now(timezone.utc) - last_dt
    return elapsed > timedelta(minutes=_TIMEOUT_MINUTES)


def _try_oauth_callback() -> None:
    """
    If Google OAuth just redirected back, tokens are in the URL.
    Import lazily to avoid circular import (auth_manager imports session_guard
    indirectly through pages).
    """
    from auth.auth_manager import handle_oauth_callback, store_session
    if "access_token" in st.query_params:
        session = handle_oauth_callback()
        if session:
            store_session(session)
            st.session_state[_TIMEOUT_KEY] = datetime.now(timezone.utc).isoformat()


def _redirect_to_login(message: str) -> None:
    """Show message, switch to login page, and halt execution of the current page."""
    st.warning(message)
    st.switch_page("pages/1_login.py")
    st.stop()
