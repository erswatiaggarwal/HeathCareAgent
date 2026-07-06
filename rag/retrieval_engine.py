"""
Retrieval engine — hybrid semantic + BM25 search over patient health documents.

Query pipeline:
  1. Pre-filter: fetch candidate doc_ids from Supabase documents table by
     doc_type and date range. This narrows the vector search from all patient
     chunks to only relevant documents — crucial for "last month's lab results" queries.
  2. Semantic search: embed the query, call match_documents() PostgreSQL function
     via Supabase RPC, get top-k chunks by cosine similarity.
  3. BM25 keyword search: load the pre-filtered chunks into rank_bm25, score by
     exact term match. Catches medical abbreviations semantic search misses
     (e.g. "HbA1c", "eGFR", "BUN/Cr").
  4. RRF fusion: combine semantic and BM25 ranks using Reciprocal Rank Fusion.
     final_score = 0.6 × (1/(60+sem_rank)) + 0.4 × (1/(60+bm25_rank))
  5. Generate answer: pass top chunks to Nebius LLM with a health-specific prompt.

Why pre-filter before vector search: loading all 200k chunks for BM25 requires
~2 GB RAM. Pre-filtering to one patient's recent lab results gives ~2k chunks —
100x reduction, acceptable memory footprint.
"""

import os
from dataclasses import dataclass
from datetime import date, timedelta

from openai import OpenAI
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer

from db.supabase_client import get_client

_EMBED_MODEL  = "all-MiniLM-L6-v2"
_RRF_K        = 60     # RRF smoothing constant — standard value from the original paper
_SEM_WEIGHT   = 0.6
_BM25_WEIGHT  = 0.4
_TOP_K        = 5

_embedder: SentenceTransformer | None = None
_llm_client: OpenAI | None = None


@dataclass
class SearchResult:
    doc_id:      str
    filename:    str
    doc_type:    str
    section:     str
    page_number: int
    is_table:    bool
    report_date: str
    content:     str
    score:       float


def search(
    query: str,
    user_id: str,
    doc_type: str | None = None,
    days_back: int | None = None,
    top_k: int = _TOP_K,
) -> list[SearchResult]:
    """
    Hybrid search returning the most relevant chunks for a patient query.

    Args:
        query:    Natural language question from the patient.
        user_id:  Restricts search to this patient's documents (RLS also enforces this).
        doc_type: Optional filter — "lab_result", "prescription", etc.
        days_back: If set, only return chunks from documents with report_date
                   within this many days. Useful for "last month's results" queries.
        top_k:    Number of results to return.

    Returns:
        List of SearchResult sorted by combined RRF score, best first.
    """
    global _embedder
    if _embedder is None:
        _embedder = SentenceTransformer(_EMBED_MODEL)

    # ── Step 1: Semantic search via pgvector ────────────────────────────────
    query_embedding = _embedder.encode(query, show_progress_bar=False).tolist()
    sem_results     = _semantic_search(query_embedding, user_id, doc_type, days_back, top_k * 3)

    if not sem_results:
        return []

    # ── Step 2: BM25 keyword search on the same candidate pool ─────────────
    bm25_results = _bm25_search(query, sem_results, top_k * 3)

    # ── Step 3: RRF fusion ──────────────────────────────────────────────────
    fused = _rrf_fuse(sem_results, bm25_results, top_k)

    return fused


def generate_answer(query: str, results: list[SearchResult]) -> str:
    """
    Pass retrieved chunks to the LLM and get a grounded health answer.

    The prompt instructs the model to cite specific values from the documents
    and not to invent clinical information not present in the context.
    """
    if not results:
        return "No relevant documents found. Please upload your health reports first."

    # Build context block with source attribution for each chunk
    context_parts = []
    for i, r in enumerate(results, 1):
        source = f"[Source {i}: {r.filename}, {r.doc_type}, {r.report_date or 'date unknown'}]"
        context_parts.append(f"{source}\n{r.content}")
    context = "\n\n---\n\n".join(context_parts)

    system_prompt = (
        "You are a helpful health information assistant. "
        "Answer the patient's question using ONLY the information in the provided "
        "document excerpts. Be specific about values, dates, and reference ranges. "
        "If the answer is not in the documents, say so clearly. "
        "Do NOT provide medical diagnoses or treatment recommendations."
    )

    user_prompt = (
        f"Patient documents:\n\n{context}\n\n"
        f"Patient question: {query}\n\n"
        "Answer based on the documents above:"
    )

    try:
        global _llm_client
        if _llm_client is None:
            _llm_client = OpenAI(
                api_key=os.getenv("NEBIUS_API_KEY"),
                base_url=os.getenv("NEBIUS_BASE_URL", "https://api.studio.nebius.ai/v1/"),
            )
        response = _llm_client.chat.completions.create(
            model=os.getenv("NEBIUS_MODEL", "meta-llama/Llama-3.3-70B-Instruct"),
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_prompt},
            ],
            max_tokens=800,
            temperature=0.1,   # low temperature for factual health queries
        )
        return response.choices[0].message.content.strip()
    except Exception as exc:
        # LLM failure: show raw chunks so the patient still gets their data
        raw = "\n\n".join(f"• {r.content}" for r in results[:3])
        return f"AI answer unavailable ({exc}). Here are the relevant document excerpts:\n\n{raw}"


# ── Private helpers ────────────────────────────────────────────────────────────

def _semantic_search(
    embedding: list[float],
    user_id: str,
    doc_type: str | None,
    days_back: int | None,
    k: int,
) -> list[dict]:
    """Call the match_documents PostgreSQL function via Supabase RPC."""
    sb = get_client()

    params: dict = {
        "query_embedding": embedding,
        "match_user_id":   user_id,
        "match_threshold": 0.35,
        "match_count":     k,
    }
    if doc_type:
        params["filter_doc_type"] = doc_type

    resp = sb.rpc("match_documents", params).execute()
    results = resp.data or []

    # Apply date filter in Python if days_back is set
    # (SQL date filtering on JSONB metadata is less efficient than Python post-filter)
    if days_back and results:
        cutoff = (date.today() - timedelta(days=days_back)).isoformat()
        results = [
            r for r in results
            if not r.get("metadata", {}).get("report_date")
            or r["metadata"]["report_date"] >= cutoff
        ]

    return results


def _bm25_search(query: str, candidates: list[dict], k: int) -> list[dict]:
    """BM25 over the candidate chunk pool returned by semantic search."""
    if not candidates:
        return []

    tokenised = [c["content"].lower().split() for c in candidates]
    bm25      = BM25Okapi(tokenised)
    scores    = bm25.get_scores(query.lower().split())

    # Pair each candidate with its BM25 score and sort descending
    scored = sorted(zip(candidates, scores), key=lambda x: x[1], reverse=True)
    return [item for item, _ in scored[:k]]


def _rrf_fuse(
    sem_results: list[dict],
    bm25_results: list[dict],
    top_k: int,
) -> list[SearchResult]:
    """
    Reciprocal Rank Fusion: combines two ranked lists into one.

    score(chunk) = SEM_WEIGHT × 1/(K + sem_rank) + BM25_WEIGHT × 1/(K + bm25_rank)

    Chunks that appear high in both lists get the highest combined score.
    Chunks that only appear in one list still contribute via that list's score.
    """
    sem_rank  = {r["id"]: i for i, r in enumerate(sem_results)}
    bm25_rank = {r["id"]: i for i, r in enumerate(bm25_results)}

    # Union of chunk IDs from both lists
    all_ids = set(sem_rank) | set(bm25_rank)
    chunk_by_id = {r["id"]: r for r in sem_results + bm25_results}

    scored = []
    for cid in all_ids:
        s_rank = sem_rank.get(cid,  len(sem_results))
        b_rank = bm25_rank.get(cid, len(bm25_results))
        rrf    = (
            _SEM_WEIGHT  / (_RRF_K + s_rank) +
            _BM25_WEIGHT / (_RRF_K + b_rank)
        )
        scored.append((chunk_by_id[cid], rrf))

    scored.sort(key=lambda x: x[1], reverse=True)

    results = []
    for chunk, score in scored[:top_k]:
        meta = chunk.get("metadata") or {}
        results.append(SearchResult(
            doc_id      = chunk.get("doc_id", ""),
            filename    = meta.get("filename", ""),
            doc_type    = meta.get("doc_type", ""),
            section     = meta.get("section", ""),
            page_number = meta.get("page_number", 0),
            is_table    = meta.get("is_table", False),
            report_date = meta.get("report_date", ""),
            content     = chunk.get("content", ""),
            score       = round(score, 4),
        ))

    return results
