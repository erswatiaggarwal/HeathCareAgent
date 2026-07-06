"""
Verify all Supabase tables have correct data after importing.

Tables checked:
  patients           — profile rows
  documents          — uploaded PDF metadata
  wearable_readings  — Apple Watch daily aggregates
  document_chunks    — PDF chunks + embeddings (count only — embeddings are big)
  audit_log          — action trail

Run from the HeathCareAgent directory:
    python scripts/verify_db.py

Filter to one user:
    python scripts/verify_db.py --user YOUR_USER_ID

Show all individual rows (verbose):
    python scripts/verify_db.py --verbose
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from db.supabase_client import get_client


# ── Helpers ────────────────────────────────────────────────────────────────────

def _hdr(title: str) -> None:
    print(f"\n{'─'*60}")
    print(f"  {title}")
    print(f"{'─'*60}")

def _ok(msg: str)   -> None: print(f"  ✓  {msg}")
def _warn(msg: str) -> None: print(f"  ⚠  {msg}")
def _err(msg: str)  -> None: print(f"  ✕  {msg}")
def _row(msg: str)  -> None: print(f"     {msg}")


# ── Table checks ───────────────────────────────────────────────────────────────

def check_patients(sb, user_id: str | None, verbose: bool) -> int:
    _hdr("TABLE: patients")
    q = sb.table("patients").select(
        "user_id, name, date_of_birth, gender, height_cm, weight_kg, bmi, "
        "blood_type, emergency_contact, created_at"
    )
    if user_id:
        q = q.eq("user_id", user_id)
    rows = (q.execute().data or [])

    if not rows:
        _warn("No patient profiles found — complete the Profile page first.")
        return 0

    _ok(f"{len(rows)} patient profile(s) found")
    for r in rows:
        _row(f"user_id : {r['user_id']}")
        _row(f"name    : {r['name']}")
        _row(f"dob     : {r['date_of_birth']}")
        _row(f"gender  : {r['gender']}")
        _row(f"height  : {r['height_cm']} cm   weight: {r['weight_kg']} kg   BMI: {r.get('bmi','—')}")
        # Validation checks
        if not r.get("name"):
            _err("name is NULL — profile incomplete")
        if not r.get("date_of_birth"):
            _err("date_of_birth is NULL — profile incomplete")
        if r.get("height_cm") and not (50 <= r["height_cm"] <= 250):
            _err(f"height_cm {r['height_cm']} is outside valid range 50–250")
        if r.get("weight_kg") and not (1 <= r["weight_kg"] <= 300):
            _err(f"weight_kg {r['weight_kg']} is outside valid range 1–300")
        if verbose:
            print()
    return len(rows)


def check_documents(sb, user_id: str | None, verbose: bool) -> int:
    _hdr("TABLE: documents")
    q = sb.table("documents").select(
        "doc_id, user_id, filename, doc_type, upload_date, report_date, chunk_count"
    ).order("upload_date", desc=True)
    if user_id:
        q = q.eq("user_id", user_id)
    rows = (q.execute().data or [])

    if not rows:
        _warn("No documents found — upload a PDF on the Documents page first.")
        return 0

    _ok(f"{len(rows)} document(s) found")

    from collections import Counter
    type_counts = Counter(r["doc_type"] for r in rows)
    for dtype, cnt in type_counts.most_common():
        _row(f"{dtype:<20} {cnt} document(s)")

    if verbose:
        print()
        for r in rows:
            _row(f"doc_id     : {r['doc_id']}")
            _row(f"filename   : {r['filename']}")
            _row(f"type       : {r['doc_type']}")
            _row(f"uploaded   : {str(r.get('upload_date',''))[:19]}")
            _row(f"report date: {r.get('report_date','—')}")
            _row(f"chunks     : {r.get('chunk_count', 0)}")
            # Validation
            if not r.get("filename"):
                _err("filename is NULL")
            if r.get("chunk_count", 0) == 0:
                _warn(f"{r['filename']} has 0 chunks — embedding may have failed")
            print()
    else:
        # Non-verbose: just flag problems
        zero_chunks = [r["filename"] for r in rows if r.get("chunk_count", 0) == 0]
        if zero_chunks:
            for f in zero_chunks:
                _warn(f"'{f}' has 0 chunks — embedding may have failed")

    return len(rows)


def check_wearable(sb, user_id: str | None, verbose: bool) -> int:
    _hdr("TABLE: wearable_readings")
    q = sb.table("wearable_readings").select(
        "id, user_id, metric_type, date, value_avg, value_min, value_max, value_sum, unit, source_name"
    ).order("date", desc=False)
    if user_id:
        q = q.eq("user_id", user_id)
    rows = (q.execute().data or [])

    if not rows:
        _warn("No wearable data found — import Apple Health export on the Wearable page.")
        return 0

    _ok(f"{len(rows)} daily reading row(s) found")

    # Group by metric
    from collections import defaultdict
    by_metric: dict[str, list] = defaultdict(list)
    for r in rows:
        by_metric[r["metric_type"]].append(r)

    _row(f"Metrics    : {', '.join(sorted(by_metric.keys()))}")

    for metric, entries in sorted(by_metric.items()):
        dates = sorted(e["date"] for e in entries if e.get("date"))
        avgs  = [e["value_avg"] for e in entries if e.get("value_avg") is not None]
        unit  = entries[0].get("unit", "")
        overall_avg = sum(avgs) / len(avgs) if avgs else 0.0
        _ok(f"{metric:<20} {len(entries):>3} days  "
            f"avg={overall_avg:>8.1f} {unit}  "
            f"range {dates[0]} → {dates[-1]}")

        if verbose:
            for e in entries:
                _row(f"  {e['date']}  avg={e.get('value_avg','—')!s:>8}  "
                     f"min={e.get('value_min','—')!s:>8}  "
                     f"max={e.get('value_max','—')!s:>8}  {unit}")

    # Validation: flag any rows where value_avg is NULL
    null_avgs = [r for r in rows if r.get("value_avg") is None]
    if null_avgs:
        _warn(f"{len(null_avgs)} row(s) have NULL value_avg — parser may have missed those readings")

    return len(rows)


def check_document_chunks(sb, user_id: str | None) -> int:
    _hdr("TABLE: document_chunks")
    # Don't SELECT embedding — it's a 384-float vector, would flood the output
    q = sb.table("document_chunks").select("id, user_id, doc_id, content, metadata, created_at")
    if user_id:
        q = q.eq("user_id", user_id)
    # Limit to 500 for count — full table could be huge
    rows = (q.limit(500).execute().data or [])

    if not rows:
        _warn("No document chunks found — upload and process a PDF on the Documents page.")
        return 0

    # Group by doc_id
    from collections import defaultdict, Counter
    by_doc: dict[str, list] = defaultdict(list)
    for r in rows:
        by_doc[r["doc_id"]].append(r)

    prefix = "(first 500)" if len(rows) == 500 else ""
    _ok(f"{len(rows)} chunk(s) found {prefix} across {len(by_doc)} document(s)")

    for doc_id, chunks in by_doc.items():
        types = Counter(
            c.get("metadata", {}).get("doc_type", "?") if c.get("metadata") else "?"
            for c in chunks
        )
        table_count = sum(
            1 for c in chunks
            if c.get("metadata") and c["metadata"].get("is_table")
        )
        _row(f"doc {doc_id[:8]}…  {len(chunks):>4} chunks  "
             f"tables={table_count}  types={dict(types)}")

    return len(rows)


def check_audit_log(sb, user_id: str | None, verbose: bool) -> int:
    _hdr("TABLE: audit_log")
    q = sb.table("audit_log").select(
        "id, user_id, action, resource, timestamp"
    ).order("timestamp", desc=True).limit(50)
    if user_id:
        q = q.eq("user_id", user_id)
    rows = (q.execute().data or [])

    if not rows:
        _warn("No audit log entries — actions are logged when you use the app.")
        return 0

    from collections import Counter
    action_counts = Counter(r["action"] for r in rows)
    _ok(f"{len(rows)} audit entry/entries (most recent 50)")
    for action, cnt in action_counts.most_common():
        _row(f"{action:<25} {cnt} event(s)")

    if verbose:
        print()
        for r in rows:
            _row(f"{str(r.get('timestamp',''))[:19]}  {r['action']:<20}  "
                 f"{str(r.get('resource',''))[:50]}")

    return len(rows)


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Verify all Supabase tables")
    parser.add_argument("--user",    help="Filter by specific user_id", default=None)
    parser.add_argument("--verbose", action="store_true", help="Show individual rows")
    args = parser.parse_args()

    sb = get_client()

    print(f"\n{'='*60}")
    print("  HeathCareAgent — Database Verification")
    if args.user:
        print(f"  Filtering to user: {args.user}")
    print(f"{'='*60}")

    totals: dict[str, int] = {}
    totals["patients"]          = check_patients(sb, args.user, args.verbose)
    totals["documents"]         = check_documents(sb, args.user, args.verbose)
    totals["wearable_readings"] = check_wearable(sb, args.user, args.verbose)
    totals["document_chunks"]   = check_document_chunks(sb, args.user)
    totals["audit_log"]         = check_audit_log(sb, args.user, args.verbose)

    # ── Summary ────────────────────────────────────────────────────────────
    _hdr("SUMMARY")
    all_ok = True
    for table, count in totals.items():
        if count > 0:
            _ok(f"{table:<25} {count} row(s)")
        else:
            _warn(f"{table:<25} 0 rows  ← needs data")
            all_ok = False

    if all_ok:
        print(f"\n  All tables populated. Data looks correct.\n")
    else:
        print(f"\n  Some tables are empty — see warnings above.\n")
        print("  Typical order to populate tables:")
        print("    1. Register + complete Profile page  → patients")
        print("    2. Upload PDF on Documents page      → documents + document_chunks")
        print("    3. Import Apple Health on Wearable   → wearable_readings")
        print("    4. Any page action                   → audit_log")
        print()


if __name__ == "__main__":
    main()
