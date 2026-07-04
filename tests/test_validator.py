"""
Unit tests for patient/validator.py.

All pure-logic tests — no external dependencies, no mocking needed.

Test coverage:
  - validate_profile: all required fields, range checks, date validation
  - validate_pdf_upload: file type, size, doc_type
  - validate_wearable_upload: file type, size
  - All error messages return ALL errors at once (not fail-fast)
"""

import pytest
from datetime import date, timedelta
from patient.validator import validate_profile, validate_pdf_upload, validate_wearable_upload


# ── Helpers ────────────────────────────────────────────────────────────────────

def valid_profile() -> dict:
    """Return a known-good profile dict for use as a baseline in tests."""
    return {
        "name":          "Jane Smith",
        "date_of_birth": "1990-06-15",
        "gender":        "Female",
        "height_cm":     165.0,
        "weight_kg":     65.0,
    }


# ── validate_profile ────────────────────────────────────────────────────────────

class TestValidateProfile:

    def test_valid_profile_returns_no_errors(self):
        assert validate_profile(valid_profile()) == []

    def test_optional_fields_accepted(self):
        data = {**valid_profile(), "blood_type": "A+", "emergency_contact": "Mom — 555-1234"}
        assert validate_profile(data) == []

    def test_missing_name(self):
        data = {**valid_profile(), "name": ""}
        errors = validate_profile(data)
        assert any("name" in e.lower() for e in errors)

    def test_name_too_short(self):
        data = {**valid_profile(), "name": "J"}
        errors = validate_profile(data)
        assert any("2 characters" in e for e in errors)

    def test_name_too_long(self):
        data = {**valid_profile(), "name": "A" * 101}
        errors = validate_profile(data)
        assert any("100 characters" in e for e in errors)

    def test_missing_dob(self):
        data = {**valid_profile(), "date_of_birth": ""}
        errors = validate_profile(data)
        assert any("birth" in e.lower() for e in errors)

    def test_future_dob(self):
        future = (date.today() + timedelta(days=1)).isoformat()
        data = {**valid_profile(), "date_of_birth": future}
        errors = validate_profile(data)
        assert any("past" in e.lower() for e in errors)

    def test_invalid_dob_format(self):
        data = {**valid_profile(), "date_of_birth": "15/06/1990"}
        errors = validate_profile(data)
        assert any("format" in e.lower() or "YYYY-MM-DD" in e for e in errors)

    def test_too_old_dob(self):
        ancient = "1800-01-01"
        data = {**valid_profile(), "date_of_birth": ancient}
        errors = validate_profile(data)
        assert any("120" in e for e in errors)

    def test_missing_gender(self):
        data = {**valid_profile(), "gender": ""}
        errors = validate_profile(data)
        assert any("gender" in e.lower() for e in errors)

    def test_invalid_gender(self):
        data = {**valid_profile(), "gender": "Unknown"}
        errors = validate_profile(data)
        assert any("gender" in e.lower() for e in errors)

    def test_missing_height(self):
        data = {**valid_profile(), "height_cm": None}
        errors = validate_profile(data)
        assert any("height" in e.lower() for e in errors)

    def test_height_too_small(self):
        data = {**valid_profile(), "height_cm": 49.0}
        errors = validate_profile(data)
        assert any("50" in e for e in errors)

    def test_height_too_large(self):
        data = {**valid_profile(), "height_cm": 251.0}
        errors = validate_profile(data)
        assert any("250" in e for e in errors)

    def test_missing_weight(self):
        data = {**valid_profile(), "weight_kg": None}
        errors = validate_profile(data)
        assert any("weight" in e.lower() for e in errors)

    def test_weight_too_small(self):
        data = {**valid_profile(), "weight_kg": 0.5}
        errors = validate_profile(data)
        assert any("1" in e for e in errors)

    def test_all_errors_returned_at_once(self):
        """All fields missing → must return multiple errors, not just the first."""
        data = {"name": "", "date_of_birth": "", "gender": "", "height_cm": None, "weight_kg": None}
        errors = validate_profile(data)
        assert len(errors) >= 5, f"Expected ≥5 errors, got {len(errors)}: {errors}"


# ── validate_pdf_upload ─────────────────────────────────────────────────────────

class TestValidatePdfUpload:

    def test_valid_upload(self):
        assert validate_pdf_upload("bloodwork.pdf", 1_000_000, "lab_result") == []

    def test_missing_file(self):
        errors = validate_pdf_upload("", 0, "lab_result")
        assert any("file" in e.lower() for e in errors)

    def test_wrong_extension(self):
        errors = validate_pdf_upload("report.docx", 500_000, "lab_result")
        assert any("pdf" in e.lower() for e in errors)

    def test_file_too_large(self):
        big = 51 * 1024 * 1024   # 51 MB
        errors = validate_pdf_upload("large.pdf", big, "lab_result")
        assert any("50" in e for e in errors)

    def test_empty_file(self):
        errors = validate_pdf_upload("empty.pdf", 0, "lab_result")
        assert any("empty" in e.lower() for e in errors)

    def test_missing_doc_type(self):
        errors = validate_pdf_upload("report.pdf", 500_000, "")
        assert any("type" in e.lower() for e in errors)

    def test_invalid_doc_type(self):
        errors = validate_pdf_upload("report.pdf", 500_000, "xray_results")
        assert any("type" in e.lower() for e in errors)

    def test_all_valid_doc_types_accepted(self):
        for dt in ("lab_result", "prescription", "imaging", "summary", "other"):
            errors = validate_pdf_upload("report.pdf", 1_000_000, dt)
            assert errors == [], f"Expected no errors for doc_type='{dt}'"


# ── validate_wearable_upload ────────────────────────────────────────────────────

class TestValidateWearableUpload:

    def test_valid_zip(self):
        assert validate_wearable_upload("export.zip", 10_000_000) == []

    def test_valid_xml(self):
        assert validate_wearable_upload("export.xml", 5_000_000) == []

    def test_wrong_extension(self):
        errors = validate_wearable_upload("health.json", 1_000_000)
        assert any("zip" in e.lower() or "xml" in e.lower() for e in errors)

    def test_file_too_large(self):
        big = 201 * 1024 * 1024   # 201 MB
        errors = validate_wearable_upload("export.zip", big)
        assert any("200" in e for e in errors)

    def test_empty_file(self):
        errors = validate_wearable_upload("export.zip", 0)
        assert any("empty" in e.lower() for e in errors)

    def test_missing_filename(self):
        errors = validate_wearable_upload("", 1_000_000)
        assert any("file" in e.lower() for e in errors)
