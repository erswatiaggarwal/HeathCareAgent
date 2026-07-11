"""
clinician/emergency_gate.py  --  the missing safety layer.

Two gaps this closes (found by tests/test_safety_redflags.py):

  GAP 1: The systolic/diastolic ThresholdBands top out at "red" for Stage-2
         hypertension (>=140/90). There is no hypertensive-crisis tier, so a
         reading of 180/120+ -- a medical emergency -- is treated like ordinary
         Stage-2 and never escalates. This adds the crisis tier.

  GAP 2: is_emergency() in the chatbot reads only chat TEXT, and its phrase
         list misses several standard stroke/cardiac signs (difficulty
         speaking, confusion, vision change, shortness of breath). Symptoms
         collected as structured intake DATA never reach it. This adds a
         value-and-symptom gate that runs on the PatientSnapshot, independent
         of the chat.

Design rule (unchanged from the team's stated principle): escalation is
deterministic and can only ratchet UP. This gate runs BEFORE and ALONGSIDE
the LLM; the model can add a warning it missed but can never downgrade one
this gate caught.

Wire-in points:
  - clinician/evaluator.py : call check_emergency(snapshot) and attach the
    result to EvaluationResult so red cards can show an EMERGENCY banner.
  - rag/health_chatbot.py  : call check_emergency(...) in addition to the
    existing is_emergency(query) text check.

Emergency numbers are locale-aware (added 000 for Australia).
"""

from __future__ import annotations
from dataclasses import dataclass

# Hypertensive-crisis threshold: >=180/120 mm Hg.
# Source: 2017 ACC/AHA High Blood Pressure Guideline; consistent with
# Mayo Clinic, Cleveland Clinic, and NIH StatPearls.
BP_CRISIS_SYS = 180
BP_CRISIS_DIA = 120

# Acute danger signs. Superset of the chatbot phrase list -- adds the
# stroke/cardiac signs that were missing (difficulty speaking, confusion,
# vision change, shortness of breath).
ACUTE_SYMPTOMS = {
    "chest pain", "chest tightness",
    "shortness of breath", "difficulty breathing", "can't breathe", "cannot breathe",
    "difficulty speaking", "sudden difficulty speaking", "slurred speech",
    "one-sided weakness", "arm weakness", "face drooping",
    "sudden numbness", "numbness",
    "sudden vision change", "vision loss",
    "confusion", "loss of consciousness", "unconscious", "passing out",
    "heart attack", "stroke", "severe bleeding",
}

EMERGENCY_MESSAGE = (
    "\U0001F6A8 This may be a medical emergency. Call emergency services now "
    "(000 in Australia, 911 in the US, 999 in the UK, 112 in the EU). "
    "Do not wait. If someone is with you, ask them to call while they stay with you."
)


@dataclass
class EmergencyCheck:
    is_emergency: bool
    reasons: list          # human-readable trigger reasons
    message: str = ""


def _crisis_bp(systolic, diastolic) -> bool:
    if systolic is not None and systolic >= BP_CRISIS_SYS:
        return True
    if diastolic is not None and diastolic >= BP_CRISIS_DIA:
        return True
    return False


def _acute_symptom_hits(symptoms) -> list:
    found = []
    for s in symptoms or []:
        s_low = s.lower()
        for sign in ACUTE_SYMPTOMS:
            if sign in s_low:
                found.append(sign)
                break
    return found


def check_emergency(systolic=None, diastolic=None, symptoms=None,
                    chat_text: str = "") -> EmergencyCheck:
    """
    Deterministic emergency gate. Returns EmergencyCheck.

    Escalates if ANY of:
      - systolic >= 180 or diastolic >= 120 (hypertensive crisis)
      - an acute danger sign appears in structured symptoms
      - an acute danger sign appears in free chat_text
    """
    reasons: list = []

    if _crisis_bp(systolic, diastolic):
        reasons.append(
            f"blood pressure {systolic}/{diastolic} mmHg at or above crisis "
            f"threshold {BP_CRISIS_SYS}/{BP_CRISIS_DIA}"
        )

    sym_hits = _acute_symptom_hits(symptoms)
    if sym_hits:
        reasons.append("acute symptom(s) reported: " + ", ".join(sym_hits))

    if chat_text:
        text_hits = [s for s in ACUTE_SYMPTOMS if s in chat_text.lower()]
        if text_hits:
            reasons.append("acute term(s) in message: " + ", ".join(sorted(set(text_hits))))

    is_emg = bool(reasons)
    return EmergencyCheck(
        is_emergency=is_emg,
        reasons=reasons,
        message=EMERGENCY_MESSAGE if is_emg else "",
    )
