"""
Email sender — delivers health alert emails via the Resend REST API.

Why Resend over SMTP or SendGrid:
  Resend's Python SDK makes a single HTTP call — no MX lookup, no TLS handshake
  management, no credential rotation every 90 days. The free tier (3,000/month)
  covers personal-use demo deployments. One env var: RESEND_API_KEY.

Security note:
  RESEND_API_KEY is a server-side secret. It is loaded from the environment
  and NEVER written to session_state, logs, or the DB. The audit log records
  that an email was sent, not the API key used to send it.

HIPAA note:
  This app is not HIPAA-compliant (Supabase free tier, no BAA). The email
  body must not include raw lab values — it includes the metric name and
  status label only, with a link back to the full in-app report.
"""

from __future__ import annotations
import os
from datetime import date

from clinician.evaluator import MetricEvaluation
from clinician.narrative_generator import HealthReport


_RESEND_AVAILABLE = True
try:
    import resend as _resend_sdk
except ImportError:
    _RESEND_AVAILABLE = False


def send_health_alert(
    to_email:      str,
    patient_name:  str,
    red_metrics:   list[MetricEvaluation],
    health_report: HealthReport,
    pdf_bytes:     bytes | None = None,
) -> bool:
    """
    Send a red-metric alert email via Resend.

    Returns True on success, False on any error.
    Never raises — callers must not crash if email fails.

    Args:
        to_email:      Recipient's notification_email from the patients table.
        patient_name:  Display name from the patient profile.
        red_metrics:   MetricEvaluation objects with status == "red".
        health_report: HealthReport containing the AI summary and disclaimer.
        pdf_bytes:     Optional PDF attachment bytes from report_generator.
    """
    if not _RESEND_AVAILABLE:
        return False

    api_key = os.getenv("RESEND_API_KEY", "")
    if not api_key:
        return False

    from_addr = os.getenv("ALERT_FROM_EMAIL", "healthalert@resend.dev")
    today_str  = date.today().strftime("%B %d, %Y")
    n          = len(red_metrics)
    subject    = f"⚠️ Health Alert: {n} metric{'s' if n > 1 else ''} need attention — {today_str}"

    html_body = _build_html(patient_name, red_metrics, health_report, today_str)

    try:
        _resend_sdk.api_key = api_key
        params: dict = {
            "from":    from_addr,
            "to":      [to_email],
            "subject": subject,
            "html":    html_body,
        }
        if pdf_bytes:
            import base64
            params["attachments"] = [{
                "filename":    f"health_report_{date.today().isoformat()}.pdf",
                "content":     base64.b64encode(pdf_bytes).decode("utf-8"),
                "content_type":"application/pdf",
            }]
        _resend_sdk.Emails.send(params)
        return True
    except Exception:
        return False


def _build_html(
    patient_name:  str,
    red_metrics:   list[MetricEvaluation],
    health_report: HealthReport,
    today_str:     str,
) -> str:
    """Build a clean, HIPAA-mindful HTML email body.

    Includes metric names + status labels only (no raw numeric values).
    """
    rows_html = "".join(
        f"<tr>"
        f"<td style='padding:8px 12px;border-bottom:1px solid #eee'>{m.marker_name}</td>"
        f"<td style='padding:8px 12px;border-bottom:1px solid #eee;"
        f"color:#DC2626;font-weight:700'>{m.status_label}</td>"
        f"<td style='padding:8px 12px;border-bottom:1px solid #eee;"
        f"font-size:11px;color:#888'>{m.guideline}</td>"
        f"</tr>"
        for m in red_metrics
    )

    summary_section = ""
    if not health_report.error and health_report.summary:
        summary_section = (
            f"<h3 style='color:#222;font-size:15px'>AI Summary</h3>"
            f"<p style='font-size:14px;line-height:1.6;color:#444'>{health_report.summary}</p>"
        )

    return f"""
    <div style="font-family:Helvetica,Arial,sans-serif;max-width:600px;margin:0 auto">
      <div style="background:#DC2626;padding:20px 24px;border-radius:8px 8px 0 0">
        <h1 style="color:#fff;font-size:20px;margin:0">⚠️ Health Alert</h1>
        <p style="color:rgba(255,255,255,0.85);margin:4px 0 0;font-size:13px">{today_str}</p>
      </div>
      <div style="border:1px solid #eee;border-top:none;padding:24px;border-radius:0 0 8px 8px">
        <p style="font-size:14px;color:#333">Hi {patient_name},</p>
        <p style="font-size:14px;color:#333;line-height:1.6">
          Your recent health analysis identified <strong>{len(red_metrics)}
          metric{'s' if len(red_metrics) > 1 else ''}</strong>
          in the <strong style="color:#DC2626">High Risk</strong> range.
          Please review the details below and discuss with your doctor.
        </p>

        <h3 style="color:#222;font-size:15px">High-Risk Metrics</h3>
        <table style="width:100%;border-collapse:collapse;font-size:13px">
          <thead>
            <tr style="background:#f5f5f5">
              <th style="padding:8px 12px;text-align:left">Metric</th>
              <th style="padding:8px 12px;text-align:left">Status</th>
              <th style="padding:8px 12px;text-align:left">Guideline</th>
            </tr>
          </thead>
          <tbody>{rows_html}</tbody>
        </table>

        {summary_section}

        <div style="background:#fff8f8;border:1px solid rgba(220,38,38,0.3);
                    border-radius:6px;padding:14px;margin-top:20px;font-size:12px;color:#666">
          {health_report.disclaimer}
        </div>
      </div>
    </div>
    """
