"""
Wellness Report Generator — per-metric deep-dive via Nebius LLM.

Single structured LLM call that produces a patient-facing wellness report
for one biomarker: what it is, why this value is concerning/good, the health
impact, and a concrete action plan.

Exercise suggestions come from a static clinical registry (no LLM, instant),
keyed by marker_key × status, following Kaiser Permanente–style FITT prescriptions
(Frequency, Intensity, Time, Type).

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
class ExerciseRx:
    """One exercise prescription card."""
    icon:        str
    title:       str
    activity:    str
    frequency:   str
    duration:    str
    intensity:   str
    tip:         str = ""


@dataclass
class WellnessReport:
    what_is_this:        str
    why_this_level:      str
    health_impact:       str
    action_plan:         list[str]       = field(default_factory=list)
    exercise_suggestions: list[ExerciseRx] = field(default_factory=list)
    error:               str | None      = None


# ── Exercise registry ──────────────────────────────────────────────────────────
# Keyed by marker_key → status → list[ExerciseRx]
# Status keys: "red", "yellow", "green"   (missing key → empty list)
# Based on AHA, ACC, ADA, Kaiser Permanente Healthy Living, and ACSM guidelines.

_EXERCISE_REGISTRY: dict[str, dict[str, list[ExerciseRx]]] = {

    "ldl": {
        "red": [
            ExerciseRx("🚶", "Aerobic Exercise",
                       "Brisk walking, cycling, or swimming",
                       "5 days per week", "30 minutes",
                       "Moderate — you can talk but not sing",
                       "Even 10-min walks count; build up gradually over 2–4 weeks"),
            ExerciseRx("🏋", "Strength Training",
                       "Light free weights or resistance bands",
                       "2 days per week", "20–30 minutes",
                       "Light to moderate — 12–15 reps per set",
                       "Rest 48 hours between strength sessions"),
        ],
        "yellow": [
            ExerciseRx("🚴", "Aerobic Exercise",
                       "Brisk walking, cycling, swimming, or dance",
                       "4–5 days per week", "30 minutes",
                       "Moderate — conversational pace",
                       "Aim for 150 min/week total (AHA recommendation)"),
            ExerciseRx("🧘", "Flexibility & Stress Reduction",
                       "Yoga or tai chi",
                       "2–3 days per week", "20 minutes",
                       "Gentle — focus on breath and range of motion",
                       "Reduces cortisol, which indirectly supports healthy cholesterol"),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Aerobic Fitness",
                       "Any aerobic activity you enjoy",
                       "At least 5 days per week", "30+ minutes",
                       "Moderate to vigorous",
                       "Consistency is more important than intensity"),
        ],
    },

    "hdl": {
        "red": [
            ExerciseRx("🏃", "Vigorous Aerobic Exercise",
                       "Running, fast cycling, aerobics class, or HIIT",
                       "4–5 days per week", "30–40 minutes",
                       "Vigorous — you can speak only short phrases",
                       "Vigorous aerobic exercise is the most effective way to raise HDL"),
            ExerciseRx("🏊", "Endurance Training",
                       "Swimming or rowing",
                       "2–3 days per week", "30 minutes",
                       "Moderate to vigorous",
                       "HDL increases are seen after 8–12 weeks of consistent training"),
        ],
        "yellow": [
            ExerciseRx("🚶", "Regular Aerobic Exercise",
                       "Brisk walking, cycling, or light jogging",
                       "4–5 days per week", "30 minutes",
                       "Moderate to vigorous",
                       "Every 10 mg/dL increase in HDL reduces cardiovascular risk by ~5–10%"),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Current Activity",
                       "Continue your preferred aerobic activities",
                       "5+ days per week", "30+ minutes",
                       "Moderate to vigorous",
                       "Your HDL is protective — sustained exercise keeps it that way"),
        ],
    },

    "total_cholesterol": {
        "red": [
            ExerciseRx("🚶", "Aerobic Exercise",
                       "Brisk walking, cycling, or swimming",
                       "5 days per week", "30 minutes",
                       "Moderate",
                       "Combine with dietary changes for the greatest LDL reduction"),
            ExerciseRx("🏋", "Strength Training",
                       "Bodyweight exercises, bands, or machines",
                       "2 days per week", "20–30 minutes",
                       "Light to moderate",
                       "Reduces LDL and improves insulin sensitivity"),
        ],
        "yellow": [
            ExerciseRx("🚴", "Regular Aerobic Exercise",
                       "Any sustained cardio activity",
                       "4–5 days per week", "30 minutes",
                       "Moderate", ""),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Fitness",
                       "Continue regular aerobic activity",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous", ""),
        ],
    },

    "triglycerides": {
        "red": [
            ExerciseRx("🚶", "Aerobic Exercise",
                       "Brisk walking, jogging, cycling, or swimming",
                       "5 days per week", "30–60 minutes",
                       "Moderate to vigorous",
                       "Aerobic exercise is the most effective lifestyle intervention for high triglycerides"),
            ExerciseRx("🧘", "Post-Meal Walks",
                       "Short walk after each main meal",
                       "3 times daily (after meals)", "10–15 minutes",
                       "Easy — comfortable strolling pace",
                       "Clears triglycerides from the bloodstream immediately after eating"),
        ],
        "yellow": [
            ExerciseRx("🚴", "Regular Aerobic Exercise",
                       "Cycling, swimming, or brisk walking",
                       "4–5 days per week", "30 minutes",
                       "Moderate", "Pair with reduced alcohol and refined carbohydrate intake"),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Regular Exercise",
                       "Any aerobic activity",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous", ""),
        ],
    },

    "systolic_bp": {
        "red": [
            ExerciseRx("🚶", "Moderate Aerobic Exercise",
                       "Brisk walking, easy cycling, or water aerobics",
                       "5–7 days per week", "30 minutes",
                       "Moderate — avoid maximal effort until BP is controlled",
                       "Regular aerobic exercise can lower systolic BP by 5–10 mmHg"),
            ExerciseRx("🧘", "Mind-Body Exercise",
                       "Yoga, tai chi, or guided stretching",
                       "3–4 days per week", "20–30 minutes",
                       "Gentle — focus on breath and relaxation",
                       "Reduces sympathetic nervous system activation that drives BP up"),
        ],
        "yellow": [
            ExerciseRx("🚴", "Aerobic Conditioning",
                       "Cycling, swimming, or brisk walking",
                       "4–5 days per week", "30 minutes",
                       "Moderate",
                       "Avoid heavy lifting and breath-holding (Valsalva) which spike BP"),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Cardio Fitness",
                       "Continue aerobic activity",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous", ""),
        ],
    },

    "diastolic_bp": {
        "red": [
            ExerciseRx("🚶", "Low-Impact Aerobic Exercise",
                       "Walking, swimming, or stationary bike",
                       "5–7 days per week", "30 minutes",
                       "Moderate — RPE 5–6 out of 10",
                       "Consistency over 3 months produces meaningful BP reduction"),
            ExerciseRx("🧘", "Relaxation Exercise",
                       "Yoga, deep breathing, or progressive muscle relaxation",
                       "Daily", "15–20 minutes",
                       "Very gentle",
                       "Targets the vascular tension component of diastolic pressure"),
        ],
        "yellow": [
            ExerciseRx("🚴", "Regular Aerobic Exercise",
                       "Any sustained cardio",
                       "4–5 days per week", "30 minutes",
                       "Moderate", ""),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Current Activity",
                       "Continue aerobic exercise",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous", ""),
        ],
    },

    "tsh": {
        "red": [
            ExerciseRx("🧘", "Gentle Movement",
                       "Gentle yoga, tai chi, or easy walking",
                       "4–5 days per week", "20–30 minutes",
                       "Very light to light — listen to your body",
                       "Thyroid dysfunction can affect energy and heart rate; consult your doctor before increasing intensity"),
        ],
        "yellow": [
            ExerciseRx("🚶", "Moderate Exercise",
                       "Walking, light cycling, or gentle swimming",
                       "4–5 days per week", "25–30 minutes",
                       "Moderate as tolerated",
                       "As thyroid levels normalise, exercise capacity typically improves"),
        ],
        "green": [
            ExerciseRx("🏃", "Regular Exercise",
                       "Any activity you enjoy",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous", ""),
        ],
    },

    "free_t4": {
        "red": [
            ExerciseRx("🧘", "Light Activity Only",
                       "Gentle walking or light yoga",
                       "4–5 days per week", "20 minutes",
                       "Light — avoid overexertion",
                       "Discuss exercise intensity with your doctor while thyroid levels are optimised"),
        ],
        "yellow": [
            ExerciseRx("🚶", "Moderate Walking",
                       "Brisk walking or light cycling",
                       "4–5 days per week", "25–30 minutes",
                       "Moderate as tolerated", ""),
        ],
        "green": [
            ExerciseRx("🏃", "Regular Exercise",
                       "Any activity you enjoy",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous", ""),
        ],
    },

    "free_t3": {
        "red": [
            ExerciseRx("🧘", "Restorative Exercise",
                       "Yoga, gentle stretching, or slow walking",
                       "4–5 days per week", "20 minutes",
                       "Very light",
                       "T3 affects metabolism and heart rate; get clearance before vigorous exercise"),
        ],
        "yellow": [
            ExerciseRx("🚶", "Gentle Aerobic Activity",
                       "Walking or easy cycling",
                       "4–5 days per week", "25–30 minutes",
                       "Light to moderate", ""),
        ],
        "green": [
            ExerciseRx("🏃", "Regular Exercise",
                       "Any activity you enjoy",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous", ""),
        ],
    },

    "vitamin_d3": {
        "red": [
            ExerciseRx("☀️", "Outdoor Walking",
                       "Walking outdoors in sunlight",
                       "3–4 days per week", "20–30 minutes",
                       "Easy to moderate — expose arms and legs to sunlight",
                       "Mid-day sun (10 am–2 pm) produces the most vitamin D; supplement also needed at this level"),
            ExerciseRx("🧘", "Balance & Strength Training",
                       "Standing balance exercises, light weights",
                       "2–3 days per week", "20 minutes",
                       "Light to moderate",
                       "Low vitamin D weakens muscles and increases fall risk; resistance exercise helps"),
        ],
        "yellow": [
            ExerciseRx("☀️", "Outdoor Activity",
                       "Any outdoor exercise — walking, gardening, cycling",
                       "Daily", "15–20 minutes",
                       "Any intensity",
                       "Regular sun exposure supports vitamin D synthesis"),
        ],
        "green": [
            ExerciseRx("🌤️", "Maintain Outdoor Activity",
                       "Continue regular outdoor exercise",
                       "4–5 days per week", "20–30 minutes",
                       "Any intensity", ""),
        ],
    },

    "vitamin_b12": {
        "red": [
            ExerciseRx("🚶", "Gentle Regular Exercise",
                       "Walking or light cycling",
                       "4–5 days per week", "20–30 minutes",
                       "Light to moderate",
                       "B12 deficiency can cause fatigue and neuropathy; start gently and increase as levels improve"),
        ],
        "yellow": [
            ExerciseRx("🚶", "Regular Aerobic Exercise",
                       "Walking, cycling, or swimming",
                       "4–5 days per week", "30 minutes",
                       "Moderate", ""),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Current Activity",
                       "Any aerobic activity you enjoy",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous", ""),
        ],
    },

    "blood_glucose": {
        "red": [
            ExerciseRx("🚶", "Post-Meal Walking",
                       "Walk immediately after each main meal",
                       "3 times daily (after meals)", "15–30 minutes",
                       "Easy to moderate — comfortable pace",
                       "Walking after eating is the single most effective exercise for lowering blood glucose"),
            ExerciseRx("🏋", "Resistance Training",
                       "Bodyweight squats, lunges, resistance bands",
                       "2–3 days per week", "20–30 minutes",
                       "Moderate — 10–15 reps per set",
                       "Muscle tissue acts as a glucose buffer; more muscle = better blood sugar control"),
        ],
        "yellow": [
            ExerciseRx("🚶", "Regular Aerobic Exercise",
                       "Brisk walking, cycling, or swimming",
                       "5 days per week", "30 minutes",
                       "Moderate",
                       "ADA recommends 150 min/week aerobic + 2–3 strength sessions for prediabetes"),
            ExerciseRx("🧘", "Stress-Reduction Exercise",
                       "Yoga or mindful walking",
                       "2–3 days per week", "20 minutes",
                       "Gentle",
                       "Cortisol raises blood glucose; stress reduction supports glucose control"),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Active Lifestyle",
                       "Regular aerobic and strength activities",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous", ""),
        ],
    },

    "bmi": {
        "red": [
            ExerciseRx("🚶", "Low-Impact Aerobic Exercise",
                       "Walking, water aerobics, or stationary cycling",
                       "5 days per week", "30–60 minutes",
                       "Moderate — protect joints with low-impact choices",
                       "Start with 30 min and build by 5 min per week; morning walks before breakfast burn more fat"),
            ExerciseRx("🏋", "Strength Training",
                       "Resistance machines, bands, or bodyweight exercises",
                       "2–3 days per week", "20–30 minutes",
                       "Light to moderate",
                       "Muscle mass raises your resting metabolic rate, sustaining fat loss long-term"),
        ],
        "yellow": [
            ExerciseRx("🚴", "Regular Mixed Exercise",
                       "Aerobic activity + strength training",
                       "5 days aerobic + 2 days strength", "30–45 minutes aerobic",
                       "Moderate to vigorous",
                       "ACSM recommends 200–300 min/week aerobic for meaningful weight loss"),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Activity Level",
                       "Continue your current exercise mix",
                       "5 days per week", "30+ minutes",
                       "Moderate to vigorous", ""),
        ],
    },

    "resting_heart_rate": {
        "red": [
            ExerciseRx("🚶", "Aerobic Conditioning",
                       "Walking, easy cycling, or elliptical",
                       "5 days per week", "30 minutes",
                       "Moderate — sustained aerobic training lowers resting heart rate",
                       "Each week of consistent aerobic training lowers RHR by ~1 bpm"),
            ExerciseRx("🧘", "Stress & Recovery Exercise",
                       "Yoga, deep breathing, or meditation walks",
                       "Daily", "15–20 minutes",
                       "Very gentle",
                       "Chronic stress raises RHR; relaxation practice directly lowers it"),
        ],
        "yellow": [
            ExerciseRx("🚴", "Moderate Aerobic Training",
                       "Cycling, swimming, or brisk walking",
                       "4–5 days per week", "30 minutes",
                       "Moderate",
                       "Sustained aerobic conditioning is the most reliable way to reduce resting HR"),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Fitness",
                       "Continue your aerobic training",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous",
                       "Your low resting heart rate reflects good cardiovascular fitness"),
        ],
    },

    "steps": {
        "red": [
            ExerciseRx("🚶", "Incremental Step Goal",
                       "Walking — indoors, outdoors, or on a treadmill",
                       "Daily", "As much as possible",
                       "Any pace",
                       "Add 500 steps/day each week until you reach 8,000–10,000 daily. Even 1,000 extra steps per day reduces all-cause mortality risk"),
        ],
        "yellow": [
            ExerciseRx("🚶", "Step Count Increase",
                       "Walking breaks during the day",
                       "Daily", "Target 7,500 steps/day",
                       "Any pace",
                       "Park farther away, take stairs, walk during phone calls — every step counts"),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Daily Movement",
                       "Continue your active lifestyle",
                       "Daily", "8,000–10,000 steps",
                       "Any pace",
                       "Consistency over time is more important than any single day"),
        ],
    },

    "sleep": {
        "red": [
            ExerciseRx("🚶", "Evening Walk",
                       "Gentle outdoor walk 2–3 hours before bedtime",
                       "Daily", "20–30 minutes",
                       "Easy — relaxed pace",
                       "Reduces core body temperature 1–2 hours later, which triggers sleep onset"),
            ExerciseRx("🧘", "Bedtime Stretching",
                       "Gentle yoga or progressive muscle relaxation",
                       "Nightly", "10–15 minutes",
                       "Very gentle",
                       "Avoid vigorous exercise within 2 hours of bedtime — it delays sleep onset"),
        ],
        "yellow": [
            ExerciseRx("🚶", "Regular Daytime Exercise",
                       "Any aerobic activity — morning or early afternoon preferred",
                       "5 days per week", "30 minutes",
                       "Moderate",
                       "Morning exercise anchors your circadian rhythm and improves sleep quality"),
        ],
        "green": [
            ExerciseRx("🏃", "Maintain Exercise Habits",
                       "Continue regular activity at consistent times",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous",
                       "Exercise timing consistency reinforces your sleep-wake cycle"),
        ],
    },

    "blood_oxygen": {
        "red": [
            ExerciseRx("🌬️", "Breathing Exercises",
                       "Pursed-lip breathing, diaphragmatic breathing",
                       "3–4 times daily", "5–10 minutes",
                       "Gentle — focus on slow, controlled breath",
                       "Consult your doctor before any aerobic exercise when SpO₂ is below 92%"),
        ],
        "yellow": [
            ExerciseRx("🚶", "Light Aerobic Exercise",
                       "Slow walking on flat ground",
                       "4–5 days per week", "20–30 minutes",
                       "Easy — monitor SpO₂ with a pulse oximeter during exercise",
                       "Stop and rest if SpO₂ drops below 90% during activity"),
        ],
        "green": [
            ExerciseRx("🏃", "Regular Aerobic Exercise",
                       "Any activity you enjoy",
                       "5 days per week", "30 minutes",
                       "Moderate to vigorous",
                       "Good oxygen saturation supports high-intensity exercise performance"),
        ],
    },

    "hrv": {
        "red": [
            ExerciseRx("🧘", "Active Recovery Only",
                       "Gentle yoga, tai chi, or a relaxed nature walk",
                       "4–5 days per week", "20–30 minutes",
                       "Very light — RPE 3 out of 10",
                       "Low HRV signals the nervous system needs recovery; reduce training intensity by 30–50% until HRV improves"),
            ExerciseRx("😴", "Recovery Prioritisation",
                       "Prioritise sleep and rest over training",
                       "Every day", "8+ hours sleep",
                       "Rest",
                       "HRV is the best daily indicator of recovery status; it improves most with quality sleep and stress reduction"),
        ],
        "yellow": [
            ExerciseRx("🚶", "Moderate Exercise with Recovery",
                       "Aerobic exercise with planned rest days",
                       "4 training days + 2 recovery days per week", "30–40 minutes",
                       "Moderate — include at least 1 easy day per week",
                       "Consider HRV-guided training: train hard when HRV is high, go easy when low"),
        ],
        "green": [
            ExerciseRx("🏃", "Continue Training",
                       "Maintain your current exercise programme",
                       "5 days per week", "30+ minutes",
                       "Moderate to vigorous",
                       "High HRV reflects excellent autonomic nervous system health"),
        ],
    },
}

def get_exercise_suggestions(marker_key: str, status: str) -> list[ExerciseRx]:
    """Return static exercise prescriptions for this marker × status combination."""
    return _EXERCISE_REGISTRY.get(marker_key, {}).get(status, [])


# ── LLM narrative ─────────────────────────────────────────────────────────────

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
        base_url="https://api.studio.nebius.ai/v1/",
    )


def _parse(raw: str) -> WellnessReport:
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
    LLM produces the narrative; exercise suggestions come from the static registry.
    Never raises — errors are returned in .error field.
    """
    exercises = get_exercise_suggestions(ev.marker_key, ev.status)
    try:
        client = _get_client()
        resp   = client.chat.completions.create(
            model="meta-llama/Meta-Llama-3.1-70B-Instruct",
            messages=[{"role": "user", "content": _build_prompt(ev, patient_context)}],
            temperature=0.3,
            max_tokens=900,
        )
        raw = resp.choices[0].message.content or ""
        rpt = _parse(raw)
        rpt.exercise_suggestions = exercises
        return rpt
    except Exception as exc:
        return WellnessReport(
            what_is_this=(
                f"{ev.marker_name} is a key biomarker tracked in clinical health assessments. "
                "Your result has been flagged for review."
            ),
            why_this_level=(
                "Your value of "
                + (f"{ev.value:g} {ev.unit}" if ev.value is not None else "the recorded level")
                + f" is classified as {ev.status_label} per {ev.guideline or 'standard guidelines'}."
            ),
            health_impact="Please discuss this result with your healthcare provider for personalised guidance.",
            action_plan=["Consult your doctor to interpret this result in the context of your full health history."],
            exercise_suggestions=exercises,
            error=str(exc),
        )
