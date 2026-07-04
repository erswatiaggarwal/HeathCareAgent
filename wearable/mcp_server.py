"""
MCP server — exposes Apple Watch wearable data as 6 tools for AI agent use.

Why MCP: future AI agent requirements (Requirement 2+) will need structured access
to wearable data. MCP (Model Context Protocol) lets Claude and other agents call
these tools directly without parsing raw database responses. Each tool returns
a clean JSON structure that's easy for an LLM to reason about.

Run this server:
    python wearable/mcp_server.py

Claude Desktop integration — add to ~/Library/Application Support/Claude/claude_desktop_config.json:
    {
      "mcpServers": {
        "healthkit": {
          "command": "python",
          "args": ["/path/to/HeathCareAgent/wearable/mcp_server.py"]
        }
      }
    }

Note: this server reads from Supabase using the SUPABASE_SERVICE_ROLE_KEY so it
can access any patient's data when called with a user_id argument. In production,
the server should validate that the caller is authorised for the requested user_id.
"""

import os
import sys
from datetime import date, timedelta
from pathlib import Path

# Ensure the project root is on sys.path when running as a script
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv()

mcp = FastMCP("HealthKitServer")


# ── Tool helpers ───────────────────────────────────────────────────────────────

def _query(user_id: str, metric_type: str, start_date: str, end_date: str) -> list[dict]:
    """Fetch wearable readings from Supabase for a given user, metric, and date range."""
    from db.supabase_client import get_service_client

    sb = get_service_client()
    resp = (
        sb.table("wearable_readings")
        .select("date, value_avg, value_min, value_max, value_sum, unit")
        .eq("user_id", user_id)
        .eq("metric_type", metric_type)
        .gte("date", start_date)
        .lte("date", end_date)
        .order("date")
        .execute()
    )
    return resp.data or []


def _default_dates() -> tuple[str, str]:
    """Return last 7 days as (start_date, end_date) in YYYY-MM-DD format."""
    end   = date.today()
    start = end - timedelta(days=6)
    return start.isoformat(), end.isoformat()


# ── MCP Tools ─────────────────────────────────────────────────────────────────

@mcp.tool()
def get_steps(user_id: str, start_date: str = "", end_date: str = "") -> dict:
    """
    Get daily step counts for a patient.

    Args:
        user_id:    Supabase auth UID of the patient.
        start_date: Start date in YYYY-MM-DD format. Defaults to 7 days ago.
        end_date:   End date in YYYY-MM-DD format. Defaults to today.

    Returns:
        {daily: [{date, steps}], avg_steps, total_steps, goal_pct (10000 step goal)}
    """
    if not start_date or not end_date:
        start_date, end_date = _default_dates()

    rows = _query(user_id, "steps", start_date, end_date)
    daily = [{"date": r["date"], "steps": int(r["value_sum"] or 0)} for r in rows]

    values = [d["steps"] for d in daily if d["steps"]]
    avg    = round(sum(values) / len(values)) if values else 0
    total  = sum(values)

    return {
        "daily":       daily,
        "avg_steps":   avg,
        "total_steps": total,
        "goal_pct":    round(avg / 10000 * 100, 1),  # 10k steps/day WHO recommendation
        "unit":        "count",
    }


@mcp.tool()
def get_heart_rate(user_id: str, start_date: str = "", end_date: str = "") -> dict:
    """
    Get daily heart rate statistics for a patient.

    Returns average, minimum, and maximum heart rate per day, plus the overall
    resting heart rate trend over the period.
    """
    if not start_date or not end_date:
        start_date, end_date = _default_dates()

    rows = _query(user_id, "heart_rate", start_date, end_date)
    daily = [
        {
            "date": r["date"],
            "avg_bpm": round(r["value_avg"] or 0, 1),
            "min_bpm": round(r["value_min"] or 0, 1),
            "max_bpm": round(r["value_max"] or 0, 1),
        }
        for r in rows
    ]

    avgs = [d["avg_bpm"] for d in daily if d["avg_bpm"]]
    overall_avg = round(sum(avgs) / len(avgs), 1) if avgs else 0

    return {
        "daily":       daily,
        "overall_avg_bpm": overall_avg,
        "unit":        "bpm",
    }


@mcp.tool()
def get_sleep(user_id: str, start_date: str = "", end_date: str = "") -> dict:
    """
    Get nightly sleep duration for a patient.

    Apple Watch sleep data requires watchOS 9+ with Sleep Focus enabled.
    Returns hours of sleep per night and the 7-day average.
    """
    if not start_date or not end_date:
        start_date, end_date = _default_dates()

    rows = _query(user_id, "sleep", start_date, end_date)
    nightly = [
        {"date": r["date"], "hours": round(r["value_sum"] or 0, 1)}
        for r in rows
    ]

    values = [n["hours"] for n in nightly if n["hours"]]
    avg    = round(sum(values) / len(values), 1) if values else 0

    return {
        "nightly":      nightly,
        "avg_hours":    avg,
        "recommended":  8.0,   # CDC recommendation for adults
        "deficit_hrs":  round(max(0, 8.0 - avg), 1),
        "unit":         "hours",
    }


@mcp.tool()
def get_activity(user_id: str, start_date: str = "", end_date: str = "") -> dict:
    """
    Get daily active calories burned and exercise minutes for a patient.

    Active calories are calories burned above the resting metabolic rate.
    Exercise minutes count minutes above a brisk walk intensity.
    """
    if not start_date or not end_date:
        start_date, end_date = _default_dates()

    cal_rows  = _query(user_id, "calories",         start_date, end_date)
    exer_rows = _query(user_id, "exercise_minutes", start_date, end_date)

    cal_by_date  = {r["date"]: r["value_sum"] or 0 for r in cal_rows}
    exer_by_date = {r["date"]: r["value_sum"] or 0 for r in exer_rows}
    all_dates    = sorted(set(cal_by_date) | set(exer_by_date))

    daily = [
        {
            "date":             d,
            "active_calories":  round(cal_by_date.get(d, 0), 0),
            "exercise_minutes": round(exer_by_date.get(d, 0), 0),
        }
        for d in all_dates
    ]

    cals  = [d["active_calories"]  for d in daily]
    exers = [d["exercise_minutes"] for d in daily]

    return {
        "daily":              daily,
        "avg_calories":       round(sum(cals) / len(cals),   0) if cals  else 0,
        "avg_exercise_min":   round(sum(exers) / len(exers), 0) if exers else 0,
        "who_target_min":     150,   # WHO: 150 min moderate exercise per week
    }


@mcp.tool()
def get_blood_oxygen(user_id: str, start_date: str = "", end_date: str = "") -> dict:
    """
    Get blood oxygen (SpO2) readings for a patient.

    Requires Apple Watch Series 6 or later. Normal SpO2 is 95–100%.
    Values below 90% may indicate a medical issue and warrant clinical evaluation.
    """
    if not start_date or not end_date:
        start_date, end_date = _default_dates()

    rows = _query(user_id, "blood_oxygen", start_date, end_date)
    if not rows:
        return {
            "available": False,
            "note": "No SpO2 data found. Requires Apple Watch Series 6+ with Blood Oxygen enabled.",
        }

    daily = [
        {"date": r["date"], "spo2_pct": round(r["value_avg"] or 0, 1)}
        for r in rows
    ]
    avgs    = [d["spo2_pct"] for d in daily]
    avg_spo2 = round(sum(avgs) / len(avgs), 1) if avgs else 0
    low_days = [d for d in daily if d["spo2_pct"] < 95]

    return {
        "available":   True,
        "daily":       daily,
        "avg_spo2":    avg_spo2,
        "low_days":    low_days,   # days with SpO2 < 95% (flag for review)
        "unit":        "%",
    }


@mcp.tool()
def get_hrv(user_id: str, start_date: str = "", end_date: str = "") -> dict:
    """
    Get Heart Rate Variability (SDNN) for a patient.

    HRV measures the variation in time between heartbeats. Higher HRV generally
    indicates better cardiovascular fitness and recovery. Requires Apple Watch.
    """
    if not start_date or not end_date:
        start_date, end_date = _default_dates()

    rows = _query(user_id, "hrv", start_date, end_date)
    if not rows:
        return {
            "available": False,
            "note": "No HRV data found. Ensure Apple Watch is worn during sleep.",
        }

    daily = [
        {"date": r["date"], "sdnn_ms": round(r["value_avg"] or 0, 1)}
        for r in rows
    ]
    values = [d["sdnn_ms"] for d in daily]
    avg    = round(sum(values) / len(values), 1) if values else 0

    # Trend: positive if last 3 days avg > first 3 days avg
    trend = "insufficient_data"
    if len(values) >= 6:
        early = sum(values[:3]) / 3
        late  = sum(values[-3:]) / 3
        trend = "improving" if late > early else "declining" if late < early else "stable"

    return {
        "available": True,
        "daily":     daily,
        "avg_sdnn":  avg,
        "trend":     trend,
        "unit":      "ms",
        "note":      "Higher HRV generally indicates better recovery and fitness.",
    }


if __name__ == "__main__":
    mcp.run()
