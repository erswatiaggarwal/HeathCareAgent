"""
Unit tests for db/audit_logger.py.

Covers:
  - log_action() calls Supabase insert with correct fields (action, user_id, resource)
  - log_action() silently swallows exceptions — never raises
  - log_action() passes ip_hash (not raw IP) when ip is provided
  - log_action() passes ip_hash=None when ip is not provided
  - _hash_ip() returns a 64-character hex string
  - _hash_ip() is deterministic (same input → same hash)
  - _hash_ip() differs for different IPs
  - All action constants are defined as non-empty strings
"""

import pytest
from unittest.mock import patch, MagicMock

from db.audit_logger import (
    log_action,
    _hash_ip,
    LOGIN, LOGOUT,
    PROFILE_VIEW, PROFILE_UPDATE,
    PDF_UPLOAD, PDF_DELETE,
    RAG_QUERY,
    WEARABLE_UPLOAD,
    VERIFICATION_CHECK,
    CLINICIAN_ANALYSIS,
    EMAIL_ALERT_SENT,
    REPORT_SHARED_WITH_PROVIDER,
)


# ── _hash_ip ───────────────────────────────────────────────────────────────────

class TestHashIp:
    def test_returns_64_char_hex(self):
        result = _hash_ip("192.168.1.1")
        assert len(result) == 64
        assert all(c in "0123456789abcdef" for c in result)

    def test_deterministic(self):
        assert _hash_ip("10.0.0.1") == _hash_ip("10.0.0.1")

    def test_different_ips_differ(self):
        assert _hash_ip("192.168.0.1") != _hash_ip("192.168.0.2")

    def test_empty_string_hashes(self):
        result = _hash_ip("")
        assert len(result) == 64


# ── log_action ─────────────────────────────────────────────────────────────────

class TestLogAction:
    def _mock_service_client(self):
        sb = MagicMock()
        sb.table.return_value.insert.return_value.execute.return_value = MagicMock()
        return sb

    @patch("db.audit_logger.get_service_client")
    def test_calls_insert_with_action(self, mock_client):
        sb = self._mock_service_client()
        mock_client.return_value = sb
        log_action(LOGIN, user_id="u1")
        insert_arg = sb.table.return_value.insert.call_args[0][0]
        assert insert_arg["action"] == LOGIN

    @patch("db.audit_logger.get_service_client")
    def test_includes_user_id(self, mock_client):
        sb = self._mock_service_client()
        mock_client.return_value = sb
        log_action(PROFILE_VIEW, user_id="user-abc")
        insert_arg = sb.table.return_value.insert.call_args[0][0]
        assert insert_arg["user_id"] == "user-abc"

    @patch("db.audit_logger.get_service_client")
    def test_includes_resource(self, mock_client):
        sb = self._mock_service_client()
        mock_client.return_value = sb
        log_action(PDF_UPLOAD, user_id="u1", resource="doc-123")
        insert_arg = sb.table.return_value.insert.call_args[0][0]
        assert insert_arg["resource"] == "doc-123"

    @patch("db.audit_logger.get_service_client")
    def test_ip_hash_stored_not_raw_ip(self, mock_client):
        sb = self._mock_service_client()
        mock_client.return_value = sb
        raw_ip = "203.0.113.42"
        log_action(LOGIN, user_id="u1", ip=raw_ip)
        insert_arg = sb.table.return_value.insert.call_args[0][0]
        assert insert_arg["ip_hash"] != raw_ip
        assert insert_arg["ip_hash"] == _hash_ip(raw_ip)

    @patch("db.audit_logger.get_service_client")
    def test_ip_hash_none_when_no_ip(self, mock_client):
        sb = self._mock_service_client()
        mock_client.return_value = sb
        log_action(LOGIN, user_id="u1")
        insert_arg = sb.table.return_value.insert.call_args[0][0]
        assert insert_arg["ip_hash"] is None

    @patch("db.audit_logger.get_service_client")
    def test_uses_audit_log_table(self, mock_client):
        sb = self._mock_service_client()
        mock_client.return_value = sb
        log_action(VERIFICATION_CHECK, user_id="u1")
        sb.table.assert_called_with("audit_log")

    @patch("db.audit_logger.get_service_client")
    def test_timestamp_is_set(self, mock_client):
        sb = self._mock_service_client()
        mock_client.return_value = sb
        log_action(CLINICIAN_ANALYSIS, user_id="u1")
        insert_arg = sb.table.return_value.insert.call_args[0][0]
        assert "timestamp" in insert_arg
        assert insert_arg["timestamp"]

    @patch("db.audit_logger.get_service_client", side_effect=RuntimeError("DB down"))
    def test_silently_swallows_exception(self, mock_client):
        try:
            log_action(LOGIN, user_id="u1")
        except Exception as e:
            pytest.fail(f"log_action raised unexpectedly: {e}")

    @patch("db.audit_logger.get_service_client")
    def test_silently_swallows_insert_exception(self, mock_client):
        sb = MagicMock()
        sb.table.return_value.insert.side_effect = RuntimeError("insert failed")
        mock_client.return_value = sb
        try:
            log_action(EMAIL_ALERT_SENT, user_id="u1")
        except Exception as e:
            pytest.fail(f"log_action raised unexpectedly: {e}")


# ── Constants ──────────────────────────────────────────────────────────────────

class TestActionConstants:
    def test_all_constants_are_non_empty_strings(self):
        constants = [
            LOGIN, LOGOUT, PROFILE_VIEW, PROFILE_UPDATE,
            PDF_UPLOAD, PDF_DELETE, RAG_QUERY, WEARABLE_UPLOAD,
            VERIFICATION_CHECK, CLINICIAN_ANALYSIS,
            EMAIL_ALERT_SENT, REPORT_SHARED_WITH_PROVIDER,
        ]
        for c in constants:
            assert isinstance(c, str)
            assert len(c) > 0

    def test_constants_are_unique(self):
        constants = [
            LOGIN, LOGOUT, PROFILE_VIEW, PROFILE_UPDATE,
            PDF_UPLOAD, PDF_DELETE, RAG_QUERY, WEARABLE_UPLOAD,
            VERIFICATION_CHECK, CLINICIAN_ANALYSIS,
            EMAIL_ALERT_SENT, REPORT_SHARED_WITH_PROVIDER,
        ]
        assert len(set(constants)) == len(constants)

    def test_report_shared_constant_defined(self):
        assert REPORT_SHARED_WITH_PROVIDER == "REPORT_SHARED_WITH_PROVIDER"

    def test_email_alert_constant_defined(self):
        assert EMAIL_ALERT_SENT == "EMAIL_ALERT_SENT"
