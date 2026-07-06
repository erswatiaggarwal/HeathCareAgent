"""
Tests for clinician/provider_navigator.py

Covers:
  - get_provider_info returns None when all fields empty / None
  - get_provider_info returns dict when any field is set
  - get_provider_info strips whitespace from values
  - send_report_to_provider calls Resend with expected subject + attachment
  - send_report_to_provider returns False (never raises) on Resend exception
  - send_report_to_provider returns False when RESEND_API_KEY not set
  - CC email is included when provided
"""

import pytest
from unittest.mock import patch, MagicMock

from clinician.provider_navigator import get_provider_info, send_report_to_provider


# ── Helpers ───────────────────────────────────────────────────────────────────

def _eval_result(red: int = 1):
    er = MagicMock()
    er.metrics = [
        MagicMock(status="red", marker_name="LDL Cholesterol", value=162.0,
                  unit="mg/dL", status_label="High Risk", guideline="AHA/ACC 2023")
    ] * red
    return er


def _health_report():
    r = MagicMock()
    r.error       = None
    r.summary     = "LDL is elevated."
    r.recommendations = ["Reduce saturated fat."]
    return r


# ── get_provider_info ─────────────────────────────────────────────────────────

class TestGetProviderInfo:
    def test_returns_none_when_all_fields_empty(self):
        profile = {"provider_name": "", "provider_phone": "",
                   "provider_email": "", "provider_scheduling_url": ""}
        assert get_provider_info(profile) is None

    def test_returns_none_when_all_fields_none(self):
        profile = {}
        assert get_provider_info(profile) is None

    def test_returns_dict_when_name_set(self):
        profile = {"provider_name": "Dr. Smith"}
        result = get_provider_info(profile)
        assert result is not None
        assert result["name"] == "Dr. Smith"

    def test_returns_dict_when_only_phone_set(self):
        profile = {"provider_phone": "+1 555 123 4567"}
        result = get_provider_info(profile)
        assert result is not None
        assert result["phone"] == "+1 555 123 4567"

    def test_returns_dict_when_only_email_set(self):
        profile = {"provider_email": "dr@clinic.com"}
        result = get_provider_info(profile)
        assert result is not None
        assert result["email"] == "dr@clinic.com"

    def test_returns_dict_when_only_url_set(self):
        profile = {"provider_scheduling_url": "https://clinic.com/book"}
        result = get_provider_info(profile)
        assert result is not None
        assert result["scheduling_url"] == "https://clinic.com/book"

    def test_strips_whitespace_from_values(self):
        profile = {"provider_name": "  Dr. Jones  ", "provider_phone": "  "}
        result = get_provider_info(profile)
        assert result is not None
        assert result["name"] == "Dr. Jones"
        assert result["phone"] == ""

    def test_all_four_fields_returned(self):
        profile = {
            "provider_name":            "Dr. Adams",
            "provider_phone":           "+1 800 000 0000",
            "provider_email":           "dr.adams@clinic.com",
            "provider_scheduling_url":  "https://clinic.com/schedule",
        }
        result = get_provider_info(profile)
        assert result is not None
        assert set(result.keys()) == {"name", "phone", "email", "scheduling_url"}


# ── send_report_to_provider ───────────────────────────────────────────────────

class TestSendReportToProvider:
    def _base_call(self, mock_send=None, cc_email=None):
        return send_report_to_provider(
            provider_email="dr@clinic.com",
            patient_name="Alice Test",
            provider_name="Dr. Smith",
            eval_result=_eval_result(),
            health_report=_health_report(),
            pdf_bytes=b"%PDF-1.4 test content",
            cc_email=cc_email,
        )

    def test_returns_false_when_no_api_key(self):
        with patch.dict("os.environ", {}, clear=True):
            result = self._base_call()
        assert result is False

    @patch("resend.Emails.send")
    def test_returns_true_on_success(self, mock_send):
        mock_send.return_value = {"id": "abc123"}
        with patch.dict("os.environ", {"RESEND_API_KEY": "fake-key"}):
            result = self._base_call()
        assert result is True

    @patch("resend.Emails.send")
    def test_send_called_with_provider_email(self, mock_send):
        mock_send.return_value = {}
        with patch.dict("os.environ", {"RESEND_API_KEY": "fake-key"}):
            self._base_call()
        call_params = mock_send.call_args[0][0]
        assert "dr@clinic.com" in call_params["to"]

    @patch("resend.Emails.send")
    def test_subject_contains_patient_name(self, mock_send):
        mock_send.return_value = {}
        with patch.dict("os.environ", {"RESEND_API_KEY": "fake-key"}):
            self._base_call()
        call_params = mock_send.call_args[0][0]
        assert "Alice Test" in call_params["subject"]

    @patch("resend.Emails.send")
    def test_pdf_attachment_included(self, mock_send):
        mock_send.return_value = {}
        with patch.dict("os.environ", {"RESEND_API_KEY": "fake-key"}):
            self._base_call()
        call_params = mock_send.call_args[0][0]
        attachments = call_params.get("attachments", [])
        assert len(attachments) == 1
        assert attachments[0]["filename"].endswith(".pdf")

    @patch("resend.Emails.send")
    def test_cc_included_when_provided(self, mock_send):
        mock_send.return_value = {}
        with patch.dict("os.environ", {"RESEND_API_KEY": "fake-key"}):
            self._base_call(cc_email="patient@example.com")
        call_params = mock_send.call_args[0][0]
        assert "patient@example.com" in call_params.get("cc", [])

    @patch("resend.Emails.send")
    def test_no_cc_key_when_cc_none(self, mock_send):
        mock_send.return_value = {}
        with patch.dict("os.environ", {"RESEND_API_KEY": "fake-key"}):
            self._base_call(cc_email=None)
        call_params = mock_send.call_args[0][0]
        assert "cc" not in call_params

    @patch("resend.Emails.send", side_effect=RuntimeError("network error"))
    def test_returns_false_on_exception(self, mock_send):
        with patch.dict("os.environ", {"RESEND_API_KEY": "fake-key"}):
            result = self._base_call()
        assert result is False

    @patch("resend.Emails.send", side_effect=RuntimeError("network error"))
    def test_does_not_raise_on_exception(self, mock_send):
        with patch.dict("os.environ", {"RESEND_API_KEY": "fake-key"}):
            try:
                send_report_to_provider(
                    "dr@clinic.com", "Alice", "Dr. Smith",
                    _eval_result(), _health_report(), b"pdf", None
                )
            except Exception as e:
                pytest.fail(f"send_report_to_provider raised unexpectedly: {e}")
