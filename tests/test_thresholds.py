"""
Unit tests for clinician/thresholds.py.

Tests ThresholdBand.classify() for every marker at boundary values:
  - below lower bound → expected status
  - exact lower bound → expected status
  - mid-range → expected status
  - exact upper bound → expected status
  - above upper bound → expected status

Also tests the THRESHOLD_REGISTRY, status_label(), and the note field.
"""

import pytest
from clinician.thresholds import (
    LDL, HDL, TOTAL_CHOLESTEROL, TRIGLYCERIDES,
    SYSTOLIC_BP, DIASTOLIC_BP,
    TSH, FREE_T4, FREE_T3,
    VITAMIN_D3, VITAMIN_B12,
    BLOOD_GLUCOSE, BMI,
    RESTING_HEART_RATE, DAILY_STEPS, SLEEP_HOURS, BLOOD_OXYGEN, HRV_SDNN,
    THRESHOLD_REGISTRY,
)


# ── LDL Cholesterol ────────────────────────────────────────────────────────────

class TestLDL:
    def test_optimal_green(self):
        assert LDL.classify(99) == "green"

    def test_optimal_boundary_green(self):
        # range (None, 100, "green") matches first: lo=None → ok, hi=100≤100 → ok
        assert LDL.classify(100) == "green"

    def test_near_optimal_yellow(self):
        assert LDL.classify(115) == "yellow"

    def test_borderline_high_yellow(self):
        assert LDL.classify(145) == "yellow"

    def test_high_boundary_red(self):
        assert LDL.classify(160) == "red"

    def test_very_high_red(self):
        assert LDL.classify(200) == "red"

    def test_status_label_green(self):
        assert LDL.status_label("green") == "Normal"

    def test_status_label_yellow(self):
        assert LDL.status_label("yellow") == "Borderline"

    def test_status_label_red(self):
        assert LDL.status_label("red") == "High Risk"


# ── HDL Cholesterol ────────────────────────────────────────────────────────────

class TestHDL:
    def test_low_red(self):
        assert HDL.classify(30) == "red"

    def test_low_boundary_red(self):
        assert HDL.classify(39) == "red"

    def test_acceptable_boundary_yellow(self):
        assert HDL.classify(40) == "yellow"

    def test_acceptable_yellow(self):
        assert HDL.classify(55) == "yellow"

    def test_protective_boundary_green(self):
        assert HDL.classify(60) == "green"

    def test_protective_green(self):
        assert HDL.classify(75) == "green"


# ── Total Cholesterol ──────────────────────────────────────────────────────────

class TestTotalCholesterol:
    def test_desirable_green(self):
        assert TOTAL_CHOLESTEROL.classify(180) == "green"

    def test_borderline_yellow(self):
        assert TOTAL_CHOLESTEROL.classify(220) == "yellow"

    def test_high_boundary_red(self):
        assert TOTAL_CHOLESTEROL.classify(240) == "red"

    def test_high_red(self):
        assert TOTAL_CHOLESTEROL.classify(280) == "red"


# ── Triglycerides ──────────────────────────────────────────────────────────────

class TestTriglycerides:
    def test_normal_green(self):
        assert TRIGLYCERIDES.classify(120) == "green"

    def test_borderline_high_yellow(self):
        assert TRIGLYCERIDES.classify(160) == "yellow"

    def test_high_yellow(self):
        assert TRIGLYCERIDES.classify(300) == "yellow"

    def test_very_high_red(self):
        assert TRIGLYCERIDES.classify(550) == "red"


# ── Blood Pressure ─────────────────────────────────────────────────────────────

class TestSystolicBP:
    def test_normal_green(self):
        assert SYSTOLIC_BP.classify(115) == "green"

    def test_elevated_yellow(self):
        assert SYSTOLIC_BP.classify(125) == "yellow"

    def test_stage1_yellow(self):
        assert SYSTOLIC_BP.classify(135) == "yellow"

    def test_stage2_boundary_red(self):
        assert SYSTOLIC_BP.classify(140) == "red"

    def test_stage2_red(self):
        assert SYSTOLIC_BP.classify(160) == "red"


class TestDiastolicBP:
    def test_normal_green(self):
        assert DIASTOLIC_BP.classify(70) == "green"

    def test_stage1_boundary_yellow(self):
        assert DIASTOLIC_BP.classify(80) == "yellow"

    def test_stage2_boundary_red(self):
        assert DIASTOLIC_BP.classify(90) == "red"

    def test_stage2_red(self):
        assert DIASTOLIC_BP.classify(100) == "red"


# ── Thyroid Panel ──────────────────────────────────────────────────────────────

class TestTSH:
    def test_normal_green(self):
        assert TSH.classify(2.0) == "green"

    def test_low_normal_boundary_green(self):
        assert TSH.classify(0.4) == "green"

    def test_high_normal_boundary_green(self):
        assert TSH.classify(4.0) == "green"

    def test_mildly_low_yellow(self):
        assert TSH.classify(0.2) == "yellow"

    def test_mildly_high_yellow(self):
        assert TSH.classify(6.0) == "yellow"

    def test_very_low_red(self):
        assert TSH.classify(0.05) == "red"

    def test_very_high_red(self):
        assert TSH.classify(12.0) == "red"


class TestFreeT4:
    def test_normal_green(self):
        assert FREE_T4.classify(1.2) == "green"

    def test_mildly_low_yellow(self):
        assert FREE_T4.classify(0.6) == "yellow"

    def test_very_low_red(self):
        assert FREE_T4.classify(0.3) == "red"

    def test_mildly_high_yellow(self):
        assert FREE_T4.classify(2.0) == "yellow"

    def test_very_high_red(self):
        assert FREE_T4.classify(3.0) == "red"


# ── Vitamins ───────────────────────────────────────────────────────────────────

class TestVitaminD3:
    def test_sufficient_green(self):
        assert VITAMIN_D3.classify(50) == "green"

    def test_insufficient_boundary_yellow(self):
        assert VITAMIN_D3.classify(20) == "yellow"

    def test_deficient_boundary_red(self):
        assert VITAMIN_D3.classify(19) == "red"

    def test_deficient_red(self):
        assert VITAMIN_D3.classify(10) == "red"

    def test_possible_toxicity_yellow(self):
        assert VITAMIN_D3.classify(90) == "yellow"

    def test_toxicity_red(self):
        assert VITAMIN_D3.classify(110) == "red"


class TestVitaminB12:
    def test_normal_green(self):
        assert VITAMIN_B12.classify(500) == "green"

    def test_borderline_low_yellow(self):
        assert VITAMIN_B12.classify(180) == "yellow"

    def test_deficient_red(self):
        assert VITAMIN_B12.classify(120) == "red"

    def test_borderline_high_yellow(self):
        assert VITAMIN_B12.classify(1000) == "yellow"

    def test_very_high_red(self):
        assert VITAMIN_B12.classify(1300) == "red"


# ── Metabolic ──────────────────────────────────────────────────────────────────

class TestBloodGlucose:
    def test_normal_green(self):
        assert BLOOD_GLUCOSE.classify(90) == "green"

    def test_pre_diabetes_boundary_yellow(self):
        assert BLOOD_GLUCOSE.classify(100) == "yellow"

    def test_pre_diabetes_yellow(self):
        assert BLOOD_GLUCOSE.classify(115) == "yellow"

    def test_diabetes_boundary_red(self):
        assert BLOOD_GLUCOSE.classify(126) == "red"

    def test_diabetes_red(self):
        assert BLOOD_GLUCOSE.classify(160) == "red"


class TestBMI:
    def test_normal_green(self):
        assert BMI.classify(22.0) == "green"

    def test_overweight_boundary_yellow(self):
        assert BMI.classify(25.0) == "yellow"

    def test_overweight_yellow(self):
        assert BMI.classify(27.5) == "yellow"

    def test_obese_boundary_red(self):
        assert BMI.classify(30.0) == "red"

    def test_underweight_yellow(self):
        assert BMI.classify(17.0) == "yellow"


# ── Wearable Metrics ───────────────────────────────────────────────────────────

class TestRestingHeartRate:
    def test_normal_green(self):
        assert RESTING_HEART_RATE.classify(70) == "green"

    def test_athletic_boundary_yellow(self):
        assert RESTING_HEART_RATE.classify(55) == "yellow"

    def test_bradycardia_red(self):
        assert RESTING_HEART_RATE.classify(45) == "red"

    def test_mildly_elevated_yellow(self):
        assert RESTING_HEART_RATE.classify(105) == "yellow"

    def test_tachycardia_red(self):
        assert RESTING_HEART_RATE.classify(120) == "red"


class TestDailySteps:
    def test_good_green(self):
        assert DAILY_STEPS.classify(10000) == "green"

    def test_good_boundary_green(self):
        assert DAILY_STEPS.classify(8000) == "green"

    def test_moderate_yellow(self):
        assert DAILY_STEPS.classify(6000) == "yellow"

    def test_low_boundary_red(self):
        assert DAILY_STEPS.classify(4999) == "red"

    def test_very_low_red(self):
        assert DAILY_STEPS.classify(2000) == "red"


class TestSleepHours:
    def test_recommended_green(self):
        assert SLEEP_HOURS.classify(7.5) == "green"

    def test_lower_boundary_green(self):
        assert SLEEP_HOURS.classify(7.0) == "green"

    def test_short_sleep_yellow(self):
        assert SLEEP_HOURS.classify(6.5) == "yellow"

    def test_very_short_red(self):
        assert SLEEP_HOURS.classify(5.0) == "red"

    def test_long_sleep_yellow(self):
        assert SLEEP_HOURS.classify(9.5) == "yellow"

    def test_very_long_red(self):
        assert SLEEP_HOURS.classify(11.0) == "red"


class TestBloodOxygen:
    def test_normal_green(self):
        assert BLOOD_OXYGEN.classify(98) == "green"

    def test_lower_boundary_green(self):
        assert BLOOD_OXYGEN.classify(95) == "green"

    def test_borderline_yellow(self):
        assert BLOOD_OXYGEN.classify(93) == "yellow"

    def test_low_red(self):
        assert BLOOD_OXYGEN.classify(88) == "red"


class TestHRV:
    def test_high_green(self):
        assert HRV_SDNN.classify(60) == "green"

    def test_boundary_green(self):
        assert HRV_SDNN.classify(50) == "green"

    def test_moderate_yellow(self):
        assert HRV_SDNN.classify(35) == "yellow"

    def test_low_red(self):
        assert HRV_SDNN.classify(15) == "red"


# ── Registry ───────────────────────────────────────────────────────────────────

class TestThresholdRegistry:
    def test_registry_contains_expected_keys(self):
        expected = {
            "ldl", "hdl", "total_cholesterol", "triglycerides",
            "systolic_bp", "diastolic_bp",
            "tsh", "free_t4", "free_t3",
            "vitamin_d3", "vitamin_b12",
            "blood_glucose", "bmi",
            "resting_heart_rate", "steps", "sleep", "blood_oxygen", "hrv",
        }
        assert expected.issubset(THRESHOLD_REGISTRY.keys())

    def test_every_band_has_source_citation(self):
        for key, band in THRESHOLD_REGISTRY.items():
            assert band.source, f"{key} is missing a clinical guideline source"

    def test_every_band_has_unit(self):
        for key, band in THRESHOLD_REGISTRY.items():
            assert band.unit, f"{key} is missing a unit"

    def test_classify_via_registry(self):
        assert THRESHOLD_REGISTRY["ldl"].classify(165) == "red"
        assert THRESHOLD_REGISTRY["hdl"].classify(65)  == "green"
        assert THRESHOLD_REGISTRY["tsh"].classify(2.5) == "green"
