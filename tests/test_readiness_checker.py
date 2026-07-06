"""
Unit tests for verification/readiness_checker.py.

All Supabase calls (get_client, list_documents, load_profile) are mocked.
Tests run offline — no DB connection, no file I/O.
"""

import pytest
from unittest.mock import MagicMock, patch


# ── Helpers ────────────────────────────────────────────────────────────────────

def _full_profile(user_id="u1"):
    return {
        "user_id":        user_id,
        "name":           "Alice Example",
        "date_of_birth":  "1990-05-15",
        "gender":         "Female",
        "height_cm":      165.0,
        "weight_kg":      62.0,
        "bmi":            22.8,
        "blood_type":     "O+",
        "emergency_contact": "Bob — 555-1234",
    }


def _lab_doc(chunk_count=10):
    return {
        "doc_id":      "doc-lab-1",
        "doc_type":    "lab_result",
        "filename":    "bloodwork.pdf",
        "chunk_count": chunk_count,
        "report_date": "2026-01-15",
        "upload_date": "2026-01-16",
    }


def _chunk_row(content: str, filename="bloodwork.pdf", report_date="2026-01-15"):
    return {
        "content":  content,
        "metadata": {"filename": filename, "report_date": report_date,
                     "doc_type": "lab_result", "section": "LAB RESULTS"},
    }


# ── check_profile ──────────────────────────────────────────────────────────────

class TestCheckProfile:

    @patch("verification.readiness_checker.load_profile")
    def test_returns_false_when_no_profile_row(self, mock_load):
        mock_load.return_value = None
        from verification.readiness_checker import check_profile
        complete, fields = check_profile("u1")
        assert complete is False
        assert all(v is False for v in fields.values())

    @patch("verification.readiness_checker.load_profile")
    def test_returns_false_when_required_field_is_none(self, mock_load):
        profile = _full_profile()
        profile["height_cm"] = None
        mock_load.return_value = profile
        from verification.readiness_checker import check_profile
        complete, fields = check_profile("u1")
        assert complete is False
        assert fields["height_cm"] is False

    @patch("verification.readiness_checker.load_profile")
    def test_returns_true_when_all_required_fields_present(self, mock_load):
        mock_load.return_value = _full_profile()
        from verification.readiness_checker import check_profile
        complete, fields = check_profile("u1")
        assert complete is True
        assert fields["name"] is True
        assert fields["bmi"]  is True

    @patch("verification.readiness_checker.load_profile")
    def test_optional_fields_do_not_affect_complete_flag(self, mock_load):
        profile = _full_profile()
        profile["blood_type"]       = None
        profile["emergency_contact"] = None
        mock_load.return_value = profile
        from verification.readiness_checker import check_profile
        complete, fields = check_profile("u1")
        assert complete is True              # optional absence doesn't block
        assert fields["blood_type"] is False  # still tracked as missing

    @patch("verification.readiness_checker.load_profile")
    def test_bmi_none_makes_profile_incomplete(self, mock_load):
        profile = _full_profile()
        profile["bmi"] = None
        mock_load.return_value = profile
        from verification.readiness_checker import check_profile
        complete, _ = check_profile("u1")
        assert complete is False


# ── check_documents ────────────────────────────────────────────────────────────

class TestCheckDocuments:

    @patch("verification.readiness_checker.list_documents")
    def test_returns_false_when_no_documents(self, mock_list):
        mock_list.return_value = []
        from verification.readiness_checker import check_documents
        present, counts, markers = check_documents("u1")
        assert present is False
        assert counts == {}
        assert all(not m.found for m in markers)

    @patch("verification.readiness_checker.list_documents")
    def test_returns_false_when_lab_doc_has_zero_chunks(self, mock_list):
        mock_list.return_value = [_lab_doc(chunk_count=0)]
        from verification.readiness_checker import check_documents
        present, _, _ = check_documents("u1")
        assert present is False

    @patch("verification.readiness_checker.get_client")
    @patch("verification.readiness_checker.list_documents")
    def test_does_not_query_chunks_when_no_lab_doc(self, mock_list, mock_client):
        mock_list.return_value = [
            {"doc_id": "rx1", "doc_type": "prescription", "chunk_count": 5}
        ]
        from verification.readiness_checker import check_documents
        present, _, _ = check_documents("u1")
        assert present is False
        mock_client.assert_not_called()    # no DB query for chunks

    @patch("verification.readiness_checker.get_client")
    @patch("verification.readiness_checker.list_documents")
    def test_marker_found_when_keyword_in_chunk(self, mock_list, mock_client):
        mock_list.return_value = [_lab_doc()]
        mock_sb = MagicMock()
        mock_sb.table.return_value.select.return_value \
            .eq.return_value.execute.return_value.data = [
                _chunk_row("LDL: 98 mg/dL, HDL: 52 mg/dL, Total Cholesterol: 185")
            ]
        mock_client.return_value = mock_sb

        from verification.readiness_checker import check_documents
        _, _, markers = check_documents("u1")
        ldl_result = next(m for m in markers if m.name == "LDL Cholesterol")
        hdl_result = next(m for m in markers if m.name == "HDL Cholesterol")
        assert ldl_result.found is True
        assert hdl_result.found is True

    @patch("verification.readiness_checker.get_client")
    @patch("verification.readiness_checker.list_documents")
    def test_marker_not_found_when_keyword_absent(self, mock_list, mock_client):
        mock_list.return_value = [_lab_doc()]
        mock_sb = MagicMock()
        mock_sb.table.return_value.select.return_value \
            .eq.return_value.execute.return_value.data = [
                _chunk_row("Patient name: Alice. Date: 2026-01-15")
            ]
        mock_client.return_value = mock_sb

        from verification.readiness_checker import check_documents
        _, _, markers = check_documents("u1")
        ldl_result = next(m for m in markers if m.name == "LDL Cholesterol")
        assert ldl_result.found is False

    @patch("verification.readiness_checker.get_client")
    @patch("verification.readiness_checker.list_documents")
    def test_evidence_fields_populated_from_chunk_metadata(self, mock_list, mock_client):
        mock_list.return_value = [_lab_doc()]
        mock_sb = MagicMock()
        mock_sb.table.return_value.select.return_value \
            .eq.return_value.execute.return_value.data = [
                _chunk_row("TSH: 2.1 mIU/L (normal range 0.4–4.0)", "thyroid.pdf", "2026-03-01")
            ]
        mock_client.return_value = mock_sb

        from verification.readiness_checker import check_documents
        _, _, markers = check_documents("u1")
        tsh = next(m for m in markers if m.name == "TSH / Thyroid")
        assert tsh.found is True
        assert tsh.evidence_filename == "thyroid.pdf"
        assert tsh.evidence_date     == "2026-03-01"
        assert "TSH" in tsh.evidence_excerpt

    @patch("verification.readiness_checker.get_client")
    @patch("verification.readiness_checker.list_documents")
    def test_doc_counts_correct_by_type(self, mock_list, mock_client):
        mock_list.return_value = [
            _lab_doc(),
            {"doc_id": "rx1", "doc_type": "prescription", "chunk_count": 5},
            {"doc_id": "rx2", "doc_type": "prescription", "chunk_count": 3},
        ]
        mock_sb = MagicMock()
        mock_sb.table.return_value.select.return_value \
            .eq.return_value.execute.return_value.data = []
        mock_client.return_value = mock_sb

        from verification.readiness_checker import check_documents
        _, counts, _ = check_documents("u1")
        assert counts["lab_result"]  == 1
        assert counts["prescription"] == 2


# ── check_wearable ─────────────────────────────────────────────────────────────

class TestCheckWearable:

    @patch("verification.readiness_checker.get_client")
    def test_returns_all_false_when_no_wearable_data(self, mock_client):
        mock_sb = MagicMock()
        mock_sb.table.return_value.select.return_value \
            .eq.return_value.execute.return_value.data = []
        mock_client.return_value = mock_sb

        from verification.readiness_checker import check_wearable
        result = check_wearable("u1")
        assert all(v is False for v in result.values())

    @patch("verification.readiness_checker.get_client")
    def test_returns_true_only_for_present_metrics(self, mock_client):
        mock_sb = MagicMock()
        mock_sb.table.return_value.select.return_value \
            .eq.return_value.execute.return_value.data = [
                {"metric_type": "steps"},
                {"metric_type": "heart_rate"},
                {"metric_type": "sleep"},
            ]
        mock_client.return_value = mock_sb

        from verification.readiness_checker import check_wearable
        result = check_wearable("u1")
        assert result["steps"]        is True
        assert result["heart_rate"]   is True
        assert result["sleep"]        is True
        assert result["blood_oxygen"] is False
        assert result["hrv"]          is False


# ── run_full_check ─────────────────────────────────────────────────────────────

class TestRunFullCheck:

    @patch("db.audit_logger.log_action")
    @patch("verification.readiness_checker.check_wearable")
    @patch("verification.readiness_checker.check_documents")
    @patch("verification.readiness_checker.check_profile")
    def test_cannot_proceed_when_profile_incomplete(
        self, mock_profile, mock_docs, mock_wearable, mock_log
    ):
        mock_profile.return_value  = (False, {"name": False})
        mock_docs.return_value     = (True,  {"lab_result": 1}, [])
        mock_wearable.return_value = {}

        from verification.readiness_checker import run_full_check
        report = run_full_check("u1")
        assert report.can_proceed is False
        assert any("Profile" in item for item in report.missing_required)

    @patch("db.audit_logger.log_action")
    @patch("verification.readiness_checker.check_wearable")
    @patch("verification.readiness_checker.check_documents")
    @patch("verification.readiness_checker.check_profile")
    def test_cannot_proceed_when_no_lab_doc(
        self, mock_profile, mock_docs, mock_wearable, mock_log
    ):
        mock_profile.return_value  = (True,  {f: True for f in ["name", "date_of_birth", "gender", "height_cm", "weight_kg", "bmi"]})
        mock_docs.return_value     = (False, {}, [])
        mock_wearable.return_value = {}

        from verification.readiness_checker import run_full_check
        report = run_full_check("u1")
        assert report.can_proceed is False
        assert any("Document" in item for item in report.missing_required)

    @patch("db.audit_logger.log_action")
    @patch("verification.readiness_checker.check_wearable")
    @patch("verification.readiness_checker.check_documents")
    @patch("verification.readiness_checker.check_profile")
    def test_can_proceed_profile_plus_lab_doc_no_wearable(
        self, mock_profile, mock_docs, mock_wearable, mock_log
    ):
        mock_profile.return_value  = (True, {f: True for f in ["name", "date_of_birth", "gender", "height_cm", "weight_kg", "bmi"]})
        mock_docs.return_value     = (True,  {"lab_result": 1}, [])
        mock_wearable.return_value = {m: False for m in ["steps", "heart_rate", "sleep", "calories", "blood_oxygen", "hrv", "resting_heart_rate", "blood_glucose"]}

        from verification.readiness_checker import run_full_check
        report = run_full_check("u1")
        assert report.can_proceed is True
        assert report.missing_required == []

    @patch("db.audit_logger.log_action")
    @patch("verification.readiness_checker.check_wearable")
    @patch("verification.readiness_checker.check_documents")
    @patch("verification.readiness_checker.check_profile")
    def test_audit_log_called_on_every_check(
        self, mock_profile, mock_docs, mock_wearable, mock_log
    ):
        mock_profile.return_value  = (True, {})
        mock_docs.return_value     = (True, {}, [])
        mock_wearable.return_value = {}

        from verification.readiness_checker import run_full_check
        run_full_check("u1")
        mock_log.assert_called_once()
        call_args = mock_log.call_args
        from db.audit_logger import VERIFICATION_CHECK
        assert call_args[0][0] == VERIFICATION_CHECK
