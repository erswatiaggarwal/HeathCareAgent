"""
Unit tests for rag/pdf_ingestor.py.

External calls (Supabase, SentenceTransformer, fitz, pdfplumber) are mocked
so tests run without a DB connection or heavy ML model load.

Test coverage:
  - _word_window: chunking, overlap, edge cases
  - _split_into_sections: section header detection
  - list_documents: returns data from Supabase
  - delete_document: calls storage.remove then table.delete
  - ingest_pdf: FK ordering — _register_document called before _embed_and_save
"""

import pytest
from unittest.mock import MagicMock, call, patch


# ── _word_window ───────────────────────────────────────────────────────────────

class TestWordWindow:
    """Pure function — no mocking needed."""

    def _call(self, text, chunk_words=None, overlap=None):
        # Import here so we can patch module-level constants if needed
        from rag import pdf_ingestor as m
        original_cw = m._CHUNK_WORDS
        original_co = m._CHUNK_OVERLAP
        if chunk_words is not None:
            m._CHUNK_WORDS = chunk_words
        if overlap is not None:
            m._CHUNK_OVERLAP = overlap
        try:
            return m._word_window(text)
        finally:
            m._CHUNK_WORDS   = original_cw
            m._CHUNK_OVERLAP = original_co

    def test_empty_text_returns_empty_list(self):
        assert self._call("") == []

    def test_whitespace_only_returns_empty_list(self):
        assert self._call("   ") == []

    def test_short_text_fits_in_one_chunk(self):
        text = "word " * 5    # 5 words — well under any chunk size
        chunks = self._call(text, chunk_words=10, overlap=2)
        assert len(chunks) == 1
        assert chunks[0].strip() == text.strip()

    def test_long_text_splits_into_multiple_chunks(self):
        text = " ".join(f"word{i}" for i in range(30))
        chunks = self._call(text, chunk_words=10, overlap=2)
        assert len(chunks) > 1

    def test_overlap_means_words_shared_between_consecutive_chunks(self):
        words = [f"w{i}" for i in range(20)]
        text  = " ".join(words)
        chunks = self._call(text, chunk_words=10, overlap=3)
        # Last 3 words of chunk 0 should appear at start of chunk 1
        last3_of_first  = chunks[0].split()[-3:]
        first3_of_second = chunks[1].split()[:3]
        assert last3_of_first == first3_of_second

    def test_no_empty_chunks_produced(self):
        text   = " ".join(f"t{i}" for i in range(100))
        chunks = self._call(text, chunk_words=15, overlap=5)
        for c in chunks:
            assert c.strip() != ""

    def test_all_words_covered(self):
        """Union of all chunks must contain every word from the original text."""
        words  = [f"unique{i}" for i in range(40)]
        text   = " ".join(words)
        chunks = self._call(text, chunk_words=10, overlap=3)
        all_chunk_words = set()
        for c in chunks:
            all_chunk_words.update(c.split())
        for w in words:
            assert w in all_chunk_words


# ── _split_into_sections ───────────────────────────────────────────────────────

class TestSplitIntoSections:
    """Pure function — no mocking needed."""

    def _call(self, text):
        from rag.pdf_ingestor import _split_into_sections
        return _split_into_sections(text)

    def test_no_headers_returns_single_document_section(self):
        sections = self._call("just some narrative text here")
        assert len(sections) == 1
        assert sections[0][0] == "DOCUMENT"

    def test_lab_results_header_detected(self):
        text = "intro\nLAB RESULTS\nglucose 5.0\nHbA1c 6.2"
        sections = self._call(text)
        names = [s[0] for s in sections]
        assert any("LAB" in n for n in names)

    def test_medications_header_detected(self):
        text = "MEDICATIONS\nMetformin 500mg\nLisinopril 10mg"
        sections = self._call(text)
        names = [s[0] for s in sections]
        assert any("MEDICATION" in n for n in names)

    def test_multiple_sections_split_correctly(self):
        text = (
            "preamble text\n"
            "LAB RESULTS\n"
            "test values here\n"
            "MEDICATIONS\n"
            "drug list here\n"
            "ASSESSMENT\n"
            "clinical notes"
        )
        sections = self._call(text)
        assert len(sections) >= 3

    def test_section_text_does_not_bleed_into_next(self):
        text = "LAB RESULTS\nalpha beta\nMEDICATIONS\ngamma delta"
        sections = self._call(text)
        lab_section = next((s for s in sections if "LAB" in s[0]), None)
        assert lab_section is not None
        assert "gamma" not in lab_section[1]


# ── list_documents ─────────────────────────────────────────────────────────────

class TestListDocuments:

    @patch("rag.pdf_ingestor.get_client")
    def test_returns_data_from_supabase(self, mock_get_client):
        mock_sb = MagicMock()
        mock_sb.table.return_value.select.return_value \
            .eq.return_value.order.return_value \
            .execute.return_value.data = [
                {"doc_id": "d1", "filename": "lab.pdf", "doc_type": "lab_result",
                 "chunk_count": 10}
            ]
        mock_get_client.return_value = mock_sb

        from rag.pdf_ingestor import list_documents
        result = list_documents("user-123")
        assert len(result) == 1
        assert result[0]["filename"] == "lab.pdf"

    @patch("rag.pdf_ingestor.get_client")
    def test_returns_empty_list_when_no_documents(self, mock_get_client):
        mock_sb = MagicMock()
        mock_sb.table.return_value.select.return_value \
            .eq.return_value.order.return_value \
            .execute.return_value.data = None
        mock_get_client.return_value = mock_sb

        from rag.pdf_ingestor import list_documents
        assert list_documents("user-empty") == []


# ── delete_document ────────────────────────────────────────────────────────────

class TestDeleteDocument:

    @patch("rag.pdf_ingestor.get_client")
    def test_removes_storage_file_then_db_row(self, mock_get_client):
        mock_sb = MagicMock()
        # Simulate storage_path lookup
        mock_sb.table.return_value.select.return_value \
            .eq.return_value.eq.return_value \
            .maybe_single.return_value.execute.return_value.data = {
                "storage_path": "user-123/doc-abc_lab.pdf"
            }
        mock_get_client.return_value = mock_sb

        from rag.pdf_ingestor import delete_document
        delete_document("doc-abc", "user-123")

        mock_sb.storage.from_.assert_called_with("health-documents")
        mock_sb.storage.from_.return_value.remove.assert_called_once()

    @patch("rag.pdf_ingestor.get_client")
    def test_still_deletes_db_row_when_storage_path_missing(self, mock_get_client):
        """If storage lookup returns None, DB delete must still run."""
        mock_sb = MagicMock()
        mock_sb.table.return_value.select.return_value \
            .eq.return_value.eq.return_value \
            .maybe_single.return_value.execute.return_value = None   # None guard
        mock_get_client.return_value = mock_sb

        from rag.pdf_ingestor import delete_document
        delete_document("doc-xyz", "user-123")   # must not raise

        # DB delete still called
        mock_sb.table.return_value.delete.assert_called()


# ── ingest_pdf: FK ordering ────────────────────────────────────────────────────

class TestIngestPdfFKOrdering:
    """
    The critical ordering fix: _register_document (Step 4) must be called
    BEFORE _embed_and_save (Step 5).

    document_chunks.doc_id has a FK → documents.doc_id. Inserting chunks
    before the parent document row exists raises a 23503 FK violation.
    """

    @patch("rag.pdf_ingestor._embed_and_save")
    @patch("rag.pdf_ingestor._register_document")
    @patch("rag.pdf_ingestor._build_chunks")
    @patch("rag.pdf_ingestor._extract_content")
    @patch("rag.pdf_ingestor._upload_to_storage")
    def test_register_document_called_before_embed_and_save(
        self, mock_upload, mock_extract, mock_build, mock_register, mock_embed
    ):
        mock_upload.return_value  = "user/doc_file.pdf"
        mock_extract.return_value = (["page text"], [])
        mock_build.return_value   = [{"content": "chunk", "user_id": "u", "doc_id": "d"}]

        call_order = []
        mock_register.side_effect = lambda **_: call_order.append("register")
        mock_embed.side_effect    = lambda _:   call_order.append("embed")

        from rag.pdf_ingestor import ingest_pdf
        result = ingest_pdf(
            file_bytes  = b"%PDF-1.4 fake",
            filename    = "test.pdf",
            user_id     = "user-123",
            doc_type    = "lab_result",
            report_date = "2026-06-01",
        )

        assert result.status == "ok", f"Expected ok, got: {result.error}"
        assert call_order == ["register", "embed"], (
            f"FK violation risk: embed was called before register. Order: {call_order}"
        )

    @patch("rag.pdf_ingestor._embed_and_save")
    @patch("rag.pdf_ingestor._register_document")
    @patch("rag.pdf_ingestor._build_chunks")
    @patch("rag.pdf_ingestor._extract_content")
    @patch("rag.pdf_ingestor._upload_to_storage")
    def test_returns_error_status_on_exception(
        self, mock_upload, mock_extract, mock_build, mock_register, mock_embed
    ):
        mock_upload.side_effect = Exception("Storage quota exceeded")

        from rag.pdf_ingestor import ingest_pdf
        result = ingest_pdf(b"fake", "bad.pdf", "u", "other")

        assert result.status == "error"
        assert "Storage quota exceeded" in result.error
