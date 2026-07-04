"""
Unit tests for patient/bmi_calculator.py.

These tests have NO external dependencies — no Supabase, no network, no files.
They verify pure mathematical logic and are safe to run in CI without any setup.

Test coverage:
  - Normal BMI calculation
  - All four WHO categories
  - Edge values at category boundaries
  - Input validation (out-of-range height/weight)
  - Colour mapping consistency
"""

import pytest
from patient.bmi_calculator import bmi_category, bmi_color, calculate_bmi


class TestCalculateBmi:
    def test_normal_case(self):
        """Standard case: 165 cm, 65 kg → BMI 23.9"""
        result = calculate_bmi(165.0, 65.0)
        assert result == 23.9

    def test_rounding_to_one_decimal(self):
        bmi = calculate_bmi(170.0, 70.0)
        # 70 / 1.7^2 = 24.221... → rounds to 24.2
        assert bmi == 24.2

    def test_minimum_valid_inputs(self):
        # Should not raise — 50 cm and 1 kg are the minimum valid inputs
        bmi = calculate_bmi(50.0, 1.0)
        assert bmi > 0

    def test_maximum_valid_inputs(self):
        bmi = calculate_bmi(250.0, 300.0)
        assert bmi > 0

    def test_height_too_small_raises(self):
        with pytest.raises(ValueError, match="height_cm"):
            calculate_bmi(49.9, 65.0)

    def test_height_too_large_raises(self):
        with pytest.raises(ValueError, match="height_cm"):
            calculate_bmi(251.0, 65.0)

    def test_weight_too_small_raises(self):
        with pytest.raises(ValueError, match="weight_kg"):
            calculate_bmi(165.0, 0.9)

    def test_weight_too_large_raises(self):
        with pytest.raises(ValueError, match="weight_kg"):
            calculate_bmi(165.0, 301.0)


class TestBmiCategory:
    def test_underweight(self):
        assert bmi_category(17.0) == "Underweight"

    def test_underweight_boundary(self):
        # 18.4 is still underweight
        assert bmi_category(18.4) == "Underweight"

    def test_normal_lower_boundary(self):
        # 18.5 is the first normal value
        assert bmi_category(18.5) == "Normal weight"

    def test_normal_mid(self):
        assert bmi_category(22.0) == "Normal weight"

    def test_normal_upper_boundary(self):
        # 24.9 is the last normal value
        assert bmi_category(24.9) == "Normal weight"

    def test_overweight_lower_boundary(self):
        assert bmi_category(25.0) == "Overweight"

    def test_overweight_upper_boundary(self):
        assert bmi_category(29.9) == "Overweight"

    def test_obese_lower_boundary(self):
        assert bmi_category(30.0) == "Obese"

    def test_obese_high_value(self):
        assert bmi_category(45.0) == "Obese"


class TestBmiColor:
    def test_underweight_is_blue(self):
        assert bmi_color(17.0) == "blue"

    def test_normal_is_green(self):
        assert bmi_color(22.0) == "green"

    def test_overweight_is_orange(self):
        assert bmi_color(27.0) == "orange"

    def test_obese_is_red(self):
        assert bmi_color(35.0) == "red"

    def test_all_categories_have_colours(self):
        """Every possible category must have a colour — no KeyError."""
        for bmi_val in [15.0, 22.0, 27.0, 35.0]:
            color = bmi_color(bmi_val)
            assert color in ("blue", "green", "orange", "red")
