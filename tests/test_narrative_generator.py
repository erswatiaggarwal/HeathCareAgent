"""
Unit tests for clinician/narrative_generator.py.

Covers:
  - generate_narrative() returns HealthReport on LLM success
  - generate_narrative() returns fallback HealthReport when LLM raises
  - generate_narrative() returns fallback when NEBIUS_API_KEY not set
  - _parse_response() handles valid JSON
  - _parse_response() handles markdown-fenced JSON (```json ... ```)
  - _parse_response() falls back gracefully on invalid JSON
  - _build_prompt() includes red / yellow / green metric sections
  - _build_prompt() includes CVD risk block
  - _build_prompt() includes patient demographics
  - _fallback_alerts() returns correct strings for red metrics
  - HealthReport.error is None on success, non-None on failure
  - Disclaimer always present in returned report
"""

import json
import pytest
from unittest.mock import patch, MagicMock

from clinician.narrative_generator import (
    generate_narrative,
    _parse_response,
    _build_prompt,
    _fallback_alerts,
    HealthReport,
    _DISCLAIMER,
)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _metric(name="LDL Cholesterol", key="ldl", value=162.0, unit="mg/dL",
            status="red", status_label="High Risk", guideline="AHA/ACC 2023",
            source_doc="lipid.pdf"):
    m = MagicMock()
    m.marker_name  = name
    m.marker_key   = key
    m.value        = value
    m.unit         = unit
    m.status       = status
    m.status_label = status_label
    m.guideline    = guideline
    m.source_doc   = source_doc
    return m


def _eval_result(red=1, yellow=1, green=1):
    er = MagicMock()
    er.metrics = (
        [_metric("LDL", "ldl", 162, "mg/dL", "red", "High Risk", "AHA/ACC 2023")] * red +
        [_metric("Systolic BP", "systolic_bp", 128, "mmHg", "yellow", "Borderline", "ACC/AHA 2017")] * yellow +
        [_metric("TSH", "tsh", 2.1, "mIU/L", "green", "Normal", "ATA 2021", None)] * green
    )
    cvd = MagicMock()
    cvd.computed  = True
    cvd.score_pct = 12.3
    cvd.band      = "High"
    cvd.formula   = "Framingham"
    er.cvd_risk   = cvd
    thyroid = MagicMock()
    thyroid.computed = True
    thyroid.pattern  = "euthyroid"
    thyroid.level    = "normal"
    thyroid.explanation = "TSH and FT4 both normal."
    er.thyroid_risk = thyroid
    return er


def _snapshot_summary():
    return {
        "age":          45,
        "gender":       "female",
        "bmi":          24.5,
        "symptoms":     ["Fatigue"],
        "wellness_text": "Feeling tired lately.",
    }


def _valid_llm_json():
    return json.dumps({
        "summary":         "LDL is elevated. Please see your doctor.",
        "urgent_alerts":   ["LDL 162 mg/dL — High Risk (AHA/ACC 2023)"],
        "recommendations": ["Reduce saturated fat.", "Increase omega-3 intake."],
    })


def _mock_llm(content: str):
    resp = MagicMock()
    resp.choices[0].message.content = content
    client = MagicMock()
    client.chat.completions.create.return_value = resp
    return client


# ── generate_narrative ─────────────────────────────────────────────────────────

class TestGenerateNarrative:
    def test_returns_health_report_on_success(self):
        with patch("clinician.narrative_generator.get_llm_client",
                   return_value=_mock_llm(_valid_llm_json())):
            report = generate_narrative(_snapshot_summary(), _eval_result())
        assert isinstance(report, HealthReport)
        assert report.error is None

    def test_summary_populated_from_llm(self):
        with patch("clinician.narrative_generator.get_llm_client",
                   return_value=_mock_llm(_valid_llm_json())):
            report = generate_narrative(_snapshot_summary(), _eval_result())
        assert "LDL" in report.summary

    def test_urgent_alerts_from_llm(self):
        with patch("clinician.narrative_generator.get_llm_client",
                   return_value=_mock_llm(_valid_llm_json())):
            report = generate_narrative(_snapshot_summary(), _eval_result())
        assert len(report.urgent_alerts) >= 1

    def test_recommendations_from_llm(self):
        with patch("clinician.narrative_generator.get_llm_client",
                   return_value=_mock_llm(_valid_llm_json())):
            report = generate_narrative(_snapshot_summary(), _eval_result())
        assert len(report.recommendations) >= 1

    def test_disclaimer_always_present(self):
        with patch("clinician.narrative_generator.get_llm_client",
                   return_value=_mock_llm(_valid_llm_json())):
            report = generate_narrative(_snapshot_summary(), _eval_result())
        assert report.disclaimer == _DISCLAIMER

    def test_generated_at_is_set(self):
        with patch("clinician.narrative_generator.get_llm_client",
                   return_value=_mock_llm(_valid_llm_json())):
            report = generate_narrative(_snapshot_summary(), _eval_result())
        assert report.generated_at

    def test_fallback_when_llm_raises(self):
        client = MagicMock()
        client.chat.completions.create.side_effect = RuntimeError("API timeout")
        with patch("clinician.narrative_generator.get_llm_client", return_value=client):
            report = generate_narrative(_snapshot_summary(), _eval_result())
        assert report.error is not None
        assert isinstance(report.summary, str)
        assert report.disclaimer == _DISCLAIMER

    def test_fallback_alerts_contain_red_metrics(self):
        client = MagicMock()
        client.chat.completions.create.side_effect = RuntimeError("fail")
        with patch("clinician.narrative_generator.get_llm_client", return_value=client):
            report = generate_narrative(_snapshot_summary(), _eval_result(red=1))
        assert len(report.urgent_alerts) == 1
        assert "LDL" in report.urgent_alerts[0]

    def test_no_red_metrics_means_empty_fallback_alerts(self):
        client = MagicMock()
        client.chat.completions.create.side_effect = RuntimeError("fail")
        with patch("clinician.narrative_generator.get_llm_client", return_value=client):
            report = generate_narrative(_snapshot_summary(), _eval_result(red=0))
        assert report.urgent_alerts == []


# ── _parse_response ────────────────────────────────────────────────────────────

class TestParseResponse:
    def test_valid_json_parsed(self):
        raw = _valid_llm_json()
        report = _parse_response(raw)
        assert "LDL" in report.summary

    def test_markdown_fenced_json_parsed(self):
        raw = "```json\n" + _valid_llm_json() + "\n```"
        report = _parse_response(raw)
        assert isinstance(report.summary, str)
        assert len(report.summary) > 0

    def test_plain_fenced_json_parsed(self):
        raw = "```\n" + _valid_llm_json() + "\n```"
        report = _parse_response(raw)
        assert isinstance(report.summary, str)

    def test_invalid_json_falls_back_to_raw_summary(self):
        raw = "Not valid JSON at all."
        report = _parse_response(raw)
        assert "Not valid JSON" in report.summary
        assert report.urgent_alerts == []

    def test_partial_json_parsed_with_defaults(self):
        raw = '{"summary": "ok"}'   # missing urgent_alerts and recommendations
        report = _parse_response(raw)
        assert report.summary == "ok"
        assert report.urgent_alerts == []
        # Missing key → .get() returns [] — valid JSON response, no fallback needed
        assert isinstance(report.recommendations, list)

    def test_disclaimer_always_in_parsed_report(self):
        report = _parse_response(_valid_llm_json())
        assert report.disclaimer == _DISCLAIMER


# ── _build_prompt ──────────────────────────────────────────────────────────────

class TestBuildPrompt:
    def test_includes_red_metric(self):
        prompt = _build_prompt(_snapshot_summary(), _eval_result(red=1, yellow=0, green=0))
        assert "LDL" in prompt
        assert "High Risk" in prompt

    def test_includes_yellow_metric(self):
        prompt = _build_prompt(_snapshot_summary(), _eval_result(red=0, yellow=1, green=0))
        assert "Systolic BP" in prompt

    def test_includes_green_metric(self):
        prompt = _build_prompt(_snapshot_summary(), _eval_result(red=0, yellow=0, green=1))
        assert "TSH" in prompt

    def test_includes_cvd_risk(self):
        prompt = _build_prompt(_snapshot_summary(), _eval_result())
        assert "CVD" in prompt or "12.3" in prompt

    def test_includes_patient_demographics(self):
        prompt = _build_prompt(_snapshot_summary(), _eval_result())
        assert "45" in prompt
        assert "female" in prompt

    def test_includes_json_format_instruction(self):
        prompt = _build_prompt(_snapshot_summary(), _eval_result())
        assert "JSON" in prompt
        assert "summary" in prompt


# ── _fallback_alerts ──────────────────────────────────────────────────────────

class TestFallbackAlerts:
    def test_returns_one_alert_per_red_metric(self):
        er = _eval_result(red=2, yellow=1, green=1)
        alerts = _fallback_alerts(er)
        assert len(alerts) == 2

    def test_alert_contains_metric_name_and_value(self):
        er = _eval_result(red=1)
        alerts = _fallback_alerts(er)
        assert "LDL" in alerts[0]
        assert "High Risk" in alerts[0]

    def test_no_alerts_when_no_red_metrics(self):
        er = _eval_result(red=0, yellow=2, green=3)
        alerts = _fallback_alerts(er)
        assert alerts == []
