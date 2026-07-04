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

## 16. How to Run the App (Setup Checklist)

### Step 1 — Supabase project
1. Go to [supabase.com](https://supabase.com) → New project (free tier)
2. Note your **Project URL** and **Anon Key** from Settings → API
3. Open **SQL Editor** → paste the entire contents of `db/schema.sql` → Run

### Step 2 — Supabase Storage buckets (manual — cannot be done via SQL)
Create two private buckets in Supabase Dashboard → Storage → New bucket:

| Bucket name | Public | Max file size | Allowed MIME types |
|-------------|--------|---------------|-------------------|
| `health-documents` | No | 50 MB | `application/pdf` |
| `wearable-exports` | No | 200 MB | `application/zip, text/xml` |

For each bucket, add Storage policies:
- **INSERT**: `(auth.uid()::text = (storage.foldername(name))[1])`
- **SELECT**: `(auth.uid()::text = (storage.foldername(name))[1])`

### Step 3 — Environment variables
```bash
cp .env.example .env
# Fill in:
# SUPABASE_URL=https://<your-project>.supabase.co
# SUPABASE_ANON_KEY=<from Settings → API>
# SUPABASE_SERVICE_ROLE_KEY=<from Settings → API>
# NEBIUS_API_KEY=<your Nebius key>
```

### Step 4 — Install dependencies
```bash
pip install -r requirements.txt
```

### Step 5 — Run tests (should all pass before first launch)
```bash
python -m pytest tests/ -v
# Expected: 83 passed
```

### Step 6 — Launch
```bash
streamlit run app.py
# Opens at http://localhost:8501
```

### Step 7 — After first batch of PDF uploads
Run in Supabase SQL Editor to update planner stats for IVFFlat index:
```sql
VACUUM ANALYZE document_chunks;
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
