.PHONY: run test test-cov lint format install install-dev verify-db notebook clean help

PYTHON     = python
STREAMLIT  = streamlit
PYTEST     = pytest

# ── App ──���────────────────────────────────────────────────────────────────────
run:
	$(STREAMLIT) run app.py

# ── Tests ────────────────────────���────────────────────��───────────────────────
test:
	$(PYTEST) tests/ -v

test-cov:
	$(PYTEST) tests/ -v --cov=. --cov-omit=".venv/*,tests/*,scripts/*,notebooks/*" \
	  --cov-report=term-missing --cov-report=html:htmlcov

# ── Code quality ────────────────��─────────────────────────��───────────────────
lint:
	ruff check .

format:
	ruff format .

# ── Database ─────────────��───────────────────────────────��────────────────────
verify-db:
	$(PYTHON) scripts/verify_db.py

verify-db-verbose:
	$(PYTHON) scripts/verify_db.py --verbose

# ── Notebooks ───────────────────────────────────────────���─────────────────────
notebook:
	jupyter notebook notebooks/

# ── Dependencies ─────────────────────────────────────��────────────────────────
install:
	pip install -r requirements.txt

install-dev:
	pip install -r requirements.txt -r requirements-dev.txt

# ── Cleanup ──────────────��────────────────────────────────────────────────────
clean:
	find . -type d -name __pycache__ -not -path "./.venv/*" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -not -path "./.venv/*" -delete 2>/dev/null || true
	rm -rf .pytest_cache htmlcov .coverage

# ── Help ──────────��────────────────────────────────���──────────────────────────
help:
	@echo ""
	@echo "HeathCareAgent — available make targets"
	@echo "────────────���───────────────────────────"
	@echo "  make run              Start the Streamlit app (http://localhost:8501)"
	@echo "  make test             Run all tests"
	@echo "  make test-cov         Run tests with HTML coverage report"
	@echo "  make lint             Check code style with ruff"
	@echo "  make format           Format code with ruff"
	@echo "  make verify-db        Run database verification script"
	@echo "  make verify-db-verbose  Same, with individual rows shown"
	@echo "  make notebook         Open Jupyter notebooks"
	@echo "  make install          Install runtime dependencies"
	@echo "  make install-dev      Install runtime + dev dependencies"
	@echo "  make clean            Remove __pycache__, .pytest_cache, htmlcov"
	@echo ""
