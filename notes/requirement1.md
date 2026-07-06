# HeathCareAgent — Requirement 1: Patient Onboarding & Data Collection
### Architecture & Design Decisions
**Document type:** Principal Architect Planning Notes  
**Audience:** Engineering team  
**Status:** Approved for implementation  
**Date:** 2026-07-03  

---

## 1. What We Are Building

This document covers **Requirement 1** of HeathCareAgent: the complete patient onboarding and data collection layer. Before any AI-driven health analysis can happen, we need to:

1. Securely identify who the patient is (authentication)
2. Capture their baseline health profile (name, DOB, BMI, etc.)
3. Let them upload their existing health documents (lab reports, prescriptions, imaging)
4. Ingest wearable data from Apple Watch

Every subsequent requirement (AI analysis, doctor recommendations, trend detection) depends on this layer being solid. If the data collected here is wrong, incomplete, or insecure, everything downstream breaks.

---

## 2. Requirement Breakdown

| Sub-requirement | What it does | Key challenge |
|----------------|-------------|---------------|
| **R1.1 — Auth** | Patient login via username/password or Google | Two auth flows must share one session model |
| **R1.2 — Profile** | Patient fills in health profile with BMI auto-calc | Mandatory field enforcement, data validation |
| **R1.3 — PDF Upload + RAG** | Upload health reports, query them with AI | Chunking health-structured PDFs correctly |
| **R1.4 — Apple Watch** | Upload wearable export, store readings | Volume (1000+ readings/day), streaming XML parse |

---

## 3. Technology Stack

| Layer | Technology | Why chosen | What was rejected |
|-------|-----------|------------|------------------|
| Frontend | **Streamlit** | Rapid dev, Python-native, no frontend build step | React (overkill for prototype) |
| Auth | **Supabase Auth** | One SDK for email/password + Google OAuth, JWT-based, no local credential files | streamlit-authenticator + authlib (two libraries, two session models, users.yaml on disk) |
| Relational DB | **Supabase PostgreSQL** | Free cloud DB, row-level security, survives restarts | SQLite (local file, lost on restart, single-device) |
| File Storage | **Supabase Storage** | Free 1GB bucket, same SDK as DB, durable | Local uploads/ folder (lost on restart, no backup) |
| Vector DB | **Supabase pgvector** | Vectors in cloud DB, same RLS policy, survives restarts | ChromaDB local (lost on cloud restart, no access control) |
| Embeddings | **HuggingFace all-MiniLM-L6-v2** | Free, runs locally, 384-dim, sufficient quality | OpenAI text-embedding-3-small (costs money per call) |
| LLM | **Nebius AI Studio (Llama 3.3 70B)** | Existing infrastructure, OpenAI-compatible API | OpenAI GPT (higher cost) |
| Wearable parsing | **lxml iterparse** | Stream-parse 500MB+ XML without OOM | lxml.parse() (loads entire file into RAM, crashes on large exports) |

---

## 4. Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                        Patient Browser                          │
│                     (Streamlit App)                             │
└──────────────┬──────────────────────────────────────────────────┘
               │ HTTPS
               ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Streamlit Server                             │
│                                                                 │
│  pages/1_login.py      → auth/auth_manager.py                  │
│  pages/2_profile.py    → patient/profile_store.py              │
│                           patient/validator.py                  │
│  pages/3_documents.py  → rag/pdf_ingestor.py                   │
│                           rag/retrieval_engine.py               │
│  pages/4_wearable.py   → wearable/apple_health_parser.py       │
│                           wearable/mcp_server.py (subprocess)  │
│                                                                 │
│  db/supabase_client.py (singleton, @st.cache_resource)         │
│  auth/session_guard.py (30-min timeout enforcer)               │
│  db/audit_logger.py    (action logging)                        │
└──────┬───────────────────────────┬───────────────────────────────┘
       │                           │
       ▼                           ▼
┌─────────────┐         ┌──────────────────────┐
│  Supabase   │         │   Nebius AI Studio   │
│             │         │  (Llama 3.3 70B)     │
│ PostgreSQL  │         │  RAG query answers   │
│  - patients │         └──────────────────────┘
│  - documents│
│  - wearable_│
│    readings │
│  - audit_log│
│  pgvector   │
│  (chunks +  │
│   embeddings│
│             │
│ Storage     │
│  - raw PDFs │
│  - export   │
│    XMLs     │
└─────────────┘
```

---

## 5. Data Flow — PDF Upload

```
Patient uploads bloodwork.pdf
        │
        ▼
1. validate_upload()          ← file must be PDF, < 50MB, doc_type selected
        │
        ▼
2. Supabase Storage           ← store raw file at health-documents/{user_id}/{doc_id}.pdf
        │                        (kept for audit + re-indexing if chunking strategy changes)
        ▼
3. PyMuPDF + pdfplumber       ← extract text page by page
        │
        ▼
4. Section-aware chunker      ← detect headers (LAB RESULTS, MEDICATIONS, ASSESSMENT...)
        │                        extract tables as atomic chunks (never split a table row)
        │                        chunk narrative text: size=450 tokens, overlap=100
        ▼
5. HuggingFace embeddings     ← embed each chunk (all-MiniLM-L6-v2, 384-dim, local)
        │
        ▼
6. Supabase pgvector          ← store chunks + embeddings in patient-namespaced collection
        │
        ▼
7. Supabase PostgreSQL        ← insert row in documents table: doc_id, path, chunk_count
        │
        ▼
8. audit_logger               ← log: user_id, action=PDF_UPLOAD, doc_id, timestamp

All steps 3–7 run in a background thread.
UI shows live progress via st.status(): "Extracting... Chunking (45/200)... Embedding..."
```

**Why store raw PDF before chunking?**  
Chunking logic will change as the app evolves. If we only stored chunks, we'd need the patient to re-upload every time we improve the chunking strategy. Storing the original in Supabase Storage means re-indexing is fully automated without patient involvement.

---

## 6. Data Flow — RAG Query

```
Patient asks: "What was my cholesterol last month?"
        │
        ▼
1. Supabase PostgreSQL pre-filter
   SELECT doc_id FROM documents
   WHERE user_id = me
     AND doc_type IN ('lab_result')
     AND report_date > now() - interval '30 days'
   → reduces search space from ALL chunks → patient's recent lab chunks only
        │
        ▼
2. Hybrid search on filtered pgvector collection
   → Semantic search: embed query → cosine similarity on vectors        (score_a)
   → BM25 keyword:   exact match "cholesterol", "LDL", "HDL", "lipid"  (score_b)
   → RRF combine:    final = 0.6 × score_a + 0.4 × score_b
        │
        ▼
3. Return top-5 chunks
   → if chunk.is_table = True  → return full table text (never truncate table rows)
   → if chunk.is_table = False → return chunk + surrounding context window
        │
        ▼
4. Nebius LLM (Llama 3.3 70B)
   → prompt: "Given these health document excerpts: {chunks}
              Answer the patient's question: {query}
              Be specific about values, dates, and reference ranges."
        │
        ▼
5. Return answer to patient
   → show source document name + page number so patient can verify
```

**Why hybrid search (not pure semantic)?**  
Medical terms like "HbA1c", "eGFR", "creatinine" are exact strings. A semantic search for "blood sugar" may not find a chunk that says "HbA1c: 7.2%" because the embedding distance is too large. BM25 handles exact medical terminology; semantic handles conceptual queries. Both are needed.

---

## 7. Data Flow — Apple Watch Wearable

```
Patient exports from iPhone Health app → share → Export All Health Data → export.zip
        │
        ▼
1. Upload export.zip or export.xml via Streamlit file uploader
        │
        ▼
2. validate: must be ZIP or XML, max 200MB
        │
        ▼
3. Supabase Storage ← store raw export XML at wearable-exports/{user_id}/{timestamp}.xml
        │              (kept for full re-parse if schema changes)
        ▼
4. lxml iterparse   ← stream-parse XML (event-driven, constant ~50MB RAM regardless of file size)
        │              for each <Record> element: extract type, value, unit, startDate, endDate
        ▼
5. Aggregate to daily summaries per metric
        │   steps:        sum per day
        │   heart_rate:   avg/min/max per day
        │   sleep:        total hours per night
        │   calories:     sum active calories per day
        │   blood_oxygen: avg SpO2 per day
        │   hrv:          avg SDNN per day
        ▼
6. Supabase PostgreSQL ← INSERT into wearable_readings (daily aggregate rows)
        │                  NOT raw readings (see cost decision below)
        ▼
7. KPI dashboard      ← SELECT 7-day averages → display metric cards
```

**Why daily aggregates instead of raw readings?**  
Apple Watch generates 1,000+ readings per day (heart rate sampled every few minutes). For one patient over one year: 365,000 raw rows. For 10 patients: 3.65 million rows — Supabase free tier is 500MB, which fills up in months. Daily aggregates reduce this to 365 rows/year/user (1,000× reduction) while preserving all KPI-level analysis. The raw XML is kept in Supabase Storage for any future deep analysis.

---

## 8. Database Schema

```sql
-- Patient profiles
CREATE TABLE patients (
    user_id           TEXT PRIMARY KEY,  -- Supabase auth UID
    name              TEXT NOT NULL,
    date_of_birth     TEXT NOT NULL,     -- YYYY-MM-DD
    gender            TEXT NOT NULL,
    height_cm         REAL NOT NULL,
    weight_kg         REAL NOT NULL,
    bmi               REAL,              -- calculated, not user-entered
    blood_type        TEXT,
    emergency_contact TEXT,
    created_at        TIMESTAMPTZ DEFAULT NOW(),
    updated_at        TIMESTAMPTZ DEFAULT NOW()
);

-- Uploaded health documents index
CREATE TABLE documents (
    doc_id        TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL REFERENCES patients(user_id),
    filename      TEXT NOT NULL,
    storage_path  TEXT NOT NULL,         -- Supabase Storage path
    doc_type      TEXT NOT NULL,         -- lab_result / prescription / imaging / summary
    upload_date   TIMESTAMPTZ DEFAULT NOW(),
    report_date   TEXT,                  -- date printed on the document
    chunk_count   INT DEFAULT 0
);

-- Wearable daily aggregates (Apple Watch)
CREATE TABLE wearable_readings (
    id           BIGSERIAL PRIMARY KEY,
    user_id      TEXT NOT NULL REFERENCES patients(user_id),
    metric_type  TEXT NOT NULL,          -- steps / heart_rate / sleep / calories / blood_oxygen / hrv
    date         DATE NOT NULL,
    value_avg    REAL,
    value_min    REAL,
    value_max    REAL,
    value_sum    REAL,                   -- for steps, calories (sum is meaningful)
    unit         TEXT,
    source_name  TEXT,                   -- "Swati's Apple Watch"
    UNIQUE (user_id, metric_type, date)  -- one row per metric per day per patient
);
CREATE INDEX ON wearable_readings (user_id, metric_type, date);

-- Audit log — who accessed what, when
CREATE TABLE audit_log (
    id         BIGSERIAL PRIMARY KEY,
    user_id    TEXT,
    action     TEXT NOT NULL,           -- LOGIN / PROFILE_VIEW / PDF_UPLOAD / RAG_QUERY / WEARABLE_UPLOAD
    resource   TEXT,                    -- doc_id or query string
    timestamp  TIMESTAMPTZ DEFAULT NOW(),
    ip_hash    TEXT                     -- hashed IP (not raw, for privacy)
);

-- Row Level Security (RLS) — default deny, then allow own rows only
ALTER TABLE patients          ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents         ENABLE ROW LEVEL SECURITY;
ALTER TABLE wearable_readings ENABLE ROW LEVEL SECURITY;

CREATE POLICY "own_rows" ON patients          USING (user_id = auth.uid());
CREATE POLICY "own_rows" ON documents         USING (user_id = auth.uid());
CREATE POLICY "own_rows" ON wearable_readings USING (user_id = auth.uid());
```

---

## 9. Security Model

### Authentication
- **Supabase Auth** handles both email/password and Google OAuth
- JWTs issued per session; validated server-side on every Supabase call
- No credential files on disk (eliminated `users.yaml`)
- Session expires after **30 minutes of inactivity** (enforced in `auth/session_guard.py`)

### Data Isolation
- **Row Level Security (RLS)** on all tables: `user_id = auth.uid()`
- One patient can never read another patient's rows — enforced at DB level, not app level
- pgvector collections namespaced by `user_id` in metadata filter

### Input Validation (Two-Layer)
| Layer | Where | Catches |
|-------|-------|---------|
| Form validation | `patient/validator.py` | Missing fields, out-of-range values, wrong file types |
| DB constraints | Supabase NOT NULL + CHECK | Any bypass of form layer |

### Rate Limiting
- Max login attempts: 5 before 15-minute lockout
- Max PDF uploads per user: 50 documents
- LLM query cooldown: 5 seconds between requests

### Audit Trail
- Every key action logged to `audit_log` table: login, profile view, PDF upload, RAG query
- IP stored as hash (SHA-256), not raw — protects patient privacy while enabling abuse detection

### What This Is NOT
- **Not HIPAA-compliant** on Supabase free tier (no Business Associate Agreement)
- Suitable for: demos, prototypes, learning, internal tools
- For production with real patients: upgrade to Supabase Business ($25/mo) + sign BAA

---

## 10. Validation Rules

```
Patient Profile Form
├── name          REQUIRED  — min 2 chars, max 100 chars
├── date_of_birth REQUIRED  — valid date, not future, age 1–120 years
├── gender        REQUIRED  — must select from list (not blank)
├── height_cm     REQUIRED  — number, 50–250 cm
├── weight_kg     REQUIRED  — number, 1–300 kg
├── bmi           AUTO      — calculated from height + weight (never user-entered)
├── blood_type    optional
└── emergency_contact optional

PDF Upload
├── file          REQUIRED  — must be .pdf extension
├── file size     MAX 50MB
└── doc_type      REQUIRED  — must select lab_result / prescription / imaging / summary

Wearable Upload
├── file          REQUIRED  — must be .zip or .xml
└── file size     MAX 200MB
```

Error display: all errors shown at once (not one at a time), so user can fix everything in one pass.

---

## 11. Performance Decisions

| Operation | Problem | Solution |
|-----------|---------|----------|
| PDF ingestion | 50-page PDF takes 25s, blocks UI | Background thread + `st.status()` live progress |
| Apple Watch XML parse | export.xml can be 500MB+ → OOM crash | `lxml.iterparse()` stream parse (constant ~50MB RAM) |
| DB client init | Supabase + pgvector clients re-created every Streamlit rerun | `@st.cache_resource` singleton (init once, reuse) |
| RAG search | Repeated identical queries hit DB twice | `@st.cache_data(ttl=300)` on search results |
| BM25 at scale | Loading all chunks into RAM for BM25 | Pre-filter to patient's docs first, then BM25 on ~2k chunks max |

---

## 12. File Structure

```
HeathCareAgent/
├── app.py                          ← Streamlit entry, page routing, session guard
├── pages/
│   ├── 1_login.py                  ← email/password form + Google OAuth button
│   ├── 2_profile.py                ← patient profile form, live BMI, validation errors
│   ├── 3_documents.py              ← PDF upload, progress bar, RAG search bar
│   └── 4_wearable.py               ← Apple Watch upload, KPI dashboard (7-day cards)
├── auth/
│   ├── auth_manager.py             ← Supabase Auth wrapper (login, logout, OAuth flow)
│   └── session_guard.py            ← 30-min inactivity timeout enforcer
├── patient/
│   ├── profile_store.py            ← Supabase CRUD for patients table
│   ├── bmi_calculator.py           ← calculate_bmi(), bmi_category()
│   └── validator.py                ← validate_profile(), validate_upload() → list[str]
├── rag/
│   ├── pdf_ingestor.py             ← upload to Storage + section-aware chunk + embed + pgvector
│   └── retrieval_engine.py         ← pre-filter Supabase → hybrid search → RRF → LLM answer
├── wearable/
│   ├── apple_health_parser.py      ← iterparse export.xml → daily aggregates → Supabase
│   └── mcp_server.py               ← FastMCP server, 6 tools querying wearable_readings
├── db/
│   ├── supabase_client.py          ← @st.cache_resource singleton client + schema init
│   └── audit_logger.py             ← log_action(user_id, action, resource)
├── notes/
│   └── requirement1.md             ← THIS FILE
├── .env.example
├── requirements.txt
└── .gitignore
```

---

## 13. Environment Variables

```bash
# Supabase (replaces SQLite + local file storage + two auth libraries)
SUPABASE_URL=https://<project-id>.supabase.co
SUPABASE_ANON_KEY=eyJhbGciOi...         # safe for server-side use
SUPABASE_SERVICE_ROLE_KEY=eyJhbGciOi... # NEVER in frontend, admin ops only

# Google OAuth (for Sign in with Google)
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
OAUTH_REDIRECT_URI=http://localhost:8501/oauth/callback

# LLM — Nebius AI Studio
NEBIUS_API_KEY=
NEBIUS_BASE_URL=https://api.studio.nebius.ai/v1/
NEBIUS_MODEL=meta-llama/Llama-3.3-70B-Instruct

# App config
SESSION_TIMEOUT_MINUTES=30
MAX_PDF_UPLOADS_PER_USER=50
MAX_PDF_SIZE_MB=50
```

---

## 14. Decisions Superseded (and Why)

| Original Decision | Superseded By | Reason |
|------------------|---------------|--------|
| `streamlit-authenticator` for passwords | Supabase Auth | Two auth libraries = two session models. Supabase Auth handles both email and OAuth in one JWT. |
| `authlib` for Google OAuth | Supabase Auth | Same as above — consolidated into one service. |
| `users.yaml` for credential store | Supabase Auth | File on disk can be committed to git or lost. Supabase Auth is the secure store. |
| SQLite for patient profiles | Supabase PostgreSQL | SQLite is a local file — lost on restart, single-device, not cloud-compatible. |
| ChromaDB local for vectors | Supabase pgvector | ChromaDB on local disk is wiped on any cloud restart. pgvector is in the same cloud DB, survives restarts, inherits RLS. |
| Raw Apple Watch rows (1 row/reading) | Daily aggregates in DB + raw XML in Storage | Raw readings = 3.65M rows/year for 10 users. Hits Supabase free tier. Aggregates = 365 rows/year/user. |
| JSON file for wearable data | Supabase wearable_readings table | JSON file not queryable by date/metric. SQL enables KPI dashboard and trend queries. |

---

## 15. Open Questions for Team

1. **Google OAuth redirect URI for deployment** — what is the production domain? `OAUTH_REDIRECT_URI` must match exactly in Google Cloud Console.
2. **Supabase project region** — default is us-east-1. For a healthcare app, consider closer region for latency.
3. **Report date extraction** — when a patient uploads a PDF, should we try to auto-extract the report date from the document, or always ask the patient to enter it manually?
4. **Wearable re-import** — if a patient uploads a new export.xml that overlaps with existing dates, do we overwrite or skip? Current plan: `UPSERT` on `(user_id, metric_type, date)` unique constraint — overwrites with latest values.

---

## 16. How to Run the App — Full Setup Guide

---

### Part A: Create a Supabase Project

**What is this:** Supabase gives you a free PostgreSQL database + file storage + auth, hosted in the cloud. You create one project per app.

#### Step 1 — Sign up and create a project

1. Go to **[supabase.com](https://supabase.com)** → click **Start your project** (top right)
2. Sign in with GitHub or email
3. You land on the Supabase Dashboard at `app.supabase.com`
4. Click the green **New project** button
5. Fill in the form:
   - **Organization**: your personal org (auto-created from your sign-up)
   - **Project name**: `healthcare-agent` (any name — display only)
   - **Database password**: click **Generate** — save this somewhere safe (your Postgres master password; you won't need it often but can't recover it)
   - **Region**: pick the closest to you (e.g. US East, EU West)
   - **Plan**: Free
6. Click **Create new project**
7. Wait ~1 minute while Supabase provisions the database. A progress bar shows "Setting up your project…"

When done you land on your **Project Dashboard** — showing database size, API usage, and quick links.

**Rename a project:** If Supabase auto-generated an ugly name (e.g. `grumpy-turtle-abc123`), rename it:
- Left sidebar → click the project name at the top → **Settings** (gear icon, bottom of sidebar) → **General** → **Project name** → edit → **Save**
- Renaming does NOT change your Project URL — the URL is based on the project ID, not the display name.

---

#### Step 2 — Run the database schema

1. In the left sidebar, click **SQL Editor** (icon looks like `</>`)
2. Click **+ New query** (top right)
3. Open [db/schema.sql](../db/schema.sql) from this project on your laptop
4. Copy the entire file contents (Cmd+A → Cmd+C)
5. Paste into the Supabase SQL editor
6. Click the green **Run** button (or press Cmd+Enter)
7. You should see: `Success. No rows returned`

**If you see an error:** The most common issue is running the file on a DB that already has these tables. The `DROP POLICY IF EXISTS` lines make it safe to re-run. If you see a pgvector error, make sure `CREATE EXTENSION IF NOT EXISTS vector;` ran first (it's at the top of the file).

---

#### Step 3 — Create Storage buckets

Storage buckets cannot be created via SQL — they must be set up in the Dashboard UI.

1. In the left sidebar, click **Storage** (box icon)
2. Click **New bucket**

**Bucket 1 — health-documents:**
- Name: `health-documents`
- Public bucket: **OFF** (unchecked — private, signed URLs only)
- File size limit: `52428800` (= 50 MB in bytes — type this exact number)
- Allowed MIME types: `application/pdf`
- Click **Save**

**Bucket 2 — wearable-exports:**
- Name: `wearable-exports`
- Public bucket: **OFF**
- File size limit: `209715200` (= 200 MB)
- Allowed MIME types: `application/zip,text/xml,application/xml`
- Click **Save**

**Add Storage policies to each bucket** (so patients can only access their own files):

For `health-documents`:
1. Click the bucket name → click **Policies** tab → **New policy**
2. Choose **For full customization**
3. Policy name: `Users can upload to their own folder`
4. Allowed operation: **INSERT**
5. Policy definition:
   ```sql
   (bucket_id = 'health-documents') AND (auth.uid()::text = (storage.foldername(name))[1])
   ```
6. Click **Review** → **Save policy**
7. Repeat the same steps for **SELECT** operation with the same condition

Repeat both policies for `wearable-exports` (replace `health-documents` with `wearable-exports` in the condition).

---

### Part B: Extract API Keys from Supabase

You need 3 values from Supabase to put in your `.env` file.

#### Step 4 — Find your API keys

1. In the left sidebar, click **Settings** (gear icon at the very bottom)
2. Click **API** in the Settings sub-menu
3. You will see the **Project API** page with these values:

**Value 1 — Project URL**
```
https://<your-project-id>.supabase.co
```
Labeled **Project URL** at the top. Looks like `https://abcdefghijklmn.supabase.co`.

**Value 2 — anon / public key**
```
eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
```
Labeled **anon public** under "Project API keys". This key is safe to use in Streamlit server-side code — it respects Row Level Security (RLS), so patients can only read their own rows.

**Value 3 — service_role key**
```
eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
```
Labeled **service_role** — click **Reveal** to show it. This key bypasses RLS and has full admin access.
> **SECURITY:** Never put the service_role key in frontend/browser code. Never commit it to git. Only used in `db/audit_logger.py` to write audit entries that must not be blocked by RLS.

> **Why two keys?** The anon key is what patient-facing code uses — patients can only access rows where `user_id = auth.uid()`. The service_role key is used only for admin ops (audit log writes). Both keys are JWT tokens; they look similar but encode different permissions.

---

### Part C: Generate the .env File

#### Step 5 — Create your .env from the template

```bash
# Navigate to the HeathCareAgent project folder
cd /Users/swatiaggarwal/Downloads/claude_cowork/vibe_coding/HeathCareAgent

# Copy the template (never edit .env.example directly)
cp .env.example .env
```

Open `.env` in any text editor and fill in the values:

```bash
# ── Supabase ──────────────────────────────────────────────────
SUPABASE_URL=https://abcdefghijklmn.supabase.co        # your Project URL
SUPABASE_ANON_KEY=eyJhbGci...                           # anon public key
SUPABASE_SERVICE_ROLE_KEY=eyJhbGci...                   # service_role key (keep secret)

# ── Nebius AI Studio (LLM for RAG answers) ────────────────────
NEBIUS_API_KEY=<your-nebius-api-key>
NEBIUS_BASE_URL=https://api.studio.nebius.ai/v1/
NEBIUS_MODEL_NAME=meta-llama/Llama-3.3-70B-Instruct

# ── Embedding model (local HuggingFace, no key needed) ────────
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2

# ── App ───────────────────────────────────────────────────────
APP_ENV=development
SESSION_TIMEOUT_MINUTES=30
```

#### Step 6 — Verify the .env loads correctly

```bash
python3 -c "
from dotenv import load_dotenv
import os
load_dotenv()
url = os.getenv('SUPABASE_URL')
anon = os.getenv('SUPABASE_ANON_KEY')
svc = os.getenv('SUPABASE_SERVICE_ROLE_KEY')
print('URL:', url[:30] + '...' if url else 'MISSING')
print('ANON KEY:', anon[:20] + '...' if anon else 'MISSING')
print('SERVICE KEY:', svc[:20] + '...' if svc else 'MISSING')
"
```

Expected output (all three should appear, not MISSING):
```
URL: https://abcdefghijklmn.supabas...
ANON KEY: eyJhbGciOiJIUzI1NiIsI...
SERVICE KEY: eyJhbGciOiJIUzI1NiIsI...
```

#### Step 7 — Verify the Supabase connection

```bash
python3 -c "
from dotenv import load_dotenv
load_dotenv()
from db.supabase_client import get_client
sb = get_client()
result = sb.table('patients').select('count', count='exact').execute()
print('Connected! Patients table row count:', result.count)
"
```

Expected output: `Connected! Patients table row count: 0`

---

### Part D: Install Dependencies and Run

#### Step 8 — Install Python dependencies

```bash
# Create a virtual environment (recommended — keeps this project's packages isolated)
python3 -m venv .venv
source .venv/bin/activate          # macOS/Linux
# .venv\Scripts\activate           # Windows

# Install all dependencies
pip install -r requirements.txt
```

> **Note:** `sentence-transformers` downloads the embedding model (~90 MB) on first run. This is a one-time download cached in `~/.cache/huggingface/`.

#### Step 9 — Run tests (verify everything works before launch)

```bash
python -m pytest tests/ -v
```

Expected output:
```
tests/test_bmi_calculator.py         22 passed
tests/test_validator.py              31 passed
tests/test_apple_health_parser.py    20 passed
tests/test_profile_store.py          10 passed
========================= 83 passed in 0.14s =========================
```

If tests fail, check `pip install supabase` completed without errors.

#### Step 10 — Launch the app

```bash
streamlit run app.py
# Opens at http://localhost:8501
```

The first page is the login page. Create an account → fill in your profile → start uploading documents.

#### Step 11 — After first batch of PDF uploads

Run in **Supabase Dashboard → SQL Editor** to update planner statistics so the vector index engages:
```sql
VACUUM ANALYZE document_chunks;
```

This is a one-time step after importing your first 10+ documents. Without it, PostgreSQL uses a sequential scan instead of the IVFFlat index (correct behavior but slower).

---

## 19. Git Setup & Push to GitHub

**Context:** The `HeathCareAgent` folder is inside a larger git repo at `vibe_coding/`. You should create a dedicated GitHub repository for HeathCareAgent to keep it clean and separate.

### Step 1 — Create a new GitHub repository

1. Go to **github.com** → click **+** (top right) → **New repository**
2. Fill in:
   - **Repository name**: `HeathCareAgent` (or `healthcare-agent`)
   - **Description**: Patient onboarding & health data collection agent
   - **Visibility**: Private (health data — keep private)
   - **Initialize this repository with**: leave all checkboxes UNCHECKED (we'll push existing code)
3. Click **Create repository**
4. GitHub shows you the repository URL, e.g.:
   ```
   https://github.com/erswatiaggarwal/HeathCareAgent.git
   ```
   Copy this URL.

---

### Step 2 — Initialize git in the HeathCareAgent folder

```bash
cd /Users/swatiaggarwal/Downloads/claude_cowork/vibe_coding/HeathCareAgent

# Initialize a new git repo (this is separate from the parent vibe_coding repo)
git init

# Set your identity (only needed once per machine — skip if already set)
git config user.name "Swati Aggarwal"
git config user.email "erswatiaggarwal@gmail.com"
```

---

### Step 3 — Verify .gitignore is in place

The `.gitignore` file already excludes sensitive and generated files. Confirm it exists:

```bash
cat .gitignore
```

You should see entries including:
```
.env                  ← API keys — NEVER commit this
__pycache__/
*.pyc
.venv/
chroma_db/
*.log
```

> **Critical:** If `.env` is NOT in `.gitignore`, run `echo ".env" >> .gitignore` before doing anything else. Committing API keys to GitHub is a security incident.

---

### Step 4 — Stage and commit all files

```bash
# Check what files will be staged (review before adding)
git status

# Add all project files (but NOT .env — it's gitignored)
git add .

# Verify .env is NOT staged
git status
# You should NOT see .env in the list. If you do, run:
# git rm --cached .env

# Create the first commit
git commit -m "Add Requirement 1: Patient onboarding & data collection

- Supabase Auth (email/password + Google OAuth)
- Patient profile form with BMI auto-calculation
- Health PDF upload with section-aware RAG (pgvector)
- Apple Watch data import via MCP server (6 tools)
- Full test suite: 83 tests passing
- Schema v1.1 with RLS, indexes, audit log"
```

---

### Step 5 — Connect to GitHub and push

```bash
# Add the GitHub remote (paste your URL from Step 1)
git remote add origin https://github.com/erswatiaggarwal/HeathCareAgent.git

# Rename the default branch to main (GitHub standard)
git branch -M main

# Push to GitHub
git push -u origin main
```

GitHub will ask for your credentials:
- **Username**: your GitHub username (`erswatiaggarwal`)
- **Password**: use a **Personal Access Token** (not your GitHub password — GitHub disabled password auth for git in 2021)

**How to get a Personal Access Token:**
1. GitHub → top right avatar → **Settings** → **Developer settings** (bottom left) → **Personal access tokens** → **Tokens (classic)**
2. Click **Generate new token (classic)**
3. Note: `HeathCareAgent git push`
4. Expiration: 90 days
5. Scopes: check **repo** (full control of private repositories)
6. Click **Generate token** → copy the token (starts with `ghp_...`)
7. Use this token as your "password" when git asks

After pushing, refresh your GitHub repo page — you should see all the files.

---

### Step 6 — Verify .env was NOT pushed

```bash
# Check what's on GitHub (via git log)
git log --oneline

# Confirm .env is not tracked
git ls-files | grep .env
# Should return nothing — .env is not tracked
```

Also check on GitHub web: go to your repo → look through the files — `.env` should NOT appear. Only `.env.example` (the safe template with no real keys) should be there.

---

### Ongoing workflow — committing future changes

```bash
# After making changes, see what changed
git status
git diff

# Stage specific files (prefer this over git add .)
git add db/schema.sql pages/3_documents.py

# Commit with a descriptive message
git commit -m "Fix: add WITH CHECK to RLS policies for INSERT protection"

# Push to GitHub
git push
```

---

## 17. Principal DB Architect Review (schema.sql v1.1)

**Review date:** 2026-07-03  
**Reviewer:** Principal Architect  
**Schema version reviewed:** v1.0 → issues found → fixed in v1.1

### Issues Found and Fixed

| # | Severity | Issue | Fix Applied |
|---|----------|-------|-------------|
| 1 | **Critical** | RLS `FOR ALL` without `WITH CHECK` — any authenticated user could INSERT a row with another patient's `user_id`. `USING` only gates SELECT/UPDATE/DELETE; INSERT is ungated without `WITH CHECK`. | Added `WITH CHECK (user_id = auth.uid())` to all 4 policies |
| 2 | **High** | `embedding vector(384)` nullable — a NULL embedding stores silently, returns 0-similarity in every search, and wastes storage without any error | Changed to `NOT NULL` |
| 3 | **High** | No CHECK constraints on `height_cm`, `weight_kg`, `doc_type`, `metric_type` — app-layer validation can be bypassed by direct API calls | Added `CONSTRAINT` CHECK on all four columns |
| 4 | **Medium** | `patients.date_of_birth TEXT` — TEXT allows invalid values like "1990-13-45". `documents.report_date TEXT` — same issue. Both used in date-comparison queries | Changed both to `DATE` type. PostgreSQL auto-converts ISO strings on insert. |
| 5 | **Medium** | Missing index on `documents(user_id)` — every document query scopes by user; full table scan on every page load | Added `idx_documents_user_id` |
| 6 | **Medium** | Missing index on `audit_log(user_id, timestamp)` and `(action, timestamp)` — abuse detection queries are full scans | Added both indexes |
| 7 | **Medium** | Missing index on `document_chunks(user_id, doc_id)` — bulk deletes (when document removed) scan full chunks table | Added `idx_chunks_user_doc` |
| 8 | **Low** | No `updated_at` trigger on `patients` — direct DB updates leave `updated_at` stale | Added `set_updated_at()` trigger |
| 9 | **Low** | Supabase Storage bucket creation not documented in schema | Added as comments in schema section 5 |
| 10 | **Info** | IVFFlat `lists=100` requires ≥300 vectors to engage (≥3× lists). Fresh project falls back to seq scan — correct but surprising | Documented as comment next to index definition |

### What Was Already Good

| Aspect | Assessment |
|--------|-----------|
| CASCADE deletes | Correctly chained: `patients → documents → document_chunks` via FK CASCADE. Deleting one patient row cleans up everything. |
| UNIQUE on wearable_readings | `(user_id, metric_type, date)` enables safe UPSERT — re-importing same export is idempotent |
| audit_log without RLS | Intentional. Users must not be able to read, modify, or delete their own audit entries. Service role key required to write. |
| Defence-in-depth on match_documents | Both RLS (`USING user_id = auth.uid()`) and WHERE clause (`user_id = match_user_id`) protect against cross-patient leaks independently |
| gen_random_uuid() for chunk IDs | Correct — client cannot predict or collide chunk IDs |
| IVFFlat cosine ops | Correct operator class for all-MiniLM-L6-v2 embeddings (cosine similarity model) |

### Schema Design Decisions (Rationale)

**Why `user_id TEXT` not `UUID`?**
Supabase Auth returns UIDs as strings in Python. Using TEXT avoids type-cast errors throughout the application layer. PostgreSQL stores TEXT efficiently. Consistent with supabase-py SDK behaviour.

**Why daily aggregates in `wearable_readings` and not raw readings?**
Apple Watch generates 1000+ readings/day. For 10 users over 1 year = 3.65 million rows. Supabase free tier is 500 MB. Daily aggregates reduce to 365 rows/user/year. Raw export XML is kept in Supabase Storage for future deep analysis without DB cost.

**Why IVFFlat and not HNSW?**
IVFFlat is stable and well-understood. HNSW (pgvector 0.5.0+) has better recall at the cost of higher build time and memory. Recommended migration path: switch to HNSW when any patient's chunk count exceeds 10,000.

**Why pgvector instead of a dedicated vector DB (Pinecone, ChromaDB)?**
Consolidation into one service (Supabase) means one RLS policy covers both structured data and vectors. ChromaDB local is wiped on cloud restarts. Pinecone requires an API key and costs money. pgvector is free, cloud-persisted, and inherits all PostgreSQL security guarantees.

**Why `report_date DATE` nullable?**
Not all uploaded documents have a readable date. Making it NOT NULL would force patients to enter a date for every upload, degrading UX. NULL is explicitly handled in the retrieval pre-filter: `(filter_doc_type IS NULL OR ...)`.

---

## 18. File Index (All Files Created for Requirement 1)

```
HeathCareAgent/
├── app.py                           Main entry — routing + session re-hydration
├── pages/
│   ├── 1_login.py                   Login page (email/password + Google OAuth)
│   ├── 2_profile.py                 Patient profile form (BMI auto-calc, validation)
│   ├── 3_documents.py               PDF upload + RAG search (split-panel layout)
│   └── 4_wearable.py                Apple Watch import + 7-day KPI dashboard
├── auth/
│   ├── auth_manager.py              Supabase Auth wrapper (sign-in, sign-up, OAuth, session)
│   └── session_guard.py             30-min inactivity timeout enforcer
├── db/
│   ├── schema.sql                   Full PostgreSQL schema (v1.1 — run in Supabase SQL Editor)
│   ├── supabase_client.py           lru_cache singleton Supabase client
│   └── audit_logger.py              Writes to audit_log via service role key
├── patient/
│   ├── bmi_calculator.py            Pure functions: calculate_bmi(), bmi_category(), bmi_color()
│   ├── validator.py                 validate_profile(), validate_pdf_upload(), validate_wearable_upload()
│   └── profile_store.py             Supabase CRUD: save_profile(), load_profile(), profile_exists()
├── rag/
│   ├── pdf_ingestor.py              Upload → extract → section-aware chunk → embed → pgvector
│   └── retrieval_engine.py          Pre-filter → hybrid (semantic + BM25) → RRF → LLM answer
├── wearable/
│   ├── apple_health_parser.py       lxml iterparse export.xml → daily aggregates → Supabase
│   └── mcp_server.py                FastMCP server (6 tools: steps, HR, sleep, calories, SpO2, HRV)
├── tests/
│   ├── conftest.py                  sys.path setup for pytest
│   ├── fixtures/
│   │   └── sample_export.xml        Apple Health XML test fixture (7 metrics, 3 days)
│   ├── test_bmi_calculator.py       22 tests — pure math, no deps
│   ├── test_validator.py            31 tests — pure logic, no deps
│   ├── test_apple_health_parser.py  20 tests — XML parsing with fixture
│   └── test_profile_store.py        10 tests — mocked Supabase client
├── notes/
│   └── requirement1.md              THIS FILE — full architecture decisions + DB review
├── requirements.txt                 All Python dependencies
├── .env.example                     Environment variable template
└── .gitignore                       Excludes .env, __pycache__, chroma_db
```

**Test results (verified before handoff):**
```
83 passed in 0.14s
- test_bmi_calculator.py  : 22/22 passed
- test_validator.py       : 31/31 passed
- test_apple_health_parser: 20/20 passed
- test_profile_store.py   : 10/10 passed
```

---

## 20. End-to-End Testing Guide

### Sample Data Files

Two sample data files are provided in `tests/fixtures/` for manual end-to-end testing.

#### File 1 — Health Lab Report PDF
**Path:** `tests/fixtures/sample_lab_report.pdf`
**Generate:** `python tests/fixtures/create_sample_pdf.py` (run once)

What's in it:

| Section | Key Values |
|---------|-----------|
| CBC | Hemoglobin 11.8 g/dL (L), MCH 26.5 pg (L) — mild anemia pattern |
| CMP | Glucose 102 mg/dL (H) — borderline high |
| Lipid Panel | Total Cholesterol 214 mg/dL (H), LDL 138 mg/dL (H) |
| Thyroid | TSH 3.2 uIU/mL — normal |
| Diabetes Markers | HbA1c 5.9% (H) — prediabetes range |
| Vitamins | Vitamin D 22 ng/mL (L), TIBC elevated (H), Transferrin Sat 19% (L) |
| Assessment | Prediabetes + mild iron deficiency anemia + Vitamin D insufficiency |

#### File 2 — Apple Watch Wearable XML
**Path:** `tests/fixtures/sample_export.xml`
**Already committed** — no generation step needed.

What's in it:

| Metric | Values |
|--------|--------|
| Steps | Day 1: 8,432 (two sources), Day 2: 9,874, Day 3: 12,031 |
| Heart Rate | Day 1: 68 / 72 / 85 bpm → avg 75 bpm |
| Blood Oxygen | Day 1: 97%, Day 2: 98% |
| Sleep | Day 1: 22:30 → 06:30 = 8 hours |
| HRV | Day 1: 42.5 ms |
| Calories | Day 1: 320.5 kcal active |

---

### Step-by-Step Test Walkthrough

#### Step 1 — Launch the app
```bash
cd /Users/swatiaggarwal/Downloads/claude_cowork/vibe_coding/HeathCareAgent
source .venv/bin/activate
streamlit run app.py
# Opens at http://localhost:8501
```

#### Step 2 — Create an account
1. On the login page → click **Create Account** tab
2. Enter:
   - Email: `testpatient@example.com`
   - Password: `Test@12345`
   - Full name: `Jane Smith`
3. Click **Create Account**
4. Check your email for a confirmation link (Supabase sends a verification email — click it before logging in)

#### Step 3 — Fill in patient profile
Navigate to **Profile** and enter:

| Field | Value |
|-------|-------|
| Full Name | Jane Smith |
| Date of Birth | 1990-06-15 |
| Gender | Female |
| Height | 165 cm |
| Weight | 65 kg |
| Blood Type | A+ (optional) |

BMI should auto-calculate to **23.9** (Normal weight) as you type height/weight.
Click **Save Profile** → green success banner.

**Validation tests to try:**
- Leave Name blank → should show: *"Full name is required"*
- Enter height = 30 → should show: *"Height must be between 50 and 250 cm"*
- Enter DOB = future date → should show: *"Date of birth must be in the past"*

#### Step 4 — Upload the lab report PDF
1. Navigate to **Documents**
2. Click **Browse files** → select `tests/fixtures/sample_lab_report.pdf`
3. Set **Document Type** = `Lab Result`
4. Set **Report Date** = `2026-07-03`
5. Click **Upload & Ingest**
6. Watch the progress bar: Uploading → Extracting text → Chunking → Embedding → Saving

Expected result: *"Ingestion complete — X chunks stored"*

#### Step 5 — Query the RAG system
In the **Search Documents** panel on the right, try these queries:

| Query | Expected Answer |
|-------|----------------|
| What is my LDL cholesterol? | 138 mg/dL (flagged High; optimal < 100) |
| Do I have any vitamin deficiencies? | Vitamin D 22 ng/mL (Low); iron borderline low |
| What is my HbA1c result? | 5.9% — prediabetes range (5.7–6.4%) |
| Is my blood sugar normal? | Glucose 102 mg/dL (slightly above 70–99 range) |
| What were the doctor recommendations? | Mediterranean diet, Vitamin D3, iron-rich foods, retest in 3 months |
| Do I have anemia? | Mild iron-deficiency anemia pattern — low hemoglobin + low MCH + low transferrin |

#### Step 6 — Upload Apple Watch data
1. Navigate to **Wearable**
2. Click **Browse files** → select `tests/fixtures/sample_export.xml`
3. Click **Import Data**

Expected KPI dashboard:

| KPI Card | Value |
|----------|-------|
| Steps (avg) | ~10,112 steps/day |
| Heart Rate | avg 75 bpm |
| Blood Oxygen | 97.5% |
| Sleep | ~8 hrs |
| HRV | 42.5 ms |
| Calories | 320.5 kcal |

#### Step 7 — Run automated setup verification
```bash
jupyter notebook notebooks/verify_setup.ipynb
```
Run all cells top to bottom — every cell should show PASS. See Section 16 Part A–D for full setup guide.

---

### Automated Test Suite
```bash
python -m pytest tests/ -v
# Expected: 83 passed
```

| Test File | Count | What It Covers |
|-----------|-------|---------------|
| `test_bmi_calculator.py` | 22 | BMI math, WHO categories, edge cases (min/max height/weight) |
| `test_validator.py` | 31 | All form validation: required fields, ranges, date formats, file types |
| `test_apple_health_parser.py` | 20 | XML parsing, daily aggregation, blood oxygen conversion, sleep duration |
| `test_profile_store.py` | 10 | Supabase CRUD: save/load/exists/delete (mocked client) |

---

### Known Behaviours (Not Bugs)

| Behaviour | Reason |
|-----------|--------|
| RAG returns no results on first upload | IVFFlat index needs ≥300 vectors to engage. Run `VACUUM ANALYZE document_chunks;` in Supabase SQL Editor after first 10+ documents. Falls back to sequential scan — results still correct, just slightly slower. |
| `sentence-transformers` slow on first run | Downloads ~90 MB embedding model to `~/.cache/huggingface/` on first use. Subsequent runs are instant. |
| Confirmation email required after signup | Supabase Auth sends email verification by default. Check spam folder if not received. Can be disabled in Supabase Dashboard → Auth → Settings → Email confirmations. |
| Google OAuth not working locally | Requires `GOOGLE_CLIENT_ID` + `GOOGLE_CLIENT_SECRET` in `.env` and a configured OAuth app in Google Cloud Console. Skip for local testing — email/password login works without it. |
