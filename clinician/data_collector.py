"""
Data collector — assembles a PatientSnapshot from three independent sources:

  Tier 1 — Profile: profile SQL query → age, gender, BMI, blood_type
  Tier 2 — Wearable: reuses wearable.apple_health_parser.get_kpis() → 30-day window
  Tier 3 — Lab values: 1 bulk chunk fetch + clinician/lab_extractor.py regex

All three fetches happen in this module. The caller (pages/7_analysis.py) receives
a PatientSnapshot and never touches DB or regex — clean separation of concerns.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date, timedelta, datetime

from db.supabase_client import get_client
from patient.profile_store import load_profile
from wearable.apple_health_parser import get_kpis
from clinician.lab_extractor import extract_all_markers, LabValue


# ── Data models ────────────────────────────────────────────────────────────────

@dataclass
class WellnessIntake:
    """
    Subjective context collected on Page 6 (Wellness Agent).
    Session-only — never written to Supabase.
    """
    wellness_text:  str                 # free-text: "How are you feeling?"
    symptoms:       list[str]           # from structured checklist
    smoking:        bool
    diabetes:       bool
    bp_medication:  bool
    use_cases:      list[str]           # ["cardiovascular", "thyroid", "all"]


@dataclass
class PatientSnapshot:
    """
    All patient data needed for the clinical evaluation in one struct.
    Produced by collect_patient_data(); consumed by evaluator.evaluate_patient().
    """
    # Profile (Tier 1)
    age:        int | None
    gender:     str | None          # "male" | "female" | "other"
    bmi:        float | None
    blood_type: str | None

    # Wearable KPIs — 30-day (Tier 2)
    # metric_type → {"avg", "min", "max", "days", "unit"}
    wearable: dict[str, dict] = field(default_factory=dict)

    # Lab values — most recent per marker (Tier 3)
    lab_values: dict[str, LabValue] = field(default_factory=dict)

    # Wellness intake from Page 6 (Tier 0 — provided by caller)
    intake: WellnessIntake | None = None

    # Raw profile row — used by report_generator and alert_manager for name/notification_email
    profile: dict = field(default_factory=dict)

    # Provenance strings shown in the "Data Considered" banner
    data_sources: list[str] = field(default_factory=list)


# ── Main entry point ───────────────────────────────────────────────────────────

def collect_patient_data(user_id: str, intake: WellnessIntake) -> PatientSnapshot:
    """
    Fetch all three tiers and return a PatientSnapshot.

    Args:
        user_id: Supabase auth UID.
        intake:  Wellness intake from session_state["wellness_intake"].

    Returns:
        PatientSnapshot ready for evaluate_patient().
    """
    # ── Tier 1: Profile ────────────────────────────────────────────────────────
    profile = load_profile(user_id) or {}

    age    = _compute_age(profile.get("date_of_birth"))
    gender = _normalise_gender(profile.get("gender", ""))
    bmi    = profile.get("bmi")
    bt     = profile.get("blood_type")

    sources: list[str] = []
    if profile:
        parts = []
        if profile.get("name"):
            parts.append(profile["name"])
        if age:
            parts.append(f"{age}{'F' if gender == 'female' else 'M' if gender == 'male' else ''}")
        if bmi:
            parts.append(f"BMI {bmi:.1f}")
        sources.append("Profile (" + ", ".join(parts) + ")" if parts else "Profile")

    # ── Tier 2: Wearable (30-day) ──────────────────────────────────────────────
    wearable_kpis = get_kpis(user_id, days=30)
    if wearable_kpis:
        n_days = max(v.get("days", 0) for v in wearable_kpis.values()) if wearable_kpis else 0
        sources.append(f"{n_days}-day wearable data" if n_days else "Wearable data")

    # ── Tier 3: Lab values (bulk chunk fetch + regex) ──────────────────────────
    chunks     = _fetch_all_chunks(user_id)
    lab_values = extract_all_markers(chunks) if chunks else {}

    if lab_values:
        dates = sorted(
            {lv.report_date for lv in lab_values.values() if lv.report_date},
            reverse=True,
        )
        filenames = sorted({lv.source_filename for lv in lab_values.values() if lv.source_filename})
        n_docs    = len(filenames)
        label     = (
            f"{n_docs} lab report{'s' if n_docs > 1 else ''}"
            + (f" (latest: {dates[0]})" if dates else "")
        )
        sources.append(label)

    if intake.wellness_text or intake.symptoms:
        sources.append("Wellness intake")

    return PatientSnapshot(
        age=age,
        gender=gender,
        bmi=bmi,
        blood_type=bt,
        wearable=wearable_kpis,
        lab_values=lab_values,
        intake=intake,
        profile=profile,
        data_sources=sources,
    )


# ── Private helpers ────────────────────────────────────────────────────────────

def _fetch_all_chunks(user_id: str) -> list[dict]:
    """
    Bulk-fetch all document_chunks for this user in one query.

    Single round-trip beats calling search() per marker (11 × SentenceTransformer
    + pgvector = 10–30 s). Filtering by keyword happens in Python (lab_extractor).
    """
    try:
        sb   = get_client()
        resp = (
            sb.table("document_chunks")
            .select("content, metadata")
            .eq("user_id", user_id)
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


def _compute_age(dob_str: str | None) -> int | None:
    if not dob_str:
        return None
    try:
        dob   = date.fromisoformat(str(dob_str)[:10])
        today = date.today()
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    except Exception:
        return None


def _normalise_gender(raw: str) -> str | None:
    s = raw.lower().strip()
    if s in ("female", "f", "woman"):
        return "female"
    if s in ("male", "m", "man"):
        return "male"
    if s:
        return "other"
    return None
