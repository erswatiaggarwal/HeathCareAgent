# HeathCareAgent

**AI-powered personal health analysis platform.** Patients upload lab reports and Apple Health wearable data, receive deterministic clinical evaluations against published guidelines, an LLM-generated narrative, per-metric wellness reports, and a RAG-powered health chatbot grounded in their own documents.

> **Prototype / Demo only.** Not HIPAA-compliant. Not for clinical use. Always consult a qualified healthcare professional.

---

## What It Does

| Feature | Detail |
|---|---|
| **Lab report ingestion** | Upload PDFs; text extracted with PyMuPDF + pdfplumber, chunked, embedded locally, stored in pgvector |
| **Apple Health wearable** | Import `export.zip` from the Health app; stream-parsed at constant memory; 30-day KPI cards |
| **Clinical evaluation** | 18 biomarkers evaluated against AHA, ACC, ATA, WHO guidelines with colour-coded status cards |
| **AI narrative** | Single Nebius (Llama 3.3 70B) call produces plain-language summary, urgent alerts, recommendations |
| **Wellness report** | Per-metric deep-dive page: what it is, why this level, health impact, action plan |
| **Provider navigation** | Red-metric cards surface call / schedule / share-report actions for the patient's GP |
| **RAG health chatbot** | Hybrid semantic + BM25 retrieval over uploaded PDFs, grounded answers with source citations |
| **Audit log** | Every login, upload, query, and analysis is written to an append-only `audit_log` table |
| **MCP server** | Wearable data exposed as 6 Claude Desktop–callable tools via FastMCP |

---

## Prerequisites

Before you begin, make sure you have:

- **Python 3.11 or 3.12** — `python --version`
- **Git** — `git --version`
- **A Supabase account** — free tier works: [supabase.com](https://supabase.com)
- **A Nebius AI Studio account** — free credits available: [studio.nebius.ai](https://studio.nebius.ai)
- **A Resend account** *(optional — needed only for email alerts)*: [resend.com](https://resend.com)
- **A Google Cloud project** *(optional — needed only for "Sign in with Google")*

---

## Quick Start (5 steps)

```bash
# 1. Clone and enter the project
git clone <repo-url>
cd HeathCareAgent

# 2. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment variables
cp .env.example .env
# → Open .env and fill in SUPABASE_URL, SUPABASE_ANON_KEY,
#   SUPABASE_SERVICE_ROLE_KEY, and NEBIUS_API_KEY  (see Section 3 below)

# 5. Run the database schema, then start the app
#    → Paste db/schema.sql into Supabase SQL Editor and click Run (Section 3.3)
streamlit run app.py
```

The app opens at **http://localhost:8501**.

---

## 3. Detailed Setup

### 3.1 Supabase — Create a Project

1. Go to [supabase.com](https://supabase.com) and sign up (free).
2. Click **New Project**. Choose any region; note the **database password** (you won't need it directly, but save it).
3. Wait ~2 minutes for provisioning.

### 3.2 Enable pgvector

pgvector is enabled by the schema script. If your project is on Supabase Free tier it is already available. No action needed — the `CREATE EXTENSION IF NOT EXISTS vector;` line in `db/schema.sql` handles it.

### 3.3 Run the Database Schema

1. In the Supabase Dashboard, open **SQL Editor** (left sidebar).
2. Click **New Query**.
3. Copy the entire contents of `db/schema.sql` and paste it into the editor.
4. Click **Run** (or press `Ctrl+Enter`).
5. You should see `Success. No rows returned` — this means all 5 tables, indexes, RLS policies, and the pgvector function were created.

**Tables created:**

| Table | Purpose |
|---|---|
| `patients` | One row per user — profile, BMI, provider contact |
| `documents` | Metadata for each uploaded PDF |
| `document_chunks` | PDF chunks with 384-dim embeddings for semantic search |
| `wearable_readings` | Daily aggregated Apple Health metrics |
| `audit_log` | Append-only security event log |

### 3.4 Create the Storage Bucket

1. In the Supabase Dashboard, go to **Storage** (left sidebar).
2. Click **New Bucket**.
3. Name it exactly: `health-documents`
4. Set **Public bucket** to **OFF** (private — RLS controls access).
5. Click **Save**.

### 3.5 Get Your Supabase API Keys

1. In the Supabase Dashboard, go to **Project Settings → API**.
2. Copy these three values into your `.env` file:

```
SUPABASE_URL            → "Project URL"  (format: https://<id>.supabase.co)
SUPABASE_ANON_KEY       → "Project API keys → anon / public"
SUPABASE_SERVICE_ROLE_KEY → "Project API keys → service_role"
```

> **Security:** `SUPABASE_SERVICE_ROLE_KEY` bypasses Row Level Security. It is used only server-side for audit log writes and schema init. Never put it in browser JavaScript or expose it in any client-facing code.

### 3.6 Get a Nebius AI Studio API Key

Nebius provides OpenAI-compatible inference for open-source models (Llama, Mistral, etc.).

1. Go to [studio.nebius.ai](https://studio.nebius.ai) and create an account.
2. Navigate to **API Keys → Create API Key**.
3. Copy the key and set it in `.env`:

```
NEBIUS_API_KEY=<your key>
```

The model and base URL are pre-filled in `.env.example` — leave them unless you want a different model:

```
NEBIUS_BASE_URL=https://api.studio.nebius.ai/v1/
NEBIUS_MODEL=meta-llama/Llama-3.3-70B-Instruct
```

### 3.7 Set Up Resend for Email Alerts (Optional)

Skip this section if you don't need the "Send Alert Email" button on the Analysis page.

1. Go to [resend.com](https://resend.com) and create a free account.
2. Under **API Keys**, create a new key and copy it.
3. Under **Domains**, add and verify your sending domain. *(During development you can use `onboarding@resend.dev` as `ALERT_FROM_EMAIL` — Resend's sandbox sender.)*
4. Set in `.env`:

```
RESEND_API_KEY=re_xxxxxxxxxxxxxxxxxxxx
ALERT_FROM_EMAIL=healthalert@yourdomain.com
```

### 3.8 Set Up Google OAuth (Optional)

Skip this section if you only need username/password login.

1. Go to [Google Cloud Console](https://console.cloud.google.com) and create or select a project.
2. Navigate to **APIs & Services → Credentials → Create Credentials → OAuth 2.0 Client ID**.
3. Application type: **Web application**.
4. Under **Authorised redirect URIs**, add: `http://localhost:8501`
5. Copy the Client ID and Client Secret into `.env`:

```
GOOGLE_CLIENT_ID=<your client id>
GOOGLE_CLIENT_SECRET=<your client secret>
OAUTH_REDIRECT_URI=http://localhost:8501
```

6. In the Supabase Dashboard, go to **Authentication → Providers → Google** and enable it with the same credentials.

---

## 4. Running the App

```bash
# Activate your virtual environment first
source .venv/bin/activate

# Start the app
make run
# or directly:
streamlit run app.py
```

The app opens at **http://localhost:8501** in your default browser.

To stop the app: `Ctrl+C` in the terminal.

---

## 5. User Flow (9 Pages)

Walk through the app in this order on first use:

| Step | Page | What to do |
|---|---|---|
| 1 | **Login** (`1_login.py`) | Register a new account with a username and password |
| 2 | **Profile** (`2_profile.py`) | Enter name, date of birth, height, weight, blood type. Optionally add your primary care provider's contact details |
| 3 | **Documents** (`3_documents.py`) | Upload lab report PDFs (blood panels, thyroid, vitamin results). The app extracts, chunks, and embeds them |
| 4 | **Wearable** (`4_wearable.py`) | Export `export.zip` from the Apple Health app on iPhone → **Browse → Export All Health Data** → upload here |
| 5 | **Verification** (`5_verification.py`) | Automated check that enough data exists to run analysis. Shows what's present / missing |
| 6 | **Wellness Check-In** (`6_wellness.py`) | Rate energy, sleep, stress; describe recent symptoms; note cardiovascular risk factors |
| 7 | **AI Health Analysis** (`7_analysis.py`) | Full clinical evaluation: 18 KPI cards, CVD risk score, thyroid pattern, AI narrative, PDF download, email alert |
| 8 | **Health Chat** (`8_chat.py`) | Ask any health question — answers grounded in your uploaded PDFs via RAG with source citations |
| 9 | **Wellness Report** (`9_wellness_report.py`) | Reached by clicking **"📋 View Full Wellness Report"** on any KPI card — per-metric LLM deep-dive. Red metrics include a "Schedule a Call with Your Doctor" action |

---

## 6. Project Structure

```
HeathCareAgent/
│
├── app.py                              # Streamlit multipage entry point + sidebar nav
│
├── pages/
│   ├── 1_login.py                      # Username/password + Google OAuth
│   ├── 2_profile.py                    # Patient profile, BMI calculator, provider info
│   ├── 3_documents.py                  # PDF upload, ingest, RAG search
│   ├── 4_wearable.py                   # Apple Health import + KPI dashboard
│   ├── 5_verification.py               # Data readiness gate (must pass before analysis)
│   ├── 6_wellness.py                   # Symptom + wellness intake form
│   ├── 7_analysis.py                   # Clinician dashboard — KPI cards, narrative, report
│   ├── 8_chat.py                       # RAG-powered health chatbot
│   └── 9_wellness_report.py            # Per-metric wellness report + doctor scheduling
│
├── auth/
│   ├── auth_manager.py                 # Supabase Auth wrapper (login, register, OAuth)
│   └── session_guard.py                # 30-min inactivity timeout enforced on every page
│
├── clinician/
│   ├── thresholds.py                   # 18 biomarker ThresholdBand definitions + THRESHOLD_REGISTRY
│   ├── evaluator.py                    # Threshold classification, Framingham CVD, thyroid pattern
│   ├── lab_extractor.py                # Extracts numeric biomarker values from PDF chunks
│   ├── data_collector.py               # Aggregates profile + wearable + lab → PatientSnapshot
│   ├── advisor.py                      # Per-metric explanations (static tier) + LLM refined assessment
│   ├── narrative_generator.py          # Single LLM call → HealthReport (summary, alerts, recs)
│   ├── report_generator.py             # fpdf2 PDF report generation
│   ├── provider_navigator.py           # get_provider_info(), send_report_to_provider()
│   └── wellness_report_generator.py    # Per-metric LLM deep-dive → WellnessReport
│
├── rag/
│   ├── pdf_ingestor.py                 # PDF → chunks → local embeddings → pgvector
│   ├── retrieval_engine.py             # pgvector semantic search + BM25 + RRF + LLM answer
│   └── health_chatbot.py               # Patient-context-aware chatbot (emergency detection + RAG)
│
├── notifications/
│   ├── alert_manager.py                # Checks red metrics and triggers email alert
│   └── email_sender.py                 # Resend SDK wrapper — HTML email + PDF attachment
│
├── patient/
│   ├── profile_store.py                # CRUD for the patients table
│   ├── bmi_calculator.py               # BMI + category calculation
│   └── validator.py                    # Form-level input validation before DB write
│
├── verification/
│   └── readiness_checker.py            # Data completeness checks; returns ReadinessReport
│
├── wearable/
│   ├── apple_health_parser.py          # Stream-parse export.xml (handles 500 MB at ~50 MB RAM)
│   ├── mcp_server.py                   # FastMCP server — 6 wearable tools for Claude Desktop
│   └── mcp_config.json                 # Claude Desktop connection config template
│
├── db/
│   ├── supabase_client.py              # Singleton Supabase client (lru_cache)
│   ├── audit_logger.py                 # Append-only audit log (12 action constants)
│   └── schema.sql                      # Run once in Supabase SQL Editor
│
├── config/
│   └── settings.py                     # Pydantic BaseSettings — validates all env vars at startup
│
├── tests/
│   ├── conftest.py
│   ├── fixtures/                       # sample_export.xml, sample_lab_report.pdf
│   ├── test_thresholds.py              # 44 boundary tests for all 18 biomarkers
│   ├── test_evaluator.py
│   ├── test_data_collector.py          # 22 tests — age calc, gender norm, snapshot assembly
│   ├── test_narrative_generator.py     # 28 tests — LLM parse, fallback, prompt structure
│   ├── test_report_generator.py        # 21 tests — PDF bytes, Unicode, _safe()
│   ├── test_email_sender.py            # 16 tests — send/fail, HTML builder
│   ├── test_audit_logger.py            # 15 tests — IP hash, insert fields, constants
│   ├── test_health_chatbot.py
│   ├── test_integration_req4.py
│   ├── test_integration_req56.py       # 30 integration tests — Req 5 + 6 cross-module
│   └── ...                             # 20 test files total, 607+ passing tests
│
├── scripts/
│   ├── verify_db.py                    # CLI: confirm all 5 tables have correct data
│   └── check_wearable_data.py          # CLI: spot-check wearable_readings table
│
├── notebooks/
│   ├── verify_db.ipynb                 # Interactive DB verification
│   └── verify_setup.ipynb
│
├── .streamlit/
│   └── config.toml                     # Theme + server settings
│
├── Makefile                            # run / test / lint / format / verify-db / notebook
├── requirements.txt                    # Runtime dependencies
├── requirements-dev.txt                # Dev tools — pytest, ruff, jupyter, pytest-cov
├── .env.example                        # Environment variable template (copy → .env and fill in)
└── .gitignore
```

---

## 7. Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                        Patient Browser                               │
│                     (Streamlit MPA — 9 pages)                       │
└───────────────────────────┬─────────────────────────────────────────┘
                            │ HTTPS
          ┌─────────────────┼──────────────────────┐
          │                 │                      │
  ┌───────▼───────┐ ┌───────▼────────┐  ┌─────────▼───────────┐
  │  Supabase DB  │ │  Supabase Auth │  │  Supabase Storage   │
  │  (PostgreSQL) │ │  (JWT / OAuth) │  │  (health-documents  │
  │               │ └────────────────┘  │   bucket)           │
  │  patients     │                     └─────────────────────┘
  │  documents    │
  │  doc_chunks   │  ← pgvector (384-dim embeddings, cosine search)
  │  wearable_rdg │
  │  audit_log    │
  └───────┬───────┘
          │
  ┌───────▼────────────────────────────────────────────────────────┐
  │                     Python Backend Modules                      │
  │                                                                  │
  │  rag/pdf_ingestor.py   ──►  sentence-transformers (local)       │
  │  rag/retrieval_engine.py ─►  pgvector → BM25 → RRF → LLM       │
  │  rag/health_chatbot.py  ──►  emergency check → RAG → Nebius     │
  │                                                                  │
  │  clinician/evaluator.py  ─►  18 ThresholdBand classifiers       │
  │  clinician/narrative_generator.py ──► Nebius LLM (1 call)       │
  │  clinician/wellness_report_generator.py ► Nebius LLM (1 call)   │
  │  clinician/report_generator.py ────► fpdf2 PDF                  │
  │                                                                  │
  │  notifications/email_sender.py ────► Resend API                 │
  │  wearable/mcp_server.py ───────────► FastMCP → Claude Desktop   │
  └────────────────────────────────────────────────────────────────┘
                            │
                    ┌───────▼──────────┐
                    │  Nebius AI Studio │
                    │  Llama 3.3 70B   │
                    │  (OpenAI-compat) │
                    └──────────────────┘
```

**Data flow for a lab upload:**
```
User uploads PDF
  → pdf_ingestor: extract text (PyMuPDF) + tables (pdfplumber)
  → split into sections → 450-word chunks (100-word overlap)
  → sentence-transformers: 384-dim local embeddings
  → Supabase: raw PDF to Storage, chunks + vectors to document_chunks
  → lab_extractor: regex scan for numeric biomarker values
  → evaluator: classify each value against ThresholdBand
  → narrative_generator: single Nebius call → HealthReport
```

---

## 8. Make Commands

```bash
make run              # Start the Streamlit app at http://localhost:8501
make test             # Run all 607+ tests
make test-cov         # Run tests with HTML coverage report (htmlcov/index.html)
make lint             # Lint with ruff
make format           # Auto-format with ruff
make verify-db        # CLI check that all 5 DB tables have correct data
make verify-db-verbose  # Same, with individual rows printed
make notebook         # Open Jupyter notebooks
make install          # pip install -r requirements.txt
make install-dev      # pip install runtime + dev dependencies
make clean            # Remove __pycache__, .pytest_cache, htmlcov
make help             # Print this list
```

---

## 9. Running the Tests

```bash
# Install dev dependencies first (once)
make install-dev

# Run all tests
make test

# Run a specific test file
pytest tests/test_evaluator.py -v

# Run with coverage report
make test-cov
# → Open htmlcov/index.html in a browser to see line-by-line coverage
```

Tests use `unittest.mock` throughout — no real DB connection or LLM call is made during the test suite. All 607 tests pass offline.

---

## 10. MCP Server (Claude Desktop Integration)

The wearable data is also accessible as tools in Claude Desktop via the Model Context Protocol.

**Setup:**

1. Open `wearable/mcp_config.json` and copy the `mcpServers` block.
2. Open your Claude Desktop config:
   - **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
   - **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`
3. Paste the block into the config, updating the absolute path and your Supabase credentials.
4. Restart Claude Desktop.

**Tools exposed:**

| Tool | What it returns |
|---|---|
| `get_steps` | Daily step counts + 7-day average |
| `get_heart_rate` | Avg / min / max HR per day + resting HR trend |
| `get_sleep` | Total sleep hours per night |
| `get_activity` | Active calories burned per day |
| `get_blood_oxygen` | SpO₂ readings (Apple Watch Series 6+) |
| `get_hrv` | HRV SDNN values + trend |

---

## 11. Security Notes

| Rule | Detail |
|---|---|
| `SUPABASE_SERVICE_ROLE_KEY` | Admin key — never in any page file or client code |
| `.env` | Gitignored — never committed. Copy from `.env.example` |
| Row Level Security | Default-deny on all 5 tables; `USING (user_id = auth.uid()::text)` enforced at DB level |
| Audit log | No RLS — patients cannot read or delete their own audit trail |
| IP hashing | `audit_log.ip_hash` stores SHA-256 of raw IP, not the IP itself |
| Session timeout | 30-min inactivity forces re-login (`auth/session_guard.py`) |
| Emergency detection | Health chatbot checks for emergency keywords BEFORE the LLM call — deterministic, cannot be softened by model behaviour |

---

## 12. Tech Stack

| Layer | Technology | Role |
|---|---|---|
| UI | Streamlit 1.40+ | Multipage app, session state, file upload |
| Database | Supabase (PostgreSQL) | 5 tables, RLS, pgvector, Storage |
| Auth | Supabase Auth | JWT sessions, email/password, Google OAuth |
| Embeddings | sentence-transformers `all-MiniLM-L6-v2` | Local 384-dim vectors, no API cost |
| Vector search | pgvector | cosine similarity in-database |
| Keyword search | rank-bm25 | BM25 re-ranking over semantic results |
| Rank fusion | Custom RRF | `0.6 × semantic + 0.4 × BM25` |
| LLM | Nebius AI Studio — Llama 3.3 70B | Narrative, refined assessment, wellness report |
| PDF extraction | PyMuPDF + pdfplumber | Text + table extraction |
| PDF generation | fpdf2 | Health report download |
| Email | Resend | HTML health alert + PDF attachment |
| MCP | FastMCP | Wearable tools for Claude Desktop |
| Config | Pydantic BaseSettings | Type-validated env var loading |
| Testing | pytest + unittest.mock | 607 tests, fully offline |
| Linting | ruff | Style + format |

---

## 13. Limitations

- **Not HIPAA-compliant.** Supabase free tier does not provide a Business Associate Agreement. This is a prototype — do not store real patient data.
- **Supabase free tier** pauses projects after 1 week of inactivity. Resume in the dashboard if you see connection errors.
- **pgvector IVFFlat** index (`lists=100`) requires ≥ 300 stored vectors to engage. Below that, Supabase falls back to a sequential scan — still correct, just slower.
- **LLM output is not medical advice.** The AI narrative, wellness reports, and chatbot answers are informational only. All clinical decisions must involve a qualified healthcare professional.
- **Apple Health export** is supported on iPhone only (Health app → profile icon → Export All Health Data). Android wearables are not supported in this version.

---

## 14. Troubleshooting

| Symptom | Fix |
|---|---|
| `pydantic_settings.SecretsSettingsSource` error on start | Your `.env` is missing a required variable. Check `.env.example` for the full list |
| `operator does not exist: text = uuid` in Supabase | Re-run `db/schema.sql` — the v1.2 RLS fix adds the `::text` cast |
| `StreamlitDuplicateElementKey` | Pull latest — this was fixed; all widget keys are now render-path-prefixed |
| Embeddings slow on first run | `sentence-transformers` downloads the `all-MiniLM-L6-v2` model (~90 MB) on first use — subsequent runs use the cache |
| Supabase project paused | Go to [supabase.com](https://supabase.com) → your project → click **Restore** |
| `NEBIUS_API_KEY` not working | Keys from Nebius start with `v1.` — make sure the full key is in `.env` without trailing spaces |
