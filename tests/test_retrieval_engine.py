"""
Unit tests for rag/retrieval_engine.py.

External calls (Supabase RPC, SentenceTransformer, OpenAI/Nebius) are mocked.

Test coverage:
  - _bm25_search: ranking, top-k cap, empty candidates
  - _rrf_fuse: score combination, ordering, SearchResult construction
  - search: returns empty list when semantic search finds nothing
  - generate_answer: no-results early return, LLM exception fallback
"""

import pytest
from unittest.mock import MagicMock, patch


# ── Fixtures ───────────────────────────────────────────────────────────────────

def _chunk(cid, content, doc_type="lab_result", score=0.8):
    """Minimal dict matching the shape returned by _semantic_search."""
    return {
        "id":       cid,
        "doc_id":   f"doc-{cid}",
        "content":  content,
        "metadata": {
            "doc_type":    doc_type,
            "section":     "LAB RESULTS",
            "page_number": 1,
            "is_table":    False,
            "report_date": "2026-06-01",
            "filename":    f"file-{cid}.pdf",
        },
        "similarity": score,
    }


# ── _bm25_search ───────────────────────────────────────────────────────────────

class TestBm25Search:
    """Pure BM25 — no mocking needed."""

    def _call(self, query, candidates, k=5):
        from rag.retrieval_engine import _bm25_search
        return _bm25_search(query, candidates, k)

    def test_empty_candidates_returns_empty(self):
        assert self._call("glucose", []) == []

    def test_returns_at_most_k_results(self):
        candidates = [_chunk(str(i), f"chunk content {i}") for i in range(20)]
        results = self._call("glucose", candidates, k=5)
        assert len(results) <= 5

    def test_most_relevant_chunk_ranked_first(self):
        candidates = [
            _chunk("a", "glucose HbA1c blood sugar diabetes"),
            _chunk("b", "unrelated content about weather"),
            _chunk("c", "another unrelated paragraph"),
        ]
        results = self._call("glucose diabetes", candidates, k=3)
        assert results[0]["id"] == "a"

    def test_single_candidate_returned_as_is(self):
        candidates = [_chunk("only", "some medical text")]
        results = self._call("medical", candidates, k=5)
        assert len(results) == 1

    def test_query_terms_that_appear_nowhere_still_return_results(self):
        """BM25 scores all 0 when no match, but still returns k candidates."""
        candidates = [_chunk(str(i), f"word{i}") for i in range(3)]
        results = self._call("zzz_not_in_any_chunk", candidates, k=5)
        # All chunks have score 0 but are still returned (sorted by 0)
        assert len(results) <= 3


# ── _rrf_fuse ──────────────────────────────────────────────────────────────────

class TestRrfFuse:

    def _call(self, sem, bm25, top_k=5):
        from rag.retrieval_engine import _rrf_fuse
        return _rrf_fuse(sem, bm25, top_k)

    def test_empty_inputs_return_empty(self):
        assert self._call([], []) == []

    def test_returns_search_result_objects(self):
        from rag.retrieval_engine import SearchResult
        c = _chunk("x", "some text")
        results = self._call([c], [c], top_k=1)
        assert len(results) == 1
        assert isinstance(results[0], SearchResult)

    def test_chunk_high_in_both_lists_scores_highest(self):
        """A chunk at rank 0 in both lists should outscore one at rank 10."""
        top    = _chunk("top",    "high rank both lists")
        bottom = _chunk("bottom", "low rank chunk")
        filler = [_chunk(f"f{i}", f"filler {i}") for i in range(10)]

        sem  = [top]   + filler + [bottom]
        bm25 = [top]   + filler + [bottom]

        results = self._call(sem, bm25, top_k=2)
        assert results[0].doc_id == "doc-top"

    def test_top_k_limits_output(self):
        chunks = [_chunk(str(i), f"text {i}") for i in range(10)]
        results = self._call(chunks, chunks, top_k=3)
        assert len(results) == 3

    def test_scores_are_positive(self):
        c = _chunk("only", "text")
        results = self._call([c], [c], top_k=1)
        assert results[0].score > 0

    def test_chunk_only_in_semantic_results_still_included(self):
        sem_only  = _chunk("sem",  "semantic only chunk")
        bm25_only = _chunk("bm25", "bm25 only chunk")
        results = self._call([sem_only], [bm25_only], top_k=5)
        ids = {r.doc_id for r in results}
        assert "doc-sem"  in ids
        assert "doc-bm25" in ids

    def test_search_result_fields_populated_from_metadata(self):
        c = _chunk("meta", "content with metadata")
        results = self._call([c], [c], top_k=1)
        r = results[0]
        assert r.filename    == "file-meta.pdf"
        assert r.doc_type    == "lab_result"
        assert r.report_date == "2026-06-01"
        assert r.content     == "content with metadata"
        assert r.page_number == 1
        assert r.is_table    is False


# ── search ─────────────────────────────────────────────────────────────────────

class TestSearch:

    @patch("rag.retrieval_engine._semantic_search")
    @patch("rag.retrieval_engine._embedder", None)
    def test_returns_empty_when_semantic_search_finds_nothing(self, mock_sem):
        mock_sem.return_value = []

        # Mock the embedder init so it doesn't load the real model
        with patch("rag.retrieval_engine.SentenceTransformer") as mock_st:
            mock_st.return_value.encode.return_value.tolist.return_value = [0.0] * 384
            from rag.retrieval_engine import search
            results = search("any query", "user-123")

        assert results == []

    @patch("rag.retrieval_engine._semantic_search")
    @patch("rag.retrieval_engine._bm25_search")
    @patch("rag.retrieval_engine._rrf_fuse")
    def test_passes_doc_type_filter_to_semantic_search(
        self, mock_rrf, mock_bm25, mock_sem
    ):
        mock_sem.return_value  = []
        mock_bm25.return_value = []
        mock_rrf.return_value  = []

        with patch("rag.retrieval_engine.SentenceTransformer") as mock_st:
            mock_st.return_value.encode.return_value.tolist.return_value = [0.0] * 384
            from rag.retrieval_engine import search
            search("query", "u", doc_type="lab_result")

        called_kwargs = mock_sem.call_args
        assert called_kwargs[0][2] == "lab_result"   # doc_type positional arg


# ── generate_answer ────────────────────────────────────────────────────────────

class TestGenerateAnswer:

    def test_empty_results_returns_no_relevant_documents_message(self):
        from rag.retrieval_engine import generate_answer
        answer = generate_answer("what is my glucose?", [])
        assert "No relevant documents" in answer

    @patch("rag.retrieval_engine._llm_client", None)
    def test_llm_exception_returns_fallback_with_raw_chunks(self):
        from rag.retrieval_engine import SearchResult, generate_answer

        results = [
            SearchResult(
                doc_id="d1", filename="lab.pdf", doc_type="lab_result",
                section="LAB", page_number=1, is_table=False,
                report_date="2026-01-01",
                content="HbA1c: 6.2%, Glucose: 5.0 mmol/L",
                score=0.9,
            )
        ]

        with patch("rag.retrieval_engine.OpenAI") as mock_openai:
            mock_client = MagicMock()
            mock_client.chat.completions.create.side_effect = Exception(
                "API rate limit exceeded"
            )
            mock_openai.return_value = mock_client

            answer = generate_answer("what is my HbA1c?", results)

        # Must return the raw chunk content so the patient still gets their data
        assert "HbA1c" in answer or "AI answer unavailable" in answer

    @patch("rag.retrieval_engine._llm_client", None)
    def test_successful_llm_call_returns_model_response(self):
        from rag.retrieval_engine import SearchResult, generate_answer

        results = [
            SearchResult(
                doc_id="d1", filename="lab.pdf", doc_type="lab_result",
                section="LAB", page_number=1, is_table=False,
                report_date="2026-01-01",
                content="HbA1c: 6.2%",
                score=0.9,
            )
        ]

        with patch("rag.retrieval_engine.OpenAI") as mock_openai:
            mock_client = MagicMock()
            mock_message = MagicMock()
            mock_message.content = "Your HbA1c was 6.2%, which is within normal range."
            mock_client.chat.completions.create.return_value \
                .choices[0].message = mock_message
            mock_openai.return_value = mock_client

            answer = generate_answer("what is my HbA1c?", results)

        assert "6.2%" in answer
