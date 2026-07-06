"""
Input validator — pure functions that return a list of human-readable error strings.

Design principle: return ALL errors at once (not fail-fast) so the user can fix
everything in a single pass rather than resubmitting the form multiple times.

Two-layer validation strategy:
  Layer 1 (here): called from the Streamlit form before any DB write.
                  Shows friendly messages inline.
  Layer 2 (schema.sql NOT NULL + CHECK constraints): DB-level safety net.
                  Catches anything that bypasses the form (e.g. direct API calls).

These functions are pure — no I/O, no imports beyond stdlib — so they are
trivially unit-testable without mocking anything.
"""

import re
from datetime import date, datetime

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ── Patient Profile ────────────────────────────────────────────────────────────

def validate_profile(data: dict) -> list[str]:
    """
    Validate patient profile form data.

    Args:
        data: dict with keys: name, date_of_birth, gender, height_cm, weight_kg.
              Optional keys: blood_type, emergency_contact.

    Returns:
        List of error strings. Empty list means the data is valid.
    """
    errors: list[str] = []

    # Name — required, 2–100 chars
    name = (data.get("name") or "").strip()
    if not name:
        errors.append("Full name is required.")
    elif len(name) < 2:
        errors.append("Full name must be at least 2 characters.")
    elif len(name) > 100:
        errors.append("Full name must be 100 characters or fewer.")

    # Date of birth — required, valid past date, age 1–120
    dob_str = (data.get("date_of_birth") or "").strip()
    if not dob_str:
        errors.append("Date of birth is required.")
    else:
        dob_error = _validate_dob(dob_str)
        if dob_error:
            errors.append(dob_error)

    # Gender — required, must pick from known options
    gender = (data.get("gender") or "").strip()
    valid_genders = {"Male", "Female", "Non-binary", "Prefer not to say"}
    if not gender:
        errors.append("Gender is required.")
    elif gender not in valid_genders:
        errors.append(f"Gender must be one of: {', '.join(sorted(valid_genders))}.")

    # Height — required, 50–250 cm
    height = data.get("height_cm")
    if height is None or height == "":
        errors.append("Height is required.")
    else:
        try:
            h = float(height)
            if not (50 <= h <= 250):
                errors.append("Height must be between 50 and 250 cm.")
        except (TypeError, ValueError):
            errors.append("Height must be a number.")

    # Weight — required, 1–300 kg
    weight = data.get("weight_kg")
    if weight is None or weight == "":
        errors.append("Weight is required.")
    else:
        try:
            w = float(weight)
            if not (1 <= w <= 300):
                errors.append("Weight must be between 1 and 300 kg.")
        except (TypeError, ValueError):
            errors.append("Weight must be a number.")

    # Notification email — optional, but must be valid format if provided
    email = (data.get("notification_email") or "").strip()
    if email and not _EMAIL_RE.match(email):
        errors.append("Report email must be a valid email address (e.g. jane@example.com).")

    return errors


def _validate_dob(dob_str: str) -> str:
    """Return error string or empty string for a date-of-birth value."""
    try:
        dob = date.fromisoformat(dob_str)
    except ValueError:
        return "Date of birth must be in YYYY-MM-DD format."

    today = date.today()
    if dob >= today:
        return "Date of birth must be in the past."

    age_years = (today - dob).days / 365.25
    if age_years < 1:
        return "Patient must be at least 1 year old."
    if age_years > 120:
        return "Date of birth is too far in the past (age > 120 years)."

    return ""


# ── PDF Upload ─────────────────────────────────────────────────────────────────

def validate_pdf_upload(filename: str, file_size_bytes: int, doc_type: str) -> list[str]:
    """
    Validate a PDF file upload before sending to Supabase Storage.

    Args:
        filename:        Original filename from the uploader.
        file_size_bytes: File size in bytes.
        doc_type:        User-selected document category.

    Returns:
        List of error strings. Empty list means the upload is valid.
    """
    errors: list[str] = []

    max_bytes = 50 * 1024 * 1024  # 50 MB

    if not filename:
        errors.append("Please select a file to upload.")
    elif not filename.lower().endswith(".pdf"):
        errors.append("Only PDF files are accepted. Please upload a .pdf file.")

    if file_size_bytes <= 0:
        errors.append("The selected file appears to be empty.")
    elif file_size_bytes > max_bytes:
        size_mb = file_size_bytes / (1024 * 1024)
        errors.append(f"File size ({size_mb:.1f} MB) exceeds the 50 MB limit.")

    valid_doc_types = {"lab_result", "prescription", "imaging", "summary", "other"}
    if not doc_type:
        errors.append("Please select a document type (lab result, prescription, etc.).")
    elif doc_type not in valid_doc_types:
        errors.append(f"Document type must be one of: {', '.join(sorted(valid_doc_types))}.")

    return errors


# ── Wearable Upload ────────────────────────────────────────────────────────────

def validate_wearable_upload(filename: str, file_size_bytes: int) -> list[str]:
    """
    Validate an Apple Health export file before parsing.

    Args:
        filename:        Original filename from the uploader.
        file_size_bytes: File size in bytes.

    Returns:
        List of error strings. Empty list means the upload is valid.
    """
    errors: list[str] = []

    max_bytes = 200 * 1024 * 1024  # 200 MB — exports can be large

    if not filename:
        errors.append("Please select a file to upload.")
    else:
        ext = filename.lower().rsplit(".", 1)[-1]
        if ext not in ("zip", "xml"):
            errors.append(
                "Apple Health exports must be .zip or .xml files. "
                "Export from: iPhone Health app → share → Export All Health Data."
            )

    if file_size_bytes <= 0:
        errors.append("The selected file appears to be empty.")
    elif file_size_bytes > max_bytes:
        size_mb = file_size_bytes / (1024 * 1024)
        errors.append(
            f"File size ({size_mb:.0f} MB) exceeds the 200 MB limit. "
            "Consider exporting a shorter date range from the Health app."
        )

    return errors
