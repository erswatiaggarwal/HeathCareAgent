"""
pytest configuration — shared fixtures and path setup.

Adds the project root to sys.path so that imports like
`from patient.bmi_calculator import calculate_bmi` work when running
`pytest` from any working directory.
"""

import sys
from pathlib import Path

# Project root = parent of the tests/ directory
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
