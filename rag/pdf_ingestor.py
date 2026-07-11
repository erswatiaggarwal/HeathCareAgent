"""
PDF ingestor — uploads raw PDF to Supabase Storage, then chunks and embeds it
into Supabase pgvector for RAG retrieval.

Chunking strategy (health-report aware):
  1. Extract text page-by-page with PyMuPDF (fast, handles most PDFs).
  2. Detect clinical section headers (LAB RESULTS, MEDICATIONS, ASSESSMENT…).
  3. Extract tables atomically with pdfplumber — table rows must never be split
     across chunks because "Hemoglobin: 10.2 | ref: 12-15.5" loses meaning if cut.
  4. Chunk narrative text with word-based splitter (size=450 words, overlap=100).
  5. Embed each chunk with all-MiniLM-L6-v2 (local, free, 384-dim).
  6. Batch-insert chunks + embeddings into Supabase document_chunks table.

The raw PDF is always stored in Supabase Storage before chunking starts, so if
chunking fails mid-way, the original file is never lost and can be re-processed.
"""

import io
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import BinaryIO

import fitz                  # PyMuPDF
import pdfplumber
from sentence_transformers import SentenceTransformer

from db.supabase_client import get_client

# Section headers commonly found in health reports — used to split documents
# into semantically coherent chunks rather than arbitrary token windows.
_SECTION_PATTERNS = re.compile(
    r"^(LAB(?:ORATORY)?\s*RESULTS?|TEST\s*RESULTS?|BLOOD\s*WORK"
    r"|MEDICATIONS?|PRESCRIPTION|CURRENT\s*MEDS?"
    r"|ASSESSMENT|DIAGNOSIS|IMPRESSION|FINDINGS?"
    r"|PLAN|TREATMENT\s*PLAN|RECOMMENDATIONS?"
    r"|HISTORY|CHIEF\s*COMPLAINT|HPI|PAST\s*MEDICAL\s*HISTORY"
    r"|VITAL\s*SIGNS?|VITALS"
    r"|SUMMARY|DISCHARGE\s*SUMMARY|CLINICAL\s*SUMMARY"
    r"|ALLERGIES|IMMUNIZATIONS?|VACCINATIONS?)\s*:?\s*$",
    re.IGNORECASE | re.MULTILINE,
)

_CHUNK_WORDS    = 450   # target words per chunk
_CHUNK_OVERLAP  = 100   # words of overlap between consecutive chunks
_EMBED_MODEL    = "all-MiniLM-L6-v2"
_STORAGE_BUCKET = "health-documents"

# Lazy-loaded model — only initialised when the first PDF is ingested.
_embedder: SentenceTransformer | None = None

# ── Clinical domain keyword classifier ────────────────────────────────────────
# Mirrors the groupings in lab_extractor._MarkerConfig at domain level.
# Runs at ingest time (once per chunk, free) so query time needs no vector search.
_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "lipids": (
        "ldl", "hdl", "cholesterol", "triglyceride", "lipid",
        "low-density lipoprotein", "high-density lipoprotein", "vldl",
    ),
    "thyroid": (
        "tsh", "thyroid", " t4", " t3", "thyroxine",
        "triiodothyronine", "thyrotropin",
    ),
    "metabolic": (
        "glucose", "hba1c", "hemoglobin a", "blood sugar",
        "insulin", " a1c", "fasting blood",
    ),
    "vitamins_bp": (
        "vitamin d", "25-oh", "calcidiol", "vitamin b12", "cobalamin",
        "b12 ", "b-12", "blood pressure", "systolic", "diastolic", "mmhg",
    ),
}


def _classify_domains(text: str) -> list[str]:
    """
    Return the clinical domains whose keywords appear in text.
    A chunk can belong to multiple domains — e.g. a comprehensive metabolic
    panel chunk containing both LDL and glucose gets ['lipids', 'metabolic'].
    Empty list for non-lab or unrecognised content.
    """
    t = text.lower()
    return [d for d, kws in _DOMAIN_KEYWORDS.items() if any(kw in t for kw in kws)]


@dataclass
class IngestResult:
    doc_id:      str
    pages:       int
    chunks:      int
    status:      str     # "ok" | "error"
    error:       str     # populated only when status == "error"


def ingest_pdf(
    file_bytes: bytes,
    filename: str,
    user_id: str,
    doc_type: str,
    report_date: str | None = None,
) -> IngestResult:
    """
    Full pipeline: store raw PDF → extract → chunk → embed → save to pgvector.

    Args:
        file_bytes:  Raw PDF bytes from st.file_uploader.
        filename:    Original filename (used for display and metadata).
        user_id:     Supabase auth UID — namespaces all data to this patient.
        doc_type:    Category: lab_result | prescription | imaging | summary | other.
        report_date: Date on the document (YYYY-MM-DD) — helps date-filter RAG queries.

    Returns:
        IngestResult with doc_id, page count, chunk count, and status.
    """
    doc_id = str(uuid.uuid4())

    try:
        # ── Step 1: Store raw PDF in Supabase Storage ──────────────────────
        storage_path = _upload_to_storage(file_bytes, user_id, doc_id, filename)

        # ── Step 2: Extract text + tables ──────────────────────────────────
        pages_text, tables = _extract_content(file_bytes)
        page_count = len(pages_text)

        # ── Step 3: Build chunks ────────────────────────────────────────────
        chunks = _build_chunks(
            pages_text=pages_text,
            tables=tables,
            doc_id=doc_id,
            user_id=user_id,
            doc_type=doc_type,
            filename=filename,
            report_date=report_date,
        )

        # ── Step 4: Register document row BEFORE inserting chunks ──────────
        # document_chunks.doc_id has a FK → documents.doc_id, so the parent
        # row must exist before any chunk insert or the DB raises 23503.
        _register_document(
            doc_id=doc_id,
            user_id=user_id,
            filename=filename,
            storage_path=storage_path,
            doc_type=doc_type,
            report_date=report_date,
            chunk_count=len(chunks),
        )

        # ── Step 5: Embed and save chunks (FK parent row now exists) ────────
        _embed_and_save(chunks)

        return IngestResult(
            doc_id=doc_id,
            pages=page_count,
            chunks=len(chunks),
            status="ok",
            error="",
        )

    except Exception as exc:
        return IngestResult(
            doc_id=doc_id,
            pages=0,
            chunks=0,
            status="error",
            error=str(exc),
        )


def list_documents(user_id: str) -> list[dict]:
    """Return all documents uploaded by this patient, newest first."""
    sb = get_client()
    resp = (
        sb.table("documents")
        .select("doc_id, filename, doc_type, report_date, upload_date, chunk_count")
        .eq("user_id", user_id)
        .order("upload_date", desc=True)
        .execute()
    )
    return resp.data or []


def delete_document(doc_id: str, user_id: str) -> None:
    """
    Delete a document and all its chunks (CASCADE handles chunks automatically).
    Also removes the raw PDF from Supabase Storage.
    """
    sb = get_client()

    # Fetch storage path before deleting the DB row
    resp = (
        sb.table("documents")
        .select("storage_path")
        .eq("doc_id", doc_id)
        .eq("user_id", user_id)
        .maybe_single()
        .execute()
    )
    if resp is not None and resp.data:
        try:
            sb.storage.from_(_STORAGE_BUCKET).remove([resp.data["storage_path"]])
        except Exception:
            pass  # Storage delete failure shouldn't block DB delete

    sb.table("documents").delete().eq("doc_id", doc_id).eq("user_id", user_id).execute()


# ── Private helpers ────────────────────────────────────────────────────────────

def _upload_to_storage(
    file_bytes: bytes, user_id: str, doc_id: str, filename: str
) -> str:
    """Upload raw PDF to Supabase Storage and return the storage path."""
    sb = get_client()
    # Path namespaced by user_id — no cross-patient file access is possible.
    safe_name = re.sub(r"[^\w\-_\.]", "_", filename)
    path = f"{user_id}/{doc_id}_{safe_name}"
    sb.storage.from_(_STORAGE_BUCKET).upload(
        path=path,
        file=file_bytes,
        file_options={"content-type": "application/pdf"},
    )
    return path


def _extract_content(file_bytes: bytes) -> tuple[list[str], list[dict]]:
    """
    Extract per-page text (PyMuPDF) and tables (pdfplumber).

    Returns:
        pages_text: List of raw text strings, one per page.
        tables:     List of dicts {page_number, text} for each table found.
    """
    pages_text: list[str] = []
    tables: list[dict] = []

    # PyMuPDF for main text extraction — fast and handles most PDFs
    with fitz.open(stream=file_bytes, filetype="pdf") as doc:
        for page_num, page in enumerate(doc, start=1):
            pages_text.append(page.get_text("text"))

    # pdfplumber specifically for table extraction — more accurate table detection
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page_num, page in enumerate(pdf.pages, start=1):
            for table in page.extract_tables():
                if not table:
                    continue
                # Format table as readable text with pipe separators
                rows = [" | ".join(str(c or "") for c in row) for row in table if row]
                tables.append({"page_number": page_num, "text": "\n".join(rows)})

    return pages_text, tables


def _build_chunks(
    pages_text: list[str],
    tables: list[dict],
    doc_id: str,
    user_id: str,
    doc_type: str,
    filename: str,
    report_date: str | None,
) -> list[dict]:
    """
    Split extracted content into chunks, attaching metadata to each.

    Tables are kept as single atomic chunks — never split — because splitting
    a table row destroys the relationship between test name, value, and reference range.
    Narrative text is chunked by words with overlap for context continuity.
    """
    chunks: list[dict] = []

    def make_meta(page: int, section: str, is_table: bool) -> dict:
        return {
            "doc_type":    doc_type,
            "section":     section,
            "page_number": page,
            "is_table":    is_table,
            "report_date": report_date,
            "filename":    filename,
        }

    # Table chunks — always atomic
    for table in tables:
        text = table["text"].strip()
        if text:
            chunks.append({
                "user_id":          user_id,
                "doc_id":           doc_id,
                "content":          text,
                "doc_type":         doc_type,
                "report_date":      report_date,
                "is_table":         True,
                "clinical_domains": _classify_domains(text) if doc_type == "lab_result" else [],
                "metadata":         make_meta(table["page_number"], "TABLE", True),
            })

    # Narrative text chunks — split by section, then by word window
    full_text = "\n".join(pages_text)
    sections  = _split_into_sections(full_text)

    for section_name, section_text in sections:
        for chunk_text in _word_window(section_text):
            if chunk_text.strip():
                chunks.append({
                    "user_id":          user_id,
                    "doc_id":           doc_id,
                    "content":          chunk_text,
                    "doc_type":         doc_type,
                    "report_date":      report_date,
                    "is_table":         False,
                    "clinical_domains": _classify_domains(chunk_text) if doc_type == "lab_result" else [],
                    "metadata":         make_meta(1, section_name, False),
                })

    return chunks


def _split_into_sections(text: str) -> list[tuple[str, str]]:
    """
    Split document text on clinical section headers.
    Returns list of (section_name, section_text) tuples.
    """
    positions = [(0, "DOCUMENT")]
    for match in _SECTION_PATTERNS.finditer(text):
        positions.append((match.start(), match.group(0).strip().rstrip(":")))

    sections = []
    for i, (start, name) in enumerate(positions):
        end = positions[i + 1][0] if i + 1 < len(positions) else len(text)
        body = text[start:end].strip()
        if body:
            sections.append((name, body))
    return sections


def _word_window(text: str) -> list[str]:
    """Split text into overlapping word windows."""
    words = text.split()
    if not words:
        return []
    chunks = []
    start = 0
    while start < len(words):
        end = start + _CHUNK_WORDS
        chunk = " ".join(words[start:end])
        if chunk.strip():
            chunks.append(chunk)
        if end >= len(words):
            break
        start += _CHUNK_WORDS - _CHUNK_OVERLAP
    return chunks


def _embed_and_save(chunks: list[dict]) -> None:
    """Embed all chunks in a single batch call, then bulk-insert into pgvector."""
    global _embedder
    if _embedder is None:
        _embedder = SentenceTransformer(_EMBED_MODEL)

    texts      = [c["content"] for c in chunks]
    embeddings = _embedder.encode(texts, batch_size=32, show_progress_bar=False)

    sb = get_client()
    rows = []
    for chunk, emb in zip(chunks, embeddings):
        rows.append({
            "user_id":          chunk["user_id"],
            "doc_id":           chunk["doc_id"],
            "content":          chunk["content"],
            "embedding":        emb.tolist(),
            "doc_type":         chunk["doc_type"],
            "report_date":      chunk["report_date"],
            "is_table":         chunk["is_table"],
            "clinical_domains": chunk["clinical_domains"] or None,  # store NULL not [] for non-lab
            "metadata":         chunk["metadata"],
        })

    # Batch insert in groups of 100 to stay within Supabase request size limits
    for i in range(0, len(rows), 100):
        sb.table("document_chunks").insert(rows[i : i + 100]).execute()


def _register_document(
    doc_id: str,
    user_id: str,
    filename: str,
    storage_path: str,
    doc_type: str,
    report_date: str | None,
    chunk_count: int,
) -> None:
    """Insert a row in the documents index table."""
    sb = get_client()
    sb.table("documents").insert({
        "doc_id":       doc_id,
        "user_id":      user_id,
        "filename":     filename,
        "storage_path": storage_path,
        "doc_type":     doc_type,
        "report_date":  report_date,
        "chunk_count":  chunk_count,
        "upload_date":  datetime.now(timezone.utc).isoformat(),
    }).execute()
