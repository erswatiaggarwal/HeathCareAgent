"""
Data Readiness Checker — verifies all required patient data is present and usable
before the AI analysis page is unlocked.

Three categories:
  1. Profile    — REQUIRED, blocks Proceed. All 6 mandatory fields must be non-null.
  2. Documents  — REQUIRED, blocks Proceed. ≥1 lab_result doc with chunk_count > 0.
                  Individual lab markers are INFORMATIONAL — absence never blocks.
  3. Wearable   — OPTIONAL, never blocks Proceed. Shows which metrics have data.

Performance note:
  Lab marker checking does NOT use retrieval_engine.search() — that triggers
  SentenceTransformer model loading + pgvector RPC × N calls = 10–30 s cold start.
  Instead: one bulk SELECT of document_chunks content for the user's lab docs,
  then local regex/keyword matching per marker. Single DB round-trip, <1 s.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import NamedTuple

from db.supabase_client import get_client
from patient.profile_store import load_profile
from rag.pdf_ingestor import list_documents


# ── Lab marker definitions ────────────────────────────────────────────────────

class _Marker(NamedTuple):
    name:     str
    keywords: list[str]        # any keyword present in chunk text → found
    note:     str | None = None  # shown in UI when not found

_LAB_MARKERS: list[_Marker] = [
    _Marker("LDL Cholesterol",
            ["ldl cholesterol", "low-density lipoprotein", "ldl-c", "ldl:"]),
    _Marker("HDL Cholesterol",
            ["hdl cholesterol", "high-density lipoprotein", "hdl-c", "hdl:"]),
    _Marker("Total Cholesterol",
            ["total cholesterol", "cholesterol total", "serum cholesterol"]),
    _Marker("Triglycerides",
            ["triglycerides", "triglyceride level", "triacylglycerol"]),
    _Marker("Blood Glucose / HbA1c",
            ["hba1c", "hemoglobin a1c", "haemoglobin a1c", "blood glucose",
             "fasting glucose", "glycated haemoglobin", "glycated hemoglobin"]),
    _Marker("Vitamin D3",
            ["vitamin d", "25-oh vitamin", "25(oh)d", "cholecalciferol"]),
    _Marker("Vitamin B12",
            ["vitamin b12", "cobalamin", "cyanocobalamin"]),
    _Marker("TSH / Thyroid",
            ["tsh:", "tsh level", "thyroid stimulating hormone", "thyrotropin",
             "free t3", "free t4", "thyroxine", "triiodothyronine"]),
    _Marker("Blood Pressure",
            ["blood pressure", "systolic pressure", "diastolic pressure",
             "systolic bp", "diastolic bp"],
            note="Only available from uploaded clinical documents — not from wearable device."),
    _Marker("Existing Conditions / Diagnoses",
            ["diagnosis:", "assessment:", "history of", "medical history",
             "past medical history", "clinical impression"]),
    _Marker("Current Medications",
            ["current medications", "prescribed medications", "active medications",
             "mg daily", "mg twice daily", "mg/day"]),
]

# ── Wearable metrics to check ─────────────────────────────────────────────────

_WEARABLE_METRICS = [
    "steps", "heart_rate", "sleep", "calories",
    "blood_oxygen", "hrv", "resting_heart_rate", "blood_glucose",
]

# ── Dataclasses ───────────────────────────────────────────────────────────────

@dataclass
class LabMarkerResult:
    name:              str
    found:             bool
    evidence_filename: str | None = None   # which document the marker was found in
    evidence_excerpt:  str | None = None   # first 200 chars of matching chunk
    evidence_date:     str | None = None   # report_date from chunk metadata
    note:              str | None = None   # e.g. BP-only-in-docs note


@dataclass
class DataReadinessReport:
    # ── Category 1: Profile ───────────────────────────────────────────────────
    profile_complete:  bool
    profile_fields:    dict[str, bool]      # field_name → True if non-null

    # ── Category 2: Documents ────────────────────────────────────────────────
    lab_doc_present:   bool                 # ≥1 lab_result doc with chunk_count > 0
    doc_counts:        dict[str, int]       # doc_type → count of uploaded docs
    lab_markers:       list[LabMarkerResult]  # informational — never gates Proceed

    # ── Category 3: Wearable ─────────────────────────────────────────────────
    wearable_metrics:  dict[str, bool]      # metric_type → has any data

    # ── Overall gate ─────────────────────────────────────────────────────────
    can_proceed:       bool                 # profile_complete AND lab_doc_present
    missing_required:  list[str]            # human-readable list of blocking items


# ── Profile check ─────────────────────────────────────────────────────────────

_REQUIRED_PROFILE_FIELDS = ["name", "date_of_birth", "gender", "height_cm", "weight_kg", "bmi"]
_OPTIONAL_PROFILE_FIELDS = ["blood_type", "emergency_contact"]


def check_profile(user_id: str) -> tuple[bool, dict[str, bool]]:
    """
    Returns (profile_complete, field_status_dict).
    profile_complete = True only when all 6 required fields are non-null.
    """
    profile = load_profile(user_id)
    if profile is None:
        return False, {f: False for f in _REQUIRED_PROFILE_FIELDS + _OPTIONAL_PROFILE_FIELDS}

    fields: dict[str, bool] = {}
    for f in _REQUIRED_PROFILE_FIELDS:
        fields[f] = profile.get(f) is not None and profile.get(f) != ""
    for f in _OPTIONAL_PROFILE_FIELDS:
        fields[f] = bool(profile.get(f))

    complete = all(fields[f] for f in _REQUIRED_PROFILE_FIELDS)
    return complete, fields


# ── Document check ────────────────────────────────────────────────────────────

def check_documents(user_id: str) -> tuple[bool, dict[str, int], list[LabMarkerResult]]:
    """
    Returns (lab_doc_present, doc_type_counts, lab_marker_results).

    lab_doc_present = True when ≥1 lab_result doc exists with chunk_count > 0.
    Lab marker checks run only when lab_doc_present is True — one bulk Supabase
    SELECT instead of N individual search() calls.
    """
    docs = list_documents(user_id)

    doc_counts: dict[str, int] = {}
    for doc in docs:
        dt = doc.get("doc_type", "other")
        doc_counts[dt] = doc_counts.get(dt, 0) + 1

    lab_doc_present = any(
        d.get("doc_type") == "lab_result" and (d.get("chunk_count") or 0) > 0
        for d in docs
    )

    if not lab_doc_present:
        # Return all markers as not-found — no point querying chunks
        return False, doc_counts, [
            LabMarkerResult(name=m.name, found=False, note=m.note)
            for m in _LAB_MARKERS
        ]

    # One bulk fetch of all chunk content for this user
    sb = get_client()
    rows = (
        sb.table("document_chunks")
        .select("content, metadata")
        .eq("user_id", user_id)
        .execute()
        .data or []
    )

    # Index content by doc to get evidence filename/date
    # metadata JSONB: {doc_type, section, page_number, is_table, report_date, filename}
    markers: list[LabMarkerResult] = []
    for m in _LAB_MARKERS:
        matched_row = None
        for row in rows:
            text = (row.get("content") or "").lower()
            if any(kw in text for kw in m.keywords):
                matched_row = row
                break

        if matched_row:
            meta     = matched_row.get("metadata") or {}
            content  = matched_row.get("content", "")
            excerpt  = content[:200] + ("…" if len(content) > 200 else "")
            markers.append(LabMarkerResult(
                name              = m.name,
                found             = True,
                evidence_filename = meta.get("filename"),
                evidence_excerpt  = excerpt,
                evidence_date     = meta.get("report_date"),
                note              = m.note,
            ))
        else:
            markers.append(LabMarkerResult(name=m.name, found=False, note=m.note))

    return True, doc_counts, markers


# ── Wearable check ────────────────────────────────────────────────────────────

def check_wearable(user_id: str) -> dict[str, bool]:
    """
    Returns {metric_type: has_data} for the 8 core wearable metrics.
    Direct GROUP BY query — no RAG involved.
    """
    sb = get_client()
    rows = (
        sb.table("wearable_readings")
        .select("metric_type")
        .eq("user_id", user_id)
        .execute()
        .data or []
    )
    found_metrics = {r["metric_type"] for r in rows}
    return {m: m in found_metrics for m in _WEARABLE_METRICS}


# ── Full check orchestrator ───────────────────────────────────────────────────

def run_full_check(user_id: str) -> DataReadinessReport:
    """
    Runs all three category checks and returns a DataReadinessReport.
    Logs a VERIFICATION_CHECK audit event.
    """
    from db.audit_logger import log_action, VERIFICATION_CHECK
    log_action(VERIFICATION_CHECK, user_id=user_id)

    profile_complete, profile_fields    = check_profile(user_id)
    lab_doc_present, doc_counts, markers = check_documents(user_id)
    wearable_metrics                     = check_wearable(user_id)

    missing: list[str] = []
    if not profile_complete:
        missing_fields = [
            f.replace("_", " ").title()
            for f in _REQUIRED_PROFILE_FIELDS
            if not profile_fields.get(f)
        ]
        missing.append(f"Profile: {', '.join(missing_fields)}")
    if not lab_doc_present:
        missing.append("Health Documents: upload at least one lab result PDF")

    return DataReadinessReport(
        profile_complete  = profile_complete,
        profile_fields    = profile_fields,
        lab_doc_present   = lab_doc_present,
        doc_counts        = doc_counts,
        lab_markers       = markers,
        wearable_metrics  = wearable_metrics,
        can_proceed       = profile_complete and lab_doc_present,
        missing_required  = missing,
    )
