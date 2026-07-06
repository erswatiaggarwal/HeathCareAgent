"""
Unit tests for auth/auth_manager.py.

Covers the pure-logic functions without requiring a live Supabase connection.
External calls (Supabase auth, audit_logger) are mocked at the boundary.

Test coverage:
  - _to_auth_email: username normalisation
  - _build_session: AuthSession construction from mock response
  - sign_in_email: success, wrong-password error, generic error
  - sign_up_email: success, duplicate-username error, generic error
  - is_authenticated: True/False based on session state
  - sign_out: clears session state
"""

import pytest
from unittest.mock import MagicMock, patch


# ── Helpers ────────────────────────────────────────────────────────────────────

def _mock_supabase_response(user_id="uid-123", email="alice@hca-user.app",
                             username="alice", full_name="Alice Example",
                             access_token="tok_access", refresh_token="tok_refresh"):
    """Build a minimal mock that matches the Supabase auth response shape."""
    user = MagicMock()
    user.id    = user_id
    user.email = email
    user.user_metadata = {"username": username, "full_name": full_name}

    session = MagicMock()
    session.access_token  = access_token
    session.refresh_token = refresh_token

    resp = MagicMock()
    resp.user    = user
    resp.session = session
    return resp


# ── _to_auth_email ─────────────────────────────────────────────────────────────

class TestToAuthEmail:
    """_to_auth_email is a pure function — no mocking needed."""

    def _call(self, username):
        from auth.auth_manager import _to_auth_email
        return _to_auth_email(username)

    def test_simple_username(self):
        assert self._call("alice") == "alice@hca-user.app"

    def test_uppercase_lowercased(self):
        assert self._call("Alice") == "alice@hca-user.app"

    def test_mixed_case_lowercased(self):
        assert self._call("AliceSmith") == "alicesmith@hca-user.app"

    def test_spaces_replaced_with_underscore(self):
        assert self._call("alice smith") == "alice_smith@hca-user.app"

    def test_leading_trailing_whitespace_stripped(self):
        assert self._call("  alice  ") == "alice@hca-user.app"

    def test_already_lowercase_unchanged(self):
        assert self._call("bob") == "bob@hca-user.app"

    def test_domain_is_always_hca_user_app(self):
        result = self._call("anyone")
        assert result.endswith("@hca-user.app")


# ── _build_session ─────────────────────────────────────────────────────────────

class TestBuildSession:
    """_build_session converts a raw Supabase response into an AuthSession."""

    def _call(self, resp):
        from auth.auth_manager import _build_session
        return _build_session(resp)

    def test_returns_auth_session_with_correct_fields(self):
        from auth.auth_manager import AuthSession
        resp = _mock_supabase_response(
            user_id="uid-999", username="bob", full_name="Bob Builder",
            access_token="acc", refresh_token="ref"
        )
        session = self._call(resp)
        assert isinstance(session, AuthSession)
        assert session.user_id       == "uid-999"
        assert session.username      == "bob"
        assert session.full_name     == "Bob Builder"
        assert session.access_token  == "acc"
        assert session.refresh_token == "ref"

    def test_username_falls_back_to_email_local_part(self):
        """If metadata has no 'username' key, fall back to email local part."""
        resp = _mock_supabase_response(email="carol@hca-user.app")
        resp.user.user_metadata = {}           # no username in metadata
        session = self._call(resp)
        assert session.username == "carol"

    def test_full_name_falls_back_to_name_key(self):
        resp = _mock_supabase_response()
        resp.user.user_metadata = {"username": "dave", "name": "Dave Full"}
        session = self._call(resp)
        assert session.full_name == "Dave Full"

    def test_full_name_falls_back_to_username_when_both_missing(self):
        resp = _mock_supabase_response()
        resp.user.user_metadata = {"username": "eve"}
        session = self._call(resp)
        assert session.full_name == "eve"


# ── sign_in_email ──────────────────────────────────────────────────────────────

class TestSignInEmail:

    @patch("auth.auth_manager.log_action")
    @patch("auth.auth_manager.get_client")
    def test_successful_sign_in_returns_session(self, mock_get_client, mock_log):
        mock_sb = MagicMock()
        mock_sb.auth.sign_in_with_password.return_value = _mock_supabase_response()
        mock_get_client.return_value = mock_sb

        from auth.auth_manager import sign_in_email
        session, err = sign_in_email("alice", "correct-password")

        assert err == ""
        assert session is not None
        assert session.username == "alice"

    @patch("auth.auth_manager.log_action")
    @patch("auth.auth_manager.get_client")
    def test_wrong_password_returns_friendly_message(self, mock_get_client, mock_log):
        mock_sb = MagicMock()
        mock_sb.auth.sign_in_with_password.side_effect = Exception(
            "Invalid login credentials"
        )
        mock_get_client.return_value = mock_sb

        from auth.auth_manager import sign_in_email
        session, err = sign_in_email("alice", "wrong")

        assert session is None
        assert "Incorrect username or password" in err

    @patch("auth.auth_manager.log_action")
    @patch("auth.auth_manager.get_client")
    def test_other_error_returns_login_failed_prefix(self, mock_get_client, mock_log):
        mock_sb = MagicMock()
        mock_sb.auth.sign_in_with_password.side_effect = Exception("network timeout")
        mock_get_client.return_value = mock_sb

        from auth.auth_manager import sign_in_email
        session, err = sign_in_email("alice", "pass")

        assert session is None
        assert "Login failed" in err

    @patch("auth.auth_manager.log_action")
    @patch("auth.auth_manager.get_client")
    def test_internal_email_is_constructed_from_username(self, mock_get_client, mock_log):
        """Verify sign_in calls Supabase with the internal @hca-user.app email."""
        mock_sb = MagicMock()
        mock_sb.auth.sign_in_with_password.return_value = _mock_supabase_response()
        mock_get_client.return_value = mock_sb

        from auth.auth_manager import sign_in_email
        sign_in_email("ALICE", "pass")

        called_with = mock_sb.auth.sign_in_with_password.call_args[0][0]
        assert called_with["email"] == "alice@hca-user.app"


# ── sign_up_email ──────────────────────────────────────────────────────────────

class TestSignUpEmail:

    @patch("auth.auth_manager.log_action")
    @patch("auth.auth_manager.get_client")
    @patch("auth.auth_manager.get_service_client")
    def test_successful_registration_returns_session(
        self, mock_service, mock_get_client, mock_log
    ):
        mock_admin = MagicMock()
        mock_service.return_value = mock_admin

        mock_sb = MagicMock()
        mock_sb.auth.sign_in_with_password.return_value = _mock_supabase_response(
            username="newuser", full_name="New User"
        )
        mock_get_client.return_value = mock_sb

        from auth.auth_manager import sign_up_email
        session, err = sign_up_email("newuser", "SecurePass1!", "New User")

        assert err == ""
        assert session is not None
        mock_admin.auth.admin.create_user.assert_called_once()

    @patch("auth.auth_manager.log_action")
    @patch("auth.auth_manager.get_service_client")
    def test_duplicate_username_returns_friendly_message(self, mock_service, mock_log):
        mock_admin = MagicMock()
        mock_admin.auth.admin.create_user.side_effect = Exception(
            "User already registered"
        )
        mock_service.return_value = mock_admin

        from auth.auth_manager import sign_up_email
        session, err = sign_up_email("existing", "pass", "Someone")

        assert session is None
        assert "already taken" in err

    @patch("auth.auth_manager.log_action")
    @patch("auth.auth_manager.get_service_client")
    def test_generic_error_returns_registration_failed(self, mock_service, mock_log):
        mock_admin = MagicMock()
        mock_admin.auth.admin.create_user.side_effect = Exception("DB connection error")
        mock_service.return_value = mock_admin

        from auth.auth_manager import sign_up_email
        session, err = sign_up_email("user", "pass", "Name")

        assert session is None
        assert "Registration failed" in err

    @patch("auth.auth_manager.log_action")
    @patch("auth.auth_manager.get_client")
    @patch("auth.auth_manager.get_service_client")
    def test_create_user_called_with_email_confirm_true(
        self, mock_service, mock_get_client, mock_log
    ):
        """email_confirm=True is critical — without it the user can't log in."""
        mock_admin = MagicMock()
        mock_service.return_value = mock_admin

        mock_sb = MagicMock()
        mock_sb.auth.sign_in_with_password.return_value = _mock_supabase_response()
        mock_get_client.return_value = mock_sb

        from auth.auth_manager import sign_up_email
        sign_up_email("frank", "pass", "Frank")

        call_kwargs = mock_admin.auth.admin.create_user.call_args[0][0]
        assert call_kwargs.get("email_confirm") is True


# ── is_authenticated ───────────────────────────────────────────────────────────

class TestIsAuthenticated:

    @patch("auth.auth_manager.st")
    def test_false_when_no_session(self, mock_st):
        mock_st.session_state = {}
        from auth.auth_manager import is_authenticated
        assert is_authenticated() is False

    @patch("auth.auth_manager.st")
    def test_true_when_session_exists(self, mock_st):
        from auth.auth_manager import AuthSession, SESSION_KEY
        mock_st.session_state = {
            SESSION_KEY: AuthSession(
                user_id="u1", username="g", full_name="G",
                access_token="a", refresh_token="r"
            )
        }
        from auth.auth_manager import is_authenticated
        assert is_authenticated() is True
