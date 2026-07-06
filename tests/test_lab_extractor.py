"""
Tests for clinician/lab_extractor.py

Covers:
  - Per-marker regex extraction (LDL, HDL, TC, TG, TSH, FT4, FT3, VitD, B12, Glucose)
  - Unit normalisation (mmol/L → mg/dL for cholesterol, triglycerides, glucose)
  - Unit normalisation (nmol/L → ng/mL for Vitamin D)
  - Blood pressure extraction (combined "120/80" format + individual labels)
  - Plausibility guard (rejects page numbers masquerading as lab values)
  - Most-recent-first selection when multiple chunks contain the same marker
  - Returns None when no relevant chunk is found
  - Returns None when regex matches but value is implausible

All tests use synthetic chunk text — no DB calls, no file I/O.
"""

import pytest

from clinician.lab_extractor import extract_all_markers, extract_marker, LabValue


# ── Chunk factory ──────────────────────────────────────────────────────────────

def _chunk(content: str, filename: str = "test.pdf", report_date: str | None = "2026-01-15") -> dict:
    return {
        "content":  content,
        "metadata": {"filename": filename, "report_date": report_date},
    }


# ── Test individual marker extraction ──────────────────────────────────────────

class TestLDLExtraction:
    def test_basic_mg_dl(self):
        chunks = [_chunk("LDL Cholesterol: 128 mg/dL")]
        result = extract_all_markers(chunks)
        assert "ldl" in result
        assert result["ldl"].normalised_value == 128.0
        assert result["ldl"].normalised_unit == "mg/dL"

    def test_mmol_l_conversion(self):
        chunks = [_chunk("LDL-C: 3.3 mmol/L")]
        result = extract_all_markers(chunks)
        assert "ldl" in result
        expected = round(3.3 * 38.67, 2)
        assert result["ldl"].normalised_value == expected
        assert result["ldl"].normalised_unit == "mg/dL"
        assert result["ldl"].raw_value == 3.3
        assert "mmol" in result["ldl"].raw_unit.lower()

    def test_no_unit_defaults_to_standard(self):
        chunks = [_chunk("LDL: 95")]
        result = extract_all_markers(chunks)
        assert "ldl" in result
        assert result["ldl"].normalised_value == 95.0

    def test_not_found_returns_absent(self):
        chunks = [_chunk("No lipid values in this document.")]
        result = extract_all_markers(chunks)
        assert "ldl" not in result


class TestHDLExtraction:
    def test_hdl_mg_dl(self):
        chunks = [_chunk("HDL Cholesterol: 52 mg/dL")]
        result = extract_all_markers(chunks)
        assert "hdl" in result
        assert result["hdl"].normalised_value == 52.0

    def test_hdl_mmol_conversion(self):
        chunks = [_chunk("HDL-C: 1.6 mmol/L")]
        result = extract_all_markers(chunks)
        assert "hdl" in result
        expected = round(1.6 * 38.67, 2)
        assert result["hdl"].normalised_value == expected


class TestTotalCholesterolExtraction:
    def test_total_cholesterol(self):
        chunks = [_chunk("Total Cholesterol: 195 mg/dL")]
        result = extract_all_markers(chunks)
        assert "total_cholesterol" in result
        assert result["total_cholesterol"].normalised_value == 195.0

    def test_chol_mmol(self):
        chunks = [_chunk("Total Cholesterol: 5.1 mmol/L")]
        result = extract_all_markers(chunks)
        assert "total_cholesterol" in result
        expected = round(5.1 * 38.67, 2)
        assert result["total_cholesterol"].normalised_value == expected


class TestTriglyceridesExtraction:
    def test_tg_mg_dl(self):
        chunks = [_chunk("Triglycerides: 145 mg/dL")]
        result = extract_all_markers(chunks)
        assert "triglycerides" in result
        assert result["triglycerides"].normalised_value == 145.0

    def test_tg_mmol_conversion(self):
        # mmol/L for TG uses factor 88.57
        chunks = [_chunk("Triglycerides: 1.8 mmol/L")]
        result = extract_all_markers(chunks)
        assert "triglycerides" in result
        expected = round(1.8 * 88.57, 2)
        assert result["triglycerides"].normalised_value == expected


class TestTSHExtraction:
    def test_tsh_miu_l(self):
        chunks = [_chunk("TSH: 2.45 mIU/L")]
        result = extract_all_markers(chunks)
        assert "tsh" in result
        assert result["tsh"].normalised_value == 2.45

    def test_tsh_elevated(self):
        chunks = [_chunk("TSH level: 8.3 mIU/L — elevated")]
        result = extract_all_markers(chunks)
        assert "tsh" in result
        assert result["tsh"].normalised_value == 8.3

    def test_tsh_not_found(self):
        chunks = [_chunk("Thyroid report: no values available.")]
        result = extract_all_markers(chunks)
        assert "tsh" not in result


class TestFreeT4Extraction:
    def test_free_t4_ng_dl(self):
        chunks = [_chunk("Free T4: 1.2 ng/dL")]
        result = extract_all_markers(chunks)
        assert "free_t4" in result
        assert result["free_t4"].normalised_value == 1.2

    def test_ft4_abbreviation(self):
        chunks = [_chunk("FT4: 0.9 ng/dL")]
        result = extract_all_markers(chunks)
        assert "free_t4" in result


class TestVitaminD3Extraction:
    def test_vitamin_d3_ng_ml(self):
        chunks = [_chunk("Vitamin D3 (25-OH): 32 ng/mL")]
        result = extract_all_markers(chunks)
        assert "vitamin_d3" in result
        assert result["vitamin_d3"].normalised_value == 32.0

    def test_vitamin_d_nmol_conversion(self):
        # 1 nmol/L = 0.4006 ng/mL
        chunks = [_chunk("Vitamin D: 75 nmol/L")]
        result = extract_all_markers(chunks)
        assert "vitamin_d3" in result
        expected = round(75 * 0.4006, 2)
        assert result["vitamin_d3"].normalised_value == expected

    def test_vitamin_d_deficient(self):
        chunks = [_chunk("25-OH Vitamin D: 14 ng/mL")]
        result = extract_all_markers(chunks)
        assert "vitamin_d3" in result
        assert result["vitamin_d3"].normalised_value == 14.0


class TestVitaminB12Extraction:
    def test_b12_pg_ml(self):
        chunks = [_chunk("Vitamin B12: 450 pg/mL")]
        result = extract_all_markers(chunks)
        assert "vitamin_b12" in result
        assert result["vitamin_b12"].normalised_value == 450.0

    def test_b12_cobalamin(self):
        chunks = [_chunk("Cobalamin: 320 pg/mL")]
        result = extract_all_markers(chunks)
        assert "vitamin_b12" in result


class TestBloodGlucoseExtraction:
    def test_glucose_mg_dl(self):
        chunks = [_chunk("Fasting Blood Glucose: 98 mg/dL")]
        result = extract_all_markers(chunks)
        assert "blood_glucose" in result
        assert result["blood_glucose"].normalised_value == 98.0

    def test_fbs_abbreviation(self):
        chunks = [_chunk("FBS: 112 mg/dL")]
        result = extract_all_markers(chunks)
        assert "blood_glucose" in result

    def test_glucose_mmol_conversion(self):
        chunks = [_chunk("Blood Glucose: 5.5 mmol/L")]
        result = extract_all_markers(chunks)
        assert "blood_glucose" in result
        expected = round(5.5 * 18.02, 2)
        assert result["blood_glucose"].normalised_value == expected


class TestBloodPressureExtraction:
    def test_combined_format(self):
        chunks = [_chunk("Blood Pressure: 122/78 mmHg")]
        result = extract_all_markers(chunks)
        assert "systolic_bp"  in result
        assert "diastolic_bp" in result
        assert result["systolic_bp"].normalised_value  == 122.0
        assert result["diastolic_bp"].normalised_value == 78.0

    def test_no_unit_in_bp(self):
        chunks = [_chunk("BP: 135/88")]
        result = extract_all_markers(chunks)
        assert "systolic_bp"  in result
        assert "diastolic_bp" in result

    def test_individual_labels(self):
        chunks = [_chunk("Systolic: 118 mmHg\nDiastolic: 76 mmHg")]
        result = extract_all_markers(chunks)
        # Individual labels are the fallback
        assert "systolic_bp"  in result or "diastolic_bp" in result


# ── Test most-recent selection ─────────────────────────────────────────────────

class TestMostRecentSelection:
    def test_picks_most_recent_chunk(self):
        chunks = [
            _chunk("LDL Cholesterol: 162 mg/dL", report_date="2026-01-20"),
            _chunk("LDL Cholesterol: 145 mg/dL", report_date="2025-10-05"),
        ]
        result = extract_all_markers(chunks)
        assert result["ldl"].normalised_value == 162.0
        assert result["ldl"].report_date == "2026-01-20"

    def test_uses_date_string_ordering(self):
        chunks = [
            _chunk("LDL: 130", report_date="2025-06-01"),
            _chunk("LDL: 155", report_date="2025-12-01"),
        ]
        result = extract_all_markers(chunks)
        assert result["ldl"].normalised_value == 155.0


# ── Test plausibility guard ────────────────────────────────────────────────────

class TestPlausibilityGuard:
    def test_rejects_too_large_ldl(self):
        # 9999 is obviously not an LDL value — likely a page number or code
        chunks = [_chunk("LDL ref page: 9999")]
        result = extract_all_markers(chunks)
        assert "ldl" not in result

    def test_rejects_zero_tsh(self):
        chunks = [_chunk("TSH form code: 0.000 mIU/L")]
        result = extract_all_markers(chunks)
        # 0.000 < lower plausibility bound (0.01) → rejected
        if "tsh" in result:
            assert result["tsh"].normalised_value >= 0.01


# ── Test empty / None inputs ──────────────────────────────────────────────────

class TestEdgeCases:
    def test_empty_chunk_list(self):
        result = extract_all_markers([])
        assert result == {}

    def test_chunk_with_no_content(self):
        chunks = [{"content": "", "metadata": {"filename": "empty.pdf", "report_date": None}}]
        result = extract_all_markers(chunks)
        assert result == {}

    def test_source_filename_preserved(self):
        chunks = [_chunk("LDL: 110 mg/dL", filename="bloodwork_jan.pdf")]
        result = extract_all_markers(chunks)
        assert result["ldl"].source_filename == "bloodwork_jan.pdf"
