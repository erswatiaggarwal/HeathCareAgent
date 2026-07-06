"""
Narrative generator — the SINGLE LLM call in the Clinician Agent pipeline.

All deterministic classification (threshold comparisons, Framingham score,
thyroid pattern) is done by evaluator.py BEFORE this module is called.
This module receives structured results and asks the LLM to:
  1. Write a plain-language summary of the key findings
  2. Call out urgent alerts (red-status items)
  3. Give concrete discussion points for the patient's next doctor visit

Why one LLM call at the end (not a ReAct loop):
  - Predictable cost: one call regardless of how many metrics were evaluated.
  - Auditable output: the UI shows the deterministic cards first; the narrative
    is supplementary context, not the source of clinical flags.
  - Reliable: a single structured prompt is easier to test and less likely to
    produce hallucinated numbers than a tool-calling loop.
"""

from __future__ import annotations
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone

from openai import OpenAI

from clinician.evaluator import EvaluationResult


@dataclass
class HealthReport:
    summary:       str
    urgent_alerts: list[str]
    recommendations: list[str]
    generated_at:  str
    disclaimer:    str
    error:         str | None = None   # non-None if the LLM call failed


_DISCLAIMER = (
    "⚠️ This report is for informational purposes only and does not constitute "
    "medical advice, diagnosis, or treatment. Always consult a qualified healthcare "
    "professional before making any health decisions."
)

_SYSTEM_PROMPT = """\
You are a helpful, cautious health information assistant writing a plain-language
summary for a patient who has just reviewed their lab and wearable health data.

Rules:
1. Use simple language — avoid medical jargon where possible.
2. Be specific: reference actual values and thresholds (e.g. "LDL 162 mg/dL, threshold <130").
3. Lead with the most urgent findings (status=red), then borderline, then reassuring.
4. Do NOT diagnose. Say "consistent with" or "warrants discussion with your doctor."
5. Do NOT recommend specific medications or doses.
6. Close every recommendation with a call to consult a healthcare professional.
7. Keep the summary under 200 words; each recommendation under 30 words.
"""


def generate_narrative(
    snapshot_summary: dict,
    eval_result: EvaluationResult,
) -> HealthReport:
    """
    Build a structured LLM prompt from eval_result and call Nebius once.

    Args:
        snapshot_summary: Lightweight dict with demographics + wellness text.
        eval_result:      Output of evaluator.evaluate_patient().

    Returns:
        HealthReport with LLM-generated text, or a fallback if the LLM fails.
    """
    prompt = _build_prompt(snapshot_summary, eval_result)

    try:
        client = _get_client()
        response = client.chat.completions.create(
            model=os.getenv("NEBIUS_MODEL", "meta-llama/Llama-3.3-70B-Instruct"),
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user",   "content": prompt},
            ],
            max_tokens=1000,
            temperature=0.15,   # low temp for consistent, factual health text
        )
        raw = response.choices[0].message.content.strip()
        return _parse_response(raw)

    except Exception as exc:
        # LLM failure is non-fatal — the deterministic metric cards are still shown.
        return HealthReport(
            summary       = "AI narrative could not be generated at this time.",
            urgent_alerts = _fallback_alerts(eval_result),
            recommendations = ["Please consult your healthcare provider to review these results."],
            generated_at  = datetime.now(timezone.utc).isoformat(),
            disclaimer    = _DISCLAIMER,
            error         = str(exc),
        )


# ── Private helpers ────────────────────────────────────────────────────────────

def _get_client() -> OpenAI:
    return OpenAI(
        api_key  = os.getenv("NEBIUS_API_KEY"),
        base_url = os.getenv("NEBIUS_BASE_URL", "https://api.studio.nebius.ai/v1/"),
    )


def _build_prompt(snapshot_summary: dict, eval_result: EvaluationResult) -> str:
    """Assemble the structured user prompt."""

    # Metric summary — group by status
    red_items    = [m for m in eval_result.metrics if m.status == "red"]
    yellow_items = [m for m in eval_result.metrics if m.status == "yellow"]
    green_items  = [m for m in eval_result.metrics if m.status == "green"]

    def _metric_line(m) -> str:
        line = f"  • {m.marker_name}: {m.value} {m.unit} [{m.status_label}] (guideline: {m.guideline})"
        if m.source_doc:
            line += f" — source: {m.source_doc}"
        return line

    red_block    = "\n".join(_metric_line(m) for m in red_items)    or "  None"
    yellow_block = "\n".join(_metric_line(m) for m in yellow_items) or "  None"
    green_block  = "\n".join(_metric_line(m) for m in green_items)  or "  None"

    # CVD risk
    cvd_block = "Not computed (missing required inputs)."
    if eval_result.cvd_risk and eval_result.cvd_risk.computed:
        cvd = eval_result.cvd_risk
        cvd_block = (
            f"10-year CVD risk: {cvd.score_pct}% ({cvd.band.upper()}) "
            f"— {cvd.formula}"
        )

    # Thyroid pattern
    thyroid_block = "Not computed (TSH not available in documents)."
    if eval_result.thyroid_risk and eval_result.thyroid_risk.computed:
        tr = eval_result.thyroid_risk
        thyroid_block = f"Pattern: {tr.pattern} ({tr.level}) — {tr.explanation}"

    # Patient demographics + wellness
    demo = (
        f"Age: {snapshot_summary.get('age', 'unknown')}, "
        f"Gender: {snapshot_summary.get('gender', 'unknown')}, "
        f"BMI: {snapshot_summary.get('bmi', 'unknown')}"
    )
    symptoms  = snapshot_summary.get("symptoms", [])
    well_text = snapshot_summary.get("wellness_text", "")

    return f"""\
Patient summary
---------------
Demographics:  {demo}
Symptoms reported: {', '.join(symptoms) if symptoms else 'None'}
Wellbeing note: "{well_text or 'None provided'}"

Evaluated health metrics
------------------------
HIGH RISK (red):
{red_block}

BORDERLINE (yellow):
{yellow_block}

NORMAL (green):
{green_block}

Cardiovascular risk score
--------------------------
{cvd_block}

Thyroid assessment
------------------
{thyroid_block}

Instructions
------------
Write your response in this EXACT JSON structure (no markdown fences, no extra text):
{{
  "summary": "<2–3 sentence plain-language overview of the most important findings>",
  "urgent_alerts": ["<alert 1>", "<alert 2>"],
  "recommendations": ["<recommendation 1>", "<recommendation 2>", "<recommendation 3>"]
}}

Focus on red-status items first. Reference specific values. End every recommendation
with a note to discuss with a healthcare professional.
"""


def _parse_response(raw: str) -> HealthReport:
    """
    Parse LLM JSON response into a HealthReport.
    Falls back to treating the raw text as the summary if JSON parsing fails.
    """
    try:
        # Strip any accidental markdown fences
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            lines   = cleaned.split("\n")
            cleaned = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])

        data = json.loads(cleaned)
        return HealthReport(
            summary          = data.get("summary", ""),
            urgent_alerts    = data.get("urgent_alerts", []),
            recommendations  = data.get("recommendations", []),
            generated_at     = datetime.now(timezone.utc).isoformat(),
            disclaimer       = _DISCLAIMER,
        )
    except (json.JSONDecodeError, KeyError):
        # Non-JSON fallback — treat entire response as summary
        return HealthReport(
            summary          = raw[:500],
            urgent_alerts    = [],
            recommendations  = ["Please consult your healthcare provider to review these results."],
            generated_at     = datetime.now(timezone.utc).isoformat(),
            disclaimer       = _DISCLAIMER,
        )


def _fallback_alerts(eval_result: EvaluationResult) -> list[str]:
    """Generate simple alert strings from red-status metrics without the LLM."""
    return [
        f"{m.marker_name}: {m.value} {m.unit} — {m.status_label} ({m.guideline})"
        for m in eval_result.metrics
        if m.status == "red"
    ]
