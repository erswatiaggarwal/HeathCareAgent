"""
Tests for rag/health_chatbot.py

Covers:
  - is_emergency: True for known emergency phrases, False for normal queries
  - build_patient_context: empty string when all args None
  - build_patient_context: includes profile summary when snapshot present
  - build_patient_context: includes each metric's name + status
  - build_patient_context: includes risk scores when computed
  - build_patient_context: includes recommendations from health_report
  - answer_health_question: returns _EMERGENCY_RESPONSE without calling LLM
  - answer_health_question: calls search() for non-emergency query
  - answer_health_question: LLM response returned when search + LLM succeed
  - answer_health_question: context block included in LLM system prompt
  - answer_health_question: falls back gracefully when LLM raises
  - answer_health_question: falls back gracefully when NEBIUS_API_KEY not set
"""

import pytest
from unittest.mock import patch, MagicMock, call
from dataclasses import dataclass

from rag.health_chatbot import (
    is_emergency,
    build_patient_context,
    answer_health_question,
    _EMERGENCY_RESPONSE,
)
from rag.retrieval_engine import SearchResult


# ── Test fixtures ─────────────────────────────────────────────────────────────

def _make_result(filename="report.pdf", content="LDL is elevated.") -> SearchResult:
    r = SearchResult.__new__(SearchResult)
    r.doc_id      = "doc-1"
    r.filename    = filename
    r.doc_type    = "lab"
    r.section     = "Lipid Panel"
    r.page_number = 1
    r.is_table    = False
    r.report_date = "2024-01-15"
    r.content     = content
    r.score       = 0.87
    return r


def _make_snapshot(name="Alice", age=45, gender="female", bmi=24.5):
    snap = MagicMock()
    snap.age    = age
    snap.gender = gender
    snap.bmi    = bmi
    snap.profile = {"name": name, "blood_type": "A+"}
    return snap


def _make_metric(name="LDL Cholesterol", value=162.0, unit="mg/dL",
                 status="red", status_label="High Risk"):
    m = MagicMock()
    m.marker_name  = name
    m.value        = value
    m.unit         = unit
    m.status       = status
    m.status_label = status_label
    return m


def _make_eval_result(metrics=None, cvd_computed=True, cvd_pct="12.3", cvd_band="High"):
    er = MagicMock()
    er.metrics = metrics or [_make_metric()]
    cvd = MagicMock()
    cvd.computed  = cvd_computed
    cvd.score_pct = cvd_pct
    cvd.band      = cvd_band
    er.cvd_risk    = cvd
    thyroid = MagicMock()
    thyroid.computed = False
    er.thyroid_risk = thyroid
    return er


def _make_health_report(summary="LDL elevated.", recs=None, error=None):
    r = MagicMock()
    r.error           = error
    r.summary         = summary
    r.recommendations = recs or ["Reduce saturated fat.", "Increase omega-3 intake."]
    return r


# ── is_emergency ──────────────────────────────────────────────────────────────

class TestIsEmergency:
    def test_chest_pain_triggers(self):
        assert is_emergency("I have chest pain right now") is True

    def test_chest_tightness_triggers(self):
        assert is_emergency("feeling chest tightness and dizzy") is True

    def test_cannot_breathe_triggers(self):
        assert is_emergency("I cannot breathe properly") is True

    def test_cant_breathe_triggers(self):
        assert is_emergency("can't breathe at all") is True

    def test_heart_attack_triggers(self):
        assert is_emergency("Am I having a heart attack?") is True

    def test_stroke_triggers(self):
        assert is_emergency("Could this be a stroke?") is True

    def test_call_911_triggers(self):
        assert is_emergency("Should I call 911?") is True

    def test_face_drooping_triggers(self):
        assert is_emergency("My face drooping on one side") is True

    def test_case_insensitive(self):
        assert is_emergency("CHEST PAIN is severe") is True

    def test_normal_ldl_question_is_safe(self):
        assert is_emergency("Why is my LDL marked High Risk?") is False

    def test_general_fatigue_is_safe(self):
        assert is_emergency("I feel tired lately") is False

    def test_diet_question_is_safe(self):
        assert is_emergency("What foods should I eat to lower cholesterol?") is False

    def test_appointment_question_is_safe(self):
        assert is_emergency("Should I schedule a doctor appointment?") is False


# ── build_patient_context ─────────────────────────────────────────────────────

class TestBuildPatientContext:
    def test_returns_empty_string_when_all_none(self):
        result = build_patient_context(None, None, None)
        assert result == ""

    def test_includes_patient_name_when_snapshot_given(self):
        result = build_patient_context(_make_snapshot("Bob"), None, None)
        assert "Bob" in result

    def test_includes_age_gender_bmi(self):
        result = build_patient_context(_make_snapshot(age=52, gender="male", bmi=27.3), None, None)
        assert "52" in result
        assert "male" in result
        assert "27.3" in result

    def test_includes_metric_name_and_status(self):
        er = _make_eval_result(metrics=[_make_metric("LDL Cholesterol", 162.0, "mg/dL", "red", "High Risk")])
        result = build_patient_context(None, er, None)
        assert "LDL Cholesterol" in result
        assert "High Risk" in result

    def test_includes_multiple_metrics(self):
        metrics = [
            _make_metric("LDL Cholesterol", 162.0, "mg/dL", "red", "High Risk"),
            _make_metric("Blood Pressure", 130, "mmHg", "yellow", "Borderline"),
        ]
        er = _make_eval_result(metrics=metrics)
        result = build_patient_context(None, er, None)
        assert "LDL Cholesterol" in result
        assert "Blood Pressure" in result

    def test_includes_cvd_risk_when_computed(self):
        er = _make_eval_result(cvd_computed=True, cvd_pct="12.3", cvd_band="High")
        result = build_patient_context(None, er, None)
        assert "12.3" in result

    def test_excludes_cvd_risk_when_not_computed(self):
        er = _make_eval_result(cvd_computed=False)
        result = build_patient_context(None, er, None)
        assert "CVD" not in result

    def test_includes_recommendations(self):
        report = _make_health_report(recs=["Reduce saturated fat."])
        result = build_patient_context(None, None, report)
        assert "Reduce saturated fat." in result

    def test_excludes_recommendations_when_error(self):
        report = _make_health_report(recs=["Reduce saturated fat."], error="LLM error")
        result = build_patient_context(None, None, report)
        assert "Reduce saturated fat." not in result


# ── answer_health_question ────────────────────────────────────────────────────

class TestAnswerHealthQuestion:
    @patch("rag.health_chatbot.search")
    def test_emergency_returns_emergency_response_without_search(self, mock_search):
        answer, sources = answer_health_question(
            "I have chest pain", "user-123"
        )
        assert answer == _EMERGENCY_RESPONSE
        assert sources == []
        mock_search.assert_not_called()

    @patch("rag.health_chatbot.search", return_value=[])
    def test_normal_query_calls_search(self, mock_search):
        with patch.dict("os.environ", {}, clear=True):
            answer_health_question("Why is my LDL high?", "user-123")
        mock_search.assert_called_once_with("Why is my LDL high?", "user-123")

    @patch("rag.health_chatbot.search")
    def test_llm_answer_returned_on_success(self, mock_search):
        mock_search.return_value = [_make_result()]

        mock_response = MagicMock()
        mock_response.choices[0].message.content = "Your LDL is high due to diet."

        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_response

        with patch("rag.health_chatbot._get_llm_client", return_value=mock_client):
            answer, sources = answer_health_question("Why is my LDL high?", "user-123")

        assert "Your LDL is high due to diet." in answer
        assert len(sources) == 1

    @patch("rag.health_chatbot.search")
    def test_patient_context_in_system_prompt(self, mock_search):
        mock_search.return_value = []
        snapshot = _make_snapshot("Carol")

        mock_response = MagicMock()
        mock_response.choices[0].message.content = "Some answer."

        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_response

        with patch("rag.health_chatbot._get_llm_client", return_value=mock_client):
            answer_health_question("Tell me about my health", "u1", snapshot=snapshot)

        # The system message should contain the patient's name
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        messages = call_kwargs["messages"]
        system_content = messages[0]["content"]
        assert "Carol" in system_content

    @patch("rag.health_chatbot.search", return_value=[])
    def test_fallback_on_llm_exception(self, mock_search):
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = RuntimeError("API timeout")

        with patch("rag.health_chatbot._get_llm_client", return_value=mock_client):
            answer, sources = answer_health_question("What is my LDL?", "user-123")

        assert isinstance(answer, str)
        assert len(answer) > 0

    @patch("rag.health_chatbot.search", return_value=[])
    def test_fallback_when_no_api_key(self, mock_search):
        with patch("rag.health_chatbot._get_llm_client", return_value=None):
            answer, sources = answer_health_question("What is my LDL?", "user-123")
        assert isinstance(answer, str)
        assert len(answer) > 0

    @patch("rag.health_chatbot.search")
    def test_fallback_includes_document_excerpts(self, mock_search):
        mock_search.return_value = [_make_result("labs.pdf", "LDL 162 mg/dL noted.")]

        with patch("rag.health_chatbot._get_llm_client", return_value=None):
            answer, sources = answer_health_question("What is my LDL?", "user-123")

        assert "labs.pdf" in answer
        assert len(sources) == 1

    @patch("rag.health_chatbot.search", return_value=[])
    def test_fallback_no_docs_message(self, mock_search):
        with patch("rag.health_chatbot._get_llm_client", return_value=None):
            answer, sources = answer_health_question("What is my LDL?", "user-123")
        assert "upload" in answer.lower() or "couldn't find" in answer.lower() or "could not find" in answer.lower()

    @patch("rag.health_chatbot.search")
    def test_sources_returned_alongside_answer(self, mock_search):
        results = [_make_result("a.pdf"), _make_result("b.pdf")]
        mock_search.return_value = results

        mock_response = MagicMock()
        mock_response.choices[0].message.content = "Answer here."

        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_response

        with patch("rag.health_chatbot._get_llm_client", return_value=mock_client):
            _, sources = answer_health_question("LDL?", "u1")

        assert len(sources) == 2
