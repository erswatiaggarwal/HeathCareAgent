"""
Clinician Advisor — per-metric explanations and interactive follow-up Q&A.

Two-tier design:
  Tier 1 (get_static_advice):  deterministic, no LLM, instant.
    Returns explanation, evidence string, and domain-specific questions or
    lifestyle tips based on marker_key × status.

  Tier 2 (get_refined_assessment):  single Nebius LLM call, on-demand.
    Called only when the user submits the symptom checkboxes on a RED metric.
    Produces a 2–3 sentence personalised advisory.

Why static tier first:
  The advice page opens instantly — no spinner for yellow/green metrics.
  LLM latency (1–3 s) is acceptable only when the user has actively engaged
  (submitted the symptom form), not on every card expand.
"""

from __future__ import annotations
import os
from dataclasses import dataclass, field

from openai import OpenAI
from clinician.evaluator import MetricEvaluation


@dataclass
class AdvisorResponse:
    explanation:         str            # why this status, cites exact value + threshold
    evidence:            str            # "162 mg/dL · bloodwork_jan.pdf · Jan 2026"
    follow_up_questions: list[str]      # symptom checkboxes — RED only; [] for yellow/green
    lifestyle_advice:    list[str]      # action bullets — YELLOW/GREEN; [] for red
    care_escalation:     bool           # True → show "Consider scheduling a GP visit" CTA


# ── Static advice registry ────────────────────────────────────────────────────
# Structure: {marker_key: {status: {...}}}
# "status" keys: "red", "yellow", "green"  (unknown falls back to a generic entry)

_ADVICE_REGISTRY: dict[str, dict[str, dict]] = {

    "ldl": {
        "red": {
            "explanation": (
                "LDL (bad) cholesterol above 160 mg/dL is classified as high by the "
                "AHA/ACC 2023 guidelines. Elevated LDL contributes to plaque build-up "
                "in artery walls, raising the risk of heart attack and stroke."
            ),
            "questions": [
                "Chest pain or pressure (especially during activity)",
                "Shortness of breath during everyday tasks",
                "Unusual fatigue or low energy",
                "Leg cramps or pain when walking",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "LDL between 100–159 mg/dL is borderline. While not immediately dangerous, "
                "values in this range are associated with a modestly elevated cardiovascular "
                "risk, especially if other risk factors are present."
            ),
            "lifestyle": [
                "Increase soluble fibre — oats, beans, lentils, avocado (aim for 10–25 g/day)",
                "Replace saturated fats with unsaturated fats (olive oil, nuts, fatty fish)",
                "150 minutes of moderate aerobic exercise per week",
                "Avoid trans fats (partially hydrogenated oils) — check ingredient labels",
                "Reduce refined carbohydrates and added sugars",
            ],
        },
        "green": {
            "explanation": (
                "LDL below 100 mg/dL is in the optimal range per AHA/ACC 2023. "
                "This level is associated with low cardiovascular risk."
            ),
            "lifestyle": [
                "Continue your heart-healthy eating pattern",
                "Maintain regular aerobic activity (150 min/week)",
                "Recheck annually or as recommended by your doctor",
            ],
        },
    },

    "hdl": {
        "red": {
            "explanation": (
                "HDL (good) cholesterol below 40 mg/dL (men) or 50 mg/dL (women) is low. "
                "HDL removes cholesterol from artery walls — low HDL is an independent "
                "cardiovascular risk factor even when LDL is normal."
            ),
            "questions": [
                "Chest pain or pressure",
                "Shortness of breath during light activity",
                "Fatigue or low energy",
                "Leg cramps or pain when walking",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "HDL between 40–59 mg/dL is acceptable but not optimal. Higher HDL (≥60) "
                "is protective; this range warrants lifestyle attention."
            ),
            "lifestyle": [
                "Regular aerobic exercise (HDL responds strongly — add 3–4 sessions/week)",
                "If you smoke, quitting raises HDL by 5–10%",
                "Replace refined carbs with healthy fats (nuts, olive oil, avocado)",
                "Moderate alcohol at most (if applicable) — excess lowers HDL",
                "Maintain or work toward a healthy BMI",
            ],
        },
        "green": {
            "explanation": (
                "HDL at 60 mg/dL or above is considered protective by AHA/ACC 2023. "
                "High HDL helps clear cholesterol from the bloodstream."
            ),
            "lifestyle": [
                "Keep up regular aerobic activity — it sustains high HDL",
                "Maintain your current dietary pattern",
                "Annual cholesterol panel to monitor trends",
            ],
        },
    },

    "total_cholesterol": {
        "red": {
            "explanation": (
                "Total cholesterol at or above 240 mg/dL is classified as high by AHA/ACC 2023. "
                "High total cholesterol increases cardiovascular disease risk, though the "
                "LDL:HDL ratio provides more detail."
            ),
            "questions": [
                "Chest pain or discomfort",
                "Shortness of breath",
                "Fatigue or weakness",
                "Leg pain when walking",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "Total cholesterol 200–239 mg/dL is borderline high. This range warrants "
                "further assessment of LDL/HDL breakdown and lifestyle review."
            ),
            "lifestyle": [
                "Follow a Mediterranean or DASH eating pattern",
                "Increase dietary fibre and reduce saturated fat",
                "Regular aerobic exercise — 30 min most days",
                "Discuss with your doctor whether a full lipid profile is needed",
            ],
        },
        "green": {
            "explanation": (
                "Total cholesterol below 200 mg/dL is desirable. Combined with a healthy "
                "LDL/HDL ratio, this is associated with low cardiovascular risk."
            ),
            "lifestyle": [
                "Continue current dietary habits",
                "Annual lipid panel to track trends over time",
            ],
        },
    },

    "triglycerides": {
        "red": {
            "explanation": (
                "Triglycerides at or above 500 mg/dL are very high and raise the risk of "
                "pancreatitis. Values 200–499 mg/dL are high and increase cardiovascular risk. "
                "AHA/ACC 2023: normal is below 150 mg/dL."
            ),
            "questions": [
                "Abdominal pain (especially after eating)",
                "Nausea or vomiting",
                "Fatigue or brain fog",
                "Changes in vision",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "Triglycerides 150–199 mg/dL are borderline high. Diet, physical activity, "
                "and alcohol intake are the primary drivers."
            ),
            "lifestyle": [
                "Reduce refined carbohydrates, sugar, and sugary drinks (the main dietary driver)",
                "Limit alcohol — even moderate intake raises triglycerides",
                "Increase omega-3 fatty acids (fatty fish 2×/week, flaxseed, chia)",
                "30+ minutes of aerobic exercise most days",
                "Reduce overall calorie intake if overweight",
            ],
        },
        "green": {
            "explanation": (
                "Triglycerides below 150 mg/dL are in the normal range per AHA/ACC 2023."
            ),
            "lifestyle": [
                "Continue limiting refined sugars and processed carbohydrates",
                "Regular activity to sustain metabolic health",
            ],
        },
    },

    "tsh": {
        # TSH status depends on whether it's high or low — both can be "red"
        # The explanation is generated dynamically in get_static_advice() using ev.value
        "red_high": {  # TSH > 10 → overt hypothyroid
            "explanation": (
                "TSH above 10 mIU/L suggests your thyroid gland is significantly underactive. "
                "The pituitary is producing extra TSH to stimulate a struggling thyroid. "
                "ATA 2021: values above 10 are consistent with overt hypothyroidism."
            ),
            "questions": [
                "Persistent fatigue or tiredness",
                "Unexplained weight gain (not diet-related)",
                "Hair thinning or hair loss",
                "Feeling cold when others are comfortable",
                "Brain fog or difficulty concentrating",
                "None of the above",
            ],
        },
        "red_low": {  # TSH < 0.1 → overt hyperthyroid
            "explanation": (
                "TSH below 0.1 mIU/L suggests your thyroid gland is overactive. "
                "Very low TSH means the pituitary has stopped signalling the thyroid "
                "because it detects too much thyroid hormone. ATA 2021: values below "
                "0.1 mIU/L are consistent with overt hyperthyroidism."
            ),
            "questions": [
                "Heart palpitations or racing heartbeat",
                "Anxiety or nervousness",
                "Feeling hot or sweating more than usual",
                "Unexplained weight loss",
                "Trembling hands or muscle weakness",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "TSH in the borderline range (0.4–0.39 or 4.1–10 mIU/L) may indicate "
                "subclinical thyroid dysfunction — the thyroid is compensating but not "
                "yet overtly abnormal. ATA 2021 recommends monitoring."
            ),
            "lifestyle": [
                "Retest TSH in 3–6 months to confirm trend",
                "Ensure adequate selenium and iodine in your diet (seafood, dairy, brazil nuts)",
                "Manage stress — chronic stress can affect thyroid function",
                "Adequate sleep supports thyroid hormone regulation",
                "Discuss with your doctor whether Free T4 or T3 testing is warranted",
            ],
        },
        "green": {
            "explanation": (
                "TSH between 0.4–4.0 mIU/L is in the normal range per ATA 2021. "
                "Your thyroid appears to be functioning normally."
            ),
            "lifestyle": [
                "Annual TSH check is sufficient for most adults",
                "Maintain a balanced diet with adequate iodine (seafood, iodised salt)",
            ],
        },
    },

    "free_t4": {
        "red": {
            "explanation": (
                "Free T4 outside the normal range (0.8–1.8 ng/dL) suggests an active "
                "thyroid disorder — either too little (hypothyroid) or too much (hyperthyroid) "
                "circulating thyroid hormone. ATA 2021."
            ),
            "questions": [
                "Fatigue or low energy",
                "Weight changes (unexplained gain or loss)",
                "Heart palpitations",
                "Feeling unusually cold or hot",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "Free T4 near the edges of the normal range (0.8–1.8 ng/dL) warrants "
                "monitoring alongside TSH values. Borderline T4 with abnormal TSH "
                "may indicate subclinical thyroid disease."
            ),
            "lifestyle": [
                "Correlate with TSH result for full picture",
                "Discuss with your doctor whether re-testing in 3–6 months is appropriate",
                "Avoid very high or very low iodine intake (both affect T4)",
            ],
        },
        "green": {
            "explanation": (
                "Free T4 in the normal range (0.8–1.8 ng/dL) confirms adequate thyroid "
                "hormone production. ATA 2021."
            ),
            "lifestyle": [
                "Routine thyroid screening annually or as recommended",
            ],
        },
    },

    "free_t3": {
        "red": {
            "explanation": (
                "Free T3 outside the normal range (2.3–4.2 pg/mL) indicates a thyroid "
                "hormone imbalance. T3 is the active form that directly affects metabolism, "
                "heart rate, and energy. ATA 2021."
            ),
            "questions": [
                "Fatigue or muscle weakness",
                "Heart palpitations",
                "Unusual weight changes",
                "Temperature intolerance",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": "Free T3 near the boundary of the reference range. Interpret alongside TSH and Free T4.",
            "lifestyle": [
                "Consider full thyroid panel if not already done",
                "Adequate protein intake supports T4→T3 conversion",
            ],
        },
        "green": {
            "explanation": "Free T3 in the normal range (2.3–4.2 pg/mL). Active thyroid hormone level is appropriate.",
            "lifestyle": ["Routine monitoring as recommended by your doctor."],
        },
    },

    "vitamin_d3": {
        "red": {
            "explanation": (
                "Vitamin D below 20 ng/mL is classified as deficient by the Endocrine Society. "
                "Vitamin D is essential for calcium absorption, bone health, immune function, "
                "and muscle strength. Severe deficiency can cause rickets in children and "
                "osteomalacia in adults."
            ),
            "questions": [
                "Bone pain or back pain",
                "Muscle weakness or aches",
                "Fatigue and tiredness",
                "Frequent infections or slow recovery from illness",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "Vitamin D between 20–29 ng/mL is insufficient. While not severely deficient, "
                "this level may not fully support bone mineralisation and immune function. "
                "Endocrine Society 2024: 30–100 ng/mL is the optimal range."
            ),
            "lifestyle": [
                "10–20 minutes of midday sun exposure (arms and legs) most days — without sunscreen initially",
                "Increase dietary sources: fatty fish (salmon, mackerel), egg yolks, fortified milk",
                "Consider a daily vitamin D3 supplement (1,000–2,000 IU) — discuss dose with your doctor",
                "Retest in 3 months after supplementation to confirm improvement",
            ],
        },
        "green": {
            "explanation": (
                "Vitamin D at 30 ng/mL or above is sufficient per the Endocrine Society 2024. "
                "This level supports bone health, immune function, and muscle strength."
            ),
            "lifestyle": [
                "Continue regular sun exposure or supplementation that maintains this level",
                "Annual retest to ensure levels remain stable through seasons",
                "Pair with adequate calcium intake for optimal bone health",
            ],
        },
    },

    "vitamin_b12": {
        "red": {
            "explanation": (
                "Vitamin B12 below 200 pg/mL is considered deficient (NIH). B12 is essential "
                "for nerve function, red blood cell production, and DNA synthesis. Deficiency "
                "can cause irreversible nerve damage if untreated."
            ),
            "questions": [
                "Tingling or numbness in hands or feet",
                "Fatigue or weakness",
                "Memory problems or difficulty concentrating",
                "Balance problems or difficulty walking",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "Vitamin B12 between 200–300 pg/mL is low-normal and warrants dietary attention. "
                "Vegetarians and vegans are at higher risk of deficiency."
            ),
            "lifestyle": [
                "Increase B12-rich foods: meat, fish, dairy, eggs",
                "For vegetarians/vegans: B12 supplementation is essential (cyanocobalamin)",
                "If on metformin or acid-reducing medications — these can block B12 absorption; discuss with doctor",
                "Consider a full blood count to check for megaloblastic anaemia",
            ],
        },
        "green": {
            "explanation": (
                "Vitamin B12 at 300 pg/mL or above is sufficient. NIH: 200–900 pg/mL is normal."
            ),
            "lifestyle": [
                "Continue including B12-rich foods or supplementing if plant-based diet",
                "Annual check is appropriate for those 50+ or at risk",
            ],
        },
    },

    "blood_glucose": {
        "red": {
            "explanation": (
                "Fasting blood glucose at or above 126 mg/dL meets the ADA 2024 threshold "
                "for diabetes diagnosis (confirmed on repeat testing). This level indicates "
                "the body is not managing blood sugar effectively."
            ),
            "questions": [
                "Excessive thirst or dry mouth",
                "Frequent urination (especially at night)",
                "Blurred vision",
                "Fatigue or low energy",
                "Slow-healing cuts or frequent infections",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "Fasting glucose 100–125 mg/dL indicates prediabetes (ADA 2024). This is "
                "a warning sign — without lifestyle changes, prediabetes commonly progresses "
                "to type 2 diabetes within 5 years."
            ),
            "lifestyle": [
                "Reduce refined carbohydrates, added sugar, and sugary drinks",
                "150 minutes of moderate aerobic exercise per week lowers glucose effectively",
                "Aim for 5–7% weight loss if overweight — this reduces diabetes risk by up to 58%",
                "Increase fibre intake (vegetables, legumes, whole grains) to slow glucose absorption",
                "Retest HbA1c in 3–6 months to track trend",
            ],
        },
        "green": {
            "explanation": (
                "Fasting glucose below 100 mg/dL is normal per ADA 2024. Blood sugar "
                "regulation is functioning well."
            ),
            "lifestyle": [
                "Maintain a balanced diet low in refined carbohydrates",
                "Regular physical activity sustains insulin sensitivity",
                "Annual fasting glucose check, especially if family history of diabetes",
            ],
        },
    },

    "systolic_bp": {
        "red": {
            "explanation": (
                "Systolic blood pressure at or above 140 mmHg is Stage 2 hypertension "
                "(ACC/AHA 2017). Persistently high blood pressure strains the heart, "
                "damages arteries, and significantly increases stroke and heart attack risk."
            ),
            "questions": [
                "Frequent headaches (especially at the back of the head)",
                "Dizziness or lightheadedness",
                "Blurred or double vision",
                "Chest pain or tightness",
                "Shortness of breath",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "Systolic blood pressure 130–139 mmHg is Stage 1 hypertension per ACC/AHA 2017. "
                "While not immediately dangerous, this range increases cardiovascular risk "
                "over time and warrants lifestyle intervention."
            ),
            "lifestyle": [
                "DASH diet: rich in fruits, vegetables, whole grains, low-fat dairy; limit sodium to <2,300 mg/day",
                "30 minutes of moderate aerobic activity most days (lowers BP by 5–8 mmHg)",
                "Limit alcohol: men ≤2 drinks/day, women ≤1",
                "Reduce stress through mindfulness, yoga, or breathing exercises",
                "Monitor blood pressure at home weekly to track trend",
            ],
        },
        "green": {
            "explanation": (
                "Systolic blood pressure below 120 mmHg is normal per ACC/AHA 2017. "
                "This level is associated with low cardiovascular risk from blood pressure alone."
            ),
            "lifestyle": [
                "Continue low-sodium, high-vegetable diet",
                "Regular aerobic exercise sustains healthy blood pressure",
                "Annual blood pressure check recommended",
            ],
        },
    },

    "diastolic_bp": {
        "red": {
            "explanation": (
                "Diastolic blood pressure at or above 90 mmHg is Stage 2 hypertension "
                "(ACC/AHA 2017). Elevated diastolic pressure indicates the heart is under "
                "pressure even between beats."
            ),
            "questions": [
                "Headache at the back of the head",
                "Dizziness or unsteadiness",
                "Blurred vision",
                "Chest tightness or pain",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "Diastolic blood pressure 80–89 mmHg is elevated per ACC/AHA 2017. "
                "Lifestyle changes can often bring this into the normal range."
            ),
            "lifestyle": [
                "DASH diet and sodium reduction (same as systolic advice)",
                "Aerobic exercise 5 days/week",
                "Weight management — each 1 kg lost reduces diastolic BP by ~1 mmHg",
                "Reduce caffeine if intake is high",
                "Home monitoring to catch spikes",
            ],
        },
        "green": {
            "explanation": "Diastolic blood pressure below 80 mmHg is in the normal range (ACC/AHA 2017).",
            "lifestyle": [
                "Continue current lifestyle habits",
                "Annual blood pressure screening",
            ],
        },
    },

    "bmi": {
        "red": {
            "explanation": (
                "BMI at or above 30 is classified as obese by the WHO. Obesity is associated "
                "with increased risk of type 2 diabetes, cardiovascular disease, hypertension, "
                "sleep apnea, and certain cancers."
            ),
            "questions": [
                "Shortness of breath during light activity",
                "Joint pain (knees, hips)",
                "Fatigue or low energy",
                "Snoring or disturbed sleep",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "BMI 25–29.9 is classified as overweight by the WHO. This range is associated "
                "with modestly elevated risk of metabolic and cardiovascular conditions."
            ),
            "lifestyle": [
                "Aim for a 5–10% reduction in body weight — this meaningfully reduces metabolic risk",
                "Caloric deficit of 500 kcal/day produces safe, sustainable weight loss (~0.5 kg/week)",
                "Increase non-exercise physical activity (steps, active commuting)",
                "Track meals for 2 weeks to identify high-calorie habits",
                "Prioritise protein and fibre at every meal to manage appetite",
            ],
        },
        "green": {
            "explanation": (
                "BMI 18.5–24.9 is the normal weight range per WHO. "
                "This is associated with lower risk of weight-related conditions."
            ),
            "lifestyle": [
                "Continue balanced diet and regular activity",
                "Weigh yourself periodically — catching early gain is easier than reversing it",
            ],
        },
    },

    "steps": {
        "red": {
            "explanation": (
                "Fewer than 5,000 steps/day is classified as sedentary. Physical inactivity "
                "is a major modifiable risk factor for cardiovascular disease, type 2 diabetes, "
                "and all-cause mortality. WHO 2023 physical activity guidelines."
            ),
            "questions": [
                "Do you have joint pain that limits walking?",
                "Do you feel short of breath during light walking?",
                "Do you work in a sedentary job with little opportunity to move?",
                "Do you experience fatigue that makes activity difficult?",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "5,000–7,999 steps/day is below the recommended 8,000–10,000 steps. "
                "Increasing to 8,000+ steps/day is associated with reduced risk of "
                "all-cause mortality. WHO 2023."
            ),
            "lifestyle": [
                "Add a 20-minute walk after lunch or dinner",
                "Take stairs instead of lifts for floors 1–4",
                "Park or alight 1–2 stops further from your destination",
                "Set an hourly movement reminder (1–2 min walk every hour)",
                "Consider a step target app or wearable goal",
            ],
        },
        "green": {
            "explanation": (
                "8,000+ steps/day meets the WHO 2023 physical activity recommendation. "
                "This level is associated with significantly reduced all-cause mortality risk."
            ),
            "lifestyle": [
                "Maintain your current activity level",
                "Consider adding resistance training 2–3×/week for complementary health benefits",
            ],
        },
    },

    "resting_heart_rate": {
        "red": {
            "explanation": (
                "Resting heart rate above 100 bpm is called tachycardia (AHA). This can indicate "
                "dehydration, anaemia, thyroid overactivity, anxiety, medication side effects, "
                "or cardiac arrhythmia. Persistently elevated resting HR is associated with "
                "higher cardiovascular risk."
            ),
            "questions": [
                "Do you feel your heart racing or pounding at rest?",
                "Dizziness or light-headedness",
                "Shortness of breath at rest",
                "Chest discomfort",
                "Unusual fatigue",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "Resting heart rate 80–100 bpm is elevated but not technically tachycardia. "
                "AHA notes that higher resting HR correlates with cardiovascular risk. "
                "Aerobic fitness is the most effective way to lower resting HR."
            ),
            "lifestyle": [
                "Regular aerobic exercise — each week of consistent cardio lowers RHR by 1–2 bpm over time",
                "Practice slow breathing exercises (4-7-8 breathing) to activate parasympathetic response",
                "Reduce caffeine intake — it acutely elevates heart rate",
                "Ensure adequate hydration (dehydration raises RHR)",
                "Recheck RHR after 6–8 weeks of consistent activity",
            ],
        },
        "green": {
            "explanation": (
                "Resting heart rate 60–79 bpm is in the normal range (AHA). Lower resting HR "
                "generally reflects good cardiovascular fitness."
            ),
            "lifestyle": [
                "Continue regular aerobic activity to sustain cardiac efficiency",
                "Track resting HR trends — a sudden rise can signal illness or overtraining",
            ],
        },
    },

    "sleep": {
        "red": {
            "explanation": (
                "Less than 6 hours of sleep per night is associated with significantly "
                "elevated risk of cardiovascular disease, diabetes, obesity, impaired immunity, "
                "and cognitive decline. AASM 2015: adults need 7–9 hours."
            ),
            "questions": [
                "Do you feel unrefreshed after sleep?",
                "Do you fall asleep very quickly (under 5 minutes) during the day?",
                "Has anyone told you that you snore or stop breathing during sleep?",
                "Do you experience mood changes, irritability, or poor concentration?",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": (
                "6–7 hours of sleep per night is below the recommended 7–9 hours (AASM 2015). "
                "Consistent mild sleep restriction impairs cognitive function and metabolic health."
            ),
            "lifestyle": [
                "Set a consistent bedtime and wake time — even on weekends",
                "Avoid screens (phone, laptop) for 30–60 minutes before bed (blue light suppresses melatonin)",
                "Keep bedroom cool (16–18°C / 61–64°F) and dark",
                "Avoid caffeine after 2 PM",
                "Limit alcohol — it disrupts REM sleep even if it helps you fall asleep initially",
            ],
        },
        "green": {
            "explanation": (
                "7–9 hours of sleep per night meets the AASM 2015 recommendation for adults. "
                "Consistent quality sleep supports cardiovascular health, metabolism, and immunity."
            ),
            "lifestyle": [
                "Maintain your sleep schedule — consistency is as important as duration",
                "Continue current sleep hygiene habits",
            ],
        },
    },

    "blood_oxygen": {
        "red": {
            "explanation": (
                "Blood oxygen (SpO₂) below 95% is below the normal threshold. Values below 90% "
                "are classified as hypoxaemia and require immediate medical evaluation. "
                "Normal range: 95–100% (AHA)."
            ),
            "questions": [
                "Do you feel breathless at rest or with minimal activity?",
                "Chest tightness or pain",
                "Bluish tinge to lips or fingertips",
                "Confusion or difficulty thinking clearly",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": "SpO₂ at 95–96% is borderline. This can reflect normal wearable variability or mild respiratory concern.",
            "lifestyle": [
                "Retest with a medical-grade pulse oximeter to confirm the reading",
                "Note whether readings are lower during sleep (possible sleep apnoea)",
                "Discuss with your doctor if consistently below 96%",
            ],
        },
        "green": {
            "explanation": "SpO₂ 97–100% is the normal range. Your blood is carrying oxygen effectively.",
            "lifestyle": ["Regular aerobic exercise maintains good respiratory fitness."],
        },
    },

    "hrv": {
        "red": {
            "explanation": (
                "Low heart rate variability (HRV) relative to your baseline indicates the "
                "autonomic nervous system is under stress. Low HRV is associated with increased "
                "cardiovascular risk and reduced recovery capacity."
            ),
            "questions": [
                "Do you feel chronically fatigued even after rest?",
                "High stress at work or personally",
                "Poor or interrupted sleep",
                "Recent illness or intense exercise load",
                "None of the above",
            ],
        },
        "yellow": {
            "explanation": "HRV below your optimal range. This often reflects lifestyle stress, incomplete recovery, or dehydration.",
            "lifestyle": [
                "Prioritise 7–9 hours of sleep — HRV recovers quickly with rest",
                "Slow breathing exercises (6 breaths/min) increase HRV within a single session",
                "Reduce training load if you are an athlete — overtraining suppresses HRV",
                "Stay well hydrated throughout the day",
                "Manage stress with mindfulness or meditation",
            ],
        },
        "green": {
            "explanation": "HRV in the healthy range for your age and fitness level. This reflects good autonomic recovery capacity.",
            "lifestyle": [
                "Continue regular aerobic exercise — the most reliable way to increase HRV long term",
                "Maintain sleep quality and stress management",
            ],
        },
    },
}


# ── Public API ─────────────────────────────────────────────────────────────────

def get_static_advice(ev: MetricEvaluation) -> AdvisorResponse:
    """
    Return explanation, evidence, and domain-specific questions/lifestyle tips.
    No LLM call. Always instant.
    """
    entry = _ADVICE_REGISTRY.get(ev.marker_key, {})

    # TSH has split red entries for high vs low
    if ev.marker_key == "tsh" and ev.status == "red":
        tsh_val = ev.value or 0
        sub_key = "red_high" if tsh_val >= 4.0 else "red_low"
        status_entry = entry.get(sub_key, {})
    else:
        status_entry = entry.get(ev.status, {})

    explanation = status_entry.get("explanation") or (
        f"{ev.marker_name} is {ev.status_label.lower()} at {ev.value:g} {ev.unit} "
        f"per {ev.guideline}."
    )

    # Evidence string — compact source reference
    parts = []
    if ev.value is not None:
        parts.append(f"{ev.value:g} {ev.unit}")
    if ev.source_doc:
        parts.append(ev.source_doc)
    if ev.report_date:
        parts.append(ev.report_date)
    evidence = " · ".join(parts) if parts else "No additional source information."

    is_red = ev.status == "red"
    return AdvisorResponse(
        explanation         = explanation,
        evidence            = evidence,
        follow_up_questions = status_entry.get("questions", []) if is_red else [],
        lifestyle_advice    = status_entry.get("lifestyle", []) if not is_red else [],
        care_escalation     = is_red,
    )


def get_refined_assessment(ev: MetricEvaluation, checked_symptoms: list[str]) -> str:
    """
    Single Nebius LLM call for a RED metric after the user confirms symptoms.
    Returns 2–3 plain-language sentences. Never raises — returns a safe fallback.
    """
    api_key  = os.getenv("NEBIUS_API_KEY", "")
    base_url = os.getenv("NEBIUS_BASE_URL", "https://api.studio.nebius.ai/v1/")
    model    = os.getenv("NEBIUS_MODEL", "meta-llama/Llama-3.3-70B-Instruct")

    if not api_key:
        return _fallback_assessment(ev, checked_symptoms)

    symptom_text = (
        ", ".join(checked_symptoms)
        if checked_symptoms and checked_symptoms != ["None of the above"]
        else "No specific symptoms reported"
    )

    prompt = (
        f"Metric: {ev.marker_name} = {ev.value:g} {ev.unit} "
        f"({ev.status_label}, {ev.guideline})\n"
        f"Patient-reported symptoms: {symptom_text}\n\n"
        "In 2–3 sentences: are these symptoms consistent with this result? "
        "What should the patient ask their doctor about? "
        "End with: 'Please discuss this with your doctor.'"
    )

    try:
        client = OpenAI(api_key=api_key, base_url=base_url)
        response = client.chat.completions.create(
            model=model,
            temperature=0.15,
            max_tokens=300,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a clinical advisor. Use plain language. "
                        "Never diagnose. Never recommend specific medications. "
                        "Always end with 'Please discuss this with your doctor.'"
                    ),
                },
                {"role": "user", "content": prompt},
            ],
        )
        return response.choices[0].message.content.strip()
    except Exception:
        return _fallback_assessment(ev, checked_symptoms)


def _fallback_assessment(ev: MetricEvaluation, checked_symptoms: list[str]) -> str:
    """Returned when the LLM is unavailable."""
    symptom_note = (
        f" You reported: {', '.join(checked_symptoms)}."
        if checked_symptoms and checked_symptoms != ["None of the above"]
        else ""
    )
    return (
        f"Your {ev.marker_name} of {ev.value:g} {ev.unit} is in the {ev.status_label.lower()} "
        f"range per {ev.guideline}.{symptom_note} "
        "Please discuss this result and any symptoms with your doctor."
    )
