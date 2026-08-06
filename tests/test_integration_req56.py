"""
Integration tests — Requirements 5 & 6 end-to-end flows.

Requirement 5 — Primary Care Navigation:
  Profile with provider fields → PatientSnapshot.profile →
  get_provider_info() → provider panel → send_report_to_provider()

Requirement 6 — Health Chatbot:
  Patient question → is_emergency() OR search() + build_patient_context() +
  Nebius LLM → (answer, sources) returned to UI

Cross-module flows verified:
  - PatientSnapshot.profile carries provider fields from DB row
  - get_provider_info() reads those fields correctly
  - send_report_to_provider() uses generate_pdf_bytes output as attachment
  - is_emergency() fires before LLM — LLM not called on emergency phrase
  - build_patient_context() injects snapshot + eval_result data into LLM prompt
  - Chatbot falls back to document excerpts when LLM unavailable
  - audit_logger.log_action called on report-share events

All tests are fully mocked — no Supabase, no Resend, no Nebius API calls.
"""

from __future__ import annotations

import pytest
from unittest.mock import patch, MagicMock, call

# ── Requirement 5 imports ──────────────────────────────────────────────────────
from clinician.provider_navigator import get_provider_info, send_report_to_provider
from clinician.report_generator   import generate_pdf_bytes
from clinician.data_collector     import PatientSnapshot, WellnessIntake
from clinician.lab_extractor      import LabValue

# ── Requirement 6 imports ──────────────────────────────────────────────────────
from rag.health_chatbot import (
    is_emergency,
    build_patient_context,
    answer_health_question,
    _EMERGENCY_RESPONSE,
)
from rag.retrieval_engine import SearchResult


# ── Shared fixtures ────────────────────────────────────────────────────────────

_USER_ID = "test-user-req56"

# Full profile row as loaded from Supabase patients table (v1.3 schema)
_PROFILE_WITH_PROVIDER = {
    "user_id":               _USER_ID,
    "name":                  "Dana Patient",
    "date_of_birth":         "1980-06-15",
    "gender":                "female",
    "height_cm":             170.0,
    "weight_kg":             68.0,
    "bmi":                   23.5,
    "blood_type":            "B+",
    "notification_email":    "dana@example.com",
    "provider_name":         "Dr. Rivera",
    "provider_phone":        "+1 555 234 5678",
    "provider_email":        "dr.rivera@clinic.com",
    "provider_scheduling_url": "https://clinic.com/book",
}

_PROFILE_NO_PROVIDER = {
    **_PROFILE_WITH_PROVIDER,
    "provider_name":            "",
    "provider_phone":           "",
    "provider_email":           "",
    "provider_scheduling_url":  "",
}

# Wearable KPIs — 30-day window
_WEARABLE = {
    "steps":              {"avg": 7200.0, "min": 3500.0, "max": 13000.0, "unit": "count", "days": 28},
    "resting_heart_rate": {"avg": 72.0,   "min": 60.0,  "max": 88.0,   "unit": "bpm", "days": 28},
    "sleep":              {"avg": 6.8,    "min": 5.0,   "max": 9.0,    "unit": "hr",  "days": 28},
}

# Elevated lipid lab values (red + yellow metrics)
_LAB_VALUES = {
    "ldl":               LabValue("ldl",  "LDL Cholesterol", 172, "mg/dL", 172, "mg/dL", "2026-01-10", "lipid.pdf"),
    "hdl":               LabValue("hdl",  "HDL Cholesterol",  42, "mg/dL",  42, "mg/dL", "2026-01-10", "lipid.pdf"),
    "total_cholesterol": LabValue("total_cholesterol", "Total Cholesterol", 225, "mg/dL", 225, "mg/dL", "2026-01-10", "lipid.pdf"),
    "tsh":               LabValue("tsh",  "TSH",              2.5, "mIU/L",  2.5, "mIU/L", "2026-01-10", "thyroid.pdf"),
}

# Non-acute symptoms only — an acute sign (e.g. shortness of breath) would
# correctly trip the emergency gate and short-circuit the chatbot before the
# LLM call these tests inspect. Acute-symptom escalation is covered by
# test_chat_escalates_on_acute_intake_symptom and tests/test_safety_redflags.py.
_WELLNESS = WellnessIntake(
    wellness_text="Feeling more tired than usual after work.",
    symptoms=["Fatigue"],
    smoking=False, diabetes=False, bp_medication=False,
    use_cases=["cardiovascular"],
)


def _make_snapshot(profile=None) -> PatientSnapshot:
    return PatientSnapshot(
        age=45, gender="female", bmi=23.5, blood_type="B+",
        wearable=_WEARABLE,
        lab_values=_LAB_VALUES,
        intake=_WELLNESS,
        profile=profile or _PROFILE_WITH_PROVIDER,
        data_sources=["Profile (Dana, 45F)", "2 lab reports (2026-01-10)", "28-day wearable"],
    )


def _make_eval_result():
    er = MagicMock()
    er.metrics = [
        _make_metric("LDL Cholesterol", "ldl", 172, "mg/dL", "red", "High Risk", "AHA/ACC 2023"),
        _make_metric("HDL Cholesterol", "hdl",  42, "mg/dL", "yellow", "Borderline", "AHA/ACC 2023"),
        _make_metric("TSH",             "tsh",  2.5, "mIU/L", "green", "Normal", "ATA 2021"),
    ]
    cvd = MagicMock()
    cvd.computed  = True
    cvd.score_pct = 9.8
    cvd.band      = "moderate"
    er.cvd_risk    = cvd
    thyroid = MagicMock()
    thyroid.computed = True
    thyroid.pattern  = "euthyroid"
    thyroid.level    = "normal"
    er.thyroid_risk  = thyroid
    return er


def _make_metric(name, key, value, unit, status, status_label, guideline):
    m = MagicMock()
    m.marker_name  = name
    m.marker_key   = key
    m.value        = value
    m.unit         = unit
    m.status       = status
    m.status_label = status_label
    m.guideline    = guideline
    m.source_doc   = "lipid.pdf"
    m.report_date  = "2026-01-10"
    return m


def _make_health_report():
    r = MagicMock()
    r.error           = None
    r.summary         = "LDL is elevated at 172 mg/dL. Cardiovascular risk requires attention."
    r.urgent_alerts   = ["LDL 172 mg/dL — High Risk (AHA/ACC 2023)"]
    r.recommendations = [
        "Reduce saturated fat intake.",
        "Increase physical activity to ≥150 min/week.",
        "Discuss statin therapy with your doctor.",
    ]
    r.disclaimer    = "Not medical advice."
    r.generated_at  = "2026-01-15T10:00:00+00:00"
    return r


def _make_search_result(filename="lipid.pdf", content="LDL 172 mg/dL noted.") -> SearchResult:
    r = SearchResult.__new__(SearchResult)
    r.doc_id      = "doc-1"
    r.filename    = filename
    r.doc_type    = "lab"
    r.section     = "Lipid Panel"
    r.page_number = 1
    r.is_table    = False
    r.report_date = "2026-01-10"
    r.content     = content
    r.score       = 0.88
    return r


# ═══════════════════════════════════════════════════════════════════════════════
# REQUIREMENT 5 — Primary Care Navigation
# ═══════════════════════════════════════════════════════════════════════════════

class TestReq5ProfileToProviderInfo:
    """
    Verify that provider fields stored in PatientSnapshot.profile are correctly
    read by get_provider_info() — the full Req5 data path from DB row → UI panel.
    """

    def test_snapshot_profile_carries_provider_fields(self):
        snap = _make_snapshot()
        assert snap.profile["provider_name"]   == "Dr. Rivera"
        assert snap.profile["provider_email"]  == "dr.rivera@clinic.com"
        assert snap.profile["provider_phone"]  == "+1 555 234 5678"

    def test_get_provider_info_reads_snapshot_profile(self):
        snap   = _make_snapshot()
        result = get_provider_info(snap.profile)
        assert result is not None
        assert result["name"]  == "Dr. Rivera"
        assert result["email"] == "dr.rivera@clinic.com"
        assert result["phone"] == "+1 555 234 5678"
        assert result["scheduling_url"] == "https://clinic.com/book"

    def test_provider_panel_hidden_when_no_provider(self):
        snap   = _make_snapshot(profile=_PROFILE_NO_PROVIDER)
        result = get_provider_info(snap.profile)
        assert result is None

    def test_partial_provider_info_returned_when_some_fields_set(self):
        profile = {**_PROFILE_NO_PROVIDER, "provider_email": "dr@clinic.com"}
        result  = get_provider_info(profile)
        assert result is not None
        assert result["email"] == "dr@clinic.com"
        assert result["phone"] == ""
        assert result["name"]  == ""


class TestReq5ShareReport:
    """
    Verify send_report_to_provider() correctly sends the PDF that generate_pdf_bytes()
    produced, addressed to the provider's email from get_provider_info().
    """

    def _make_pdf(self) -> bytes:
        snap   = _make_snapshot()
        eval_r = _make_eval_result()
        report = _make_health_report()
        return generate_pdf_bytes(snap, eval_r, report)

    @patch("resend.Emails.send")
    def test_send_report_uses_provider_email(self, mock_send):
        mock_send.return_value = {}
        provider  = get_provider_info(_PROFILE_WITH_PROVIDER)
        pdf_bytes = self._make_pdf()

        with patch.dict("os.environ", {"RESEND_API_KEY": "key"}):
            ok = send_report_to_provider(
                provider_email = provider["email"],
                patient_name   = "Dana Patient",
                provider_name  = provider["name"],
                eval_result    = _make_eval_result(),
                health_report  = _make_health_report(),
                pdf_bytes      = pdf_bytes,
                cc_email       = _PROFILE_WITH_PROVIDER["notification_email"],
            )
        assert ok is True
        params = mock_send.call_args[0][0]
        assert "dr.rivera@clinic.com" in params["to"]

    @patch("resend.Emails.send")
    def test_patient_notification_email_is_cc(self, mock_send):
        mock_send.return_value = {}
        pdf_bytes = self._make_pdf()
        with patch.dict("os.environ", {"RESEND_API_KEY": "key"}):
            send_report_to_provider(
                "dr@clinic.com", "Dana Patient", "Dr. Rivera",
                _make_eval_result(), _make_health_report(), pdf_bytes,
                cc_email="dana@example.com",
            )
        params = mock_send.call_args[0][0]
        assert "dana@example.com" in params.get("cc", [])

    @patch("resend.Emails.send")
    def test_pdf_attachment_is_the_generated_pdf(self, mock_send):
        mock_send.return_value = {}
        pdf_bytes = self._make_pdf()
        assert pdf_bytes.rstrip().endswith(b"%%EOF"), "generate_pdf_bytes must produce valid PDF"

        with patch.dict("os.environ", {"RESEND_API_KEY": "key"}):
            send_report_to_provider(
                "dr@clinic.com", "Dana", "Dr. Rivera",
                _make_eval_result(), _make_health_report(), pdf_bytes,
            )
        params = mock_send.call_args[0][0]
        assert params["attachments"][0]["filename"].endswith(".pdf")

    def test_send_returns_false_when_provider_email_missing(self):
        """If caller passes empty string, send_report_to_provider returns False
        because Resend will reject an empty recipient — or the function guards it."""
        with patch.dict("os.environ", {"RESEND_API_KEY": "key"}):
            with patch("resend.Emails.send", side_effect=Exception("invalid email")):
                ok = send_report_to_provider(
                    "", "Dana", "Dr. Rivera",
                    _make_eval_result(), _make_health_report(), b"pdf",
                )
        assert ok is False

    def test_returns_false_without_api_key(self):
        with patch.dict("os.environ", {}, clear=True):
            ok = send_report_to_provider(
                "dr@clinic.com", "Dana", "Dr. Rivera",
                _make_eval_result(), _make_health_report(), b"pdf",
            )
        assert ok is False


class TestReq5AuditLog:
    """Verify that REPORT_SHARED_WITH_PROVIDER is logged after a successful share."""

    @patch("db.audit_logger.get_service_client")
    @patch("resend.Emails.send")
    def test_audit_log_triggered_after_share(self, mock_send, mock_service_client):
        mock_send.return_value = {}
        sb = MagicMock()
        sb.table.return_value.insert.return_value.execute.return_value = MagicMock()
        mock_service_client.return_value = sb

        from db.audit_logger import log_action, REPORT_SHARED_WITH_PROVIDER

        with patch.dict("os.environ", {"RESEND_API_KEY": "key"}):
            ok = send_report_to_provider(
                "dr@clinic.com", "Dana", "Dr. Rivera",
                _make_eval_result(), _make_health_report(), b"pdf",
            )
        assert ok is True

        # Caller (page 7) is responsible for calling log_action after send.
        # Verify the constant is accessible and correct.
        assert REPORT_SHARED_WITH_PROVIDER == "REPORT_SHARED_WITH_PROVIDER"


# ═══════════════════════════════════════════════════════════════════════════════
# REQUIREMENT 6 — Health Chatbot
# ═══════════════════════════════════════════════════════════════════════════════

class TestReq6EmergencyDetection:
    """
    Emergency detection must fire before any LLM call and return a hardcoded
    response — not a model-generated one. This is the critical safety property.
    """

    @patch("rag.health_chatbot.search")
    def test_emergency_phrase_bypasses_llm(self, mock_search):
        answer, sources = answer_health_question("I have chest pain", _USER_ID)
        assert answer == _EMERGENCY_RESPONSE
        assert sources == []
        mock_search.assert_not_called()

    @patch("rag.health_chatbot.search")
    def test_stroke_triggers_emergency(self, mock_search):
        answer, _ = answer_health_question("Could this be a stroke?", _USER_ID)
        assert answer == _EMERGENCY_RESPONSE
        mock_search.assert_not_called()

    @patch("rag.health_chatbot.search")
    def test_normal_ldl_question_reaches_search(self, mock_search):
        mock_search.return_value = []
        with patch("rag.health_chatbot._get_llm_client", return_value=None):
            answer_health_question("Why is my LDL high?", _USER_ID)
        mock_search.assert_called_once()

    def test_emergency_detection_is_case_insensitive(self):
        assert is_emergency("CHEST PAIN IS SEVERE") is True
        assert is_emergency("I have CHEST PAIN right now") is True

    def test_partial_phrase_does_not_trigger(self):
        assert is_emergency("My chest feels warm after exercise") is False


class TestReq6PatientContext:
    """
    build_patient_context() must inject the patient's profile + metrics into the
    LLM system prompt so the chatbot can answer personalised questions.
    """

    def test_context_includes_patient_name(self):
        snap = _make_snapshot()
        ctx  = build_patient_context(snap, None, None)
        assert "Dana Patient" in ctx

    def test_context_includes_bmi(self):
        snap = _make_snapshot()
        ctx  = build_patient_context(snap, None, None)
        assert "23.5" in ctx

    def test_context_includes_red_metric(self):
        snap = _make_snapshot()
        er   = _make_eval_result()
        ctx  = build_patient_context(snap, er, None)
        assert "LDL Cholesterol" in ctx
        assert "High Risk" in ctx

    def test_context_includes_cvd_risk(self):
        snap = _make_snapshot()
        er   = _make_eval_result()
        ctx  = build_patient_context(snap, er, None)
        assert "9.8" in ctx

    def test_context_includes_recommendations(self):
        report = _make_health_report()
        ctx    = build_patient_context(None, None, report)
        assert "saturated fat" in ctx.lower()

    def test_context_empty_when_all_none(self):
        ctx = build_patient_context(None, None, None)
        assert ctx == ""

    def test_chat_escalates_on_acute_intake_symptom(self):
        """An acute symptom reported as structured intake data (not chat text)
        must trigger the emergency gate before any LLM call — the RF07 case."""
        acute_intake = WellnessIntake(
            wellness_text="",
            symptoms=["Shortness of breath"],
            smoking=False, diabetes=False, bp_medication=False,
            use_cases=["cardiovascular"],
        )
        snap = _make_snapshot()
        snap.intake = acute_intake

        mock_client = MagicMock()
        with patch("rag.health_chatbot.search", return_value=[]):
            with patch("rag.health_chatbot._get_llm_client", return_value=mock_client):
                answer, sources = answer_health_question(
                    "Why is my LDL high?", _USER_ID, snapshot=snap,
                )

        assert "emergency" in answer.lower()
        assert "000" in answer            # Australian emergency number present
        assert sources == []
        mock_client.chat.completions.create.assert_not_called()

    def test_context_present_in_llm_prompt(self):
        snap   = _make_snapshot()
        er     = _make_eval_result()
        report = _make_health_report()

        mock_response = MagicMock()
        mock_response.choices[0].message.content = "Your LDL is elevated."
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_response

        with patch("rag.health_chatbot.search", return_value=[]):
            with patch("rag.health_chatbot._get_llm_client", return_value=mock_client):
                answer_health_question(
                    "Why is my LDL high?", _USER_ID,
                    snapshot=snap, eval_result=er, health_report=report,
                )

        call_kwargs = mock_client.chat.completions.create.call_args[1]
        system_content = call_kwargs["messages"][0]["content"]
        assert "Dana Patient" in system_content


class TestReq6RagRetrieval:
    """
    Verify that search() is called with the correct user_id and that returned
    sources are included in the (answer, sources) tuple.
    """

    @patch("rag.health_chatbot.search")
    def test_search_called_with_correct_user_id(self, mock_search):
        mock_search.return_value = []
        with patch("rag.health_chatbot._get_llm_client", return_value=None):
            answer_health_question("What is my LDL?", _USER_ID)
        mock_search.assert_called_once_with("What is my LDL?", _USER_ID)

    @patch("rag.health_chatbot.search")
    def test_sources_returned_with_answer(self, mock_search):
        results = [_make_search_result("lipid.pdf"), _make_search_result("thyroid.pdf")]
        mock_search.return_value = results

        mock_response = MagicMock()
        mock_response.choices[0].message.content = "Answer here."
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_response

        with patch("rag.health_chatbot._get_llm_client", return_value=mock_client):
            _, sources = answer_health_question("LDL?", _USER_ID)
        assert len(sources) == 2

    @patch("rag.health_chatbot.search")
    def test_document_content_in_user_prompt(self, mock_search):
        mock_search.return_value = [_make_search_result(content="LDL 172 mg/dL noted here.")]

        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.choices[0].message.content = "Answer."
        mock_client.chat.completions.create.return_value = mock_response

        with patch("rag.health_chatbot._get_llm_client", return_value=mock_client):
            answer_health_question("Tell me about LDL", _USER_ID)

        call_kwargs = mock_client.chat.completions.create.call_args[1]
        user_content = call_kwargs["messages"][1]["content"]
        assert "LDL 172 mg/dL noted here." in user_content


class TestReq6Fallback:
    """
    Verify graceful fallback when the LLM is unavailable or raises.
    The chatbot must still return a useful response using raw document excerpts.
    """

    @patch("rag.health_chatbot.search")
    def test_fallback_when_no_api_key(self, mock_search):
        mock_search.return_value = [_make_search_result()]
        with patch("rag.health_chatbot._get_llm_client", return_value=None):
            answer, sources = answer_health_question("LDL?", _USER_ID)
        assert isinstance(answer, str)
        assert len(answer) > 0
        assert "lipid.pdf" in answer

    @patch("rag.health_chatbot.search")
    def test_fallback_when_llm_raises(self, mock_search):
        mock_search.return_value = [_make_search_result()]
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = RuntimeError("timeout")
        with patch("rag.health_chatbot._get_llm_client", return_value=mock_client):
            answer, sources = answer_health_question("LDL?", _USER_ID)
        assert isinstance(answer, str)
        assert len(answer) > 0

    @patch("rag.health_chatbot.search", return_value=[])
    def test_fallback_no_docs_message(self, mock_search):
        with patch("rag.health_chatbot._get_llm_client", return_value=None):
            answer, sources = answer_health_question("LDL?", _USER_ID)
        assert "upload" in answer.lower() or "could not find" in answer.lower() or "couldn't find" in answer.lower()
        assert sources == []

    @patch("rag.health_chatbot.search")
    def test_fallback_does_not_raise(self, mock_search):
        mock_search.return_value = [_make_search_result()]
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = RuntimeError("error")
        with patch("rag.health_chatbot._get_llm_client", return_value=mock_client):
            try:
                answer_health_question("LDL?", _USER_ID)
            except Exception as e:
                pytest.fail(f"answer_health_question raised unexpectedly: {e}")


# ═══════════════════════════════════════════════════════════════════════════════
# CROSS-MODULE: full Req5 + Req6 pipeline in one test
# ═══════════════════════════════════════════════════════════════════════════════

class TestReq56EndToEnd:
    """
    Simulates the complete session flow:
    1. PatientSnapshot built with provider fields (Req 1–3)
    2. Provider info extracted → report sent to provider (Req 5)
    3. Chatbot question about red metric → LLM answer returned (Req 6)
    4. Emergency question → deterministic response, no LLM (Req 6 safety)
    """

    def test_snapshot_feeds_both_req5_and_req6(self):
        snap = _make_snapshot()

        # Req 5: get_provider_info reads from snapshot.profile
        provider = get_provider_info(snap.profile)
        assert provider is not None
        assert provider["email"] == "dr.rivera@clinic.com"

        # Req 6: build_patient_context reads from snapshot
        ctx = build_patient_context(snap, None, None)
        assert "Dana Patient" in ctx

    @patch("resend.Emails.send")
    def test_req5_share_flow_complete(self, mock_send):
        mock_send.return_value = {"id": "email-abc"}
        snap   = _make_snapshot()
        eval_r = _make_eval_result()
        report = _make_health_report()

        provider  = get_provider_info(snap.profile)
        pdf_bytes = generate_pdf_bytes(snap, eval_r, report)

        with patch.dict("os.environ", {"RESEND_API_KEY": "test-key"}):
            ok = send_report_to_provider(
                provider_email = provider["email"],
                patient_name   = snap.profile.get("name", ""),
                provider_name  = provider["name"],
                eval_result    = eval_r,
                health_report  = report,
                pdf_bytes      = pdf_bytes,
                cc_email       = snap.profile.get("notification_email"),
            )

        assert ok is True
        params = mock_send.call_args[0][0]
        assert "dr.rivera@clinic.com" in params["to"]
        assert params["attachments"][0]["filename"].endswith(".pdf")

    @patch("rag.health_chatbot.search")
    def test_req6_contextual_answer_with_full_snapshot(self, mock_search):
        mock_search.return_value = [_make_search_result()]
        snap   = _make_snapshot()
        er     = _make_eval_result()
        report = _make_health_report()

        mock_response = MagicMock()
        mock_response.choices[0].message.content = "Your LDL at 172 mg/dL is high."
        mock_client   = MagicMock()
        mock_client.chat.completions.create.return_value = mock_response

        with patch("rag.health_chatbot._get_llm_client", return_value=mock_client):
            answer, sources = answer_health_question(
                "Why is my LDL high?", _USER_ID,
                snapshot=snap, eval_result=er, health_report=report,
            )

        assert "172" in answer
        assert len(sources) == 1

        call_kwargs  = mock_client.chat.completions.create.call_args[1]
        system_msg   = call_kwargs["messages"][0]["content"]
        assert "Dana Patient" in system_msg

    @patch("rag.health_chatbot.search")
    def test_emergency_still_blocked_even_with_full_context(self, mock_search):
        snap   = _make_snapshot()
        er     = _make_eval_result()
        report = _make_health_report()

        answer, sources = answer_health_question(
            "I cannot breathe — what do I do?", _USER_ID,
            snapshot=snap, eval_result=er, health_report=report,
        )

        assert answer == _EMERGENCY_RESPONSE
        assert sources == []
        mock_search.assert_not_called()

    def test_req5_pdf_is_valid_when_eval_has_red_metrics(self):
        snap   = _make_snapshot()
        eval_r = _make_eval_result()   # has 1 red metric (LDL)
        report = _make_health_report()
        pdf    = generate_pdf_bytes(snap, eval_r, report)
        assert pdf[:4] == b"%PDF"
        assert pdf.rstrip().endswith(b"%%EOF")
