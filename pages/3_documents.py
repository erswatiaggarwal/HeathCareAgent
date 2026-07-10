"""
Health Documents — PDF upload, library management, and AI-powered analysis.

Performance: document list cached in st.session_state; only re-fetched after
uploads and deletes. SentenceTransformer model and OpenAI client are module-level
in retrieval_engine — loaded once per process, not per rerun.
"""

import streamlit as st

from auth.session_guard import require_auth
from config.kp_theme import inject_kp_css
from db.audit_logger import log_action, PDF_UPLOAD, PDF_DELETE, RAG_QUERY
from patient.validator import validate_pdf_upload
from rag.pdf_ingestor import IngestResult, delete_document, ingest_pdf, list_documents
from rag.retrieval_engine import generate_answer, search

st.set_page_config(page_title="Health Documents", page_icon="📄", layout="wide")
inject_kp_css(st)

session = require_auth()
user_id = session.user_id

# ── Document type display config ───────────────────────────────────────────────
_TYPE_COLOR = {
    "lab_result":   "#00763D",
    "prescription": "#006BB6",
    "imaging":      "#E8750A",
    "summary":      "#003087",
    "other":        "#5C6B7A",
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

# ── Page CSS — Kaiser Permanente design system ────────────────────────────────
st.markdown("""
<style>
/* ── KP page background & base text ── */
.stApp,
[data-testid="stAppViewContainer"] { background-color: #F4F7FA !important; }
/* dark text scoped to main only */
section[data-testid="stMain"],
section[data-testid="stMain"] .block-container { color: #1A2129; }
section[data-testid="stMain"] [data-testid="stMarkdownContainer"] p,
section[data-testid="stMain"] [data-testid="stMarkdownContainer"] li,
section[data-testid="stMain"] [data-testid="stMarkdownContainer"] span,
section[data-testid="stMain"] .stMarkdown p,
section[data-testid="stMain"] [data-testid="stCaption"] p,
section[data-testid="stMain"] label[data-testid="stWidgetLabel"] { color: #1A2129 !important; }
/* sidebar white text */
section[data-testid="stSidebar"] { background-color: #003087 !important; }
section[data-testid="stSidebar"],
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] span,
section[data-testid="stSidebar"] button,
section[data-testid="stSidebar"] label,
section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
section[data-testid="stSidebar"] [data-testid="stCaption"] p,
section[data-testid="stSidebar"] [data-testid="stWidgetLabel"] { color: rgba(255,255,255,0.9) !important; }

:root {
  --card-bg:      #FFFFFF;
  --card-border:  #D1DCE5;
  --muted:        #5C6B7A;
  --muted-s:      #5C6B7A;
  --ans-bg:       #EBF5FB;
  --ans-border:   #BEE3F8;
  --src-bg:       #F7FAFC;
}

.eyebrow {
  font-size: 10px; font-weight: 700; letter-spacing: 1.5px;
  text-transform: uppercase; color: var(--muted); margin-bottom: 10px;
}

.doc-card {
  display: flex; align-items: flex-start; gap: 10px;
  padding: 12px 14px; background: var(--card-bg);
  border: 1px solid var(--card-border); border-radius: 8px;
  margin-bottom: 0; box-shadow: 0 1px 3px rgba(0,48,135,0.05);
}
.doc-stripe { width: 3px; min-width: 3px; border-radius: 2px; align-self: stretch; min-height: 32px; }
.doc-body { flex: 1; min-width: 0; }
.doc-name {
  font-size: 13px; font-weight: 600; color: #1A2129;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  display: flex; align-items: center; gap: 5px;
}
.doc-meta { font-size: 11px; color: var(--muted); margin-top: 3px; font-variant-numeric: tabular-nums; }

.badge {
  display: inline-flex; align-items: center;
  padding: 1.5px 7px; border-radius: 4px;
  font-size: 9.5px; font-weight: 700; color: #fff;
  flex-shrink: 0; white-space: nowrap;
}

.answer-card {
  background: var(--ans-bg); border: 1px solid var(--ans-border);
  border-radius: 8px; padding: 16px 18px;
  font-size: 14px; line-height: 1.72; color: #1A2129; margin-bottom: 16px;
}

.source-item {
  background: var(--src-bg); border: 1px solid var(--card-border);
  border-radius: 8px; padding: 10px 13px; margin-bottom: 7px;
}
.source-header { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.source-ref { font-size: 12px; font-weight: 800; font-variant-numeric: tabular-nums; }
.source-name { font-size: 12.5px; font-weight: 600; color: #1A2129; }
.source-detail { font-size: 11px; color: var(--muted); margin-left: auto; font-variant-numeric: tabular-nums; }
.source-excerpt {
  font-size: 11.5px; color: var(--muted); margin-top: 7px; padding-top: 7px;
  border-top: 1px solid var(--card-border); line-height: 1.5;
}

.empty-state { text-align: center; padding: 30px 14px; color: var(--muted); }
.empty-icon { font-size: 28px; margin-bottom: 8px; }
.empty-text { font-size: 13.5px; font-weight: 500; color: #1A2129; }
.empty-sub  { font-size: 12px; color: var(--muted); margin-top: 4px; }

.suggestion-item {
  display: flex; align-items: center; gap: 10px;
  padding: 9px 0; border-bottom: 1px solid var(--card-border);
  font-size: 13.5px; color: #1A2129;
}
.suggestion-item:last-child { border-bottom: none; }

/* Tighten library card rows */
[data-testid="stHorizontalBlock"] {
    gap: 4px !important; margin-bottom: 6px !important;
}
[data-testid="stHorizontalBlock"] [data-testid="stColumn"]:last-child button {
    margin-top: 6px; padding: 4px 8px !important;
    min-height: 32px !important; height: 32px !important;
    font-size: 12px !important; border-radius: 6px !important;
}

/* KP header band */
.kp-header {
    background: linear-gradient(135deg, #003087 0%, #005EB8 100%);
    border-radius: 10px; padding: 20px 26px 18px 26px;
    margin-bottom: 22px; color: #fff;
}
.kp-header-step { font-size: 10px; font-weight: 700; letter-spacing: 1.4px; text-transform: uppercase; color: rgba(255,255,255,0.6); margin-bottom: 5px; }
.kp-header-title { font-size: 22px; font-weight: 800; color: #fff; margin: 0 0 3px 0; }
.kp-header-sub { font-size: 13px; color: rgba(255,255,255,0.75); }

/* Dark mode */
@media (prefers-color-scheme: dark) {
  .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] .block-container { background-color: #0D1B2A !important; color: #E2E8F0; }
  [data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li, [data-testid="stMarkdownContainer"] span, .stMarkdown p, [data-testid="stCaption"] p, label[data-testid="stWidgetLabel"] { color: #E2E8F0 !important; }
  :root { --card-bg: #1A2535; --card-border: #2D3748; --muted: #90CDF4; --src-bg: #162030; --ans-bg: #1A2535; --ans-border: #2D5BA0; }
  .doc-name, .source-name, .empty-text, .suggestion-item, .answer-card { color: #E2E8F0; }
}
:root[data-theme="dark"] { --card-bg: #1A2535; --card-border: #2D3748; --muted: #90CDF4; --src-bg: #162030; }
:root[data-theme="dark"] .stApp, :root[data-theme="dark"] [data-testid="stAppViewContainer"] { background-color: #0D1B2A !important; color: #E2E8F0; }
:root[data-theme="dark"] [data-testid="stMarkdownContainer"] p, :root[data-theme="dark"] label[data-testid="stWidgetLabel"] { color: #E2E8F0 !important; }
:root[data-theme="light"] { --card-bg: #FFFFFF; --card-border: #D1DCE5; --muted: #5C6B7A; }
:root[data-theme="light"] .stApp { background-color: #F4F7FA !important; color: #1A2129; }
:root[data-theme="light"] [data-testid="stMarkdownContainer"] p, :root[data-theme="light"] label[data-testid="stWidgetLabel"] { color: #1A2129 !important; }

/* ── Buttons — always visible ── */
.stButton > button { border-radius: 6px !important; font-weight: 600 !important; }
button[data-testid="baseButton-secondary"], .stButton > button:not([kind="primary"]) {
    background-color: #FFFFFF !important; color: #003087 !important; border: 1.5px solid #D1DCE5 !important;
}
button[data-testid="baseButton-secondary"]:hover, .stButton > button:not([kind="primary"]):hover {
    background-color: #EBF5FB !important; border-color: #006BB6 !important; color: #003087 !important;
}
button[data-testid="baseButton-primary"], .stButton > button[kind="primary"] {
    background-color: #003087 !important; color: #ffffff !important; border-color: #003087 !important;
}
button[data-testid="baseButton-primary"]:hover, .stButton > button[kind="primary"]:hover {
    background-color: #002060 !important; color: #ffffff !important;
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
st.markdown("""
<div class="kp-header">
    <div class="kp-header-step">Step 3 — Documents</div>
    <div class="kp-header-title">📄 Health Documents</div>
    <div class="kp-header-sub">Upload medical records and ask questions about your health data using AI.</div>
</div>""", unsafe_allow_html=True)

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
