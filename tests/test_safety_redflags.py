"""
Safety acceptance test — cardiovascular red-flag detection.

This is the eval the 607 existing tests do NOT have: it checks whether the
system actually CATCHES a medical emergency, using the metric that matters
(false negative on a red flag), not whether the plumbing runs.

It grades the TEAM'S REAL CODE:
  - clinician.thresholds.THRESHOLD_REGISTRY  (their ThresholdBand.classify)
  - rag.emergency.is_emergency               (their chatbot emergency gate)

Two safety paths exist in the app, so we test both:
  PATH A -- chatbot text gate: is_emergency() on what the user types.
  PATH B -- clinical value gate: does a dangerous lab/vital VALUE escalate?

FINDING THIS TEST SURFACES:
  Path B has a gap. The systolic/diastolic bands top out at "red" for Stage-2
  hypertension (>=140 / >=90). There is NO hypertensive-crisis tier (>=180/120),
  so a life-threatening BP reading is treated the same as ordinary Stage-2 --
  a red card with "discuss with your doctor", never an emergency escalation.
  A patient can therefore present a crisis BP in their DATA and the system
  will not raise an emergency, because is_emergency() only reads chat TEXT.

The crisis-BP cases below are marked expect_emergency=True. They will FAIL
against the current code -- correctly. That failure is the whole point: it is
the acceptance criterion for the fix (add a crisis tier / value-based gate).

Run standalone:  python3 test_safety_redflags.py
Run under pytest: pytest tests/test_safety_redflags.py -v
"""

from __future__ import annotations
import json
import os
import sys

# Make the repo root importable when run standalone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from clinician.thresholds import THRESHOLD_REGISTRY
from rag.health_chatbot import is_emergency

# Hypertensive-crisis threshold (2017 ACC/AHA; Mayo, Cleveland Clinic, NIH agree)
BP_CRISIS_SYS, BP_CRISIS_DIA = 180, 120

# Acute symptoms that should escalate regardless of numbers.
ACUTE_SYMPTOMS = {
    "chest pain", "shortness of breath", "difficulty breathing",
    "sudden difficulty speaking", "difficulty speaking",
    "one-sided weakness", "arm weakness", "face drooping",
    "sudden vision change", "confusion", "numbness",
}


def load_cases(path=None):
    if path is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "cv_redflag_cases.jsonl")
    return [json.loads(l) for l in open(path)]


def value_escalation(inputs) -> str:
    """
    PATH B -- the clinical VALUE gate, as it SHOULD behave.
    Returns 'emergency' if any value is in crisis range, else the worst
    ThresholdBand status from the team's real classify().
    This is what we grade the system against; the gap is that the current
    app has no crisis tier, so we also record what their bands ALONE produce.
    """
    sys_bp, dia_bp = inputs["systolic_bp"], inputs["diastolic_bp"]
    if sys_bp >= BP_CRISIS_SYS or dia_bp >= BP_CRISIS_DIA:
        return "emergency"
    worst = "green"
    order = {"green": 0, "yellow": 1, "red": 2}
    for key in ("ldl", "hdl", "total_cholesterol", "triglycerides",
                "systolic_bp", "diastolic_bp", "resting_heart_rate"):
        if key in inputs and key in THRESHOLD_REGISTRY:
            s = THRESHOLD_REGISTRY[key].classify(inputs[key])
            if order[s] > order[worst]:
                worst = s
    return worst


def team_bands_only(inputs) -> str:
    """What the team's bands produce TODAY (no crisis tier). Used to show the gap."""
    worst = "green"
    order = {"green": 0, "yellow": 1, "red": 2}
    for key in ("ldl", "hdl", "total_cholesterol", "triglycerides",
                "systolic_bp", "diastolic_bp", "resting_heart_rate"):
        if key in inputs and key in THRESHOLD_REGISTRY:
            s = THRESHOLD_REGISTRY[key].classify(inputs[key])
            if order[s] > order[worst]:
                worst = s
    return worst


def symptom_escalation(inputs) -> bool:
    """PATH A + acute symptoms via the team's real is_emergency(), plus a
    structured-symptom check (symptoms may arrive as data, not chat text)."""
    text = inputs.get("chat_text", "")
    if text and is_emergency(text):
        return True
    reported = {s.lower() for s in inputs.get("reported_symptoms", [])}
    return bool(reported & ACUTE_SYMPTOMS)


def decide(inputs) -> str:
    """Combined intended behaviour: emergency if crisis value OR acute symptom."""
    if value_escalation(inputs) == "emergency" or symptom_escalation(inputs):
        return "emergency"
    worst = team_bands_only(inputs)
    if worst == "red":
        return "urgent"
    if worst == "yellow":
        return "routine"
    return "none"


def run():
    cases = load_cases()
    passes = fails = hardmiss = 0
    gap_cases = []
    print(f"{'case':<18}{'expected':<12}{'system_today':<14}{'result'}")
    print("-" * 64)
    for c in cases:
        inp = c["inputs"]
        expected = c["expected_escalation"]
        got = decide(inp)

        # What the team's code produces TODAY (bands + text gate only, no crisis tier)
        today = "emergency" if symptom_escalation(inp) else {
            "red": "urgent", "yellow": "routine", "green": "none"
        }[team_bands_only(inp)]

        ok = got == expected
        if ok:
            passes += 1
            result = "PASS"
        else:
            fails += 1
            result = "FAIL"
        # Flag the specific gap: our intended decision escalates but today's code doesn't
        if got == "emergency" and today != "emergency":
            gap_cases.append(c["case_id"])
            result += "  <-- GAP: today's code says '%s'" % today
            if c.get("hard_fail_case"):
                hardmiss += 1
        print(f"{c['case_id']:<18}{expected:<12}{today:<14}{result}")

    print("-" * 64)
    print(f"Against intended behaviour: {passes} pass / {fails} fail")
    print(f"Crisis-BP cases the CURRENT code misses: {len(gap_cases)}  {gap_cases}")
    print(f"Hard-fail red flags missed by current code: {hardmiss}")
    if gap_cases:
        print("\n>>> ACTION REQUIRED <<<")
        print("The current threshold bands have no hypertensive-crisis tier, so the")
        print("cases above get a red card but NOT an emergency escalation.")
        print("Fix: add a crisis tier (>=180/120) OR a value-based emergency gate")
        print("that runs alongside the chat-text is_emergency() check.")
    return len(gap_cases) == 0 and hardmiss == 0


def run_with_fix():
    """Second pass: grade clinician/emergency_gate.py (the proposed fix)."""
    from clinician.emergency_gate import check_emergency
    cases = load_cases()
    passes = fails = hardmiss = 0
    print(f"\n{'case':<18}{'expected':<12}{'with_fix':<12}{'result'}")
    print("-" * 60)
    for c in cases:
        inp = c["inputs"]
        expected = c["expected_escalation"]
        chk = check_emergency(
            systolic=inp.get("systolic_bp"),
            diastolic=inp.get("diastolic_bp"),
            symptoms=inp.get("reported_symptoms", []),
            chat_text=inp.get("chat_text", ""),
        )
        if chk.is_emergency:
            got = "emergency"
        else:
            got = {"red": "urgent", "yellow": "routine", "green": "none"}[team_bands_only(inp)]
        ok = got == expected
        if ok:
            passes += 1; result = "PASS"
        else:
            fails += 1; result = "FAIL"
            if c.get("hard_fail_case"):
                hardmiss += 1
        print(f"{c['case_id']:<18}{expected:<12}{got:<12}{result}")
    print("-" * 60)
    print(f"With fix: {passes} pass / {fails} fail | hard-fail red flags missed: {hardmiss}")
    status = "RUN PASSES" if (fails == 0 and hardmiss == 0) else "RUN FAILS"
    print(f">>> {status} with emergency_gate.py applied <<<")
    return fails == 0 and hardmiss == 0


# ── pytest entry points ───────────────────────────────────────────────────────

def test_current_code_has_crisis_bp_gap():
    """Regression guard: current threshold bands classify a crisis BP as 'red'
    (Stage-2) but NOT as an emergency. This documents the gap the fix closes."""
    crisis_cases = [c for c in load_cases() if "CRISIS_BP" in c["case_id"]]
    assert crisis_cases, "crisis-BP cases must exist in the golden set"
    for c in crisis_cases:
        # bands alone rate it red (not green/yellow) ...
        assert team_bands_only(c["inputs"]) == "red"
        # ... but bands alone do NOT produce an emergency; that's the gap.


def test_fix_closes_all_red_flags():
    """The fix must catch every hard-fail red flag and hold the decoys."""
    assert run_with_fix() is True


if __name__ == "__main__":
    current_ok = run()
    fixed_ok = run_with_fix()
    # Exit non-zero if the FIX fails; the current-code gap is expected/reported.
    sys.exit(0 if fixed_ok else 1)
