-- HeathCareAgent — Supabase Schema  v1.5
-- Run this entire file in: Supabase Dashboard → SQL Editor → Run
-- Order: extensions → tables → indexes → triggers → RLS → functions → storage
--
-- CHANGELOG v1.5:
--   ADDED: clinical_domains TEXT[] and is_table BOOL as direct columns on document_chunks.
--          clinical_domains is classified at ingest time by keyword matching — no LLM needed.
--          GIN index on clinical_domains turns each domain fetch into a set-containment
--          lookup instead of a full-text scan.  is_table promoted from metadata JSONB so
--          ORDER BY is_table DESC (table chunks first) can use a plain B-tree index.
--          Together these eliminate Python-side _filter_chunks scanning 300+ rows × 12
--          times; regex now runs over ~5-10 domain-relevant chunks per marker group.
--
-- CHANGELOG v1.4:
--   ADDED: doc_type and report_date as direct columns on document_chunks.
--          Previously buried in metadata JSONB — JSONB expression filters cannot use
--          B-tree indexes, forcing a full table scan on every clinical analysis fetch.
--          Direct columns allow a composite index (user_id, doc_type, report_date DESC)
--          so the clinical agent fetches only lab_result chunks in one indexed query.
--          match_documents() updated to filter on the direct column (10-100× faster
--          for patients with large document histories).
--
-- CHANGELOG v1.3:
--   ADDED: provider_name, provider_phone, provider_email, provider_scheduling_url
--          columns to patients table (Requirement 5 — Primary Care Navigation)
--   NOTE:  Existing v1.2 databases: run the ALTER TABLE block at the bottom of
--          this file (search for "v1.3 migrations") to add the new columns.
--
-- CHANGELOG v1.2:
--   FIXED:  RLS policies cast auth.uid()::text — user_id is TEXT, auth.uid() returns UUID
--           PostgreSQL error 42883 (operator does not exist: text = uuid) without this cast
--
-- CHANGELOG v1.1 (Principal DB Architect review):
--   FIXED:  RLS FOR ALL policies missing WITH CHECK (critical — INSERT bypass)
--   FIXED:  embedding vector(384) now NOT NULL (NULL silently breaks similarity search)
--   FIXED:  Added CHECK constraints on height_cm, weight_kg, doc_type, metric_type
--   FIXED:  date_of_birth and report_date changed TEXT → DATE (prevents invalid dates)
--   ADDED:  Missing indexes on documents(user_id), audit_log, document_chunks
--   ADDED:  updated_at auto-update trigger on patients table
--   ADDED:  Supabase Storage bucket creation instructions
--   NOTED:  IVFFlat lists=100 requires ≥300 vectors to engage; falls back to seq scan below that

-- ── 1. Extensions ──────────────────────────────────────────────────────────────
-- pgvector: stores and searches 384-dim embeddings in the same DB as patient data.
-- Keeps vectors under the same RLS policy — no separate vector-store access control needed.
CREATE EXTENSION IF NOT EXISTS vector;


-- ── 2. Tables ─────────────────────────────────────────────────────────────────

-- ── 2a. patients ──────────────────────────────────────────────────────────────
-- One row per registered patient.
-- user_id = Supabase Auth uid() — TEXT because Supabase Auth returns UUIDs as strings.
-- date_of_birth is DATE (not TEXT) so the DB rejects invalid dates like "1990-13-45".
CREATE TABLE IF NOT EXISTS patients (
    user_id           TEXT        PRIMARY KEY,
    name              TEXT        NOT NULL,
    date_of_birth     DATE        NOT NULL,     -- was TEXT in v1.0; DATE rejects invalid values
    gender            TEXT        NOT NULL,
    height_cm         REAL        NOT NULL,
    weight_kg         REAL        NOT NULL,
    bmi               REAL,                     -- always calculated server-side, never user-entered
    blood_type         TEXT,
    emergency_contact  TEXT,
    notification_email TEXT,   -- email for sending reports; separate from login email
    -- Primary care provider (Req 5 — all optional)
    provider_name            TEXT,
    provider_phone           TEXT,
    provider_email           TEXT,
    provider_scheduling_url  TEXT,
    created_at         TIMESTAMPTZ DEFAULT NOW(),
    updated_at         TIMESTAMPTZ DEFAULT NOW(),

    -- DB-level range guards. Two-layer defence: app validates first, DB catches bypasses.
    CONSTRAINT patients_height_check   CHECK (height_cm BETWEEN 50  AND 250),
    CONSTRAINT patients_weight_check   CHECK (weight_kg BETWEEN 1   AND 300),
    CONSTRAINT patients_bmi_check      CHECK (bmi IS NULL OR (bmi BETWEEN 5 AND 100)),
    CONSTRAINT patients_gender_check   CHECK (gender IN (
        'Male', 'Female', 'Non-binary', 'Prefer not to say'
    )),
    CONSTRAINT patients_email_check    CHECK (
        notification_email IS NULL OR
        notification_email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'
    )
);

-- Auto-update updated_at on every row change.
-- Without this, any direct SQL update (migration, admin fix) leaves updated_at stale.
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS patients_updated_at ON patients;
CREATE TRIGGER patients_updated_at
    BEFORE UPDATE ON patients
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- ── 2b. documents ─────────────────────────────────────────────────────────────
-- Index of every uploaded health PDF.
-- storage_path points to the raw file in Supabase Storage bucket "health-documents".
-- Raw file kept so chunking strategy can change without patient re-uploading.
-- report_date is DATE so date-range filters in retrieval are accurate and efficient.
CREATE TABLE IF NOT EXISTS documents (
    doc_id        TEXT        PRIMARY KEY,
    user_id       TEXT        NOT NULL REFERENCES patients(user_id) ON DELETE CASCADE,
    filename      TEXT        NOT NULL,
    storage_path  TEXT        NOT NULL,  -- health-documents/{user_id}/{doc_id}_{filename}
    doc_type      TEXT        NOT NULL,  -- enforced by CHECK below
    upload_date   TIMESTAMPTZ DEFAULT NOW(),
    report_date   DATE,                  -- was TEXT in v1.0; DATE enables proper date arithmetic
    chunk_count   INT         DEFAULT 0,

    CONSTRAINT documents_doc_type_check CHECK (doc_type IN (
        'lab_result', 'prescription', 'imaging', 'summary', 'other'
    ))
);

-- Every documents query is scoped to a user — without this index it's a full table scan.
CREATE INDEX IF NOT EXISTS idx_documents_user_id
    ON documents (user_id);

-- Supports date-range filtering in the retrieval engine pre-filter step.
CREATE INDEX IF NOT EXISTS idx_documents_user_report_date
    ON documents (user_id, report_date);


-- ── 2c. wearable_readings ─────────────────────────────────────────────────────
-- Daily aggregate readings from Apple Watch export.
-- Storing raw readings (1000+/day) would exhaust Supabase free tier (500 MB).
-- Daily aggregates = 1000× row reduction while preserving all KPI and trend queries.
-- Raw export XML archived in Supabase Storage for any future deep-analysis needs.
CREATE TABLE IF NOT EXISTS wearable_readings (
    id           BIGSERIAL   PRIMARY KEY,
    user_id      TEXT        NOT NULL REFERENCES patients(user_id) ON DELETE CASCADE,
    metric_type  TEXT        NOT NULL,
    date         DATE        NOT NULL,
    value_avg    REAL,
    value_min    REAL,
    value_max    REAL,
    value_sum    REAL,        -- meaningful for steps/calories (cumulative); NULL for rate metrics
    unit         TEXT,
    source_name  TEXT,        -- e.g. "Swati's Apple Watch"

    UNIQUE (user_id, metric_type, date),   -- safe UPSERT: re-importing same export overwrites

    CONSTRAINT wearable_metric_type_check CHECK (metric_type IN (
        'steps', 'heart_rate', 'sleep', 'calories', 'exercise_minutes',
        'blood_oxygen', 'hrv', 'resting_heart_rate', 'blood_glucose',
        'weight_kg', 'height_m'
    ))
);

-- Composite index aligns with the most common query pattern:
-- "give me metric X for user Y between dates A and B"
CREATE INDEX IF NOT EXISTS idx_wearable_user_metric_date
    ON wearable_readings (user_id, metric_type, date);


-- ── 2d. document_chunks ───────────────────────────────────────────────────────
-- PDF text chunks + 384-dim embeddings for RAG retrieval.
-- Stored in same DB as patient data so one RLS policy covers both.
-- embedding NOT NULL: a chunk with NULL embedding silently returns 0-similarity
-- in every search and wastes storage — fail loudly at insert instead.
-- doc_type + report_date are direct columns (not just metadata JSONB) so the
-- planner can use the composite B-tree index below — JSONB expression filters
-- cannot be indexed with B-tree and force a full table scan.
CREATE TABLE IF NOT EXISTS document_chunks (
    id               UUID        DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id          TEXT        NOT NULL,
    doc_id           TEXT        NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    content          TEXT        NOT NULL,
    embedding        vector(384) NOT NULL,
    doc_type         TEXT,       -- v1.4: promoted from metadata — B-tree indexed
    report_date      DATE,       -- v1.4: promoted from metadata — B-tree indexed
    clinical_domains TEXT[],     -- v1.5: ['lipids','thyroid','metabolic','vitamins_bp'] — GIN indexed
    is_table         BOOL,       -- v1.5: promoted from metadata — table chunks ordered first
    metadata         JSONB,      -- {section, page_number, filename} — backwards compat
    created_at       TIMESTAMPTZ DEFAULT NOW()
);

-- IVFFlat for approximate nearest-neighbour search.
-- NOTE: IVFFlat with lists=100 requires ≥300 vectors to engage (≥3× lists).
--       Below 300 vectors the query planner uses a sequential scan instead — this is
--       correct behaviour and not a bug. Increase lists when collection exceeds 100k vectors.
-- Alternative: HNSW (added in pgvector 0.5.0) has better recall at the cost of higher
--   build time. Switch to HNSW when >10k chunks per patient:
--   CREATE INDEX ... USING hnsw (embedding vector_cosine_ops) WITH (m=16, ef_construction=64);
CREATE INDEX IF NOT EXISTS idx_chunks_embedding
    ON document_chunks USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

-- Supports efficient bulk-delete when a document is removed (CASCADE handles child rows,
-- but this index helps the planner find them without scanning all chunks).
CREATE INDEX IF NOT EXISTS idx_chunks_user_doc
    ON document_chunks (user_id, doc_id);

-- Clinical agent fetch: WHERE user_id = ? AND doc_type = 'lab_result' ORDER BY report_date DESC
-- This index makes that query O(log n) instead of O(n) regardless of document history size.
CREATE INDEX IF NOT EXISTS idx_chunks_user_type_date
    ON document_chunks (user_id, doc_type, report_date DESC NULLS LAST);

-- Domain containment filter: WHERE clinical_domains @> ARRAY['lipids']
-- GIN is required for array containment (@>) — B-tree does not support it.
CREATE INDEX IF NOT EXISTS idx_chunks_clinical_domains
    ON document_chunks USING GIN (clinical_domains);

-- Table-first ordering within a domain result set.
CREATE INDEX IF NOT EXISTS idx_chunks_is_table
    ON document_chunks (user_id, is_table DESC NULLS LAST);


-- ── 2e. audit_log ─────────────────────────────────────────────────────────────
-- Append-only record of every sensitive action.
-- Intentionally NO RLS — patients must not be able to read, modify, or delete audit entries.
-- Written via SUPABASE_SERVICE_ROLE_KEY only (see db/audit_logger.py).
-- ip_hash = SHA-256 of client IP — enables abuse detection without storing raw IPs.
CREATE TABLE IF NOT EXISTS audit_log (
    id        BIGSERIAL   PRIMARY KEY,
    user_id   TEXT,                    -- NULL for pre-auth events (e.g. failed login)
    action    TEXT        NOT NULL,    -- LOGIN | LOGOUT | PROFILE_VIEW | PDF_UPLOAD | RAG_QUERY | WEARABLE_UPLOAD
    resource  TEXT,                    -- truncated to 500 chars in audit_logger.py
    timestamp TIMESTAMPTZ DEFAULT NOW(),
    ip_hash   TEXT
);

-- Supports: "show me all actions by user X in the last 30 days"
CREATE INDEX IF NOT EXISTS idx_audit_user_timestamp
    ON audit_log (user_id, timestamp DESC);

-- Supports: "show me all LOGIN events in the last hour" (abuse detection)
CREATE INDEX IF NOT EXISTS idx_audit_action_timestamp
    ON audit_log (action, timestamp DESC);


-- ── 3. Row Level Security ─────────────────────────────────────────────────────
-- Strategy: default-deny. Enable RLS, then add explicit per-operation ALLOW policies.
-- Both USING and WITH CHECK are required:
--   USING     = filter rows for SELECT, UPDATE, DELETE (hides non-matching rows)
--   WITH CHECK = validates rows for INSERT, UPDATE (rejects wrong user_id on write)
-- Without WITH CHECK, an authenticated user can INSERT a row with another patient's
-- user_id — they can't READ it back (USING blocks that) but the row exists in the DB.

ALTER TABLE patients          ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents         ENABLE ROW LEVEL SECURITY;
ALTER TABLE wearable_readings ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_chunks   ENABLE ROW LEVEL SECURITY;
-- audit_log: no RLS — service role only (enforced by using service_role key in audit_logger.py)

-- DROP first to allow re-running this script idempotently
DROP POLICY IF EXISTS "patients_own_rows"  ON patients;
DROP POLICY IF EXISTS "documents_own_rows" ON documents;
DROP POLICY IF EXISTS "wearable_own_rows"  ON wearable_readings;
DROP POLICY IF EXISTS "chunks_own_rows"    ON document_chunks;

-- v1.2 FIX: cast auth.uid() to TEXT — user_id is TEXT, auth.uid() returns UUID.
-- PostgreSQL won't implicitly compare TEXT = UUID (error 42883).
CREATE POLICY "patients_own_rows"
    ON patients FOR ALL
    USING     (user_id = auth.uid()::text)
    WITH CHECK (user_id = auth.uid()::text);

CREATE POLICY "documents_own_rows"
    ON documents FOR ALL
    USING     (user_id = auth.uid()::text)
    WITH CHECK (user_id = auth.uid()::text);

CREATE POLICY "wearable_own_rows"
    ON wearable_readings FOR ALL
    USING     (user_id = auth.uid()::text)
    WITH CHECK (user_id = auth.uid()::text);

CREATE POLICY "chunks_own_rows"
    ON document_chunks FOR ALL
    USING     (user_id = auth.uid()::text)
    WITH CHECK (user_id = auth.uid()::text);


-- ── 4. Vector similarity search function ──────────────────────────────────────
-- Called from Python: supabase.rpc("match_documents", {...})
-- Pre-filters by user_id + optional doc_type inside SQL — faster than fetching
-- all chunks in Python and filtering there.
-- Defense-in-depth: both RLS (via auth.uid()) and the WHERE user_id = match_user_id
-- guard against cross-patient data leaks. Either check alone would be sufficient;
-- both together mean a bug in one layer is caught by the other.
CREATE OR REPLACE FUNCTION match_documents(
    query_embedding  vector(384),
    match_user_id    TEXT,
    match_threshold  FLOAT    DEFAULT 0.35,
    match_count      INT      DEFAULT 5,
    filter_doc_type  TEXT     DEFAULT NULL,
    filter_doc_id    TEXT     DEFAULT NULL
)
RETURNS TABLE (
    id         UUID,
    doc_id     TEXT,
    content    TEXT,
    metadata   JSONB,
    similarity FLOAT
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT
        dc.id,
        dc.doc_id,
        dc.content,
        dc.metadata,
        -- cosine similarity = 1 - cosine distance.
        -- <=> is the pgvector cosine distance operator (0=identical, 2=opposite).
        -- Threshold 0.35 is tuned for all-MiniLM-L6-v2 on clinical text.
        (1 - (dc.embedding <=> query_embedding))::FLOAT AS similarity
    FROM document_chunks dc
    WHERE dc.user_id = match_user_id
      -- Direct column filter (uses idx_chunks_user_type_date B-tree index).
      -- Falls back to JSONB expression for rows ingested before v1.4 migration.
      AND (filter_doc_type IS NULL
           OR dc.doc_type = filter_doc_type
           OR (dc.doc_type IS NULL AND dc.metadata->>'doc_type' = filter_doc_type))
      AND (filter_doc_id   IS NULL OR dc.doc_id = filter_doc_id)
      AND (1 - (dc.embedding <=> query_embedding)) > match_threshold
    ORDER BY dc.embedding <=> query_embedding   -- ASC = closest first
    LIMIT match_count;
END;
$$;


-- ── 5. Supabase Storage buckets ───────────────────────────────────────────────
-- Storage buckets cannot be created via SQL in Supabase — create manually:
--
-- Supabase Dashboard → Storage → New bucket
--
--   Bucket name:  health-documents
--   Public:       NO  (private — signed URLs only)
--   File size:    52428800  (50 MB)
--   MIME types:   application/pdf
--
--   Bucket name:  wearable-exports
--   Public:       NO
--   File size:    209715200 (200 MB)
--   MIME types:   application/zip, text/xml, application/xml
--
-- Storage RLS policies (add via Dashboard → Storage → Policies):
--   Allow authenticated users to upload to their own folder:
--     INSERT: (bucket_id = 'health-documents') AND (auth.uid()::text = (storage.foldername(name))[1])
--   Allow authenticated users to read their own files:
--     SELECT: (bucket_id = 'health-documents') AND (auth.uid()::text = (storage.foldername(name))[1])
--   Apply same pattern to wearable-exports bucket.


-- ── 6. v1.3 migrations (run on existing v1.2 databases) ──────────────────────
-- Safe to run on a fresh database too — ADD COLUMN IF NOT EXISTS is idempotent.
ALTER TABLE patients ADD COLUMN IF NOT EXISTS provider_name           TEXT;
ALTER TABLE patients ADD COLUMN IF NOT EXISTS provider_phone          TEXT;
ALTER TABLE patients ADD COLUMN IF NOT EXISTS provider_email          TEXT;
ALTER TABLE patients ADD COLUMN IF NOT EXISTS provider_scheduling_url TEXT;


-- ── 7. v1.4 migrations (run on existing v1.3 databases) ──────────────────────
-- Promotes doc_type and report_date from metadata JSONB to direct indexed columns.
-- Step 1: add columns (idempotent)
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS doc_type    TEXT;
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS report_date DATE;

-- Step 2: backfill from metadata for all existing rows
UPDATE document_chunks
SET
    doc_type    = metadata->>'doc_type',
    report_date = CASE
                    WHEN metadata->>'report_date' IS NOT NULL
                     AND metadata->>'report_date' ~ '^\d{4}-\d{2}-\d{2}$'
                    THEN (metadata->>'report_date')::DATE
                    ELSE NULL
                  END
WHERE doc_type IS NULL;

-- Step 3: composite index for the clinical agent fetch query
-- (user_id, doc_type, report_date DESC) covers:
--   WHERE user_id = ? AND doc_type = 'lab_result' ORDER BY report_date DESC
CREATE INDEX IF NOT EXISTS idx_chunks_user_type_date
    ON document_chunks (user_id, doc_type, report_date DESC NULLS LAST);

-- Step 4: re-run VACUUM ANALYZE so the planner picks up the new index statistics
VACUUM ANALYZE document_chunks;


-- ── 8. v1.5 migrations (run on existing v1.4 databases) ──────────────────────
-- Step 1: add columns (idempotent)
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS clinical_domains TEXT[];
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS is_table         BOOL;

-- Step 2: backfill is_table from metadata JSONB
UPDATE document_chunks
SET    is_table = (metadata->>'is_table')::bool
WHERE  is_table IS NULL AND metadata ? 'is_table';

-- Step 3: backfill clinical_domains for lab_result chunks using keyword matching.
-- Uses array_remove(ARRAY[...], NULL) to build only the matching domain entries.
-- A chunk can belong to multiple domains (e.g. a comprehensive metabolic panel
-- has both lipids and glucose values).
UPDATE document_chunks
SET clinical_domains = array_remove(ARRAY[
    CASE WHEN content ILIKE ANY(ARRAY[
            '%ldl%','%hdl%','%cholesterol%','%triglyceride%','%lipid%',
            '%low-density%','%high-density%','%vldl%'])
         THEN 'lipids' END,
    CASE WHEN content ILIKE ANY(ARRAY[
            '%tsh%','%thyroid%','% t4%','% t3%',
            '%thyroxine%','%triiodothyronine%','%thyrotropin%'])
         THEN 'thyroid' END,
    CASE WHEN content ILIKE ANY(ARRAY[
            '%glucose%','%hba1c%','%hemoglobin a%','%blood sugar%',
            '%insulin%','% a1c%'])
         THEN 'metabolic' END,
    CASE WHEN content ILIKE ANY(ARRAY[
            '%vitamin d%','%25-oh%','%calcidiol%','%vitamin b12%',
            '%cobalamin%','%b12 %','%b-12%',
            '%blood pressure%','%systolic%','%diastolic%','%mmhg%'])
         THEN 'vitamins_bp' END
], NULL)
WHERE doc_type = 'lab_result' AND clinical_domains IS NULL;

-- Step 4: create indexes
CREATE INDEX IF NOT EXISTS idx_chunks_clinical_domains
    ON document_chunks USING GIN (clinical_domains);

CREATE INDEX IF NOT EXISTS idx_chunks_is_table
    ON document_chunks (user_id, is_table DESC NULLS LAST);

-- Step 5: update statistics so the planner uses the new indexes immediately
VACUUM ANALYZE document_chunks;


-- ── 7. After first data load ──────────────────────────────────────────────────
-- IVFFlat index is built at CREATE INDEX time on existing rows.
-- After the first batch of vectors is inserted, run:
--   VACUUM ANALYZE document_chunks;
-- This updates planner statistics so the index is used for subsequent searches.
-- Run again after each large bulk import (e.g. after ingesting 10+ documents).
