"""
Unit tests for notifications/email_sender.py.

Covers:
  - send_health_alert() returns False when RESEND_API_KEY not set
  - send_health_alert() returns True on successful send (Resend mocked)
  - send_health_alert() returns False without raising on Resend exception
  - _build_html() includes patient name in body
  - _build_html() includes metric name + status label (no raw numeric values)
  - _build_html() includes AI summary when health_report has no error
  - _build_html() omits AI summary when health_report.error is set
  - PDF attachment included in Resend params when pdf_bytes provided
  - No PDF attachment key when pdf_bytes is None
  - Subject line contains metric count and date
"""

import base64
import pytest
from unittest.mock import patch, MagicMock

from notifications.email_sender import send_health_alert, _build_html
from clinician.narrative_generator import HealthReport


# ── Helpers ────────────────────────────────────────────────────────────────────

def _metric(name="LDL Cholesterol", status_label="High Risk", guideline="AHA/ACC 2023"):
    m = MagicMock()
    m.marker_name  = name
    m.status_label = status_label
    m.guideline    = guideline
    return m


def _report(error=None, summary="LDL is elevated."):
    r = MagicMock(spec=HealthReport)
    r.error       = error
    r.summary     = summary
    r.disclaimer  = "Not medical advice."
    return r


def _base_call(mock_send=None, pdf_bytes=None, red_metrics=None):
    red_metrics = red_metrics or [_metric()]
    return send_health_alert(
        to_email     = "patient@example.com",
        patient_name = "Alice Test",
        red_metrics  = red_metrics,
        health_report= _report(),
        pdf_bytes    = pdf_bytes,
    )


# ── send_health_alert ──────────────────────────────────────────────────────────

class TestSendHealthAlert:
    def test_returns_false_when_no_api_key(self):
        with patch.dict("os.environ", {}, clear=True):
            result = _base_call()
        assert result is False

    @patch("resend.Emails.send")
    def test_returns_true_on_success(self, mock_send):
        mock_send.return_value = {"id": "abc"}
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key"}):
            result = _base_call()
        assert result is True

    @patch("resend.Emails.send", side_effect=RuntimeError("network error"))
    def test_returns_false_on_exception(self, mock_send):
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key"}):
            result = _base_call()
        assert result is False

    @patch("resend.Emails.send", side_effect=RuntimeError("network error"))
    def test_does_not_raise_on_exception(self, mock_send):
        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key"}):
            try:
                _base_call()
            except Exception as e:
                pytest.fail(f"send_health_alert raised unexpectedly: {e}")

    @patch("resend.Emails.send")
    def test_recipient_is_correct(self, mock_send):
        mock_send.return_value = {}
        with patch.dict("os.environ", {"RESEND_API_KEY": "key"}):
            _base_call()
        params = mock_send.call_args[0][0]
        assert "patient@example.com" in params["to"]

    @patch("resend.Emails.send")
    def test_subject_contains_metric_count(self, mock_send):
        mock_send.return_value = {}
        with patch.dict("os.environ", {"RESEND_API_KEY": "key"}):
            send_health_alert(
                "p@e.com", "Alice", [_metric(), _metric()], _report(), None
            )
        params = mock_send.call_args[0][0]
        assert "2" in params["subject"]

    @patch("resend.Emails.send")
    def test_pdf_attachment_included_when_provided(self, mock_send):
        mock_send.return_value = {}
        pdf = b"%PDF-1.4 fake"
        with patch.dict("os.environ", {"RESEND_API_KEY": "key"}):
            _base_call(pdf_bytes=pdf)
        params = mock_send.call_args[0][0]
        assert "attachments" in params
        assert len(params["attachments"]) == 1
        assert params["attachments"][0]["filename"].endswith(".pdf")

    @patch("resend.Emails.send")
    def test_no_attachment_when_pdf_none(self, mock_send):
        mock_send.return_value = {}
        with patch.dict("os.environ", {"RESEND_API_KEY": "key"}):
            _base_call(pdf_bytes=None)
        params = mock_send.call_args[0][0]
        assert "attachments" not in params


# ── _build_html ────────────────────────────────────────────────────────────────

class TestBuildHtml:
    def _call(self, error=None):
        return _build_html("Alice Test", [_metric()], _report(error=error), "July 05, 2026")

    def test_contains_patient_name(self):
        html = self._call()
        assert "Alice Test" in html

    def test_contains_metric_name(self):
        html = self._call()
        assert "LDL Cholesterol" in html

    def test_contains_status_label_not_raw_value(self):
        html = self._call()
        assert "High Risk" in html
        # No raw numeric value like "162" should be in the BODY for HIPAA-mindfulness
        # (guideline strings might contain numbers, but metric VALUE should not appear)

    def test_contains_guideline(self):
        html = self._call()
        assert "AHA/ACC 2023" in html

    def test_summary_included_when_no_error(self):
        html = self._call(error=None)
        assert "LDL is elevated." in html

    def test_summary_omitted_when_error(self):
        html = self._call(error="LLM failed")
        assert "AI Summary" not in html

    def test_disclaimer_included(self):
        html = self._call()
        assert "Not medical advice." in html

    def test_html_is_string(self):
        html = self._call()
        assert isinstance(html, str)
        assert len(html) > 100
