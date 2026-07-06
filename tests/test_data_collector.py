"""
Unit tests for clinician/data_collector.py.

Covers:
  - collect_patient_data() assembles PatientSnapshot from all three tiers
  - _compute_age() returns correct age from ISO date-of-birth string
  - _normalise_gender() maps various inputs to canonical strings
  - Profile fields correctly propagated to snapshot
  - Wearable KPIs attached to snapshot
  - Lab values extracted from chunk text (not stored as DB columns)
  - Graceful handling of missing profile / no wearable / no chunks
  - data_sources provenance strings populated correctly
  - profile dict stored in snapshot.profile for downstream modules
"""

import pytest
from datetime import date
from unittest.mock import patch, MagicMock

from clinician.data_collector import (
    collect_patient_data,
    PatientSnapshot,
    WellnessIntake,
    _compute_age,
    _normalise_gender,
)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _profile(dob="1985-03-15", gender="female", bmi=22.8):
    return {
        "user_id":       "u1",
        "name":          "Carol Test",
        "date_of_birth": dob,
        "gender":        gender,
        "height_cm":     165.0,
        "weight_kg":     62.0,
        "bmi":           bmi,
        "blood_type":    "A+",
        "notification_email": "carol@example.com",
        "provider_name": "Dr. Smith",
        "provider_email": "dr@clinic.com",
    }


def _wearable():
    return {
        "steps":             {"avg": 8500.0, "min": 4000.0, "max": 14000.0, "unit": "count", "days": 28},
        "resting_heart_rate":{"avg": 66.0,   "min": 56.0,  "max": 80.0,  "unit": "bpm", "days": 28},
        "sleep":             {"avg": 7.5,    "min": 5.5,   "max": 9.0,   "unit": "hr",  "days": 28},
    }


def _lab_chunks():
    return [
        {
            "content": "LDL Cholesterol: 128 mg/dL\nHDL Cholesterol: 54 mg/dL\n"
                       "Total Cholesterol: 192 mg/dL\nTriglycerides: 138 mg/dL\n"
                       "Fasting Glucose: 94 mg/dL",
            "metadata": {"filename": "lipid_jan.pdf", "doc_type": "lab_result",
                         "report_date": "2026-01-15", "page_number": 1, "is_table": True},
        },
        {
            "content": "TSH: 2.1 mIU/L\nFree T4: 1.2 ng/dL\nFree T3: 3.1 pg/mL",
            "metadata": {"filename": "thyroid_jan.pdf", "doc_type": "lab_result",
                         "report_date": "2026-01-20", "page_number": 1, "is_table": True},
        },
    ]


def _wellness():
    return WellnessIntake(
        wellness_text="Feeling fine.",
        symptoms=["Fatigue"],
        smoking=False, diabetes=False, bp_medication=False,
        use_cases=["cardiovascular"],
    )


def _mock_full(mock_profile, mock_kpis, mock_client):
    mock_profile.return_value = _profile()
    mock_kpis.return_value    = _wearable()
    sb = MagicMock()
    sb.table.return_value.select.return_value.eq.return_value.execute.return_value = \
        MagicMock(data=_lab_chunks())
    mock_client.return_value = sb


# ── _compute_age ───────────────────────────────────────────────────────────────

class TestComputeAge:
    def test_returns_none_for_none_input(self):
        assert _compute_age(None) is None

    def test_returns_none_for_empty_string(self):
        assert _compute_age("") is None

    def test_returns_none_for_invalid_date(self):
        assert _compute_age("not-a-date") is None

    def test_correct_age_born_1990(self):
        age = _compute_age("1990-01-01")
        today = date.today()
        expected = today.year - 1990 - ((today.month, today.day) < (1, 1))
        assert age == expected

    def test_correct_age_from_born_1985(self):
        age = _compute_age("1985-03-15")
        assert age is not None
        assert 38 <= age <= 43   # valid range for current year

    def test_birthday_in_future_this_year(self):
        # DOB on Dec 31 — should be one year younger than naive subtraction
        age = _compute_age("1990-12-31")
        today = date.today()
        # If today is before Dec 31, birthday hasn't occurred yet this year
        expected = today.year - 1990 - ((today.month, today.day) < (12, 31))
        assert age == expected


# ── _normalise_gender ──────────────────────────────────────────────────────────

class TestNormaliseGender:
    def test_female_full(self):
        assert _normalise_gender("female") == "female"

    def test_female_short(self):
        assert _normalise_gender("f") == "female"

    def test_female_woman(self):
        assert _normalise_gender("woman") == "female"

    def test_female_uppercase(self):
        assert _normalise_gender("Female") == "female"

    def test_male_full(self):
        assert _normalise_gender("male") == "male"

    def test_male_short(self):
        assert _normalise_gender("m") == "male"

    def test_male_man(self):
        assert _normalise_gender("man") == "male"

    def test_other_non_standard(self):
        assert _normalise_gender("non-binary") == "other"

    def test_empty_returns_none(self):
        assert _normalise_gender("") is None

    def test_whitespace_returns_none(self):
        assert _normalise_gender("   ") is None


# ── collect_patient_data ───────────────────────────────────────────────────────

class TestCollectPatientData:
    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_profile_fields_populated(self, mc, mk, mp):
        _mock_full(mp, mk, mc)
        snap = collect_patient_data("u1", _wellness())
        assert snap.gender == "female"
        assert snap.bmi == 22.8
        assert snap.blood_type == "A+"

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_age_computed_from_dob(self, mc, mk, mp):
        _mock_full(mp, mk, mc)
        snap = collect_patient_data("u1", _wellness())
        assert snap.age is not None
        assert snap.age >= 38

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_wearable_kpis_attached(self, mc, mk, mp):
        _mock_full(mp, mk, mc)
        snap = collect_patient_data("u1", _wellness())
        assert "steps" in snap.wearable
        assert snap.wearable["steps"]["avg"] == 8500.0

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_lab_values_extracted_from_chunks(self, mc, mk, mp):
        _mock_full(mp, mk, mc)
        snap = collect_patient_data("u1", _wellness())
        assert "ldl" in snap.lab_values
        assert "tsh" in snap.lab_values
        assert snap.lab_values["ldl"].normalised_value == 128.0

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_profile_dict_stored_in_snapshot(self, mc, mk, mp):
        _mock_full(mp, mk, mc)
        snap = collect_patient_data("u1", _wellness())
        assert snap.profile.get("provider_name") == "Dr. Smith"
        assert snap.profile.get("provider_email") == "dr@clinic.com"

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_intake_attached_to_snapshot(self, mc, mk, mp):
        _mock_full(mp, mk, mc)
        w = _wellness()
        snap = collect_patient_data("u1", w)
        assert snap.intake is w

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_data_sources_includes_profile(self, mc, mk, mp):
        _mock_full(mp, mk, mc)
        snap = collect_patient_data("u1", _wellness())
        combined = " ".join(snap.data_sources)
        assert "Profile" in combined

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_data_sources_includes_lab(self, mc, mk, mp):
        _mock_full(mp, mk, mc)
        snap = collect_patient_data("u1", _wellness())
        combined = " ".join(snap.data_sources)
        assert "lab" in combined.lower() or "report" in combined.lower()

    @patch("clinician.data_collector.load_profile", return_value=None)
    @patch("clinician.data_collector.get_kpis",    return_value={})
    @patch("clinician.data_collector.get_client")
    def test_graceful_when_no_profile(self, mc, mk, mp):
        sb = MagicMock()
        sb.table.return_value.select.return_value.eq.return_value.execute.return_value = \
            MagicMock(data=[])
        mc.return_value = sb
        snap = collect_patient_data("u1", _wellness())
        assert snap.age is None
        assert snap.gender is None
        assert snap.bmi is None

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis", return_value={})
    @patch("clinician.data_collector.get_client")
    def test_empty_wearable_when_none_available(self, mc, mk, mp):
        _mock_full(mp, mk, mc)
        mk.return_value = {}
        snap = collect_patient_data("u1", _wellness())
        assert snap.wearable == {}

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_empty_lab_values_when_no_chunks(self, mc, mk, mp):
        mp.return_value = _profile()
        mk.return_value = {}
        sb = MagicMock()
        sb.table.return_value.select.return_value.eq.return_value.execute.return_value = \
            MagicMock(data=[])
        mc.return_value = sb
        snap = collect_patient_data("u1", _wellness())
        assert snap.lab_values == {}
