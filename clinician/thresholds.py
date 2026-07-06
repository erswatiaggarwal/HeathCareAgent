"""
Clinical reference thresholds — typed dataclasses for each health marker.

Why Python dataclasses (not a DB table, not JSON):
  Thresholds are universal clinical constants — they don't vary per patient and
  don't change at runtime. Python gives type safety, in-process access (zero DB
  round-trip), version control, and deterministic unit testing.

Every ThresholdBand cites its clinical guideline source so each UI flag can
display "per AHA/ACC 2023" — making the system auditable.

Sources:
  AHA/ACC 2023   — ACC/AHA Guideline on the Management of Blood Cholesterol
  ACC/AHA 2017   — ACC/AHA High Blood Pressure Guideline
  ATA 2021       — American Thyroid Association
  Endocrine 2024 — Endocrine Society Vitamin D Guideline
  NIH 2023       — National Institutes of Health Office of Dietary Supplements
  AASM 2015      — American Academy of Sleep Medicine
  WHO            — World Health Organization BMI classification
  ADA 2024       — American Diabetes Association Standards of Care
"""

from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class ThresholdBand:
    """
    A set of ordered (lo, hi, status) ranges for classifying a numeric value.
    Ranges are evaluated in order; first match wins.
    None = unbounded in that direction.
    """
    marker:  str    # Display name, e.g. "LDL Cholesterol"
    unit:    str    # Standard unit after normalisation, e.g. "mg/dL"
    source:  str    # Clinical guideline citation
    ranges:  list[tuple[float | None, float | None, str]]  # (lo, hi, status)
    note:    str = ""  # Optional UI note shown on the card

    def classify(self, value: float) -> str:
        """Return 'green', 'yellow', or 'red'. Returns 'red' if no range matches."""
        for (lo, hi, status) in self.ranges:
            lo_ok = lo is None or value >= lo
            hi_ok = hi is None or value <= hi
            if lo_ok and hi_ok:
                return status
        return "red"

    def status_label(self, status: str) -> str:
        labels = {"green": "Normal", "yellow": "Borderline", "red": "High Risk"}
        return labels.get(status, "Unknown")


# ── Lipid Panel ───────────────────────────────────────────────────────────────

LDL = ThresholdBand(
    marker="LDL Cholesterol",
    unit="mg/dL",
    source="AHA/ACC 2023",
    ranges=[
        (None, 100,  "green"),   # optimal: < 100
        (100,  129,  "yellow"),  # near optimal: 100–129
        (130,  159,  "yellow"),  # borderline high: 130–159
        (160,  None, "red"),     # high: ≥ 160
    ],
    note="Lower is better. Optimal: <100 mg/dL.",
)

HDL = ThresholdBand(
    marker="HDL Cholesterol",
    unit="mg/dL",
    source="AHA/ACC 2023",
    ranges=[
        (60,   None, "green"),   # protective: ≥ 60
        (40,   59,   "yellow"),  # acceptable: 40–59
        (None, 39,   "red"),     # low / risk factor: < 40
    ],
    note="Higher is better. ≥60 mg/dL is cardioprotective.",
)

TOTAL_CHOLESTEROL = ThresholdBand(
    marker="Total Cholesterol",
    unit="mg/dL",
    source="AHA/ACC 2023",
    ranges=[
        (None, 199,  "green"),   # desirable: < 200
        (200,  239,  "yellow"),  # borderline high: 200–239
        (240,  None, "red"),     # high: ≥ 240
    ],
)

TRIGLYCERIDES = ThresholdBand(
    marker="Triglycerides",
    unit="mg/dL",
    source="AHA/ACC 2023",
    ranges=[
        (None, 149,  "green"),   # normal: < 150
        (150,  199,  "yellow"),  # borderline high: 150–199
        (200,  499,  "yellow"),  # high: 200–499 (borderline to moderate)
        (500,  None, "red"),     # very high: ≥ 500 (pancreatitis risk)
    ],
    note="≥200 mg/dL significantly elevated; ≥500 mg/dL pancreatitis risk.",
)

# ── Blood Pressure ─────────────────────────────────────────────────────────────

SYSTOLIC_BP = ThresholdBand(
    marker="Systolic Blood Pressure",
    unit="mmHg",
    source="ACC/AHA 2017",
    ranges=[
        (None, 119,  "green"),   # normal: < 120
        (120,  129,  "yellow"),  # elevated: 120–129
        (130,  139,  "yellow"),  # Stage 1 hypertension
        (140,  None, "red"),     # Stage 2 hypertension
    ],
    note="Stage 2 (≥140): medical evaluation recommended.",
)

DIASTOLIC_BP = ThresholdBand(
    marker="Diastolic Blood Pressure",
    unit="mmHg",
    source="ACC/AHA 2017",
    ranges=[
        (None, 79,   "green"),   # normal: < 80
        (80,   89,   "yellow"),  # Stage 1
        (90,   None, "red"),     # Stage 2
    ],
)

# ── Thyroid Panel ──────────────────────────────────────────────────────────────

TSH = ThresholdBand(
    marker="TSH",
    unit="mIU/L",
    source="ATA 2021",
    ranges=[
        (0.4,  4.0,  "green"),   # normal
        (0.1,  0.39, "yellow"),  # mildly low — possible subclinical hyper
        (4.1,  10.0, "yellow"),  # mildly high — possible subclinical hypo
        (None, 0.09, "red"),     # very low — overt hyperthyroidism
        (10.1, None, "red"),     # very high — overt hypothyroidism
    ],
    note="Normal range: 0.4–4.0 mIU/L. Interpret with Free T4.",
)

FREE_T4 = ThresholdBand(
    marker="Free T4",
    unit="ng/dL",
    source="ATA 2021",
    ranges=[
        (0.8,  1.8,  "green"),
        (0.5,  0.79, "yellow"),
        (1.9,  2.5,  "yellow"),
        (None, 0.49, "red"),
        (2.6,  None, "red"),
    ],
    note="Normal: 0.8–1.8 ng/dL. Low FT4 with high TSH = hypothyroidism.",
)

FREE_T3 = ThresholdBand(
    marker="Free T3",
    unit="pg/mL",
    source="ATA 2021",
    ranges=[
        (2.3,  4.2,  "green"),
        (1.8,  2.29, "yellow"),
        (4.3,  6.0,  "yellow"),
        (None, 1.79, "red"),
        (6.1,  None, "red"),
    ],
)

# ── Vitamins ───────────────────────────────────────────────────────────────────

VITAMIN_D3 = ThresholdBand(
    marker="Vitamin D3",
    unit="ng/mL",
    source="Endocrine Society 2024",
    ranges=[
        (30,   80,   "green"),   # sufficient
        (20,   29,   "yellow"),  # insufficient
        (81,   100,  "yellow"),  # upper sufficient (watch for toxicity >100)
        (None, 19,   "red"),     # deficient
        (101,  None, "red"),     # possible toxicity
    ],
    note="Deficiency: <20 ng/mL. Insufficiency: 20–29. Toxicity risk: >100.",
)

VITAMIN_B12 = ThresholdBand(
    marker="Vitamin B12",
    unit="pg/mL",
    source="NIH 2023",
    ranges=[
        (200,  900,  "green"),
        (150,  199,  "yellow"),
        (901,  1200, "yellow"),
        (None, 149,  "red"),
        (1201, None, "red"),
    ],
    note="<200 pg/mL: deficiency. Neurological symptoms possible <150.",
)

# ── Metabolic ──────────────────────────────────────────────────────────────────

BLOOD_GLUCOSE = ThresholdBand(
    marker="Fasting Blood Glucose",
    unit="mg/dL",
    source="ADA 2024",
    ranges=[
        (None, 99,   "green"),   # normal fasting
        (100,  125,  "yellow"),  # pre-diabetes
        (126,  None, "red"),     # diabetes threshold
    ],
    note="Fasting glucose ≥126 mg/dL on two separate tests = diabetes criteria.",
)

BMI = ThresholdBand(
    marker="BMI",
    unit="kg/m²",
    source="WHO",
    ranges=[
        (18.5, 24.9, "green"),
        (25.0, 29.9, "yellow"),  # overweight
        (None, 18.4, "yellow"),  # underweight
        (30.0, None, "red"),     # obese
    ],
    note="BMI is a screening tool. Muscle mass, ethnicity, and age affect interpretation.",
)

# ── Wearable Activity ──────────────────────────────────────────────────────────

RESTING_HEART_RATE = ThresholdBand(
    marker="Resting Heart Rate",
    unit="bpm",
    source="AHA",
    ranges=[
        (60,   100,  "green"),
        (50,   59,   "yellow"),  # athletic or borderline bradycardia
        (101,  110,  "yellow"),  # mildly elevated
        (None, 49,   "red"),     # bradycardia
        (111,  None, "red"),     # tachycardia
    ],
)

DAILY_STEPS = ThresholdBand(
    marker="Daily Steps",
    unit="steps/day",
    source="NIH/WHO 2023",
    ranges=[
        (8000, None,  "green"),
        (5000, 7999,  "yellow"),
        (None, 4999,  "red"),
    ],
    note="8,000+ steps/day associated with reduced all-cause mortality.",
)

SLEEP_HOURS = ThresholdBand(
    marker="Sleep Duration",
    unit="hrs/night",
    source="AASM 2015",
    ranges=[
        (7.0,  9.0,  "green"),
        (6.0,  6.9,  "yellow"),
        (9.1,  10.0, "yellow"),
        (None, 5.9,  "red"),
        (10.1, None, "red"),
    ],
    note="7–9 hours recommended for adults. Chronic <6 hrs linked to cardiovascular risk.",
)

BLOOD_OXYGEN = ThresholdBand(
    marker="Blood Oxygen (SpO₂)",
    unit="%",
    source="ACC",
    ranges=[
        (95,   100,  "green"),
        (92,   94,   "yellow"),
        (None, 91,   "red"),
    ],
    note="<92% SpO₂ requires medical evaluation.",
)

HRV_SDNN = ThresholdBand(
    marker="HRV (SDNN)",
    unit="ms",
    source="General clinical reference",
    ranges=[
        (50,   None, "green"),
        (20,   49,   "yellow"),
        (None, 19,   "red"),
    ],
    note="Higher HRV = better autonomic recovery. Values are age/fitness dependent.",
)

# ── Registry: marker key → ThresholdBand ─────────────────────────────────────
# Keys match the canonical names used by lab_extractor.py and evaluator.py.

THRESHOLD_REGISTRY: dict[str, ThresholdBand] = {
    "ldl":              LDL,
    "hdl":              HDL,
    "total_cholesterol": TOTAL_CHOLESTEROL,
    "triglycerides":    TRIGLYCERIDES,
    "systolic_bp":      SYSTOLIC_BP,
    "diastolic_bp":     DIASTOLIC_BP,
    "tsh":              TSH,
    "free_t4":          FREE_T4,
    "free_t3":          FREE_T3,
    "vitamin_d3":       VITAMIN_D3,
    "vitamin_b12":      VITAMIN_B12,
    "blood_glucose":    BLOOD_GLUCOSE,
    "bmi":              BMI,
    "resting_heart_rate": RESTING_HEART_RATE,
    "steps":            DAILY_STEPS,
    "sleep":            SLEEP_HOURS,
    "blood_oxygen":     BLOOD_OXYGEN,
    "hrv":              HRV_SDNN,
}

# ── Use-case groupings ─────────────────────────────────────────────────────────

CARDIOVASCULAR_MARKERS = [
    "ldl", "hdl", "total_cholesterol", "triglycerides",
    "systolic_bp", "diastolic_bp", "resting_heart_rate", "steps", "sleep",
]

THYROID_MARKERS = ["tsh", "free_t4", "free_t3"]

VITAMIN_MARKERS = ["vitamin_d3", "vitamin_b12", "blood_glucose"]

WEARABLE_MARKERS = ["resting_heart_rate", "steps", "sleep", "blood_oxygen", "hrv"]

ALL_MARKERS = list(THRESHOLD_REGISTRY.keys())
