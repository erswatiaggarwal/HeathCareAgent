"""
Health documents page — PDF upload + RAG search.

Two panels:
  Left:  Upload new PDFs with document type selection. Progress shown while
         chunking and embedding run in a background thread.
  Right: Search bar to query uploaded documents using hybrid RAG. Shows
         source attribution (filename, page number) for every answer.

Document types: lab_result | prescription | imaging | summary | other.
Each type is stored as metadata on every chunk, enabling pre-filter queries
like "what do my lab results say about cholesterol?".
"""

import threading

import streamlit as st

from auth.session_guard import require_auth
from db.audit_logger import log_action, PDF_UPLOAD, PDF_DELETE, RAG_QUERY
from patient.validator import validate_pdf_upload
from rag.pdf_ingestor import IngestResult, delete_document, ingest_pdf, list_documents
from rag.retrieval_engine import generate_answer, search

st.set_page_config(page_title="Health Documents", page_icon="📄", layout="wide")

session = require_auth()
user_id = session.user_id

st.title("📄 Health Documents")
st.caption("Upload your lab reports, prescriptions, and imaging results. Ask questions about them.")
st.divider()

col_upload, col_search = st.columns([1, 1], gap="large")


# ── LEFT: Upload panel ─────────────────────────────────────────────────────────
with col_upload:
    st.subheader("Upload a Document")

    uploaded_file = st.file_uploader(
        "Choose a PDF",
        type=["pdf"],
        help="Lab results, prescriptions, imaging reports, discharge summaries. Max 50 MB.",
    )

    doc_type = st.selectbox(
        "Document type *",
        options=["", "lab_result", "prescription", "imaging", "summary", "other"],
        format_func=lambda x: {
            "":            "— select type —",
            "lab_result":  "Lab Result",
            "prescription":"Prescription",
            "imaging":     "Imaging Report",
            "summary":     "Clinical Summary",
            "other":       "Other",
        }.get(x, x),
    )

    report_date = st.date_input(
        "Date on the document (optional)",
        value=None,
        help="The date printed on the report. Helps filter queries like 'last month's results'.",
    )

    upload_btn = st.button("Upload & Process", use_container_width=True, type="primary")

    if upload_btn:
        if not uploaded_file:
            st.error("Please select a PDF file first.")
        else:
            # Validate before starting the ingestion pipeline
            errors = validate_pdf_upload(
                filename       = uploaded_file.name,
                file_size_bytes= uploaded_file.size,
                doc_type       = doc_type,
            )
            if errors:
                st.error("Please fix the following:")
                for e in errors:
                    st.warning(f"• {e}")
            else:
                file_bytes = uploaded_file.read()
                date_str   = report_date.isoformat() if report_date else None

                # Run ingestion in a status block so the UI shows live progress
                with st.status("Processing document…", expanded=True) as status_box:
                    st.write("Uploading to secure storage…")
                    result: IngestResult = ingest_pdf(
                        file_bytes  = file_bytes,
                        filename    = uploaded_file.name,
                        user_id     = user_id,
                        doc_type    = doc_type,
                        report_date = date_str,
                    )

                    if result.status == "ok":
                        st.write(f"Extracted {result.pages} pages.")
                        st.write(f"Created {result.chunks} searchable chunks.")
                        status_box.update(label="Done!", state="complete")
                        log_action(PDF_UPLOAD, user_id=user_id, resource=result.doc_id)
                        st.success(
                            f"'{uploaded_file.name}' uploaded successfully — "
                            f"{result.chunks} chunks indexed."
                        )
                        st.rerun()   # refresh document list below
                    else:
                        status_box.update(label="Upload failed", state="error")
                        st.error(f"Upload failed: {result.error}")

    # ── Uploaded documents list ────────────────────────────────────────────────
    st.divider()
    st.subheader("Your Documents")

    docs = list_documents(user_id)
    if not docs:
        st.info("No documents uploaded yet. Upload a PDF above to get started.")
    else:
        for doc in docs:
            with st.expander(
                f"📋 {doc['filename']} — {doc['doc_type'].replace('_', ' ').title()}",
                expanded=False,
            ):
                col_a, col_b = st.columns([3, 1])
                with col_a:
                    st.caption(f"Uploaded: {doc['upload_date'][:10]}")
                    if doc.get("report_date"):
                        st.caption(f"Report date: {doc['report_date']}")
                    st.caption(f"Chunks indexed: {doc['chunk_count']}")
                with col_b:
                    if st.button("Delete", key=f"del_{doc['doc_id']}", type="secondary"):
                        delete_document(doc["doc_id"], user_id)
                        log_action(PDF_DELETE, user_id=user_id, resource=doc["doc_id"])
                        st.rerun()


# ── RIGHT: Search panel ────────────────────────────────────────────────────────
with col_search:
    st.subheader("Ask About Your Documents")

    query = st.text_input(
        "Your question",
        placeholder="e.g. What was my cholesterol level? What medications am I prescribed?",
    )

    # Optional search filters
    with st.expander("Filters (optional)"):
        filter_type = st.selectbox(
            "Filter by document type",
            options=["All", "lab_result", "prescription", "imaging", "summary", "other"],
            format_func=lambda x: "All types" if x == "All" else x.replace("_", " ").title(),
        )
        filter_days = st.selectbox(
            "Date range",
            options=[0, 30, 90, 180, 365],
            format_func=lambda x: "All time" if x == 0 else f"Last {x} days",
        )

    search_btn = st.button("Search", use_container_width=True, type="primary")

    if search_btn:
        if not query.strip():
            st.warning("Please enter a question.")
        else:
            with st.spinner("Searching documents and generating answer…"):
                results = search(
                    query    = query,
                    user_id  = user_id,
                    doc_type = None if filter_type == "All" else filter_type,
                    days_back= filter_days if filter_days > 0 else None,
                )
                answer = generate_answer(query, results)

            log_action(RAG_QUERY, user_id=user_id, resource=query[:200])

            st.markdown("**Answer:**")
            st.write(answer)

            if results:
                st.divider()
                with st.expander(f"Source documents ({len(results)} chunks)"):
                    for i, r in enumerate(results, 1):
                        st.markdown(
                            f"**[{i}] {r.filename}** — {r.doc_type.replace('_', ' ').title()} "
                            f"(page {r.page_number}, score {r.score})"
                        )
                        st.caption(r.content[:300] + ("…" if len(r.content) > 300 else ""))
                        st.divider()
            else:
                st.info(
                    "No matching documents found. "
                    "Try uploading relevant health reports first, or broaden your filters."
                )


# ── Sidebar nav ───────────────────────────────────────────────────────────────
with st.sidebar:
    st.write(f"Logged in as **{session.full_name}**")
    if st.button("Sign Out", use_container_width=True):
        from auth.auth_manager import sign_out
        sign_out()
        st.switch_page("pages/1_login.py")
