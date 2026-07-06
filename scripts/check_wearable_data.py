"""
Quick verification script — checks what wearable data is in Supabase.

Run from the HeathCareAgent directory:
    python scripts/check_wearable_data.py

Or with a specific user_id:
    python scripts/check_wearable_data.py --user YOUR_USER_ID
"""

import os
import sys
import argparse
from pathlib import Path

# Allow running from project root
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from db.supabase_client import get_client


def check_wearable_data(user_id: str | None = None) -> None:
    sb = get_client()

    # ── 1. Count rows ──────────────────────────────────────────────────────
    q = sb.table("wearable_readings").select(
        "metric_type, value_avg, value_min, value_max, value_sum, date, unit, source_name"
    )
    if user_id:
        q = q.eq("user_id", user_id)
    resp = q.order("date", desc=False).execute()
    rows = resp.data or []

    if not rows:
        target = f"user {user_id}" if user_id else "any user"
        print(f"\n[!] No wearable_readings rows found for {target}.")
        print("    Did you upload the Apple Health export on the Wearable page?")
        return

    # ── 2. Summary per metric type ─────────────────────────────────────────
    from collections import defaultdict
    by_metric: dict[str, list] = defaultdict(list)
    for row in rows:
        by_metric[row["metric_type"]].append(row)

    print(f"\n{'='*58}")
    print(f"  Wearable data summary — {len(rows)} total rows")
    print(f"  User filter: {user_id or '(all users)'}")
    print(f"{'='*58}")

    for metric, entries in sorted(by_metric.items()):
        values = [e["value_avg"] for e in entries if e.get("value_avg") is not None]
        unit   = entries[0].get("unit", "")
        dates  = sorted(e["date"] for e in entries if e.get("date"))
        avg    = sum(values) / len(values) if values else 0.0
        print(f"\n  {metric.upper()}")
        print(f"    Rows      : {len(entries)}")
        print(f"    Date range: {dates[0] if dates else '?'} → {dates[-1] if dates else '?'}")
        print(f"    Avg value : {avg:.2f} {unit}")
        print(f"    Min       : {min(values):.2f} {unit}" if values else "")
        print(f"    Max       : {max(values):.2f} {unit}" if values else "")
        print(f"    Source    : {entries[0].get('source_name', '?')}")

    print(f"\n{'='*58}")
    print(f"  Metrics present: {', '.join(sorted(by_metric.keys()))}")
    print(f"  Total rows     : {len(rows)}")
    print(f"{'='*58}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check wearable data in Supabase")
    parser.add_argument("--user", help="Filter by specific user_id", default=None)
    args = parser.parse_args()
    check_wearable_data(args.user)
