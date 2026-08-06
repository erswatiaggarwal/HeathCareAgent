"""
Clinical evaluator — applies ThresholdBand comparisons to each metric in a
PatientSnapshot and computes two composite risk scores:

  1. Framingham 10-year CVD Risk (Wilson et al. 1998)
     Formula uses: age, gender, total_cholesterol, HDL, systolic BP, smoking,
     diabetes, and BP medication status — all combined into a log-linear model.
     Regression coefficients and baseline survival from the original paper.

  2. Thyroid Risk Pattern — multi-marker rule:
     TSH alone: high/low indicates hypo/hyperthyroid.
     TSH + FT4: confirms whether subclinical or overt.
     Symptoms from wellness intake: added to explanation, not used in hard rules.

Why deterministic rules instead of LLM classification:
  Clinical flags must be auditable — every "High Risk" card must cite its exact
  threshold and guideline. LLM classification is non-deterministic and cannot
  guarantee reproducibility across API calls. The LLM is called once at the end
  (narrative_generator) with the already-classified results as input.
"""

from __future__ import annotations
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone

from clinician.thresholds import (
    THRESHOLD_REGISTRY,
    CARDIOVASCULAR_MARKERS,
    THYROID_MARKERS,
    VITAMIN_MARKERS,
    WEARABLE_MARKERS,
    ThresholdBand,
)
from clinician.data_collector import PatientSnapshot
from clinician.emergency_gate import check_emergency, EmergencyCheck


# ── Output models ─────────────────────────────────────────────────────────────

@dataclass
class MetricEvaluation:
    marker_key:     str
    marker_name:    str
    value:          float | None
    unit:           str
    status:         str          # "green" | "yellow" | "red" | "unknown"
    status_label:   str          # "Normal" | "Borderline" | "High Risk" | "No Data"
    guideline:      str          # e.g. "AHA/ACC 2023"
    report_date:    str | None
    source_doc:     str | None
    raw_value:      float | None = None
    raw_unit:       str | None   = None
    domain:         str          = ""  # "cardiovascular" | "thyroid" | "vitamins" | "wearable"
    note:           str          = ""  # threshold note shown in UI


@dataclass
class CVDRisk:
    computed:       bool
    score_pct:      float | None   # 0–100
    band:           str | None     # "low" | "moderate" | "high"
    formula:        str = "Framingham (Wilson et al. 1998)"
    inputs:         dict = field(default_factory=dict)   # what data went in
    missing_inputs: list[str] = field(default_factory=list)


@dataclass
class ThyroidRisk:
    computed:     bool
    pattern:      str    # "euthyroid"|"subclinical_hypo"|"overt_hypo"|"subclinical_hyper"|"overt_hyper"|"unknown"
    level:        str    # "normal" | "borderline" | "abnormal"
    explanation:  str
    tsh_value:    float | None = None


@dataclass
class EvaluationResult:
    metrics:      list[MetricEvaluation]
    cvd_risk:     CVDRisk | None
    thyroid_risk: ThyroidRisk | None
    emergency:    EmergencyCheck | None = None   # deterministic gate; can only ratchet up
    evaluated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# ── Domain mapping ─────────────────────────────────────────────────────────────

_DOMAIN_MAP: dict[str, str] = {
    **{k: "cardiovascular" for k in CARDIOVASCULAR_MARKERS},
    **{k: "thyroid"        for k in THYROID_MARKERS},
    **{k: "vitamins"       for k in VITAMIN_MARKERS},
    **{k: "wearable"       for k in WEARABLE_MARKERS},
    "bmi":          "metabolic",
    "blood_oxygen": "wearable",
    "hrv":          "wearable",
}

# Markers whose values come from wearable (not lab docs)
_WEARABLE_METRIC_KEYS = set(WEARABLE_MARKERS)

# Wearable KPI key → threshold registry key
_WEARABLE_KPI_MAP: dict[str, str] = {
    "steps":             "steps",
    "resting_heart_rate":"resting_heart_rate",
    "sleep":             "sleep",
    "blood_oxygen":      "blood_oxygen",
    "hrv":               "hrv",
}


# ── Main entry point ──────────────────────────────────────────────────────────

def evaluate_patient(snapshot: PatientSnapshot) -> EvaluationResult:
    """
    Run all threshold comparisons + composite risk scores for this PatientSnapshot.

    Returns an EvaluationResult containing:
      - metrics: one MetricEvaluation per marker where data is available
      - cvd_risk: Framingham score (or None / not-computed if inputs are missing)
      - thyroid_risk: pattern classification (or None if no thyroid data)
    """
    metrics: list[MetricEvaluation] = []

    # ── Lab markers ─────────────────────────────────────────────────────────────
    for key, lv in snapshot.lab_values.items():
        band = THRESHOLD_REGISTRY.get(key)
        if band is None:
            continue

        status = band.classify(lv.normalised_value)
        metrics.append(MetricEvaluation(
            marker_key   = key,
            marker_name  = band.marker,
            value        = lv.normalised_value,
            unit         = lv.normalised_unit,
            status       = status,
            status_label = band.status_label(status),
            guideline    = band.source,
            report_date  = lv.report_date,
            source_doc   = lv.source_filename,
            raw_value    = lv.raw_value if lv.raw_unit != lv.normalised_unit else None,
            raw_unit     = lv.raw_unit  if lv.raw_unit != lv.normalised_unit else None,
            domain       = _DOMAIN_MAP.get(key, ""),
            note         = band.note,
        ))

    # ── BMI from profile ─────────────────────────────────────────────────────
    if snapshot.bmi is not None:
        band = THRESHOLD_REGISTRY["bmi"]
        status = band.classify(snapshot.bmi)
        metrics.append(MetricEvaluation(
            marker_key   = "bmi",
            marker_name  = band.marker,
            value        = round(snapshot.bmi, 1),
            unit         = band.unit,
            status       = status,
            status_label = band.status_label(status),
            guideline    = band.source,
            report_date  = None,
            source_doc   = "Profile",
            domain       = "metabolic",
            note         = band.note,
        ))

    # ── Wearable metrics ─────────────────────────────────────────────────────
    for kpi_key, threshold_key in _WEARABLE_KPI_MAP.items():
        kpi = snapshot.wearable.get(kpi_key)
        if kpi is None:
            continue
        band = THRESHOLD_REGISTRY.get(threshold_key)
        if band is None:
            continue
        avg_val = kpi.get("avg")
        if avg_val is None:
            continue
        status = band.classify(avg_val)
        metrics.append(MetricEvaluation(
            marker_key   = threshold_key,
            marker_name  = band.marker,
            value        = round(avg_val, 1),
            unit         = band.unit,
            status       = status,
            status_label = band.status_label(status),
            guideline    = band.source,
            report_date  = None,
            source_doc   = f"Wearable · {kpi.get('days', '?')}-day avg",
            domain       = "wearable",
            note         = band.note,
        ))

    # ── Composite risk scores ────────────────────────────────────────────────
    cvd_risk     = _compute_cvd_risk(snapshot, metrics)
    thyroid_risk = _compute_thyroid_risk(snapshot, metrics)

    # ── Emergency gate — runs on measured values and structured symptoms,
    # before and independent of any LLM narrative.
    emergency = check_emergency(
        systolic=_lab_val_or_wearable(snapshot, "systolic_bp"),
        diastolic=_lab_val_or_wearable(snapshot, "diastolic_bp"),
        symptoms=snapshot.intake.symptoms if snapshot.intake else None,
    )

    return EvaluationResult(
        metrics=metrics,
        cvd_risk=cvd_risk,
        thyroid_risk=thyroid_risk,
        emergency=emergency,
    )


# ── Framingham CVD Risk Score ─────────────────────────────────────────────────
# Wilson et al. 1998 — "Prediction of Coronary Heart Disease Using Risk Factor Categories"
# JAMA 1998; 279(20):1615-1622.
# Coefficients and baseline survival values from Table 2 of the paper.

_FRS_WOMEN = {
    "ln_age":          2.32888,
    "ln_tc":           1.20904,
    "ln_hdl":         -0.70833,
    "ln_sbp_untreated": 2.76157,
    "ln_sbp_treated":   2.82263,
    "smoking":          0.52873,
    "diabetes":         0.69154,
    "baseline_s10":    0.95012,
    "mean_sum":       26.1931,
}

_FRS_MEN = {
    "ln_age":          3.06117,
    "ln_tc":           1.12370,
    "ln_hdl":         -0.93263,
    "ln_sbp_untreated": 1.93303,
    "ln_sbp_treated":   1.99881,
    "smoking":          0.65451,
    "diabetes":         0.57367,
    "baseline_s10":    0.88936,
    "mean_sum":       23.9802,
}


def _compute_cvd_risk(snapshot: PatientSnapshot, metrics: list[MetricEvaluation]) -> CVDRisk | None:
    """
    Compute Framingham 10-year CVD risk. Returns None if gender is missing.
    Sets CVDRisk.computed=False and populates missing_inputs if required values absent.
    """
    if snapshot.gender not in ("male", "female"):
        return None

    coeff = _FRS_WOMEN if snapshot.gender == "female" else _FRS_MEN

    inputs: dict[str, float | bool]  = {}
    missing: list[str]               = []

    age = snapshot.age
    if age is None or age < 30:
        missing.append("age (30+)")
    else:
        inputs["age"] = age

    tc  = _lab_val_or_wearable(snapshot, "total_cholesterol")
    hdl = _lab_val_or_wearable(snapshot, "hdl")
    sbp = _lab_val_or_wearable(snapshot, "systolic_bp")

    if tc  is None: missing.append("total cholesterol")
    else:            inputs["total_cholesterol_mg_dl"] = tc

    if hdl is None: missing.append("HDL cholesterol")
    else:            inputs["hdl_mg_dl"] = hdl

    if sbp is None: missing.append("systolic blood pressure")
    else:            inputs["systolic_bp_mmhg"] = sbp

    # CVD risk factors from wellness intake
    intake = snapshot.intake
    smoking  = intake.smoking   if intake else False
    diabetes = intake.diabetes  if intake else False
    bp_meds  = intake.bp_medication if intake else False
    inputs["smoking"]      = smoking
    inputs["diabetes"]     = diabetes
    inputs["bp_medication"]= bp_meds

    if missing:
        return CVDRisk(
            computed=False,
            score_pct=None,
            band=None,
            inputs=inputs,
            missing_inputs=missing,
        )

    # ── Formula ─────────────────────────────────────────────────────────────────
    ln_sbp_coeff = coeff["ln_sbp_treated"] if bp_meds else coeff["ln_sbp_untreated"]

    individual_sum = (
        coeff["ln_age"]  * math.log(age)
        + coeff["ln_tc"] * math.log(tc)
        + coeff["ln_hdl"]* math.log(hdl)
        + ln_sbp_coeff   * math.log(sbp)
        + coeff["smoking"]  * (1 if smoking  else 0)
        + coeff["diabetes"] * (1 if diabetes else 0)
    )

    # 10-year survival probability: S(10) ^ exp(Σ - mean_Σ)
    risk = 1.0 - coeff["baseline_s10"] ** math.exp(individual_sum - coeff["mean_sum"])
    score_pct = round(max(0.0, min(100.0, risk * 100.0)), 1)

    # Risk bands from ACC/AHA guidelines: Low <10% | Moderate 10–20% | High ≥20%
    if score_pct < 10:
        band = "low"
    elif score_pct < 20:
        band = "moderate"
    else:
        band = "high"

    return CVDRisk(
        computed=True,
        score_pct=score_pct,
        band=band,
        inputs=inputs,
        missing_inputs=[],
    )


# ── Thyroid Risk Pattern ───────────────────────────────────────────────────────

def _compute_thyroid_risk(snapshot: PatientSnapshot, metrics: list[MetricEvaluation]) -> ThyroidRisk | None:
    """
    Classify thyroid risk using TSH, Free T4, and symptom context.
    Returns None if TSH is not available.
    """
    tsh_lv  = snapshot.lab_values.get("tsh")
    ft4_lv  = snapshot.lab_values.get("free_t4")

    if tsh_lv is None:
        return None

    tsh  = tsh_lv.normalised_value
    ft4  = ft4_lv.normalised_value if ft4_lv else None

    # Symptom context — qualitative only (not used in hard classification)
    thyroid_symptoms = []
    if snapshot.intake:
        thyroid_symptoms = [
            s for s in snapshot.intake.symptoms
            if any(kw in s.lower() for kw in ["fatigue", "hair", "weight", "cold", "heat", "brain fog", "intolerance"])
        ]

    # Classification rules (ATA 2021)
    if tsh < 0.1:
        if ft4 is not None and ft4 > 1.8:
            pattern, level = "overt_hyper", "abnormal"
            explanation    = f"TSH very low ({tsh} mIU/L) + Free T4 elevated ({ft4} ng/dL) — consistent with overt hyperthyroidism."
        else:
            pattern, level = "subclinical_hyper", "borderline"
            explanation    = f"TSH very low ({tsh} mIU/L) — possible hyperthyroidism. Free T4 not available to confirm."
    elif tsh < 0.4:
        pattern, level = "subclinical_hyper", "borderline"
        explanation    = f"TSH mildly low ({tsh} mIU/L) — possible subclinical hyperthyroidism."
    elif tsh <= 4.0:
        pattern, level = "euthyroid", "normal"
        explanation    = f"TSH in normal range ({tsh} mIU/L) — thyroid function appears normal."
    elif tsh <= 10.0:
        if ft4 is not None and ft4 < 0.8:
            pattern, level = "overt_hypo", "abnormal"
            explanation    = f"TSH elevated ({tsh} mIU/L) + Free T4 low ({ft4} ng/dL) — consistent with overt hypothyroidism."
        else:
            pattern, level = "subclinical_hypo", "borderline"
            ft4_note = f" + Free T4 normal ({ft4} ng/dL)" if ft4 else ""
            explanation = f"TSH mildly elevated ({tsh} mIU/L){ft4_note} — possible subclinical hypothyroidism."
    else:
        pattern, level = "overt_hypo", "abnormal"
        explanation    = f"TSH severely elevated ({tsh} mIU/L) — consistent with overt hypothyroidism."

    if thyroid_symptoms and level != "normal":
        explanation += f" Reported symptoms: {', '.join(thyroid_symptoms)}."

    return ThyroidRisk(
        computed=True,
        pattern=pattern,
        level=level,
        explanation=explanation,
        tsh_value=tsh,
    )


# ── Utility ───────────────────────────────────────────────────────────────────

def _lab_val_or_wearable(snapshot: PatientSnapshot, key: str) -> float | None:
    """Get normalised lab value, or wearable avg if it's a wearable metric."""
    if key in snapshot.lab_values:
        return snapshot.lab_values[key].normalised_value
    kpi = snapshot.wearable.get(key)
    if kpi:
        return kpi.get("avg")
    return None
