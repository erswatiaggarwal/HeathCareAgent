"""
Unit tests for patient/profile_store.py — using mocked Supabase client.

Why mock Supabase: profile_store tests should verify our code's logic, not
Supabase's infrastructure. Running tests against a live DB would be slow,
require credentials in CI, and be flaky if Supabase is down.

The mock chain mirrors the supabase-py fluent API:
  client.table("patients").upsert({...}).execute()  → mocked at the table() level.

Test coverage:
  - save_profile: calls upsert with correct BMI, correct columns
  - load_profile: returns data when found, None when not found
  - profile_exists: True/False based on load_profile result
  - BMI is always recalculated server-side (never trusts client-provided value)
"""

from unittest.mock import MagicMock, patch

import pytest

from patient.profile_store import delete_profile, load_profile, profile_exists, save_profile


def _mock_sb():
    """Return a MagicMock that mimics the supabase-py fluent query builder."""
    sb = MagicMock()
    # Chain: sb.table().upsert().execute() / sb.table().select().eq().maybe_single().execute()
    table  = MagicMock()
    query  = MagicMock()
    result = MagicMock()
    result.data = None         # overridden per test

    sb.table.return_value    = table
    table.upsert.return_value = query
    table.select.return_value = query
    table.delete.return_value = query
    query.upsert.return_value  = query
    query.select.return_value  = query
    query.delete.return_value  = query
    query.eq.return_value      = query
    query.maybe_single.return_value = query
    query.execute.return_value = result

    return sb, result


VALID_DATA = {
    "name":          "Jane Smith",
    "date_of_birth": "1990-06-15",
    "gender":        "Female",
    "height_cm":     165.0,
    "weight_kg":     65.0,
}


class TestSaveProfile:

    @patch("patient.profile_store.get_client")
    def test_calls_upsert(self, mock_get_client):
        sb, _ = _mock_sb()
        mock_get_client.return_value = sb
        save_profile("user-123", VALID_DATA)
        sb.table.assert_called_with("patients")
        sb.table().upsert.assert_called_once()

    @patch("patient.profile_store.get_client")
    def test_bmi_is_calculated_not_trusted(self, mock_get_client):
        """BMI must be recalculated from height/weight, not taken from input data."""
        sb, _ = _mock_sb()
        mock_get_client.return_value = sb

        # Supply a deliberately wrong BMI in the input — it should be ignored
        data_with_wrong_bmi = {**VALID_DATA, "bmi": 99.9}
        save_profile("user-123", data_with_wrong_bmi)

        call_args = sb.table().upsert.call_args[0][0]
        # Correct BMI for 165cm, 65kg = 23.9
        assert abs(call_args["bmi"] - 23.9) < 0.5, (
            f"Expected BMI ~23.9, got {call_args['bmi']}"
        )

    @patch("patient.profile_store.get_client")
    def test_upsert_includes_user_id(self, mock_get_client):
        sb, _ = _mock_sb()
        mock_get_client.return_value = sb
        save_profile("user-abc", VALID_DATA)
        call_args = sb.table().upsert.call_args[0][0]
        assert call_args["user_id"] == "user-abc"

    @patch("patient.profile_store.get_client")
    def test_optional_fields_stored_as_none_when_missing(self, mock_get_client):
        sb, _ = _mock_sb()
        mock_get_client.return_value = sb
        save_profile("user-123", VALID_DATA)  # no blood_type or emergency_contact
        call_args = sb.table().upsert.call_args[0][0]
        assert call_args["blood_type"]        is None
        assert call_args["emergency_contact"] is None

    @patch("patient.profile_store.get_client")
    def test_optional_fields_stored_when_provided(self, mock_get_client):
        sb, _ = _mock_sb()
        mock_get_client.return_value = sb
        data = {**VALID_DATA, "blood_type": "A+", "emergency_contact": "Mom"}
        save_profile("user-123", data)
        call_args = sb.table().upsert.call_args[0][0]
        assert call_args["blood_type"]        == "A+"
        assert call_args["emergency_contact"] == "Mom"


class TestLoadProfile:

    @patch("patient.profile_store.get_client")
    def test_returns_profile_when_found(self, mock_get_client):
        sb, result = _mock_sb()
        result.data = {**VALID_DATA, "user_id": "user-123", "bmi": 23.9}
        mock_get_client.return_value = sb
        profile = load_profile("user-123")
        assert profile is not None
        assert profile["user_id"] == "user-123"

    @patch("patient.profile_store.get_client")
    def test_returns_none_when_not_found(self, mock_get_client):
        sb, result = _mock_sb()
        result.data = None
        mock_get_client.return_value = sb
        profile = load_profile("nonexistent-user")
        assert profile is None


class TestProfileExists:

    @patch("patient.profile_store.load_profile")
    def test_true_when_profile_exists(self, mock_load):
        mock_load.return_value = {"user_id": "u1", "name": "Jane"}
        assert profile_exists("u1") is True

    @patch("patient.profile_store.load_profile")
    def test_false_when_no_profile(self, mock_load):
        mock_load.return_value = None
        assert profile_exists("new-user") is False


class TestDeleteProfile:

    @patch("patient.profile_store.get_client")
    def test_calls_delete_with_user_id(self, mock_get_client):
        sb, _ = _mock_sb()
        mock_get_client.return_value = sb
        delete_profile("user-123")
        sb.table.assert_called_with("patients")
        sb.table().delete.assert_called_once()
