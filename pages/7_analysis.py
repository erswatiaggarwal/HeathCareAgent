"""
Clinician Dashboard — Page 7 (Requirement 3 + 4).

Pipeline (cached in session_state after first run):
  1. collect_patient_data()     → PatientSnapshot
  2. evaluate_patient()         → EvaluationResult
  3. generate_narrative()       → HealthReport

Requirement 4 additions (all inline on this page):
  • Metric cards are expandable — click to see explanation + advice
  • RED metrics: symptom Q&A form → Nebius LLM refined assessment + GP CTA
  • YELLOW/GREEN metrics: lifestyle advice or maintenance tips
  • [Download PDF Report] button — fpdf2 report, no latency on demand
  • [Send Alert Email] button — Resend API, guarded by session state

Re-running clears all analysis and Req 4 session cache.

Why all Req 4 features are on this page (not a separate page):
  The user has just read the analysis; providing immediate actions
  (download, email, expand-for-advice) in the same scroll removes friction.
"""

from __future__ import annotations
import html as _html
from datetime import date

import streamlit as st

from auth.session_guard import require_auth
from db.audit_logger import log_action, CLINICIAN_ANALYSIS
from clinician.data_collector import collect_patient_data, PatientSnapshot
from clinician.evaluator import evaluate_patient, EvaluationResult, MetricEvaluation
from clinician.narrative_generator import generate_narrative, HealthReport
from clinician.advisor import get_static_advice, get_refined_assessment, AdvisorResponse
from clinician.report_generator import generate_pdf_bytes
from clinician.provider_navigator import get_provider_info, send_report_to_provider
from notifications.alert_manager import check_and_alert
from db.audit_logger import REPORT_SHARED_WITH_PROVIDER

st.set_page_config(page_title="AI Health Analysis", page_icon="🧠", layout="wide")

session = require_auth()
user_id = session.user_id
st.session_state["_user_id"] = user_id   # accessible inside _metric_expander for audit log

# ── Guard: must have completed wellness intake (Page 6) ───────────────────────
intake = st.session_state.get("wellness_intake")
if intake is None:
    st.warning("Please complete the Wellness Check-In before running the analysis.")
    if st.button("← Wellness Check-In"):
        st.switch_page("pages/6_wellness.py")
    st.stop()

# ── Guard: must have passed verification ──────────────────────────────────────
from verification.readiness_checker import run_full_check
report = st.session_state.get("readiness_report")
if report is None:
    report = run_full_check(user_id)
    st.session_state["readiness_report"] = report

if not report.can_proceed:
    st.warning("Your data is not yet complete for analysis. Please verify your data first.")
    if st.button("← Back to Verification"):
        st.switch_page("pages/5_verification.py")
    st.stop()

# ── Page CSS ──────────────────────────────────────────────────────────────────
st.markdown("""
<style>
:root {
  --green:  #059669; --green-bg:  rgba(5,150,105,0.08);
  --amber:  #D97706; --amber-bg:  rgba(217,119,6,0.08);
  --red:    #DC2626; --red-bg:    rgba(220,38,38,0.08);
  --muted:  #8896B3; --muted-bg:  rgba(107,114,128,0.08);
  --card-border: rgba(128,128,128,0.18);
  --card-bg: rgba(255,255,255,0.04);
}
.eyebrow {
  font-size:10px; font-weight:700; letter-spacing:1.5px;
  text-transform:uppercase; color:var(--muted); margin-bottom:8px;
}
.data-banner {
  background: var(--card-bg);
  border: 1px solid var(--card-border);
  border-radius: 10px;
  padding: 14px 18px;
  margin-bottom: 20px;
  font-size: 13px;
  color: var(--muted);
}
.risk-card {
  background: var(--card-bg);
  border: 1px solid var(--card-border);
  border-radius: 10px;
  padding: 18px 20px;
  margin-bottom: 12px;
}
.narrative-box {
  background: var(--card-bg);
  border: 1px solid var(--card-border);
  border-radius: 10px;
  padding: 20px 22px;
  margin-top: 8px;
}
.disclaimer {
  font-size: 12px; color: var(--muted);
  border: 1px solid rgba(220,38,38,0.25);
  border-radius: 8px; padding: 12px 16px;
  margin-top: 24px;
}
.advice-header {
  font-size: 11px; font-weight: 700; letter-spacing: 1px;
  text-transform: uppercase; color: var(--muted); margin: 12px 0 4px 0;
}
</style>
""", unsafe_allow_html=True)


# ── Run analysis (or use cache) ───────────────────────────────────────────────
def _run_analysis():
    with st.spinner("Collecting your health data…"):
        snapshot = collect_patient_data(user_id, intake)
        st.session_state["patient_snapshot"] = snapshot

    with st.spinner("Evaluating metrics against clinical thresholds…"):
        eval_result = evaluate_patient(snapshot)
        st.session_state["eval_result"] = eval_result

    with st.spinner("Generating AI narrative (Nebius Llama 3.3 70B)…"):
        snapshot_summary = {
            "age":          snapshot.age,
            "gender":       snapshot.gender,
            "bmi":          snapshot.bmi,
            "wellness_text": intake.wellness_text,
            "symptoms":     intake.symptoms,
        }
        health_report = generate_narrative(snapshot_summary, eval_result)
        st.session_state["clinician_report"] = health_report

    log_action(CLINICIAN_ANALYSIS, user_id=user_id)


snapshot:      PatientSnapshot  | None = st.session_state.get("patient_snapshot")
eval_result:   EvaluationResult | None = st.session_state.get("eval_result")
health_report: HealthReport     | None = st.session_state.get("clinician_report")

if snapshot is None or eval_result is None or health_report is None:
    _run_analysis()
    snapshot      = st.session_state["patient_snapshot"]
    eval_result   = st.session_state["eval_result"]
    health_report = st.session_state["clinician_report"]


# ── Header ────────────────────────────────────────────────────────────────────
hdr_col, btn_col = st.columns([5, 1])
with hdr_col:
    st.markdown('<div class="eyebrow">Clinician Analysis · Powered by Nebius AI Studio</div>', unsafe_allow_html=True)
    st.title("🧠 AI Health Analysis")
with btn_col:
    st.write("")
    if st.button("↻ Re-run", use_container_width=True):
        for k in ("patient_snapshot", "eval_result", "clinician_report",
                  "alert_sent_this_session", "refined_assessments", "advisor_cache"):
            st.session_state.pop(k, None)
        st.rerun()

# ── Data Considered banner ─────────────────────────────────────────────────────
sources_str = " · ".join(snapshot.data_sources) if snapshot.data_sources else "Profile"
st.markdown(
    f'<div class="data-banner"><strong>Data considered:</strong> {_html.escape(sources_str)}'
    f'</div>',
    unsafe_allow_html=True,
)

# ── Metric card helpers ────────────────────────────────────────────────────────
_STATUS_STYLES = {
    "green":   {"icon": "🟢", "color": "#059669", "bg": "rgba(5,150,105,0.08)"},
    "yellow":  {"icon": "🟡", "color": "#D97706", "bg": "rgba(217,119,6,0.08)"},
    "red":     {"icon": "🔴", "color": "#DC2626", "bg": "rgba(220,38,38,0.08)"},
    "unknown": {"icon": "⚪", "color": "#8896B3", "bg": "rgba(107,114,128,0.08)"},
}


def _metric_card_body(ev: MetricEvaluation) -> None:
    """Render the metric detail HTML (source, guideline, note). One st.markdown() call."""
    s     = _STATUS_STYLES.get(ev.status, _STATUS_STYLES["unknown"])
    icon  = s["icon"]
    color = s["color"]
    bg    = s["bg"]

    val_str = f"{ev.value:g} {_html.escape(ev.unit)}" if ev.value is not None else "No data"
    name_e  = _html.escape(ev.marker_name)
    label_e = _html.escape(ev.status_label)
    guideline_e = _html.escape(ev.guideline)

    source_line = ""
    if ev.source_doc:
        src = _html.escape(ev.source_doc)
        dt  = _html.escape(ev.report_date) if ev.report_date else ""
        source_line = (
            f'<div style="font-size:11.5px;color:#8896B3;margin-top:3px">📄 {src}'
            + (f' · {dt}' if dt else '') + '</div>'
        )

    raw_line = ""
    if ev.raw_value is not None and ev.raw_unit:
        raw_line = (
            f'<span style="font-size:11px;color:#8896B3;margin-left:8px">'
            f'({ev.raw_value:g} {_html.escape(ev.raw_unit)} original)</span>'
        )

    note_line = ""
    if ev.note:
        note_line = (
            f'<div style="font-size:11px;color:#8896B3;margin-top:4px;font-style:italic">'
            f'{_html.escape(ev.note)}</div>'
        )

    st.markdown(
        f'<div style="background:{bg};border-left:4px solid {color};border-radius:8px;'
        f'padding:12px 16px;margin-bottom:4px">'
        f'<div style="display:flex;justify-content:space-between;align-items:baseline">'
        f'<span style="font-size:13.5px;font-weight:700">{icon} {name_e}</span>'
        f'<span style="font-size:14px;font-weight:800;color:{color}">{val_str}{raw_line}</span>'
        f'</div>'
        f'<div style="font-size:12px;color:{color};font-weight:600;margin-top:2px">'
        f'{label_e} &nbsp;·&nbsp; <span style="font-weight:400;color:#8896B3">{guideline_e}</span>'
        f'</div>'
        f'{source_line}{note_line}'
        f'</div>',
        unsafe_allow_html=True,
    )


def _metric_expander(ev: MetricEvaluation, idx: int, ctx: str = "") -> None:
    """
    Wrap _metric_card_body in an st.expander. Expanded section shows:
      - Why this status (static explanation)
      - RED: symptom checkboxes + LLM refined assessment on submit
      - YELLOW/GREEN: lifestyle or maintenance tips
      - RED only: GP visit CTA
    """
    s = _STATUS_STYLES.get(ev.status, _STATUS_STYLES["unknown"])
    icon = s["icon"]
    val_str = f"{ev.value:g} {ev.unit}" if ev.value is not None else "—"
    expander_label = f"{icon} **{ev.marker_name}** &nbsp; {val_str} &nbsp; [{ev.status_label}]"

    # Memoize static advice per marker_key (avoid repeated dict lookups)
    advisor_cache = st.session_state.setdefault("advisor_cache", {})
    if ev.marker_key not in advisor_cache:
        advisor_cache[ev.marker_key] = get_static_advice(ev)
    advice: AdvisorResponse = advisor_cache[ev.marker_key]

    with st.expander(expander_label):
        _metric_card_body(ev)

        # ── Wellness Report deep-link ─────────────────────────────────────────
        if st.button(
            "📋 View Full Wellness Report",
            key=f"wr_{ctx}_{ev.marker_key}_{idx}",
            use_container_width=True,
        ):
            st.session_state["selected_metric"] = ev
            st.switch_page("pages/9_wellness_report.py")

        st.markdown("---")

        # ── Why this status ──────────────────────────────────────────────────
        st.markdown(
            '<div class="advice-header">Why this status</div>',
            unsafe_allow_html=True,
        )
        st.markdown(advice.explanation)

        if advice.evidence:
            st.caption(f"Evidence: {advice.evidence}")

        # ── RED: symptom Q&A ─────────────────────────────────────────────────
        if ev.status == "red" and advice.follow_up_questions:
            st.markdown(
                '<div class="advice-header">Do you experience any of these symptoms?</div>',
                unsafe_allow_html=True,
            )
            form_key = f"symp_{ctx}_{ev.marker_key}_{idx}"
            refined_key = f"refined_{ev.marker_key}"

            with st.form(form_key):
                checked = []
                for q in advice.follow_up_questions:
                    if st.checkbox(q, key=f"cb_{ctx}_{ev.marker_key}_{idx}_{q[:20]}"):
                        checked.append(q)
                submitted = st.form_submit_button("Get Refined Assessment")

            if submitted and checked:
                with st.spinner("Generating personalised assessment…"):
                    refined = get_refined_assessment(ev, checked)
                refined_store = st.session_state.setdefault("refined_assessments", {})
                refined_store[ev.marker_key] = refined

            # Show stored refined assessment (survives Streamlit re-runs)
            refined_store = st.session_state.get("refined_assessments", {})
            if ev.marker_key in refined_store:
                st.markdown(
                    f'<div style="background:rgba(220,38,38,0.06);border-left:3px solid #DC2626;'
                    f'border-radius:0 6px 6px 0;padding:10px 14px;margin-top:8px;'
                    f'font-size:13px;line-height:1.6">{_html.escape(refined_store[ev.marker_key])}'
                    f'</div>',
                    unsafe_allow_html=True,
                )

            if advice.care_escalation:
                st.info(
                    "⚕️ **Consider scheduling a primary care visit** to discuss "
                    "this finding with your doctor."
                )

            # ── Req 5: Primary Care Provider panel (RED only) ────────────────
            st.markdown("---")
            provider = get_provider_info(
                st.session_state.get("patient_snapshot").profile
                if st.session_state.get("patient_snapshot") else {}
            )
            if provider:
                st.markdown("**🏥 Connect to your doctor**")
                p_cols = st.columns(3)
                if provider["phone"]:
                    p_cols[0].link_button(
                        "📞 Call",
                        url=f"tel:{provider['phone']}",
                        use_container_width=True,
                    )
                if provider["scheduling_url"]:
                    p_cols[1].link_button(
                        "📅 Schedule",
                        url=provider["scheduling_url"],
                        use_container_width=True,
                    )
                if provider["email"]:
                    share_key = f"report_shared_{ev.marker_key}"
                    if st.session_state.get(share_key):
                        p_cols[2].success("Report sent ✓")
                    else:
                        if p_cols[2].button(
                            "📤 Share Report",
                            key=f"share_{ctx}_{ev.marker_key}_{idx}",
                            use_container_width=True,
                        ):
                            _snap = st.session_state.get("patient_snapshot")
                            _er   = st.session_state.get("eval_result")
                            _cr   = st.session_state.get("clinician_report")
                            if _snap and _er and _cr:
                                with st.spinner("Sending report to provider…"):
                                    _pdf = generate_pdf_bytes(_snap, _er, _cr)
                                    _ok  = send_report_to_provider(
                                        provider_email=provider["email"],
                                        patient_name=_snap.profile.get("name", ""),
                                        provider_name=provider["name"],
                                        eval_result=_er,
                                        health_report=_cr,
                                        pdf_bytes=_pdf,
                                        cc_email=_snap.profile.get("notification_email"),
                                    )
                                if _ok:
                                    st.session_state[share_key] = True
                                    log_action(
                                        REPORT_SHARED_WITH_PROVIDER,
                                        user_id=st.session_state.get("_user_id"),
                                        resource=f"provider:{provider['email']}",
                                    )
                                    st.success("Report sent to your provider.")
                                else:
                                    st.error(
                                        "Send failed. Check RESEND_API_KEY "
                                        "and provider email in Profile."
                                    )
            else:
                st.caption(
                    "Add your primary care provider's details in **Profile** "
                    "to enable one-tap calling, scheduling, and report sharing."
                )

        # ── YELLOW/GREEN: lifestyle / maintenance tips ────────────────────────
        elif advice.lifestyle_advice:
            label = "Lifestyle actions" if ev.status == "yellow" else "Maintenance tips"
            st.markdown(
                f'<div class="advice-header">{label}</div>',
                unsafe_allow_html=True,
            )
            for tip in advice.lifestyle_advice:
                st.markdown(f"• {tip}")

        # ── Req 6: Ask chatbot button (all statuses) ─────────────────────────
        st.markdown("")
        if st.button(
            f"💬 Ask chatbot about {ev.marker_name}",
            key=f"chat_{ctx}_{ev.marker_key}_{idx}",
            use_container_width=False,
        ):
            val_str = f"{ev.value:g} {ev.unit}" if ev.value is not None else ""
            st.session_state["pending_chat_question"] = (
                f"Why is my {ev.marker_name} marked {ev.status_label}"
                + (f" ({val_str})" if val_str else "")
                + "? What should I know and what can I do about it?"
            )
            st.switch_page("pages/8_chat.py")


def _render_metrics_for_domain(domain: str) -> bool:
    """Render expandable metric cards for a given domain. Returns True if any rendered."""
    domain_metrics = [m for m in eval_result.metrics if m.domain == domain]
    if not domain_metrics:
        st.markdown(
            '<div style="color:#8896B3;font-size:13px;padding:8px 0">'
            'No data available for this category. Upload relevant lab reports or wearable data.</div>',
            unsafe_allow_html=True,
        )
        return False
    sorted_metrics = sorted(
        domain_metrics,
        key=lambda m: {"red": 0, "yellow": 1, "green": 2, "unknown": 3}[m.status],
    )
    for idx, ev in enumerate(sorted_metrics):
        _metric_expander(ev, idx, ctx=domain)
    return True


# ── Tabs ─────────────────────────────────────────────────────────────────────
tab_cardio, tab_thyroid, tab_vitamins, tab_all = st.tabs(
    ["❤️ Cardiovascular", "🦋 Thyroid", "💊 Vitamins & Metabolic", "🔍 All Metrics"]
)

with tab_cardio:
    st.subheader("Cardiovascular Health")
    _render_metrics_for_domain("cardiovascular")
    _render_metrics_for_domain("wearable")

    cvd = eval_result.cvd_risk
    if cvd is not None:
        st.markdown("---")
        st.subheader("10-Year CVD Risk (Framingham)")
        if cvd.computed:
            band_colors = {"low": "#059669", "moderate": "#D97706", "high": "#DC2626"}
            band_bg     = {"low": "rgba(5,150,105,0.1)", "moderate": "rgba(217,119,6,0.1)", "high": "rgba(220,38,38,0.1)"}
            bc = band_colors.get(cvd.band or "", "#8896B3")
            bb = band_bg.get(cvd.band or "", "rgba(107,114,128,0.1)")
            st.markdown(
                f'<div style="background:{bb};border:1px solid {bc};border-radius:10px;padding:18px 20px">'
                f'<div style="font-size:36px;font-weight:900;color:{bc}">{cvd.score_pct}%</div>'
                f'<div style="font-size:14px;color:{bc};font-weight:700;margin-top:2px">'
                f'{(cvd.band or "").upper()} RISK</div>'
                f'<div style="font-size:12px;color:#8896B3;margin-top:6px">'
                f'{_html.escape(cvd.formula)} · Low <10% · Moderate 10–20% · High ≥20%</div>'
                f'</div>',
                unsafe_allow_html=True,
            )
            inputs_readable = [f"{k.replace('_', ' ').title()}: {v}" for k, v in cvd.inputs.items()]
            if inputs_readable:
                st.caption("Inputs: " + " · ".join(inputs_readable))
        else:
            missing_str = ", ".join(cvd.missing_inputs) if cvd.missing_inputs else "unknown inputs"
            st.info(f"CVD risk score not computed — missing: {missing_str}.")

with tab_thyroid:
    st.subheader("Thyroid Health")
    _render_metrics_for_domain("thyroid")

    tr = eval_result.thyroid_risk
    if tr is not None:
        st.markdown("---")
        st.subheader("Thyroid Pattern Assessment")
        _pattern_labels = {
            "euthyroid":        ("Normal thyroid function",      "#059669", "rgba(5,150,105,0.1)"),
            "subclinical_hypo": ("Subclinical Hypothyroidism",   "#D97706", "rgba(217,119,6,0.1)"),
            "overt_hypo":       ("Overt Hypothyroidism",         "#DC2626", "rgba(220,38,38,0.1)"),
            "subclinical_hyper":("Subclinical Hyperthyroidism",  "#D97706", "rgba(217,119,6,0.1)"),
            "overt_hyper":      ("Overt Hyperthyroidism",        "#DC2626", "rgba(220,38,38,0.1)"),
            "unknown":          ("Pattern unclear",              "#8896B3", "rgba(107,114,128,0.1)"),
        }
        label, tc, tb = _pattern_labels.get(tr.pattern, _pattern_labels["unknown"])
        st.markdown(
            f'<div style="background:{tb};border:1px solid {tc};border-radius:10px;padding:16px 18px">'
            f'<div style="font-size:15px;font-weight:700;color:{tc}">{_html.escape(label)}</div>'
            f'<div style="font-size:12.5px;color:#8896B3;margin-top:8px;line-height:1.6">'
            f'{_html.escape(tr.explanation)}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )

with tab_vitamins:
    st.subheader("Vitamins & Metabolic")
    _render_metrics_for_domain("vitamins")
    _render_metrics_for_domain("metabolic")

with tab_all:
    st.subheader("All Evaluated Metrics")
    if not eval_result.metrics:
        st.info("No metrics could be evaluated. Please upload lab reports or wearable data.")
    else:
        _domain_labels = {
            "cardiovascular": "❤️ Cardiovascular",
            "thyroid":        "🦋 Thyroid",
            "vitamins":       "💊 Vitamins",
            "metabolic":      "⚖️ Metabolic",
            "wearable":       "⌚ Wearable",
        }
        global_idx = 0
        for domain in ["cardiovascular", "thyroid", "vitamins", "metabolic", "wearable"]:
            domain_metrics = [m for m in eval_result.metrics if m.domain == domain]
            if domain_metrics:
                st.markdown(
                    f'<div style="font-size:11px;font-weight:700;letter-spacing:1.2px;'
                    f'text-transform:uppercase;color:#8896B3;margin:16px 0 8px 0">'
                    f'{_domain_labels.get(domain, domain)}</div>',
                    unsafe_allow_html=True,
                )
                for ev in sorted(domain_metrics, key=lambda m: {"red": 0, "yellow": 1, "green": 2, "unknown": 3}[m.status]):
                    _metric_expander(ev, global_idx, ctx="all")
                    global_idx += 1

# ── AI Narrative ──────────────────────────────────────────────────────────────
st.markdown("---")
st.subheader("🤖 AI Health Summary")

if health_report.error:
    st.warning(
        f"AI narrative unavailable ({health_report.error}). "
        "The metric cards above still reflect your data accurately."
    )
else:
    st.markdown(
        f'<div class="narrative-box">'
        f'<div style="font-size:14px;line-height:1.7;color:inherit">'
        f'{_html.escape(health_report.summary)}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    if health_report.urgent_alerts:
        st.markdown(
            '<div style="font-size:11px;font-weight:700;letter-spacing:1.2px;'
            'text-transform:uppercase;color:#DC2626;margin:16px 0 6px 0">'
            '⚠️ Alerts to Discuss with Your Doctor</div>',
            unsafe_allow_html=True,
        )
        for alert in health_report.urgent_alerts:
            st.markdown(
                f'<div style="border-left:3px solid #DC2626;padding:6px 12px;'
                f'margin-bottom:6px;font-size:13px;background:rgba(220,38,38,0.06);'
                f'border-radius:0 6px 6px 0">{_html.escape(alert)}</div>',
                unsafe_allow_html=True,
            )

    if health_report.recommendations:
        st.markdown(
            '<div style="font-size:11px;font-weight:700;letter-spacing:1.2px;'
            'text-transform:uppercase;color:#8896B3;margin:16px 0 6px 0">Recommendations</div>',
            unsafe_allow_html=True,
        )
        for rec in health_report.recommendations:
            st.markdown(
                f'<div style="padding:6px 0;font-size:13px;'
                f'border-bottom:1px solid rgba(128,128,128,0.15)">→ {_html.escape(rec)}</div>',
                unsafe_allow_html=True,
            )

# ── Disclaimer ────────────────────────────────────────────────────────────────
st.markdown(
    f'<div class="disclaimer">{_html.escape(health_report.disclaimer)}</div>',
    unsafe_allow_html=True,
)

# ── Report & Alerts (Req 4 bottom bar) ────────────────────────────────────────
st.markdown("---")
st.subheader("📋 Report & Alerts")

col_dl, col_email = st.columns(2)

with col_dl:
    with st.spinner("Preparing PDF…"):
        pdf_bytes = generate_pdf_bytes(snapshot, eval_result, health_report)
    today_iso = date.today().isoformat()
    st.download_button(
        label            = "📄 Download PDF Report",
        data             = pdf_bytes,
        file_name        = f"health_report_{today_iso}.pdf",
        mime             = "application/pdf",
        use_container_width = True,
    )

with col_email:
    result = check_and_alert(
        user_id       = user_id,
        snapshot      = snapshot,
        eval_result   = eval_result,
        health_report = health_report,
        pdf_bytes     = pdf_bytes,
    )

    if result.error == "no_red_metrics":
        st.info("✅ No high-risk metrics — no alert needed.")
    elif result.error == "no_notification_email":
        st.warning(
            "⚠️ Add a notification email in your **Profile** to receive health alerts."
        )
    elif result.error == "no_api_key":
        st.warning("Email alerts are not configured (RESEND_API_KEY missing).")
    elif result.error == "already_sent_this_session":
        st.success(f"✉️ Alert already sent to {result.recipient} this session.")
    elif result.error == "send_failed":
        st.error("Failed to send alert email. Please try again later.")
    elif result.sent:
        st.success(
            f"✉️ Health alert sent to **{result.recipient}** "
            f"({result.red_count} high-risk metric{'s' if result.red_count > 1 else ''})."
        )

# ── Navigation ────────────────────────────────────────────────────────────────
st.markdown("---")
if st.button("← Update Wellness Intake"):
    st.switch_page("pages/6_wellness.py")

# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown(f"**{session.full_name}**")
    red_count    = sum(1 for m in eval_result.metrics if m.status == "red")
    yellow_count = sum(1 for m in eval_result.metrics if m.status == "yellow")
    green_count  = sum(1 for m in eval_result.metrics if m.status == "green")

    if red_count:
        st.error(f"🔴 {red_count} high-risk metric{'s' if red_count > 1 else ''}")
    if yellow_count:
        st.warning(f"🟡 {yellow_count} borderline metric{'s' if yellow_count > 1 else ''}")
    if green_count:
        st.success(f"🟢 {green_count} normal metric{'s' if green_count > 1 else ''}")

    st.divider()
    if st.button("Sign Out", use_container_width=True):
        from auth.auth_manager import sign_out
        sign_out()
        st.switch_page("pages/1_login.py")
