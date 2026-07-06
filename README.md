# HeathCareAgent

A Streamlit application for patient health data collection and AI-powered document analysis. Patients log in, build a health profile, upload lab reports and prescriptions, and query them in natural language. Apple Watch data is ingested and visualised as daily KPI cards. A Model Context Protocol (MCP) server exposes wearable data as agent-callable tools.

---

## Quick Start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # fill in SUPABASE_* and NEBIUS_API_KEY
# Run db/schema.sql in Supabase SQL Editor, then create storage buckets (see docs/supabase_setup.md)
streamlit run app.py
```

See [docs/deployment.md](docs/deployment.md) for Docker, Streamlit Community Cloud, and MCP server setup.

---

## Skills & Libraries Used — By Flow

### Authentication (`auth/auth_manager.py`, `pages/1_login.py`)

| Skill / Library | Role |
|----------------|------|
| **Supabase Auth** (`supabase-py`) | Stores user credentials; issues JWTs; handles both email/password and Google OAuth in one SDK |
| **`admin.create_user(email_confirm=True)`** | Creates accounts server-side, bypassing the Supabase email confirmation rate limit |
| **Username → internal email mapping** | `_to_auth_email()` converts "Alice Smith" → `alice_smith@hca-user.app` — Supabase requires an email identifier but users see only a username |
| **`st.session_state`** (Streamlit) | Stores `AuthSession` (user_id, tokens) across page reruns |
| **`python-dotenv`** | Loads `.env` credentials at startup |
| **`pydantic-settings`** (`config/settings.py`) | Type-validates all env vars at import time; raises clearly on missing values |

---

### Patient Profile (`patient/profile_store.py`, `patient/validator.py`, `pages/2_profile.py`)

| Skill / Library | Role |
|----------------|------|
| **Supabase PostgreSQL** (`supabase-py`) | Stores profile rows in the `patients` table with NOT NULL and CHECK constraints as the DB-level safety net |
| **`patient/validator.py`** (custom) | First validation layer — form-level checks before DB write (name length, DOB range, height/weight bounds) |
| **`patient/bmi_calculator.py`** (custom) | `bmi = weight_kg / (height_m ** 2)` — auto-calculated, never user-entered |
| **Row Level Security (RLS)** | `USING (user_id = auth.uid()::text)` — each patient can only read and write their own row |

---

### PDF Upload & RAG (`rag/pdf_ingestor.py`, `rag/retrieval_engine.py`, `pages/3_documents.py`)

#### Ingestion

| Skill / Library | Role |
|----------------|------|
| **PyMuPDF (`fitz`)** | Primary PDF text extractor — fast, handles encrypted and scanned PDFs |
| **pdfplumber** | Fallback extractor, used specifically for table extraction — preserves row/column structure that PyMuPDF flattens |
| **`_split_into_sections()`** (custom regex) | Detects clinical section headers (LAB RESULTS, MEDICATIONS, ASSESSMENT, VITALS, …) to keep semantically coherent content together |
| **`_word_window()`** (custom) | Word-based chunker — 450-word chunks with 100-word overlap; preserves context across chunk boundaries |
| **`sentence-transformers`** (`all-MiniLM-L6-v2`) | Local 384-dim embeddings — free, no API cost, runs on CPU |
| **Supabase Storage** | Stores the raw PDF at `health-documents/{user_id}/{doc_id}_{filename}` before chunking — original preserved for re-indexing |
| **Supabase pgvector** (`document_chunks` table) | Stores chunk text + `vector(384)` embeddings under the same RLS policy as patient data |
| **FK ordering** | `_register_document()` (inserts `documents` row) runs before `_embed_and_save()` (inserts `document_chunks` rows) to satisfy the `doc_id` foreign key |

#### Retrieval & Answer Generation

| Skill / Library | Role |
|----------------|------|
| **Supabase RPC `match_documents()`** | PostgreSQL function — filters by `user_id` + `doc_type` + date range, then returns top-k chunks by cosine similarity (`<=>` pgvector operator) |
| **`rank-bm25`** (`BM25Okapi`) | Keyword re-ranking over the semantic search results — catches exact medical terms (HbA1c, eGFR) that semantic search can miss |
| **Reciprocal Rank Fusion (RRF)** (custom) | Combines semantic and BM25 ranks: `score = 0.6 × (1/(60+sem_rank)) + 0.4 × (1/(60+bm25_rank))` |
| **Nebius AI Studio** (`openai` SDK, OpenAI-compatible endpoint) | Generates grounded natural-language answers from the top-5 chunks using `meta-llama/Llama-3.3-70B-Instruct` |
| **LLM fallback** | If Nebius API call fails, `generate_answer()` returns raw chunk text instead of an error — patient still gets their data |

---

### Apple Watch / Wearable (`wearable/apple_health_parser.py`, `pages/4_wearable.py`)

| Skill / Library | Role |
|----------------|------|
| **`lxml.etree.iterparse()`** | Stream-parses `export.xml` one `<Record>` at a time — handles 500 MB exports at constant ~50 MB RAM (DOM parse would OOM crash) |
| **zipfile** (stdlib) | Unpacks `export.zip` on the fly before passing the XML stream to iterparse |
| **Daily aggregation** (custom) | Groups raw readings by `(metric_type, date)` → `value_avg`, `value_min`, `value_max`, `value_sum` — 1000× row reduction to fit Supabase free tier |
| **Supabase PostgreSQL UPSERT** | `ON CONFLICT (user_id, metric_type, date)` — re-importing the same export overwrites existing rows without duplicates |
| **HKType → metric mapping** (custom dict) | Maps Apple HealthKit type identifiers (e.g. `HKQuantityTypeIdentifierStepCount`) to simplified names (`steps`) |
| **Streamlit HTML/CSS cards** | `pages/4_wearable.py` renders per-metric KPI cards with colour-coded status (✓ good / ⚠ warn / ✕ bad) using injected HTML — Streamlit's `st.metric` is not used because it doesn't support custom colour theming |

---

### MCP Server (`wearable/mcp_server.py`)

| Skill / Library | Role |
|----------------|------|
| **`mcp` SDK (`FastMCP`)** | Exposes 6 wearable query tools via stdio transport — Claude Desktop connects to this process to call tools on behalf of the user |
| **Supabase service role client** | Server queries `wearable_readings` bypassing RLS (the server authenticates via `SUPABASE_SERVICE_ROLE_KEY`, not a user JWT) |
| **Tools exposed** | `get_steps`, `get_heart_rate`, `get_sleep`, `get_activity`, `get_blood_oxygen`, `get_hrv` — each accepts `user_id`, `start_date`, `end_date` |

---

### Infrastructure (`db/`, `config/`, `auth/session_guard.py`)

| Skill / Library | Role |
|----------------|------|
| **`supabase-py`** singleton (`db/supabase_client.py`) | `@lru_cache` on `get_client()` — one connection pool per process; prevents hundreds of idle connections from Streamlit reruns |
| **`pydantic-settings`** (`config/settings.py`) | `BaseSettings` reads `.env`, validates types, exposes `get_settings()` with `@lru_cache` |
| **Row Level Security** (PostgreSQL) | Default-deny on all 4 data tables; `USING + WITH CHECK` per table so INSERT with wrong `user_id` is rejected at the DB level |
| **`db/audit_logger.py`** | Writes `LOGIN`, `LOGOUT`, `PDF_UPLOAD`, `RAG_QUERY`, `WEARABLE_UPLOAD` events to `audit_log` via service role key — table has no RLS so patients cannot tamper with it |
| **`auth/session_guard.py`** | Checks session age on every page load; forces re-login after 30 min inactivity |

---

### Testing (`tests/`)

| Skill / Library | Role |
|----------------|------|
| **`pytest`** | Test runner |
| **`unittest.mock` (`MagicMock`, `patch`)** | Mocks Supabase client, SentenceTransformer, OpenAI client — tests run offline with no DB connection or ML model load |
| **`pytest-cov`** | HTML coverage report (`make test-cov`) |
| **`ruff`** | Linter + formatter (`make lint`, `make format`) |

---

## Project Structure

```
HeathCareAgent/
├── app.py                          # Multipage router + session guard
├── pages/
│   ├── 1_login.py                  # Login (username/password + Google OAuth)
│   ├── 2_profile.py                # Patient profile + live BMI
│   ├── 3_documents.py              # PDF upload + RAG search
│   └── 4_wearable.py               # Apple Watch upload + KPI dashboard
├── auth/
│   ├── auth_manager.py             # Supabase Auth wrapper
│   └── session_guard.py            # 30-min inactivity timeout
├── config/
│   └── settings.py                 # Pydantic BaseSettings for all env vars
├── db/
│   ├── supabase_client.py          # Singleton Supabase client
│   ├── audit_logger.py             # Append-only audit log
│   └── schema.sql                  # Run once in Supabase SQL Editor
├── docs/
│   ├── architecture.md             # Data flow diagrams, security model
│   ├── deployment.md               # Docker, cloud deploy, MCP setup
│   ├── supabase_setup.md           # Step-by-step DB initialisation
│   └── requirements.md             # Design decisions & rationale
├── patient/
│   ├── profile_store.py            # CRUD for patients table
│   ├── bmi_calculator.py           # Auto-calc BMI + category
│   └── validator.py                # Two-layer input validation
├── rag/
│   ├── pdf_ingestor.py             # Upload → chunk → embed → pgvector
│   └── retrieval_engine.py         # Pre-filter → semantic + BM25 → RRF → LLM
├── wearable/
│   ├── apple_health_parser.py      # Stream-parse export.xml → daily aggregates
│   ├── mcp_server.py               # FastMCP server with 6 wearable tools
│   └── mcp_config.json             # Claude Desktop connection config
├── tests/
│   ├── test_auth_manager.py
│   ├── test_pdf_ingestor.py
│   ├── test_retrieval_engine.py
│   ├── test_apple_health_parser.py
│   ├── test_bmi_calculator.py
│   ├── test_profile_store.py
│   └── test_validator.py
├── scripts/
│   ├── verify_db.py                # CLI: verify all 5 tables have correct data
│   └── check_wearable_data.py      # CLI: spot-check wearable_readings
├── notebooks/
│   └── verify_db.ipynb             # Jupyter: interactive DB verification
├── Makefile                        # run / test / lint / format / verify-db / notebook
├── requirements.txt                # Runtime dependencies
├── requirements-dev.txt            # Dev tools (pytest, ruff, jupyter)
└── .env.example                    # Environment variable template
```

---

## Security Notes

- `SUPABASE_SERVICE_ROLE_KEY` — admin operations only, never in any Streamlit page file
- `.env` is gitignored — never commit API keys
- All 4 data tables have RLS enabled with default-deny policies
- `auth.uid()::text` cast is required in RLS policies — `user_id` is TEXT, `auth.uid()` returns UUID
- Not HIPAA-compliant on Supabase free tier — suitable for demos and prototypes only
