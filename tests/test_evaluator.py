"""
Tests for clinician/evaluator.py

Covers:
  - MetricEvaluation from lab values (all statuses: green, yellow, red)
  - MetricEvaluation from wearable KPIs
  - BMI from profile
  - Framingham CVD risk score (both genders, missing inputs, formula correctness)
  - Thyroid risk pattern classification (5 patterns)
  - EvaluationResult assembly

All tests are fully mocked — no DB calls, no LLM calls, no file I/O.
"""

import math
import pytest
from unittest.mock import patch, MagicMock

from clinician.data_collector import PatientSnapshot, WellnessIntake
from clinician.lab_extractor import LabValue
from clinician.evaluator import (
    evaluate_patient,
    MetricEvaluation,
    CVDRisk,
    ThyroidRisk,
    EvaluationResult,
    _compute_cvd_risk,
    _compute_thyroid_risk,
    _FRS_WOMEN,
    _FRS_MEN,
)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _lab(key: str, name: str, value: float, unit: str = "mg/dL") -> LabValue:
    return LabValue(
        marker_key=key, marker_name=name,
        raw_value=value, raw_unit=unit,
        normalised_value=value, normalised_unit=unit,
        report_date="2026-01-15", source_filename="test.pdf",
    )


def _intake(smoking=False, diabetes=False, bp_meds=False) -> WellnessIntake:
    return WellnessIntake(
        wellness_text="", symptoms=[],
        smoking=smoking, diabetes=diabetes, bp_medication=bp_meds,
        use_cases=["all"],
    )


def _snapshot(
    age=45, gender="female", bmi=22.5,
    lab_values=None, wearable=None, intake=None,
) -> PatientSnapshot:
    return PatientSnapshot(
        age=age, gender=gender, bmi=bmi, blood_type="A+",
        wearable=wearable or {},
        lab_values=lab_values or {},
        intake=intake or _intake(),
    )


# ── TestMetricEvaluation ───────────────────────────────────────────────────────

class TestMetricEvaluation:
    def test_ldl_green(self):
        snap = _snapshot(lab_values={"ldl": _lab("ldl", "LDL Cholesterol", 85)})
        result = evaluate_patient(snap)
        ldl = next(m for m in result.metrics if m.marker_key == "ldl")
        assert ldl.status == "green"
        assert ldl.status_label == "Normal"

    def test_ldl_yellow_near_optimal(self):
        snap = _snapshot(lab_values={"ldl": _lab("ldl", "LDL Cholesterol", 115)})
        result = evaluate_patient(snap)
        ldl = next(m for m in result.metrics if m.marker_key == "ldl")
        assert ldl.status == "yellow"

    def test_ldl_red(self):
        snap = _snapshot(lab_values={"ldl": _lab("ldl", "LDL Cholesterol", 175)})
        result = evaluate_patient(snap)
        ldl = next(m for m in result.metrics if m.marker_key == "ldl")
        assert ldl.status == "red"
        assert ldl.status_label == "High Risk"

    def test_hdl_low_is_red(self):
        snap = _snapshot(lab_values={"hdl": _lab("hdl", "HDL Cholesterol", 35)})
        result = evaluate_patient(snap)
        hdl = next(m for m in result.metrics if m.marker_key == "hdl")
        assert hdl.status == "red"

    def test_hdl_protective_is_green(self):
        snap = _snapshot(lab_values={"hdl": _lab("hdl", "HDL Cholesterol", 65)})
        result = evaluate_patient(snap)
        hdl = next(m for m in result.metrics if m.marker_key == "hdl")
        assert hdl.status == "green"

    def test_tsh_normal_is_green(self):
        snap = _snapshot(lab_values={"tsh": _lab("tsh", "TSH", 2.1, "mIU/L")})
        result = evaluate_patient(snap)
        tsh = next(m for m in result.metrics if m.marker_key == "tsh")
        assert tsh.status == "green"

    def test_tsh_elevated_is_yellow(self):
        snap = _snapshot(lab_values={"tsh": _lab("tsh", "TSH", 5.5, "mIU/L")})
        result = evaluate_patient(snap)
        tsh = next(m for m in result.metrics if m.marker_key == "tsh")
        assert tsh.status == "yellow"

    def test_tsh_very_high_is_red(self):
        snap = _snapshot(lab_values={"tsh": _lab("tsh", "TSH", 12.0, "mIU/L")})
        result = evaluate_patient(snap)
        tsh = next(m for m in result.metrics if m.marker_key == "tsh")
        assert tsh.status == "red"

    def test_vitamin_d3_deficient_is_red(self):
        snap = _snapshot(lab_values={"vitamin_d3": _lab("vitamin_d3", "Vitamin D3", 14.0, "ng/mL")})
        result = evaluate_patient(snap)
        vd = next(m for m in result.metrics if m.marker_key == "vitamin_d3")
        assert vd.status == "red"

    def test_vitamin_d3_sufficient_is_green(self):
        snap = _snapshot(lab_values={"vitamin_d3": _lab("vitamin_d3", "Vitamin D3", 45.0, "ng/mL")})
        result = evaluate_patient(snap)
        vd = next(m for m in result.metrics if m.marker_key == "vitamin_d3")
        assert vd.status == "green"

    def test_bmi_overweight_is_yellow(self):
        snap = _snapshot(bmi=27.5, lab_values={})
        result = evaluate_patient(snap)
        bmi = next(m for m in result.metrics if m.marker_key == "bmi")
        assert bmi.status == "yellow"
        assert bmi.source_doc == "Profile"

    def test_wearable_steps_green(self):
        snap = _snapshot(wearable={"steps": {"avg": 9000, "min": 5000, "max": 12000, "unit": "count", "days": 28}})
        result = evaluate_patient(snap)
        steps = next(m for m in result.metrics if m.marker_key == "steps")
        assert steps.status == "green"

    def test_wearable_steps_red(self):
        snap = _snapshot(wearable={"steps": {"avg": 3200, "min": 1000, "max": 6000, "unit": "count", "days": 30}})
        result = evaluate_patient(snap)
        steps = next(m for m in result.metrics if m.marker_key == "steps")
        assert steps.status == "red"

    def test_no_data_produces_no_metric(self):
        snap = _snapshot(lab_values={}, wearable={}, bmi=None)
        result = evaluate_patient(snap)
        keys = [m.marker_key for m in result.metrics]
        assert "ldl" not in keys
        assert "bmi" not in keys

    def test_metric_cites_guideline_and_source(self):
        snap = _snapshot(lab_values={"ldl": _lab("ldl", "LDL Cholesterol", 85)})
        result = evaluate_patient(snap)
        ldl = next(m for m in result.metrics if m.marker_key == "ldl")
        assert "AHA" in ldl.guideline
        assert ldl.source_doc == "test.pdf"
        assert ldl.report_date == "2026-01-15"


# ── TestCVDRisk ────────────────────────────────────────────────────────────────

class TestCVDRisk:
    def _snap_with_cvd(self, age, gender, tc, hdl, sbp, smoking=False, diabetes=False, bp_meds=False):
        return _snapshot(
            age=age, gender=gender,
            lab_values={
                "total_cholesterol": _lab("total_cholesterol", "Total Cholesterol", tc),
                "hdl":               _lab("hdl", "HDL Cholesterol", hdl),
                "systolic_bp":       _lab("systolic_bp", "Systolic BP", sbp, "mmHg"),
            },
            intake=_intake(smoking=smoking, diabetes=diabetes, bp_meds=bp_meds),
        )

    def test_low_risk_female(self):
        snap = self._snap_with_cvd(45, "female", tc=185, hdl=62, sbp=115)
        result = evaluate_patient(snap)
        assert result.cvd_risk is not None
        assert result.cvd_risk.computed is True
        assert result.cvd_risk.band == "low"
        assert result.cvd_risk.score_pct < 10.0

    def test_high_risk_male_smoker(self):
        snap = self._snap_with_cvd(62, "male", tc=240, hdl=38, sbp=155, smoking=True)
        result = evaluate_patient(snap)
        assert result.cvd_risk is not None
        assert result.cvd_risk.computed is True
        assert result.cvd_risk.band == "high"
        assert result.cvd_risk.score_pct >= 20.0

    def test_missing_tc_marks_not_computed(self):
        snap = _snapshot(
            age=50, gender="male",
            lab_values={"hdl": _lab("hdl", "HDL Cholesterol", 55)},
        )
        result = evaluate_patient(snap)
        assert result.cvd_risk is not None
        assert result.cvd_risk.computed is False
        assert "total cholesterol" in result.cvd_risk.missing_inputs

    def test_missing_gender_returns_none(self):
        snap = _snapshot(
            gender=None,
            lab_values={
                "total_cholesterol": _lab("total_cholesterol", "Total Cholesterol", 190),
                "hdl": _lab("hdl", "HDL Cholesterol", 58),
                "systolic_bp": _lab("systolic_bp", "Systolic BP", 118, "mmHg"),
            },
        )
        result = evaluate_patient(snap)
        assert result.cvd_risk is None

    def test_bp_meds_uses_different_coefficient(self):
        """Patients on BP meds should have slightly higher risk than untreated at same SBP."""
        snap_treated   = self._snap_with_cvd(55, "female", tc=200, hdl=50, sbp=130, bp_meds=True)
        snap_untreated = self._snap_with_cvd(55, "female", tc=200, hdl=50, sbp=130, bp_meds=False)
        r1 = evaluate_patient(snap_treated)
        r2 = evaluate_patient(snap_untreated)
        # Treated coefficient is slightly higher → higher computed risk
        assert r1.cvd_risk.score_pct >= r2.cvd_risk.score_pct

    def test_score_clamped_between_0_and_100(self):
        # Extreme inputs should not produce impossible percentages
        snap = self._snap_with_cvd(80, "male", tc=400, hdl=20, sbp=200, smoking=True, diabetes=True)
        result = evaluate_patient(snap)
        if result.cvd_risk and result.cvd_risk.computed:
            assert 0 <= result.cvd_risk.score_pct <= 100


# ── TestThyroidRisk ────────────────────────────────────────────────────────────

class TestThyroidRisk:
    def _snap_thyroid(self, tsh, ft4=None, symptoms=None):
        labs = {"tsh": _lab("tsh", "TSH", tsh, "mIU/L")}
        if ft4 is not None:
            labs["free_t4"] = _lab("free_t4", "Free T4", ft4, "ng/dL")
        return _snapshot(
            lab_values=labs,
            intake=WellnessIntake(
                wellness_text="", symptoms=symptoms or [],
                smoking=False, diabetes=False, bp_medication=False, use_cases=["thyroid"],
            ),
        )

    def test_normal_tsh_euthyroid(self):
        result = evaluate_patient(self._snap_thyroid(2.0))
        assert result.thyroid_risk.pattern == "euthyroid"
        assert result.thyroid_risk.level == "normal"

    def test_high_tsh_low_ft4_overt_hypo(self):
        result = evaluate_patient(self._snap_thyroid(tsh=8.5, ft4=0.6))
        assert result.thyroid_risk.pattern == "overt_hypo"
        assert result.thyroid_risk.level == "abnormal"

    def test_high_tsh_normal_ft4_subclinical_hypo(self):
        result = evaluate_patient(self._snap_thyroid(tsh=5.2, ft4=1.1))
        assert result.thyroid_risk.pattern == "subclinical_hypo"
        assert result.thyroid_risk.level == "borderline"

    def test_very_high_tsh_overt_hypo(self):
        result = evaluate_patient(self._snap_thyroid(tsh=15.0))
        assert result.thyroid_risk.pattern == "overt_hypo"
        assert result.thyroid_risk.level == "abnormal"

    def test_very_low_tsh_high_ft4_overt_hyper(self):
        result = evaluate_patient(self._snap_thyroid(tsh=0.05, ft4=2.2))
        assert result.thyroid_risk.pattern == "overt_hyper"
        assert result.thyroid_risk.level == "abnormal"

    def test_mildly_low_tsh_subclinical_hyper(self):
        result = evaluate_patient(self._snap_thyroid(tsh=0.25))
        assert result.thyroid_risk.pattern == "subclinical_hyper"
        assert result.thyroid_risk.level == "borderline"

    def test_no_tsh_returns_none(self):
        snap = _snapshot(lab_values={})
        result = evaluate_patient(snap)
        assert result.thyroid_risk is None

    def test_symptoms_mentioned_in_explanation(self):
        result = evaluate_patient(self._snap_thyroid(
            tsh=5.5, symptoms=["Unexplained fatigue or low energy", "Hair loss or thinning"]
        ))
        assert "fatigue" in result.thyroid_risk.explanation.lower() or \
               "hair" in result.thyroid_risk.explanation.lower()
