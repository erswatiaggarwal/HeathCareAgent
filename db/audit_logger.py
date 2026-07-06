"""
Audit logger — writes to the audit_log table in Supabase.

Why we audit: healthcare apps must maintain a record of who accessed what and when.
If a patient disputes a change, or there's a suspected breach, the audit log is the
source of truth. ip_hash is SHA-256 of the raw IP so abuse detection is possible
without storing personally-identifiable network data.

All writes use the service role client (bypasses RLS) because the audit log must be
append-only — users should not be able to read or delete their own audit entries.
"""

import hashlib
from datetime import datetime, timezone

from db.supabase_client import get_service_client

# Valid action constants — using literals here instead of an Enum keeps imports
# lightweight (this module is imported by almost every other module).
LOGIN          = "LOGIN"
LOGOUT         = "LOGOUT"
PROFILE_VIEW   = "PROFILE_VIEW"
PROFILE_UPDATE = "PROFILE_UPDATE"
PDF_UPLOAD          = "PDF_UPLOAD"
PDF_DELETE          = "PDF_DELETE"
RAG_QUERY           = "RAG_QUERY"
WEARABLE_UPLOAD     = "WEARABLE_UPLOAD"
VERIFICATION_CHECK  = "VERIFICATION_CHECK"
CLINICIAN_ANALYSIS           = "CLINICIAN_ANALYSIS"
EMAIL_ALERT_SENT             = "EMAIL_ALERT_SENT"
REPORT_SHARED_WITH_PROVIDER  = "REPORT_SHARED_WITH_PROVIDER"


def log_action(
    action: str,
    user_id: str | None = None,
    resource: str | None = None,
    ip: str | None = None,
) -> None:
    """
    Append one row to audit_log. Silently swallows errors so a logging
    failure never crashes the main user flow.

    Args:
        action:   One of the ACTION constants above.
        user_id:  Supabase auth UID. Can be None for failed login attempts.
        resource: Free-text context — doc_id, query string, etc.
        ip:       Raw client IP (will be hashed before storage).
    """
    try:
        sb = get_service_client()
        sb.table("audit_log").insert({
            "user_id":   user_id,
            "action":    action,
            "resource":  resource,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "ip_hash":   _hash_ip(ip) if ip else None,
        }).execute()
    except Exception:
        # Never let audit logging crash the app — log silently and continue.
        pass


def _hash_ip(ip: str) -> str:
    """SHA-256 hash of an IP address. Not reversible to the original IP."""
    return hashlib.sha256(ip.encode()).hexdigest()
