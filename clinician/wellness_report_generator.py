"""
Wellness Report Generator — per-metric deep-dive via Nebius LLM.

Single structured LLM call that produces a patient-facing wellness report
for one biomarker: what it is, why this value is concerning/good, the health
impact, and a concrete action plan.

Used exclusively by pages/9_wellness_report.py.
Results are cached in session_state by the UI layer — this module is stateless.
"""

from __future__ import annotations
import json
import os
from dataclasses import dataclass, field

from openai import OpenAI

from clinician.evaluator import MetricEvaluation


@dataclass
class WellnessReport:
    what_is_this:   str
    why_this_level: str
    health_impact:  str
    action_plan:    list[str] = field(default_factory=list)
    error:          str | None = None


_STATUS_CONTEXT = {
    "red":     "HIGH RISK — This result needs prompt medical attention.",
    "yellow":  "BORDERLINE — Lifestyle changes can help bring this into a healthy range.",
    "green":   "OPTIMAL — This result is within the healthy range.",
    "unknown": "RESULT AVAILABLE — Interpreted against standard clinical thresholds.",
}


def _build_prompt(ev: MetricEvaluation, patient_context: str) -> str:
    val_str    = f"{ev.value:g} {ev.unit}" if ev.value is not None else "not recorded"
    status_ctx = _STATUS_CONTEXT.get(ev.status, "")
    patient_block = f"\nPatient context: {patient_context}" if patient_context else ""
    return f"""\
You are a health information assistant writing a plain-language wellness report
for a patient who has just reviewed their lab or wearable health data.

Biomarker:  {ev.marker_name}
Value:      {val_str}
Status:     {ev.status_label} — {status_ctx}
Guideline:  {ev.guideline or 'standard clinical reference range'}{patient_block}

Write a structured JSON report with exactly these four fields:

{{
  "what_is_this":   "2–3 sentences. What is {ev.marker_name}, what does it measure, and why do clinicians track it?",
  "why_this_level": "2–3 sentences. Why does a value of {val_str} put this metric in the '{ev.status_label}' category? Reference the guideline threshold.",
  "health_impact":  "2–3 sentences. What are the potential health consequences of this level if not addressed? Be factual, not alarmist.",
  "action_plan":    ["step 1", "step 2", "step 3", "step 4"]
}}

Action plan rules:
- RED status:    first step must be "Consult your doctor or primary care provider promptly".
                 Remaining steps: specific dietary, lifestyle, or monitoring changes.
- YELLOW status: steps focused on lifestyle modifications — diet, exercise, sleep, stress.
- GREEN status:  steps focused on maintenance — keep doing what works.
- All statuses:  4 concrete, specific steps. No vague advice like "eat healthy".

Return only valid JSON. No markdown fences. No commentary outside the JSON.
"""


def _get_client() -> OpenAI:
    return OpenAI(
        api_key=os.getenv("NEBIUS_API_KEY", ""),
        base_url="https://api.studio.nebius.com/v1/",
    )


def _parse(raw: str, ev: MetricEvaluation) -> WellnessReport:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        inner = [l for l in lines if not l.startswith("```")]
        text  = "\n".join(inner).strip()
    data = json.loads(text)
    return WellnessReport(
        what_is_this=data.get("what_is_this", ""),
        why_this_level=data.get("why_this_level", ""),
        health_impact=data.get("health_impact", ""),
        action_plan=data.get("action_plan", []),
    )


def generate_wellness_report(
    ev: MetricEvaluation,
    patient_context: str = "",
) -> WellnessReport:
    """
    Generate a structured wellness report for a single metric.
    Returns WellnessReport. Never raises — errors are returned in .error field.
    """
    try:
        client = _get_client()
        resp   = client.chat.completions.create(
            model="meta-llama/Meta-Llama-3.1-70B-Instruct",
            messages=[{"role": "user", "content": _build_prompt(ev, patient_context)}],
            temperature=0.3,
            max_tokens=900,
        )
        raw = resp.choices[0].message.content or ""
        return _parse(raw, ev)
    except Exception as exc:
        return WellnessReport(
            what_is_this=(
                f"{ev.marker_name} is a key biomarker tracked in clinical health assessments. "
                "Your result has been flagged for review."
            ),
            why_this_level=(
                f"Your value of "
                + (f"{ev.value:g} {ev.unit}" if ev.value is not None else "the recorded level")
                + f" is classified as {ev.status_label} per {ev.guideline or 'standard guidelines'}."
            ),
            health_impact="Please discuss this result with your healthcare provider for personalised guidance.",
            action_plan=["Consult your doctor to interpret this result in the context of your full health history."],
            error=str(exc),
        )
