"""
Health Documents — PDF upload, library management, and AI-powered analysis.

Performance: document list cached in st.session_state; only re-fetched after
uploads and deletes. SentenceTransformer model and OpenAI client are module-level
in retrieval_engine — loaded once per process, not per rerun.
"""

import streamlit as st

from auth.session_guard import require_auth
from db.audit_logger import log_action, PDF_UPLOAD, PDF_DELETE, RAG_QUERY
from patient.validator import validate_pdf_upload
from rag.pdf_ingestor import IngestResult, delete_document, ingest_pdf, list_documents
from rag.retrieval_engine import generate_answer, search

st.set_page_config(page_title="Health Documents", page_icon="📄", layout="wide")

session = require_auth()
user_id = session.user_id

# ── Document type display config ───────────────────────────────────────────────
_TYPE_COLOR = {
    "lab_result":   "#059669",
    "prescription": "#2563EB",
    "imaging":      "#D97706",
    "summary":      "#7C3AED",
    "other":        "#64748B",
}
_TYPE_ICON = {
    "lab_result":   "🧪",
    "prescription": "💊",
    "imaging":      "🩻",
    "summary":      "📋",
    "other":        "📎",
}
_TYPE_LABEL = {
    "lab_result":   "Lab Result",
    "prescription": "Prescription",
    "imaging":      "Imaging",
    "summary":      "Summary",
    "other":        "Other",
}

# ── Page CSS ───────────────────────────────────────────────────────────────────
# Note: Streamlit's dark/light mode is NOT driven by prefers-color-scheme —
# it uses its own theme system. We use rgba values that work on both Streamlit
# dark (dark bg) and light themes without needing media queries.
st.markdown("""
<style>
:root {
  --card-bg:      rgba(255,255,255,0.05);
  --card-border:  rgba(128,128,128,0.2);
  --muted:        #8896B3;
  --muted-s:      #5A6880;
  --ans-bg:       rgba(37,99,235,0.1);
  --ans-border:   rgba(37,99,235,0.3);
  --src-bg:       rgba(255,255,255,0.03);
}

.eyebrow {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.5px;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 10px;
}

.doc-card {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 13px;
  background: var(--card-bg);
  border: 1px solid var(--card-border);
  border-radius: 9px;
  margin-bottom: 0;
}
.doc-stripe {
  width: 3px;
  min-width: 3px;
  border-radius: 2px;
  align-self: stretch;
  min-height: 32px;
}
.doc-body { flex: 1; min-width: 0; }
.doc-name {
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  display: flex;
  align-items: center;
  gap: 5px;
}
.doc-meta {
  font-size: 11px;
  color: var(--muted);
  margin-top: 3px;
  font-variant-numeric: tabular-nums;
}

.badge {
  display: inline-flex;
  align-items: center;
  padding: 1.5px 7px;
  border-radius: 20px;
  font-size: 9.5px;
  font-weight: 700;
  color: #fff;
  flex-shrink: 0;
  white-space: nowrap;
}

.answer-card {
  background: var(--ans-bg);
  border: 1px solid var(--ans-border);
  border-radius: 10px;
  padding: 16px 18px;
  font-size: 14px;
  line-height: 1.72;
  margin-bottom: 16px;
}

.source-item {
  background: var(--src-bg);
  border: 1px solid var(--card-border);
  border-radius: 8px;
  padding: 10px 13px;
  margin-bottom: 7px;
}
.source-header {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.source-ref { font-size: 12px; font-weight: 800; font-variant-numeric: tabular-nums; }
.source-name { font-size: 12.5px; font-weight: 600; }
.source-detail { font-size: 11px; color: var(--muted); margin-left: auto; font-variant-numeric: tabular-nums; }
.source-excerpt {
  font-size: 11.5px;
  color: var(--muted);
  margin-top: 7px;
  padding-top: 7px;
  border-top: 1px solid var(--card-border);
  line-height: 1.5;
}

.empty-state {
  text-align: center;
  padding: 30px 14px;
  color: var(--muted);
}
.empty-icon { font-size: 28px; margin-bottom: 8px; }
.empty-text { font-size: 13.5px; font-weight: 500; }
.empty-sub  { font-size: 12px; color: var(--muted-s); margin-top: 4px; }

.suggestion-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 0;
  border-bottom: 1px solid var(--card-border);
  font-size: 13.5px;
  color: var(--muted);
}
.suggestion-item:last-child { border-bottom: none; }

/* Tighten library card rows — reduce gap between column pairs */
[data-testid="stHorizontalBlock"] {
    gap: 4px !important;
    margin-bottom: 6px !important;
}
[data-testid="stHorizontalBlock"] [data-testid="stColumn"]:last-child button {
    margin-top: 6px;
    padding: 4px 8px !important;
    min-height: 32px !important;
    height: 32px !important;
    font-size: 12px !important;
    border-radius: 6px !important;
}
</style>
""", unsafe_allow_html=True)


# ── Document list cache ────────────────────────────────────────────────────────
# Caching in session_state means we only query Supabase on first load and after
# an upload or delete — not on every widget interaction (Streamlit reruns).
def _get_docs() -> list[dict]:
    if "docs_cache" not in st.session_state:
        st.session_state.docs_cache = list_documents(user_id)
    return st.session_state.docs_cache

def _invalidate_docs() -> None:
    st.session_state.pop("docs_cache", None)


# ── Page header ────────────────────────────────────────────────────────────────
st.title("📄 Health Documents")
st.caption("Upload medical records and ask questions about your health data using AI.")

docs = _get_docs()

# ── Two-column layout ──────────────────────────────────────────────────────────
col_left, col_right = st.columns([1, 1.65], gap="large")


# ══════════════════════════════════════════════════
# LEFT — Upload + Document Library
# ══════════════════════════════════════════════════
with col_left:

    st.markdown('<div class="eyebrow">Upload Document</div>', unsafe_allow_html=True)

    uploaded_file = st.file_uploader(
        "Drop a PDF here",
        type=["pdf"],
        label_visibility="collapsed",
        help="Lab results, prescriptions, imaging reports, discharge summaries. Max 50 MB.",
    )

    c1, c2 = st.columns(2)
    with c1:
        doc_type = st.selectbox(
            "Type",
            options=["", "lab_result", "prescription", "imaging", "summary", "other"],
            format_func=lambda x: {
                "":            "Select type…",
                "lab_result":  "🧪 Lab Result",
                "prescription":"💊 Prescription",
                "imaging":     "🩻 Imaging",
                "summary":     "📋 Summary",
                "other":       "📎 Other",
            }.get(x, x),
            label_visibility="collapsed",
        )
    with c2:
        report_date = st.date_input(
            "Report date",
            value=None,
            help="Date printed on the document",
            label_visibility="collapsed",
        )

    if st.button("⬆  Upload & Process", use_container_width=True, type="primary"):
        if not uploaded_file:
            st.warning("Please select a PDF file.")
        else:
            errors = validate_pdf_upload(
                filename=uploaded_file.name,
                file_size_bytes=uploaded_file.size,
                doc_type=doc_type,
            )
            if errors:
                for e in errors:
                    st.warning(f"• {e}")
            else:
                file_bytes = uploaded_file.read()
                date_str   = report_date.isoformat() if report_date else None
                with st.status("Processing…", expanded=True) as status_box:
                    st.write("📤 Uploading to secure storage…")
                    result: IngestResult = ingest_pdf(
                        file_bytes  = file_bytes,
                        filename    = uploaded_file.name,
                        user_id     = user_id,
                        doc_type    = doc_type,
                        report_date = date_str,
                    )
                if result.status == "ok":
                    status_box.update(
                        label=f"✅ Done — {result.chunks} chunks indexed",
                        state="complete",
                    )
                    log_action(PDF_UPLOAD, user_id=user_id, resource=result.doc_id)
                    _invalidate_docs()
                    st.session_state.pop("readiness_report", None)
                    st.rerun()
                else:
                    status_box.update(label="Upload failed", state="error")
                    st.error(result.error)

    # ── Document library ───────────────────────────────────────────────────────
    st.divider()
    doc_count = len(docs)
    st.markdown(
        f'<div class="eyebrow" style="display:flex;justify-content:space-between">'
        f'<span>Library</span>'
        f'<span style="font-weight:400;opacity:.65">{doc_count} document{"s" if doc_count != 1 else ""}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    if not docs:
        st.markdown("""
        <div class="empty-state">
          <div class="empty-icon">📭</div>
          <div class="empty-text">No documents yet</div>
          <div class="empty-sub">Upload a PDF above to get started</div>
        </div>
        """, unsafe_allow_html=True)
    else:
        for doc in docs:
            dtype  = doc.get("doc_type", "other")
            color  = _TYPE_COLOR.get(dtype, "#64748B")
            icon   = _TYPE_ICON.get(dtype, "📎")
            label  = _TYPE_LABEL.get(dtype, dtype.replace("_", " ").title())
            udate  = doc.get("upload_date", "")[:10]
            rdate  = doc.get("report_date", "")
            chunks = doc.get("chunk_count", 0)
            fname  = doc.get("filename", "")
            doc_id = doc["doc_id"]

            meta_parts = [f"Uploaded {udate}"]
            if rdate:
                meta_parts.append(f"Report {rdate}")
            meta_parts.append(f"{chunks} chunks")

            # Card and trash button side-by-side in a 11:1 column split
            c_card, c_del = st.columns([11, 1], gap="small")
            with c_card:
                st.markdown(f"""
                <div class="doc-card">
                  <div class="doc-stripe" style="background:{color}"></div>
                  <div class="doc-body">
                    <div class="doc-name">
                      {icon}&nbsp;{fname}
                      <span class="badge" style="background:{color}">{label}</span>
                    </div>
                    <div class="doc-meta">{" &nbsp;·&nbsp; ".join(meta_parts)}</div>
                  </div>
                </div>
                """, unsafe_allow_html=True)
            with c_del:
                if st.button("🗑", key=f"del_{doc_id}", help="Delete document"):
                    delete_document(doc_id, user_id)
                    log_action(PDF_DELETE, user_id=user_id, resource=doc_id)
                    _invalidate_docs()
                    st.session_state.pop("readiness_report", None)
                    st.rerun()


# ══════════════════════════════════════════════════
# RIGHT — AI Analysis
# ══════════════════════════════════════════════════
with col_right:

    st.markdown('<div class="eyebrow">AI Analysis</div>', unsafe_allow_html=True)

    query = st.text_area(
        "Ask a question",
        placeholder=(
            "e.g. What was my HbA1c result?\n"
            "Am I on any cholesterol medication?\n"
            "What were my kidney function values?"
        ),
        height=88,
        label_visibility="collapsed",
    )

    # Inline filters — no hidden expander
    f1, f2, f3 = st.columns([2, 2, 1])
    with f1:
        filter_type = st.selectbox(
            "Document type",
            options=["All", "lab_result", "prescription", "imaging", "summary", "other"],
            format_func=lambda x: "All document types" if x == "All" else _TYPE_LABEL.get(x, x),
        )
    with f2:
        filter_days = st.selectbox(
            "Date range",
            options=[0, 30, 90, 180, 365],
            format_func=lambda x: "All time" if x == 0 else f"Last {x} days",
        )
    with f3:
        st.write("")
        search_btn = st.button("Analyze →", use_container_width=True, type="primary")

    st.divider()

    if search_btn:
        if not query.strip():
            st.warning("Enter a question above.")
        elif not docs:
            st.info("Upload at least one document before running an analysis.")
        else:
            with st.spinner("Searching your documents…"):
                results = search(
                    query    = query,
                    user_id  = user_id,
                    doc_type = None if filter_type == "All" else filter_type,
                    days_back= filter_days if filter_days > 0 else None,
                )
                answer = generate_answer(query, results)
            log_action(RAG_QUERY, user_id=user_id, resource=query[:200])

            # Answer
            st.markdown('<div class="eyebrow">Answer</div>', unsafe_allow_html=True)
            st.markdown(
                f'<div class="answer-card">{answer}</div>',
                unsafe_allow_html=True,
            )

            # Source citations
            if results:
                st.markdown(
                    f'<div class="eyebrow">Sources &nbsp;·&nbsp; {len(results)} relevant chunks</div>',
                    unsafe_allow_html=True,
                )
                for i, r in enumerate(results, 1):
                    color   = _TYPE_COLOR.get(r.doc_type, "#64748B")
                    label   = _TYPE_LABEL.get(r.doc_type, r.doc_type.replace("_", " ").title())
                    pg      = f"p.{r.page_number}" if r.page_number else ""
                    rdate   = r.report_date or ""
                    detail  = " &nbsp;·&nbsp; ".join(filter(None, [pg, rdate, f"score {r.score}"]))
                    excerpt = r.content[:270] + ("…" if len(r.content) > 270 else "")
                    st.markdown(f"""
                    <div class="source-item">
                      <div class="source-header">
                        <span class="source-ref" style="color:{color}">[{i}]</span>
                        <span class="source-name">{r.filename}</span>
                        <span class="badge" style="background:{color}">{label}</span>
                        <span class="source-detail">{detail}</span>
                      </div>
                      <div class="source-excerpt">{excerpt}</div>
                    </div>
                    """, unsafe_allow_html=True)
            else:
                st.info(
                    "No matching chunks found. "
                    "Try broadening the filters or uploading relevant documents."
                )

    else:
        # Idle — show suggested questions
        st.markdown('<div class="eyebrow">Suggested Questions</div>', unsafe_allow_html=True)
        for icon, text in [
            ("🧪", "What were my latest glucose and HbA1c levels?"),
            ("💊", "What medications am I currently prescribed?"),
            ("📊", "Have my cholesterol levels changed over time?"),
            ("🫀", "What are my most recent blood pressure readings?"),
            ("⚠️", "Are there any abnormal or flagged values in my results?"),
            ("🩺", "Summarize my most recent clinical visit notes."),
        ]:
            st.markdown(
                f'<div class="suggestion-item"><span>{icon}</span> {text}</div>',
                unsafe_allow_html=True,
            )


# ── Sidebar ────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.write(f"Logged in as **{session.full_name}**")
    if docs:
        st.caption(f"📄 {len(docs)} document{'s' if len(docs) != 1 else ''} in library")
    if st.button("Sign Out", use_container_width=True):
        from auth.auth_manager import sign_out
        sign_out()
        st.switch_page("pages/1_login.py")
