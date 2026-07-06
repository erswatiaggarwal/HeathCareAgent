"""
Patient profile store — CRUD operations against the Supabase `patients` table.

Why Supabase over SQLite: patient profiles must survive server restarts and be
accessible from multiple devices. SQLite is a local file — unsuitable for any
cloud deployment. Supabase gives cloud PostgreSQL with row-level security so
each patient can only read and write their own row.

BMI is calculated server-side here (never trusted from the client form) to ensure
the stored value is always consistent with height and weight.
"""

from datetime import datetime, timezone

from db.supabase_client import get_client
from patient.bmi_calculator import calculate_bmi


def save_profile(user_id: str, data: dict) -> None:
    """
    Upsert (insert or update) a patient profile.

    Args:
        user_id: Supabase auth UID — becomes the primary key.
        data:    Dict with keys matching the patients table columns.
                 Must include: name, date_of_birth, gender, height_cm, weight_kg.

    Raises:
        Exception: Propagates any Supabase error (e.g. constraint violation).
    """
    # Always recalculate BMI from the submitted height + weight — never trust
    # a client-provided BMI value (it could be stale or tampered).
    bmi = calculate_bmi(
        height_cm=float(data["height_cm"]),
        weight_kg=float(data["weight_kg"]),
    )

    row = {
        "user_id":           user_id,
        "name":              data["name"].strip(),
        "date_of_birth":     data["date_of_birth"],
        "gender":            data["gender"],
        "height_cm":         float(data["height_cm"]),
        "weight_kg":         float(data["weight_kg"]),
        "bmi":               bmi,
        "blood_type":               data.get("blood_type") or None,
        "emergency_contact":        data.get("emergency_contact") or None,
        "notification_email":       data.get("notification_email") or None,
        "provider_name":            data.get("provider_name") or None,
        "provider_phone":           data.get("provider_phone") or None,
        "provider_email":           data.get("provider_email") or None,
        "provider_scheduling_url":  data.get("provider_scheduling_url") or None,
        "updated_at":               datetime.now(timezone.utc).isoformat(),
    }

    sb = get_client()
    # upsert: inserts if user_id doesn't exist, updates if it does.
    # on_conflict="user_id" targets the PRIMARY KEY constraint.
    sb.table("patients").upsert(row, on_conflict="user_id").execute()


def load_profile(user_id: str) -> dict | None:
    """
    Load the patient profile for user_id.

    Returns:
        Profile dict, or None if no profile has been saved yet.
    """
    sb = get_client()
    resp = (
        sb.table("patients")
        .select("*")
        .eq("user_id", user_id)
        .maybe_single()
        .execute()
    )
    return resp.data if resp is not None else None


def profile_exists(user_id: str) -> bool:
    """Return True if a profile row exists for this user."""
    return load_profile(user_id) is not None


def delete_profile(user_id: str) -> None:
    """
    Hard-delete the patient profile and all associated data (documents,
    wearable readings, chunks) via CASCADE foreign keys in the schema.

    This is a destructive operation — only called from account deletion flow.
    """
    sb = get_client()
    sb.table("patients").delete().eq("user_id", user_id).execute()
