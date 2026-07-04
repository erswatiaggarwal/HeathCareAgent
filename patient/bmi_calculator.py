"""
BMI calculator — pure functions, no external dependencies.

BMI formula: weight_kg / (height_m ** 2)
WHO categories used: Underweight <18.5, Normal 18.5–24.9, Overweight 25–29.9, Obese ≥30.

These functions are intentionally pure (no I/O, no side effects) so they are
trivially testable and can be called from the profile form, the profile store,
and the MCP wearable tools without any coupling.
"""


def calculate_bmi(height_cm: float, weight_kg: float) -> float:
    """
    Calculate Body Mass Index.

    Args:
        height_cm: Height in centimetres (e.g. 165.0).
        weight_kg: Weight in kilograms (e.g. 62.0).

    Returns:
        BMI rounded to one decimal place.

    Raises:
        ValueError: If height or weight are outside physiologically plausible ranges.
    """
    if not (50 <= height_cm <= 250):
        raise ValueError(f"height_cm {height_cm} is outside the valid range 50–250 cm.")
    if not (1 <= weight_kg <= 300):
        raise ValueError(f"weight_kg {weight_kg} is outside the valid range 1–300 kg.")

    height_m = height_cm / 100.0
    bmi = weight_kg / (height_m ** 2)
    return round(bmi, 1)


def bmi_category(bmi: float) -> str:
    """
    Return the WHO BMI category label for a given BMI value.

    Args:
        bmi: BMI value (typically 10–60 for valid human measurements).

    Returns:
        One of: "Underweight", "Normal weight", "Overweight", "Obese".
    """
    if bmi < 18.5:
        return "Underweight"
    if bmi < 25.0:
        return "Normal weight"
    if bmi < 30.0:
        return "Overweight"
    return "Obese"


def bmi_color(bmi: float) -> str:
    """
    Return a Streamlit-compatible colour string for the BMI category badge.
    Used by the profile page to colour-code the BMI indicator.
    """
    category = bmi_category(bmi)
    return {
        "Underweight": "blue",
        "Normal weight": "green",
        "Overweight": "orange",
        "Obese": "red",
    }[category]
