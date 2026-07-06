"""
Tests for notifications/alert_manager.py

Covers:
  - Returns sent=False, red_count=0 when no red metrics
  - Returns sent=False when notification_email absent
  - Returns sent=False when RESEND_API_KEY not set
  - Calls send_health_alert when all guards pass
  - Sets st.session_state["alert_sent_this_session"] on success
  - Returns already_sent_this_session when guard fires
  - Returns send_failed when email_sender returns False
  - red_count is correctly populated from eval_result

All tests mock streamlit session_state and the email sender — no real emails sent.
"""

import pytest
from unittest.mock import patch, MagicMock
from dataclasses import dataclass, field

from notifications.alert_manager import check_and_alert, AlertResult


# ── Minimal stubs ─────────────────────────────────────────────────────────────

def _make_eval(red: int = 0, yellow: int = 0, green: int = 0):
    """Build a minimal EvaluationResult stub with the given status counts."""
    metrics = (
        [_metric("red")]    * red +
        [_metric("yellow")] * yellow +
        [_metric("green")]  * green
    )
    result = MagicMock()
    result.metrics = metrics
    result.cvd_risk = None
    result.thyroid_risk = None
    return result


def _metric(status: str):
    m = MagicMock()
    m.status       = status
    m.marker_name  = f"Test Metric ({status})"
    m.status_label = {"red": "High Risk", "yellow": "Borderline", "green": "Normal"}[status]
    m.guideline    = "Test Guideline"
    return m


def _make_snapshot(notification_email: str | None = "user@example.com", name: str = "Alice"):
    s = MagicMock()
    s.profile = {"name": name, "notification_email": notification_email}
    return s


def _make_health_report():
    r = MagicMock()
    r.error         = None
    r.summary       = "Test summary."
    r.urgent_alerts = ["LDL is high."]
    r.recommendations = ["Reduce saturated fat."]
    r.disclaimer    = "Not medical advice."
    return r


# ── Guard: no red metrics ─────────────────────────────────────────────────────

class TestNoRedMetrics:
    def test_returns_not_sent_when_all_green(self):
        with patch("streamlit.session_state", {}):
            result = check_and_alert(
                user_id="u1",
                snapshot=_make_snapshot(),
                eval_result=_make_eval(green=3),
                health_report=_make_health_report(),
            )
        assert result.sent is False
        assert result.red_count == 0
        assert result.error == "no_red_metrics"

    def test_red_count_is_zero_in_result(self):
        with patch("streamlit.session_state", {}):
            result = check_and_alert("u1", _make_snapshot(), _make_eval(yellow=2), _make_health_report())
        assert result.red_count == 0


# ── Guard: no notification email ──────────────────────────────────────────────

class TestNoNotificationEmail:
    def test_no_email_returns_not_sent(self):
        with patch("streamlit.session_state", {}):
            result = check_and_alert(
                "u1",
                _make_snapshot(notification_email=None),
                _make_eval(red=1),
                _make_health_report(),
            )
        assert result.sent is False
        assert result.error == "no_notification_email"

    def test_empty_string_email_returns_not_sent(self):
        with patch("streamlit.session_state", {}):
            result = check_and_alert(
                "u1",
                _make_snapshot(notification_email=""),
                _make_eval(red=1),
                _make_health_report(),
            )
        assert result.sent is False
        assert result.error == "no_notification_email"


# ── Guard: no API key ─────────────────────────────────────────────────────────

class TestNoApiKey:
    def test_missing_resend_key_returns_not_sent(self):
        with patch("streamlit.session_state", {}), \
             patch.dict("os.environ", {}, clear=True):
            result = check_and_alert(
                "u1", _make_snapshot(), _make_eval(red=1), _make_health_report()
            )
        assert result.sent is False
        assert result.error == "no_api_key"


# ── Guard: already sent this session ─────────────────────────────────────────

class TestAlreadySentThisSession:
    def test_returns_already_sent_when_guard_set(self):
        session = {"alert_sent_this_session": True}
        with patch("streamlit.session_state", session), \
             patch.dict("os.environ", {"RESEND_API_KEY": "key"}):
            result = check_and_alert(
                "u1", _make_snapshot(), _make_eval(red=1), _make_health_report()
            )
        assert result.sent is True
        assert result.error == "already_sent_this_session"
        assert result.recipient == "user@example.com"


# ── Successful send ───────────────────────────────────────────────────────────

class TestSuccessfulSend:
    def test_calls_send_health_alert_when_all_guards_pass(self):
        session = {}
        with patch("streamlit.session_state", session), \
             patch.dict("os.environ", {"RESEND_API_KEY": "key"}), \
             patch("notifications.alert_manager.send_health_alert", return_value=True) as mock_send:
            result = check_and_alert(
                "u1", _make_snapshot(), _make_eval(red=2), _make_health_report()
            )
        assert result.sent is True
        assert result.red_count == 2
        assert result.recipient == "user@example.com"
        mock_send.assert_called_once()

    def test_sets_session_state_on_success(self):
        session = {}
        with patch("streamlit.session_state", session), \
             patch.dict("os.environ", {"RESEND_API_KEY": "key"}), \
             patch("notifications.alert_manager.send_health_alert", return_value=True):
            check_and_alert(
                "u1", _make_snapshot(), _make_eval(red=1), _make_health_report()
            )
        assert session.get("alert_sent_this_session") is True

    def test_red_count_populated_correctly(self):
        session = {}
        with patch("streamlit.session_state", session), \
             patch.dict("os.environ", {"RESEND_API_KEY": "key"}), \
             patch("notifications.alert_manager.send_health_alert", return_value=True):
            result = check_and_alert(
                "u1", _make_snapshot(), _make_eval(red=3, yellow=1, green=2), _make_health_report()
            )
        assert result.red_count == 3


# ── Send failure ──────────────────────────────────────────────────────────────

class TestSendFailure:
    def test_returns_send_failed_when_sender_returns_false(self):
        session = {}
        with patch("streamlit.session_state", session), \
             patch.dict("os.environ", {"RESEND_API_KEY": "key"}), \
             patch("notifications.alert_manager.send_health_alert", return_value=False):
            result = check_and_alert(
                "u1", _make_snapshot(), _make_eval(red=1), _make_health_report()
            )
        assert result.sent is False
        assert result.error == "send_failed"

    def test_session_state_not_set_on_failure(self):
        session = {}
        with patch("streamlit.session_state", session), \
             patch.dict("os.environ", {"RESEND_API_KEY": "key"}), \
             patch("notifications.alert_manager.send_health_alert", return_value=False):
            check_and_alert(
                "u1", _make_snapshot(), _make_eval(red=1), _make_health_report()
            )
        assert session.get("alert_sent_this_session") is not True
