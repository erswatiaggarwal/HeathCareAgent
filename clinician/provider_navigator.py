"""
Provider navigator — Requirement 5.

Extracts primary care provider details from the patient profile and sends
the health report to the provider via the Resend API.

Design decisions:
  - Provider data lives in the patients table (4 optional TEXT columns).
    No separate providers table — one provider per patient is the demo use case.
  - send_report_to_provider() reuses the same Resend SDK and env vars as
    notifications/email_sender.py (RESEND_API_KEY, ALERT_FROM_EMAIL).
  - Email body uses clinical language (addressed to the provider, not the patient).
  - Raw metric values ARE included in the provider email (unlike the patient alert
    which uses status labels only), because the provider needs the actual numbers.
  - Never raises — returns True/False so the UI can show success/error without try/except.
"""

from __future__ import annotations
import os
from datetime import date

from clinician.evaluator import EvaluationResult
from clinician.narrative_generator import HealthReport


def get_provider_info(profile: dict) -> dict | None:
    """
    Extract primary care provider fields from the raw profile dict.

    Returns a dict with keys {name, phone, email, scheduling_url} if at least
    one field is set, or None if the patient hasn't added provider details yet.
    """
    fields = {
        "name":            (profile.get("provider_name") or "").strip(),
        "phone":           (profile.get("provider_phone") or "").strip(),
        "email":           (profile.get("provider_email") or "").strip(),
        "scheduling_url":  (profile.get("provider_scheduling_url") or "").strip(),
    }
    return fields if any(fields.values()) else None


def send_report_to_provider(
    provider_email: str,
    patient_name: str,
    provider_name: str,
    eval_result: EvaluationResult,
    health_report: HealthReport,
    pdf_bytes: bytes,
    cc_email: str | None = None,
) -> bool:
    """
    Send the health PDF report to the primary care provider via Resend.

    Args:
        provider_email:  Destination email address (provider's inbox).
        patient_name:    Patient's full name — shown in subject + body.
        provider_name:   Provider's name — personalises the salutation.
        eval_result:     EvaluationResult — used to build the metric table.
        health_report:   HealthReport — AI summary and recommendations.
        pdf_bytes:       Rendered PDF (from generate_pdf_bytes) as raw bytes.
        cc_email:        Optional CC address (patient's notification_email).

    Returns:
        True on success, False on any error (never raises).
    """
    api_key = os.getenv("RESEND_API_KEY", "")
    if not api_key:
        return False

    try:
        import base64
        import resend

        resend.api_key = api_key

        today = date.today().strftime("%B %d, %Y")
        from_addr = os.getenv("ALERT_FROM_EMAIL", "healthalert@resend.dev")
        salutation = f"Dear {provider_name}," if provider_name else "Dear Doctor,"

        red_metrics = [m for m in eval_result.metrics if m.status == "red"]
        yellow_metrics = [m for m in eval_result.metrics if m.status == "yellow"]

        metric_rows = ""
        for m in (red_metrics + yellow_metrics):
            val_str = f"{m.value:g} {m.unit}" if m.value is not None else "N/A"
            color = "#DC2626" if m.status == "red" else "#B45309"
            metric_rows += (
                f"<tr>"
                f"<td style='padding:6px 10px;border-bottom:1px solid #eee'>{m.marker_name}</td>"
                f"<td style='padding:6px 10px;border-bottom:1px solid #eee;font-weight:600'>{val_str}</td>"
                f"<td style='padding:6px 10px;border-bottom:1px solid #eee;color:{color};font-weight:600'>"
                f"{m.status_label}</td>"
                f"<td style='padding:6px 10px;border-bottom:1px solid #eee;font-size:12px;color:#666'>"
                f"{m.guideline}</td>"
                f"</tr>"
            )

        metric_table = (
            f"<table style='width:100%;border-collapse:collapse;margin:16px 0'>"
            f"<thead><tr style='background:#f4f4f4'>"
            f"<th style='padding:8px 10px;text-align:left'>Metric</th>"
            f"<th style='padding:8px 10px;text-align:left'>Value</th>"
            f"<th style='padding:8px 10px;text-align:left'>Status</th>"
            f"<th style='padding:8px 10px;text-align:left'>Guideline</th>"
            f"</tr></thead><tbody>{metric_rows}</tbody></table>"
        ) if metric_rows else "<p><em>No abnormal metrics.</em></p>"

        summary_block = (
            f"<p><strong>AI Health Summary:</strong><br>{health_report.summary}</p>"
            if health_report.summary and not health_report.error
            else ""
        )

        html_body = f"""
        <div style="font-family:Arial,sans-serif;max-width:680px;margin:0 auto;color:#222">
          <h2 style="color:#1e3a5f">Health Report — {patient_name}</h2>
          <p>{salutation}</p>
          <p>Your patient <strong>{patient_name}</strong> has shared their health report
             generated on <strong>{today}</strong> using HeathCareAgent. The report includes
             lab results, wearable data analysis, and AI-assisted interpretation.</p>

          <h3 style="color:#374151;margin-top:24px">Metrics Requiring Attention</h3>
          {metric_table}

          {summary_block}

          <p>The full report is attached as a PDF. This report is AI-generated and intended
             as supplementary information only — not a substitute for clinical assessment.</p>

          <p style="color:#666;font-size:12px;margin-top:32px;border-top:1px solid #eee;
                     padding-top:12px">
            This message was sent because your patient shared their health data
            via HeathCareAgent. This is not a clinical alert system. For medical emergencies,
            call emergency services.
          </p>
        </div>
        """

        filename = f"health_report_{date.today().isoformat()}.pdf"
        b64_content = base64.b64encode(pdf_bytes).decode("utf-8")

        params: dict = {
            "from":    from_addr,
            "to":      [provider_email],
            "subject": f"Health Report for {patient_name} — shared by patient ({today})",
            "html":    html_body,
            "attachments": [{"filename": filename, "content": b64_content}],
        }
        if cc_email:
            params["cc"] = [cc_email]

        resend.Emails.send(params)
        return True

    except Exception:
        return False
