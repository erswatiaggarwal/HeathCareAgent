"""
Singleton Supabase client.

Why a singleton: supabase-py creates a connection pool on init. Creating a new
client on every Streamlit rerun (Streamlit reruns the whole script on each widget
interaction) would open hundreds of idle connections within minutes.

Usage in Streamlit pages:
    from db.supabase_client import get_client
    sb = get_client()
    sb.table("patients").select("*").execute()

Usage in tests: patch get_client() with a MagicMock — no real Supabase needed.
"""

import os
from functools import lru_cache

from dotenv import load_dotenv
from supabase import Client, create_client

load_dotenv()


@lru_cache(maxsize=1)
def get_client() -> Client:
    """Return the singleton Supabase client. Raises on missing env vars."""
    url = os.getenv("SUPABASE_URL", "").strip()
    key = os.getenv("SUPABASE_ANON_KEY", "").strip()

    if not url or not key:
        raise EnvironmentError(
            "SUPABASE_URL and SUPABASE_ANON_KEY must be set in your .env file. "
            "Copy .env.example to .env and fill in your Supabase project credentials."
        )

    return create_client(url, key)


def get_service_client() -> Client:
    """
    Return a client authenticated with the service role key.
    Use ONLY for admin operations (schema init, audit log writes).
    Never expose this client or its key to browser-facing code.
    """
    url = os.getenv("SUPABASE_URL", "").strip()
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()

    if not url or not key:
        raise EnvironmentError(
            "SUPABASE_SERVICE_ROLE_KEY must be set for admin operations."
        )

    return create_client(url, key)


def set_auth_session(access_token: str, refresh_token: str) -> None:
    """
    Restore a user's auth session on the Supabase client.
    Call this on every page load after reading tokens from st.session_state
    so that RLS policies recognise the current user.
    """
    client = get_client()
    client.auth.set_session(access_token, refresh_token)
