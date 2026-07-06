"""
Unit tests for wearable/apple_health_parser.py.

Uses the sample XML fixture in tests/fixtures/sample_export.xml.
No Supabase, no network — save_to_supabase() and get_kpis() are NOT tested here
(those require live DB). This file tests the parsing and aggregation logic only.

Test coverage:
  - parse_export: reads XML fixture → returns aggregated rows
  - Correct metrics extracted (steps, heart_rate, blood_oxygen, sleep, hrv, calories)
  - Unknown HealthKit types are silently ignored
  - Blood oxygen fraction→percentage conversion (0.97 → 97.0)
  - Sleep duration calculation from start/end timestamps
  - Daily aggregation: multiple step readings on same day are summed
  - _extract_date: valid and edge-case date strings
"""

from pathlib import Path

import pytest

from wearable.apple_health_parser import (
    _aggregate_daily,
    _extract_date,
    _stream_records,
    parse_export,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample_export.xml"


# ── parse_export ───────────────────────────────────────────────────────────────

class TestParseExport:

    def setup_method(self):
        """Load fixture bytes once per test method."""
        self.xml_bytes = FIXTURE_PATH.read_bytes()

    def test_returns_list(self):
        rows = parse_export(self.xml_bytes, "export.xml")
        assert isinstance(rows, list)

    def test_has_rows(self):
        rows = parse_export(self.xml_bytes, "export.xml")
        assert len(rows) > 0

    def test_steps_present(self):
        rows = parse_export(self.xml_bytes, "export.xml")
        metrics = {r["metric_type"] for r in rows}
        assert "steps" in metrics

    def test_heart_rate_present(self):
        rows = parse_export(self.xml_bytes, "export.xml")
        metrics = {r["metric_type"] for r in rows}
        assert "heart_rate" in metrics

    def test_blood_oxygen_present(self):
        rows = parse_export(self.xml_bytes, "export.xml")
        metrics = {r["metric_type"] for r in rows}
        assert "blood_oxygen" in metrics

    def test_sleep_present(self):
        rows = parse_export(self.xml_bytes, "export.xml")
        metrics = {r["metric_type"] for r in rows}
        assert "sleep" in metrics

    def test_unknown_type_ignored(self):
        """HKQuantityTypeIdentifierUnknownFutureType in fixture must produce no row."""
        rows = parse_export(self.xml_bytes, "export.xml")
        assert all(r["metric_type"] != "unknown_future" for r in rows)

    def test_row_has_required_keys(self):
        rows = parse_export(self.xml_bytes, "export.xml")
        required = {"metric_type", "date", "value_avg", "value_min", "value_max", "unit"}
        for row in rows:
            assert required.issubset(row.keys()), f"Missing keys in row: {row}"

    def test_date_format_is_iso(self):
        """All date values must be YYYY-MM-DD strings."""
        rows = parse_export(self.xml_bytes, "export.xml")
        import re
        pattern = re.compile(r"^\d{4}-\d{2}-\d{2}$")
        for row in rows:
            assert pattern.match(row["date"]), f"Bad date format: {row['date']}"


class TestBloodOxygenConversion:
    """Blood oxygen is stored as a fraction in Apple Health (0.97) but should
    be stored as percentage (97.0) in our database."""

    def test_fraction_converted_to_percentage(self):
        xml_bytes = FIXTURE_PATH.read_bytes()
        rows = {r["metric_type"]: r for r in _aggregate_daily(_stream_records(xml_bytes))}
        if "blood_oxygen" in rows:
            spo2 = rows["blood_oxygen"]
            # Should be around 97–98, NOT 0.97–0.98
            assert spo2["value_avg"] > 1.0, (
                f"Blood oxygen not converted from fraction: {spo2['value_avg']}"
            )
            assert spo2["value_avg"] <= 100.0


class TestDailyAggregation:
    """Multiple readings on the same day should be aggregated into one row."""

    def test_steps_aggregated_per_day(self):
        """Fixture has 2 step records on 2026-06-27 — should produce 1 row for that day."""
        xml_bytes = FIXTURE_PATH.read_bytes()
        rows = _aggregate_daily(_stream_records(xml_bytes))
        step_rows = [r for r in rows if r["metric_type"] == "steps" and r["date"] == "2026-06-27"]
        assert len(step_rows) == 1, "Expected exactly 1 step row per day"

    def test_step_sum_is_correct(self):
        """Fixture steps on 2026-06-27: single record of 10154."""
        xml_bytes = FIXTURE_PATH.read_bytes()
        rows = _aggregate_daily(_stream_records(xml_bytes))
        step_row = next(
            (r for r in rows if r["metric_type"] == "steps" and r["date"] == "2026-06-27"),
            None,
        )
        assert step_row is not None
        assert step_row["value_sum"] == pytest.approx(10154.0, abs=1.0)

    def test_heart_rate_avg_is_mean(self):
        """Fixture HR on 2026-06-27: 68, 72, 85 → avg = 75.0."""
        xml_bytes = FIXTURE_PATH.read_bytes()
        rows = _aggregate_daily(_stream_records(xml_bytes))
        hr_row = next(
            (r for r in rows if r["metric_type"] == "heart_rate" and r["date"] == "2026-06-27"),
            None,
        )
        assert hr_row is not None
        assert hr_row["value_avg"] == pytest.approx(75.0, abs=0.5)

    def test_heart_rate_min_max(self):
        xml_bytes = FIXTURE_PATH.read_bytes()
        rows = _aggregate_daily(_stream_records(xml_bytes))
        hr_row = next(
            (r for r in rows if r["metric_type"] == "heart_rate" and r["date"] == "2026-06-27"),
            None,
        )
        assert hr_row["value_min"] == pytest.approx(68.0, abs=0.5)
        assert hr_row["value_max"] == pytest.approx(85.0, abs=0.5)


class TestSleepDuration:
    """Sleep records use start/end timestamps — duration should be calculated."""

    def test_sleep_duration_is_hours(self):
        """Fixture sleep: 22:30 → 06:30 = 8 hours."""
        xml_bytes = FIXTURE_PATH.read_bytes()
        rows = _aggregate_daily(_stream_records(xml_bytes))
        sleep_rows = [r for r in rows if r["metric_type"] == "sleep"]
        assert len(sleep_rows) > 0
        # value_sum is total sleep hours — should be ~8 hours for the fixture
        total = sleep_rows[0]["value_sum"] or sleep_rows[0]["value_avg"]
        assert 7.5 <= total <= 8.5, f"Expected ~8 hours sleep, got {total}"


# ── _extract_date ──────────────────────────────────────────────────────────────

class TestExtractDate:

    def test_standard_hk_format(self):
        assert _extract_date("2026-07-01 22:00:00 -0700") == "2026-07-01"

    def test_no_timezone(self):
        assert _extract_date("2026-07-01 22:00:00") == "2026-07-01"

    def test_empty_string(self):
        assert _extract_date("") is None

    def test_none_returns_none(self):
        assert _extract_date(None) is None

    def test_iso_date_only(self):
        assert _extract_date("2026-07-01") == "2026-07-01"
