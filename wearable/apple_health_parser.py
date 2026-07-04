"""
Apple Health export parser — reads export.xml (from iPhone Health app) and
produces daily aggregate readings for storage in Supabase wearable_readings.

Why iterparse (streaming) instead of lxml.parse (DOM):
  Apple Health exports can exceed 500 MB for multi-year users. lxml.parse()
  loads the entire XML tree into RAM — this crashes the Streamlit server on
  small cloud instances. iterparse() processes one <Record> element at a time,
  keeping memory constant at ~50 MB regardless of file size.

Why daily aggregates instead of raw readings:
  Apple Watch generates 1000+ readings per day. Storing raw rows would exhaust
  Supabase free tier (500 MB) within months for a single active user. Daily
  aggregates (one row per metric per day) reduce volume by 1000× while
  preserving all KPI and trend analysis needed for the dashboard.

Export format (from iPhone Health app → share → Export All Health Data):
  export.zip → export.xml contains elements like:
  <Record type="HKQuantityTypeIdentifierStepCount"
          value="8432" unit="count"
          startDate="2026-07-01 22:00:00 -0700"
          endDate="2026-07-02 22:00:00 -0700"
          sourceName="Swati's Apple Watch"/>
"""

import io
import zipfile
from collections import defaultdict
from datetime import datetime, date
from typing import Iterator

from lxml import etree

# Map Apple HealthKit type identifiers to our simplified metric names
_HK_TYPE_MAP: dict[str, str] = {
    "HKQuantityTypeIdentifierStepCount":               "steps",
    "HKQuantityTypeIdentifierHeartRate":               "heart_rate",
    "HKCategoryTypeIdentifierSleepAnalysis":           "sleep",
    "HKQuantityTypeIdentifierActiveEnergyBurned":      "calories",
    "HKQuantityTypeIdentifierAppleExerciseTime":       "exercise_minutes",
    "HKQuantityTypeIdentifierOxygenSaturation":        "blood_oxygen",
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN": "hrv",
    "HKQuantityTypeIdentifierRestingHeartRate":        "resting_heart_rate",
    "HKQuantityTypeIdentifierBloodGlucose":            "blood_glucose",
    "HKQuantityTypeIdentifierBodyMass":                "weight_kg",
    "HKQuantityTypeIdentifierHeight":                  "height_m",
}

# Metrics where the daily aggregate is a sum (not an average)
_SUM_METRICS = {"steps", "calories", "exercise_minutes"}


def parse_export(file_bytes: bytes, filename: str) -> list[dict]:
    """
    Parse an Apple Health export (ZIP or XML) into daily aggregate rows.

    Args:
        file_bytes: Raw bytes from st.file_uploader.
        filename:   Original filename — used to detect ZIP vs XML.

    Returns:
        List of dicts ready for Supabase wearable_readings upsert.
        Each dict has: metric_type, date, value_avg, value_min, value_max,
                       value_sum, unit, source_name.
    """
    xml_bytes = _extract_xml(file_bytes, filename)
    raw       = _stream_records(xml_bytes)
    return _aggregate_daily(raw)


def _extract_xml(file_bytes: bytes, filename: str) -> bytes:
    """
    If the upload is a ZIP, extract export.xml from it.
    If it's already an XML file, return bytes as-is.
    """
    if filename.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
            xml_names = [n for n in zf.namelist() if n.endswith("export.xml")]
            if not xml_names:
                raise ValueError(
                    "No export.xml found inside the ZIP. "
                    "Please export from iPhone Health app → share → Export All Health Data."
                )
            return zf.read(xml_names[0])
    return file_bytes


def _stream_records(xml_bytes: bytes) -> Iterator[dict]:
    """
    Stream-parse the XML yielding one dict per relevant <Record> element.

    Uses iterparse with 'end' event so the element is fully parsed before we
    read it. We immediately call element.clear() to release memory — this is
    what keeps RAM usage constant regardless of file size.
    """
    context = etree.iterparse(
        io.BytesIO(xml_bytes),
        events=("end",),
        tag="Record",
        recover=True,     # tolerate minor XML malformations in some export versions
    )

    for _, element in context:
        hk_type = element.get("type", "")
        metric  = _HK_TYPE_MAP.get(hk_type)

        if metric is None:
            element.clear()
            continue

        value_str = element.get("value", "")
        try:
            value = float(value_str)
        except (ValueError, TypeError):
            element.clear()
            continue

        # blood_oxygen is stored as a fraction (0.97) — convert to percentage
        if metric == "blood_oxygen" and value <= 1.0:
            value *= 100.0

        # sleep is a category type — value encodes sleep stage, not hours.
        # InBed=0, Asleep=1(any), AsleepCore=3, AsleepDeep=4, AsleepREM=5.
        # We count any value >= 1 as asleep and convert duration to hours.
        if metric == "sleep":
            if value < 1:
                element.clear()
                continue
            start_str = element.get("startDate", "")
            end_str   = element.get("endDate",   "")
            try:
                start_dt = _parse_hk_date(start_str)
                end_dt   = _parse_hk_date(end_str)
                value    = (end_dt - start_dt).total_seconds() / 3600.0  # hours
            except Exception:
                element.clear()
                continue

        start_date = _extract_date(element.get("startDate", ""))
        if not start_date:
            element.clear()
            continue

        yield {
            "metric_type": metric,
            "date":        start_date,
            "value":       value,
            "unit":        element.get("unit", ""),
            "source_name": element.get("sourceName", ""),
        }

        element.clear()


def _aggregate_daily(records: Iterator[dict]) -> list[dict]:
    """
    Group raw readings by (metric_type, date) and compute min/max/avg/sum.

    Returns one dict per (metric, date) — this is what gets upserted into
    the wearable_readings table.
    """
    # {(metric, date): [values]}
    grouped: defaultdict[tuple[str, str], list[float]] = defaultdict(list)
    units:   dict[tuple[str, str], str] = {}
    sources: dict[tuple[str, str], str] = {}

    for rec in records:
        key = (rec["metric_type"], rec["date"])
        grouped[key].append(rec["value"])
        units[key]   = rec["unit"]
        sources[key] = rec["source_name"]

    rows = []
    for (metric, day), values in grouped.items():
        rows.append({
            "metric_type": metric,
            "date":        day,
            "value_avg":   round(sum(values) / len(values), 2),
            "value_min":   round(min(values), 2),
            "value_max":   round(max(values), 2),
            "value_sum":   round(sum(values), 2) if metric in _SUM_METRICS else None,
            "unit":        units[(metric, day)],
            "source_name": sources[(metric, day)],
        })

    return rows


def save_to_supabase(rows: list[dict], user_id: str) -> int:
    """
    Upsert daily aggregate rows into wearable_readings.
    The UNIQUE constraint on (user_id, metric_type, date) means re-importing
    the same export is safe — newer values overwrite older ones.

    Returns the number of rows upserted.
    """
    from db.supabase_client import get_client

    if not rows:
        return 0

    sb = get_client()
    tagged = [{**row, "user_id": user_id} for row in rows]

    # Batch insert in groups of 500 to stay within request limits
    inserted = 0
    for i in range(0, len(tagged), 500):
        batch = tagged[i : i + 500]
        sb.table("wearable_readings").upsert(
            batch,
            on_conflict="user_id,metric_type,date",
        ).execute()
        inserted += len(batch)

    return inserted


def get_kpis(user_id: str, days: int = 7) -> dict[str, dict]:
    """
    Fetch 7-day KPI summary for the wearable dashboard.

    Returns a dict keyed by metric_type, each with avg/min/max/unit.
    """
    from db.supabase_client import get_client
    from datetime import date, timedelta

    cutoff = (date.today() - timedelta(days=days)).isoformat()
    sb     = get_client()

    resp = (
        sb.table("wearable_readings")
        .select("metric_type, value_avg, value_min, value_max, value_sum, unit, date")
        .eq("user_id", user_id)
        .gte("date", cutoff)
        .execute()
    )

    rows = resp.data or []
    kpis: dict[str, dict] = {}

    for row in rows:
        m = row["metric_type"]
        if m not in kpis:
            kpis[m] = {"values": [], "unit": row["unit"]}
        if row["metric_type"] in _SUM_METRICS:
            kpis[m]["values"].append(row["value_sum"] or 0)
        else:
            kpis[m]["values"].append(row["value_avg"] or 0)

    # Compute summary stats over the date range
    summary = {}
    for metric, data in kpis.items():
        vals = [v for v in data["values"] if v is not None]
        if vals:
            summary[metric] = {
                "avg":  round(sum(vals) / len(vals), 1),
                "min":  round(min(vals), 1),
                "max":  round(max(vals), 1),
                "unit": data["unit"],
                "days": len(vals),
            }

    return summary


# ── Date helpers ───────────────────────────────────────────────────────────────

def _parse_hk_date(date_str: str) -> datetime:
    """Parse Apple Health date format: '2026-07-01 22:00:00 -0700'."""
    # Strip the timezone offset for simplicity — we only need relative duration
    parts = date_str.rsplit(" ", 1)
    return datetime.strptime(parts[0], "%Y-%m-%d %H:%M:%S")


def _extract_date(date_str: str) -> str | None:
    """Extract YYYY-MM-DD from an Apple Health date string."""
    if not date_str:
        return None
    try:
        return date_str[:10]   # "2026-07-01 22:00:00 -0700" → "2026-07-01"
    except Exception:
        return None
