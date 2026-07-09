"""
Tests for clinician/advisor.py

Covers:
  - get_static_advice returns correct explanation per (marker_key, status)
  - follow_up_questions non-empty for red; empty for green/yellow
  - care_escalation True for red; False for green/yellow
  - lifestyle_advice non-empty for yellow/green; empty for red
  - TSH red split: high TSH → hypo questions, low TSH → hyper questions
  - Unknown marker_key returns graceful fallback (no KeyError)
  - get_refined_assessment mocks Nebius → returns string
  - get_refined_assessment handles LLM exception → fallback string returned
  - evidence string is populated from MetricEvaluation fields
"""

import pytest
from unittest.mock import patch, MagicMock
from dataclasses import dataclass, field

from clinician.advisor import get_static_advice, get_refined_assessment, AdvisorResponse
from clinician.evaluator import MetricEvaluation


# ── Fixtures ──────────────────────────────────────────────────────────────────

def _ev(
    marker_key:  str  = "ldl",
    marker_name: str  = "LDL Cholesterol",
    value:       float = 162.0,
    unit:        str  = "mg/dL",
    status:      str  = "red",
    status_label: str = "High Risk",
    guideline:   str  = "AHA/ACC 2023",
    source_doc:  str  = "bloodwork.pdf",
    report_date: str  = "2026-01-15",
    domain:      str  = "cardiovascular",
    note:        str  = "",
) -> MetricEvaluation:
    return MetricEvaluation(
        marker_key=marker_key, marker_name=marker_name, value=value, unit=unit,
        status=status, status_label=status_label, guideline=guideline,
        source_doc=source_doc, report_date=report_date, domain=domain, note=note,
    )


# ── RED metric tests ──────────────────────────────────────────────────────────

class TestRedMetricAdvice:
    def test_ldl_red_explanation_mentions_threshold(self):
        advice = get_static_advice(_ev("ldl", status="red"))
        assert isinstance(advice, AdvisorResponse)
        assert "LDL" in advice.explanation or "cholesterol" in advice.explanation.lower()

    def test_ldl_red_has_follow_up_questions(self):
        advice = get_static_advice(_ev("ldl", status="red"))
        assert len(advice.follow_up_questions) > 0

    def test_ldl_red_care_escalation_true(self):
        advice = get_static_advice(_ev("ldl", status="red"))
        assert advice.care_escalation is True

    def test_ldl_red_no_lifestyle_advice(self):
        advice = get_static_advice(_ev("ldl", status="red"))
        assert advice.lifestyle_advice == []

    def test_vitamin_d3_red_has_bone_pain_question(self):
        advice = get_static_advice(_ev("vitamin_d3", marker_name="Vitamin D3", status="red", value=12.0))
        questions_text = " ".join(advice.follow_up_questions).lower()
        assert "bone" in questions_text or "muscle" in questions_text

    def test_systolic_bp_red_has_headache_question(self):
        advice = get_static_advice(_ev("systolic_bp", marker_name="Systolic Blood Pressure",
                                       status="red", value=155.0, unit="mmHg"))
        questions_text = " ".join(advice.follow_up_questions).lower()
        assert "headache" in questions_text or "dizziness" in questions_text

    def test_blood_glucose_red_has_thirst_question(self):
        advice = get_static_advice(_ev("blood_glucose", marker_name="Fasting Blood Glucose",
                                       status="red", value=138.0))
        questions_text = " ".join(advice.follow_up_questions).lower()
        assert "thirst" in questions_text or "urination" in questions_text

    def test_tsh_red_high_shows_hypo_symptoms(self):
        # TSH = 12 → overt hypothyroid → fatigue/weight gain questions
        advice = get_static_advice(_ev("tsh", marker_name="TSH", status="red", value=12.0, unit="mIU/L"))
        questions_text = " ".join(advice.follow_up_questions).lower()
        assert "fatigue" in questions_text or "weight" in questions_text

    def test_tsh_red_low_shows_hyper_symptoms(self):
        # TSH = 0.05 → overt hyperthyroid → palpitations/anxiety questions
        advice = get_static_advice(_ev("tsh", marker_name="TSH", status="red", value=0.05, unit="mIU/L"))
        questions_text = " ".join(advice.follow_up_questions).lower()
        assert "palpitation" in questions_text or "anxiety" in questions_text


# ── YELLOW metric tests ───────────────────────────────────────────────────────

class TestYellowMetricAdvice:
    def test_ldl_yellow_has_lifestyle_advice(self):
        advice = get_static_advice(_ev("ldl", status="yellow", value=128.0, status_label="Borderline"))
        assert len(advice.lifestyle_advice) > 0

    def test_ldl_yellow_no_follow_up_questions(self):
        advice = get_static_advice(_ev("ldl", status="yellow", value=128.0, status_label="Borderline"))
        assert advice.follow_up_questions == []

    def test_ldl_yellow_care_escalation_false(self):
        advice = get_static_advice(_ev("ldl", status="yellow", value=128.0, status_label="Borderline"))
        assert advice.care_escalation is False

    def test_vitamin_d3_yellow_mentions_sun(self):
        advice = get_static_advice(_ev("vitamin_d3", marker_name="Vitamin D3",
                                       status="yellow", value=24.0, status_label="Borderline"))
        tips_text = " ".join(advice.lifestyle_advice).lower()
        assert "sun" in tips_text or "supplement" in tips_text

    def test_systolic_bp_yellow_mentions_dash(self):
        advice = get_static_advice(_ev("systolic_bp", marker_name="Systolic Blood Pressure",
                                       status="yellow", value=132.0, unit="mmHg", status_label="Borderline"))
        tips_text = " ".join(advice.lifestyle_advice).lower()
        assert "dash" in tips_text or "sodium" in tips_text


# ── GREEN metric tests ────────────────────────────────────────────────────────

class TestGreenMetricAdvice:
    def test_ldl_green_has_lifestyle_advice(self):
        advice = get_static_advice(_ev("ldl", status="green", value=88.0, status_label="Normal"))
        assert len(advice.lifestyle_advice) > 0

    def test_ldl_green_no_follow_up_questions(self):
        advice = get_static_advice(_ev("ldl", status="green", value=88.0, status_label="Normal"))
        assert advice.follow_up_questions == []

    def test_ldl_green_care_escalation_false(self):
        advice = get_static_advice(_ev("ldl", status="green", value=88.0, status_label="Normal"))
        assert advice.care_escalation is False

    def test_steps_green_mentions_strength(self):
        advice = get_static_advice(_ev("steps", marker_name="Daily Steps",
                                       status="green", value=9500.0, unit="steps/day",
                                       domain="wearable", status_label="Normal"))
        tips_text = " ".join(advice.lifestyle_advice).lower()
        assert "strength" in tips_text or "activity" in tips_text or "exercise" in tips_text


# ── Evidence string tests ─────────────────────────────────────────────────────

class TestEvidenceString:
    def test_evidence_contains_value_and_source(self):
        advice = get_static_advice(_ev("ldl", value=162.0, source_doc="bloodwork.pdf",
                                       report_date="2026-01-15"))
        assert "162" in advice.evidence
        assert "bloodwork.pdf" in advice.evidence

    def test_evidence_contains_date(self):
        advice = get_static_advice(_ev("ldl", value=162.0, report_date="2026-01-15"))
        assert "2026-01-15" in advice.evidence

    def test_evidence_graceful_when_no_source(self):
        ev = _ev("ldl", value=162.0, source_doc="", report_date=None)
        ev = MetricEvaluation(
            marker_key="ldl", marker_name="LDL Cholesterol", value=162.0, unit="mg/dL",
            status="red", status_label="High Risk", guideline="AHA/ACC 2023",
            source_doc=None, report_date=None, domain="cardiovascular", note="",
        )
        advice = get_static_advice(ev)
        assert isinstance(advice.evidence, str)


# ── Unknown marker key ────────────────────────────────────────────────────────

class TestUnknownMarkerKey:
    def test_unknown_key_does_not_raise(self):
        ev = MetricEvaluation(
            marker_key="totally_unknown_marker", marker_name="Unknown Metric",
            value=42.0, unit="units", status="red", status_label="High Risk",
            guideline="Unknown Guideline", source_doc=None, report_date=None,
            domain="unknown", note="",
        )
        # Must not raise KeyError
        advice = get_static_advice(ev)
        assert isinstance(advice, AdvisorResponse)
        assert isinstance(advice.explanation, str)
        assert len(advice.explanation) > 0


# ── get_refined_assessment tests ──────────────────────────────────────────────

class TestRefinedAssessment:
    def _ldl_red_ev(self):
        return _ev("ldl", value=162.0, status="red")

    @patch("clinician.advisor.get_llm_client")
    def test_returns_string_on_success(self, mock_get_llm):
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = MagicMock(
            choices=[MagicMock(message=MagicMock(content="Your LDL is elevated. Please discuss with your doctor."))]
        )
        mock_get_llm.return_value = mock_client

        with patch.dict("os.environ", {"NEBIUS_API_KEY": "fake-key"}):
            result = get_refined_assessment(self._ldl_red_ev(), ["Chest pain"])

        assert isinstance(result, str)
        assert len(result) > 0

    @patch("clinician.advisor.get_llm_client")
    def test_handles_llm_exception_gracefully(self, mock_get_llm):
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = RuntimeError("API timeout")
        mock_get_llm.return_value = mock_client

        with patch.dict("os.environ", {"NEBIUS_API_KEY": "fake-key"}):
            result = get_refined_assessment(self._ldl_red_ev(), ["Fatigue"])

        # Must return a fallback string, not raise
        assert isinstance(result, str)
        assert "doctor" in result.lower()

    def test_returns_fallback_when_no_api_key(self):
        with patch.dict("os.environ", {}, clear=True):
            result = get_refined_assessment(self._ldl_red_ev(), ["Chest pain"])
        assert isinstance(result, str)
        assert "doctor" in result.lower()

    @patch("clinician.advisor.get_llm_client")
    def test_no_symptoms_still_returns_string(self, mock_get_llm):
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = MagicMock(
            choices=[MagicMock(message=MagicMock(content="No symptoms noted. Please discuss with your doctor."))]
        )
        mock_get_llm.return_value = mock_client

        with patch.dict("os.environ", {"NEBIUS_API_KEY": "fake-key"}):
            result = get_refined_assessment(self._ldl_red_ev(), [])

        assert isinstance(result, str)
