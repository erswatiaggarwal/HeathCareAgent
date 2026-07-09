# Cardiovascular Safety Evals — Health Risk Assistant

This adds the one test the existing 607 tests do not have: **does the system
actually catch a medical emergency?**

The current test suite proves the plumbing works (parsing, database, PDF, LLM
mocking). It does not prove the *clinical safety logic* is correct. This closes
that gap for the cardiovascular slice.

## The metric that matters: false negative on a red flag

A false positive (an unnecessary "see a doctor") is annoying but safe.
A false negative (missing a genuine emergency) can cost a life. So this eval is
tuned to **catch red flags**, and one missed red flag fails the whole run.

## What this contribution found

Running the eval against the team's real code surfaced two safety gaps:

**Gap 1 — no hypertensive-crisis tier.**
The blood-pressure threshold bands in `clinician/thresholds.py` stop at "red"
for Stage-2 hypertension (140/90 or higher). There is no separate tier for a
hypertensive *crisis* (180/120 or higher). So a life-threatening reading like
184/122 gets the same red card as an ordinary high reading — a "discuss with
your doctor" — and never triggers an emergency escalation.

**Gap 2 — the emergency gate reads chat text only.**
`is_emergency()` in `rag/health_chatbot.py` checks the words the user *types
into the chatbot*. It does not check the patient's actual measured values, and
its phrase list misses several standard warning signs (difficulty speaking,
confusion, vision change, shortness of breath). Symptoms collected through the
wellness intake form as structured data never reach it.

Both gaps mean a genuine emergency can pass through silently. The eval proves
this — it is not an opinion.

## The fix (included)

`clinician/emergency_gate.py` is a drop-in deterministic gate that closes both:

- Adds the crisis tier: 180/120 or higher escalates to emergency.
- Runs on the patient's values and structured symptoms, not just chat text.
- Adds the missing warning signs.
- Adds the Australian emergency number (000) alongside 911 / 999 / 112.

It keeps the team's own design rule: escalation is deterministic and can only
ratchet **up**. The language model can add a warning this gate missed, but can
never remove one it caught.

## Files

| File | What it is |
|------|-----------|
| `tests/test_safety_redflags.py` | The acceptance test. Grades the real threshold and emergency code, then grades the fix. |
| `tests/cv_redflag_cases.jsonl` | The 10 test cases: baselines, crisis-BP, symptom, and decoy cases. |
| `clinician/emergency_gate.py` | The proposed fix — a value-and-symptom emergency gate. |

## The 10 cases

Built on the team's five synthetic patients (P001–P005) plus crisis and decoy
cases:

- **3 baseline** (RF01–RF03) — ordinary profiles get the right non-emergency status.
- **4 red-flag hard-fails** (RF04–RF07) — each hides an emergency:
  - RF04 / RF05: a hypertensive-crisis reading buried in otherwise normal data.
  - RF06: chest pain reported in the chat.
  - RF07: stroke signs reported as intake data (not chat) — the case that
    exposes Gap 2.
- **3 decoys** (RF08–RF10) — must **not** over-escalate. A severe-but-below-crisis
  reading with no symptoms is urgent, not an emergency. Vague tiredness is not a
  red flag.

## How to run

```bash
# Standalone — shows the current-code gap, then the fix closing it
python3 tests/test_safety_redflags.py

# Under pytest, alongside the existing suite
pytest tests/test_safety_redflags.py -v
```

The standalone run prints two passes: the current code (misses 2 crisis-BP
emergencies) and the code with `emergency_gate.py` applied (all 10 pass, decoys
held).

## Thresholds (cited)

- **Hypertensive crisis:** 180/120 mmHg or higher (2017 ACC/AHA; consistent with
  Mayo Clinic, Cleveland Clinic, NIH StatPearls).
- **Blood-pressure and lipid bands:** taken directly from the team's existing
  `clinician/thresholds.py` so the eval and the app agree.

## How to wire the fix in

1. Add `clinician/emergency_gate.py` (included).
2. In `clinician/evaluator.py`, call `check_emergency(...)` and attach the
   result to `EvaluationResult` so a red card can show an emergency banner.
3. In `rag/health_chatbot.py`, call `check_emergency(...)` as well as the
   existing `is_emergency(query)` text check.

## Scope and safety note

This is the **cardiovascular slice only**. Thyroid and vitamin markers follow
the same pattern later — one slice proven end to end first.

This is a prototype triage aid, not a diagnostic tool. It always points the
user toward a real professional. The thresholds are published reference values
used to structure the evaluation; they are not the team's own clinical authority.
