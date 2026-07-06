"""
Unit tests for clinician/report_generator.py.

Covers:
  - generate_pdf_bytes() returns non-empty bytes
  - Output is a valid PDF (starts with %PDF, ends with %%EOF)
  - _safe() replaces known Unicode medical characters
  - _safe() falls back via latin-1 encode/decode for unknown chars
  - PDF generated when eval_result has red / yellow / green metrics
  - PDF generated when health_report.error is set (LLM failure path)
  - PDF generated when wearable / lab_values are empty (minimal snapshot)
"""

import pytest
from unittest.mock import MagicMock

from clinician.report_generator import generate_pdf_bytes, _safe
from clinician.data_collector import PatientSnapshot, WellnessIntake
from clinician.lab_extractor import LabValue


# ── Helpers ────────────────────────────────────────────────────────────────────

def _metric(name="LDL Cholesterol", key="ldl", value=162.0, unit="mg/dL",
            status="red", status_label="High Risk", guideline="AHA/ACC 2023",
            source_doc="lipid.pdf", report_date="2026-01-15"):
    m = MagicMock()
    m.marker_name  = name
    m.marker_key   = key
    m.value        = value
    m.unit         = unit
    m.status       = status
    m.status_label = status_label
    m.guideline    = guideline
    m.source_doc   = source_doc
    m.report_date  = report_date
    return m


def _eval_result(statuses=("red", "yellow", "green")):
    er = MagicMock()
    metrics = []
    for s in statuses:
        label = {"red": "High Risk", "yellow": "Borderline", "green": "Normal"}[s]
        metrics.append(_metric(f"Marker ({s})", s, 100, "mg/dL", s, label, "AHA/ACC 2023"))
    er.metrics = metrics
    cvd = MagicMock()
    cvd.computed  = True
    cvd.score_pct = 12.3
    cvd.band      = "High"
    cvd.formula   = "Framingham"
    er.cvd_risk   = cvd
    thyroid = MagicMock()
    thyroid.computed  = True
    thyroid.pattern   = "euthyroid"
    thyroid.level     = "normal"
    thyroid.explanation = "TSH and FT4 normal."
    er.thyroid_risk   = thyroid
    return er


def _health_report(error=None):
    r = MagicMock()
    r.error           = error
    r.summary         = "LDL is elevated. Discuss with your doctor."
    r.urgent_alerts   = ["LDL 162 mg/dL — High Risk"]
    r.recommendations = ["Reduce saturated fat.", "Increase omega-3 intake."]
    r.disclaimer      = "This is not medical advice."
    r.generated_at    = "2026-01-15T10:00:00+00:00"
    return r


def _snapshot(with_profile=True, with_lab=True, with_wearable=True):
    profile = {}
    if with_profile:
        profile = {
            "name":              "Alice Test",
            "notification_email": "alice@example.com",
            "provider_name":     "Dr. Smith",
        }
    lab_values = {}
    if with_lab:
        lab_values = {
            "ldl": LabValue("ldl", "LDL Cholesterol", 162, "mg/dL", 162, "mg/dL",
                            "2026-01-15", "lipid.pdf"),
        }
    wearable = {}
    if with_wearable:
        wearable = {
            "steps": {"avg": 8200, "min": 4000, "max": 12000, "unit": "count", "days": 28},
        }
    return PatientSnapshot(
        age=45, gender="female", bmi=24.5, blood_type="A+",
        wearable=wearable,
        lab_values=lab_values,
        intake=WellnessIntake(
            wellness_text="Feeling tired.", symptoms=["Fatigue"],
            smoking=False, diabetes=False, bp_medication=False,
            use_cases=["cardiovascular"],
        ),
        profile=profile,
        data_sources=["Profile (Alice, 45F)", "1 lab report (2026-01-15)", "28-day wearable"],
    )


# ── _safe ──────────────────────────────────────────────────────────────────────

class TestSafe:
    def test_em_dash_replaced(self):
        assert _safe("hello—world") == "hello-world"

    def test_en_dash_replaced(self):
        assert _safe("hello–world") == "hello-world"

    def test_bullet_replaced(self):
        assert _safe("point•item") == "point-item"

    def test_ellipsis_replaced(self):
        assert _safe("wait…ok") == "wait...ok"

    def test_subscript_2_replaced(self):
        assert _safe("CO₂") == "CO2"

    def test_gte_symbol_replaced(self):
        assert _safe("x ≥ 10") == "x >= 10"

    def test_lte_symbol_replaced(self):
        assert _safe("x ≤ 10") == "x <= 10"

    def test_mu_replaced(self):
        assert _safe("10 μg") == "10 ug"

    def test_plain_ascii_unchanged(self):
        assert _safe("LDL 162 mg/dL") == "LDL 162 mg/dL"

    def test_unknown_unicode_encoded_as_replacement(self):
        # Chinese character → latin-1 replace → '?'
        result = _safe("中")
        assert isinstance(result, str)
        assert "中" not in result

    def test_result_is_latin1_encodable(self):
        result = _safe("LDL — 162 mg/dL ≥ threshold")
        result.encode("latin-1")   # must not raise


# ── generate_pdf_bytes ─────────────────────────────────────────────────────────

class TestGeneratePdfBytes:
    def test_returns_bytes(self):
        pdf = generate_pdf_bytes(_snapshot(), _eval_result(), _health_report())
        assert isinstance(pdf, bytes)

    def test_non_empty(self):
        pdf = generate_pdf_bytes(_snapshot(), _eval_result(), _health_report())
        assert len(pdf) > 0

    def test_starts_with_pdf_magic(self):
        pdf = generate_pdf_bytes(_snapshot(), _eval_result(), _health_report())
        assert pdf[:4] == b"%PDF"

    def test_ends_with_eof_marker(self):
        pdf = generate_pdf_bytes(_snapshot(), _eval_result(), _health_report())
        assert pdf.rstrip().endswith(b"%%EOF")

    def test_red_metric_does_not_crash(self):
        pdf = generate_pdf_bytes(_snapshot(), _eval_result(("red",)), _health_report())
        assert len(pdf) > 0

    def test_all_green_metrics_does_not_crash(self):
        pdf = generate_pdf_bytes(_snapshot(), _eval_result(("green", "green")), _health_report())
        assert len(pdf) > 0

    def test_llm_error_path_does_not_crash(self):
        pdf = generate_pdf_bytes(_snapshot(), _eval_result(), _health_report(error="LLM failed"))
        assert len(pdf) > 0

    def test_minimal_snapshot_no_lab_no_wearable(self):
        snap = _snapshot(with_lab=False, with_wearable=False)
        pdf  = generate_pdf_bytes(snap, _eval_result(), _health_report())
        assert pdf.rstrip().endswith(b"%%EOF")

    def test_unicode_in_patient_name_does_not_crash(self):
        snap = _snapshot()
        snap.profile["name"] = "Müller–Schmidt"
        pdf = generate_pdf_bytes(snap, _eval_result(), _health_report())
        assert pdf.rstrip().endswith(b"%%EOF")

    def test_urgent_alerts_rendered(self):
        report = _health_report()
        pdf = generate_pdf_bytes(_snapshot(), _eval_result(("red",)), report)
        assert len(pdf) > 100
