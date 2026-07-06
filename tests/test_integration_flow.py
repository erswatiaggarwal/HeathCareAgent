"""
Integration test — Requirement 1 → Requirement 2 → Requirement 3 pipeline.

Verifies the complete patient data flow:

  Requirement 1 (Data Collection):
    Patient uploads profile, lab PDFs (stored as document_chunks), and wearable data.
    All stored in Supabase: patients / document_chunks / wearable_readings tables.

  Requirement 2 (Verification):
    DataReadinessReport is computed from DB data.
    Gates entry to Requirement 3 via can_proceed flag.

  Requirement 3 (Clinician Analysis):
    collect_patient_data() → evaluate_patient() → generates MetricEvaluation list.
    Lab values are extracted at analysis time via regex over document_chunks —
    NOT stored as structured fields in the DB. Each analysis re-reads the chunks.

WHERE IS DATA STORED (answered explicitly):
  ┌─────────────────────────────────────────────────────────────────┐
  │ Data Type          │ Storage                │ Lifetime          │
  │────────────────────│────────────────────────│───────────────────│
  │ Profile            │ Supabase: patients     │ Permanent         │
  │ Lab document text  │ Supabase: doc chunks   │ Until deleted     │
  │ Wearable readings  │ Supabase: wearable_r.. │ Until deleted     │
  │ Clinical thresholds│ Python: thresholds.py  │ Code (no DB)      │
  │ Verification report│ browser session_state  │ Browser session   │
  │ Lab extracted vals │ Python: at query time  │ In-memory only    │
  │ MetricEvaluations  │ browser session_state  │ Browser session   │
  │ AI narrative       │ browser session_state  │ Browser session   │
  │ Wellness intake    │ browser session_state  │ Browser session   │
  └─────────────────────────────────────────────────────────────────┘

Lab values are ALWAYS extracted fresh from the stored document_chunk text
via regex. They are never stored as structured DB columns. This means:
  - Uploading a new PDF immediately updates the analysis on next run.
  - Deleting a PDF removes its values from the next analysis.
  - The analysis result is reproducible from the same document set.

All tests are mocked — no Supabase connection, no LLM, no file I/O.
"""

from __future__ import annotations
import pytest
from unittest.mock import patch, MagicMock
from datetime import date

# ── Requirement 2 imports ──────────────────────────────────────────────────────
from verification.readiness_checker import (
    run_full_check,
    DataReadinessReport,
)

# ── Requirement 3 imports ──────────────────────────────────────────────────────
from clinician.data_collector import collect_patient_data, PatientSnapshot, WellnessIntake
from clinician.evaluator import evaluate_patient, EvaluationResult
from clinician.lab_extractor import extract_all_markers


# ── Shared test data ────────────────────────────────────────────────────────────

_USER_ID = "test-user-123"

# A complete patient profile row (as returned by load_profile())
_PROFILE = {
    "user_id":    _USER_ID,
    "name":       "Alice Test",
    "date_of_birth": "1985-03-15",   # age ~41
    "gender":     "female",
    "height_cm":  165.0,
    "weight_kg":  62.0,
    "bmi":        22.8,
    "blood_type": "A+",
}

# Document chunks simulating a real lab report PDF
# In production these are rows from document_chunks created during PDF ingest.
_LAB_CHUNKS = [
    {
        "content": (
            "LIPID PROFILE\n"
            "Total Cholesterol: 195 mg/dL\n"
            "LDL Cholesterol: 128 mg/dL\n"
            "HDL Cholesterol: 52 mg/dL\n"
            "Triglycerides: 145 mg/dL\n"
            "Blood Pressure: 118/76 mmHg"
        ),
        "metadata": {
            "filename":    "lipid_panel_jan2026.pdf",
            "doc_type":    "lab_result",
            "report_date": "2026-01-15",
            "page_number": 1,
            "is_table":    True,
        },
    },
    {
        "content": (
            "THYROID PANEL\n"
            "TSH: 2.1 mIU/L\n"
            "Free T4: 1.2 ng/dL\n"
            "Free T3: 3.1 pg/mL"
        ),
        "metadata": {
            "filename":    "thyroid_jan2026.pdf",
            "doc_type":    "lab_result",
            "report_date": "2026-01-20",
            "page_number": 1,
            "is_table":    True,
        },
    },
    {
        "content": (
            "VITAMINS\n"
            "Vitamin D3 (25-OH): 28 ng/mL\n"      # borderline insufficient
            "Vitamin B12: 380 pg/mL"
        ),
        "metadata": {
            "filename":    "vitamin_jan2026.pdf",
            "doc_type":    "lab_result",
            "report_date": "2026-01-20",
            "page_number": 1,
            "is_table":    True,
        },
    },
]

# Wearable KPI rows simulating 30-day Apple Watch data
_WEARABLE_KPIS = {
    "steps":             {"avg": 8250.0,  "min": 4100.0, "max": 14300.0, "unit": "count", "days": 28},
    "resting_heart_rate":{"avg": 68.0,    "min": 58.0,   "max": 82.0,   "unit": "count/min", "days": 28},
    "sleep":             {"avg": 7.2,     "min": 5.5,    "max": 9.0,    "unit": "hr",        "days": 28},
    "blood_oxygen":      {"avg": 97.5,    "min": 95.0,   "max": 100.0,  "unit": "%",         "days": 14},
    "hrv":               {"avg": 45.0,    "min": 20.0,   "max": 75.0,   "unit": "ms",        "days": 14},
}

_WELLNESS = WellnessIntake(
    wellness_text="Feeling fine, occasional fatigue in afternoons.",
    symptoms=["Unexplained fatigue or low energy"],
    smoking=False, diabetes=False, bp_medication=False,
    use_cases=["cardiovascular", "thyroid"],
)


# ── Requirement 2: Verification ────────────────────────────────────────────────

class TestRequirement2Verification:
    """
    Requirement 2 tests: DataReadinessReport computed from DB state.

    check_documents() calls list_documents() first (to detect if any lab_result
    docs with chunks exist), then calls get_client() for the chunk text query.
    Both must be mocked separately.
    """

    # A lab_result document row as returned by list_documents()
    _LAB_DOC = {
        "doc_id":      "doc-111",
        "filename":    "lipid_panel_jan2026.pdf",
        "doc_type":    "lab_result",
        "chunk_count": len(_LAB_CHUNKS),
        "report_date": "2026-01-15",
    }

    def _mock_sb(self, chunk_rows: list[dict], wearable_rows: list[dict] | None = None):
        """
        Table-aware Supabase mock: document_chunks returns chunk_rows,
        wearable_readings returns wearable_rows (default empty list).
        Both tables use the same get_client() instance inside readiness_checker.
        """
        if wearable_rows is None:
            wearable_rows = []

        sb = MagicMock()

        def _table(table_name: str):
            t = MagicMock()
            t.select.return_value = t
            t.eq.return_value     = t
            t.gte.return_value    = t
            if table_name == "document_chunks":
                t.execute.return_value = MagicMock(data=chunk_rows)
            elif table_name == "wearable_readings":
                t.execute.return_value = MagicMock(data=wearable_rows)
            else:
                t.execute.return_value = MagicMock(data=[])
            return t

        sb.table.side_effect = _table
        return sb

    @patch("verification.readiness_checker.load_profile")
    @patch("verification.readiness_checker.list_documents")   # called first in check_documents
    @patch("verification.readiness_checker.get_client")
    def test_complete_data_can_proceed(self, mock_client, mock_list_docs, mock_profile):
        """All three data sources present → can_proceed is True."""
        mock_profile.return_value   = _PROFILE
        mock_list_docs.return_value = [self._LAB_DOC]
        mock_client.return_value    = self._mock_sb(
            chunk_rows    = _LAB_CHUNKS,
            wearable_rows = [{"metric_type": "steps"}],
        )
        report = run_full_check(_USER_ID)
        assert report.can_proceed     is True
        assert report.profile_complete is True
        assert report.doc_counts.get("lab_result", 0) > 0

    @patch("verification.readiness_checker.load_profile")
    @patch("verification.readiness_checker.list_documents")
    @patch("verification.readiness_checker.get_client")
    def test_missing_profile_blocks_proceed(self, mock_client, mock_list_docs, mock_profile):
        """Missing profile → can_proceed is False (profile is required)."""
        mock_profile.return_value   = None
        mock_list_docs.return_value = [self._LAB_DOC]
        mock_client.return_value    = self._mock_sb(chunk_rows=_LAB_CHUNKS)
        report = run_full_check(_USER_ID)
        assert report.can_proceed is False

    @patch("verification.readiness_checker.load_profile")
    @patch("verification.readiness_checker.list_documents")
    @patch("verification.readiness_checker.get_client")
    def test_missing_lab_docs_blocks_proceed(self, mock_client, mock_list_docs, mock_profile):
        """No lab documents → can_proceed is False."""
        mock_profile.return_value   = _PROFILE
        mock_list_docs.return_value = []   # no documents at all
        mock_client.return_value    = self._mock_sb(chunk_rows=[])
        report = run_full_check(_USER_ID)
        assert report.can_proceed is False

    @patch("verification.readiness_checker.load_profile")
    @patch("verification.readiness_checker.list_documents")
    @patch("verification.readiness_checker.get_client")
    def test_marker_detection_in_chunks(self, mock_client, mock_list_docs, mock_profile):
        """Lab markers found in chunks are reported as found=True."""
        mock_profile.return_value   = _PROFILE
        mock_list_docs.return_value = [self._LAB_DOC]
        mock_client.return_value    = self._mock_sb(chunk_rows=_LAB_CHUNKS)
        report = run_full_check(_USER_ID)
        found_names = {m.name for m in report.lab_markers if m.found}
        assert "LDL Cholesterol" in found_names
        assert "HDL Cholesterol" in found_names
        assert "TSH / Thyroid"   in found_names

    @patch("verification.readiness_checker.load_profile")
    @patch("verification.readiness_checker.list_documents")
    @patch("verification.readiness_checker.get_client")
    def test_wearable_optional_does_not_block(self, mock_client, mock_list_docs, mock_profile):
        """Wearable data is optional — missing it does NOT block proceed."""
        mock_profile.return_value   = _PROFILE
        mock_list_docs.return_value = [self._LAB_DOC]
        mock_client.return_value    = self._mock_sb(chunk_rows=_LAB_CHUNKS, wearable_rows=[])
        report = run_full_check(_USER_ID)
        assert report.can_proceed is True  # profile + lab docs sufficient; wearable is optional


# ── Requirement 3: Data Collection ────────────────────────────────────────────

class TestRequirement3DataCollection:
    """
    Tests that collect_patient_data() assembles a correct PatientSnapshot
    from profile + wearable KPIs + lab chunk text.

    Key data-flow fact:
      Lab values are extracted at query time from document_chunk TEXT via regex —
      not stored as structured DB columns. The chunk text IS stored in Supabase;
      the numeric values are derived in Python.
    """

    def _mock_snapshot_components(self, mock_load_profile, mock_get_kpis, mock_client):
        mock_load_profile.return_value = _PROFILE
        mock_get_kpis.return_value     = _WEARABLE_KPIS
        sb = MagicMock()
        sb.table.return_value.select.return_value.eq.return_value.execute.return_value = \
            MagicMock(data=_LAB_CHUNKS)
        mock_client.return_value = sb

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_profile_fields_populated(self, mock_client, mock_kpis, mock_profile):
        self._mock_snapshot_components(mock_profile, mock_kpis, mock_client)
        snap = collect_patient_data(_USER_ID, _WELLNESS)
        assert snap.age is not None
        assert snap.age >= 38          # born 1985 → 40+
        assert snap.gender == "female"
        assert snap.bmi is not None

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_wearable_kpis_attached(self, mock_client, mock_kpis, mock_profile):
        self._mock_snapshot_components(mock_profile, mock_kpis, mock_client)
        snap = collect_patient_data(_USER_ID, _WELLNESS)
        assert "steps" in snap.wearable
        assert snap.wearable["steps"]["avg"] == 8250.0

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_lab_values_extracted_from_chunks(self, mock_client, mock_kpis, mock_profile):
        """
        Lab values come from regex over chunk text — not stored as DB columns.
        The chunks ARE in Supabase; the structured values are Python-derived.
        """
        self._mock_snapshot_components(mock_profile, mock_kpis, mock_client)
        snap = collect_patient_data(_USER_ID, _WELLNESS)

        assert "ldl" in snap.lab_values,              "LDL should be extracted from chunk text"
        assert "hdl" in snap.lab_values,              "HDL should be extracted"
        assert "tsh" in snap.lab_values,              "TSH should be extracted"
        assert "vitamin_d3" in snap.lab_values,       "Vitamin D3 should be extracted"

        assert snap.lab_values["ldl"].normalised_value == 128.0
        assert snap.lab_values["tsh"].normalised_value == 2.1
        assert snap.lab_values["vitamin_d3"].normalised_value == 28.0

    @patch("clinician.data_collector.load_profile")
    @patch("clinician.data_collector.get_kpis")
    @patch("clinician.data_collector.get_client")
    def test_data_sources_summary_built(self, mock_client, mock_kpis, mock_profile):
        """data_sources is the provenance string shown in the UI banner."""
        self._mock_snapshot_components(mock_profile, mock_kpis, mock_client)
        snap = collect_patient_data(_USER_ID, _WELLNESS)
        assert len(snap.data_sources) >= 2     # at least profile + lab
        combined = " ".join(snap.data_sources)
        assert "Profile" in combined


# ── Requirement 3: End-to-End Evaluation ──────────────────────────────────────

class TestRequirement3Evaluation:
    """
    Full Req1→Req2→Req3 pipeline:
      stored data → PatientSnapshot → MetricEvaluation list
    """

    def _build_snapshot(self) -> PatientSnapshot:
        """Build a PatientSnapshot directly from our test data (no DB mock needed)."""
        from clinician.data_collector import PatientSnapshot
        from clinician.lab_extractor import extract_all_markers

        lab_values = extract_all_markers(_LAB_CHUNKS)

        return PatientSnapshot(
            age=40, gender="female", bmi=22.8, blood_type="A+",
            wearable=_WEARABLE_KPIS,
            lab_values=lab_values,
            intake=_WELLNESS,
            data_sources=["Profile (Alice, 40F)", "3 lab reports (Jan 2026)", "28-day wearable"],
        )

    def test_ldl_near_optimal_is_yellow(self):
        snap   = self._build_snapshot()
        result = evaluate_patient(snap)
        ldl    = next(m for m in result.metrics if m.marker_key == "ldl")
        # LDL 128 is in the 100-129 "near optimal" band → yellow
        assert ldl.status == "yellow"
        assert ldl.value  == 128.0

    def test_tsh_normal_is_green(self):
        snap   = self._build_snapshot()
        result = evaluate_patient(snap)
        tsh    = next(m for m in result.metrics if m.marker_key == "tsh")
        assert tsh.status == "green"

    def test_vitamin_d3_insufficient_is_yellow(self):
        snap   = self._build_snapshot()
        result = evaluate_patient(snap)
        vd     = next(m for m in result.metrics if m.marker_key == "vitamin_d3")
        # 28 ng/mL is in the "insufficient" band (20–29) → yellow
        assert vd.status == "yellow"

    def test_steps_green(self):
        snap   = self._build_snapshot()
        result = evaluate_patient(snap)
        steps  = next(m for m in result.metrics if m.marker_key == "steps")
        assert steps.status == "green"
        assert "Wearable" in (steps.source_doc or "")

    def test_bmi_normal_from_profile(self):
        snap   = self._build_snapshot()
        result = evaluate_patient(snap)
        bmi    = next(m for m in result.metrics if m.marker_key == "bmi")
        assert bmi.status   == "green"
        assert bmi.source_doc == "Profile"  # BMI comes from profile, not a lab doc

    def test_cvd_risk_computed(self):
        snap   = self._build_snapshot()
        result = evaluate_patient(snap)
        assert result.cvd_risk is not None
        assert result.cvd_risk.computed is True
        # Non-smoker, no diabetes, young female with normal lipids → low risk
        assert result.cvd_risk.band == "low"
        assert result.cvd_risk.score_pct < 10.0

    def test_thyroid_risk_euthyroid(self):
        snap   = self._build_snapshot()
        result = evaluate_patient(snap)
        assert result.thyroid_risk is not None
        assert result.thyroid_risk.pattern == "euthyroid"

    def test_metric_cites_correct_document_source(self):
        snap   = self._build_snapshot()
        result = evaluate_patient(snap)
        ldl    = next(m for m in result.metrics if m.marker_key == "ldl")
        # Source should be the PDF filename from the chunk metadata
        assert "lipid_panel" in (ldl.source_doc or "")
        assert ldl.report_date == "2026-01-15"

    def test_all_evaluated_metrics_have_guideline(self):
        """Every metric card must cite its clinical guideline for auditability."""
        snap   = self._build_snapshot()
        result = evaluate_patient(snap)
        for m in result.metrics:
            assert m.guideline, f"{m.marker_name} is missing a guideline citation"

    def test_high_risk_scenario_flags_red(self):
        """
        Simulate a patient with high LDL → should produce a red metric card.
        Tests that the Req1→Req3 data path correctly propagates values to UI flags.
        """
        from clinician.lab_extractor import LabValue

        high_risk_snap = PatientSnapshot(
            age=58, gender="male", bmi=29.0, blood_type="O+",
            wearable={"steps": {"avg": 4000, "min": 2000, "max": 7000, "unit": "count", "days": 30}},
            lab_values={
                "ldl":               LabValue("ldl", "LDL Cholesterol", 185, "mg/dL", 185, "mg/dL", "2026-01-15", "test.pdf"),
                "hdl":               LabValue("hdl", "HDL Cholesterol", 35,  "mg/dL", 35,  "mg/dL", "2026-01-15", "test.pdf"),
                "total_cholesterol": LabValue("total_cholesterol", "Total Cholesterol", 250, "mg/dL", 250, "mg/dL", "2026-01-15", "test.pdf"),
                "systolic_bp":       LabValue("systolic_bp", "Systolic BP", 145, "mmHg", 145, "mmHg", "2026-01-15", "test.pdf"),
            },
            intake=WellnessIntake(
                wellness_text="", symptoms=[], smoking=True,
                diabetes=False, bp_medication=False, use_cases=["cardiovascular"],
            ),
            data_sources=["Profile", "1 lab report"],
        )

        result = evaluate_patient(high_risk_snap)

        ldl_eval = next(m for m in result.metrics if m.marker_key == "ldl")
        hdl_eval = next(m for m in result.metrics if m.marker_key == "hdl")
        sbp_eval = next(m for m in result.metrics if m.marker_key == "systolic_bp")

        assert ldl_eval.status == "red"    # 185 mg/dL → high
        assert hdl_eval.status == "red"    # 35 mg/dL → low risk factor
        assert sbp_eval.status == "red"    # 145 mmHg → Stage 2

        # CVD risk should be high for 58M smoker with bad lipids
        assert result.cvd_risk is not None
        assert result.cvd_risk.computed is True
        assert result.cvd_risk.band == "high"
        assert result.cvd_risk.score_pct >= 20.0
