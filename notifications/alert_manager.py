"""
Alert Manager — decides when to send health alert emails and orchestrates the send.

Gating logic (all must pass before sending):
  1. At least one metric has status "red"
  2. The patient's profile contains a non-empty notification_email
  3. RESEND_API_KEY is set in the environment
  4. An alert has not already been sent this session (session_state guard)

The session_state guard prevents duplicate emails if the user revisits Page 7
within the same browser session without clicking Re-run. The guard is cleared
when the user clicks Re-run (which clears all analysis cache keys).

Why not auto-send on page load:
  Auto-send is startling — the user may not have consented to email delivery
  at the moment the analysis page loads. A manual "Send Alert Email" button
  with clear guard messages is more transparent and GDPR-friendly.
"""

from __future__ import annotations
import os
from dataclasses import dataclass, field

import streamlit as st

from clinician.data_collector import PatientSnapshot
from clinician.evaluator import EvaluationResult
from clinician.narrative_generator import HealthReport
from db.audit_logger import log_action, EMAIL_ALERT_SENT
from notifications.email_sender import send_health_alert


@dataclass
class AlertResult:
    sent:      bool
    recipient: str | None = None
    red_count: int        = 0
    error:     str | None = None   # human-readable reason why not sent


def check_and_alert(
    user_id:      str,
    snapshot:     PatientSnapshot,
    eval_result:  EvaluationResult,
    health_report: HealthReport,
    pdf_bytes:    bytes | None = None,
) -> AlertResult:
    """
    Run all guards, then send the alert email if they all pass.

    Parameters
    ----------
    user_id:       Supabase auth UID — used only for the audit log.
    snapshot:      PatientSnapshot from collect_patient_data().
    eval_result:   EvaluationResult from evaluate_patient().
    health_report: HealthReport from generate_narrative().
    pdf_bytes:     Optional PDF to attach. If None, no attachment is sent.

    Returns
    -------
    AlertResult describing what happened (sent or why not).
    """
    red_metrics = [m for m in eval_result.metrics if m.status == "red"]
    red_count   = len(red_metrics)

    # Guard 1: must have red metrics to alert on
    if red_count == 0:
        return AlertResult(sent=False, red_count=0, error="no_red_metrics")

    # Guard 2: notification_email must be set
    profile      = snapshot.profile or {}
    notify_email = profile.get("notification_email") or ""
    if not notify_email.strip():
        return AlertResult(sent=False, red_count=red_count, error="no_notification_email")

    # Guard 3: API key must be configured
    if not os.getenv("RESEND_API_KEY", ""):
        return AlertResult(sent=False, red_count=red_count, error="no_api_key")

    # Guard 4: don't re-send within the same browser session
    if st.session_state.get("alert_sent_this_session"):
        return AlertResult(
            sent=True,
            recipient=notify_email,
            red_count=red_count,
            error="already_sent_this_session",
        )

    patient_name = profile.get("name", "Patient")
    success = send_health_alert(
        to_email      = notify_email,
        patient_name  = patient_name,
        red_metrics   = red_metrics,
        health_report = health_report,
        pdf_bytes     = pdf_bytes,
    )

    if success:
        st.session_state["alert_sent_this_session"] = True
        log_action(
            EMAIL_ALERT_SENT,
            user_id  = user_id,
            resource = f"{red_count} red metric{'s' if red_count > 1 else ''} · {notify_email}",
        )
        return AlertResult(sent=True, recipient=notify_email, red_count=red_count)

    return AlertResult(
        sent=False, recipient=notify_email, red_count=red_count,
        error="send_failed",
    )
