"""
Health Report PDF Generator.

Produces a self-contained PDF from the three objects already in session_state:
  PatientSnapshot   → demographics + data sources
  EvaluationResult  → metric table, CVD risk, thyroid pattern
  HealthReport      → AI summary, alerts, recommendations, disclaimer

Uses fpdf2 (pure Python, no system dependencies).
Called from pages/7_analysis.py as:
  pdf_bytes = generate_pdf_bytes(snapshot, eval_result, health_report)
  st.download_button("📄 Download PDF Report", data=pdf_bytes, ...)
"""

from __future__ import annotations
import io
from datetime import date

from fpdf import FPDF, XPos, YPos

# Characters outside Latin-1 that can appear in medical text → ASCII equivalents
_UNICODE_MAP: dict[str, str] = {
    "—": "-",    # em dash
    "–": "-",    # en dash
    "•": "-",    # bullet
    "’": "'",    # right single quote
    "‘": "'",    # left single quote
    "“": '"',    # left double quote
    "”": '"',    # right double quote
    "…": "...",  # ellipsis
    "₂": "2",    # subscript 2 (CO2, HbA2)
    "₃": "3",    # subscript 3
    "₁": "1",    # subscript 1
    "²": "2",    # superscript 2
    "³": "3",    # superscript 3
    "≥": ">=",   # >=
    "≤": "<=",   # <=
    "α": "alpha",
    "β": "beta",
    "μ": "u",    # micro (mu)
    "→": "->",   # arrow
}

_UNICODE_TABLE = str.maketrans(_UNICODE_MAP)


def _safe(text: str) -> str:
    """Replace non-Latin-1 chars so Helvetica (WinAnsi) doesn't raise."""
    text = text.translate(_UNICODE_TABLE)
    return text.encode("latin-1", errors="replace").decode("latin-1")

from clinician.data_collector import PatientSnapshot
from clinician.evaluator import EvaluationResult
from clinician.narrative_generator import HealthReport


# ── Colour palette ─────────────────────────────────────────────────────────────
_RED    = (220, 53, 69)
_AMBER  = (217, 119, 6)
_GREEN  = (40, 167, 69)
_MUTED  = (120, 130, 150)
_DARK   = (30, 30, 40)
_WHITE  = (255, 255, 255)
_LIGHT  = (245, 247, 250)

_STATUS_COLOR = {
    "red":     _RED,
    "yellow":  _AMBER,
    "green":   _GREEN,
    "unknown": _MUTED,
}

_STATUS_LABEL = {
    "red":     "High Risk",
    "yellow":  "Borderline",
    "green":   "Normal",
    "unknown": "No Data",
}


class _HealthPDF(FPDF):
    """Custom FPDF subclass with header and footer."""

    def __init__(self, patient_name: str, report_date: str):
        super().__init__()
        self._patient_name = patient_name
        self._report_date  = report_date

    def header(self):
        self.set_font("Helvetica", "B", 9)
        self.set_text_color(*_MUTED)
        self.cell(0, 8, _safe(f"Personal Health Report  -  {self._patient_name}  -  {self._report_date}"),
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_draw_color(*_MUTED)
        self.set_line_width(0.3)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(3)

    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(*_MUTED)
        self.cell(0, 10, f"Page {self.page_no()} | Not medical advice. For informational purposes only.",
                  align="C")


def generate_pdf_bytes(
    snapshot:     PatientSnapshot,
    eval_result:  EvaluationResult,
    health_report: HealthReport,
) -> bytes:
    """
    Build and return the full health report as raw PDF bytes.
    The caller passes these directly to st.download_button(data=...).
    """
    today_str = date.today().strftime("%B %d, %Y")
    name = snapshot.profile.get("name", "Patient") if snapshot.profile else "Patient"

    pdf = _HealthPDF(patient_name=name, report_date=today_str)
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()
    pdf.set_margins(18, 18, 18)

    # ── Section 1: Title ───────────────────────────────────────────────────────
    _section_title(pdf, "Personal Health Report", large=True)
    pdf.set_font("Helvetica", "", 11)
    pdf.set_text_color(*_MUTED)
    pdf.cell(0, 6, f"Generated: {today_str}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    # ── Section 2: Data sources ────────────────────────────────────────────────
    _section_title(pdf, "Data Considered")
    sources = snapshot.data_sources if snapshot.data_sources else ["Profile"]
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(*_DARK)
    for src in sources:
        pdf.cell(0, 6, _safe(f"  - {src}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    # ── Section 3: Metric table ────────────────────────────────────────────────
    _section_title(pdf, "Metric Summary")
    _metric_table(pdf, eval_result)
    pdf.ln(4)

    # ── Section 4: Risk scores ─────────────────────────────────────────────────
    _section_title(pdf, "Composite Risk Scores")
    _risk_scores(pdf, eval_result)
    pdf.ln(4)

    # ── Section 5: AI Summary ─────────────────────────────────────────────────
    if not health_report.error and health_report.summary:
        _section_title(pdf, "AI Health Summary")
        _wrapped_para(pdf, health_report.summary, font_size=10)
        pdf.ln(3)

    # ── Section 6: Urgent Alerts ──────────────────────────────────────────────
    if health_report.urgent_alerts:
        _section_title(pdf, "! Alerts to Discuss with Your Doctor")
        for alert in health_report.urgent_alerts:
            _alert_row(pdf, alert)
        pdf.ln(3)

    # ── Section 7: Recommendations ────────────────────────────────────────────
    if health_report.recommendations:
        _section_title(pdf, "Recommendations")
        for i, rec in enumerate(health_report.recommendations, 1):
            pdf.set_font("Helvetica", "", 10)
            pdf.set_text_color(*_DARK)
            pdf.multi_cell(0, 6, _safe(f"{i}. {rec}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(3)

    # ── Disclaimer (inline, not just footer) ─────────────────────────────────
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(*_MUTED)
    pdf.multi_cell(0, 5, _safe(health_report.disclaimer), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    buffer = io.BytesIO()
    pdf.output(buffer)
    return buffer.getvalue()


# ── Private rendering helpers ─────────────────────────────────────────────────

def _section_title(pdf: FPDF, title: str, large: bool = False) -> None:
    if large:
        pdf.set_font("Helvetica", "B", 16)
        pdf.set_text_color(*_DARK)
        pdf.cell(0, 10, _safe(title), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    else:
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(*_DARK)
        # Eyebrow rule
        pdf.set_draw_color(*_MUTED)
        pdf.set_line_width(0.2)
        y = pdf.get_y()
        pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
        pdf.ln(2)
        pdf.cell(0, 6, _safe(title.upper()), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)


def _metric_table(pdf: FPDF, eval_result: EvaluationResult) -> None:
    """Render a table: Name | Value | Status | Guideline."""
    col_w = [70, 35, 30, 50]
    headers = ["Metric", "Value", "Status", "Guideline"]

    # Header row
    pdf.set_fill_color(*_LIGHT)
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_text_color(*_DARK)
    for w, h in zip(col_w, headers):
        pdf.cell(w, 7, h, border=1, fill=True)
    pdf.ln()

    # Sort: red → yellow → green → unknown
    sorted_metrics = sorted(
        eval_result.metrics,
        key=lambda m: {"red": 0, "yellow": 1, "green": 2, "unknown": 3}.get(m.status, 4)
    )

    pdf.set_font("Helvetica", "", 8)
    for ev in sorted_metrics:
        color = _STATUS_COLOR.get(ev.status, _MUTED)
        label = _STATUS_LABEL.get(ev.status, "—")
        val_str = f"{ev.value:g} {ev.unit}" if ev.value is not None else "—"
        guideline = ev.guideline[:24] if ev.guideline else "—"

        pdf.set_text_color(*_DARK)
        pdf.cell(col_w[0], 6, _safe(ev.marker_name[:32]), border="LRB")
        pdf.cell(col_w[1], 6, _safe(val_str[:18]), border="LRB")

        # Status cell — coloured text
        pdf.set_text_color(*color)
        pdf.cell(col_w[2], 6, _safe(label), border="LRB")

        pdf.set_text_color(*_DARK)
        pdf.cell(col_w[3], 6, _safe(guideline), border="LRB", new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def _risk_scores(pdf: FPDF, eval_result: EvaluationResult) -> None:
    cvd = eval_result.cvd_risk
    if cvd and cvd.computed:
        color = _STATUS_COLOR.get(
            "green" if (cvd.score_pct or 0) < 10 else ("yellow" if (cvd.score_pct or 0) < 20 else "red"),
            _MUTED,
        )
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(*color)
        band_str = (cvd.band or "").upper()
        pdf.cell(0, 6, _safe(f"10-Year CVD Risk: {cvd.score_pct}%  ({band_str})"),
                 new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", "", 8)
        pdf.set_text_color(*_MUTED)
        pdf.cell(0, 5, _safe(cvd.formula), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(2)

    tr = eval_result.thyroid_risk
    if tr and tr.computed:
        level_color = {"normal": _GREEN, "borderline": _AMBER, "abnormal": _RED}.get(tr.level, _MUTED)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(*level_color)
        pdf.cell(0, 6, _safe(f"Thyroid Pattern: {tr.pattern.replace('_', ' ').title()}"),
                 new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", "", 8)
        pdf.set_text_color(*_DARK)
        pdf.multi_cell(0, 5, _safe(tr.explanation), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(2)


def _wrapped_para(pdf: FPDF, text: str, font_size: int = 10) -> None:
    pdf.set_font("Helvetica", "", font_size)
    pdf.set_text_color(*_DARK)
    pdf.multi_cell(0, 6, _safe(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def _alert_row(pdf: FPDF, text: str) -> None:
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*_RED)
    pdf.multi_cell(0, 5, _safe(f"[!] {text}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)
